"""A full private server keeps Roblox on its loading screen in a queue; the rejoin leaves for a public server."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.macro import rejoin

PRIVATE_LINK = "https://www.roblox.com/games/1537690962/Bee-Swarm-Simulator?privateServerLinkCode=abc123"
QUEUE = [[[[0, 0], [10, 0], [10, 10], [0, 10]], ("Your position in line: 4", 0.9)]]
NOTHING = [[[[0, 0], [10, 0], [10, 10], [0, 10]], ("", 0.0)]]


def rejoining(monkeypatch):
    """A macro whose clock only moves when it sleeps. links gets each deeplink with the time it opened,
    reads the time of each read of the window's bottom strip, and strips the region of each."""
    for name in ("mouse", "keyboard", "ocr", "appManager", "settingsManager", "heartbeat"):
        monkeypatch.setattr(rejoin, name, MagicMock())
    now = [0]
    links, reads, strips = [], [], []

    def sleep(seconds):
        now[0] += seconds

    def ocrRead(image):
        reads.append(now[0])
        return QUEUE

    monkeypatch.setattr(rejoin, "time", SimpleNamespace(time=lambda: now[0], sleep=sleep))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: False)
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(active=lambda: False, DisplayError=OSError))
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: None)
    monkeypatch.setattr(rejoin, "robloxReachable", lambda: True)
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: (3, None))
    monkeypatch.setattr(rejoin, "wait_while_paused", lambda: False)
    monkeypatch.setattr(rejoin, "mssScreenshot", lambda x, y, w, h: strips.append((x, y, w, h)) or "strip")
    rejoin.ocr.ocrRead.side_effect = ocrRead
    rejoin.appManager.openDeeplink.side_effect = lambda link, **kwargs: links.append((link, now[0]))

    macro = MagicMock(setdat={"private_server_link": PRIVATE_LINK}, skipServer=None, offline=False, stuckPlayers=set(),
                      signInPending=SimpleNamespace(value=0))
    macro._getRejoinServerLinks.side_effect = lambda use: rejoin.RejoinMixin._getRejoinServerLinks(macro, use)
    macro._privateServerDeeplink.side_effect = lambda placeId, link: rejoin.RejoinMixin._privateServerDeeplink(macro, placeId, link)
    macro._queuePosition.side_effect = lambda: rejoin.RejoinMixin._queuePosition(macro)
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=2000, mh=1250)
    # By default the loading screen is up until loadedAt, then gone, on every join.
    loadedAt = [4]
    macro._loadingScreenShowing.side_effect = lambda: now[0] < loadedAt[0]
    macro._robloxHomeShowing.return_value = False
    macro._detectJoinError.return_value = macro._joinErrorFromDialog.return_value = None
    macro._loadingCard = False
    macro._finish_rejoin.side_effect = lambda result, **kwargs: result
    return macro, now, links, reads, strips, loadedAt


def rejoin_now(macro, allowPublicFallback=True):
    return rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, True, True, False, allowPublicFallback)


def messages(macro):
    return [call.args for call in macro.logger.webhook.call_args_list]


def full_messages(macro):
    return [args for args in messages(macro) if "private server is full" in args[1]]


