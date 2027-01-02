"""A rejoin with no internet waits instead of using up its tries, and a stuck Roblox is closed between tries."""
import ast
import itertools
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests

from modules.logging import terminal
from modules.macro import rejoin
from modules.screen import virtual_display


def rejoining(monkeypatch, online, joins=None):
    """A macro whose clock only moves when it sleeps. online(now) says whether the internet is up, and
    joins(now) whether a join gets into the game, which by default is when the internet is up."""
    joins = joins or online
    now = [0]

    def sleep(seconds):
        now[0] += seconds

    def head(url, **kwargs):
        if not online(now[0]):
            raise requests.ConnectionError("offline")

    for name in ("mouse", "keyboard", "ocr", "appManager", "settingsManager", "heartbeat"):
        monkeypatch.setattr(rejoin, name, MagicMock())
    monkeypatch.setattr(rejoin, "time", SimpleNamespace(time=lambda: now[0], sleep=sleep))
    monkeypatch.setattr(rejoin, "requests", SimpleNamespace(
        head=head, ConnectionError=requests.ConnectionError, Timeout=requests.Timeout, exceptions=requests.exceptions))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: False)
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(active=lambda: False, DisplayError=virtual_display.DisplayError))
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: None)

    macro = MagicMock(
        setdat={},
        skipServer=None,
        offline=False,
        stuckPlayers=set(),
        robloxWindow=SimpleNamespace(mx=0, my=0, mw=800, mh=600),
    )
    macro.checkPauseAndWait.return_value = False
    rejoin.appManager.robloxPlayers.return_value = {(42, 1.0)}
    # Plain bools stop MagicMock from recording a child .__bool__() call on every loop tick.
    rejoin.appManager.isAppOpen.return_value = True
    rejoin.appManager.isRobloxPlayerFocused.return_value = True
    rejoin.appManager.isAppFocused.return_value = True
    monkeypatch.setattr(rejoin, "wait_while_paused", lambda: False)
    monkeypatch.setattr(rejoin, "_check", None)
    macro._getRejoinServerLinks.return_value = []
    macro._loadingScreenShowing.side_effect = itertools.cycle([True] + [False] * 5)
    macro._robloxHomeShowing.side_effect = lambda: not joins(now[0])
    macro._detectJoinError.return_value = macro._joinErrorFromDialog.return_value = None
    macro._loadingCard = False
    macro._queuePosition.return_value = None
    macro._finish_rejoin.side_effect = lambda result, **kwargs: result
    return macro, now


def rejoin_once(macro):
    return rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, False, True, False, True)


def messages(macro):
    return [call.args[1] for call in macro.logger.webhook.call_args_list]


def test_an_outage_does_not_use_up_the_tries(monkeypatch):
    macro, now = rejoining(monkeypatch, online=lambda t: t >= 250)

    assert rejoin_once(macro)
    # the failed try, then one once the internet is back
    assert rejoin.appManager.openDeeplink.call_count == 2
    assert rejoin.appManager.quitRobloxPlayers.call_count == 1
    assert sum("Waiting for the internet" in text for text in messages(macro)) == 1
    assert sum("can be reached again" in text for text in messages(macro)) == 1
    assert 250 <= now[0] < 290


def test_a_long_outage_is_waited_out_with_one_message_each_way(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: t >= 3600)

    assert rejoin_once(macro)
    assert sum("Waiting for the internet" in text for text in messages(macro)) == 1
    assert sum("can be reached again" in text for text in messages(macro)) == 1


def test_a_blocked_check_does_not_hold_up_joins_that_work(monkeypatch):
    macro, now = rejoining(monkeypatch, online=lambda t: False, joins=lambda t: t >= 100)

    assert rejoin_once(macro)
    assert rejoin.OFFLINE_JOIN_SECS <= now[0] < rejoin.OFFLINE_JOIN_SECS + 100


def test_with_internet_the_tries_still_run_out(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: True, joins=lambda t: False)

    assert not rejoin_once(macro)
    assert rejoin.appManager.openDeeplink.call_count == 10
    # between tries only, so the last one is left on screen
    assert rejoin.appManager.quitRobloxPlayers.call_count == 9
    assert not any("internet" in text for text in messages(macro))


def test_stop_ends_the_wait(monkeypatch):
    macro, now = rejoining(monkeypatch, online=lambda t: False)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 120)

    assert not rejoin_once(macro)
    assert rejoin.appManager.openDeeplink.call_count == 1
    assert now[0] < 120 + rejoin.OFFLINE_CHECK_SECS


def test_stop_does_not_wait_for_a_hanging_check(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(rejoin, "_check", None)
    monkeypatch.setattr(rejoin, "robloxReachable", lambda: release.wait(30))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: True)
    try:
        assert rejoin._checkRoblox() is False
    finally:
        release.set()


@pytest.mark.parametrize("answers, reachable", [
    ([requests.ConnectionError(), requests.Timeout()], False),
    ([requests.exceptions.ProxyError(), requests.ConnectionError()], False),
    ([requests.ConnectionError(), None], True),  # one address blocked
    ([requests.exceptions.SSLError()], True),  # a filter answered
    ([ValueError("bad proxy setting")], True),
])
def test_offline_means_no_roblox_address_can_be_reached(monkeypatch, answers, reachable):
    def head(url, **kwargs):
        answer = answers.pop(0)
        if answer:
            raise answer

    monkeypatch.setattr(rejoin.requests, "head", head)
    assert rejoin.robloxReachable() is reachable


def app_manager_functions(*wanted, **namespace):
    source = Path(__file__).resolve().parents[1] / "src" / "modules" / "misc" / "appManager.py"
    nodes = [node for node in ast.parse(source.read_text()).body
             if isinstance(node, ast.FunctionDef) and node.name in wanted]
    namespace.setdefault("terminal", terminal)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), namespace)
    return namespace


def quit_roblox(platform, ignores_quit, players=((42, 1.0),), running=((42, 1.0),), holds=(), stop_at=None, clock=None, survives_force=False,
                ignores_term=False, refuses=()):
    """Run appManager.quitRobloxPlayers with a fake Roblox and return what it asked, forced and signalled."""
    sent, processes, now, held = [], set(running), clock if clock is not None else [0], list(holds)

    def gone(pid):
        processes.difference_update({player for player in players if player[0] == pid})

    def run(args, **kwargs):
        sent.append(args)
        if int(args[-1]) in refuses:
            raise TimeoutError("taskkill timed out")
        if not ignores_quit or ("/F" in args and not survives_force):
            gone(int(args[-1]))

    def kill(pid, signum):
        sent.append(["kill", pid, signum])
        if pid in refuses:
            raise PermissionError("not this user's process")
        if not ignores_term or signum == 9:
            gone(pid)

    def sleep(seconds):
        now[0] += seconds

    def application(pid):
        def terminate():
            sent.append(["terminate", pid])
            if not ignores_quit:
                gone(pid)

        return SimpleNamespace(terminate=terminate) if pid in {running_pid for running_pid, _ in processes} else None

    appkit = SimpleNamespace(NSRunningApplication=SimpleNamespace(
        runningApplicationWithProcessIdentifier_=application))
    namespace = app_manager_functions(
        "quitRobloxPlayers",
        sys=SimpleNamespace(platform=platform),
        subprocess=SimpleNamespace(run=run, DEVNULL=-3, CREATE_NO_WINDOW=0, TimeoutExpired=TimeoutError,
                                   SubprocessError=RuntimeError),
        os=SimpleNamespace(kill=kill),
        signal=SimpleNamespace(SIGTERM=15, SIGKILL=9),
        time=SimpleNamespace(monotonic=lambda: now[0], sleep=sleep),
        noteOpenRoblox=lambda: None,
        robloxPlayers=lambda: set(processes),
    )
    with patch.dict(sys.modules, {"AppKit": appkit}):
        namespace["quitRobloxPlayers"](set(players), lambda: held.pop(0) if held else False,
                                       lambda: stop_at is not None and now[0] >= stop_at)
    return sent


QUIT = ["terminate", 42]


@pytest.mark.parametrize("platform, ignores_quit, expected", [
    ("darwin", False, [QUIT]),
    ("darwin", True, [QUIT, ["kill", 42, 15]]),
    ("win32", False, [["taskkill", "/PID", "42"]]),
    ("win32", True, [["taskkill", "/PID", "42"], ["taskkill", "/F", "/PID", "42"]]),
])
def test_roblox_is_asked_to_quit_before_it_is_forced(platform, ignores_quit, expected):
    assert quit_roblox(platform, ignores_quit) == expected


def test_a_roblox_that_survives_sigterm_is_killed():
    assert quit_roblox("darwin", True, ignores_term=True) == [QUIT, ["kill", 42, 15], ["kill", 42, 9]]


def test_a_roblox_opened_beside_the_stuck_one_is_never_asked():
    assert quit_roblox("darwin", True, running={(42, 1.0), (43, 2.0)}) == [QUIT, ["kill", 42, 15]]


@pytest.mark.parametrize("stop_at, forced", [(1, False), (6, True)])
def test_stop_cuts_the_wait_for_roblox_short(stop_at, forced):
    clock = [0]
    # Stop during the wait after asking, then during the wait after forcing
    sent = quit_roblox("win32", True, players=((42, 1.0),), stop_at=stop_at, clock=clock,
                       holds=[False, False, stop_at == 1], survives_force=True)
    assert (["taskkill", "/F", "/PID", "42"] in sent) is forced
    assert clock[0] <= stop_at + 0.25


def test_an_unreadable_session_picks_no_roblox():
    def process(pid):
        raise AssertionError("no process should be looked at")

    psutil = SimpleNamespace(pids=lambda: [1], Process=process, Error=RuntimeError)
    namespace = app_manager_functions(
        "robloxPlayers",
        sys=SimpleNamespace(platform="win32"),
        os=SimpleNamespace(getpid=lambda: 100),
        ROBLOX_EXES=("RobloxPlayerBeta.exe",),
        _sessionIdWin=lambda pid: None,
    )
    with patch.dict(sys.modules, {"psutil": psutil}):
        assert namespace["robloxPlayers"]() == set()


def test_a_roblox_started_since_the_failed_try_is_left_alone():
    # the same pid with a later start time is another process
    assert quit_roblox("darwin", True, running={(42, 2.0), (43, 2.0)}) == []


@pytest.mark.parametrize("leavesPage, signsIn, tries, asked", [
    (10, 200, 2, 1),  # types a password and a code on the next page
    (200, 200, 2, 1),
    (9000, 9000, 10, 10),
])
def test_roblox_stays_open_for_the_user_to_sign_in(monkeypatch, leavesPage, signsIn, tries, asked):
    """The next try closed the Roblox the user was signing in to."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: now[0] >= signsIn and rejoin.appManager.openDeeplink.call_count > 1 and now[0] % 6 == 0
    macro._robloxHomeShowing.side_effect = lambda: now[0] >= signsIn and rejoin.appManager.openDeeplink.call_count == 1
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup" and now[0] < leavesPage)

    assert rejoin_once(macro) is (tries == 2)
    assert rejoin.appManager.openDeeplink.call_count == tries
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0
    assert sum("Please sign in" in text for text in messages(macro)) == asked


def test_find_item_asks_once_and_does_not_wait_for_a_sign_in(monkeypatch):
    """It has no run state, so nothing could stop the wait."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.run = None
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup")

    assert not rejoin_once(macro)
    assert now[0] < 60
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


