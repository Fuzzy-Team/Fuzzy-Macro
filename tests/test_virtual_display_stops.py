"""A closed Roblox or a short helper stall must not stop the macro on the Fuzzy Display."""
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.macro.core import macro as Macro
from modules.macro.gather import GatherMixin
from modules.macro.shift_lock import ShiftLockMixin
from modules.macro import vicious
from modules.screen.robloxWindow import RobloxWindowBounds
import modules.screen.virtual_display as virtual_display


def write(directory, age=0, ready=True, **extra):
    status = {"protocol": 1, "updated": time.time() - age, "window_ready": ready, "error": "", **extra}
    (directory / "status.json").write_text(json.dumps(status))


@pytest.fixture
def session(monkeypatch, tmp_path):
    monkeypatch.setenv(virtual_display.ENV, str(tmp_path))
    monkeypatch.setattr(virtual_display, "_stalls", 0, raising=False)
    monkeypatch.setattr(virtual_display, "_confirmed", threading.local(), raising=False)
    monkeypatch.setattr(virtual_display, "_stallCheckedAt", 0.0, raising=False)
    return tmp_path


AREA = [2000, 100, 1920, 1080]  # where the status says the game is


@pytest.fixture
def inputs(monkeypatch, session):
    """The real mouse and keyboard helpers, with the events they would send recorded instead."""
    import pyautogui
    from modules.controls import keyboard, mouse, sleep
    from modules.misc import appManager

    fake = SimpleNamespace(sent=[], pointer=(2500, 500), inFront=True, run=SimpleNamespace(value=2),
                           keyboard=keyboard, mouse=mouse)
    monkeypatch.setattr(sleep, "_run_state", fake.run)
    monkeypatch.setattr(pyautogui, "position", lambda: fake.pointer)
    monkeypatch.setattr(mouse, "postLeftButton", lambda event: fake.sent.append("button"))
    monkeypatch.setattr(mouse, "_down", False, raising=False)
    monkeypatch.setattr(mouse, "_refused", False, raising=False)
    monkeypatch.setattr(pyautogui, "moveTo", lambda x, y, *a, **k: setattr(fake, "pointer", (x, y)))
    monkeypatch.setattr(mouse, "pynputMouse", MagicMock())
    monkeypatch.setattr(mouse, "reportMove", lambda: None)
    monkeypatch.setattr(keyboard, "_held", [])
    monkeypatch.setattr(keyboard, "keys", SimpleNamespace(
        keyDown=lambda key, **k: fake.sent.append("down " + key),
        keyUp=lambda key, **k: fake.sent.append("up " + key) if key != "fn" else None,
        press=lambda key: fake.sent.append("press " + key)))
    monkeypatch.setattr(appManager, "isRobloxPlayerFocusedMac", lambda **k: fake.inFront, raising=False)
    return fake


def stall(monkeypatch, session, meanwhile=lambda: None):
    """The status is old now, and the helper answers after meanwhile() happens."""
    write(session, age=5, content=AREA)

    def recover():
        meanwhile()
        write(session, content=AREA)

    whileWaiting(monkeypatch, recover)


@pytest.mark.parametrize("state", [0, 6])
def test_input_held_by_a_stall_is_dropped_after_pause_or_stop(monkeypatch, session, inputs, state):
    def userActs():
        inputs.run.value = state

    stall(monkeypatch, session, userActs)
    inputs.mouse.mouseDown()
    stall(monkeypatch, session, userActs)
    inputs.keyboard.keyboard.pagPress("1")
    assert inputs.sent == []


def test_a_click_after_a_stall_needs_the_pointer_on_the_game(monkeypatch, session, inputs):
    stall(monkeypatch, session, lambda: setattr(inputs, "pointer", (10, 10)))
    inputs.mouse.mouseDown()
    assert inputs.sent == []
    inputs.pointer = (2500, 500)
    inputs.mouse.mouseDown()
    assert inputs.sent == ["button"]


def test_a_key_after_a_stall_needs_roblox_in_front(monkeypatch, session, inputs):
    inputs.inFront = False
    stall(monkeypatch, session)
    inputs.keyboard.keyboard.pagPress("1")
    assert inputs.sent == []
    inputs.inFront = True
    inputs.keyboard.keyboard.pagPress("1")
    assert inputs.sent == ["press 1"]


