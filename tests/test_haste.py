"""Reading the haste stacks from the buff bar."""
import os
import types

import cv2
import numpy as np
import pytest
from PIL import Image

from modules.submacros.hasteCompensation import HasteCompensationRevamped

TILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "haste-x10-retina.png")
SHEET = os.path.join(os.path.dirname(TILE), "buff-digits-retina.png")     # digits from real buff icons, 20 pixels each
DIGITS = "2222333444555666777788999"


@pytest.fixture
def haste(monkeypatch):
    window = types.SimpleNamespace(isRetina=True, multi=2, mx=0, my=0, mw=400, yOffset=0)
    monkeypatch.chdir(os.path.join(os.path.dirname(os.path.dirname(TILE)), "src"))
    return HasteCompensationRevamped(window, 29)


def speed(haste, tile, left=304):
    bar = np.full((96, 800, 3), (60, 90, 120), np.uint8)
    bar[8:84, left:left + 76] = tile
    haste.screenshotBuff = lambda: Image.fromarray(bar).convert("RGBA")
    return haste.getHaste()


def tile_with(digit=None):
    """The haste icon with another number: digit is a mask, drawn like the game does with a dark outline."""
    tile = np.asarray(Image.open(TILE).convert("RGB")).copy()
    tile[36:76] = 240
    if digit is not None:
        shape = np.zeros((40, 76), np.uint8)
        shape[8:8 + digit.shape[0], 54:54 + digit.shape[1]] = digit
        tile[36:76][cv2.dilate(shape, np.ones((5, 5), np.uint8)) > 0] = 30
        tile[36:76][shape > 0] = 243
    return tile


def test_ten_stacks_on_a_real_icon(haste):
    assert speed(haste, np.asarray(Image.open(TILE).convert("RGB"))) == pytest.approx(58)


def test_an_icon_without_a_number_is_one_stack(haste):
    assert speed(haste, tile_with()) == pytest.approx(31.9)


@pytest.mark.parametrize("index", range(len(DIGITS)))
def test_every_way_the_game_draws_a_digit(haste, index):
    digit = np.asarray(Image.open(SHEET))[:, index * 20:index * 20 + 20] > 0
    assert speed(haste, tile_with(digit.astype(np.uint8))) == pytest.approx(29 * (1 + int(DIGITS[index]) / 10))


@pytest.mark.parametrize("index", range(4))
def test_twelve_stacks_with_every_real_two(haste, index):
    """Every two-digit number was read as 10, but a hive combo raises the cap to 12."""
    tile = np.asarray(Image.open(TILE).convert("RGB")).copy()
    digit = np.asarray(Image.open(SHEET))[:, index * 20:index * 20 + 20] > 0
    tile[42:72, 52:76] = 30
    tile[44:44 + digit.shape[0], 54:74][digit[:, :20]] = 243
    assert speed(haste, tile) == pytest.approx(29 * 2.2)


def test_eleven_stacks(haste):
    tile = np.asarray(Image.open(TILE).convert("RGB")).copy()
    one = tile[44:68, 45:50].copy()
    tile[42:72, 52:76] = 30
    tile[44:68, 58:63] = one
    assert speed(haste, tile) == pytest.approx(29 * 2.1)


# Real 38x38 buff icons from a 1920x1080 Mac, left to right. The first two are haste.
STANDARD = os.path.join(os.path.dirname(TILE), "buff-counts-standard.png")
STANDARD_COUNTS = (2, 4, 3, 25, 6, 7, 9, 10, 31)


def standard_tile(count):
    left = STANDARD_COUNTS.index(count) * 38
    return np.asarray(Image.open(STANDARD).convert("RGB"))[:, left:left + 38].copy()


@pytest.fixture
def standard_haste(monkeypatch):
    window = types.SimpleNamespace(isRetina=False, multi=1, mx=0, my=0, mw=400, yOffset=0)
    monkeypatch.chdir(os.path.join(os.path.dirname(os.path.dirname(TILE)), "src"))
    return HasteCompensationRevamped(window, 29)


def standard_count(haste, tile):
    bar = np.full((48, 400, 3), (60, 90, 120), np.uint8)
    bar[4:42, 152:190] = tile
    return haste.readHasteCount(Image.fromarray(bar).convert("RGBA"), 152)


@pytest.mark.parametrize("count", (2, 3, 4, 6, 7, 9, 10))
def test_real_standard_icons(standard_haste, count):
    """The new number font matched none of the old bitmaps, so every count was read as one stack."""
    assert standard_count(standard_haste, standard_tile(count)) == count


def test_standard_haste_without_a_number_is_one_stack(standard_haste):
    tile = standard_tile(2)
    tile[18:] = 240
    assert standard_count(standard_haste, tile) == 1


@pytest.mark.parametrize("index", range(len(DIGITS)))
def test_retina_digits_at_standard_size(standard_haste, index):
    """No standard screenshot has an 8 yet, so this halves the real Retina digits, at each pixel offset."""
    digit = np.asarray(Image.open(SHEET))[:, index * 20:index * 20 + 20] > 0
    ys, xs = np.nonzero(digit)
    digit = digit[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    for top, left in ((0, 0), (0, 1), (1, 0), (1, 1)):
        canvas = np.zeros((26, 20))
        canvas[top:top + digit.shape[0], left:left + digit.shape[1]] = digit
        tile = standard_tile(2)
        tile[18:38, 26:38] = 30
        tile[23:36, 27:37][canvas.reshape(13, 2, 10, 2).mean(axis=(1, 3)) >= 0.5] = 243
        assert standard_count(standard_haste, tile) == int(DIGITS[index])


@pytest.mark.parametrize("count", (5, 11, 12))
def test_standard_counts_built_from_real_digits(standard_haste, count):
    tile = standard_tile(2)
    if count == 12:
        tile[18:38, 20:26] = standard_tile(10)[18:38, 20:26]
    else:
        tile[18:38, 15:38] = 30
        if count == 5:
            tile[18:38, 26:37] = standard_tile(25)[18:38, 26:37]
        else:
            tile[18:38, 21:26] = standard_tile(10)[18:38, 21:26]
            tile[18:38, 31:36] = standard_tile(31)[18:38, 31:36]
    assert standard_count(standard_haste, tile) == count