@pytest.mark.parametrize("display, focusedUntil, paused", [(False, 5, 0), (False, 0, 0), (False, 5, 900), (True, 0, 0)])
def test_signing_in_can_use_another_app(monkeypatch, display, focusedUntil, paused):
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
        active=lambda: display, state=lambda: {"window_ready": True}, DisplayError=OSError))
    monkeypatch.setattr(rejoin, "paused_seconds", lambda: min(max(now[0] - 100, 0), paused))
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: False
    macro._robloxHomeShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup")
    # the second try starts once the first has waited 11 minutes, without the pause
    monkeypatch.setattr(rejoin, "is_stopped", lambda: rejoin.appManager.openDeeplink.call_count > 1)
    opened, looked = [], []
    rejoin.appManager.isAppFocused.side_effect = lambda *_: now[0] < focusedUntil
    rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: now[0] < focusedUntil
    rejoin.appManager.openApp.side_effect = lambda *_: (opened.append(now[0]), True)[1]
    macro._detectJoinError.side_effect = lambda: looked.append(now[0])

    assert not rejoin_once(macro)
    assert len(opened) == (not display and not focusedUntil)  # Roblox is not pulled back in front of it
    assert abs(now[0] - 660 - paused) < 5
    assert bool(looked) == display  # Fuzzy Display goes on reading its own screen
    sent = macro.logger.webhook.call_args_list
    assert "not confirmed" in sent[-1].args[1] and "screen" not in sent[-1].args  # it would show the other app


@pytest.mark.parametrize("asked", [False, True])
def test_messages_after_a_sign_in_wait_have_no_picture(monkeypatch, asked):
    """The user may still be in another app, which the picture would show."""
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._getRejoinServerLinks.return_value = [("private_server_link", "good"), ("backup_server_link", "bad")]
    macro._privateServerDeeplink.side_effect = lambda place, link: "roblox://good" if link == "good" else ""
    macro._loadingScreenShowing.side_effect = lambda: False
    macro._robloxHomeShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: asked and image == "signup")

    assert not rejoin_once(macro)
    for text in ("not confirmed", "Invalid backup server link", "falling back to a public server"):
        sent = next(call.args for call in macro.logger.webhook.call_args_list if text in call.args[1])
        assert ("screen" in sent) != asked, text


def test_a_sign_in_that_replaces_the_loading_screen_is_not_a_join(monkeypatch):
    """The loading screen can go away just before the loop reads the page that replaced it."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup" and now[0] >= 4)

    assert not rejoin_once(macro)
    assert sum("Please sign in" in text for text in messages(macro)) >= 1
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


def test_a_sign_in_seen_only_after_the_loop_is_still_not_a_join(monkeypatch):
    """Nothing in the loop reads the sign-up page before the loading screen counts as a load."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup" and now[0] >= 5)

    assert not rejoin_once(macro)
    assert sum("Please sign in" in text for text in messages(macro)) >= 1
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


def test_a_game_that_loaded_is_still_a_join(monkeypatch):
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "sprinkler" and now[0] >= 4)

    assert rejoin_once(macro)
    assert rejoin.appManager.openDeeplink.call_count == 1
    assert not any("Please sign in" in text for text in messages(macro))


def test_the_block_asks_exactly_once_a_try(monkeypatch):
    """One ask a try, whichever of the loop and the block was the first to see the page."""
    for pageFrom in (4, 5):
        macro, now = rejoining(monkeypatch, online=lambda t: True)
        macro.adjustImage.side_effect = lambda folder, name: name
        macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
        macro._robloxHomeShowing.side_effect = lambda: False
        monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup" and now[0] >= pageFrom)
        askedBeforeEachTry = []
        rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: askedBeforeEachTry.append(
            sum("Please sign in" in text for text in messages(macro)))

        assert not rejoin_once(macro)
        # from t=4 the loop asks, so the block must not ask again; from t=5 only the block sees the page
        assert askedBeforeEachTry[1] == 1, pageFrom


def test_a_try_that_ended_on_the_sign_in_page_sends_no_timeout(monkeypatch):
    """Only a try that waited out its load time reports that the load was not confirmed."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup" and now[0] >= 5)

    assert not rejoin_once(macro)
    # the first try ended on the page, the nine after it each waited out their load time
    assert rejoin.appManager.openDeeplink.call_count == 10
    assert sum("not confirmed" in text for text in messages(macro)) == 9


def test_a_stop_between_the_loop_and_the_block_reads_nothing(monkeypatch):
    """A Stop that lands before the block ends the rejoin without a read or an ask."""
    for stop in (True, False):
        macro, now = rejoining(monkeypatch, online=lambda t: True)
        macro.adjustImage.side_effect = lambda folder, name: name
        loadingReads = []
        macro._loadingScreenShowing.side_effect = lambda: (loadingReads.append(now[0]), 1 <= now[0] < 4)[1]
        macro._robloxHomeShowing.side_effect = lambda: False
        signUpReads = []
        monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: (
            signUpReads.append(now[0]) if image == "signup" else None) or (image == "signup" and now[0] >= 5))
        if stop:
            # the loop's fifth loading read at t=5 is the one that ends it
            monkeypatch.setattr(rejoin, "is_stopped", lambda: len(loadingReads) >= 5)

        assert not rejoin_once(macro)
        assert bool(sum("Please sign in" in text for text in messages(macro))) is not stop
        # the loop reads at t=1 to 4; only the block reads at t=5
        assert (5 in signUpReads) is not stop


def test_the_block_brings_roblox_to_the_front_before_it_reads(monkeypatch):
    """A read of the screen needs Roblox on top; Fuzzy Display reads its own. The wait that
    follows the ask never brings Roblox forward, because the user is busy in another app."""
    # (Roblox focused, Fuzzy Display active, openApp calls made by the time the block asks)
    for focused, fuzzyDisplay, expected in ((True, False, 0), (False, False, 6), (False, True, 0)):
        macro, now = rejoining(monkeypatch, online=lambda t: True)
        macro.adjustImage.side_effect = lambda folder, name: name
        front = [focused]

        def readScreen(found):
            front[0] = focused  # another app takes the front back after each read
            return found

        macro._loadingScreenShowing.side_effect = lambda: readScreen(1 <= now[0] < 4)
        macro._robloxHomeShowing.side_effect = lambda: False
        if fuzzyDisplay:
            monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
                active=lambda: True, DisplayError=OSError, roblox_closed=lambda: False,
                state=lambda: {"window_ready": True}))
        rejoin.appManager.isAppFocused.side_effect = lambda *_: front[0]
        rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: front[0]
        deeplinks = []
        opened = []
        openedBeforeTheAsk = []
        asked = []
        openedDuringTheWait = []
        readsDuringTheWait = []
        rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: deeplinks.append(now[0])

        def openApp(*_):
            front[0] = True
            opened.append(now[0])
            if asked and len(deeplinks) == asked[-1]:
                openedDuringTheWait.append(now[0])
            return True
        rejoin.appManager.openApp.side_effect = openApp

        def webhook(*a, **k):
            if "Please sign in" in a[1]:
                openedBeforeTheAsk.append(len(opened))
                asked.append(len(deeplinks))

        def locate(image, *a, **k):
            if image == "signup" and asked and len(deeplinks) == asked[-1]:
                readsDuringTheWait.append(now[0])
            return readScreen(image == "signup" and now[0] >= 5)

        macro.logger.webhook.side_effect = webhook
        monkeypatch.setattr(rejoin, "locateImageOnScreen", locate)

        assert not rejoin_once(macro)
        # five loop passes, then the block; an unfocused Roblox is brought forward in all six
        assert openedBeforeTheAsk[0] == expected, (focused, fuzzyDisplay)
        # the wait of the try that asked never pulls Roblox back in front of the user
        assert not openedDuringTheWait, (focused, fuzzyDisplay)
        if focused or fuzzyDisplay:
            assert readsDuringTheWait, (focused, fuzzyDisplay)
        else:
            assert not readsDuringTheWait, (focused, fuzzyDisplay)


def test_find_item_ends_when_the_block_is_the_first_to_see_the_page(monkeypatch):
    """It has no run state, so it asks once and ends instead of waiting."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.run = None
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup" and now[0] >= 5)

    assert not rejoin_once(macro)
    assert rejoin.appManager.openDeeplink.call_count == 1
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    assert now[0] < 60
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


def test_a_failed_read_in_the_block_confirms_the_load(monkeypatch):
    """A failed capture is not evidence of the sign-up screen, as in the home check below it."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: False
    failedReads = []

    def locateImage(image, *a, **k):
        if image == "signup" and now[0] >= 5:
            failedReads.append(now[0])
            raise OSError("the capture failed")
        return False

    monkeypatch.setattr(rejoin, "locateImageOnScreen", locateImage)

    assert rejoin_once(macro)
    assert failedReads == [5]


def sign_in_page(monkeypatch, pageFrom=None, pageUntil=None, sprinklerFrom=None, faults=None):
    """A rejoin whose loading splash starts again with every deeplink, as a signed-out Roblox
    replays it, and whose sign-up page is up from pageFrom to pageUntil on the fake clock. The user
    has signed in by then, so Roblox shows its home page until the next deeplink. faults names the
    seconds into a try at which a sign-up read misses the page ("miss") or fails ("raise") instead
    of looking at it."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    tryStarted = [0]
    deeplinks = []
    signUpReads = []

    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] - tryStarted[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: (
        pageUntil is not None and len(deeplinks) == 1 and now[0] >= pageUntil)
    rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: (
        tryStarted.__setitem__(0, now[0]), deeplinks.append(now[0]))

    def locate(image, *a, **k):
        if image == "signup":
            signUpReads.append(now[0])
            fault = (faults or {}).get(now[0] - tryStarted[0])
            if fault == "raise":
                raise OSError("the capture failed")
            if fault == "miss":
                return False
            return (pageFrom is not None and now[0] >= pageFrom
                    and (pageUntil is None or now[0] < pageUntil))
        if image == "sprinkler":
            return sprinklerFrom is not None and now[0] >= sprinklerFrom
        return False

    monkeypatch.setattr(rejoin, "locateImageOnScreen", locate)
    return macro, now, deeplinks, signUpReads


def test_a_page_that_goes_away_ends_the_wait_and_the_next_try_joins(monkeypatch):
    """The user signs in half a minute after the block asked, and the game is behind the page."""
    macro, now, deeplinks, _ = sign_in_page(monkeypatch, pageFrom=5, pageUntil=35, sprinklerFrom=35)

    assert rejoin_once(macro)
    # the block ended its try unconfirmed, so the next try opened a deeplink and joined
    assert len(deeplinks) == 2
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    assert now[0] < 120 # a try that waited would not finish before 600
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


def test_the_block_waits_out_the_sign_in_time_when_the_user_is_away(monkeypatch):
    """No deeplink burst: every try waits out the sign-in time before the next one starts."""
    macro, now, deeplinks, _ = sign_in_page(monkeypatch, pageFrom=5)

    assert not rejoin_once(macro)
    assert len(deeplinks) == 10
    assert min(b - a for a, b in zip(deeplinks, deeplinks[1:])) >= rejoin.SIGN_IN_SECS
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


def test_a_page_that_goes_away_to_a_loading_screen_is_not_a_join(monkeypatch):
    """The block only decides when the try ends; it never confirms the join it rejected."""
    macro, now, deeplinks, _ = sign_in_page(monkeypatch, pageFrom=5, pageUntil=35)
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4 or now[0] >= 35
    quits = []
    rejoin.appManager.quitRobloxPlayers.side_effect = lambda *a, **k: quits.append(now[0])

    assert not rejoin_once(macro)
    assert len(deeplinks) > 1 # the try that saw the page ended unconfirmed
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    # later tries never see a page, so they may close Roblox; the try that saw it must not have
    assert not quits or min(quits) > deeplinks[1] >= 35


def test_stop_during_the_wait_sends_nothing(monkeypatch):
    """A Stop inside the wait ends it on the next pass, with no deeplink and no further read."""
    macro, now, deeplinks, signUpReads = sign_in_page(monkeypatch, pageFrom=5)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 100)
    sent = []
    macro.logger.webhook.side_effect = lambda *a, **k: sent.append(a[1])

    assert not rejoin_once(macro)
    assert len(deeplinks) == 1
    assert sum("Please sign in" in text for text in sent) == 1
    # one wait step after the Stop on the fake clock, which only moves when the code sleeps,
    # and no read of the screen at or after the Stop
    assert 100 <= now[0] <= 102
    assert max(signUpReads) < 100


