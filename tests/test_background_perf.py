"""Focused unit tests for PR 3 background CPU & OCR optimizations."""
from datetime import datetime
import sys
import time
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image

from modules.controls import hotkeys
from modules.controls import keyboard as keyboard_module
from modules.macro import reports
from modules.reports import buffs, item_monitor
from modules.screen import virtual_display
from modules.submacros import hasteCompensation as hc


# ---------------------------------------------------------------------------
# 1. buffs.py & reports.py
# ---------------------------------------------------------------------------

def _make_detector(is_retina=False, multi=1, display_type="built-in"):
    window = SimpleNamespace(
        isRetina=is_retina,
        multi=multi,
        display_type=display_type,
        mx=0,
        my=0,
        mw=500,
        mh=300,
        yOffset=0,
    )
    return buffs.BuffDetector(window)


def test_buff_helpers_reuse_supplied_bar_width(monkeypatch):
    detector = _make_detector()
    screen = np.zeros((45, 380, 3), dtype=np.uint8)
    calls = []
    monkeypatch.setattr(detector, "buffBarWidth", lambda img: calls.append(img) or 0)

    assert detector.findDrainedPopStar(screen, barWidth=0) is None
    assert detector.findFillTile(screen, "bomb_combo", barWidth=0) is None
    assert detector.getFillTileStacks(screen, "bomb_combo", barWidth=0) == "0"
    assert calls == []

    # Omitting barWidth still falls back to computing buffBarWidth(screen).
    assert detector.findDrainedPopStar(screen) is None
    assert detector.findFillTile(screen, "bomb_combo") is None
    assert len(calls) == 2


def test_find_blessing_icon_caches_mask(monkeypatch):
    detector = _make_detector()
    monkeypatch.setattr(buffs, "_blessingMaskCache", {})
    real_imread = cv2.imread
    imread_calls = []

    def counting_imread(path, *args, **kwargs):
        imread_calls.append(path)
        return real_imread(path, *args, **kwargs)

    monkeypatch.setattr(buffs.cv2, "imread", counting_imread)
    strip = np.zeros((45, 200, 3), dtype=np.uint8)
    assert detector.findBlessingIcon(strip) is None
    assert detector.findBlessingIcon(strip) is None
    assert detector.findBlessingIcon(strip) is None
    assert len(imread_calls) == 1


def test_ocr_robust_keeps_tight_decimal_for_integer_partial_digit_recovery(monkeypatch):
    detector = _make_detector()
    tile = np.zeros((39, 39, 3), dtype=np.uint8)
    tight_calls = []

    # Primary reader misreads x1000 as "100"; TightDecimal must still run to recover "1000".
    monkeypatch.setattr(detector, "getBuffQuantityFromImg", lambda *a, **kw: "100")
    monkeypatch.setattr(
        detector,
        "getBuffQuantityFromImgTightDecimal",
        lambda *a, **kw: tight_calls.append(a) or "1000",
    )

    assert detector.getBuffQuantityFromImgOcrRobust(tile, True, buff="tabby_love") == "1000"
    assert len(tight_calls) == 1  # stops early once maxValue (1000) is reached