@pytest.mark.parametrize("front", [OSError("no lsappinfo"), "unreadable"])
def test_a_key_after_a_stall_is_not_sent_when_the_front_app_is_unknown(monkeypatch, session, front):
    from modules.misc import appManager

    def run(*args, **kwargs):
        if isinstance(front, Exception):
            raise front
        return SimpleNamespace(stdout=front)

    monkeypatch.setattr(appManager, "subprocess", SimpleNamespace(run=run))
    assert appManager.isRobloxPlayerFocusedMac() is True  # the idle keepalive's answer
    stall(monkeypatch, session)
    assert virtual_display.input_allowed("key") is False


def test_a_pause_during_the_focus_check_drops_the_key(monkeypatch, session, inputs):
    from modules.misc import appManager

    def userPauses(**kwargs):
        inputs.run.value = 6
        return True

    monkeypatch.setattr(appManager, "isRobloxPlayerFocusedMac", userPauses)
    stall(monkeypatch, session)
    inputs.keyboard.keyboard.pagPress("1")
    assert inputs.sent == []


def test_another_threads_check_does_not_clear_a_waiting_input(monkeypatch, session, inputs):
    def meanwhile():
        write(session, content=AREA)
        other = threading.Thread(target=inputs.keyboard.keyboard.pagPress, args=("1",))
        other.start()
        other.join()
        inputs.run.value = 6

    stall(monkeypatch, session, meanwhile)
    inputs.mouse.mouseDown()
    assert inputs.sent == ["press 1"]


def test_only_a_press_that_was_sent_is_released(session, inputs):
    write(session, content=AREA)
    inputs.pointer = (10, 10)  # on the user's own screen
    inputs.mouse.click()
    inputs.mouse.mouseDown()
    inputs.mouse.mouseUp()
    assert inputs.sent == []
    inputs.pointer = (2500, 500)
    inputs.mouse.mouseDown()
    inputs.pointer = (10, 10)
    inputs.mouse.mouseDown()  # refused, but the first press is still held
    inputs.mouse.mouseUp()
    assert inputs.sent == ["button", "button"]


def test_a_camera_drag_does_not_wait_out_a_stall(monkeypatch, session, inputs):
    write(session, age=5, content=AREA)
    whileWaiting(monkeypatch, lambda: pytest.fail("waited with the right button held"))
    assert virtual_display.input_allowed("drag") is False


def test_the_gather_click_brings_the_pointer_back_to_the_game(monkeypatch, session, inputs):
    (session / "size").write_text("1920x1080")
    write(session, content=AREA)
    inputs.pointer = (10, 10)
    macro = GatherMixin()
    macro.moveMouseToDefault = lambda: inputs.mouse.moveTo(370, 110)
    macro.checkPauseAndWait = lambda: False
    assert macro.holdGatherClick() is True
    assert inputs.pointer == (2370, 210) and inputs.sent == ["button"]


def test_a_gather_click_that_still_cannot_be_held_is_reported(monkeypatch, session, inputs):
    (session / "size").write_text("1920x1080")
    write(session, content=AREA)
    inputs.pointer = (10, 10)
    macro = GatherMixin()
    macro.moveMouseToDefault = lambda: None
    macro.checkPauseAndWait = lambda: False
    assert macro.holdGatherClick() is False
    assert inputs.sent == []


@pytest.mark.parametrize("state", [0, 6])
def test_no_walk_presses_a_key_after_pause_or_stop(session, inputs, state):
    write(session, content=AREA)
    inputs.run.value = state  # no stall pending
    if state:
        inputs.keyboard.keyboard.keyDown("w")  # a walk would wait here for the resume
    else:
        inputs.keyboard.keyboard(16, False, None).walk("w", 1)
    inputs.keyboard.keyboard.pagPress("1")
    inputs.mouse.mouseDown()
    assert [event for event in inputs.sent if not event.startswith("up ")] == []