def test_a_full_private_server_is_left_for_a_public_server(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    # The queued join never leaves the loading screen; the public join loads two seconds in.
    macro._loadingScreenShowing.side_effect = lambda: len(links) < 2 or now[0] - links[-1][1] < 2

    assert rejoin_now(macro)
    place = rejoin.MAIN_GAME_PLACE_ID
    assert [link for link, _ in links] == [f"roblox://placeID={place}&linkCode=abc123", f"roblox://placeID={place}"]
    # the queued Roblox is closed before the public link opens, as after any failed try
    assert rejoin.appManager.quitRobloxPlayers.call_count == 1
    assert full_messages(macro) == [("", "The private server is full (position in line: 4); joining a public server", "orange", "screen")]
    assert not any("Private-server reconnects failed" in args[1] or "was not confirmed" in args[1] for args in messages(macro))
    # only the middle half of the lowest tenth of the window is read, and only on the private join
    assert strips and set(strips) == {(500.0, 1125.0, 1000.0, 125.0)}
    # two passes a second apart, then the public link opens at once rather than after the load timeout
    assert reads == [1, 2] and links[1][1] == 2


def test_queue_text_seen_once_then_gone_loads_normally(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    rejoin.ocr.ocrRead.side_effect = lambda image: reads.append(now[0]) or (QUEUE if len(reads) == 1 else NOTHING)

    assert rejoin_now(macro)
    assert [link for link, _ in links] == [f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}&linkCode=abc123"]
    assert not full_messages(macro)
    assert len(reads) >= 2


def test_queue_text_that_comes_and_goes_does_not_count(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    loadedAt[0] = float("inf")
    # a noisy frame on every other pass
    rejoin.ocr.ocrRead.side_effect = lambda image: reads.append(now[0]) or (QUEUE if len(reads) % 2 else NOTHING)

    assert not rejoin_now(macro)
    assert not full_messages(macro)
    # every private try runs out its load timeout; only then does the usual public fallback follow
    assert [link for link, _ in links[:5]] == [f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}&linkCode=abc123"] * 5
    assert links[5][1] >= 5 * 60


def test_queue_text_without_the_loading_screen_is_not_a_queue(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro._loadingScreenShowing.side_effect = lambda: False

    assert not rejoin_now(macro)
    assert reads == []
    assert not full_messages(macro)


def test_the_loading_card_counts_as_the_loading_screen(monkeypatch):
    """Roblox's current loading screen shows the game's card on a blurred background, with none of the blue
    the colour check looks for, so a user stayed in the line (the card was read as "bee swarm simulator onett")."""
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    # the colour check never sees this loading screen; the public join loads two seconds in
    macro._loadingScreenShowing.side_effect = lambda: len(links) >= 2 and now[0] - links[-1][1] < 2
    macro._detectJoinError.side_effect = lambda: rejoin.RejoinMixin._detectJoinError(macro)
    macro._joinErrorFromText.side_effect = lambda text: rejoin.RejoinMixin._joinErrorFromText(macro, text)
    macro._captureJoinDialog.side_effect = lambda: rejoin.RejoinMixin._captureJoinDialog(macro)
    rejoin.mssScreenshot = lambda x, y, w, h: "strip" if h == 125.0 else "dialog"
    card = [[[[0, 0], [10, 0], [10, 10], [0, 10]], ("Bee Swarm Simulator By Onett", 0.9)]]
    rejoin.ocr.ocrRead.side_effect = lambda image: reads.append(now[0]) or (QUEUE if image == "strip" else card)

    assert rejoin_now(macro)
    assert [link for link, _ in links] == [f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}&linkCode=abc123", f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}"]
    assert full_messages(macro) == [("", "The private server is full (position in line: 4); joining a public server", "orange", "screen")]
    # nothing is read for the queue before the mid-screen scan first sees the card, five seconds in; then two
    # passes in a row and the public link opens, instead of after the 60-second load timeout
    assert reads == [5, 5, 6] and links[1][1] == 6


def test_queue_text_on_a_public_join_is_ignored(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    loadedAt[0] = float("inf")

    assert not rejoin_now(macro)
    assert len(links) == 10 and all(link == f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}" for link, _ in links)
    assert reads == []
    assert not full_messages(macro)


def test_without_a_public_fallback_a_full_server_keeps_the_failure_path(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    loadedAt[0] = float("inf")

    assert not rejoin_now(macro, allowPublicFallback=False)
    assert [link for link, _ in links] == [f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}&linkCode=abc123"] * 5
    assert reads == []
    assert not full_messages(macro)
    assert sum("was not confirmed" in args[1] for args in messages(macro)) == 5


@pytest.mark.parametrize("stopsAfter", [1, 2])
def test_stop_during_the_detection_ends_the_join_at_once(monkeypatch, stopsAfter):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    loadedAt[0] = float("inf")
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(reads) >= stopsAfter)

    assert not rejoin_now(macro)
    assert len(links) == 1
    assert len(reads) == stopsAfter
    assert now[0] < 20


def queue_position(monkeypatch, text):
    for name in ("ocr",):
        monkeypatch.setattr(rejoin, name, MagicMock())
    monkeypatch.setattr(rejoin, "mssScreenshot", lambda *region: "strip")
    rejoin.ocr.ocrRead.return_value = [[[[0, 0], [10, 0], [10, 10], [0, 10]], (text, 0.9)]]
    macro = MagicMock(robloxWindow=SimpleNamespace(mx=0, my=0, mw=2000, mh=1250))
    return rejoin.RejoinMixin._queuePosition(macro)


# the wording from a user's screenshot of the queue, then with the mistakes the reader makes on small text
@pytest.mark.parametrize("reading, position", [
    ("Your position in line: 1", "1"),
    ("Your position in line: 12", "12"),
    ("your position in line:4", "4"),
    ("Your position in line 7", "7"),
    ("Your pos1tion in line: 3", "3"),
    ("Your pcsition in line: 3", "3"),
    ("Your position rn line: 2", "2"),
    ("Your position on line: 2", "2"),
    ("Your position in lne: 5", "5"),
    ("Your position in line: l", ""),
    ("Your position in line:", ""),
    ("Loading", None),
    ("Bee Swarm Simulator By Onett", None),
    ("Loading the game", None),
    ("Your place in queue: 3", None),
])
def test_what_counts_as_the_queue_text(monkeypatch, reading, position):
    assert queue_position(monkeypatch, reading) == position


@pytest.mark.parametrize("text, card", [
    ("Bee Swarm Simulator Onett", True),
    ("bee swarm simulator", True),
    ("Error Code: 524  |  Bee Swarm Simulator", True),
    ("Bee Swarm Simulators", True),
    ("Roblox", False),
    ("Bee Swarm Sim", False),
    ("Your position in line: 4", False),
    ("", False),
])
def test_the_join_error_scan_notes_the_loading_card(monkeypatch, text, card):
    for name in ("ocr",):
        monkeypatch.setattr(rejoin, name, MagicMock())
    rejoin.ocr.ocrRead.return_value = [[[[0, 0], [10, 0], [10, 10], [0, 10]], (text, 0.9)]]
    macro = MagicMock(_loadingCard=True) # a card seen on the last scan must not stick
    macro._joinErrorFromText.return_value = None
    assert rejoin.RejoinMixin._detectJoinError(macro) is None
    assert macro._loadingCard is card


def test_an_unreadable_strip_is_no_queue(monkeypatch):
    monkeypatch.setattr(rejoin, "ocr", MagicMock())
    monkeypatch.setattr(rejoin, "mssScreenshot", lambda *region: "strip")
    rejoin.ocr.ocrRead.return_value = [[[""], ("", 0)]]
    macro = MagicMock(robloxWindow=SimpleNamespace(mx=0, my=0, mw=2000, mh=1250))
    assert rejoin.RejoinMixin._queuePosition(macro) is None
