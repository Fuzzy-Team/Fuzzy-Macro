import math
import copy
import sys
import threading
import types
from unittest import mock

import pytest
from hypothesis import example, given, strategies as st
from pynput import keyboard

from modules.controls import hotkeys
from modules.controls.sleep import summarize_hang
from modules.macro import core
from modules.macro.core import _normalizeMovespeed


@pytest.mark.parametrize("profile_changed", [False, True])
def test_settings_reload_preserves_active_buff_timers(monkeypatch, profile_changed):
    settings = {"movespeed": 28, "haste_compensation": True, "only_send_hourly_report": False}
    previous = {"profile": "old", "settings": settings, "fields": {}}
    updated = copy.deepcopy(previous)
    updated["settings"].update(movespeed=32, haste_compensation=False)
    if profile_changed:
        updated["profile"] = "new"
    monkeypatch.setattr(core.settingsManager, "loadMacroProfile", lambda: updated)
    monkeypatch.delenv("FUZZY_NIGHT_HOP", raising=False)
    compensation = types.SimpleNamespace(baseMoveSpeed=28, _coconutHasteUntil=102.0, _coconutHasteSeenAt=float("-inf"))
    monkeypatch.setattr(core, "HasteCompensationRevamped", lambda window, speed:
                        types.SimpleNamespace(baseMoveSpeed=speed, _coconutHasteUntil=0.0))
    host = types.SimpleNamespace(
        _loadedProfile=previous, reportProfileProblems=mock.Mock(),
        _fieldBoosterGlitterLock=threading.Lock(), _fieldBoosterGlitterGeneration=0,
        tadAltSync=mock.Mock(), logger=mock.Mock(), keyboard=mock.Mock(),
        hasteCompensation=compensation, robloxWindow=mock.Mock(), _applySettingsState=mock.Mock(),
    )
    assert core.macro.checkAndReloadSettings(host)
    assert host.hasteCompensation._coconutHasteUntil == 102.0
    assert host.hasteCompensation is compensation
    assert host.hasteCompensation.baseMoveSpeed == host.keyboard.ws == 32
    assert host.keyboard.hasteCompensation is compensation
    assert host.keyboard.enableHasteCompensation is False


@given(st.one_of(st.none(), st.booleans(), st.integers(), st.floats(allow_nan=True, allow_infinity=True),
                 st.text(), st.lists(st.integers())))


@example(0)
@example("")
@example(10**400)
def test_movespeed_is_always_a_positive_finite_number(value):
    """A blank, zero or garbage movespeed must never reach the walk maths (division by zero)."""
    result = _normalizeMovespeed(value)
    assert isinstance(result, (int, float)) and not isinstance(result, bool)
    assert math.isfinite(result) and result > 0


@given(st.one_of(st.integers(min_value=1, max_value=10**6), st.floats(min_value=0.1, max_value=1e6)))
def test_valid_movespeed_is_kept(value):
    """A valid saved movespeed is left as it was."""
    assert _normalizeMovespeed(value) == value


@given(st.integers(1, 4 * 60 * 60))
def test_a_cooldown_read_in_game_ends_when_the_game_says(remaining):
    """The time left was only kept in memory, so a settings reload or restart put the full cooldown back."""
    saved = {}
    host = types.SimpleNamespace(collectCooldowns={"honeystorm": 4 * 60 * 60})
    with mock.patch.object(core.settingsManager, "saveSettingFile", lambda name, value, path: saved.update({name: value})), \
            mock.patch.object(core, "time", types.SimpleNamespace(time=lambda: 1_000_000)):
        core.macro.saveTiming(host, "honeystorm", remaining=remaining)
        assert saved["honeystorm"] + 4 * 60 * 60 == 1_000_000 + remaining
        core.macro.saveTiming(host, "honeystorm")
        assert saved["honeystorm"] == 1_000_000


@pytest.mark.parametrize("key, name", [
    (keyboard.KeyCode(vk=5, char="g"), "G"),
    (keyboard.KeyCode(vk=18, char="1"), "1"),
    (keyboard.Key.f1, "F1"),
])
def test_listener_keys_match_the_saved_keybind(key, name):
    assert hotkeys.listener_key_name(key) == name


