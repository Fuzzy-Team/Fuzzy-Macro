"""Saved buff bars resized to Windows display pixels, then captured through the 100% view."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.macro.events import BUFF_BAR_BOOST_FIELDS, EventDetectionMixin
from modules.misc.imageManipulation import adjustImage
from modules.screen import screenshot
from modules.submacros import hasteCompensation
from modules.submacros.boostTracker import BoostReader
from test_windows_scale import TESTS, show, windows


@pytest.fixture(params=[125, 150, 175, 200, 225])
def scaled(request, monkeypatch):
    percent = request.param
    windows(monkeypatch, percent)
    window = SimpleNamespace(isRetina=False, multi=1, display_type="built-in", mx=0, my=0, mw=840, yOffset=21)
    haste = hasteCompensation.HasteCompensationRevamped(window, 29)

    def display(bar, scale=2, shift=0):
        frame = np.full((120 * scale, window.mw * scale, 3), (70, 110, 70), np.uint8)
        frame[54 * scale:54 * scale + bar.shape[0], :bar.shape[1]] = bar
        factor = percent / (100 * scale)
        interpolation = cv2.INTER_AREA if factor < 1 else cv2.INTER_CUBIC
        frame = cv2.resize(frame, None, fx=factor, fy=factor, interpolation=interpolation)
        if shift:
            frame = np.roll(frame, shift, axis=1)
        show(monkeypatch, cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA))

    return haste, display


def test_haste_and_bear_morph_expire(scaled, monkeypatch):
    haste, display = scaled
    clock = SimpleNamespace(monotonic=lambda: now)
    monkeypatch.setattr(hasteCompensation, "time", clock)
    now = 0.0
    display(cv2.imread(str(TESTS / "buff-bar-beesmas-retina.png")))
    assert haste.getHaste() == pytest.approx((29 + 4) * 1.8)
    display(cv2.imread(str(TESTS / "buff-bar-puppy-retina.png")))
    now = 0.5  # past the Haste hold, before the next Bear scan
    assert haste.getHaste() == 33
    now = 1.0
    assert haste.getHaste() == 29


def test_coconut_and_haste_with_neighbours(scaled):
    haste, display = scaled
    bar = cv2.imread(str(TESTS / "buff-bar-retina.png"))[:, :9 * 76].copy()
    bar[8:84, 4 * 76:5 * 76] = cv2.imread(str(TESTS / "haste-x10-retina.png"))
    display(bar)
    assert haste.getHaste() == pytest.approx(29 * 2)
    bar[8:84, 3 * 76:4 * 76] = bar[8:84, 4 * 76:5 * 76]
    bar[44:84, 3 * 76:4 * 76] = 240
    display(bar)
    assert haste.getHaste() == pytest.approx((29 + 10) * 2)


def test_shifted_ten_is_not_eleven(scaled):
    haste, display = scaled
    tile = cv2.imread(str(TESTS / "haste-x10-retina.png"))
    bar = np.full((96, 7 * 76, 3), (70, 110, 70), np.uint8)
    bar[8:84, 4 * 76:6 * 76] = np.hstack((tile, tile))
    bar[44:84, 4 * 76:5 * 76] = 240
    display(bar, shift=2)
    assert haste.getHaste() == pytest.approx((29 + 10) * 2)


def test_fading_melody_is_not_haste(scaled):
    haste, display = scaled
    display(cv2.imread(str(TESTS / "melody-fading-retina.png")))
    assert haste.getHaste() == 29


def test_scaled_stack_counts(scaled):
    haste, display = scaled
    display(cv2.imread(str(TESTS / "buff-stacks-misread-retina.png")))
    screen = screenshot.mssScreenshotNP(0, 54, 840, 45)[:, :, :3]
    assert [haste.readStackCount(screen, i * 38) for i in range(5)] == [9, 3, 2, 2, 7]
    assert haste.readStackCount(screen, 190) is None
    assert haste.readStackCount(screen, 190, unmarked=1) == 1
    assert haste.readStackCount(screen, 839) is None


@pytest.mark.parametrize("count", [10, 11, 12, 13])
def test_scaled_two_digit_counts(scaled, count):
    haste, display = scaled
    tile = cv2.imread(str(TESTS / "haste-x10-retina.png"))
    if count > 10:
        tile[42:72, 52:] = 30
        if count == 11:
            tile[44:68, 58:63] = tile[44:68, 45:50]
        else:
            sheet = cv2.imread(str(TESTS / "buff-digits-retina.png"), cv2.IMREAD_GRAYSCALE)
            x = 0 if count == 12 else 80
            tile[44:70, 54:74][sheet[:, x:x + 20] > 0] = 243
    bar = np.zeros((96, 228, 3), np.uint8)
    bar[8:84, 76:152] = tile
    display(bar)
    screen = haste.screenshotBuff()
    assert haste.readStackCount(screen, 38) == count
    if count <= 12:
        assert haste.readHasteCount(screen, 38) == count
        assert haste.getHaste() == pytest.approx(29 * (1 + count / 10))


@pytest.mark.parametrize("name, multiplier", [("oilBitmap", 1.2), ("smoothieBitmap", 1.25)])
def test_oil_and_smoothie_are_distinct(scaled, name, multiplier):
    haste, display = scaled
    row = np.asarray(getattr(haste, name).convert("RGB"))[:, :, ::-1]
    bar = np.zeros((45, 114, 3), np.uint8)
    bar[8:36, 45:45 + row.shape[1]] = row
    display(bar, scale=1)
    assert haste.getHaste() == pytest.approx(29 * multiplier)
    screen = screenshot.mssScreenshotNP(0, 54, 840, 45)[:, :, :3]
    assert BoostReader(haste.robloxWindow)._hasSmoothie(screen) == (name == "smoothieBitmap")


def test_scaled_field_boosts_match_only_their_field(scaled):
    _, display = scaled
    host = EventDetectionMixin()
    host.adjustImage = lambda folder, name: adjustImage(folder, name, "built-in")
    for fields in BUFF_BAR_BOOST_FIELDS.values():
        for field in fields:
            icon = host.adjustImage("./images/buffs", "boost_" + field.replace(" ", "_"))[:, :, :3]
            display(cv2.copyMakeBorder(icon, 6, 0, 76, 20, cv2.BORDER_REPLICATE), scale=1)
            band = screenshot.mssScreenshotNP(0, 0, 150, 100)
            assert [f for f in fields if host.boostIconVisible(band, f)] == [field]


def test_field_boost_needs_matching_colours_even_at_high_correlation(monkeypatch):
    host = EventDetectionMixin()
    icon = cv2.imread("images/buffs/boost_bamboo-built-in.png")
    host.adjustImage = lambda *args: icon
    shifted = icon.copy()
    shifted[0, 0] = 255 - shifted[0, 0]
    windows(monkeypatch, 150)
    assert not host.boostIconVisible(shifted, "bamboo")
    windows(monkeypatch, 100)
    assert host.boostIconVisible(icon, "bamboo")
    shifted[0, 0] = icon[0, 0] ^ 64
    assert not host.boostIconVisible(shifted, "bamboo")