def _make_report_host(monkeypatch, monitored_buffs, bar_width):
    host = reports.ReportMixin()
    host.setdat = {"item_monitor": False, "hourly_report_uptime_buffs": list(monitored_buffs)}
    host.status = SimpleNamespace(value="gather_pine_tree")
    host.robloxWindow = SimpleNamespace(mx=0, my=0, mw=500, mh=300, yOffset=0, multi=1, isRetina=False, display_type="built-in")
    host.multi = 1
    host.prevMin = 0
    host.prevSec = -1
    host.itemMonitor = None
    errors = []
    host.logger = SimpleNamespace(webhook=lambda *a, **kw: errors.append(a))

    detector = _make_detector()
    buff_bar_width_calls = []
    monkeypatch.setattr(detector, "buffBarWidth", lambda screen: buff_bar_width_calls.append(1) or bar_width)
    monkeypatch.setattr(detector, "screenshotBuffArea", lambda: np.zeros((45, 500, 4), dtype=np.uint8))
    monkeypatch.setattr(detector, "detectBuffColorInImage", lambda *a, **kw: None)
    host.buffDetector = detector

    sample_dt = datetime(2026, 12, 30, 12, 0, 6)
    recorded = []
    host.hourlyReport = SimpleNamespace(
        reportHour=reports.hourStart(sample_dt.timestamp()),
        hourlyReportStats={"start_time": 0},
        uptimeBuffsColors=buffs.UPTIME_BUFF_COLORS,
        uptimeBuffsColorVariations=buffs.UPTIME_BUFF_COLOR_VARIATIONS,
        uptimeBearBuffs={},
        configuredUptimeBuffs=list(monitored_buffs),
        configuredUptimeBuffDataKeys=lambda _setdat: list(monitored_buffs),
        recordUptimeSample=lambda i, vals, **kw: recorded.append(vals),
        recordHourSlot=lambda *a, **kw: None,
        saveHourlyReportData=lambda: None,
    )

    monkeypatch.setattr(reports, "mssScreenshotNP", lambda x, y, w, h: np.zeros((h, w, 4), dtype=np.uint8))
    monkeypatch.setattr(reports, "captureRegionBGR", lambda x, y, w, h: np.zeros((h, w, 3), dtype=np.uint8))
    monkeypatch.setattr(reports, "datetime", SimpleNamespace(now=lambda: sample_dt, fromtimestamp=datetime.fromtimestamp))
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    return host, buff_bar_width_calls, recorded, errors


def test_hourly_report_reuses_bar_width_and_crops_field_boost_band(monkeypatch):
    # Case 1: barWidth == 0 still searches the full band for field boosts (avoids missing a sole shifted tile)
    # while still calling buffBarWidth only once.
    host, bar_calls, _, errors = _make_report_host(
        monkeypatch,
        ["popstar", "bomb_combo", "puppy_love", "pine_tree_boost"],
        bar_width=0,
    )
    locate_widths = []
    monkeypatch.setattr(reports, "fieldBoostIcon", lambda key: np.zeros((10, 10, 4), dtype=np.uint8))
    monkeypatch.setattr(reports, "locateMaskedImage", lambda icon, band, *a, **kw: locate_widths.append(band.shape[1]) or None)

    host.hourlyReportBackgroundOnce()
    assert errors == []
    assert len(bar_calls) == 1
    assert locate_widths == [500]

    # Case 2: barWidth > 0 crops the field boost band to barWidth + BUFF_TILE_WIDTH * scale.
    host2, bar_calls2, _, errors2 = _make_report_host(
        monkeypatch,
        ["popstar", "bomb_combo", "pine_tree_boost"],
        bar_width=152,
    )
    locate_widths.clear()
    host2.hourlyReportBackgroundOnce()
    assert errors2 == []
    assert len(bar_calls2) == 1
    assert locate_widths == [152 + buffs.BUFF_TILE_WIDTH]


# ---------------------------------------------------------------------------
# 2. item_monitor.py
# ---------------------------------------------------------------------------

def test_item_monitor_create_haystack_uses_logical_points_on_macos_retina(monkeypatch):
    grabbed = []

    def fake_grab(left, top, w, h):
        grabbed.append((left, top, w, h))
        # On macOS Retina, mss returns 2x physical pixels for a logical point request.
        return Image.new("RGBA", (w * 2, h * 2))

    monkeypatch.setattr(item_monitor.sys, "platform", "darwin")
    monkeypatch.setattr(item_monitor, "mssScreenshotPillowRGBA", fake_grab)

    window = SimpleNamespace(isRetina=True, multi=2, mx=10, my=20, mw=1280, mh=720)
    monitor = item_monitor.ItemMonitor(window)

    shot_items = monitor._create_haystack(stickers=False)
    assert grabbed[-1] == (10 + 1280 - 349, 20 + 720 - 199, 349, 199)
    assert shot_items.size == (698, 398)

    shot_stickers = monitor._create_haystack(stickers=True)
    assert grabbed[-1] == (10 + 1280 - 550, 20 + 720 - 199, 550, 199)
    assert shot_stickers.size == (1100, 398)


