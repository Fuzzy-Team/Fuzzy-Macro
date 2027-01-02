import ctypes
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from modules.macro import vicious
from modules.macro.screen import ScreenMixin
from modules.misc import appManager, roblox_settings
from modules.screen import robloxWindow, screenshot, windows_scale


@pytest.fixture
def game(monkeypatch):
    state = SimpleNamespace(hwnd=123, dpi=150, bounds=(-1920, 40, 1920, 1080))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(windows_scale, "_view", None)
    monkeypatch.setattr(windows_scale, "_tracked", None, raising=False)
    monkeypatch.setattr(roblox_settings, "windows_display_scale", lambda window: state.dpi if window else 125)
    monkeypatch.setattr(appManager, "mainRobloxWindowWin", lambda: state.hwnd)
    monkeypatch.setattr(appManager, "_clientBounds", lambda window: state.bounds, raising=False)
    monkeypatch.setattr(robloxWindow, "getWindowSize", appManager.getWindowSizeWin)
    monkeypatch.setattr(robloxWindow, "robloxWindowVisible", lambda: bool(state.hwnd))
    return state


def test_snapshot_survives_a_move_and_primary_is_independent(game, monkeypatch):
    windows_scale.track(game.hwnd, game.bounds)
    view = windows_scale.snapshot()
    windows_scale.track(game.hwnd, (0, 0, 1500, 900))
    assert windows_scale.toScreenArea(-1900, 60, 10, 10, view=view) == (-1890, 70, 15, 15)
    assert windows_scale.primary() == 1.25
    assert windows_scale.snapshot() == (1.5, 0, 0)
    monkeypatch.setattr(sys, "platform", "darwin")
    assert windows_scale.primary() == 1.0
    assert windows_scale.snapshot() == (1.0, 0, 0)


def test_missing_dpi_keeps_the_last_scale_only_for_the_same_window(game):
    windows_scale.track(game.hwnd, game.bounds)
    game.dpi = None
    assert windows_scale.track(game.hwnd, (50, 0, 1500, 900)) == (50, 0, 1000, 600)
    assert windows_scale.track(456, game.bounds) == game.bounds


@pytest.mark.parametrize("failure", [OSError(), 1])
def test_window_dpi_when_monitor_dpi_fails(monkeypatch, failure):
    monkeypatch.setattr(sys, "platform", "win32")
    api = Mock()
    api.GetDpiForMonitor.side_effect = [failure, failure]
    api.GetDpiForWindow.return_value = 144
    monkeypatch.setattr(ctypes, "WinDLL", lambda name: api, raising=False)
    assert roblox_settings.windows_display_scale(123) == 150
    assert roblox_settings.windows_display_scale(None) is None
    api.GetDpiForWindow.assert_called_once_with(123)


@pytest.fixture
def prompt(game, monkeypatch):
    frame = np.zeros((1080, 1920, 4), np.uint8)

    def grab(x, y, w, h):
        x -= game.bounds[0]
        y -= game.bounds[1]
        return frame[y:y + h, x:x + w].copy()

    monkeypatch.setattr(screenshot.screen_stream, "grab", grab)
    host = ScreenMixin()
    host.robloxWindow = robloxWindow.RobloxWindowBounds()
    host.robloxWindow.display_type = "built-in"
    return host, frame


def picture(name):
    return cv2.imread(str(Path(__file__).with_name(name)))


@pytest.mark.parametrize("percent", [100, 150, 200])
def test_real_cannon_prompt_corrects_the_first_read_and_next_bounds(game, prompt, percent):
    host, frame = prompt
    game.dpi = percent
    frame[60:240, 700:1220, :3] = picture("prompt-cannon-125-scale.jpg")
    rw = host.robloxWindow
    rw.setRobloxWindowBounds(False)
    assert host.isBesideEImage("cannon")
    assert rw.bounds == (-1920, 40, 1536, 864)
    assert (rw.mx, rw.my, rw.mw, rw.mh) == rw.bounds
    assert windows_scale.toScreen(-1820, 140) == (-1795, 165)
    frame.fill(0)
    game.bounds = (30, 70, 1600, 900)
    for _ in range(3):
        rw.setRobloxWindowBounds(False)
        assert not host.isBesideEImage("ebutton")
        assert rw.bounds == (30, 70, 1280, 720)
    game.hwnd = 456
    rw.setRobloxWindowBounds(False)
    assert windows_scale.current() == percent / 100


