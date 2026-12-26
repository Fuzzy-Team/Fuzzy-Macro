import sys
from collections import deque
from types import SimpleNamespace

import pytest

from modules.submacros import focus_pause
from modules.submacros.focus_pause import PAUSED, RUNNING, FocusPause, FocusPauseWatcher


@pytest.fixture
def watch():
    window = SimpleNamespace(front=True, obeys=True)
    run = SimpleNamespace(value=RUNNING)
    messages = []
    brought = []  # the run state each time the macro tried to bring Roblox back

    def bringBack():
        brought.append(run.value)
        window.front = window.front or window.obeys
    watcher = FocusPauseWatcher(run, 10, messages.append, inFront=lambda: window.front, bringBack=bringBack)
    return SimpleNamespace(window=window, run=run, messages=messages, watcher=watcher, brought=brought)


def leave(watch, now=0):
    watch.window.front = False
    watch.watcher.check(now)
    watch.watcher.check(now + 1)


def test_pauses_while_away_and_resumes_on_return(watch):
    watch.window.front = False
    watch.watcher.check(0)
    assert watch.run.value == RUNNING  # a window that only flashes up doesn't pause
    watch.watcher.check(1)
    assert watch.run.value == PAUSED
    watch.window.front = True
    watch.watcher.check(2)
    assert watch.run.value == RUNNING


def test_leaves_a_pause_the_user_made(watch):
    watch.run.value = PAUSED
    leave(watch)
    watch.window.front = True
    watch.watcher.check(5)
    assert watch.run.value == PAUSED


def test_the_limit_brings_roblox_back_before_the_macro_carries_on(watch):
    leave(watch)
    watch.watcher.check(600)
    assert watch.brought == []
    watch.watcher.check(601)
    assert watch.brought == [PAUSED] and watch.run.value == PAUSED
    watch.watcher.check(601.5)
    assert watch.run.value == RUNNING


@pytest.mark.parametrize("limit, text", [(1, "1 minute"), (1.5, "1.5 minutes"), (10, "10 minutes")])
def test_the_messages_name_the_limit(watch, limit, text):
    watcher = FocusPauseWatcher(watch.run, limit, watch.messages.append, inFront=lambda: False, bringBack=lambda: None)
    for now in (0, 1, 1 + limit * 60):
        watcher.check(now)
    assert [f"after {text}" in watch.messages[0], f"for {text}," in watch.messages[1]] == [True, True]
    assert watch.messages[0].endswith(text)


def test_the_limit_keeps_trying_when_roblox_does_not_come(watch):
    """Windows can refuse to change the front window. No key may go to the other one."""
    watch.window.obeys = False
    leave(watch)
    for now in (601, 602, 606, 607, 611):
        watch.watcher.check(now)
    assert watch.brought == [PAUSED] * 3 and watch.run.value == PAUSED
    assert len(watch.messages) == 2  # paused, and one about the limit
    watch.window.front = True
    watch.watcher.check(612)
    assert watch.run.value == RUNNING


def test_resuming_by_hand_is_not_undone(watch):
    leave(watch)
    watch.run.value = RUNNING
    leave(watch, 5)
    assert watch.run.value == RUNNING


@pytest.mark.parametrize("paused_first", [False, True])
def test_a_closed_roblox_is_left_to_the_crash_recovery(watch, paused_first):
    """The app only looks for a closed Roblox while the macro is running."""
    if paused_first:
        leave(watch)
        assert watch.run.value == PAUSED
    watch.window.front = None
    watch.watcher.check(10)
    watch.watcher.check(20)
    assert watch.run.value == RUNNING


def test_stop_ends_its_own_pause_only(watch):
    leave(watch)
    watch.window.front = True
    watch.watcher.stop()
    assert watch.run.value == RUNNING
    watch.watcher.check(50)
    assert watch.run.value == RUNNING
    watch.run.value = 0
    watch.watcher.stop()
    assert watch.run.value == 0


@pytest.mark.parametrize("limit, tries", [(10, 2), (0, 0)])
@pytest.mark.parametrize("ending, state", [("front", RUNNING), ("closed", RUNNING), ("stop", 0), ("by hand", RUNNING)])
def test_a_gather_that_ends_while_paused_waits_for_roblox(watch, monkeypatch, ending, state, limit, tries):
    """A skipped gather still presses keys on its way out, so the pause goes on with its own limit."""
    watch.window.obeys = False
    watch.watcher._rule.limitSeconds = limit * 60
    leave(watch)  # paused at 1, so the limit is at 601
    clock = SimpleNamespace(now=590.0)

    def wait(seconds):
        assert watch.run.value == PAUSED
        assert clock.now >= 601 or watch.brought == []
        clock.now += seconds
        if clock.now >= 610:
            if ending in ("stop", "by hand"):
                watch.run.value = state
            else:
                watch.window.front = True if ending == "front" else None
    monkeypatch.setattr(focus_pause, "time", SimpleNamespace(sleep=wait, monotonic=lambda: clock.now))
    watch.watcher.stop()
    assert clock.now == 610 and watch.brought == [PAUSED] * tries
    assert watch.run.value == state


def test_an_error_does_not_count_as_roblox_being_back(watch, monkeypatch):
    leave(watch)
    answers = iter([OSError("no answer"), False, True])

    def inFront():
        assert watch.run.value == PAUSED
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer
    watch.watcher._inFront = inFront
    monkeypatch.setattr(focus_pause, "time", SimpleNamespace(sleep=lambda seconds: None, monotonic=lambda: 2.0))
    watch.watcher.stop()
    assert watch.run.value == RUNNING and next(answers, "used") == "used"