def test_item_monitor_create_haystack_preserves_windows_physical_pixels(monkeypatch):
    grabbed = []

    def fake_grab(left, top, w, h):
        grabbed.append((left, top, w, h))
        return Image.new("RGBA", (w, h))

    monkeypatch.setattr(item_monitor.sys, "platform", "win32")
    monkeypatch.setattr(item_monitor, "mssScreenshotPillowRGBA", fake_grab)

    window = SimpleNamespace(isRetina=True, multi=2, mx=0, my=0, mw=1600, mh=900)
    monitor = item_monitor.ItemMonitor(window)

    shot_items = monitor._create_haystack(stickers=False)
    assert grabbed[-1] == (1600 - 698, 900 - 398, 698, 398)
    assert shot_items.size == (698, 398)


def test_item_monitor_skips_1x_upscale_on_blank_ticks(monkeypatch):
    monkeypatch.setattr(item_monitor.sys, "platform", "darwin")
    window = SimpleNamespace(isRetina=False, multi=1, mx=0, my=0, mw=1280, mh=720)
    monitor = item_monitor.ItemMonitor(window)
    monitor.item_templates = {"Blueberry": Image.new("RGBA", (10, 10))}

    ocr_frame_calls = []
    real_ocr_frame = monitor._ocr_frame

    def spy_ocr_frame(haystack):
        ocr_frame_calls.append(haystack.size)
        return real_ocr_frame(haystack)

    monkeypatch.setattr(monitor, "_ocr_frame", spy_ocr_frame)
    monkeypatch.setattr(monitor, "_ocr_fallback", lambda *a, **kw: None)

    # Blank green field at 1x -> pre-check rejects before _ocr_frame() resize.
    blank = Image.new("RGBA", (349, 199), (40, 120, 40, 255))
    monkeypatch.setattr(monitor, "_create_haystack", lambda stickers=False: blank)
    monitor.detect_once()
    assert ocr_frame_calls == []
    assert monitor._ocr_blank is True

    # Frame with a faded near-blue banner above the template area -> pre-check passes and _ocr_frame runs.
    with_banner = Image.new("RGBA", (349, 199), (40, 120, 40, 255))
    faded_blue = (item_monitor.BANNER_RGB[0] + 15, item_monitor.BANNER_RGB[1] + 15, item_monitor.BANNER_RGB[2] - 15, 255)
    with_banner.paste(faded_blue, (100, 30, 330, 46))
    for x in range(110, 320, 10):
        with_banner.paste((255, 255, 255, 255), (x, 33, x + 3, 43))
    monkeypatch.setattr(monitor, "_create_haystack", lambda stickers=False: with_banner)
    monitor.detect_once()
    assert ocr_frame_calls == [(349, 199)]


# ---------------------------------------------------------------------------
# 3. hasteCompensation.py
# ---------------------------------------------------------------------------