def test_a_pause_during_a_gather_press_is_waited_out(session, inputs):
    (session / "size").write_text("1920x1080")
    write(session, content=AREA)
    inputs.run.value = 6
    macro = GatherMixin()
    macro.checkPauseAndWait = lambda: setattr(inputs.run, "value", 2)
    macro.moveMouseToDefault = lambda: None
    assert macro.holdGatherClick() is True
    assert inputs.sent == ["button"]


def stalledHelper(monkeypatch, session, seconds, meanwhile=lambda: None):
    """A helper 4 s into a stall, on a fake clock. It answers commands once it has been waited on for seconds."""
    start = time.time()
    clock = [start]
    write(session, age=4, content=AREA)

    def sleep(duration):
        clock[0] += duration
        meanwhile()
        if clock[0] - start >= seconds:
            request = session / "command.json"
            command = json.loads(request.read_text())["id"] if request.exists() else None
            status = {"protocol": 1, "updated": clock[0], "window_ready": True, "window_pid": 7, "error": "",
                      "command": command, "content": AREA}
            (session / "status.json").write_text(json.dumps(status))

    monkeypatch.setattr(virtual_display, "time", SimpleNamespace(
        time=lambda: clock[0], monotonic=lambda: clock[0], sleep=sleep))


def pausedMacro(inputs):
    """The real resume path: checkPauseAndWait, then the window is redetected."""
    macro = Macro.__new__(Macro)
    macro.run, macro.robloxWindow = inputs.run, RobloxWindowBounds()
    macro._gatherInputLock = threading.Lock()
    macro.isGathering, macro._gatherShiftLockEnabled = False, False
    macro.keyboard = MagicMock()
    macro.keyboard.releaseMovement.side_effect = lambda: setattr(inputs.run, "value", 2)  # the user resumes
    inputs.run.value = 6
    return macro


def test_resuming_during_a_stall_waits_before_placing_the_window(monkeypatch, session, inputs):
    (session / "size").write_text("1920x1080")
    stalledHelper(monkeypatch, session, 10)  # 14 s in all
    macro = pausedMacro(inputs)
    assert macro.checkPauseAndWait() is False
    assert (macro.robloxWindow.mw, macro.robloxWindow.mh) == (1920, 1080)


def test_stop_ends_the_wait_before_a_placement_command(monkeypatch, session, inputs):
    stalledHelper(monkeypatch, session, 10, lambda: setattr(inputs.run, "value", 0))
    with pytest.raises(virtual_display.DisplayWaitStopped):
        virtual_display.prepare_window()
    assert not (session / "command.json").exists()


def test_pausing_again_during_a_stalled_resume_sends_nothing_until_the_next_resume(monkeypatch, session, inputs):
    (session / "size").write_text("1920x1080")
    pauses = [6]
    stalledHelper(monkeypatch, session, 10,
                  lambda: setattr(inputs.run, "value", pauses.pop()) if pauses else None)
    macro = pausedMacro(inputs)
    macro._gatherShiftLockEnabled = True
    resumes = []

    def resume():
        assert not (session / "command.json").exists(), "sent while paused"
        assert not macro.keyboard.press.called
        resumes.append(None)
        inputs.run.value = 2

    macro.keyboard.releaseMovement.side_effect = resume
    assert macro.checkPauseAndWait() is False
    assert len(resumes) == 2 and macro.keyboard.press.call_count == 1
    assert json.loads((session / "command.json").read_text())["action"] == "prepare"


def test_stop_while_checking_for_a_closed_roblox_is_not_a_display_failure(monkeypatch, session):
    from modules.misc import appManager
    monkeypatch.setattr(appManager, "isRobloxPlayerRunningMac", lambda: False)
    monkeypatch.setattr(virtual_display, "prepare_window",
                        MagicMock(side_effect=virtual_display.DisplayWaitStopped("stopped")))
    with pytest.raises(virtual_display.DisplayWaitStopped):
        virtual_display.roblox_closed(wait=0)


