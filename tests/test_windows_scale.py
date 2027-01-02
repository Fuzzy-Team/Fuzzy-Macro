"""The macro at a Windows display scale over 100%, where Roblox draws its interface bigger."""
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.controls import mouse
from modules.macro import screen as screen_mod
from modules.misc import ai_gather_common as agc
from modules.misc import appManager, roblox_settings
from modules.screen import mini_window, overlay, screenshot, windows_scale

SRC = Path(__file__).resolve().parents[1] / "src"
TESTS = Path(__file__).resolve().parent


def windows(monkeypatch, percent, bounds=(0, 0, 1920, 1080)):
    """Windows at this display scale, with Roblox at these real bounds. Returns its bounds in the 100% view."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(windows_scale, "_view", None)
    monkeypatch.setattr(windows_scale, "_tracked", None)
    monkeypatch.setattr(roblox_settings, "windows_display_scale", lambda window: percent)
    monkeypatch.setattr(appManager, "mainRobloxWindowWin", lambda: 123)
    monkeypatch.setattr(appManager, "_clientBounds", lambda window: bounds, raising=False)
    for module in (appManager, screenshot):  # what appManager does on Windows
        monkeypatch.setattr(module, "getWindowSize", appManager.getWindowSizeWin)
    return appManager.getWindowSize("roblox roblox")


def show(monkeypatch, frame, left=0, top=0):
    """Put a real-pixel frame on the screen and note what gets captured."""
    grabbed = []

    def grab(x, y, w, h):
        grabbed.append((x, y, w, h))
        return frame[y - top:y - top + h, x - left:x - left + w].copy()

    monkeypatch.setattr(screenshot.screen_stream, "grab", grab)
    return grabbed


def fake_mouse(monkeypatch, position=(0, 0)):
    moves = []
    monkeypatch.setattr(mouse, "pag", SimpleNamespace(
        moveTo=lambda x, y, *a: moves.append((x, y)),
        move=lambda x, y, **k: moves.append((x, y)),
        position=lambda: position))
    monkeypatch.setattr(mouse, "pynputMouse", SimpleNamespace(position=None))
    monkeypatch.setattr(mouse, "reportMove", lambda: None)
    return moves


@pytest.mark.parametrize("percent, bounds, view", [
    (125, (0, 0, 1920, 1080), (0, 0, 1536, 864)),
    (150, (1920, 0, 2560, 1440), (1920, 0, 1706, 960)),
    (200, (-3840, 100, 3840, 2160), (-3840, 100, 1920, 1080)),
    (100, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
    (None, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
])
def test_roblox_looks_the_size_it_would_be_at_100(monkeypatch, percent, bounds, view):
    assert windows(monkeypatch, percent, bounds) == view
    left, top, width, height = view
    x, y, w, h = windows_scale.toScreenArea(*view)
    assert (x, y) == bounds[:2]
    assert bounds[2] - 2 <= w <= bounds[2] and bounds[3] - 2 <= h <= bounds[3]  # never past the edge


def test_windows_restores_the_tracked_window(monkeypatch):
    previous = windows_scale._tracked
    with monkeypatch.context() as local:
        windows(local, 150)
    assert windows_scale._tracked is previous


def test_the_scale_is_found_without_asking_for_the_window_first(monkeypatch):
    windows(monkeypatch, 125, (100, 50, 1600, 900))
    monkeypatch.setattr(windows_scale, "_view", None)
    assert windows_scale.toScreen(110, 60) == (112, 62)


def test_a_changed_scale_is_picked_up(monkeypatch):
    windows(monkeypatch, 125)
    assert windows_scale.current() == 1.25
    monkeypatch.setattr(roblox_settings, "windows_display_scale", lambda window: 150)
    assert appManager.getWindowSize("roblox roblox") == (0, 0, 1280, 720)
    assert windows_scale.current() == 1.5


def test_screenshots_are_shrunk_and_clicks_land_on_the_real_spot(monkeypatch):
    left, top, width, height = windows(monkeypatch, 125, (1920, 40, 1920, 1080))
    frame = np.zeros((1080, 1920, 4), np.uint8)
    frame[500:550, 1000:1050] = (10, 200, 90, 255)  # a button
    grabbed = show(monkeypatch, frame, 1920, 40)

    shot = screenshot.mssScreenshotNP(left, top, width, height)
    assert grabbed == [(1920, 40, 1920, 1080)]
    assert shot.shape == (864, 1536, 4)
    rows, columns = np.nonzero(shot[:, :, 1] == 200)
    assert (rows.min(), rows.max(), columns.min(), columns.max()) == (400, 439, 800, 839)

    moves = fake_mouse(monkeypatch)
    x, y = left + int(columns.mean()), top + int(rows.mean())
    mouse.moveTo(x, y)
    mouse.teleport(x, y)
    for realX, realY in moves:
        assert abs(realX - (1920 + 1025)) <= 2 and abs(realY - (40 + 525)) <= 2

    fake_mouse(monkeypatch, position=moves[0])
    assert mouse.getPos() == pytest.approx((x, y), abs=0.5)
    clicked = fake_mouse(monkeypatch)
    monkeypatch.setattr(mouse, "click", lambda kind: None)
    mouse.clickToLeaveText(x, y)
    assert clicked == moves[:1]
    moves = fake_mouse(monkeypatch)
    mouse.moveBy(10, 15)
    assert moves == [(12, 19)]


def test_every_kind_of_screenshot_has_the_size_asked_for(monkeypatch, tmp_path):
    windows(monkeypatch, 150)
    show(monkeypatch, np.full((1080, 1920, 4), (30, 60, 90, 0), np.uint8))
    for area in ((0, 0, 1280, 720), (11, 7, 400, 141), (5.5, 9.9, 33.4, 21.2), (640, 27, 1, 1)):
        size = int(area[2]), int(area[3])
        assert screenshot.mssScreenshotNP(*area).shape == (size[1], size[0], 4)
        image = screenshot.mssScreenshot(*area)
        assert (image.size, image.mode, image.getpixel((0, 0))) == (size, "RGB", (90, 60, 30))
        image = screenshot.mssScreenshotPillowRGBA(*area)
        assert (image.size, image.mode, image.getpixel((0, 0))) == (size, "RGBA", (90, 60, 30, 255))
    hidden = []
    monkeypatch.setattr(screenshot.screen_stream, "grab_without_notifications",
                        lambda *area: hidden.append(area) or screenshot.screen_stream.grab(*area))
    path = tmp_path / "roblox.png"
    screenshot.screenshotRobloxWindow(str(path))
    assert hidden == [(0, 0, 1920, 1080)]
    assert cv2.imread(str(path)).shape == (720, 1280, 3)


@pytest.mark.parametrize("percent", [100, 125, 150, 175])
@pytest.mark.parametrize("bounds", [(0, 0, 1920, 1080), (301, 77, 1200, 800)])
def test_a_screenshot_without_an_area_is_the_whole_screen(monkeypatch, percent, bounds):
    windows(monkeypatch, percent, bounds)
    monkeypatch.setattr(screenshot, "mw", 1920)
    monkeypatch.setattr(screenshot, "mh", 1080)
    grabbed = show(monkeypatch, np.zeros((1080, 1920, 4), np.uint8))
    for take in (screenshot.mssScreenshot, screenshot.mssScreenshotPillowRGBA):
        image = take()
        assert grabbed[-1] == (0, 0, 1920, 1080)
        assert image.size == (int(1920 * 100 / percent), int(1080 * 100 / percent))


def test_mss_is_used_when_the_fast_capture_has_nothing(monkeypatch):
    windows(monkeypatch, 125)
    monkeypatch.setattr(screenshot.screen_stream, "grab", lambda *area: None)
    asked = []
    monkeypatch.setattr(screenshot, "_grabMss", lambda x, y, w, h: asked.append((x, y, w, h)) or np.zeros((h, w, 4), np.uint8))
    assert screenshot.mssScreenshotNP(80, 40, 400, 140).shape == (140, 400, 4)
    assert asked == [(100, 50, 500, 175)]


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_nothing_changes_at_100_or_on_a_mac(monkeypatch, platform):
    windows(monkeypatch, 100)
    monkeypatch.setattr(sys, "platform", platform)
    if platform == "darwin":
        monkeypatch.setattr(windows_scale, "_view", (1.25, 0, 0))
    grabbed = show(monkeypatch, np.zeros((1080, 1920, 4), np.uint8))
    moves = fake_mouse(monkeypatch, position=(31, 17))
    assert screenshot.mssScreenshotNP(760, 55, 400, 140).shape == (140, 400, 4)
    assert grabbed == [(760, 55, 400, 140)]
    mouse.moveTo(30, 113)
    mouse.moveBy(0, 3)
    assert moves == [(30, 113), (0, 3)]
    assert mouse.getPos() == (31, 17)


@pytest.mark.parametrize("percent, found", [(125, True), (100, False)])
def test_the_real_cannon_prompt_at_125_is_found(monkeypatch, percent, found):
    monkeypatch.chdir(SRC)
    screen = np.zeros((1072, 1920, 4), np.uint8)
    prompt = cv2.imread(str(TESTS / "prompt-cannon-125-scale.jpg"))  # from a 1920x1072 recording at 125%
    screen[60:240, 700:1220, :3] = prompt
    bounds = windows(monkeypatch, percent, (0, 0, 1920, 1072))
    show(monkeypatch, screen)
    host = screen_mod.ScreenMixin()
    host.robloxWindow = SimpleNamespace(**dict(zip(("mx", "my", "mw", "mh"), bounds)), yOffset=21, multi=1, display_type="built-in")
    host.adjustImage = lambda folder, name: screen_mod.adjustImage(folder, name, "built-in")
    assert bool(host.isBesideEImage("cannon")) is found
    assert bool(host.isBesideEImage("ebutton")) is found
    assert not host.isBesideEImage("makehoney")


def test_ai_gather_sees_the_100_view_and_draws_over_the_real_game(monkeypatch):
    bounds = windows(monkeypatch, 125, (1920, 0, 1920, 1080))
    grabbed = show(monkeypatch, np.zeros((1080, 1920, 4), np.uint8), 1920)
    monkeypatch.setattr("modules.screen.mss_session.new_mss", lambda **k: SimpleNamespace(monitors=[]))
    viewport = SimpleNamespace(**dict(zip(("mx", "my", "mw", "mh"), bounds)))
    capture = agc.build_capture(viewport, "mss")
    assert (capture["width"], capture["height"]) == (1536, 864)
    assert agc.grab_frame({"capture": capture}).shape == (864, 1536, 4)
    assert grabbed == [(1920, 0, 1920, 1080)]
    pillow = agc.build_capture(viewport, "pillow")
    assert (pillow["bbox"], pillow["width"], pillow["height"]) == ((1920, 0, 3840, 1080), 1536, 864)

    def grab(bbox, all_screens=False):
        # Pillow crops from the primary display only unless asked for the whole desktop.
        assert all_screens and bbox == (1920, 0, 3840, 1080)
        return screenshot.Image.new("RGB", (1920, 1080), (1, 2, 3))

    monkeypatch.setattr(agc.ImageGrab, "grab", grab)
    assert agc.grab_frame({"capture": pillow}).shape == (864, 1536, 3)

    shown = []
    monkeypatch.setattr(overlay, "publish", lambda **view: shown.append(view))
    monkeypatch.setattr(overlay, "on_stream", False)
    monkeypatch.setattr(agc, "detection_boxes", lambda *a: [(80, 40, 120, 60, "", "token")])
    agc.publish_live_overlay({"capture": capture}, True, [(None, 0, 0.9)], None, {0: "Honey Token"}, ())
    assert (shown[0]["origin"], shown[0]["size"]) == ((1920, 0), (1920, 1080))
    assert shown[0]["boxes"] == [(100, 50, 150, 75, "Honey", "token")]


@pytest.mark.parametrize("primary, game", [(100, 150), (150, 100), (150, 200)])
def test_primary_monitor_uses_its_own_scale_without_a_viewport(monkeypatch, primary, game):
    windows(monkeypatch, game, (-1920, 40, 1920, 1080))
    monkeypatch.setattr(roblox_settings, "windows_display_scale", lambda window: game if window else primary)
    monkeypatch.setattr(screenshot, "mw", 600)
    monkeypatch.setattr(screenshot, "mh", 300)
    frame = np.zeros((300, 600, 4), np.uint8)
    grabbed = show(monkeypatch, frame)
    monitors = [{"left": 0, "top": 0, "width": 600, "height": 300}]
    monkeypatch.setattr("modules.screen.mss_session.new_mss", lambda: SimpleNamespace(monitors=monitors))
    monkeypatch.setattr(agc, "_grab_pillow", lambda capture: screenshot.Image.fromarray(frame[:, :, :3]))
    size = 60000 // primary, 30000 // primary
    for take in (screenshot.mssScreenshot, screenshot.mssScreenshotPillowRGBA):
        assert take().size == size
    for backend in ("mss", "pillow"):
        capture = agc.build_capture(None, backend)
        assert agc.grab_frame({"capture": capture}).shape[:2] == size[::-1]
    assert grabbed == [(0, 0, 600, 300)] * 3
    assert windows_scale.current() == game / 100


def test_capture_uses_one_view_even_when_roblox_moves(monkeypatch):
    windows(monkeypatch, 150)
    views = iter([(1.5, 0, 0), (2, -1920, 50)])
    monkeypatch.setattr(windows_scale, "snapshot", lambda: next(views))
    grabbed = show(monkeypatch, np.zeros((300, 600, 4), np.uint8))
    assert screenshot.mssScreenshotNP(40, 40, 100, 50).shape == (50, 100, 4)
    assert grabbed == [(60, 60, 150, 75)]


@pytest.mark.parametrize("percent", [125, 150, 175, 200, 225])
def test_zoom_keeps_more_detail_from_the_same_screen_area(monkeypatch, percent):
    windows(monkeypatch, percent)
    frame = np.zeros((300, 600, 4), np.uint8)
    frame[:, ::2] = 255
    grabbed = show(monkeypatch, frame)
    shot = screenshot.mssScreenshotNP(40, 40, 100, 40, zoom=2)
    x, y, w, h = grabbed[0]
    assert (x, y, w, h) == (percent * 2 // 5, percent * 2 // 5, percent, percent * 2 // 5)
    expected = cv2.resize(frame[y:y+h, x:x+w], (200, 80), interpolation=cv2.INTER_CUBIC if percent < 200 else cv2.INTER_AREA)
    np.testing.assert_array_equal(shot, expected)


@pytest.mark.parametrize("percent", [100, 125, 150, 200])
def test_camera_drag_keeps_sensitivity_counts_at_any_scale(monkeypatch, percent):
    windows(monkeypatch, percent, (-1920, 50, 1920, 1080))
    events = []
    user32 = SimpleNamespace(mouse_event=lambda *args: events.append(args))
    monkeypatch.setattr(mouse, "ctypes", SimpleNamespace(windll=SimpleNamespace(user32=user32)), raising=False)
    monkeypatch.setattr(mouse, "IS_WINDOWS", True)
    monkeypatch.setattr(mouse, "MOUSEEVENTF_MOVE", 1, raising=False)
    monkeypatch.setattr(mouse, "robloxWindowGone", lambda: False, raising=False)
    mouse.rightDragBy(-120, 40)
    assert events == [(1, -120, 40, 0, 0)]


def test_the_boost_tracker_window_goes_to_the_real_right_edge(monkeypatch):
    windows(monkeypatch, 125)
    monkeypatch.setattr(appManager, "mw", 1920)
    monkeypatch.setattr(appManager, "mh", 1080)
    assert mini_window._tracker_spot(300, 400, 1.25) == (1920 - 300 - 10, 187)
