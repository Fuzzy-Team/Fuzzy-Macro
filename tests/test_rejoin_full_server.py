"""A full private server keeps Roblox on its loading screen in a queue; the rejoin leaves for a public server."""
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, call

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
    macro.startDetect.side_effect = lambda: sleep(3)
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


class FakeLog:
    """Roblox's log for one join: queued and inGame say from which second on they are true."""
    queuePosition = "2"

    def __init__(self, now, queued=float("inf"), inGame=float("inf")):
        self.now, self.opened, self.queuedFrom, self.inGameFrom = now, now[0], queued, inGame

    def read(self):
        pass

    def queued(self):
        return self.now[0] - self.opened >= self.queuedFrom

    @property
    def inGame(self):
        return self.now[0] - self.opened >= self.inGameFrom


def test_robloxs_log_ends_the_queue_without_the_screen(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    # neither the colour nor the card is ever recognised on the private join
    macro._loadingScreenShowing.side_effect = lambda: len(links) >= 2 and now[0] - links[-1][1] < 2
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, queued=float("inf") if links else 5))

    assert rejoin_now(macro)
    assert [link for link, _ in links] == [f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}&linkCode=abc123", f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}"]
    assert full_messages(macro) == [("", "The private server is full (position in line: 2); joining a public server", "orange", "screen")]
    assert reads == [] and links[1][1] == 5


@pytest.mark.parametrize("private", [True, False])
def test_robloxs_log_does_not_end_a_queue_with_no_public_server_to_go_to(monkeypatch, private):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = macro.setdat if private else {}
    loadedAt[0] = float("inf")
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, queued=0))

    # a public join never looks for the queue, so nothing it reads can end one either
    assert not rejoin_now(macro, allowPublicFallback=not private)
    assert not full_messages(macro)
    assert "was not confirmed" in messages(macro)[-1][1]


def test_a_roblox_that_closes_in_the_queue_does_not_keep_the_macro_busy(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro._loadingScreenShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, queued=5))
    checks = []

    def isAppOpen(name):
        checks.append(now[0])
        assert len(checks) < 2000, "the loop runs without waiting"
        return now[0] < 3

    rejoin.appManager.isAppOpen.side_effect = isAppOpen
    assert not rejoin_now(macro)
    assert not full_messages(macro)


@pytest.mark.parametrize("inGame, homeReads", [(1, 0), (float("inf"), 3)])
def test_a_join_in_robloxs_log_needs_no_look_for_the_home_screen(monkeypatch, inGame, homeReads):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, inGame=inGame))

    assert rejoin_now(macro)
    assert len(links) == 1 and macro._robloxHomeShowing.call_count == homeReads


def test_a_long_load_in_the_server_leaves_out_the_text_reads(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro._loadingCard = True
    loadedAt[0] = 20
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, inGame=1))

    assert rejoin_now(macro)
    assert len(links) == 1
    assert reads == [] and not macro._detectJoinError.called and not macro._robloxHomeShowing.called


def test_a_player_sent_home_after_the_load_is_noticed(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}

    class SentHome(FakeLog):
        inGame = True

        def read(self):
            self.inGame = now[0] - self.opened < 6 or len(links) > 1

    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: SentHome(now))
    macro._robloxHomeShowing.side_effect = lambda: len(links) == 1
    macro._loadingScreenShowing.side_effect = lambda: now[0] - links[-1][1] < 4

    assert rejoin_now(macro)
    assert len(links) == 2 and sum("Home Page is open" in args[1] for args in messages(macro)) == 1


@pytest.mark.parametrize("inGame", [1, float("inf")])
def test_a_loading_screen_that_comes_back_is_waited_out(monkeypatch, inGame):
    """Being in the server doesn't mean the game is ready."""
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, inGame=inGame))
    # up, gone just long enough to count as loaded, then up again for the game's own loading
    macro._loadingScreenShowing.side_effect = lambda: now[0] < 4 or 7 <= now[0] < 20
    claimed = []
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: claimed.append(now[0]) or (3, None))

    assert rejoin_now(macro)
    assert len(links) == 1 and len(claimed) == 1 and claimed[0] >= 22
    macro.startDetect.assert_called_once()


@pytest.mark.parametrize("loading", [
    lambda t: False,  # a loading screen the colour check doesn't know
    lambda t: t < 4 or t >= 7,  # one that comes back and stays
])
def test_being_in_the_server_is_not_a_finished_load(monkeypatch, loading):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, inGame=1))
    macro._loadingScreenShowing.side_effect = lambda: loading(now[0] - links[-1][1])

    claim = MagicMock()
    monkeypatch.setattr(rejoin, "acquire_hive", claim)

    assert not rejoin_now(macro)
    claim.assert_not_called()
    assert "was not confirmed" in messages(macro)[-1][1]


