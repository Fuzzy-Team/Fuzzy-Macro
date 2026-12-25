"""The mini window: where its position is saved, and on a real Windows window its size and Always on Top."""
import ctypes
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modules.screen import mini_window

windowsOnly = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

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


@windowsOnly
def test_always_on_top_turns_on_and_off(window):
    assert not window()
    mini_window.set_on_top(True)
    assert window()
    mini_window.set_on_top(False)
    assert not window()


@pytest.fixture
def folders(monkeypatch, tmp_path):
    """The macro runs from src/, and 1.5.0 saved the position relative to it."""
    (tmp_path / "src").mkdir()
    monkeypatch.chdir(tmp_path / "src")
    saved = tmp_path / "src/data/user/mini_window.json"
    monkeypatch.setattr(mini_window.settingsManager, "getProjectRoot", lambda: str(tmp_path))
    return saved, tmp_path / "src/src/data/user/mini_window.json"


def test_a_position_saved_in_the_wrong_folder_is_moved(folders):
    saved, old = folders
    old.parent.mkdir(parents=True)
    old.write_text('{"position": [10, 20]}')
    assert mini_window._position_file() == str(saved)
    assert saved.read_text() == '{"position": [10, 20]}'
    assert not old.parent.parent.parent.exists()


def test_a_newer_position_is_not_overwritten_by_the_old_one(folders):
    saved, old = folders
    for path, text in ((saved, "new"), (old, "old")):
        path.parent.mkdir(parents=True)
        path.write_text(text)
    os.utime(old, (1, 1))
    mini_window._position_file()
    assert saved.read_text() == "new" and not old.exists()


def test_the_saved_position_survives_running_from_the_project_folder(folders, monkeypatch):
    saved, _ = folders
    saved.parent.mkdir(parents=True)
    saved.write_text("kept")
    monkeypatch.chdir(saved.parents[3])
    mini_window._position_file()
    assert saved.read_text() == "kept"


def test_a_later_position_in_the_old_folder_wins(folders):
    saved, old = folders
    for path, text in ((saved, "earlier"), (old, "later")):
        path.parent.mkdir(parents=True)
        path.write_text(text)
    os.utime(saved, (1, 1))
    mini_window._position_file()
    assert saved.read_text() == "later" and not old.exists()


@windowsOnly
def test_the_window_grows_until_the_page_shows_all_its_content(window):
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    hwnd = mini_window._find_windows(mini_window.MINI_TITLE)[0]
    scale = (user32.GetDpiForWindow(wintypes.HWND(hwnd)) if hasattr(user32, "GetDpiForWindow") else 96) / 96

    def height():
        rect = wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        return rect.bottom - rect.top

    before = height()
    mini_window.fit_height(300, 260)  # the page sees 40 px less than it needs
    assert height() == before + round(40 * scale)
    mini_window.fit_height(300, 260)  # reported again before the page saw the resize
    assert height() == before + round(40 * scale)
    mini_window.fit_height(300, 300)
    assert height() == before + round(40 * scale)
