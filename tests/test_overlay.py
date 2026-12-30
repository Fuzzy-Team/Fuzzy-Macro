"""The detection overlay: when its helper runs and redraws, how its boxes are drawn on Windows,
and on a real desktop its window."""
import ctypes
import io
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageChops, ImageFont, ImageGrab

from modules.controls import sleep
from modules.misc import ai_gather_common as agc
from modules.screen import overlay

windowsOnly = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
BOXES = [(100, 100, 160, 150, "Haste", "target"), (300, 200, 340, 240, "Focus", "token"), (5, 2, 5, 2, "Edge", "ignored")]


@pytest.fixture
def helper(monkeypatch):
    monkeypatch.setattr(overlay, "_helper", {"directory": None, "process": None, "failed": False, "reader": None, "errors": []})
    yield overlay._helper
    overlay._stop()


class FakeHelper:
    """Stands in for the helper process. `hangs` is how many waits time out before it is gone."""

    def __init__(self, hangs=0):
        self.hangs, self.calls, self.code = hangs, [], None
        self.stderr = io.BytesIO()

    def poll(self):
        return self.code

    def terminate(self):
        self.calls.append("terminate")

    def kill(self):
        self.calls.append("kill")

    def wait(self, timeout):
        if self.hangs:
            self.hangs -= 1
            raise subprocess.TimeoutExpired("overlay", timeout)
        self.code = 0


@pytest.fixture
def started(monkeypatch, helper):
    """Every helper process that was started, none of them real."""
    processes = []

    def popen(*args, **kwargs):
        processes.append(FakeHelper())
        return processes[-1]
    monkeypatch.setattr(overlay.subprocess, "Popen", popen)
    return processes


@pytest.fixture
def run_state(monkeypatch):
    """The macro's shared run state: 2 running, 6 paused, 0 stopping."""
    state = SimpleNamespace(value=2)
    monkeypatch.setattr(sleep, "_run_state", state)
    yield state
    state.value = 2
    sleep.is_paused()  # close the pause the test left in sleep's records


def scan(runtime):
    agc.publish_live_overlay(runtime, True, [], {"box": None}, {}, set())


def published(helper):
    with open(os.path.join(helper["directory"], overlay.FILE)) as handle:
        return json.load(handle)


def gather_runtime():
    return {"capture": {"backend": "mss", "monitor": {"left": 0, "top": 0}, "width": 640, "height": 360},
            "scanner_stop_event": threading.Event()}


def test_the_helper_runs_only_during_a_gather(helper, started, run_state):
    runtime = gather_runtime()
    for _ in range(3):
        scan(runtime)
    assert len(started) == 1
    folder = helper["directory"]
    agc.shutdown_runtime(runtime, lambda *args, **kwargs: None)
    assert started[0].calls == ["terminate"] and helper["process"] is None and not os.path.exists(folder)
    scan(runtime)  # a scan that outlived its gather
    assert len(started) == 1 and helper["process"] is None
    runtime["scanner_stop_event"] = threading.Event()  # the next gather
    scan(runtime)
    assert len(started) == 2 and published(helper)


@pytest.mark.parametrize("state", [6, 0])
def test_nothing_is_published_while_paused_or_stopping(helper, started, run_state, state):
    runtime = gather_runtime()
    scan(runtime)
    before = published(helper)["time"]
    run_state.value = state
    time.sleep(0.02)
    scan(runtime)
    assert published(helper)["time"] == before
    run_state.value = 2  # Resume
    scan(runtime)
    assert published(helper)["time"] > before and len(started) == 1


# seconds between the files' times. 0: every scan lands in the same second on a disk that only keeps whole seconds
@pytest.mark.parametrize("apart", [1, 0])
def test_the_helper_only_redraws_when_what_it_shows_changes(monkeypatch, tmp_path, apart):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(overlay, "time", SimpleNamespace(time=lambda: clock.now))
    box, moved = [0, 0, 10, 10, "Haste", "token"], [5, 0, 15, 10, "Haste", "token"]
    # what is published before each tick, and None for no new scan
    scans = iter([None, [box], [box], [box], [moved], [], [], [box], None, "stale", "stale"])
    ticks, stamp = [], [10**18]

    def tick(seconds):
        ticks.append(seconds)
        boxes = next(scans, "exit")
        if boxes == "stale":
            clock.now += overlay.HOLD
        elif boxes not in (None, "exit"):
            path, new = tmp_path / overlay.FILE, tmp_path / (overlay.FILE + ".tmp")
            new.write_text(json.dumps({"time": clock.now, "x": 0, "y": 0, "w": 640, "h": 360, "boxes": boxes}))
            stamp[0] += apart * 10**9
            os.utime(new, ns=(stamp[0], stamp[0]))
            os.replace(new, path)

    directory = str(tmp_path)
    frames = overlay._frames(directory, tick, lambda: len(ticks) <= 11)
    drawn = [frame and frame["boxes"] for frame in frames]
    assert drawn == [[box], [moved], None, [box], None]
    assert ticks[0] == overlay.IDLE_TICK and ticks[2] == overlay.TICK and ticks[-1] == overlay.IDLE_TICK
    assert not os.path.exists(directory)


