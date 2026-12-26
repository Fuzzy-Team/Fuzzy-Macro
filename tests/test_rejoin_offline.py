"""A rejoin with no internet waits instead of using up its tries, and a stuck Roblox is closed between tries."""
import ast
import itertools
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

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

    macro = MagicMock(setdat={}, skipServer=None)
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
    assert rejoin.appManager.quitRobloxPlayer.call_count == 1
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
    assert rejoin.appManager.quitRobloxPlayer.call_count == 9
    assert not any("internet" in text for text in messages(macro))


def test_stop_ends_the_wait(monkeypatch):
    macro, now = rejoining(monkeypatch, online=lambda t: False)
    monkeypatch.setattr(rejoin, "is_stopped", lambda: now[0] >= 120)

    assert not rejoin_once(macro)
    assert rejoin.appManager.openDeeplink.call_count == 1
    assert now[0] < 120 + rejoin.OFFLINE_CHECK_SECS


def test_stop_does_not_wait_for_a_hanging_check(monkeypatch):
    release = threading.Event()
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


def quit_roblox(platform, ignores_quit):
    """Run appManager.quitRobloxPlayer with a fake Roblox and return the commands and signals it sent."""
    source = Path(__file__).resolve().parents[1] / "src" / "modules" / "misc" / "appManager.py"
    function = next(node for node in ast.parse(source.read_text()).body
                    if isinstance(node, ast.FunctionDef) and node.name == "quitRobloxPlayer")
    sent, running, now = [], [42], [0]

    def run(args, **kwargs):
        if args[0] == "pgrep":
            return SimpleNamespace(stdout="".join(f"{pid}\n" for pid in running))
        sent.append(args)
        if not ignores_quit or "/F" in args:
            running.clear()

    def kill(pid, signum):
        sent.append(["kill", pid, signum])
        running.clear()

    def sleep(seconds):
        now[0] += seconds

    namespace = {
        "sys": SimpleNamespace(platform=platform),
        "subprocess": SimpleNamespace(run=run, DEVNULL=-3, CREATE_NO_WINDOW=0, TimeoutExpired=TimeoutError,
                                      SubprocessError=RuntimeError),
        "os": SimpleNamespace(getuid=lambda: 501, kill=kill),
        "signal": SimpleNamespace(SIGKILL=9),
        "time": SimpleNamespace(monotonic=lambda: now[0], sleep=sleep),
        "noteOpenRoblox": lambda: None,
        "_robloxPids": lambda: set(running),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
    namespace["quitRobloxPlayer"]()
    assert not running
    return sent


QUIT = ["osascript", "-e", 'quit application "Roblox"']


@pytest.mark.parametrize("platform, ignores_quit, expected", [
    ("darwin", False, [QUIT]),
    ("darwin", True, [QUIT, ["kill", 42, 9]]),
    ("win32", False, [["taskkill", "/PID", "42"]]),
    ("win32", True, [["taskkill", "/PID", "42"], ["taskkill", "/F", "/PID", "42"]]),
])
def test_roblox_is_asked_to_quit_before_it_is_forced(platform, ignores_quit, expected):
    assert quit_roblox(platform, ignores_quit) == expected
