from types import SimpleNamespace
import sys

import cv2
import numpy as np
import pytest
from PIL import Image

from modules.submacros import hasteCompensation as hc


def _makeWindow(isRetina=False, multi=1):
    return SimpleNamespace(
        isRetina=isRetina,
        multi=multi,
        mx=0,
        my=0,
        mw=520,
        yOffset=0,
    )


def _makeWindowsComp(monkeypatch, baseMoveSpeed=28):
    monkeypatch.setattr(sys, "platform", "win32")
    return hc.HasteCompensationRevamped(_makeWindow(isRetina=False, multi=1), baseMoveSpeed)


def _loadIconRgb():
    return np.asarray(Image.open("./images/buffs/haste-icon-windows.png").convert("RGB"), dtype=np.float32)


def _makeStrip(width=520, height=48, bg=(55, 80, 45)):
    strip = np.empty((height, width, 3), dtype=np.uint8)
    strip[:, :] = bg
    return strip


def _placeHasteTile(
    strip,
    iconX,
    count=1,
    *,
    icon=None,
    dim=1.0,
    top=4,
    barRow=42,
    dx=0,
    dy=0,
    blur=False,
    noiseSeed=None,
):
    if icon is None:
        icon = _loadIconRgb()
    tile = np.clip(icon * dim, 0, 255)
    h, w = tile.shape[:2]
    strip[top:top + h, iconX:iconX + w] = tile.astype(np.uint8)

    if barRow is not None and barRow < strip.shape[0]:
        strip[barRow, iconX:iconX + 38] = (240, 240, 240)
        if barRow + 1 < strip.shape[0]:
            strip[barRow + 1, iconX:iconX + 38] = (35, 35, 35)

    if count >= 2:
        alpha = np.asarray(
            Image.open(f"./images/buffs/counts/{count}.png").convert("RGBA"),
            dtype=np.float32,
        )[:, :, 3] / 255.0
        ys, xs = np.nonzero(alpha > 0.2)
        crop = alpha[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        padded = np.pad(crop, 4, mode="constant")
        scaled = cv2.resize(padded, (0, 0), fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        kernel = np.ones((3, 3), np.uint8)
        fg = (scaled >= 0.45).astype(np.uint8)
        ring = cv2.dilate(fg, kernel) & (1 - fg)

        gh, gw = scaled.shape
        y0 = max(0, min(strip.shape[0] - gh, top + h - gh + dy))
        x0 = max(0, min(strip.shape[1] - gw, iconX + w - gw + dx))
        patch = strip[y0:y0 + gh, x0:x0 + gw].astype(np.float32)
        patch[ring > 0] = 20.0

        blend = np.clip(scaled * 1.15, 0.0, 1.0)
        if blur:
            blend = cv2.GaussianBlur(blend, (3, 3), 0.5)
        fgAlpha = np.where(fg > 0, blend, 0.0)[:, :, None]
        fill = 245.0 * max(dim, 0.78)
        patch = patch * (1.0 - fgAlpha) + fill * fgAlpha
        strip[y0:y0 + gh, x0:x0 + gw] = np.clip(patch, 0, 255).astype(np.uint8)

    if noiseSeed is not None:
        rng = np.random.default_rng(noiseSeed)
        region = strip[top:top + h, iconX:iconX + w].astype(np.int16)
        region += rng.integers(-6, 7, size=region.shape)
        strip[top:top + h, iconX:iconX + w] = np.clip(region, 0, 255).astype(np.uint8)


def _toRgbaImage(strip):
    alpha = np.full((strip.shape[0], strip.shape[1], 1), 255, dtype=np.uint8)
    return Image.fromarray(np.concatenate([strip, alpha], axis=2))


def _makePartialBodyIcon(comp, keepFraction=0.6):
    icon = _loadIconRgb().copy()
    bodyY, bodyX, shade, _ = comp.hasteFigure
    dropCount = int(round(len(bodyY) * (1.0 - keepFraction)))
    for i in np.linspace(0, len(bodyY) - 1, dropCount, dtype=int):
        icon[bodyY[i], bodyX[i]] = (20, 180, 20)
    return icon


def _stubExtraBuffs(monkeypatch):
    monkeypatch.setattr(hc.bitmap_matcher, "find_bitmap_cython", lambda *args, **kwargs: None)


@pytest.mark.parametrize("iconX, count", [*((38, count) for count in range(1, 11)), (0, 5), (456, 5)])
def test_windows_reads_all_counts_on_grid(monkeypatch, iconX, count):
    comp = _makeWindowsComp(monkeypatch)
    strip = _makeStrip(width=520)
    _placeHasteTile(strip, iconX, count=count)
    screen = _toRgbaImage(strip)

    assert comp.findHasteIcons(screen) == [iconX]
    assert comp.readWindowsStackCount(screen, iconX) == count


@pytest.mark.parametrize("count", list(range(1, 11)))
def test_windows_reads_dimmed_shifted_blurred_noisy_counts(monkeypatch, count):
    comp = _makeWindowsComp(monkeypatch)
    strip = _makeStrip(width=200)
    _placeHasteTile(
        strip,
        38,
        count=count,
        dim=0.72,
        dx=-1,
        dy=-1,
        blur=True,
        noiseSeed=count,
    )
    screen = _toRgbaImage(strip)

    assert comp.readWindowsStackCount(screen, 38) == count


def test_find_haste_icons_rejects_off_grid_partial_match(monkeypatch):
    comp = _makeWindowsComp(monkeypatch)
    partialIcon = _makePartialBodyIcon(comp, keepFraction=0.6)

    offGridStrip = _makeStrip(width=200)
    _placeHasteTile(offGridStrip, 10, count=1, icon=partialIcon)
    assert comp.findHasteIcons(_toRgbaImage(offGridStrip)) == []

    onGridStrip = _makeStrip(width=200)
    _placeHasteTile(onGridStrip, 38, count=1, icon=partialIcon)
    found = comp.findHasteIcons(_toRgbaImage(onGridStrip))
    assert len(found) == 1 and abs(found[0] - 38) <= 2


def test_windows_reads_partly_dimmed_haste_at_every_grid_offset(monkeypatch):
    comp = _makeWindowsComp(monkeypatch)
    icon = _loadIconRgb()
    icon[:10] *= 0.7  # Only the unfilled part of a buff tile darkens.
    for iconX in range(38, 76):
        strip = _makeStrip(width=160)
        _placeHasteTile(strip, iconX, count=10, icon=icon)
        screen = _toRgbaImage(strip)
        assert comp.findHasteIcons(screen) == [iconX]
        assert comp.readWindowsStackCount(screen, iconX) == 10


def test_windows_rejects_melody_like_partial_match_at_every_grid_offset(monkeypatch):
    comp = _makeWindowsComp(monkeypatch)
    # Melody can line up with just under half the body mask even with a strong outline.
    icon = _makePartialBodyIcon(comp, keepFraction=0.39)
    for iconX in range(38, 76):
        strip = _makeStrip(width=160)
        _placeHasteTile(strip, iconX, icon=icon)
        assert comp.findHasteIcons(_toRgbaImage(strip)) == [], iconX


def test_windows_drop_debounce(monkeypatch):
    comp = _makeWindowsComp(monkeypatch, baseMoveSpeed=28)
    _stubExtraBuffs(monkeypatch)

    emptyStrip = _toRgbaImage(_makeStrip(width=200))
    strip5 = _makeStrip(width=200)
    _placeHasteTile(strip5, 38, count=5)
    strip8 = _makeStrip(width=200)
    _placeHasteTile(strip8, 38, count=8)
    strip10 = _makeStrip(width=200)
    _placeHasteTile(strip10, 38, count=10)

    clock = {"now": 100.0}
    current = {"screen": _toRgbaImage(strip10)}
    monkeypatch.setattr(hc.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(comp, "screenshotBuff", lambda: current["screen"])

    assert comp.getHaste() == pytest.approx(28 * 2.0)

    clock["now"] = 100.10
    current["screen"] = emptyStrip
    assert comp.getHaste() == pytest.approx(28 * 2.0)

    clock["now"] = 100.35
    assert comp.getHaste() == pytest.approx(28 * 1.0)

    clock["now"] = 101.00
    current["screen"] = _toRgbaImage(strip5)
    assert comp.getHaste() == pytest.approx(28 * 1.5)

    clock["now"] = 101.05
    current["screen"] = _toRgbaImage(strip8)
    assert comp.getHaste() == pytest.approx(28 * 1.8)

    clock["now"] = 102.00
    current["screen"] = _toRgbaImage(strip10)
    assert comp.getHaste() == pytest.approx(28 * 2.0)

    clock["now"] = 102.25
    current["screen"] = _toRgbaImage(strip10)
    assert comp.getHaste() == pytest.approx(28 * 2.0)

    # 0.35s after the first 10 read, but only 0.10s after the steady refresh.
    clock["now"] = 102.35
    current["screen"] = emptyStrip
    assert comp.getHaste() == pytest.approx(28 * 2.0)

    clock["now"] = 102.60
    assert comp.getHaste() == pytest.approx(28 * 1.0)


def test_read_windows_stack_count_handles_narrow_and_short_rois(monkeypatch):
    comp = _makeWindowsComp(monkeypatch)
    assert comp.readWindowsStackCount(_toRgbaImage(np.zeros((18, 60, 3), dtype=np.uint8)), 0) == 1
    assert comp.readWindowsStackCount(_toRgbaImage(np.zeros((48, 25, 3), dtype=np.uint8)), 0) == 1
    assert comp.readWindowsStackCount(_toRgbaImage(np.zeros((30, 60, 3), dtype=np.uint8)), 0) == 1
    assert comp.readWindowsStackCount(_toRgbaImage(np.zeros((48, 60, 3), dtype=np.uint8)), 58) == 1


@pytest.mark.parametrize("pattern", ["black", "white", "checker"])
def test_read_windows_stack_count_ignores_blank_and_patterned_tiles(monkeypatch, pattern):
    comp = _makeWindowsComp(monkeypatch)
    strip = _makeStrip(width=120)
    if pattern == "black":
        strip[:, :] = 0
    elif pattern == "white":
        strip[:, :] = 255
    elif pattern == "checker":
        grid = (np.indices((strip.shape[0], strip.shape[1])).sum(axis=0) % 2) * 255
        strip[:, :] = grid[:, :, None].astype(np.uint8)
    assert comp.readWindowsStackCount(_toRgbaImage(strip), 0) == 1


def test_normal_size_mac_screen_skips_the_windows_digits(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    comp = hc.HasteCompensationRevamped(_makeWindow(isRetina=False, multi=1), 28)
    assert comp.hasteFigure is None
    assert comp.windowsDigitTemplates == []


def _makeHasteTimeline(monkeypatch, **screens):
    comp = _makeWindowsComp(monkeypatch, baseMoveSpeed=28)
    _stubExtraBuffs(monkeypatch)
    images = {}
    for name, tiles in screens.items():
        strip = _makeStrip(width=200)
        for iconX, count in tiles:
            _placeHasteTile(strip, iconX, count=count)
        images[name] = _toRgbaImage(strip)

    def read(now, name):
        monkeypatch.setattr(hc.time, "monotonic", lambda: now)
        monkeypatch.setattr(comp, "screenshotBuff", lambda: images[name])
        return comp.getHaste()

    return read


def test_windows_hold_keeps_coconut_haste_when_both_icons_are_missed(monkeypatch):
    read = _makeHasteTimeline(monkeypatch, both=[(38, 10), (114, 1)], haste=[(38, 10)], neither=[])
    assert read(100.0, "both") == pytest.approx((28 + 10) * 2.0)
    # Surge lasts 2s, so a brief miss still keeps the +10 even after the 0.3s stack hold ends.
    assert read(100.1, "neither") == pytest.approx((28 + 10) * 2.0)
    assert read(100.35, "neither") == pytest.approx(28 + 10)
    assert read(101.9, "neither") == pytest.approx(28 + 10)
    assert read(102.1, "neither") == pytest.approx(28)

    # A later surge starts a new 2s window; when only normal Haste remains the +10 still runs out.
    assert read(103.0, "both") == pytest.approx((28 + 10) * 2.0)
    assert read(103.1, "haste") == pytest.approx((28 + 10) * 2.0)
    assert read(105.1, "haste") == pytest.approx(28 * 2.0)
    assert read(105.2, "neither") == pytest.approx(28 * 2.0)


def test_windows_coconut_haste_surge_lasts_two_seconds_with_one_icon_left(monkeypatch):
    read = _makeHasteTimeline(monkeypatch, both=[(38, 10), (114, 1)], coconut=[(114, 1)], neither=[])
    assert read(100.0, "both") == pytest.approx((28 + 10) * 2.0)
    # One icon left is normal Haste after the surge icon drops; keep +10 until the 2s surge ends.
    assert read(100.1, "coconut") == pytest.approx((28 + 10) * 2.0)
    assert read(100.2, "neither") == pytest.approx((28 + 10) * 2.0)
    assert read(101.9, "coconut") == pytest.approx((28 + 10) * 1.1)
    assert read(102.1, "coconut") == pytest.approx(28 * 1.1)


def test_coconut_surge_repeated_reads_and_brief_misses_do_not_extend_deadline(monkeypatch):
    read = _makeHasteTimeline(monkeypatch, both=[(38, 10), (114, 1)], haste=[(38, 10)])
    assert read(100.0, "both") == pytest.approx(38 * 2.0)
    assert read(100.5, "both") == pytest.approx(38 * 2.0)
    assert read(100.6, "haste") == pytest.approx(38 * 2.0)
    assert read(101.8, "both") == pytest.approx(38 * 2.0)
    assert read(102.0, "haste") == pytest.approx(28 * 2.0)
    assert read(103.0, "both") == pytest.approx(38 * 2.0)
    assert read(105.0, "haste") == pytest.approx(28 * 2.0)


def test_continuous_surge_icon_does_not_start_an_extra_hold_at_expiry(monkeypatch):
    read = _makeHasteTimeline(monkeypatch, both=[(38, 10), (114, 1)], haste=[(38, 10)])
    assert read(100.0, "both") == pytest.approx(38 * 2.0)
    assert read(102.0, "both") == pytest.approx(38 * 2.0)
    assert read(102.1, "haste") == pytest.approx(28 * 2.0)


def test_surge_after_a_break_in_readings_gets_its_own_hold(monkeypatch):
    read = _makeHasteTimeline(monkeypatch, both=[(38, 10), (114, 1)], haste=[(38, 10)])
    assert read(100.0, "both") == pytest.approx(38 * 2.0)
    # Speed isn't read while standing still, so the end of the first surge was never seen.
    assert read(160.0, "both") == pytest.approx(38 * 2.0)
    assert read(160.1, "haste") == pytest.approx(38 * 2.0)
    assert read(162.1, "haste") == pytest.approx(28 * 2.0)


@pytest.mark.parametrize("offSlotX", [96, 97, 209])
def test_an_off_slot_runner_is_not_a_second_haste_icon(monkeypatch, offSlotX):
    comp = _makeWindowsComp(monkeypatch)
    strip = _makeStrip(width=300)
    _placeHasteTile(strip, 38, count=10, dim=0.9)  # the real one scores no higher than the other
    _placeHasteTile(strip, offSlotX)

    assert comp.findHasteIcons(_toRgbaImage(strip)) == [38]
