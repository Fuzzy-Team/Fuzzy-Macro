"""A closed Roblox or a short helper stall must not stop the macro on the Fuzzy Display."""
import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import modules.screen.virtual_display as virtual_display


def write(directory, age=0, ready=True, **extra):
    status = {"protocol": 1, "updated": time.time() - age, "window_ready": ready, "error": "", **extra}
    (directory / "status.json").write_text(json.dumps(status))


@pytest.fixture
def session(monkeypatch, tmp_path):
    monkeypatch.setenv(virtual_display.ENV, str(tmp_path))
    return tmp_path


def whileWaiting(monkeypatch, action):
    """Run action in place of the sleeps state() takes while the status is old."""
    monkeypatch.setattr(virtual_display, "time", SimpleNamespace(
        time=time.time, monotonic=time.monotonic, sleep=lambda seconds: action()))


def test_a_short_stall_is_waited_out(monkeypatch, session):
    write(session, age=5)
    whileWaiting(monkeypatch, lambda: write(session, command="new"))
    assert virtual_display.state(require_window=True)["command"] == "new"


def test_input_is_checked_against_the_status_after_the_stall(monkeypatch, session):
    write(session, age=5, ready=True)
    whileWaiting(monkeypatch, lambda: write(session, ready=False))
    with pytest.raises(virtual_display.DisplayError, match="no verified game area"):
        virtual_display.state(require_window=True)


def test_a_stall_past_the_limit_still_fails(monkeypatch, session):
    write(session, age=5)
    # The status never changes, so only its age moves on.
    clock = [time.time()]

    def sleep(seconds):
        clock[0] += 1

    monkeypatch.setattr(virtual_display, "time", SimpleNamespace(
        time=lambda: clock[0], monotonic=time.monotonic, sleep=sleep))
    with pytest.raises(virtual_display.DisplayError, match="stopped responding"):
        virtual_display.state()


def test_a_caller_that_cannot_wait_is_told_of_the_stall(session):
    write(session, age=5)
    with pytest.raises(virtual_display.DisplayStalled):
        virtual_display.state(wait=False)
    write(session, age=60)
    with pytest.raises(virtual_display.DisplayError) as raised:
        virtual_display.state(wait=False)
    assert not isinstance(raised.value, virtual_display.DisplayStalled)


@pytest.mark.parametrize("running, prepared, closed", [
    (False, {"window_ready": False, "window_pid": 0}, True),
    (True, {"window_ready": False, "window_pid": 0}, False),
    (False, {"window_ready": True, "window_pid": 7}, False),
    (False, virtual_display.DisplayError("Fuzzy Display is unavailable or is not running at 1x scale."), False),
])
def test_roblox_is_closed_only_without_its_process_on_a_working_display(monkeypatch, session, running, prepared, closed):
    from modules.misc import appManager
    monkeypatch.setattr(appManager, "isRobloxPlayerRunningMac", lambda: running)
    prepare = MagicMock(side_effect=[prepared])
    monkeypatch.setattr(virtual_display, "prepare_window", prepare)
    assert virtual_display.roblox_closed(wait=0) is closed


@pytest.mark.parametrize("closed", [True, False])
def test_the_macro_rejoins_instead_of_stopping_when_roblox_closed(monkeypatch, closed):
    from modules import macro_loop
    import modules.controls.keyboard as keyboard
    import modules.logging.log as logModule

    error = virtual_display.DisplayError("Roblox has no verified game area on Fuzzy Display.")
    logger = MagicMock()
    monkeypatch.setattr(macro_loop, "_run_macro", MagicMock(side_effect=error))
    monkeypatch.setattr(macro_loop, "statistics", MagicMock())
    monkeypatch.setattr(macro_loop, "mouse", MagicMock())
    monkeypatch.setattr(macro_loop, "settingsManager", MagicMock())
    monkeypatch.setattr(keyboard, "keyboard", MagicMock())
    monkeypatch.setattr(logModule, "log", lambda *a, **k: logger)
    for name in ("build_route_settings", "get_default_delivery_route", "delivery_uses_webhook",
                 "delivery_uses_bot_messages", "finishMessages"):
        monkeypatch.setattr(logModule, name, MagicMock())
    monkeypatch.setattr(virtual_display, "roblox_closed", lambda: closed)
    run = SimpleNamespace(value=2)

    if closed:
        with pytest.raises(SystemExit) as exited:
            macro_loop.macro(None, None, None, run, None)
        assert exited.value.code == virtual_display.ROBLOX_CLOSED_EXIT
        assert run.value == 2 and not logger.webhook.called
    else:
        macro_loop.macro(None, None, None, run, None)
        assert run.value == 0 and logger.webhook.call_args[0][0] == "Virtual Display Error"
