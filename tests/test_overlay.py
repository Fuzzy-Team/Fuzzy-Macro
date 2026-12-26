"""The detection overlay: how its boxes are drawn on Windows, and on a real desktop its window."""
import ctypes
import os
import sys
import time
from types import SimpleNamespace

import pytest
from PIL import Image, ImageChops, ImageFont, ImageGrab

from modules.screen import overlay

windowsOnly = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
BOXES = [(100, 100, 160, 150, "Haste", "target"), (300, 200, 340, 240, "Focus", "token"), (5, 2, 5, 2, "Edge", "ignored")]


@pytest.fixture
def helper(monkeypatch):
    monkeypatch.setattr(overlay, "_helper", {"directory": None, "process": None, "failed": False})
    yield overlay._helper
    if overlay._helper["process"]:
        overlay._stop()


def test_boxes_are_drawn_with_the_opacity_multiplied_in():
    font = ImageFont.load_default()
    if not isinstance(font, ImageFont.FreeTypeFont):
        pytest.skip("this Pillow has no scalable font of its own")
    image = overlay.draw_boxes((640, 360), BOXES, font)
    assert image.getpixel((130, 100)) == (58, 193, 255, 255)  # blue, green, red, opacity
    assert image.getpixel((320, 200)) == tuple(round(value * 0.85) for value in (222, 236, 246, 255))
    assert image.getpixel((130, 125)) == image.getpixel((600, 300)) == (0, 0, 0, 0)
    assert image.getpixel((103, 88)) == (58, 193, 255, 255)  # its label sits above the box


def test_a_file_the_helper_is_reading_only_skips_that_scan(monkeypatch, helper, tmp_path):
    class Running:
        def poll(self):
            return None
    helper.update(directory=str(tmp_path), process=Running())
    monkeypatch.setattr(overlay.sys, "platform", "win32")
    replace = os.replace

    def refuse(*args):
        raise PermissionError("in use")
    monkeypatch.setattr(overlay.os, "replace", refuse)
    overlay.publish((0, 0), (640, 360), BOXES)
    assert not helper["failed"]
    monkeypatch.setattr(overlay.os, "replace", replace)
    overlay.publish((0, 0), (640, 360), BOXES)
    assert (tmp_path / overlay.FILE).exists()
    helper["process"] = None


@pytest.mark.parametrize("build, real, tooOld", [
    (9200, (10, 0, 19045), False),  # Python is told it runs on Windows 8
    (9200, (10, 0, 19041), False),
    (22631, (10, 0, 22631), False),
    (9200, (10, 0, 18362), True),
    (18363, (10, 0, 18362), True),
    (9200, (6, 2, 9200), False),  # the real version couldn't be read, so it is worth a try
])
def test_the_real_windows_version_decides_if_it_is_too_old(monkeypatch, build, real, tooOld):
    version = SimpleNamespace(build=build, platform_version=real)
    monkeypatch.setattr(overlay.sys, "getwindowsversion", lambda: version, raising=False)
    assert overlay._windows_too_old() is tooOld


@windowsOnly
def test_the_window_shows_over_everything_but_not_in_a_screenshot(helper):
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.restype = user32.GetForegroundWindow.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    front = user32.GetForegroundWindow()

    def shown():
        window = user32.FindWindowW(None, overlay.WINDOW_TITLE)
        return window if window and user32.IsWindowVisible(window) else None

    window, end = None, time.time() + 20
    while window is None and time.time() < end:
        overlay.publish((40, 30), (640, 360), [(0, 0, 639, 359, "Haste", "target")])
        assert not helper["failed"], overlay._helper_errors()
        time.sleep(0.1)
        window = shown()
    assert window
    rect, affinity = wintypes.RECT(), wintypes.DWORD()
    user32.GetWindowRect(window, ctypes.byref(rect))
    assert (rect.left, rect.top, rect.right, rect.bottom) == (40, 30, 680, 390)
    assert user32.GetWindowLongW(window, -20) & 0x80028 == 0x80028  # layered, topmost and click-through
    assert user32.GetWindowDisplayAffinity(window, ctypes.byref(affinity)) and affinity.value == 0x11
    assert user32.GetForegroundWindow() == front
    # the target's colour along the top edge would show up if captures saw the window
    edge = ImageGrab.grab((60, 30, 660, 31), all_screens=True).convert("RGB")
    drawn = Image.new("RGB", edge.size, overlay.STYLES["target"][0])
    assert ImageChops.difference(edge, drawn).getbbox() is not None
    time.sleep(overlay.HOLD + 0.5)
    assert shown() is None  # no new boxes, so it hides
    overlay._stop()
    assert not os.path.exists(helper["directory"])