def test_a_pause_during_the_wait_does_not_use_up_the_sign_in_time(monkeypatch):
    """A pause holds the wait open: the user still gets the whole SIGN_IN_SECS."""
    macro, now, deeplinks, _ = sign_in_page(monkeypatch, pageFrom=5)
    pausedFrom, pausedUntil = 100, 250

    def sleep(seconds):
        remaining = seconds
        while remaining > 0:
            now[0] += min(0.05, remaining)
            if not (pausedFrom <= now[0] < pausedUntil):
                remaining -= min(0.05, remaining)

    monkeypatch.setattr(rejoin, "time", SimpleNamespace(time=lambda: now[0], sleep=sleep))
    monkeypatch.setattr(rejoin, "paused_seconds", lambda: max(0.0, min(now[0], pausedUntil) - pausedFrom))

    assert not rejoin_once(macro)
    waitWithoutThePause = deeplinks[1] - deeplinks[0] - (pausedUntil - pausedFrom)
    # the full SIGN_IN_SECS, and nowhere near twice it
    assert waitWithoutThePause >= rejoin.SIGN_IN_SECS
    assert waitWithoutThePause < 2 * rejoin.SIGN_IN_SECS


def test_an_interrupt_inside_the_block_is_not_swallowed(monkeypatch):
    """InterruptRequested is an Exception, so the block's bare except would turn it into 'no page'."""
    assert issubclass(rejoin.InterruptRequested, Exception)
    for readNumber in (1, 2): # the block's first read, then its first read of the wait
        macro, now = rejoining(monkeypatch, online=lambda t: True)
        macro.adjustImage.side_effect = lambda folder, name: name
        macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
        macro._robloxHomeShowing.side_effect = lambda: False
        blockReads = []

        def locate(image, *a, **k):
            if image != "signup":
                return False
            if now[0] >= 5:
                blockReads.append(now[0])
                if len(blockReads) == readNumber:
                    raise rejoin.InterruptRequested(1)
                return True
            return False

        monkeypatch.setattr(rejoin, "locateImageOnScreen", locate)
        with pytest.raises(rejoin.InterruptRequested):
            rejoin_once(macro)
        assert len(blockReads) == readNumber


def test_a_pause_longer_than_the_grace_does_not_scan_for_a_stale_join_error(monkeypatch):
    """The sign-in wait moves every deadline the loop's own sleep moves."""
    # (the user leaves Roblox at, the 30 s pause is measured from)
    for awayFrom, pausedAt in ((1002, 1003), (1006, 1007)):
        macro, now = rejoining(monkeypatch, online=lambda t: True)
        now[0] = 1000  # a real timestamp, as it is for every try after the first
        macro.adjustImage.side_effect = lambda folder, name: name
        macro._loadingScreenShowing.side_effect = lambda: False
        homeReads, scans = [], []
        macro._robloxHomeShowing.side_effect = lambda: (homeReads.append(now[0]), False)[1]
        macro._detectJoinError.side_effect = lambda: (scans.append(now[0]), None)[1]
        monkeypatch.setattr(rejoin, "paused_seconds", lambda: 30 if now[0] >= pausedAt else 0)
        for name in ("isAppFocused", "isRobloxPlayerFocused"):
            getattr(rejoin.appManager, name).side_effect = lambda *_: not (awayFrom <= now[0] < 1008)
        monkeypatch.setattr(rejoin, "locateImageOnScreen",
                            lambda image, *a, **k: image == "signup" and now[0] < 1005)
        deeplinks = []
        rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: deeplinks.append(now[0])
        monkeypatch.setattr(rejoin, "is_stopped", lambda: len(deeplinks) > 1)

        assert not rejoin_once(macro)
        # the page went away during the pause, so the loop looks for a join error and for home
        assert scans and homeReads, (awayFrom, scans[:3], homeReads[:3])
        # the 5 s settle window and the 5 s before home must pass without the pause counting
        assert min(homeReads) >= 1000 + 30 + 6, (awayFrom, homeReads[:3])
        if awayFrom > 1005:
            # a scan taken before the pause keeps its 2 s spacing after it
            assert scans[0] == 1005, scans[:3]
            assert min(scans[1:]) >= 1005 + 30 + 2, scans[:4]
        else:
            # no scan before the pause, so the first one comes after the settle window has passed
            assert min(scans) >= 1005 + 30, (awayFrom, scans[:3])


def test_the_loop_waits_for_the_user_without_reading_when_the_player_is_not_in_front(monkeypatch):
    """isAppFocused can go stale on macOS, so the sign-in wait asks about the player instead."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    loadingReads = []
    macro._loadingScreenShowing.side_effect = lambda: (loadingReads.append(now[0]), False)[1]
    macro._robloxHomeShowing.side_effect = lambda: False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "signup")
    # isAppFocused keeps saying Roblox is in front, as it can on a Mac
    rejoin.appManager.isAppFocused.side_effect = lambda *_: True
    rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: False

    assert not rejoin_once(macro)
    # every try asks at once and then leaves the user alone: one read, and Roblox is never pulled forward
    assert len(loadingReads) == 10
    assert sum("Please sign in" in text for text in messages(macro)) == 10
    assert rejoin.appManager.openApp.call_count == 0


def test_the_block_and_the_wait_ask_whether_the_roblox_player_is_in_front(monkeypatch):
    """The block brings Roblox forward for its own read; the wait that follows neither reads
    nor brings anything forward while the player is in another app."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    tryStarted = [0]
    opened, reads, deeplinks = [], [], []
    front = [False]
    rejoin.appManager.openApp.side_effect = lambda *_: (opened.append(now[0]), front.__setitem__(0, True), True)[-1]
    rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: (
        tryStarted.__setitem__(0, now[0]), deeplinks.append(now[0]))
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] - tryStarted[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: False
    rejoin.appManager.isAppFocused.side_effect = lambda *_: True  # stale on a Mac, as it can be
    rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: front[0]

    def locate(image, *a, **k):
        if image == "signup":
            reads.append(now[0])
            front[0] = False  # the user goes back to the other app
        # only the block's read, the one that ends each try, is looking at the sign-up page
        return image == "signup" and now[0] - tryStarted[0] == 5
    monkeypatch.setattr(rejoin, "locateImageOnScreen", locate)

    assert not rejoin_once(macro)
    assert len(deeplinks) == 10
    for start, end in zip(deeplinks, deeplinks[1:] + [now[0]]):
        tryReads = [t for t in reads if start <= t < end]
        tryOpened = [t for t in opened if start <= t < end]
        # the loop and the block read within seconds of the deeplink; the wait reads nothing
        assert tryReads and max(tryReads) - start <= 6, (start, tryReads)
        # Roblox is brought forward once, for the block's own read, and never for the wait
        assert len(tryOpened) == 1 and tryOpened[0] <= max(tryReads), (start, tryOpened, tryReads)


def watcher_finishes_on_prompt(macro):
    ready = threading.Event()
    watched = []

    def watch(loaded, finished, joinLog):
        watched.append(loaded)
        ready.set()

    def webhook(title, text, *args, **kwargs):
        if "Please sign in" in text:
            assert ready.wait(5)
            watched[0].set()

    macro._watchLoadingScreen.side_effect = watch
    macro.logger.webhook.side_effect = webhook


@pytest.mark.parametrize("watch, skipAt", [(False, 12), (True, 12), (True, 5)])
def test_skip_during_sign_in_opens_the_backup_at_once(monkeypatch, watch, skipAt):
    macro, now, links, reads = sign_in_page(monkeypatch, pageFrom=4 if watch else 5)
    if watch:
        watcher_finishes_on_prompt(macro)
        rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: now[0] < 5
    macro.skipServer = SimpleNamespace(value=0)
    macro._getRejoinServerLinks.return_value = [("private_server_link", "primary"), ("fallback_private_server_link_1", "backup")]
    macro._privateServerDeeplink.side_effect = lambda place, link: link
    sleep = rejoin.time.sleep

    def skip(seconds):
        sleep(seconds)
        if now[0] == skipAt:
            assert macro.skipServer.value == -1
            macro.skipServer.value = 1

    monkeypatch.setattr(rejoin.time, "sleep", skip)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(links) > 1)
    assert not rejoin_once(macro)
    assert links == [0, skipAt]
    assert [c.args[0] for c in rejoin.appManager.openDeeplink.call_args_list] == ["primary", "backup"]
    assert sum("skipped by Discord" in text for text in messages(macro)) == 1
    assert max(reads) < skipAt
    rejoin.appManager.quitRobloxPlayers.assert_not_called()
    rejoin.appManager.openApp.assert_not_called()


def test_skip_after_the_last_signup_check_is_not_overwritten(monkeypatch):
    macro, now, links, _ = sign_in_page(monkeypatch)
    macro.skipServer = SimpleNamespace(value=0)
    macro._getRejoinServerLinks.return_value = [("primary", "primary"), ("backup", "backup")]
    macro._privateServerDeeplink.side_effect = lambda place, link: link
    sleep = rejoin.time.sleep

    def skip(seconds):
        sleep(seconds)
        if now[0] == 6 and macro.skipServer.value == -1:
            macro.skipServer.value = 1

    monkeypatch.setattr(rejoin.time, "sleep", skip)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(links) > 1)
    assert not rejoin_once(macro)
    assert links == [0, 6] and rejoin.appManager.openDeeplink.call_args.args[0] == "backup"
    rejoin.appManager.quitRobloxPlayers.assert_not_called()


