"""The mini window's Always on Top, against a real window. Windows only: macOS uses its own helper."""
import ctypes
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modules.screen import mini_window

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

GWL_EXSTYLE, WS_EX_TOPMOST = -20, 0x8


@pytest.fixture
def window():
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    # WS_OVERLAPPEDWINDOW | WS_VISIBLE
    hwnd = user32.CreateWindowExW(0, "STATIC", mini_window.MINI_TITLE, 0x10CF0000, 50, 50, 340, 232, None, None, None, None)
    assert hwnd, ctypes.WinError(ctypes.get_last_error())
    yield lambda: bool(user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)
    user32.DestroyWindow(hwnd)


def test_always_on_top_turns_on_and_off(window):
    assert not window()
    mini_window.set_on_top(True)
    assert window()
    mini_window.set_on_top(False)
    assert not window()