def test_a_gather_that_ends_during_the_message_does_not_bring_roblox_back(watch):
    leave(watch)

    def notify(text):
        watch.window.front = True
        watch.watcher.stop()
        watch.run.value = PAUSED  # the user pauses
    watch.watcher.notify = notify
    watch.watcher.check(601)
    assert watch.brought == [] and watch.run.value == PAUSED


def test_stop_does_not_bring_roblox_back(watch):
    leave(watch)
    watch.run.value = 0
    watch.watcher.stop()
    assert watch.brought == [] and watch.run.value == 0


@pytest.mark.skipif(sys.platform != "darwin", reason="reads the macOS window list")
@pytest.mark.parametrize("front, running, answer", [
    ("Roblox", True, True), ("Safari", True, False), ("Safari", False, None), (None, True, False), (None, False, None)])
def test_which_window_is_in_front_on_macos(monkeypatch, front, running, answer):
    import Quartz
    from modules.misc import appManager
    window = {"kCGWindowBounds": {"Width": 800, "Height": 600}, "kCGWindowLayer": 0, "kCGWindowAlpha": 1, "kCGWindowOwnerName": front}
    monkeypatch.setattr(Quartz, "CGWindowListCopyWindowInfo", lambda *args: [window] if front else [])
    monkeypatch.setattr(appManager.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0 if running else 1))
    assert appManager.robloxInFrontMac() is answer


@pytest.mark.skipif(sys.platform != "darwin", reason="reads the macOS window list")
def test_a_failed_window_list_keeps_the_pause(watch, monkeypatch):
    import Quartz
    from modules.misc import appManager
    monkeypatch.setattr(Quartz, "CGWindowListCopyWindowInfo", lambda *args: None)
    leave(watch)
    watch.watcher._inFront = appManager.robloxInFrontMac
    watch.watcher.check(2)
    assert watch.run.value == PAUSED


def unreadable():
    raise OSError("no window list")


def test_a_failed_look_does_not_count_as_time_away(watch):
    look = watch.watcher._inFront
    watch.window.front = False
    watch.watcher.check(0)
    watch.watcher._inFront = unreadable
    watch.watcher.check(0.5)
    watch.watcher._inFront = look
    watch.watcher.check(1)
    assert watch.run.value == RUNNING
    watch.watcher.check(2)
    assert watch.run.value == PAUSED


def test_a_pause_by_hand_after_a_resume_during_failed_looks_is_kept(watch):
    leave(watch)
    look = watch.watcher._inFront
    watch.watcher._inFront = unreadable
    watch.run.value = RUNNING  # resumed by hand
    watch.watcher.check(2)
    watch.run.value = PAUSED  # and paused by hand
    watch.watcher.check(3)
    watch.watcher._inFront = look
    watch.window.front = True
    watch.watcher.check(4)
    assert watch.run.value == PAUSED


def test_a_run_of_failed_looks_is_printed_once(watch, capsys):
    look = watch.watcher._inFront
    for inFront in (unreadable, unreadable, look, unreadable):
        watch.watcher._inFront = inFront
        watch.watcher.check(0)
    assert capsys.readouterr().out.count("no window list") == 2


def test_stop_during_the_last_look_does_not_bring_roblox_back(watch, monkeypatch):
    leave(watch)

    def inFront():
        watch.run.value = 0
        return False
    watch.watcher._inFront = inFront
    monkeypatch.setattr(focus_pause, "time", SimpleNamespace(sleep=lambda seconds: None, monotonic=lambda: 700.0))
    watch.watcher.stop()
    assert watch.brought == [] and watch.run.value == 0


def test_no_limit_waits():
    rule = FocusPause(0)
    rule.update(False, RUNNING, 0)
    assert rule.update(False, RUNNING, 1) == "pause"
    assert rule.update(False, PAUSED, 1e6) is None


class InterruptedRun:
    """Stop arrives right after the watcher first reads the run state."""

    def __init__(self, value):
        self._value, self.writes = value, []

    @property
    def value(self):
        value, self._value = self._value, 0
        return value

    @value.setter
    def value(self, value):
        self.writes.append(value)


@pytest.mark.parametrize("state, front, times", [(RUNNING, False, (0, 1)), (PAUSED, True, (2,)), (PAUSED, False, (700,))])
def test_a_stop_that_arrives_during_the_check_is_kept(watch, state, front, times):
    if state == PAUSED:
        leave(watch)
    watch.window.front = front
    for now in times:
        watch.watcher.run = InterruptedRun(state)
        watch.watcher.check(now)
        assert watch.watcher.run.writes == []


def test_the_pause_is_timed_without_another_thread_looking(watch, monkeypatch):
    from modules.controls import sleep
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(sleep, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(sleep, "_run_state", watch.run)
    monkeypatch.setattr(sleep, "_pausedTotal", 0.0)
    monkeypatch.setattr(sleep, "_pausedSince", None)
    monkeypatch.setattr(sleep, "_pauses", deque())
    leave(watch)
    clock.now = 30.0
    watch.window.front = True
    watch.watcher.check(30)
    clock.now = 50.0
    assert sleep.paused_seconds() == 30
