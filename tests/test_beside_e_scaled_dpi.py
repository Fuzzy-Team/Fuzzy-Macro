"""[E]-prompt image detection and capture rect on Windows scaled DPI displays."""
from pathlib import Path
import sys
import types

import cv2
import numpy as np
import pytest

from modules.macro import hive as hive_mod
from modules.macro import screen as screen_mod
from modules.misc import imageManipulation
from modules.screen import robloxWindow

SRC = Path(__file__).resolve().parents[1] / "src"
TESTS = Path(__file__).resolve().parent


def _make_screen_host(display_type="built-in", ui_scale=1.0, mx=0, my=0, mw=1920, mh=1080, y_offset=21):
    host = screen_mod.ScreenMixin()
    host.robloxWindow = types.SimpleNamespace(
        mx=mx,
        my=my,
        mw=mw,
        mh=mh,
        yOffset=y_offset,
        display_type=display_type,
        uiScale=ui_scale,
    )
    return host


def _render_prompt_banner(template_rgba, scale, banner_w=500, banner_h=175):
    """Composite a scaled transparent prompt template onto a BSS-blue banner inside a crop."""
    canvas = np.full((banner_h, banner_w, 3), (95, 110, 125), dtype=np.uint8)
    # BSS blue prompt background (BGR approx (232, 144, 80))
    canvas[25:115, 110:460] = (232, 144, 80)
    h, w = template_rgba.shape[:2]
    scaled_w = max(1, int(round(w * scale)))
    scaled_h = max(1, int(round(h * scale)))
    interp = cv2.INTER_LINEAR if scale > 1.0 else cv2.INTER_AREA
    resized = cv2.resize(template_rgba, (scaled_w, scaled_h), interpolation=interp)
    alpha = resized[:, :, 3:4].astype(np.float32) / 255.0
    x0, y0 = 130, 42
    roi = canvas[y0:y0 + scaled_h, x0:x0 + scaled_w].astype(np.float32)
    blended = resized[:, :, :3].astype(np.float32) * alpha + roi * (1.0 - alpha)
    canvas[y0:y0 + scaled_h, x0:x0 + scaled_w] = np.clip(blended, 0, 255).astype(np.uint8)
    return canvas


def test_windows_ui_scale_reads_monitor_dpi_on_windows_only(monkeypatch):
    monkeypatch.setattr(robloxWindow.sys, "platform", "darwin")
    assert robloxWindow._windowsUiScale() == 1.0

    monkeypatch.setattr(robloxWindow.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "modules.misc.appManager", types.SimpleNamespace(mainRobloxWindowWin=lambda: 123))
    monkeypatch.setitem(sys.modules, "modules.misc.roblox_settings", types.SimpleNamespace(windows_display_scale=lambda hwnd: 125 if hwnd == 123 else None))
    assert robloxWindow._windowsUiScale() == 1.25

    monkeypatch.setitem(sys.modules, "modules.misc.roblox_settings", types.SimpleNamespace(windows_display_scale=lambda _hwnd: None))
    assert robloxWindow._windowsUiScale() == 1.0


def test_roblox_window_bounds_tracks_and_refreshes_ui_scale(monkeypatch):
    scales = iter([1.25, 1.5])
    virtual_active = [False]

    monkeypatch.setattr(robloxWindow.virtual_display, "active", lambda: virtual_active[0])
    monkeypatch.setattr(robloxWindow.virtual_display, "screen_size", lambda: (1920, 1080))
    monkeypatch.setattr(robloxWindow.virtual_display, "prepare_window", lambda _c: {"window_ready": True})
    monkeypatch.setattr(robloxWindow.virtual_display, "size", lambda: (1280, 720))
    monkeypatch.setattr(robloxWindow.screenData, "getScreenData", lambda: {
        "display_type": "built-in",
        "screen_width": 1920,
        "screen_height": 1080,
        "y_multiplier": 1,
        "x_multiplier": 1,
        "y_length_multiplier": 1,
        "x_length_multiplier": 1,
    })
    monkeypatch.setattr(robloxWindow, "_windowsUiScale", lambda: next(scales))
    monkeypatch.setattr(robloxWindow, "enterRobloxFullscreen", lambda: None)
    monkeypatch.setattr(robloxWindow, "getWindowSize", lambda _name: (1920, 0, 1920, 1080))

    rw = robloxWindow.RobloxWindowBounds()
    assert rw.uiScale == 1.25

    rw.setRobloxWindowBounds(setYOffset=False)
    assert (rw.mx, rw.my, rw.mw, rw.mh) == (1920, 0, 1920, 1080)
    assert rw.uiScale == 1.5

    virtual_active[0] = True
    rw.setRobloxWindowBounds(setYOffset=False)
    assert rw.uiScale == 1.0


