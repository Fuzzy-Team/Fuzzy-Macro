"""Reading the haste stacks from the buff bar of a Retina screen."""
import os
import types

import cv2
import numpy as np
import pytest
from PIL import Image

from modules.submacros.hasteCompensation import HasteCompensationRevamped

TILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "haste-x10-retina.png")
SHEET = os.path.join(os.path.dirname(TILE), "buff-digits-retina.png")     # digits from real buff icons, 20 pixels each
MELODY = os.path.join(os.path.dirname(TILE), "melody-fading-retina.png")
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


def test_a_melody_icon_that_is_running_out_is_not_haste(haste):
    melody = np.asarray(Image.open(MELODY).convert("RGB"))     # its whole column of the buff bar
    bar = np.full((96, 800, 3), (60, 90, 120), np.uint8)
    bar[:90, 100:176] = melody
    haste.screenshotBuff = lambda: Image.fromarray(bar).convert("RGBA")
    assert haste.getHaste() == pytest.approx(29)
    bar[8:84, 304:380] = tile_with()
    assert haste.getHaste() == pytest.approx(31.9)      # one stack, and no Coconut Haste