@pytest.mark.parametrize("pendingAt", ["skip notice", "backup notice"])
def test_new_skip_on_the_backup_is_not_cleared_with_the_first(monkeypatch, pendingAt):
    macro, now, links, _ = sign_in_page(monkeypatch, pageFrom=5)
    macro.skipServer = SimpleNamespace(value=0)
    macro._getRejoinServerLinks.return_value = [(key, key) for key in ("primary", "backup", "last")]
    macro._privateServerDeeplink.side_effect = lambda place, link: link

    def webhook(title, text, *args, **kwargs):
        if "Please sign in" in text or (pendingAt == "backup notice" and text.endswith(": backup")):
            assert macro.skipServer.value == -1
            macro.skipServer.value = 1
        elif pendingAt == "skip notice" and "skipped by Discord" in text and messages(macro).count(text) == 1:
            # Simulate a second writer already in flight when the first request was taken.
            macro.skipServer.value = 1

    macro.logger.webhook.side_effect = webhook
    opened = []

    def launch(link, cancelled):
        if not cancelled():
            links.append(now[0])
            opened.append(link)

    rejoin.appManager.openDeeplink.side_effect = launch
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(links) > 1)
    assert not rejoin_once(macro)
    assert opened == ["primary", "last"] and links == [0, 5]
    assert sum("skipped by Discord" in text for text in messages(macro)) == 2
    rejoin.appManager.quitRobloxPlayers.assert_not_called()


@pytest.mark.parametrize("pageFrom", [4, 5])
def test_resume_waits_to_restore_fullscreen_while_signing_in_elsewhere(monkeypatch, pageFrom):
    from modules.macro import core

    macro, now, links, _ = sign_in_page(monkeypatch, pageFrom=pageFrom)
    if pageFrom == 4:
        watcher_finishes_on_prompt(macro)
    monkeypatch.setattr(core, "appManager", rejoin.appManager)
    monkeypatch.setattr(core, "virtual_display", rejoin.virtual_display)
    rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: now[0] < 6 or now[0] >= 10
    sleep = rejoin.time.sleep
    fullscreen = []
    macro.setRobloxWindowInfo.side_effect = lambda setYOffset, **kw: setYOffset and fullscreen.append(now[0])

    def resume(seconds):
        sleep(seconds)
        if now[0] in (7, 10):
            core.macro._redetect_y_offset_after_resume(macro)

    monkeypatch.setattr(rejoin.time, "sleep", resume)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 12)
    assert not rejoin_once(macro)
    assert links == [0] and fullscreen == [10]


@pytest.mark.parametrize("lateSwitch", [False, True])
def test_a_later_timeout_does_not_send_another_app(monkeypatch, lateSwitch):
    macro, now, links, _ = sign_in_page(monkeypatch, pageFrom=5, pageUntil=6)
    timeout = 90 if sys.platform == "win32" else 60
    macro._loadingScreenShowing.side_effect = lambda: len(links) == 1 and 1 <= now[0] < 4
    rejoin.appManager.isAppFocused.return_value = True  # macOS can still report Roblox
    rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: (
        now[0] < 6 or (lateSwitch and len(links) == 2 and now[0] - links[-1] < timeout))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(links) > 2)
    assert not rejoin_once(macro)
    notices = [c.args for c in macro.logger.webhook.call_args_list if "not confirmed" in c.args[1]]
    assert len(notices) == 1 and "screen" not in notices[0]


def test_stop_on_the_prompt_pass_does_not_activate_after_the_watcher(monkeypatch):
    macro, now, links, reads = sign_in_page(monkeypatch, pageFrom=4)
    watcher_finishes_on_prompt(macro)
    for name in ("isRobloxPlayerFocused", "isAppFocused"):
        getattr(rejoin.appManager, name).side_effect = lambda *_: now[0] < 5
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 5)
    assert not rejoin_once(macro)
    assert links == [0] and max(reads) == 4 and macro._loadWatchFinished.is_set()
    rejoin.appManager.openApp.assert_not_called()


def test_stop_during_home_focus_query_does_not_activate(monkeypatch):
    macro, now, links, _ = sign_in_page(monkeypatch)
    stopped = [False]

    def focused(*args):
        if now[0] >= 5 and macro._loadWatchFinished.is_set():
            stopped[0] = True
            return False
        return True

    rejoin.appManager.isAppFocused.side_effect = focused
    monkeypatch.setattr(rejoin, "is_stopped", lambda: stopped[0])
    assert not rejoin_once(macro)
    assert links == [0] and stopped[0]
    rejoin.appManager.openApp.assert_not_called()


def test_a_disconnect_after_switching_apps_sends_no_picture(monkeypatch):
    macro, now, links, _ = sign_in_page(monkeypatch, pageFrom=5, pageUntil=6)
    macro._loadingScreenShowing.side_effect = lambda: len(links) == 1 and 1 <= now[0] < 4
    locate = rejoin.locateImageOnScreen

    def capture(name, *args, **kwargs):
        if name == "disconnect" and len(links) == 2:
            rejoin.appManager.isRobloxPlayerFocused.return_value = False
            return True
        return locate(name, *args, **kwargs)

    monkeypatch.setattr(rejoin, "locateImageOnScreen", capture)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(links) > 2)
    assert not rejoin_once(macro)
    notices = [c.args for c in macro.logger.webhook.call_args_list if "disconnected" in c.args[1]]
    assert len(notices) == 1 and "screen" not in notices[0]


@pytest.mark.parametrize("image", ["signup", "sprinkler", "disconnect"])
def test_capture_failures_in_the_poll_do_not_end_sign_in(monkeypatch, image):
    macro, now, links, reads = sign_in_page(monkeypatch, pageFrom=1)
    macro._loadingScreenShowing.side_effect = lambda: False
    locate = rejoin.locateImageOnScreen

    def capture(name, *args, **kwargs):
        if name == image and now[0] in (1, 6, 7, 8):
            raise OSError("capture failed")
        return locate(name, *args, **kwargs)

    monkeypatch.setattr(rejoin, "locateImageOnScreen", capture)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 15)
    assert not rejoin_once(macro)
    assert links == [0] and reads[-1] == 14
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    rejoin.appManager.quitRobloxPlayers.assert_not_called()


@pytest.mark.parametrize("when", [2, 5, 6])
@pytest.mark.parametrize("error", [rejoin.InterruptRequested, virtual_display.DisplayWaitStopped])
def test_control_errors_are_not_bad_frames(monkeypatch, when, error):
    macro, now, _, _ = sign_in_page(monkeypatch, pageFrom=4)
    locate = rejoin.locateImageOnScreen
    pending = error(1)

    def capture(name, *args, **kwargs):
        if name == "signup" and now[0] == when:
            raise pending
        return locate(name, *args, **kwargs)

    monkeypatch.setattr(rejoin, "locateImageOnScreen", capture)
    with pytest.raises(error) as raised:
        rejoin_once(macro)
    assert raised.value is pending


def test_stop_during_the_watcher_allowance_does_not_activate_or_read(monkeypatch):
    macro, now, deeplinks, reads = sign_in_page(monkeypatch, pageFrom=4)
    watcher_finishes_on_prompt(macro)
    rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: now[0] < 5
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 10)

    assert not rejoin_once(macro)
    assert now[0] == 10 and deeplinks == [0]
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    assert max(reads) == 4
    rejoin.appManager.openApp.assert_not_called()


@pytest.mark.parametrize("load", ["splash", "sprinkler", "watcher"])
@pytest.mark.parametrize("fault", ["miss", "raise"])
def test_a_bad_handoff_read_does_not_confirm_an_established_sign_in(monkeypatch, load, fault):
    sprinkler = 5 if load == "sprinkler" else None
    macro, now, deeplinks, reads = sign_in_page(monkeypatch, pageFrom=4, sprinklerFrom=sprinkler, faults={5: fault})
    if load != "splash":
        macro._loadingScreenShowing.side_effect = lambda: False
    if load == "watcher":
        watcher_finishes_on_prompt(macro)
    macro.lastJoinLoaded = False
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 15)

    assert not rejoin_once(macro)
    assert not macro.lastJoinLoaded
    assert 5 in reads and 6 in reads
    assert deeplinks == [0]
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    rejoin.appManager.quitRobloxPlayers.assert_not_called()


def test_handoff_failure_is_not_one_of_two_clean_misses(monkeypatch):
    macro, now, deeplinks, reads = sign_in_page(monkeypatch, pageFrom=4, pageUntil=5, faults={5: "raise"})
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(deeplinks) > 1)

    assert not rejoin_once(macro)
    assert reads[-3:] == [5, 6, 7]
    assert deeplinks == [0, 7]


@pytest.mark.parametrize("backAt, paused", [(None, 0), (100, 0), (100, 30)])
def test_the_block_does_not_end_a_sign_in_allowance_the_watcher_cut_short(monkeypatch, backAt, paused):
    """The loading watcher can finish while the loop's sign-in allowance is still open."""
    macro, now, deeplinks, reads = sign_in_page(monkeypatch, pageFrom=4)
    watcher_finishes_on_prompt(macro)
    for name in ("isAppFocused", "isRobloxPlayerFocused"):
        getattr(rejoin.appManager, name).side_effect = lambda *_: now[0] < 5 or (backAt is not None and now[0] >= backAt)
    opened = []
    rejoin.appManager.openApp.side_effect = lambda *_: (opened.append(now[0]), True)[1]
    monkeypatch.setattr(rejoin, "paused_seconds", lambda: min(max(now[0] - 10, 0), paused))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(deeplinks) > 1 or now[0] > 1500)

    assert not rejoin_once(macro)
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    # A watcher verdict neither cancels nor renews the loop's allowance.
    deadline = (90 if sys.platform == "win32" else 60) + rejoin.SIGN_IN_SECS + paused
    assert deeplinks == [0, deadline]
    until = deadline if backAt is None else backAt
    assert not [t for t in opened if 4 < t < until]
    assert not [t for t in reads if 4 < t < until]
    if backAt is not None:
        assert min(t for t in reads if t > 4) < backAt + 10


@pytest.mark.parametrize("pageInView", [False, True])
@pytest.mark.parametrize("forwardAt", [None, 7])
def test_a_refused_activation_does_not_close_a_loaded_game(monkeypatch, forwardAt, pageInView):
    """Windows can refuse to bring Roblox forward while the user is in another window."""
    macro, now, deeplinks, reads = sign_in_page(monkeypatch, pageFrom=5 if pageInView else None)
    forward = lambda *_: forwardAt is not None and now[0] >= forwardAt
    rejoin.appManager.isAppFocused.side_effect = forward
    rejoin.appManager.isRobloxPlayerFocused.side_effect = forward
    rejoin.appManager.openApp.side_effect = forward
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(deeplinks) > 1)

    assert rejoin_once(macro) is not pageInView
    assert deeplinks[1:] == ([deeplinks[1]] if pageInView else [])
    # the loading screen is gone at 5: read as soon as Roblox is in front, or after the fifth refusal
    assert min(t for t in reads if t > 5) == (forwardAt or 9)
    assert sum("Please sign in" in text for text in messages(macro)) == pageInView
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0

