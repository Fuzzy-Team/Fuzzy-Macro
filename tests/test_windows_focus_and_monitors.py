"""Tests for Windows Roblox foreground focus, primary monitor selection, and rightDragBy safety."""
import types

import pytest

from modules.controls import mouse
from modules.misc import ai_gather_common, appManager
from modules.screen import mss_session


class FakeUser32:
    def __init__(
        self,
        foreground=100,
        iconic=(),
        thread_ids=None,
        ancestors=None,
        direct_ok=False,
        attach_ok=True,
        alt_ok=True,
        style=0xC00000,
    ):
        self.foreground = foreground
        self.iconic = set(iconic)
        self.thread_ids = dict(thread_ids or {})
        self.ancestors = dict(ancestors or {})
        self.direct_ok = direct_ok
        self.attach_ok = attach_ok
        self.alt_ok = alt_ok
        self.style = style
        self.attached = set()
        self.alt_down = False
        self.calls = []

    def GetAncestor(self, hwnd, _flags):
        return self.ancestors.get(hwnd, hwnd)

    def IsIconic(self, hwnd):
        return hwnd in self.iconic

    def ShowWindow(self, hwnd, cmd):
        self.calls.append(("ShowWindow", hwnd, cmd))
        if cmd == 9:
            self.iconic.discard(hwnd)
        return 1

    def GetForegroundWindow(self):
        return self.foreground

    def GetWindowThreadProcessId(self, hwnd, _pid_ptr):
        return self.thread_ids.get(hwnd, 0)

    def AttachThreadInput(self, src, dst, attach):
        self.calls.append(("AttachThreadInput", src, dst, bool(attach)))
        if attach:
            if not self.attach_ok:
                return 0
            self.attached.add((src, dst))
            return 1
        self.attached.discard((src, dst))
        return 1

    def BringWindowToTop(self, hwnd):
        self.calls.append(("BringWindowToTop", hwnd))
        return 1

    def SetForegroundWindow(self, hwnd):
        self.calls.append(("SetForegroundWindow", hwnd))
        if self.direct_ok or (self.attach_ok and self.attached) or (self.alt_ok and self.alt_down):
            self.foreground = hwnd
            return 1
        return 0

    def keybd_event(self, vk, _scan, flags, _extra):
        self.calls.append(("keybd_event", vk, flags))
        if vk == 0x12:
            self.alt_down = not bool(flags & 0x0002)

    def GetWindowLongW(self, _hwnd, _idx):
        return self.style


def _patch_win_focus(monkeypatch, fake_user32, windows, sizes, cur_tid=10):
    monkeypatch.setattr(appManager, "user32", fake_user32, raising=False)
    monkeypatch.setattr(appManager, "kernel32", types.SimpleNamespace(GetCurrentThreadId=lambda: cur_tid), raising=False)
    monkeypatch.setattr(appManager, "_robloxWindows", lambda: list(windows), raising=False)
    monkeypatch.setattr(appManager, "_clientBounds", lambda hwnd: sizes[hwnd], raising=False)


def test_open_app_win_picks_main_window_and_uses_attach_thread_input(monkeypatch):
    user32 = FakeUser32(
        foreground=999,
        thread_ids={999: 20, 200: 30},
        direct_ok=False,
        attach_ok=True,
    )
    sizes = {100: (0, 0, 50, 50), 200: (0, 0, 1920, 1080)}
    _patch_win_focus(monkeypatch, user32, [100, 200], sizes, cur_tid=10)

    assert appManager.openAppWin("Roblox") is True
    assert user32.foreground == 200
    assert user32.attached == set()
    # SW_SHOW preserves maximized state instead of calling SW_RESTORE on a non-iconic window.
    assert ("ShowWindow", 200, 5) in user32.calls
    assert ("ShowWindow", 200, 9) not in user32.calls
    # AttachThreadInput succeeded, so Alt fallback was not needed.
    assert not any(call[0] == "keybd_event" for call in user32.calls)


def test_open_app_win_restores_minimized_window_and_falls_back_to_alt(monkeypatch):
    user32 = FakeUser32(
        foreground=999,
        iconic={300},
        thread_ids={999: 20, 300: 30},
        direct_ok=False,
        attach_ok=False,
        alt_ok=True,
    )
    # Minimized windows report 0x0 client bounds; openAppWin should pick the iconic window over a tiny helper.
    sizes = {100: (0, 0, 0, 0), 300: (0, 0, 0, 0)}
    _patch_win_focus(monkeypatch, user32, [100, 300], sizes, cur_tid=10)

    assert appManager.openAppWin("Roblox") is True
    assert user32.foreground == 300
    assert ("ShowWindow", 300, 9) in user32.calls
    assert user32.alt_down is False
    key_calls = [call for call in user32.calls if call[0] == "keybd_event"]
    assert key_calls == [("keybd_event", 0x12, 0x0001), ("keybd_event", 0x12, 0x0003)]


def test_open_app_win_releases_alt_even_if_set_foreground_raises(monkeypatch):
    user32 = FakeUser32(foreground=999, thread_ids={999: 20, 200: 30}, direct_ok=False, attach_ok=False)
    real_set = user32.SetForegroundWindow

    def boom_on_alt(hwnd):
        if user32.alt_down:
            raise RuntimeError("boom")
        return real_set(hwnd)

    user32.SetForegroundWindow = boom_on_alt
    _patch_win_focus(monkeypatch, user32, [200], {200: (0, 0, 1280, 720)}, cur_tid=10)

    with pytest.raises(RuntimeError, match="boom"):
        appManager.openAppWin("Roblox")
    assert user32.alt_down is False