@pytest.mark.parametrize("platform, failed", [("win32", False), ("darwin", True)])
def test_a_temp_file_windows_refuses_to_open_only_skips_that_scan(monkeypatch, helper, started, platform, failed):
    monkeypatch.setattr(overlay.sys, "platform", platform)
    monkeypatch.setattr(overlay.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    overlay.publish((0, 0), (640, 360), BOXES)

    def refuse(*args, **kwargs):
        raise PermissionError("in use")
    monkeypatch.setattr(overlay, "open", refuse, raising=False)
    overlay.publish((0, 0), (640, 360), BOXES)
    assert helper["failed"] is failed
    monkeypatch.delattr(overlay, "open")


def test_turning_off_ends_the_helper(monkeypatch, helper, started, capsys):
    overlay.publish((0, 0), (640, 360), BOXES)
    folder = helper["directory"]

    def full(*args):
        raise OSError("disk full")
    monkeypatch.setattr(overlay.os, "replace", full)
    overlay.publish((0, 0), (640, 360), BOXES)
    assert helper["failed"] and started[0].calls == ["terminate"] and not os.path.exists(folder)
    assert "turned off: disk full" in capsys.readouterr().out


def test_an_old_helpers_late_line_stays_out_of_the_next_ones_error(helper, started):
    overlay.publish((0, 0), (640, 360), BOXES)
    old = helper["errors"]
    overlay.stop()
    assert helper["reader"] is None
    overlay.publish((0, 0), (640, 360), BOXES)
    helper["reader"].join(5)
    overlay._read_errors(io.BytesIO(b"from the old helper\n"), old)
    assert overlay._helper_errors() == ""


def test_no_thread_to_read_the_errors_turns_the_overlay_off(monkeypatch, helper, started, capsys):
    def refuse(self):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(overlay.threading.Thread, "start", refuse)
    overlay.publish((0, 0), (640, 360), BOXES)
    assert helper["failed"] and started[0].calls == ["terminate"] and helper["process"] is None
    assert "turned off: can't start new thread" in capsys.readouterr().out


@pytest.mark.parametrize("code, reported", [(1, True), (0, False)])
def test_stop_reports_a_helper_that_already_crashed(helper, started, capsys, code, reported):
    overlay.publish((0, 0), (640, 360), BOXES)
    started[0].code = code
    overlay.stop()
    assert helper["failed"] is reported and helper["process"] is None
    assert ("turned off: the helper exited" in capsys.readouterr().out) is reported


@pytest.mark.parametrize("hangs", [1, 2])
def test_a_helper_that_ignores_terminate_is_killed(helper, hangs):
    process = FakeHelper(hangs)
    helper["process"] = process
    overlay.stop()
    assert process.calls == ["terminate", "kill"] and helper["process"] is None


def test_an_error_before_the_helper_runs_is_reported(monkeypatch, helper, tmp_path, capsys):
    broken = tmp_path / "broken.py"
    broken.write_text("import no_such_module_for_the_overlay\n")
    monkeypatch.setattr(overlay, "__file__", str(broken))
    end = time.time() + 20
    while not helper["failed"] and time.time() < end:
        overlay.publish((0, 0), (640, 360), BOXES)
        time.sleep(0.05)
    assert "no_such_module_for_the_overlay" in capsys.readouterr().out
    assert helper["process"] is None and helper["directory"] is None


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
    helper.update(directory=str(tmp_path), process=FakeHelper())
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


def test_boxes_reach_the_stream_without_the_overlay(monkeypatch, helper, started, run_state, tmp_path):
    monkeypatch.setattr(overlay, "STREAM_FILE", str(tmp_path / "stream_boxes.json"))
    runtime = gather_runtime()
    runtime["last_sprinkler_detection"] = {"time": time.time(), "box": (10, 20, 30, 40), "label": "Supreme"}
    reader = overlay.BoxReader(overlay.STREAM_FILE)
    agc.publish_live_overlay(runtime, False, [], {"box": None}, {}, set())
    assert reader.latest() is None
    monkeypatch.setattr(overlay, "on_stream", True)
    agc.publish_live_overlay(runtime, False, [], {"box": None}, {}, set())
    assert started == []
    assert reader.latest() == {"x": 0, "y": 0, "w": 640, "h": 360, "boxes": [[10, 20, 30, 40, "Supreme Sprinkler", "sprinkler"]]}
    monkeypatch.setattr(overlay, "HOLD", -1)
    assert reader.latest() is None


def test_boxes_land_on_the_right_spot_of_a_resized_frame():
    """The game sits at (100, 50) of a display captured at half size."""
    frame = np.zeros((500, 800, 4), np.uint8)
    frame.setflags(write=False)
    monitor = {"left": -200, "top": 0, "width": 1600, "height": 1000}
    view = {"x": 100, "y": 50, "w": 1280, "h": 720, "boxes": [[200, 200, 300, 260, "Haste", "target"]]}
    drawn = overlay.draw_on_frame(frame, monitor, view)
    gold = [58, 193, 255, 255]
    assert drawn[125, 275].tolist() == drawn[155, 275].tolist() == drawn[140, 250].tolist() == drawn[140, 300].tolist() == gold
    assert not drawn[140, 275].any() and not drawn[300, 600].any() and not frame.any()
    view["y"] = -1080  # Roblox on a display above
    assert not overlay.draw_on_frame(frame, monitor, view).any()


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
    folder = helper["directory"]
    overlay.stop()
    assert not os.path.exists(folder)