def test_a_long_stall_leaves_roblox_its_time_to_settle(monkeypatch, session):
    clock, sent = [time.time()], []
    start = clock[0]
    write(session, age=4)

    def sleep(duration):
        clock[0] += duration
        if clock[0] - start < 10:
            return
        request = session / "command.json"
        command = json.loads(request.read_text())["id"] if request.exists() else None
        if command and command not in sent:
            sent.append(command)
        status = {"protocol": 1, "updated": clock[0], "window_ready": True, "error": "", "command": command,
                  "settling": len(sent) < 2}  # the first answer is from a Roblox still leaving full screen
        (session / "status.json").write_text(json.dumps(status))

    monkeypatch.setattr(virtual_display, "time", SimpleNamespace(
        time=lambda: clock[0], monotonic=lambda: clock[0], sleep=sleep))
    assert virtual_display.prepare_window()["settling"] is False
    assert len(sent) == 2


def shiftLocked(inputs):
    macro = ShiftLockMixin()
    macro.keyboard = inputs.keyboard.keyboard(16, False, None)
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080)
    return macro


@pytest.mark.parametrize("front", [True, False])
def test_shift_lock_is_turned_off_after_stop_only_with_roblox_in_front(session, inputs, front):
    (session / "size").write_text("1920x1080")
    write(session, content=AREA)
    macro = shiftLocked(inputs)
    macro.enableShiftLock()
    inputs.run.value, inputs.inFront = 0, front
    inputs.sent.clear()
    macro.releaseShiftLock()
    macro.releaseShiftLock()  # a second cleanup must not turn it back on
    macro.keyboard.press("e")
    assert [event for event in inputs.sent if event.startswith("down ")] == ["down shift"] * front


def test_a_shift_lock_that_never_reached_the_game_is_not_toggled_after_stop(session, inputs):
    (session / "size").write_text("1920x1080")
    write(session, content=AREA)
    macro = shiftLocked(inputs)
    inputs.run.value = 0
    macro.enableShiftLock()
    macro.releaseShiftLock()
    assert [event for event in inputs.sent if event.startswith("down ")] == []


def test_the_stop_cleanup_does_not_wait_out_a_stall(monkeypatch, session, inputs):
    write(session, age=5, content=AREA)
    inputs.run.value = 0
    whileWaiting(monkeypatch, lambda: pytest.fail("waited after Stop"))
    assert virtual_display.input_allowed("cleanup") is False


def test_a_camera_turn_refused_by_a_pause_is_made_after_the_resume(monkeypatch, session, inputs):
    (session / "size").write_text("1920x1080")
    write(session, content=AREA)
    drags, pauses = [], [6]
    monkeypatch.setattr(vicious, "raw_time", SimpleNamespace(
        sleep=lambda seconds: setattr(inputs.run, "value", pauses.pop()) if pauses else None))
    monkeypatch.setattr(vicious, "wait_while_paused", lambda: setattr(inputs.run, "value", 2))
    drag = inputs.mouse.rightDragBy

    def recordDrag(x, y):
        if inputs.run.value == 2:
            drags.append((x, y))
            return True
        return drag(x, y)

    monkeypatch.setattr(inputs.mouse, "rightDragBy", recordDrag)
    macro = vicious.ViciousMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080)
    macro.viciousRotateCamera("left", 90, 1)
    assert drags == [(-90, 0)]


def test_stop_or_pause_in_the_app_ends_the_wait_before_a_command(monkeypatch, session, inputs):
    write(session, age=2, content=AREA)
    asked = []
    whileWaiting(monkeypatch, lambda: None)
    with pytest.raises(virtual_display.DisplayWaitStopped):
        virtual_display.prepare_window(lambda: asked.append(None) or len(asked) > 2)
    assert len(asked) == 3 and not (session / "command.json").exists()


def test_a_walk_lets_go_of_its_keys_during_a_stall(monkeypatch, session, inputs):
    write(session, content=AREA)
    keyboard = inputs.keyboard
    keyboard.keyboard.keyDown("w")
    stall(monkeypatch, session)

    ticks = iter([False, True])
    keyboard._holdFor(5, lambda: next(ticks, True))
    assert inputs.sent == ["down w", "up w", "down w"]


def test_a_command_keeps_its_deadline_during_a_stall(monkeypatch, session):
    write(session, age=5)
    started = time.monotonic()
    with pytest.raises(virtual_display.DisplayError, match="did not complete"):
        virtual_display._command(str(session), "prepare", timeout=0.2)
    assert time.monotonic() - started < 2


