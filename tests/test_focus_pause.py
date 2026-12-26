from collections import deque
from types import SimpleNamespace

import pytest

from modules.submacros.focus_pause import PAUSED, RUNNING, FocusPause, FocusPauseWatcher


@pytest.fixture
def watch():
    window = SimpleNamespace(front=True)
    run = SimpleNamespace(value=RUNNING)
    messages = []
    watcher = FocusPauseWatcher(run, 10, messages.append, inFront=lambda: window.front)
    return SimpleNamespace(window=window, run=run, messages=messages, watcher=watcher)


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


def test_the_limit_resumes_once_until_roblox_is_back(watch):
    leave(watch)
    watch.watcher.check(600)
    assert watch.run.value == PAUSED
    watch.watcher.check(601)
    assert watch.run.value == RUNNING
    leave(watch, 610)
    assert watch.run.value == RUNNING  # Roblox never came to the front, so pausing again would loop
    watch.window.front = True
    watch.watcher.check(620)
    leave(watch, 630)
    assert watch.run.value == PAUSED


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
    watch.watcher.stop()
    assert watch.run.value == RUNNING
    watch.watcher.check(50)
    assert watch.run.value == RUNNING
    watch.run.value = 0
    watch.watcher.stop()
    assert watch.run.value == 0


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