def test_a_read_that_misses_the_page_does_not_end_the_wait(monkeypatch):
    """A page that stays up can be missed by the template; only two misses in a row end the wait."""
    macro, now, deeplinks, _ = sign_in_page(
        monkeypatch, pageFrom=5, faults={second: "miss" for second in range(6, 700, 2)})

    assert not rejoin_once(macro)
    assert len(deeplinks) == 10
    assert min(b - a for a, b in zip(deeplinks, deeplinks[1:])) >= rejoin.SIGN_IN_SECS
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


def test_a_failed_read_of_the_page_does_not_end_the_wait(monkeypatch):
    """A failed capture says nothing about the page, so the wait goes on to its deadline."""
    macro, now, deeplinks, _ = sign_in_page(
        monkeypatch, pageFrom=5, faults={second: "raise" for second in range(6, 700)})

    assert not rejoin_once(macro)
    assert len(deeplinks) == 10
    assert min(b - a for a, b in zip(deeplinks, deeplinks[1:])) >= rejoin.SIGN_IN_SECS
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


def test_two_reads_that_miss_the_page_end_the_wait(monkeypatch):
    """The wait ends on the read after the one that found the page gone."""
    macro, now, deeplinks, signUpReads = sign_in_page(monkeypatch, pageFrom=5, pageUntil=35)

    rejoin_once(macro)
    # the page is gone from 35, so the read at 35 misses it and the one at 36 ends the wait
    assert signUpReads.count(35) == 1
    assert deeplinks[1] == 36


def test_the_block_reads_the_loop_s_region_and_threshold(monkeypatch):
    """The block reads the sign-up page exactly where and as strictly as the loop does."""
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 4
    macro._robloxHomeShowing.side_effect = lambda: False
    macro.robloxWindow = SimpleNamespace(mx=100, my=200, mw=800, mh=600)
    reads = []

    def locate(image, *a, **k):
        if image == "signup":
            reads.append(a)
        return image == "signup" and now[0] >= 5

    monkeypatch.setattr(rejoin, "locateImageOnScreen", locate)

    assert not rejoin_once(macro)
    assert reads
    # mx + mw/4, my + mh/3, mw/2, mh*2/3, and the loop's 0.7 threshold
    assert all(args == (300.0, 400.0, 400.0, 400.0, 0.7) for args in reads)


@pytest.mark.parametrize("pageFrom", [4, 5])
def test_the_password_page_does_not_end_the_wait(monkeypatch, pageFrom):
    """Leaving the sign-up page is not yet a sign-in: the password and the code come after it."""
    macro, now, links, _ = sign_in_page(monkeypatch, pageFrom=pageFrom, pageUntil=10)
    macro._robloxHomeShowing.side_effect = lambda: len(links) == 1 and now[0] >= 200
    macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] - links[-1] < 4

    assert rejoin_once(macro)
    assert links == [0, 201]
    assert sum("Please sign in" in text for text in messages(macro)) == 1
    rejoin.appManager.quitRobloxPlayers.assert_not_called()


@pytest.mark.parametrize("front", [True, False])
@pytest.mark.parametrize("found", ["join loop", "after loading", "at the hive"])
def test_a_join_error_only_sends_a_picture_of_roblox(monkeypatch, found, front):
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro._applyJoinError.side_effect = lambda *args: rejoin.RejoinMixin._applyJoinError(macro, *args)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: rejoin.appManager.openDeeplink.call_count > 1)
    if found == "at the hive":
        monkeypatch.setattr(rejoin, "acquire_hive", lambda *args, **kwargs: (0, "no hive"))

    def read(*_):
        # the text takes seconds to read, long enough to switch to another app
        rejoin.appManager.isRobloxPlayerFocused.return_value = front
        return {"code": "279", "reason": "connection failure", "action": "retry"}

    if found == "join loop":
        macro._loadingScreenShowing.side_effect = lambda: False
        macro._detectJoinError.side_effect = read
    else:
        macro._joinErrorFromDialog.side_effect = read
    assert not rejoin.RejoinMixin._rejoin(
        macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, found == "at the hive", True, False, True)
    sent = [call for call in macro.logger.webhook.call_args_list if call.args[0] == "Join error 279"]
    assert len(sent) == 1 and sent[0].kwargs == {"ping_category": "ping_disconnects"}
    assert sent[0].args[3] == ("screen" if front else None)


def app_function(name):
    """A nested function or the resume block of the app process, which can't be imported without the window."""
    source = (Path(__file__).parents[1] / "src/modules/app.py").read_text(encoding="utf-8")
    return next(node for node in ast.walk(ast.parse(source)) if (
        isinstance(node, ast.FunctionDef) and node.name == name
        or isinstance(node, ast.If) and ast.get_source_segment(source, node.test) == name))


def resume_in_the_app(pending, display=False):
    """What the app process does on its first pass after a resume."""
    block = app_function("run_value != prevRunState and not resumeHeld")
    loop = ast.parse("for _ in range(1): pass")
    loop.body[0].body = [block]
    app = MagicMock()
    app.active.return_value = display
    env = dict(run=SimpleNamespace(value=2), run_value=2, prevRunState=6, resumeHeld=False, signInPending=pending,
               virtual_display=SimpleNamespace(active=app.active, prepare_window=app.prepare, command=app.command,
                                               DisplayError=virtual_display.DisplayError,
                                               DisplayWaitStopped=virtual_display.DisplayWaitStopped),
               appManager=app, logger=app.logger, showRunState=app.showRunState)
    exec(compile(loop, "app.py", "exec"), env)
    assert env["prevRunState"] == 2 and app.logger.webhook.call_args.args[0] == "Macro Resumed"
    return app


@pytest.mark.parametrize("pending, display, opened", [(1, False, 0), (0, False, 1), (1, True, 1), (0, True, 1)])
def test_a_resume_in_the_app_leaves_the_user_to_sign_in(pending, display, opened):
    app = resume_in_the_app(SimpleNamespace(value=pending), display)
    assert app.openApp.call_count == opened
    assert app.prepare.call_count == display


@pytest.mark.parametrize("pageFrom", [4, 5])
def test_resuming_during_a_sign_in_takes_neither_the_screen_nor_f11(monkeypatch, pageFrom):
    """Both processes act on a resume: the app opened Roblox, and then the macro saw it in front and pressed F11."""
    from modules.macro import core

    macro, now, links, _ = sign_in_page(monkeypatch, pageFrom=pageFrom)
    pending = macro.signInPending = SimpleNamespace(value=0)  # the app keeps this one
    monkeypatch.setattr(core, "appManager", rejoin.appManager)
    monkeypatch.setattr(core, "virtual_display", rejoin.virtual_display)
    front = [True]
    opened, fullscreen = [], []
    rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: front[0]
    macro.setRobloxWindowInfo.side_effect = lambda setYOffset, **kw: setYOffset and fullscreen.append(now[0])
    sleep = rejoin.time.sleep

    def resume(seconds):
        sleep(seconds)
        if now[0] == 7:
            front[0] = False
            if resume_in_the_app(pending).openApp.called:
                opened.append(now[0])
                front[0] = True
            core.macro._redetect_y_offset_after_resume(macro)

    monkeypatch.setattr(rejoin.time, "sleep", resume)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 12)
    assert not rejoin_once(macro)
    assert links == [0] and not opened and not fullscreen
    rejoin.appManager.openApp.assert_not_called()


@pytest.mark.parametrize("ending", ["the next try", "Stop", "an exception"])
def test_the_app_is_told_when_the_sign_in_wait_ends(monkeypatch, ending):
    macro, now, links, _ = sign_in_page(monkeypatch, pageFrom=5, pageUntil=20)
    pending = macro.signInPending = SimpleNamespace(value=0)
    for name in ("_rejoin", "_finish_rejoin"):
        setattr(macro, name, getattr(rejoin.RejoinMixin, name).__get__(macro))
    seen = {}
    sleep = rejoin.time.sleep

    def watch(seconds):
        seen[now[0]] = bool(pending.value)
        sleep(seconds)
        if ending == "an exception" and now[0] == 15:
            raise KeyboardInterrupt

    monkeypatch.setattr(rejoin.time, "sleep", watch)
    if ending == "Stop":
        monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 15)
    if ending == "an exception":
        with pytest.raises(KeyboardInterrupt):
            rejoin.RejoinMixin.rejoin(macro, claimHive=False)
    else:
        assert rejoin.RejoinMixin.rejoin(macro, claimHive=False) is (ending == "the next try")
    assert not seen[4] and seen[5] and seen[14]
    assert not pending.value
    if ending == "the next try":
        assert not seen[links[1] + 1]


def test_the_macro_process_shares_its_sign_in_wait_with_the_app(monkeypatch):
    """Follow the value from the app through the start of the macro process into the macro object."""
    import inspect
    import modules.macro as macroModule
    from modules import macro_loop
    from modules.macro import core

    pending = SimpleNamespace(value=1)  # left by a macro that was stopped during a sign-in
    started = []
    env = MagicMock()
    env.multiprocessing.Process.side_effect = lambda **kwargs: (started.append(kwargs), MagicMock(pid=1))[1]
    start = app_function("startMacroProcess")
    start.body = [node for node in start.body if not isinstance(node, ast.Nonlocal)]
    names = {node.id for node in ast.walk(start) if isinstance(node, ast.Name)} - {"str", "OSError"}
    scope = {name: getattr(env, name) for name in names}
    scope.update(signInPending=pending, quitRequested=[], sys=SimpleNamespace(platform="win32"))
    exec(compile(ast.Module(body=[start], type_ignores=[]), "app.py", "exec"), scope)
    scope["startMacroProcess"]()
    assert pending.value == 0

    class Built(Exception):
        pass

    def build(*args):
        bound.update(inspect.signature(core.macro).bind(*args).arguments)
        raise Built

    bound = {}
    monkeypatch.setattr(macroModule, "macro", build)
    for name in ("start_hang_watchdog", "take_interrupt", "startPlanterClock"):
        monkeypatch.setattr(macro_loop, name, lambda *args: None)
    monkeypatch.setattr(macro_loop.app_log, "setQueue", lambda queue: None)
    with pytest.raises(Built):
        macro_loop.macro(*started[0]["args"][1:])
    assert bound["signInPending"] is pending and bound["skipServer"] is env.skipServer

    macro = core.macro.__new__(core.macro)
    monkeypatch.setattr(core.settingsManager, "loadMacroProfile", MagicMock(side_effect=Built))
    with pytest.raises(Built):
        macro.__init__(None, None, None, signInPending=pending)
    assert macro.signInPending is pending
    # /finditem builds a macro without the app's shared values
    with pytest.raises(Built):
        macro.__init__(None, None, None)
    assert macro.signInPending.value == 0


