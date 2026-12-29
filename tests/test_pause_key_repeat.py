"""One physical press of the Pause key must toggle the macro once, whatever the OS key repeat sends.

The real hotkeys.watch_for_hotkeys() callbacks are driven directly: the listener is a stand-in that
only records the callbacks (nothing hooks this machine's keyboard), the clock is a stand-in, and the
movement and mouse releases are recorded instead of posted.
"""
import sys
import time
import types

import pytest
from pynput import keyboard

from modules.controls import hotkeys

F1, F2, F3, F5 = keyboard.Key.f1, keyboard.Key.f2, keyboard.Key.f3, keyboard.Key.f5
CTRL = keyboard.Key.ctrl
Q = keyboard.KeyCode(char="q")

SETTINGS = {
    "pause_keybind": "F2",
    "start_keybind": "F1",
    "stop_keybind": "F3",
    "hotbar_buff_start_keybind": "F4",
    "autoclicker_keybind": "",
    "auto_gifted_basic_bee_start_keybind": "",
    "alarms": [],
}

RUNNING, STOPPING, STOPPED, PAUSED = 2, 0, 3, 6


class FakeGui:
    """The gui module the hotkey callbacks import; every call is recorded and returns None."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append((name, args))
        return call

    def names(self):
        return [name for name, _ in self.calls]


class Watcher:
    """The callbacks of one watch_for_hotkeys(run) closure, plus everything the callbacks touch."""

    def __init__(self, monkeypatch, run_value, settings):
        self.clock = 1_000.0
        self.gui = FakeGui()
        self.releases = []
        self.listeners = []
        self.settings = dict(SETTINGS, **settings)
        self.run = types.SimpleNamespace(value=run_value)
        self.states = []

        monkeypatch.setitem(sys.modules, "gui", self.gui)
        monkeypatch.setattr(hotkeys, "time", types.SimpleNamespace(time=lambda: self.clock, sleep=time.sleep))
        monkeypatch.setattr(hotkeys.settingsManager, "loadAllSettings", lambda: dict(self.settings))
        monkeypatch.setattr(hotkeys, "keyboardModule", types.SimpleNamespace(releaseMovement=lambda: self.releases.append("keys")))
        monkeypatch.setattr(hotkeys, "mouse", types.SimpleNamespace(mouseUp=lambda: self.releases.append("mouse")))

        outer = self

        class FakeListener:
            def __init__(self, on_press=None, on_release=None):
                self.on_press, self.on_release = on_press, on_release
                outer.listeners.append(self)

            def start(self):
                return None

        monkeypatch.setattr(hotkeys, "keyboard", types.SimpleNamespace(Listener=FakeListener))
        self.start_listener = hotkeys.watch_for_hotkeys(self.run)
        self.start_listener()

    def start_again(self):
        """As after a listener restart: a second listener on the same hotkey state."""
        self.start_listener()

    def advance(self, seconds):
        self.clock += seconds

    def down(self, key, listener=0):
        self.listeners[listener].on_press(key)
        self.states.append(self.run.value)

    def up(self, key, listener=0):
        self.listeners[listener].on_release(key)

    def hold(self, repeats, gap=0.033, keys=(F2,), listener=0):
        """Send `repeats` key-downs for a key that is still held, the way the OS repeats it."""
        for index in range(repeats):
            self.advance(gap)
            self.down(keys[index % len(keys)], listener)


def build_watcher(monkeypatch, run_value=RUNNING, **settings):
    return Watcher(monkeypatch, run_value, settings)


@pytest.fixture
def watcher(monkeypatch):
    return build_watcher(monkeypatch)


def test_one_held_pause_key_toggles_once(watcher):
    """A 1.5 s hold sends 45 repeats without a key-up, and must leave the macro paused."""
    watcher.down(F2)
    watcher.hold(45)
    assert watcher.states == [PAUSED] * 46
    assert watcher.releases == ["keys", "mouse"]  # the input release ran for the one pause


def test_repeats_past_the_stuck_key_reset_still_toggle_once(watcher):
    """A hold outlasting the 5 s stuck-key reset must not look like a second press."""
    watcher.down(F2)
    watcher.hold(400)  # 13 s
    assert set(watcher.states) == {PAUSED}


def test_a_slow_first_repeat_is_still_the_same_press(watcher):
    """The OS delay before repeats start is under two seconds, and must not end the hold."""
    watcher.down(F2)
    watcher.advance(0.5)
    watcher.down(F2)
    watcher.advance(1.8)
    watcher.down(F2)
    assert watcher.states == [PAUSED] * 3


def test_a_held_pause_key_does_not_resume_a_paused_macro(watcher):
    """The resume half of the toggle must fire once as well."""
    watcher.down(F2)
    watcher.up(F2)
    watcher.advance(0.4)
    watcher.down(F2)
    watcher.hold(45)
    assert watcher.states == [PAUSED, RUNNING] + [RUNNING] * 45


def test_a_new_press_after_a_release_toggles_again(watcher):
    """A tap pauses and a second tap resumes."""
    watcher.down(F2)
    watcher.up(F2)
    watcher.advance(0.4)
    watcher.down(F2)
    watcher.up(F2)
    watcher.advance(0.4)
    watcher.down(F2)
    assert watcher.states == [PAUSED, RUNNING, PAUSED]


def test_a_second_tap_inside_the_debounce_window_is_still_ignored(watcher):
    watcher.down(F2)
    watcher.up(F2)
    watcher.advance(0.1)
    watcher.down(F2)
    assert watcher.states == [PAUSED, PAUSED]


def test_a_lost_key_up_does_not_leave_the_pause_key_dead(watcher):
    """Focus can change while the key is down, so no key-up arrives; the next press must work."""
    watcher.down(F2)
    watcher.advance(6.0)  # nothing arrived for longer than the held-key expiry
    watcher.down(F2)
    assert watcher.states == [PAUSED, RUNNING]


def test_only_a_silent_key_expires(watcher):
    """The held-key expiry is per key, so other keys arriving must not keep Pause held."""
    watcher.down(F2)
    for _ in range(10):
        watcher.advance(1.0)
        watcher.down(Q)
    watcher.down(F2)  # Pause has been silent for 10 s, so this is a new press
    assert watcher.states == [PAUSED] * 11 + [RUNNING]


def test_repeats_from_a_second_listener_do_not_toggle(watcher):
    """A restarted listener shares the hotkey state, so its repeats are the same hold."""
    watcher.start_again()
    watcher.down(F2, listener=0)
    watcher.hold(45, listener=1)
    assert watcher.states == [PAUSED] * 46


def test_another_key_pressed_while_pause_is_held_does_not_toggle(watcher):
    """The listener also sees the keys the macro presses while the user is still holding Pause."""
    watcher.down(F2)
    watcher.advance(0.4)
    watcher.down(Q)
    assert watcher.states == [PAUSED, PAUSED]


def test_releasing_another_key_keeps_the_pause_key_held(watcher):
    watcher.down(Q)
    watcher.down(F2)
    watcher.up(Q)
    watcher.advance(0.5)
    watcher.down(F2)
    assert watcher.states == [RUNNING, PAUSED, PAUSED]


def test_a_modifier_pause_keybind_toggles_once(monkeypatch):
    """Ctrl+F2 repeats on both keys, and neither repeat may toggle."""
    watcher = build_watcher(monkeypatch, pause_keybind="Ctrl+F2")
    watcher.down(CTRL)
    watcher.down(F2)
    watcher.hold(90, keys=(CTRL, F2))
    assert watcher.states[0] == RUNNING
    assert set(watcher.states[1:]) == {PAUSED}


def test_a_held_pause_key_toggles_the_hotbar_buff_pause_once(monkeypatch):
    watcher = build_watcher(monkeypatch, run_value=STOPPED)
    watcher.down(F2)
    watcher.hold(45)
    assert watcher.gui.names().count("toggleHotbarBuffPause") == 1


def test_the_other_hotkeys_are_untouched(monkeypatch):
    """Stop still fires on every key-down; Start, a tool and an alarm still fire through the debounce."""
    watcher = build_watcher(monkeypatch, alarms=[{"id": "a1", "keybind": "F5"}])
    watcher.down(F3)
    assert watcher.run.value == STOPPING and watcher.releases == ["keys", "mouse"]
    watcher.advance(0.4)
    watcher.down(F3)  # a repeat of the held Stop key still asks the GUI to stop again
    assert watcher.gui.names().count("stopAllTools") == 2

    watcher = build_watcher(monkeypatch, run_value=STOPPED, alarms=[{"id": "a1", "keybind": "F5"}])
    watcher.down(F1)
    assert watcher.run.value == 1 and watcher.gui.names().count("setRunState") == 1
    watcher.down(F5)
    assert watcher.gui.calls[-1] == ("resetAlarm", ("a1",))

    watcher = build_watcher(monkeypatch, run_value=STOPPED)
    watcher.down(keyboard.Key.f4)
    assert watcher.gui.names().count("startHotbarBuffTool") == 1
