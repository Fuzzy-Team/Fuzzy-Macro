"""Reading the haste stacks from the buff bar of a Retina screen."""
import os
import types

import cv2
import numpy as np
import pytest
from PIL import Image

from modules.submacros.hasteCompensation import HasteCompensationRevamped

TILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "haste-x10-retina.png")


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


def drawn(*strokes):
    """A 17x24 digit from (centre, axes, start angle, end angle) arcs and ((x, y), (x, y)) lines."""
    mask = np.zeros((24, 17), np.uint8)
    for stroke in strokes:
        if len(stroke) == 4:
            cv2.ellipse(mask, stroke[0], stroke[1], 0, stroke[2], stroke[3], 1, 3)
        else:
            cv2.line(mask, *stroke, 1, 3)
    return mask


def test_ten_stacks_on_a_real_icon(haste):
    assert speed(haste, np.asarray(Image.open(TILE).convert("RGB"))) == pytest.approx(58)


def test_an_icon_without_a_number_is_one_stack(haste):
    assert speed(haste, tile_with()) == pytest.approx(31.9)


@pytest.mark.parametrize("stacks", range(3, 8))
def test_known_digits(haste, stacks):
    digit = haste.countBitmaps[stacks].astype(np.uint8)
    assert speed(haste, tile_with(digit)) == pytest.approx(29 * (1 + stacks / 10))


@pytest.mark.parametrize("stacks, digit", [
    (2, drawn(((8, 7), (6, 5), 180, 380), ((13, 10), (2, 21)), ((2, 21), (15, 21)))),
    (8, drawn(((8, 6), (5, 4), 0, 360), ((8, 16), (6, 5), 0, 360))),
    (9, drawn(((8, 8), (6, 6), 0, 360), ((14, 9), (7, 21)))),
])
def test_digits_told_by_their_holes(haste, stacks, digit):
    assert speed(haste, tile_with(digit)) == pytest.approx(29 * (1 + stacks / 10))