@pytest.mark.parametrize("lostIn", ["dialog scan", "sign-up page", "home"])
@pytest.mark.parametrize("back", [True, False])
def test_a_moment_without_the_fuzzy_display_window_does_not_end_the_join(monkeypatch, lostIn, back):
    """Roblox recreates its window during a join. It can be back before the join asks about it again."""
    macro, now, links, _ = sign_in_page(monkeypatch)
    window = [True]
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
        active=lambda: True, state=lambda: {"window_ready": window[0]}, roblox_closed=lambda: False,
        DisplayError=virtual_display.DisplayError, DisplayWaitStopped=virtual_display.DisplayWaitStopped))
    if lostIn == "dialog scan":
        macro._loadingScreenShowing.side_effect = lambda: 1 <= now[0] < 6
    lost = []

    def lose(value=None):
        at = {"dialog scan": 5, "sign-up page": 5, "home": 6}[lostIn]
        if now[0] == at and not lost:
            lost.append(now[0])
            window[0] = back
            raise virtual_display.DisplayError("Roblox has no verified game area on Fuzzy Display.")
        return value

    if lostIn == "dialog scan":
        macro._detectJoinError.side_effect = lose
    elif lostIn == "home":
        macro._robloxHomeShowing.side_effect = lambda: lose(False)
    else:
        monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: lose(False) if image == "signup" else False)
    sleep = rejoin.time.sleep
    monkeypatch.setattr(rejoin.time, "sleep", lambda seconds: (sleep(seconds), window.__setitem__(0, True)))

    assert rejoin_once(macro)
    assert lost and links == [0]


def test_a_failed_fuzzy_display_still_ends_the_sign_in_wait(monkeypatch):
    macro, now, _, _ = sign_in_page(monkeypatch, pageFrom=5)
    failure = virtual_display.DisplayError("Fuzzy Display stopped responding. Restart the macro.")

    def state():
        if now[0] >= 10:
            raise failure
        return {"window_ready": True}

    locate = rejoin.locateImageOnScreen
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: state() and locate(*a, **k))
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
        active=lambda: True, state=state, roblox_closed=lambda: False,
        DisplayError=virtual_display.DisplayError, DisplayWaitStopped=virtual_display.DisplayWaitStopped))
    with pytest.raises(virtual_display.DisplayError) as raised:
        rejoin_once(macro)
    assert raised.value is failure and now[0] == 10


@pytest.mark.parametrize("frontAfter, readAt", [(0, 5), (1, 6), (None, 24)])
def test_the_page_is_read_once_roblox_is_in_front_and_not_only_promised(monkeypatch, frontAfter, readAt):
    """macOS reports that it brought Roblox forward before it has, and also when it refuses."""
    macro, now, links, reads = sign_in_page(monkeypatch)
    openedAt = []
    rejoin.appManager.openApp.side_effect = lambda *_: (openedAt.append(now[0]), True)[1]
    rejoin.appManager.isRobloxPlayerFocused.side_effect = lambda *_: now[0] < 5 or (
        frontAfter is not None and bool(openedAt) and now[0] >= openedAt[0] + frontAfter)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(links) > 1)

    assert rejoin_once(macro)
    assert openedAt[0] == 5
    # a refusal gets five tries of three seconds each before the screen is read as it is
    assert [t for t in reads if t > 4] == [readAt] and links == [0]


@pytest.mark.parametrize("where, stopAt", [("join loop", 2), ("after loading", 5)])
def test_stop_while_roblox_comes_to_the_front_asks_nothing(monkeypatch, where, stopAt):
    macro, now, links, reads = sign_in_page(monkeypatch, pageFrom=stopAt)
    stopped = []
    front = lambda *_: now[0] < stopAt or bool(stopped)
    if where == "join loop":
        rejoin.appManager.isAppFocused.side_effect = front
    else:
        rejoin.appManager.isRobloxPlayerFocused.side_effect = front
    rejoin.appManager.openApp.side_effect = lambda *_: (stopped.append(now[0]), True)[1]
    monkeypatch.setattr(rejoin, "is_stopped", lambda: bool(stopped))

    assert not rejoin_once(macro)
    assert stopped == [stopAt] and links == [0] and max(reads) < stopAt
    assert not any("Please sign in" in text for text in messages(macro))


@pytest.mark.parametrize("holds, expected", [([True], []), ([False, True], []), ([False, False, True], [QUIT])])
def test_stop_leaves_roblox_open(holds, expected):
    assert quit_roblox("darwin", True, holds=holds) == expected


@pytest.mark.parametrize("platform, expected", [("darwin", {(1, 10.0)}), ("win32", {(5, 50.0), (6, 60.0)})])
def test_only_this_users_roblox_player_is_picked(platform, expected):
    processes = {1: ("RobloxPlayer", 501, 1), 2: ("RobloxPlayer", 502, 2), 3: ("RobloxStudio", 501, 1),
                 4: ("RobloxPlayerInstaller", 501, 1), 5: ("RobloxPlayerBeta.exe", 0, 1),
                 6: ("Windows10Universal.exe", 0, 1), 7: ("RobloxPlayerBeta.exe", 0, 2), 8: ("RobloxStudioBeta.exe", 0, 1)}

    class Gone(Exception):
        pass

    def process(pid):
        if pid == 9:
            raise Gone()
        name, uid, _ = processes[pid]
        return SimpleNamespace(pid=pid, name=lambda: name, uids=lambda: SimpleNamespace(real=uid),
                               create_time=lambda: pid * 10.0)

    psutil = SimpleNamespace(pids=lambda: list(processes) + [9], Process=process, Error=Gone)
    namespace = app_manager_functions(
        "robloxPlayers",
        sys=SimpleNamespace(platform=platform),
        os=SimpleNamespace(getuid=lambda: 501, getpid=lambda: 100),
        ROBLOX_EXES=("RobloxPlayerBeta.exe", "Windows10Universal.exe"),
        _sessionIdWin=lambda pid: 1 if pid == 100 else processes[pid][2],
    )
    with patch.dict(sys.modules, {"psutil": psutil}):
        assert namespace["robloxPlayers"]() == expected


def test_a_roblox_that_is_still_loading_is_not_closed(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    # loading screen for 50 seconds, then in the game
    macro._loadingScreenShowing.side_effect = itertools.chain([True] * 50, itertools.repeat(False))

    assert rejoin_once(macro)
    assert rejoin.appManager.openDeeplink.call_count == 1
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


@pytest.mark.parametrize("asked", [{}, {"forced_convert_balloon": True}])
def test_a_rejoin_passes_on_the_balloon_conversion(monkeypatch, asked):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    macro._rejoin = lambda *args: rejoin.RejoinMixin._rejoin(macro, *args)

    assert rejoin.RejoinMixin.rejoin(macro, claimHive=True, **asked)
    macro.convert.assert_called_once_with(bypass=True, forced_convert_balloon=bool(asked), honeyAtClaim=macro.readHoney.return_value)


def test_no_roblox_is_closed_once_the_last_usable_link_is_gone(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    macro._getRejoinServerLinks.return_value = [("private_server_link", "link")]
    macro._detectJoinError.return_value = rejoin.RejoinMixin._joinErrorFromText("Join Error (Error Code: 524)")
    macro._applyJoinError.side_effect = lambda *args: rejoin.RejoinMixin._applyJoinError(macro, *args)
    macro._loadingScreenShowing.side_effect = itertools.repeat(False)  # the error box is up before any loading

    assert not rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, False, True, False, False)
    assert rejoin.appManager.openDeeplink.call_count == 1
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0


def test_pause_holds_the_close_and_the_next_join(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: True, joins=lambda t: False)
    events = []
    rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: events.append("join")
    rejoin.appManager.quitRobloxPlayers.side_effect = lambda *a: events.append("close")
    monkeypatch.setattr(rejoin, "wait_while_paused", lambda: events.append("pause check") or False)

    rejoin_once(macro)
    assert events[:6] == ["pause check", "pause check", "join", "pause check", "close", "pause check"]


def test_without_a_run_state_nothing_waits(monkeypatch):
    macro, now = rejoining(monkeypatch, online=lambda t: False)
    macro.run = None

    assert not rejoin_once(macro)
    assert rejoin.appManager.openDeeplink.call_count == 10
    assert now[0] < rejoin.OFFLINE_JOIN_SECS


def test_a_check_that_never_answers_counts_as_offline_and_is_not_repeated(monkeypatch):
    release, started = threading.Event(), []
    monkeypatch.setattr(rejoin, "_check", None)
    monkeypatch.setattr(rejoin, "CHECK_DEADLINE_SECS", 0.2)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: False)
    monkeypatch.setattr(rejoin, "robloxReachable", lambda: started.append(1) or release.wait(30))
    try:
        assert rejoin._checkRoblox() is False
        assert rejoin._checkRoblox() is False
        assert len(started) == 1
    finally:
        release.set()


def test_a_join_that_works_during_a_blocked_check_ends_the_outage(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: False, joins=lambda t: t >= 100)

    assert rejoin_once(macro)
    assert macro.offline is False


@pytest.mark.parametrize("text, home", [
    ("connect", True), ("charts", True), ("home\ncharts\nconnect\nchat", True), ("Connections (12)", True),
    ("chartsx", False),
    ("connecting...", False), ("please check your internet connection", False),
    # what the cut-off error box was read as during the failed joins
    ("internet connectio", False), ("internet connectic", False),
])
def test_only_the_home_screens_own_words_count_as_home(monkeypatch, text, home):
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: None)
    monkeypatch.setattr(rejoin, "mssScreenshot", lambda *a: None)
    monkeypatch.setattr(rejoin, "ocr", SimpleNamespace(ocrRead=lambda image: [[None, (text, 1.0)]]))
    macro = MagicMock(robloxWindow=SimpleNamespace(mx=0, my=0, mw=800, mh=600))
    assert rejoin.RejoinMixin._robloxHomeShowing(macro) is home


@pytest.mark.parametrize("minute, stayed", [(5, True), (40, False)])
def test_a_mondo_hop_held_up_past_the_event_is_dropped(monkeypatch, minute, stayed):
    from modules.macro import mobs
    clock = [2]  # the minute when the hop starts

    class Now:
        @staticmethod
        def now(zone):
            return SimpleNamespace(minute=clock[0], second=0)

    monkeypatch.setattr(mobs, "datetime", Now)
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.rejoin.side_effect = lambda **kwargs: clock.__setitem__(0, minute) or True
    assert mobs.MobMixin.mondoHop(macro) is stayed


@pytest.mark.parametrize("private, tries", [(False, 10), (True, 10)])
def test_the_try_that_failed_offline_is_not_taken_from_the_count(monkeypatch, private, tries):
    # offline for the first join, then every join fails with the internet up
    macro, _ = rejoining(monkeypatch, online=lambda t: t >= 100, joins=lambda t: False)
    if private:  # 5 private tries, then 5 public
        macro._getRejoinServerLinks.return_value = [("private_server_link", "link")]

    assert not rejoin_once(macro)
    assert rejoin.appManager.openDeeplink.call_count == tries + 1
    if private:
        numbers = [text.split()[2] for text in messages(macro) if text.startswith("Rejoin attempt")]
        assert numbers == ["1/5:", "1/5:", "2/5:", "3/5:", "4/5:", "5/5:"]


def test_skipserver_is_refused_while_an_outage_is_waited_out(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: t >= 200)
    macro.skipServer = SimpleNamespace(value=0)
    macro._getRejoinServerLinks.return_value = [("private_server_link", "link")]
    # a kick read after the hive claim failed waits with skipping on, and leaves it on
    macro._loadingScreenShowing.side_effect = itertools.cycle([True] + [False] * 5)
    macro._robloxHomeShowing.side_effect = None
    macro._robloxHomeShowing.return_value = False
    claims = iter([(None, "not found"), (3, None)])
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: next(claims))
    saving = rejoin.RejoinMixin._joinErrorFromText("still saving on the previous server (Error Code: 267)")
    macro._joinErrorFromDialog.side_effect = itertools.chain([saving], itertools.repeat(None))
    macro._applyJoinError.side_effect = lambda *args: rejoin.RejoinMixin._applyJoinError(macro, *args)
    seen = []
    macro.logger.webhook.side_effect = lambda title, text, *a, **k: "Can't reach" in text and seen.append(macro.skipServer.value)

    assert rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, True, True, False, True)
    assert seen == [0]