@pytest.mark.parametrize("dpi, actual", [(100, 1.25), (150, 1)])
def test_cannon_approach_and_confirmation_use_the_measured_view(game, prompt, monkeypatch, dpi, actual):
    host, frame = prompt
    game.dpi = dpi
    if actual == 1.25:
        frame[60:240, 700:1220, :3] = picture("prompt-cannon-125-scale.jpg")
    else:
        # Pair a native E key with the exact bitmap required at 100%.
        frame[55:195, 760:860, :3] = picture("prompt-make-honey.png")[:, :100]
        bitmap = cv2.imread("./images/vicious/redcannon.png")
        frame[90:90 + len(bitmap), 950:950 + bitmap.shape[1], :3] = bitmap
    host.robloxWindow.setRobloxWindowBounds(False)
    route = vicious.ViciousMixin()
    route.robloxWindow = host.robloxWindow
    route.isBesideEImage = host.isBesideEImage
    route.setdat = {"max_cannon_attempts": 1}
    route.checkPauseAndWait = lambda: False
    route.viciousHiveToRamp = route.viciousJump = lambda: None
    route.viciousWalk = Mock()
    monkeypatch.setattr(vicious, "sleep", lambda _: None)
    assert route.viciousHiveToCannon()
    assert windows_scale.current() == actual
    assert route.viciousWalk.call_count == 3


@pytest.mark.parametrize("actual", [1, 1.5, 1.75, 2])
def test_prompt_rect_uses_the_drawing_scale_for_shared_captures_and_ocr(game, prompt, actual):
    host, frame = prompt
    game.dpi = 125
    key = cv2.resize(picture("prompt-make-honey.png"), None, fx=actual, fy=actual)
    x, y = 960 - round(200 * actual), round(55 * actual)
    frame[y:y + len(key), x:x + key.shape[1], :3] = key
    host.robloxWindow.setRobloxWindowBounds(False)
    rect = host._besideEPromptRect()
    assert windows_scale.current() == actual
    assert rect == (-1920 + int(1920 / actual) // 2 - 200, 95, 400, 140)
    assert host.isBesideEImage("ebutton", screen=screenshot.mssScreenshotNP(*rect))
    game.dpi = 200
    host.robloxWindow.setRobloxWindowBounds(False)
    assert windows_scale.current() == 2


@pytest.mark.parametrize("name", ["message-locked-feast.png", "message-wealth-cooldown.png", "prompt-make-honey.png"])
def test_non_prompts_and_an_e_in_the_wrong_place_do_not_change_the_scale(game, prompt, name):
    host, frame = prompt
    image = picture(name)
    x = 960 if name == "prompt-make-honey.png" else 760
    frame[55:55 + len(image), x:x + image.shape[1], :3] = image
    host.robloxWindow.setRobloxWindowBounds(False)
    host._besideEPromptRect()
    assert windows_scale.current() == 1.5


def test_two_conflicting_keys_do_not_choose_a_scale(prompt, monkeypatch):
    host, frame = prompt
    clock = [0]
    monkeypatch.setattr(robloxWindow, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    key = picture("prompt-make-honey.png")[:, :100]
    frame[55:195, 760:860, :3] = key
    frame[110:390, 560:760, :3] = cv2.resize(key, (200, 280))
    host.robloxWindow.setRobloxWindowBounds(False)
    host._besideEPromptRect()
    assert windows_scale.current() == 1.5
    frame[:, :760] = 0
    clock[0] += 1
    host._besideEPromptRect()
    assert windows_scale.current() == 1
    frame[55:195, 760:860, :3] = 0
    frame[110:390, 560:760, :3] = cv2.resize(key, (200, 280))
    clock[0] += 6
    host._besideEPromptRect()
    assert windows_scale.current() == 2


def test_window_switched_during_capture_does_not_inherit_measurement(game, prompt, monkeypatch):
    host, frame = prompt
    frame[60:240, 700:1220, :3] = picture("prompt-cannon-125-scale.jpg")
    host.robloxWindow.setRobloxWindowBounds(False)
    grab = screenshot.screen_stream.grab

    def switch(*area):
        windows_scale.track(456, (0, 0, 1200, 900))
        return grab(*area)

    monkeypatch.setattr(screenshot.screen_stream, "grab", switch)
    host._besideEPromptRect()
    assert windows_scale.snapshot() == (1.5, 0, 0)