def test_enter_roblox_fullscreen_win_targets_main_window_not_helper(monkeypatch):
    user32 = FakeUser32(foreground=200, direct_ok=True, style=0xC00000)
    sizes = {100: (0, 0, 40, 40), 200: (0, 0, 1920, 1080)}
    _patch_win_focus(monkeypatch, user32, [100, 200], sizes)
    pressed = []
    monkeypatch.setattr(appManager, "_fullscreenRequested", None, raising=False)
    monkeypatch.setattr(appManager, "pydirectinput", types.SimpleNamespace(press=pressed.append), raising=False)
    monkeypatch.setattr(appManager.time, "sleep", lambda _s: None)

    appManager.enterRobloxFullscreenWin()
    assert pressed == ["f11"]
    assert appManager._fullscreenRequested == 200


def test_open_app_win_detaches_threads_if_set_foreground_raises(monkeypatch):
    user32 = FakeUser32(foreground=999, thread_ids={999: 20, 200: 30}, direct_ok=False, attach_ok=True)
    real_set = user32.SetForegroundWindow

    def boom_when_attached(hwnd):
        if user32.attached:
            raise RuntimeError("attach boom")
        return real_set(hwnd)

    user32.SetForegroundWindow = boom_when_attached
    _patch_win_focus(monkeypatch, user32, [200], {200: (0, 0, 1280, 720)}, cur_tid=10)

    with pytest.raises(RuntimeError, match="attach boom"):
        appManager.openAppWin("Roblox")
    assert user32.attached == set()


def test_store_roblox_uses_root_frame_for_focus_and_fullscreen(monkeypatch):
    # Store version enumerates content child 201 whose GA_ROOT frame is 200.
    user32 = FakeUser32(
        foreground=999,
        thread_ids={999: 20, 200: 30},
        ancestors={201: 200},
        direct_ok=False,
        attach_ok=True,
        style=0xC00000,
    )
    sizes = {100: (0, 0, 40, 40), 201: (0, 0, 1920, 1080)}
    _patch_win_focus(monkeypatch, user32, [100, 201], sizes, cur_tid=10)
    pressed = []
    monkeypatch.setattr(appManager, "_fullscreenRequested", None, raising=False)
    monkeypatch.setattr(appManager, "pydirectinput", types.SimpleNamespace(press=pressed.append), raising=False)
    monkeypatch.setattr(appManager.time, "sleep", lambda _s: None)

    appManager.enterRobloxFullscreenWin()
    assert user32.foreground == 200
    assert pressed == ["f11"]
    assert appManager._fullscreenRequested == 200


def test_primary_monitor_picks_origin_monitor_for_stream_and_ai_gather(monkeypatch):
    monitors = [
        {"left": -2560, "top": 0, "width": 4480, "height": 1440},
        {"left": -2560, "top": 0, "width": 2560, "height": 1440},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]
    assert mss_session.primary_monitor(monitors) is monitors[2]

    # Secondary monitor positioned above primary (top < 0)
    stacked = [
        {"left": 0, "top": -1080, "width": 1920, "height": 2160},
        {"left": 0, "top": -1080, "width": 1920, "height": 1080},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]
    assert mss_session.primary_monitor(stacked) is stacked[2]

    # Single-entry, single-monitor, and offset fallbacks
    only_one = [{"left": 0, "top": 0, "width": 1280, "height": 720}]
    assert mss_session.primary_monitor(only_one) is only_one[0]
    single = [
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]
    assert mss_session.primary_monitor(single) is single[1]
    offset = [
        {"left": 100, "top": 0, "width": 1920, "height": 1080},
        {"left": 100, "top": 0, "width": 1920, "height": 1080},
    ]
    assert mss_session.primary_monitor(offset) is offset[1]

    from modules.screen import virtual_display

    fake_session = types.SimpleNamespace(monitors=monitors)
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    monkeypatch.setattr(ai_gather_common, "mss", object())
    monkeypatch.setattr(mss_session, "new_mss", lambda: fake_session)

    cap = ai_gather_common.build_capture(viewport=None, capture_backend="mss")
    assert cap["monitor"] == {"left": 0, "top": 0, "width": 1920, "height": 1080}


def test_right_drag_by_skips_when_roblox_window_gone_on_windows(monkeypatch):
    events = []
    fake_user32 = types.SimpleNamespace(mouse_event=lambda *args: events.append(args))
    fake_ctypes = types.SimpleNamespace(windll=types.SimpleNamespace(user32=fake_user32))
    monkeypatch.setattr(mouse, "IS_WINDOWS", True)
    monkeypatch.setattr(mouse, "ctypes", fake_ctypes, raising=False)
    monkeypatch.setattr(mouse, "MOUSEEVENTF_MOVE", 0x0001, raising=False)
    monkeypatch.setattr(mouse.virtual_display, "input_allowed", lambda _kind: True)
    monkeypatch.setattr(mouse, "robloxWindowGone", lambda: True, raising=False)

    assert mouse.rightDragBy(15, -5) is False
    assert events == []

    monkeypatch.setattr(mouse, "robloxWindowGone", lambda: False, raising=False)
    mouse.rightDragBy(15, -5)
    assert events == [(0x0001, 15, -5, 0, 0)]