def test_windows_digit_white_kernel_equivalence_and_call_count(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    window = SimpleNamespace(isRetina=False, multi=1, mx=0, my=0, mw=520, yOffset=0)
    comp = hc.HasteCompensationRevamped(window, 28)
    assert len(comp.windowsDigitTemplates) == 9

    rng = np.random.RandomState(42)
    white = (rng.rand(21, 19) > 0.6).astype(np.float32)
    dark = (rng.rand(21, 19) > 0.7).astype(np.float32)

    for value, fg, ring, bg, white_kernel in comp.windowsDigitTemplates:
        assert white_kernel.dtype == np.float32
        old_score = (
            cv2.matchTemplate(white, fg, cv2.TM_CCORR)
            + cv2.matchTemplate(dark, ring, cv2.TM_CCORR)
            - 0.6 * cv2.matchTemplate(white, ring, cv2.TM_CCORR)
            - 0.3 * cv2.matchTemplate(white, bg, cv2.TM_CCORR)
        )
        new_score = (
            cv2.matchTemplate(white, white_kernel, cv2.TM_CCORR)
            + cv2.matchTemplate(dark, ring, cv2.TM_CCORR)
        )
        np.testing.assert_allclose(new_score, old_score, atol=1e-5)

    # Confirm readWindowsStackCount executes 2 matchTemplate calls per template (18 total, not 36).
    real_match = cv2.matchTemplate
    match_calls = []

    def counting_match(*args, **kwargs):
        match_calls.append(1)
        return real_match(*args, **kwargs)

    monkeypatch.setattr(hc.cv2, "matchTemplate", counting_match)
    strip = np.zeros((48, 200, 3), dtype=np.uint8)
    assert comp.readWindowsStackCount(strip, 10) == 1
    assert len(match_calls) == 2 * len(comp.windowsDigitTemplates)


def test_haste_tile_readers_crop_pil_screen_before_array_conversion(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    window = SimpleNamespace(isRetina=True, multi=2, mx=0, my=0, mw=520, yOffset=0)
    comp = hc.HasteCompensationRevamped(window, 28)

    base = Image.new("RGBA", (1040, 96), (30, 30, 30, 255))
    cropped_boxes = []
    orig_crop = base.crop

    def spy_crop(box):
        cropped_boxes.append(box)
        return orig_crop(box)

    monkeypatch.setattr(base, "crop", spy_crop)

    assert comp.readRetinaCount(base, 152) == 1
    assert cropped_boxes[-1] == (152, 0, 228, 96)

    assert comp.readStackCount(base, 152, unmarked=1) == 1
    assert cropped_boxes[-2] == (152, 0, 228, 96)
    assert cropped_boxes[-1] == (152, 50, 228, 84)

    assert comp.isFadedMelody(base, 76) is False
    assert cropped_boxes[-1] == (76, 0, 152, 96)

    # Non-retina standard + windows paths also crop before conversion and survive short ROIs.
    window_std = SimpleNamespace(isRetina=False, multi=1, mx=0, my=0, mw=520, yOffset=0)
    monkeypatch.setattr(sys, "platform", "win32")
    comp_win = hc.HasteCompensationRevamped(window_std, 28)
    short = Image.new("RGBA", (200, 18), (30, 30, 30, 255))
    assert comp_win.readStandardCount(short, 10) == 1
    assert comp_win.readWindowsStackCount(short, 10) == 1


def test_get_haste_skips_icon_rows_crop_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    window = SimpleNamespace(isRetina=False, multi=1, mx=0, my=0, mw=520, yOffset=0)
    comp = hc.HasteCompensationRevamped(window, 28)
    assert comp.hasteFigure is not None

    screen = Image.new("RGBA", (520, 48), (40, 40, 40, 255))
    crops = []
    orig_crop = screen.crop

    def spy_crop(box):
        crops.append(box)
        return orig_crop(box)

    monkeypatch.setattr(screen, "crop", spy_crop)
    monkeypatch.setattr(comp, "screenshotBuff", lambda: screen)
    monkeypatch.setattr(hc.bitmap_matcher, "find_bitmap_cython", lambda *a, **kw: None)

    assert comp.getHaste() == 28
    # Only the bearArea bottom-row crop (y=41..42) runs on Windows; no iconRows (y=4..42) crop.
    assert crops == [(0, 41, 520, 42)]


# ---------------------------------------------------------------------------
# 4. keyboard.py
# ---------------------------------------------------------------------------

def test_read_speed_sleeps_before_first_poll_and_exits_when_stopped(monkeypatch):
    events = []
    stopped = [False]

    def fake_get_haste():
        events.append("getHaste")
        return 30

    def fake_sleep(sec):
        events.append(("sleep", sec))
        stopped[0] = True

    monkeypatch.setattr(keyboard_module, "is_stopped", lambda: stopped[0])
    monkeypatch.setattr(keyboard_module, "is_paused", lambda: False)
    monkeypatch.setattr(keyboard_module.time, "sleep", fake_sleep)

    kb = keyboard_module.keyboard(28, True, SimpleNamespace(getHaste=fake_get_haste))
    kb._speedWanted = time.monotonic() + 10.0
    kb._readSpeed()

    # Sleeps SPEED_POLL_SECONDS first; since stopped became True during sleep, getHaste is NOT called.
    assert events == [("sleep", keyboard_module.SPEED_POLL_SECONDS)]


def test_read_speed_polls_after_initial_sleep(monkeypatch):
    events = []
    calls = [0]

    def fake_get_haste():
        calls[0] += 1
        events.append("getHaste")
        return 35

    def fake_sleep(sec):
        events.append(("sleep", sec))
        if calls[0] >= 1:
            kb._speedWanted = 0

    monkeypatch.setattr(keyboard_module, "is_stopped", lambda: False)
    monkeypatch.setattr(keyboard_module, "is_paused", lambda: False)
    monkeypatch.setattr(keyboard_module.time, "sleep", fake_sleep)

    kb = keyboard_module.keyboard(28, True, SimpleNamespace(getHaste=fake_get_haste))
    kb._speedWanted = time.monotonic() + 10.0
    kb._readSpeed()

    assert events[0] == ("sleep", keyboard_module.SPEED_POLL_SECONDS)
    assert events[1] == "getHaste"
    assert kb._speed == 35


def test_time_wait_sleeps_instead_of_busy_spinning(monkeypatch):
    now = [0.0]
    sleeps = []

    def fake_perf_counter():
        return now[0]

    def fake_sleep(sec):
        sleeps.append(sec)
        now[0] += sec

    monkeypatch.setattr(keyboard_module.time, "perf_counter", fake_perf_counter)
    monkeypatch.setattr(keyboard_module.time, "sleep", fake_sleep)
    monkeypatch.setattr(keyboard_module, "check_run_state", lambda: (False, False))
    monkeypatch.setattr(keyboard_module, "_refused", lambda *a, **kw: False)
    monkeypatch.setattr(keyboard_module, "_lifted", lambda: False)
    monkeypatch.setattr(keyboard_module.virtual_display, "stalled", lambda: False)

    kb = keyboard_module.keyboard(28, True, SimpleNamespace(getHaste=lambda: 28))
    assert kb.timeWait(0.05) is True
    assert len(sleeps) == 5
    assert all(0 < s <= keyboard_module.WALK_TICK + 1e-9 for s in sleeps)

    # Zero-speed maxTime bound (28/24 * duration) is respected without overshooting by WALK_TICK.
    now[0] = 0.0
    sleeps.clear()
    kb_zero = keyboard_module.keyboard(28, True, SimpleNamespace(getHaste=lambda: 0))
    assert kb_zero.timeWait(0.015) is True
    assert abs(sum(sleeps) - (28 / 24 * 0.015)) < 1e-6


# ---------------------------------------------------------------------------
# 5. virtual_display.py
# ---------------------------------------------------------------------------

def test_virtual_display_session_dir_skips_disk_on_non_darwin(monkeypatch, tmp_path):
    monkeypatch.delenv(virtual_display.ENV, raising=False)
    monkeypatch.setattr(virtual_display.sys, "platform", "win32")

    adopted_calls = []
    monkeypatch.setattr(virtual_display, "adopted_session", lambda: adopted_calls.append(1) or str(tmp_path))

    assert virtual_display.session_dir() is None
    assert virtual_display.active() is False
    assert adopted_calls == []

    # Explicit FUZZY_DISPLAY_SESSION env var still works on non-darwin.
    monkeypatch.setenv(virtual_display.ENV, str(tmp_path))
    assert virtual_display.session_dir() == str(tmp_path)

    # Dead env path on non-darwin also does not probe adopted_session.
    monkeypatch.setenv(virtual_display.ENV, str(tmp_path / "missing"))
    assert virtual_display.session_dir() is None
    assert adopted_calls == []

    # On darwin, unset env still falls back to adopted_session().
    monkeypatch.delenv(virtual_display.ENV, raising=False)
    monkeypatch.setattr(virtual_display.sys, "platform", "darwin")
    assert virtual_display.session_dir() == str(tmp_path)
    assert len(adopted_calls) == 1


# ---------------------------------------------------------------------------
# 6. hotkeys.py
# ---------------------------------------------------------------------------

def test_hotkeys_parse_keybind_is_cached_and_handles_unhashable_inputs(monkeypatch):
    cache = hotkeys.parse_keybind.__defaults__[0]
    cache.clear()
    normalize_calls = []
    real_normalize = hotkeys.normalize_key_name

    def counting_normalize(raw):
        normalize_calls.append(raw)
        return real_normalize(raw)

    monkeypatch.setattr(hotkeys, "normalize_key_name", counting_normalize)
    first = hotkeys.parse_keybind("Ctrl+Shift+F2")
    second = hotkeys.parse_keybind("Ctrl+Shift+F2")
    assert first == ("Ctrl", "Shift", "F2")
    assert second is first
    assert len(normalize_calls) == 3  # second call served from cache

    # Unhashable or None settings must not raise TypeError.
    assert hotkeys.parse_keybind(None) == ()
    assert isinstance(hotkeys.parse_keybind(["F1"]), tuple)
    assert isinstance(hotkeys.parse_keybind({"key": "F1"}), tuple)