@pytest.mark.parametrize("display", [False, True])
@pytest.mark.parametrize("back", [30, 181, 700])
def test_a_background_copy_that_started_offline_is_closed_even_without_a_window(monkeypatch, back, display):
    """Roblox starts itself again in the background after a quit. A copy that started with no internet takes
    every join link and never opens a game window, so it has no error box to see either."""
    macro, now = rejoining(monkeypatch, online=lambda t: t >= back)
    copy = {"pid": 1, "stuck": True, "window": False}

    def start():
        copy.update(pid=copy["pid"] + 1, stuck=now[0] < back, window=False)

    def open_link(*args, **kwargs):
        copy["window"] = not copy["stuck"]

    app = rejoin.appManager
    app.robloxPlayers.side_effect = lambda: {(copy["pid"], 1.0)}
    app.quitRobloxPlayers.side_effect = lambda players, *a: start() if (copy["pid"], 1.0) in players else None
    app.openDeeplink.side_effect = open_link
    app.isAppOpen.side_effect = lambda name: copy["window"]  # a windowless background copy is not an open Roblox
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
        active=lambda: display, DisplayError=OSError, prepare_window=lambda: None,
        state=lambda: {"window_ready": copy["window"]}))

    assert rejoin_once(macro)
    # no more than a try or two once the internet is back
    assert app.openDeeplink.call_count <= 5
    assert now[0] < back + 2 * rejoin.OFFLINE_JOIN_SECS


@pytest.mark.parametrize("display", [False, True])
def test_start_closes_a_stuck_background_copy_that_was_already_running(monkeypatch, display):
    """The copy is left from an earlier outage: it takes join links, opens no window and ignores a quit."""
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    macro.offline = False
    game = {"pid": 76553, "stuck": True, "window": False}
    signals = []

    def kill(pid, number):
        signals.append((pid, number))
        game.update(pid=pid + 1, stuck=False)  # macOS starts a fresh copy, which can join

    def open_link(*args, **kwargs):
        game["window"] = not game["stuck"]

    appkit = SimpleNamespace(NSRunningApplication=SimpleNamespace(
        runningApplicationWithProcessIdentifier_=lambda pid: SimpleNamespace(terminate=lambda: None)))
    quitting = app_manager_functions(
        "quitRobloxPlayers",
        sys=SimpleNamespace(platform="darwin"),
        subprocess=SimpleNamespace(TimeoutExpired=TimeoutError, SubprocessError=RuntimeError),
        os=SimpleNamespace(kill=kill),
        signal=SimpleNamespace(SIGTERM=15, SIGKILL=9),
        time=SimpleNamespace(monotonic=rejoin.time.time, sleep=rejoin.time.sleep),
        robloxPlayers=lambda: {(game["pid"], 1.0)},
    )
    app = rejoin.appManager
    app.robloxPlayers.side_effect = quitting["robloxPlayers"]
    app.quitRobloxPlayers.side_effect = quitting["quitRobloxPlayers"]
    app.openDeeplink.side_effect = open_link
    app.isAppOpen.side_effect = lambda name: game["window"]
    macro._robloxHomeShowing.side_effect = lambda: False
    macro._loadingScreenShowing.side_effect = lambda: game["window"] and next(screens)
    screens = itertools.cycle([True] + [False] * 5)
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
        active=lambda: display, DisplayError=OSError, prepare_window=lambda: None,
        state=lambda: {"window_ready": game["window"]}))

    with patch.dict(sys.modules, {"AppKit": appkit}):
        assert rejoin_once(macro)
    assert app.openDeeplink.call_count == 2
    assert signals == [(76553, 15)]


@pytest.mark.parametrize("platform, expected", [
    ("darwin", [["kill", 42, 15], ["kill", 43, 15], ["kill", 42, 9]]),
    ("win32", [["taskkill", "/F", "/PID", "42"], ["taskkill", "/F", "/PID", "43"]]),
])
def test_an_error_on_one_roblox_does_not_leave_the_others_open(platform, expected, capsys):
    two = ((42, 1.0), (43, 1.0))
    sent = quit_roblox(platform, True, players=two, running=two, refuses=(42,))
    forced = [command for command in sent if command[0] == "kill" or "/F" in command]
    assert sorted(forced) == sorted(expected)
    assert "Roblox did not exit" in capsys.readouterr().out


def test_stop_between_sigterm_and_sigkill_leaves_roblox_running():
    sent = quit_roblox("darwin", True, ignores_term=True, holds=[False, False, False, False, True])
    assert sent == [QUIT, ["kill", 42, 15]]


@pytest.mark.parametrize("stopped_during", ["quit", "settle"])
def test_stop_skips_the_display_reset(monkeypatch, stopped_during):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    stopped, prepared = [False], []
    stop = lambda *a: stopped.__setitem__(0, True)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: stopped[0])
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(
        active=lambda: True, DisplayError=OSError, prepare_window=lambda: prepared.append(1)))
    if stopped_during == "quit":
        rejoin.appManager.quitRobloxPlayers.side_effect = stop
    else:
        rejoin.time.sleep = stop
    macro.stuckPlayers = {(42, 1.0)}

    rejoin._closeStuckRoblox(macro)
    assert not prepared


def test_a_pause_does_not_count_towards_the_next_blocked_join(monkeypatch):
    macro, now = rejoining(monkeypatch, online=lambda t: False)
    macro.offline = False
    paused = [0]
    plain_sleep = rejoin.time.sleep

    def sleep(seconds):
        plain_sleep(seconds)
        if not paused[0]:  # paused for ten minutes during the first wait
            paused[0] = 600
            plain_sleep(600)

    rejoin.time.sleep = sleep
    monkeypatch.setattr(rejoin, "paused_seconds", lambda: paused[0])

    assert rejoin.waitOutOffline(macro)
    assert now[0] >= 600 + rejoin.OFFLINE_JOIN_SECS


def test_after_stop_a_failure_is_not_checked_or_counted(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    checks = []
    monkeypatch.setattr(rejoin, "is_stopped", lambda: True)
    monkeypatch.setattr(rejoin, "_checkRoblox", lambda: checks.append(1) or True)

    assert rejoin.waitOutOffline(macro)  # so the server hop doesn't count it either
    assert not checks


def hop_once(macro):
    """A rejoin with one try, as Server Hop makes them."""
    return rejoin.RejoinMixin._rejoin(macro, "Server Hop", rejoin.MAIN_GAME_PLACE_ID, False, False, False, True, "server")


def test_a_stuck_roblox_from_one_rejoin_is_closed_by_the_next(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: True, joins=lambda t: False)

    assert not hop_once(macro)
    assert rejoin.appManager.quitRobloxPlayers.call_count == 0
    assert not hop_once(macro)
    assert rejoin.appManager.quitRobloxPlayers.call_args.args[0] == {(42, 1.0)}
    assert rejoin.appManager.quitRobloxPlayers.call_count == 1


def test_a_roblox_that_got_in_is_not_closed_for_an_earlier_failure(monkeypatch):
    works = [False]
    macro, _ = rejoining(monkeypatch, online=lambda t: True, joins=lambda t: works[0])

    assert not hop_once(macro)
    works[0] = True
    assert hop_once(macro)  # closes the failed one, then gets in
    assert hop_once(macro)
    assert rejoin.appManager.quitRobloxPlayers.call_count == 1


def test_a_join_that_works_during_a_blocked_check_says_roblox_is_back(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: False, joins=lambda t: t >= 100)

    assert rejoin_once(macro)
    assert sum("can be reached again" in text for text in messages(macro)) == 1


def test_stop_or_pause_is_checked_before_each_roblox():
    two = ((42, 1.0), (43, 1.0))
    sent = quit_roblox("win32", False, players=two, running=two, holds=[False, False, True])
    assert len(sent) == 1


def test_the_check_sends_no_netrc_login(monkeypatch, tmp_path):
    netrc = tmp_path / "netrc"
    netrc.write_text("default login someone password secret\n")
    monkeypatch.setenv("NETRC", str(netrc))
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request.headers)
        response = requests.Response()
        response.status_code, response.request, response.url = 200, request, request.url
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    assert rejoin.robloxReachable()
    assert sent and "Authorization" not in sent[0]


@pytest.mark.parametrize("platform, link, opened", [
    ("linux", "roblox://navigation/share_links?code=c&type=Server", "roblox://placeID=1537690962"),
    ("linux", "roblox://placeID=1537690962&linkCode=2", "roblox://placeID=1537690962&linkCode=2"),
    ("darwin", "roblox://navigation/share_links?code=c&type=Server", "roblox://navigation/share_links?code=c&type=Server"),
])
def test_share_links_are_skipped_on_linux(monkeypatch, platform, link, opened):
    """Sober only opens the Roblox home page for a share link, so the user is told which link to use instead."""
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    monkeypatch.setattr(rejoin, "sys", SimpleNamespace(platform=platform))
    macro._getRejoinServerLinks.return_value = [("private_server_link", "link")]
    macro._privateServerDeeplink.return_value = link
    assert rejoin_once(macro)
    assert [call.args[0] for call in rejoin.appManager.openDeeplink.call_args_list] == [opened]
    assert sum("does not work on Linux" in text for text in messages(macro)) == (link != opened)


SAVE_ERROR_SENTENCE = "This file is still saving on the previous server. Please rejoin in a few minutes."
SAVE_ERROR_KICK = ("Disconnected You have been kicked by this experience or its moderators. Moderation message: "
                   f"{SAVE_ERROR_SENTENCE} (Error Code: 267) Leave")


KICKS = 12  # more than the ten tries a rejoin with no private server has


@pytest.mark.parametrize("ending", ["the join works", "a real ban"])
def test_a_save_error_is_waited_out_two_minutes_and_tried_again_as_often_as_it_comes(monkeypatch, ending):
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.run = SimpleNamespace(value=2)
    macro._applyJoinError.side_effect = lambda *args: rejoin.RejoinMixin._applyJoinError(macro, *args)
    monkeypatch.setattr(rejoin, "finishMessages", lambda *args, **kwargs: None)
    kick = rejoin.RejoinMixin._joinErrorFromText(SAVE_ERROR_KICK)
    banned = rejoin.RejoinMixin._joinErrorFromText(SAVE_ERROR_KICK.replace(SAVE_ERROR_SENTENCE, "You have been banned."))
    # the same dialog every time, until what decides how the retries end
    macro._detectJoinError.side_effect = itertools.chain(itertools.repeat(kick, KICKS), itertools.repeat(
        None if ending == "the join works" else banned))
    # no loading screen while the dialog is up, so each try is still running when it is read
    loading = itertools.cycle([True] + [False] * 5)
    macro._loadingScreenShowing.side_effect = lambda: (
        ending == "the join works" and rejoin.appManager.openDeeplink.call_count > KICKS and next(loading))

    opened = []
    rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: opened.append(now[0])
    assert bool(rejoin_once(macro)) is (ending == "the join works")
    assert macro.run.value == (2 if ending == "the join works" else 0)
    # Each try needs five seconds to start scanning for the dialog.
    assert opened == [i * (5 + 120) for i in range(KICKS + 1)]