def test_beside_e_prompt_rect_handles_scaled_dpi_multimonitor_and_tiny_windows():
    host_1x = _make_screen_host(ui_scale=1.0, mw=1920, mh=1072, y_offset=21)
    assert host_1x._besideEPromptRect() == (760, 55, 400, 140)
    assert host_1x._besideEPromptRect(scaleTop=True) == (760, 55, 400, 140)

    host_125 = _make_screen_host(ui_scale=1.25, mw=1920, mh=1072, y_offset=21)
    assert host_125._besideEPromptRect() == (710, 55, 500, 175)
    # OCR scales top below the scaled Honey/Pollen bar so HUD text doesn't leak into prompt reads.
    assert host_125._besideEPromptRect(scaleTop=True) == (710, 69, 500, 175)

    host_150 = _make_screen_host(ui_scale=1.5, mw=1920, mh=1080, y_offset=21)
    assert host_150._besideEPromptRect() == (660, 55, 600, 210)
    assert host_150._besideEPromptRect(scaleTop=True) == (660, 82, 600, 210)

    # Multi-monitor negative/non-zero origin preserves offset cleanly.
    host_multi = _make_screen_host(ui_scale=1.25, mx=-1920, my=100, mw=1920, mh=1080, y_offset=21)
    assert host_multi._besideEPromptRect() == (-1210, 155, 500, 175)

    # Small / degenerate window clamps width, top, and height inside window bounds.
    host_small = _make_screen_host(ui_scale=1.5, mw=400, mh=200, y_offset=21)
    assert host_small._besideEPromptRect() == (0, 55, 400, 145)
    host_tiny = _make_screen_host(ui_scale=1.5, mw=300, mh=40, y_offset=21)
    assert host_tiny._besideEPromptRect() == (0, 39, 300, 1)

    # Missing, <1.0, or non-finite uiScale keeps legacy 1x rect.
    host_legacy = screen_mod.ScreenMixin()
    host_legacy.robloxWindow = types.SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, yOffset=21)
    assert host_legacy._besideEPromptRect() == (760, 55, 400, 140)
    assert _make_screen_host(ui_scale=0.75)._besideEPromptRect() == (760, 55, 400, 140)
    assert _make_screen_host(ui_scale=float("nan"))._besideEPromptRect() == (760, 55, 400, 140)


def test_adjust_image_scales_retina_and_windows_assets(monkeypatch):
    menu_dir = str(SRC / "images/menu")
    base = imageManipulation.adjustImage(menu_dir, "cannon", "built-in")
    scaled_125 = imageManipulation.adjustImage(menu_dir, "cannon", "built-in", scale=1.25)
    scaled_150 = imageManipulation.adjustImage(menu_dir, "cannon", "built-in", scale=1.5)
    assert base.shape[:2] == (32, 57)
    assert scaled_125.shape[:2] == (40, 71)
    assert scaled_150.shape[:2] == (48, 86)

    # Non-finite or non-positive scale safely defaults to 1.0.
    assert imageManipulation.adjustImage(menu_dir, "cannon", "built-in", scale=float("nan")).shape == base.shape
    assert imageManipulation.adjustImage(menu_dir, "cannon", "built-in", scale=float("inf")).shape == base.shape
    assert imageManipulation.adjustImage(menu_dir, "cannon", "built-in", scale=0).shape == base.shape

    # Windows-specific -windows.png assets also scale cleanly on win32.
    monkeypatch.setattr(imageManipulation.sys, "platform", "win32")
    imageManipulation._loadImage.cache_clear()
    try:
        win_1x = imageManipulation.adjustImage(menu_dir, "sendtrade", "built-in", scale=1.0)
        win_125 = imageManipulation.adjustImage(menu_dir, "sendtrade", "built-in", scale=1.25)
        assert win_125.shape[0] == int(round(win_1x.shape[0] * 1.25))
        assert win_125.shape[1] == int(round(win_1x.shape[1] * 1.25))
    finally:
        imageManipulation._loadImage.cache_clear()


@pytest.mark.parametrize("dpi_scale", [1.25, 1.5, 1.75])
def test_is_beside_e_image_detects_scaled_cannon_prompt_and_falls_back_to_1x(monkeypatch, dpi_scale):
    monkeypatch.chdir(SRC)
    cannon_rgba = cv2.imread(str(SRC / "images/menu/cannon-retina.png"), cv2.IMREAD_UNCHANGED)
    scaled_banner = _render_prompt_banner(cannon_rgba, scale=dpi_scale / 2.0, banner_w=600, banner_h=240)

    # Negative baseline: at 1x scale, the scaled cannon banner misses completely.
    host_1x = _make_screen_host(display_type="built-in", ui_scale=1.0)
    assert host_1x.isBesideEImage("cannon", screen=scaled_banner) is None

    # With uiScale set, isBesideEImage captures the widened rect and detects the scaled prompt.
    host_scaled = _make_screen_host(display_type="built-in", ui_scale=dpi_scale)
    captured_rects = []

    def fake_capture(x, y, w, h):
        captured_rects.append((x, y, w, h))
        return scaled_banner

    monkeypatch.setattr(screen_mod, "mssScreenshotNP", fake_capture)
    assert host_scaled.isBesideEImage("cannon") is not None
    assert captured_rects == [host_scaled._besideEPromptRect()]

    # Non-cannon fixtures must still not false-positive under scaled DPI.
    for fixture in ("message-locked-feast.png", "message-wealth-cooldown.png"):
        crop = cv2.imread(str(TESTS / fixture))
        assert host_scaled.isBesideEImage("cannon", screen=crop) is None

    # Fallback to 1x if Roblox is still rendering at 100% despite Windows reporting a higher DPI.
    crop_1x = cv2.imread(str(TESTS / "prompt-make-honey.png"))
    assert host_scaled.isBesideEImage("ebutton", screen=crop_1x) is not None


def test_hive_capture_beside_e_prompt_uses_scaled_prompt_rect(monkeypatch):
    class _Host(hive_mod.HiveMixin, screen_mod.ScreenMixin):
        pass

    host = _Host()
    host.robloxWindow = types.SimpleNamespace(mx=0, my=0, mw=1920, mh=1072, yOffset=21, display_type="built-in", uiScale=1.25)
    seen = []
    monkeypatch.setattr(hive_mod, "mssScreenshotNP", lambda *rect: seen.append(rect) or np.zeros((10, 10, 4), dtype=np.uint8))
    host._captureBesideEPrompt()
    assert seen == [(710, 55, 500, 175)]