@pytest.mark.parametrize("key, name", [
    (keyboard.KeyCode(vk=0x47, char=None), "G"),  # Ctrl+Alt+G gives no character
    (keyboard.KeyCode(vk=0x47, char="\u043f"), "G"),  # a Cyrillic layout
    (keyboard.KeyCode(vk=0x61, char="1"), "Numpad1"),
    (keyboard.KeyCode(vk=0x61, char=None), "Numpad1"),  # with Ctrl held
])
def test_windows_keys_are_read_by_their_key_code(monkeypatch, key, name):
    monkeypatch.setattr(hotkeys.sys, "platform", "win32")
    monkeypatch.setattr(hotkeys, "NUMPAD_DIGITS", {0x61: "Numpad1"})
    assert hotkeys.listener_key_name(key) == name


@pytest.mark.parametrize("listener, page", [
    ("Key.alt_gr", "Alt"), ("Key.pause", "Pause"), ("Key.scroll_lock", "ScrollLock"),
    ("Key.num_lock", "NumLock"), ("Key.print_screen", "PrintScreen"), ("Key.menu", "ContextMenu"),
])
def test_named_keys_match_what_the_settings_page_saves(listener, page):
    """The listener uses its own names, so a keybind with one of these keys never fired."""
    assert hotkeys.normalize_key_name(listener) == page
    assert hotkeys.parse_keybind(page) == (page,)


@pytest.mark.parametrize("folder", ["/Users/someone/fuzzy/", "C:\\Users\\someone\\fuzzy\\"])
def test_a_hang_report_leaves_out_the_folder(folder):
    trace = f'Timeout (0:05:00)!\nThread 0x0001 (most recent call first):\n  File "{folder}core.py", line 5 in run\n'
    summary = summarize_hang(trace)
    assert 'File "core.py", line 5 in run' in summary
    assert "someone" not in summary


def test_control_characters_are_letters_only_on_windows(monkeypatch):
    """Ctrl+letter keybinds never fired on Windows, which reports the letter as a control character.
    On macOS numpad Enter is one too, and it read as C."""
    monkeypatch.setattr(hotkeys.sys, "platform", "win32")
    assert hotkeys.listener_key_name(keyboard.KeyCode(vk=0x47, char="\x07")) == "G"
    monkeypatch.setattr(hotkeys.sys, "platform", "darwin")
    assert hotkeys.listener_key_name(keyboard.KeyCode(vk=76, char="\x03")) != "C"


def test_numpad_digits_match_the_saved_keybind():
    """The settings page saves Numpad1, but the listener only saw 1."""
    for vk, name in hotkeys.NUMPAD_DIGITS.items():
        assert hotkeys.listener_key_name(keyboard.KeyCode(vk=vk, char=name[-1])) == name


@pytest.mark.skipif(sys.platform != "darwin", reason="the notch warning is macOS only")
@pytest.mark.parametrize("ticked, warns", [(True, False), (False, True)])
@pytest.mark.parametrize("is_running", [True, False])
def test_no_scaling_warning_once_the_get_info_box_is_ticked(is_running, ticked, warns):
    """The notch and black strip checks can still pass with the box ticked, which repeated the popup."""
    import AppKit
    import Quartz

    app = mock.Mock()
    app.getResourceValue_forKey_error_.return_value = (True, ticked, None)
    # While Roblox runs, another installed copy with the opposite setting must not be read.
    other = mock.Mock()
    other.getResourceValue_forKey_error_.return_value = (True, not ticked, None)
    running = mock.Mock()
    running.runningApplicationsWithBundleIdentifier_.return_value = (
        [mock.Mock(**{"bundleURL.return_value": app})] if is_running else []
    )
    workspace = mock.Mock()
    workspace.sharedWorkspace.return_value.URLForApplicationWithBundleIdentifier_.return_value = other if is_running else app
    screen = mock.Mock()
    screen.mainScreen.return_value.safeAreaInsets.return_value.top = 32.0
    strip = mock.Mock()
    strip.convert.return_value.getextrema.return_value = (0, 0)
    host = types.SimpleNamespace(robloxWindow=types.SimpleNamespace(mw=2048), setRobloxWindowInfo=lambda **_: None)
    with mock.patch.object(AppKit, "NSWorkspace", workspace), mock.patch.object(AppKit, "NSScreen", screen), \
            mock.patch.object(AppKit, "NSRunningApplication", running), \
            mock.patch.object(Quartz, "CGMainDisplayID", return_value=1), \
            mock.patch.object(core.ctypes, "CDLL", side_effect=OSError), \
            mock.patch.object(core.virtual_display, "active", return_value=False), \
            mock.patch.object(core, "mssScreenshot", return_value=strip), \
            mock.patch.object(core, "is_stopped", return_value=False), \
            mock.patch.object(core, "time", types.SimpleNamespace(sleep=lambda _: None)):
        assert core.macro._hasUnscaledMacNotch(host) is warns