@pytest.mark.parametrize("inGame, claimAt", [(1, 8.35), (float("inf"), 11.35)])
def test_the_checks_after_a_load_use_the_wait_that_is_needed_anyway(monkeypatch, inGame, claimAt):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, inGame=inGame))
    claimed = []
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: claimed.append(now[0]) or (3, None))

    assert rejoin_now(macro)
    assert claimed == [pytest.approx(claimAt)]
    macro.startDetect.assert_called_once()
    calls = [call for call in macro.mock_calls if call[0] in ("setRobloxWindowInfo", "startDetect")]
    assert calls[calls.index(call.startDetect()) - 1] == call.setRobloxWindowInfo(setYOffset=True)


@pytest.mark.parametrize("back", [True, None])
def test_a_loading_screen_that_is_back_or_unreadable_after_start_detect_restarts_the_three_seconds(monkeypatch, back):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, inGame=1))
    detected, clearFrom, claimed = [], [], []
    macro.startDetect.side_effect = lambda: (now.__setitem__(0, now[0] + 3), detected.append(now[0]))

    def loading():
        if not detected:
            return now[0] < 4
        if now[0] < detected[0] + 5:
            return back
        clearFrom.append(now[0])
        return False

    macro._loadingScreenShowing.side_effect = loading
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: claimed.append(now[0]) or (3, None))

    assert rejoin_now(macro)
    assert len(links) == 1 and claimed[0] - clearFrom[0] >= 3
    macro.startDetect.assert_called_once()


def test_a_roblox_that_closed_after_the_load_is_opened_again_at_once(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    closed = lambda: len(links) == 1 and now[0] >= 6
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now))
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
        active=lambda: True, state=lambda: {"window_ready": not closed()}, roblox_closed=lambda wait=5: closed(),
        prepare_window=MagicMock(), DisplayError=OSError, DisplayWaitStopped=OSError))
    macro._loadingScreenShowing.side_effect = lambda: None if closed() else now[0] - links[-1][1] < 4

    assert rejoin_now(macro)
    assert len(links) == 2 and links[1][1] < 30


def test_slow_failed_captures_after_the_load_end_the_try_in_time(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    monkeypatch.setattr(rejoin.sys, "platform", "darwin")
    loaded = []
    monkeypatch.setattr(rejoin.terminal, "info", lambda text: loaded.append(now[0]) if "has loaded" in text else None)

    def loading():
        if len(links) == 1 and loaded:
            now[0] += 8
            return None
        return now[0] - links[-1][1] < 4

    macro._loadingScreenShowing.side_effect = loading

    assert rejoin_now(macro)
    assert len(links) == 2 and links[1][1] - loaded[0] < 80


def test_a_pause_after_the_load_does_not_end_the_try(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    paused, loaded = [0], []
    monkeypatch.setattr(rejoin, "paused_seconds", lambda: paused[0])
    monkeypatch.setattr(rejoin.terminal, "info", lambda text: loaded.append(now[0]) if "has loaded" in text else None)

    def loading():
        if loaded and not paused[0]:
            now[0] += 600
            paused[0] += 600
            return None
        return now[0] < 4

    macro._loadingScreenShowing.side_effect = loading

    assert rejoin_now(macro)
    assert len(links) == 1 and paused == [600]


def test_every_join_gets_its_own_start_detect_and_loaded_line(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    # the first join is in the server and sent home again while startDetect runs
    macro._loadingScreenShowing.side_effect = lambda: now[0] - links[-1][1] < 4
    log = SimpleNamespace(read=lambda: None, queued=lambda: False, queuePosition=None, inGame=True)
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: log)

    def startDetect():
        now[0] += 3
        log.inGame = len(links) > 1

    macro.startDetect.side_effect = startDetect
    macro._robloxHomeShowing.side_effect = lambda: not log.inGame
    monkeypatch.setattr(rejoin.terminal, "info", MagicMock())
    rejoin.appManager.openDeeplink.side_effect = lambda link, **kwargs: (links.append((link, now[0])), setattr(log, "inGame", True))

    assert rejoin_now(macro)
    assert len(links) == 2 and macro.startDetect.call_count == 2
    assert [args for args in rejoin.terminal.info.call_args_list if args == call("The game has loaded")] == [call("The game has loaded")] * 2


@pytest.mark.parametrize("missing", [0.5, 1.5])
def test_a_moment_without_the_fuzzy_display_window_after_the_load_does_not_end_the_join(monkeypatch, missing):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    monkeypatch.setattr(rejoin, "JoinLog", lambda placeId: FakeLog(now, inGame=1))
    gone = []

    def ready():
        # from the first check after the load
        if macro._bringBack and not gone:
            gone.append(now[0])
        return not gone or now[0] >= gone[0] + missing

    macro._bringBack = False
    monkeypatch.setattr(rejoin.terminal, "info", lambda text: setattr(macro, "_bringBack", True) if "has loaded" in text else None)
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
        active=lambda: True, state=lambda: {"window_ready": ready()}, roblox_closed=lambda: False, DisplayError=OSError,
        DisplayWaitStopped=OSError))

    def windowInfo(setYOffset=True):
        if setYOffset and not ready():
            raise OSError("Roblox has no verified game area on Fuzzy Display.")

    macro.setRobloxWindowInfo.side_effect = windowInfo

    assert rejoin_now(macro)
    assert gone and len(links) == 1
    macro.startDetect.assert_called_once()


