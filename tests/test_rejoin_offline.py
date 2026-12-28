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
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(active=lambda: False, DisplayError=OSError))
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: None)

    macro = MagicMock(setdat={}, skipServer=None, offline=False, stuckPlayers=set())
    rejoin.appManager.robloxPlayers.return_value = {(42, 1.0)}
    monkeypatch.setattr(rejoin, "wait_while_paused", lambda: False)
    monkeypatch.setattr(rejoin, "_check", None)
    macro._getRejoinServerLinks.return_value = []
    macro._loadingScreenShowing.side_effect = itertools.cycle([True, False, False])
    macro._robloxHomeShowing.side_effect = lambda: not joins(now[0])
    macro._detectJoinError.return_value = macro._joinErrorFromDialog.return_value = None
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
    macro.convert.assert_called_once_with(bypass=True, forced_convert_balloon=bool(asked))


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
    macro._loadingScreenShowing.side_effect = itertools.cycle([True, False, False])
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
    screens = itertools.cycle([True, False, False])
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


SAVE_ERROR_SENTENCE = "This file is still saving on the previous server. Please rejoin in a few minutes."
SAVE_ERROR_KICK = ("Disconnected You have been kicked by this experience or its moderators. Moderation message: "
                   f"{SAVE_ERROR_SENTENCE} (Error Code: 267) Leave")


KICKS = 12  # more than the ten tries a rejoin with no private server has


@pytest.mark.parametrize("ending", ["the join works", "a real ban"])
def test_a_save_error_is_waited_out_three_minutes_and_tried_again_as_often_as_it_comes(monkeypatch, ending):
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
    loading = itertools.cycle([True, False, False])
    macro._loadingScreenShowing.side_effect = lambda: (
        ending == "the join works" and rejoin.appManager.openDeeplink.call_count > KICKS and next(loading))

    opened = []
    rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: opened.append(now[0])
    assert bool(rejoin_once(macro)) is (ending == "the join works")
    assert macro.run.value == (2 if ending == "the join works" else 0)
    # Each try needs five seconds to start scanning for the dialog.
    assert opened == [i * (5 + 180) for i in range(KICKS + 1)]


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
    assert sum("waiting 3 minutes" in line for line in messages(macro)) == KICKS
    assert now[0] == KICKS * (5 + 180) + 5 + (30 if nextCode == "429" else 0)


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
        clock = SimpleNamespace(now=lambda zone: SimpleNamespace(minute=12 + now[0] // 60, second=now[0] % 60))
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
    expected = [(i * 185, link + "primary") for i in range(1 if skip else tries)]
    if backup:
        start = 20 if skip else tries * 185
        expected.extend((start + i * 185, link + "backup") for i in range(tries))
    assert opened == expected
    assert macro.skipServer.value == 0 and macro.mondoHopped
    if skip and not backup:
        assert macro.joinFailedSaving is False


def test_server_hop_hands_saving_back_even_if_the_internet_check_is_blocked(monkeypatch):
    macro, now, opened = saving_rejoin(monkeypatch, 1, online=False)
    assert not macro.rejoin(usePrivateServer=False, claimHive=False, serverId="target")
    assert opened == [(0, f"roblox://placeId={rejoin.MAIN_GAME_PLACE_ID}&gameInstanceId=target")]
    assert now[0] == 185 and macro.joinWasSaving and not macro.offline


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