@pytest.mark.parametrize("nextCode", ["279", "429"])
def test_saving_still_rotates_servers_and_only_extends_the_rejoin_until_another_error(monkeypatch, nextCode):
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro.setdat["rejoin_attempts"] = 2
    macro._getRejoinServerLinks.return_value = [("private_server_link", "primary"), ("fallback_private_server_link_1", "backup")]
    macro._privateServerDeeplink.side_effect = lambda place, link: link
    macro._applyJoinError.side_effect = lambda *args: rejoin.RejoinMixin._applyJoinError(macro, *args)
    macro._loadingScreenShowing.side_effect = itertools.repeat(False)
    kick = rejoin.RejoinMixin._joinErrorFromText(SAVE_ERROR_KICK)
    other = rejoin.RejoinMixin._joinErrorFromText(f"Join Error (Error Code: {nextCode})")
    macro._detectJoinError.side_effect = itertools.chain(itertools.repeat(kick, KICKS), itertools.repeat(other))
    opened = rejoin.appManager.openDeeplink
    monkeypatch.setattr(rejoin, "is_stopped", lambda: opened.call_count > KICKS + 1)

    assert not rejoin_once(macro)
    public = f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}"
    assert [call.args[0] for call in opened.call_args_list] == ["primary"] * 2 + ["backup"] * 2 + [public] * (KICKS - 3)
    assert sum("falling back" in line for line in messages(macro)) == 1
    assert sum("waiting 2 minutes" in line for line in messages(macro)) == KICKS
    assert now[0] == KICKS * (5 + 120) + 5 + (30 if nextCode == "429" else 0)


def saving_rejoin(monkeypatch, budget, online=True):
    macro, now = rejoining(monkeypatch, online=lambda t: online)
    macro.run = SimpleNamespace(value=2)
    for name in ("rejoin", "_rejoin", "_applyJoinError", "_getRejoinServerLinks", "_privateServerDeeplink"):
        setattr(macro, name, getattr(rejoin.RejoinMixin, name).__get__(macro))
    macro._loadingScreenShowing.side_effect = itertools.repeat(False)
    macro._detectJoinError.return_value = rejoin.RejoinMixin._joinErrorFromText(SAVE_ERROR_KICK)
    opened = []
    rejoin.appManager.openDeeplink.side_effect = lambda link, **kwargs: opened.append((now[0], link))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: len(opened) > budget)
    return macro, now, opened


@pytest.mark.parametrize("mode, budget", [("mondo", 1), ("night", 10), ("finditem", 10)])
def test_saving_returns_control_to_the_caller(monkeypatch, mode, budget):
    from modules.macro import mobs
    macro, now, opened = saving_rejoin(monkeypatch, budget)
    if mode == "mondo":
        monkeypatch.setattr(mobs, "is_stopped", rejoin.is_stopped)
        clock = SimpleNamespace(now=lambda zone: SimpleNamespace(minute=13 + now[0] // 60, second=now[0] % 60))
        monkeypatch.setattr(mobs, "datetime", clock)
        assert not mobs.MobMixin.mondoHop(macro)
    elif mode == "night":
        assert not macro.rejoin(usePrivateServer=False, nightOnly=True, claimHive=False)
    else:
        macro.run = None
        assert not macro.rejoin(claimHive=False)
    assert len(opened) == budget and macro.joinWasSaving is True


@pytest.mark.parametrize("tries, skip, backup", [(1, False, True), (5, False, True), (2, True, True), (1, True, False)])
def test_mondo_return_uses_the_private_budget_even_when_saving(monkeypatch, tries, skip, backup):
    from modules.macro import mobs
    macro, now, opened = saving_rejoin(monkeypatch, tries * 2)
    macro.mondoHopped = True
    macro.setdat.update(rejoin_attempts=tries, private_server_link="https://www.roblox.com/games/1/?privateServerLinkCode=primary")
    if backup:
        macro.setdat["fallback_private_server_link_1"] = "https://www.roblox.com/games/1/?privateServerLinkCode=backup"
    macro.skipServer = SimpleNamespace(value=0)
    if skip:
        sleep = rejoin.time.sleep

        def skip_primary(seconds):
            sleep(seconds)
            if now[0] == 20:
                assert macro.skipServer.value == -1
                macro.skipServer.value = 1

        monkeypatch.setattr(rejoin.time, "sleep", skip_primary)

    assert not mobs.MobMixin.mondoHopReturn(macro)
    link = f"roblox://placeID={rejoin.MAIN_GAME_PLACE_ID}&linkCode="
    expected = [(i * 125, link + "primary") for i in range(1 if skip else tries)]
    if backup:
        start = 20 if skip else tries * 125
        expected.extend((start + i * 125, link + "backup") for i in range(tries))
    assert opened == expected
    assert macro.skipServer.value == 0 and macro.mondoHopped
    if skip and not backup:
        assert macro.joinFailedSaving is False


def test_server_hop_hands_saving_back_even_if_the_internet_check_is_blocked(monkeypatch):
    macro, now, opened = saving_rejoin(monkeypatch, 1, online=False)
    assert not macro.rejoin(usePrivateServer=False, claimHive=False, serverId="target")
    assert opened == [(0, f"roblox://placeId={rejoin.MAIN_GAME_PLACE_ID}&gameInstanceId=target")]
    assert now[0] == 125 and macro.joinWasSaving and not macro.offline


def test_join_targets_still_accepts_the_original_arguments(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    target = ("public", "")
    assert list(rejoin.joinTargets(macro, [target])) == [(0, target, False)]


def test_stopping_during_the_save_error_wait_ends_the_wait_and_the_rejoin(monkeypatch):
    macro, now = rejoining(monkeypatch, online=lambda t: True)
    macro._applyJoinError.side_effect = lambda *args: rejoin.RejoinMixin._applyJoinError(macro, *args)
    monkeypatch.setattr(rejoin, "finishMessages", lambda *args, **kwargs: None)
    macro._loadingScreenShowing.side_effect = itertools.repeat(False)  # the dialog is up before any loading
    # a reading the old rule took for a ban, so this waits instead of stopping straight away
    kick = rejoin.RejoinMixin._joinErrorFromText(SAVE_ERROR_KICK.replace("previous", "prevlous"))
    macro._detectJoinError.side_effect = itertools.chain([kick], itertools.repeat(None))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 20)

    assert not rejoin_once(macro)
    assert not any("stopping rejoin attempts" in text for text in messages(macro))
    assert now[0] < 60 and rejoin.appManager.openDeeplink.call_count == 1


@pytest.mark.parametrize("message", ["still saving on the previous server (Error Code: 267)", None])
def test_a_kick_that_opens_late_is_not_taken_for_a_day_server(monkeypatch, message):
    """The box opens while the sky is being checked, after the read that follows loading."""
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    opened = []
    macro.viciousSkyIsNight.side_effect = lambda: opened.append(True) and False
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a, **k: image == "disconnect" and bool(opened))
    macro.adjustImage.side_effect = lambda folder, name: name
    error = message and rejoin.RejoinMixin._joinErrorFromText(message)
    macro._joinErrorFromDialog.side_effect = lambda dialog: error if opened else None
    macro._applyJoinError.return_value = False
    macro.checkPauseAndWait.return_value = False

    assert not rejoin.RejoinMixin._rejoin(macro, "Server Hop", rejoin.MAIN_GAME_PLACE_ID, False, False, True, True, "server")
    assert macro.lastJoinLoaded is False
    assert macro._applyJoinError.call_count == (1 if message else 0)
    assert not any("Daytime" in text for text in messages(macro))


def hop(macro, night_only):
    """One Night Hop or Server Hop join of a daytime or unchecked server."""
    return rejoin.RejoinMixin._rejoin(macro, "Hop", rejoin.MAIN_GAME_PLACE_ID, False, False, night_only, True,
                                      None if night_only else "server")


@pytest.mark.parametrize("night_only", [True, False])
def test_stop_during_the_late_search_does_not_click_or_succeed(monkeypatch, night_only):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    stopped = []
    macro.viciousSkyIsNight.return_value = True
    macro.checkPauseAndWait.side_effect = lambda: bool(stopped)
    macro.adjustImage.side_effect = lambda folder, name: name
    searched = []

    def locate(image, *a, **k):
        if image == "disconnect" and macro.startDetect.called:
            searched.append(True)
            stopped.append(True)

    monkeypatch.setattr(rejoin, "locateImageOnScreen", locate)
    assert not hop(macro, night_only)
    assert searched
    rejoin.mouse.click.assert_not_called()


@pytest.mark.parametrize("failing", ["search", "read"])
@pytest.mark.parametrize("night_only", [True, False])
def test_a_screen_the_late_search_cannot_read_does_not_abort_the_hop(monkeypatch, night_only, failing):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    macro.viciousSkyIsNight.return_value = True
    macro.adjustImage.side_effect = lambda folder, name: name
    failures = []

    def fail(*a, **k):
        failures.append(True)
        raise OSError("no window")

    def locate(image, *a, **k):
        if image == "disconnect" and macro.startDetect.called:
            return fail() if failing == "search" else True

    monkeypatch.setattr(rejoin, "locateImageOnScreen", locate)
    if failing == "read":
        macro._joinErrorFromDialog.side_effect = lambda dialog: fail() if macro.startDetect.called else None
    # A box that was found is still a kick when its text can't be read.
    assert hop(macro, night_only) is (failing == "search")
    assert len(failures) >= 3
    assert macro.lastJoinLoaded is (failing == "search")


@pytest.mark.parametrize("night_only", [True, False])
def test_the_late_search_runs_again_after_a_pause(monkeypatch, night_only):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    macro.adjustImage.side_effect = lambda folder, name: name
    paused = [0]
    monkeypatch.setattr(rejoin, "paused_seconds", lambda: paused[0])
    searched = []

    def locate(image, *a, **k):
        if image == "disconnect" and macro.startDetect.called:
            searched.append(True)
            return bool(paused[0])  # the box opens during the pause

    def pause_once():
        if searched and not paused[0]:
            paused[0] = 5
        return False

    monkeypatch.setattr(rejoin, "locateImageOnScreen", locate)
    macro.checkPauseAndWait.side_effect = pause_once
    assert not hop(macro, night_only)
    assert len(searched) >= 2  # Night Hop has more tries, and the box is still up on them
    assert macro.lastJoinLoaded is False
    assert not any("Daytime" in text for text in messages(macro))


def test_the_sky_is_read_again_after_a_pause(monkeypatch):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    paused = [0]
    monkeypatch.setattr(rejoin, "paused_seconds", lambda: paused[0])

    def sky():
        if paused[0]:
            return True
        paused[0] = 5  # paused while the first reading was taken
        return False

    macro.viciousSkyIsNight.side_effect = sky
    assert hop(macro, True)
    assert not any("Daytime" in text for text in messages(macro))