def test_the_disconnect_picture_is_looked_for_where_the_box_has_its_title(monkeypatch):
    macro, *_ = rejoining(monkeypatch)
    areas = []
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: areas.append((a, k)) or (0.9, (0, 0)))

    assert rejoin._disconnectShowing(macro, "disconnect")
    assert areas == [(("disconnect", 500, 156.25, 1000, 625, 0.75), {"prescreen": True})]


def test_stop_while_the_loading_screen_is_back_ends_the_join(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    macro._loadingScreenShowing.side_effect = lambda: now[0] < 4 or now[0] >= 7
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 10)

    assert not rejoin_now(macro)
    assert now[0] < 12
    macro.startDetect.assert_not_called()


def test_the_watcher_keeps_robloxs_log_up_to_date(monkeypatch):
    macro, *_ = rejoining(monkeypatch)
    log, loaded, finished = MagicMock(), Event(), MagicMock()
    # also while another app is in front, where the screen says nothing
    rejoin.appManager.isAppFocused.return_value = False
    finished.wait.side_effect = [False, False, True]

    rejoin.RejoinMixin._watchLoadingScreen(macro, loaded, finished, log)
    assert log.read.call_count == 2 and not loaded.is_set()


def test_a_load_seen_by_the_watcher_ends_the_pass_that_is_running(monkeypatch):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    finish = []

    def watch(loaded, finished, joinLog):
        finish.append(loaded)

    def slowRead():
        # the loading screen goes while the first text read runs
        finish[0].set()

    macro._watchLoadingScreen.side_effect = watch
    macro._loadingScreenShowing.side_effect = lambda: False
    macro._detectJoinError.side_effect = slowRead
    looks = []
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: looks.append(now[0]) if finish and finish[0].is_set() else None)

    assert rejoin_now(macro)
    assert links == [(f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}", 0)]
    # only the disconnect picture and the sign-up check after the loop still look at the screen
    assert looks == [5, 6]


@pytest.mark.parametrize("errorBox", [True, False])
def test_the_pass_a_load_ends_still_reads_an_error_box_and_waits_out_a_pause(monkeypatch, errorBox):
    macro, now, links, reads, strips, loadedAt = rejoining(monkeypatch)
    macro.setdat = {}
    macro.adjustImage.side_effect = lambda folder, name: name
    loads, opened, away = [], [], []
    macro._watchLoadingScreen.side_effect = lambda loaded, finished, joinLog: loads.append(loaded)
    macro._loadingScreenShowing.side_effect = lambda: False

    def detectJoinError():
        if loads[-1].is_set():
            return {"action": "retry"}
        loads[-1].set()  # the loading screen goes while this text is read

    def locateImage(image, *args, **kwargs):
        if image == "disconnect" and loads[-1].is_set():
            away.append(now[0])  # the last read of the pass, after which the user goes to another app
            return errorBox and len(links) == 1

    macro._detectJoinError.side_effect = detectJoinError
    macro._applyJoinError.side_effect = lambda *args: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", locateImage)
    rejoin.appManager.openApp.side_effect = lambda *args: opened.append(now[0]) or True
    rejoin.appManager.isAppFocused.side_effect = lambda *args: not away

    assert rejoin_now(macro)
    if errorBox:
        assert len(links) == 2 and links[1][1] == 5
    else:
        # a pause waits in the sleep at the end of the pass, so Roblox isn't brought to the front before that
        assert len(links) == 1 and away == [5] and min(opened) > 5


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