def test_hiding_the_preview_does_not_wait_for_the_helper(session):
    write(session, age=60)
    virtual_display.command("hide", wait=False)
    assert json.loads((session / "command.json").read_text())["action"] == "hide"


def test_hiding_the_preview_does_not_wait_for_another_command(session):
    import fcntl
    write(session)
    with open(str(session / "command.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = []
        hiding = threading.Thread(target=lambda: result.append(virtual_display.command("hide", wait=False)), daemon=True)
        hiding.start()
        hiding.join(2)
        assert result == [False] and not (session / "command.json").exists()


def test_a_message_goes_without_its_picture_when_roblox_has_no_window(monkeypatch):
    import modules.logging.log as logModule

    def noWindow(*args, **kwargs):
        raise virtual_display.DisplayError("Roblox has no verified game area on Fuzzy Display.")

    monkeypatch.setattr(logModule, "mssScreenshot", noWindow)
    window = SimpleNamespace(mx=0, my=0, mw=800, mh=600, yOffset=0)
    logger = SimpleNamespace(sendScreenshots=True, robloxWindow=window)
    assert logModule.log._capture_image(logger, "screen") is None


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


@pytest.mark.parametrize("closed", [True, False, "stopped"])
def test_the_macro_rejoins_instead_of_stopping_when_roblox_closed(monkeypatch, closed):
    from modules import macro_loop
    import modules.controls.keyboard as keyboard
    import modules.logging.log as logModule

    error = virtual_display.DisplayError("Roblox has no verified game area on Fuzzy Display.")
    logger = MagicMock()
    if closed == "stopped":
        error = virtual_display.DisplayWaitStopped("Stopped while waiting for Fuzzy Display.")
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
    if closed == "stopped":
        run.value = 0
        macro_loop.macro(None, None, None, run, None)
        assert not logger.webhook.called
    elif closed:
        with pytest.raises(SystemExit) as exited:
            macro_loop.macro(None, None, None, run, None)
        assert exited.value.code == virtual_display.ROBLOX_CLOSED_EXIT
        assert run.value == 2 and not logger.webhook.called
    else:
        macro_loop.macro(None, None, None, run, None)
        assert run.value == 0 and logger.webhook.call_args[0][0] == "Virtual Display Error"


def test_starting_with_no_game_open_keeps_the_fast_capture(monkeypatch, session):
    from modules.screen import screenshot

    write(session, ready=False)
    grabbed = []
    monkeypatch.setattr(screenshot.sys, "platform", "darwin")
    monkeypatch.setattr(screenshot, "usePillow", False)
    monkeypatch.setattr(screenshot, "get_mss", lambda: SimpleNamespace(grab=grabbed.append))
    with pytest.raises(virtual_display.DisplayError):
        virtual_display.to_global(0, 0)

    assert screenshot.benchmarkMSS() is True
    assert screenshot.usePillow is False
    assert grabbed == [{"left": 0, "top": 0, "width": 100, "height": 100}]


@pytest.mark.parametrize("state", [0, 2, 6])
@pytest.mark.parametrize("front", [True, False])
def test_a_text_box_can_be_left_during_stop_and_pause(monkeypatch, session, inputs, state, front):
    (session / "size").write_text("1920x1080")
    write(session, content=AREA)
    monkeypatch.setattr(inputs.keyboard, "robloxTakesText", lambda: inputs.inFront)
    inputs.run.value, inputs.inFront = state, front
    assert inputs.keyboard.keyboard.tapKeys(["backspace"], 0, cleanup=True) is front
    if front or state != 2:
        inputs.pointer = (10, 10)
        inputs.mouse.clickToLeaveText(312, 200)
        assert inputs.pointer == ((2312, 300) if front else (10, 10))
    assert inputs.sent == ["down backspace", "up backspace", "button", "button"] * front


@pytest.mark.parametrize("state", [0, 6])
def test_leaving_a_text_box_does_not_wait_out_a_stall(monkeypatch, session, inputs, state):
    write(session, age=5, content=AREA)
    inputs.run.value = state
    whileWaiting(monkeypatch, lambda: pytest.fail("waited"))
    inputs.mouse.clickToLeaveText(312, 200)
    assert inputs.sent == []
