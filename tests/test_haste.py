"""Reading the haste stacks from the buff bar."""
import os
import sys
import types

import cv2
import numpy as np
import pytest
from PIL import Image

from modules.reports.buffs import UPTIME_BUFF_COLORS, UPTIME_BUFF_COLOR_VARIATIONS, BuffDetector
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
# The 8 is also haste, from a 1920x1080 Windows PC.
STANDARD = os.path.join(os.path.dirname(TILE), "buff-counts-standard.png")
STANDARD_COUNTS = (2, 4, 3, 25, 6, 7, 9, 10, 31, 8)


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


@pytest.mark.parametrize("count", (2, 3, 4, 6, 7, 8, 9, 10))
def test_real_standard_icons(standard_haste, count):
    """The new number font matched none of the old bitmaps, so every count was read as one stack."""
    assert standard_count(standard_haste, standard_tile(count)) == count


def test_standard_haste_without_a_number_is_one_stack(standard_haste):
    tile = standard_tile(2)
    tile[18:] = 240
    assert standard_count(standard_haste, tile) == 1


@pytest.mark.parametrize("index", range(len(DIGITS)))
def test_retina_digits_at_standard_size(standard_haste, index):
    """This halves the real Retina digits, at each pixel offset."""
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


def test_standard_five_built_from_real_digits(standard_haste):
    tile = standard_tile(2)
    tile[18:38, 15:38] = 30
    tile[18:38, 26:37] = standard_tile(25)[18:38, 26:37]
    assert standard_count(standard_haste, tile) == 5


@pytest.mark.parametrize("count", (2, 3, 4, 6, 7, 8, 9, 10, 11, 12))
def test_windows_movement_reads_the_new_number_font(monkeypatch, standard_haste, count):
    """The Windows digits come from the old font, so x4 was read as one stack and x11 and x12 as x3 and x2."""
    monkeypatch.setattr("sys.platform", "win32")
    windows = HasteCompensationRevamped(standard_haste.robloxWindow, 29)
    if count <= 10:
        tile = standard_tile(count)
    else:
        tile = standard_tile(2)
        if count == 12:
            tile[18:38, 20:26] = standard_tile(10)[18:38, 20:26]
        else:
            tile[18:38, 15:38] = 30
            tile[18:38, 21:26] = standard_tile(10)[18:38, 21:26]
            tile[18:38, 31:36] = standard_tile(31)[18:38, 31:36]
    bar = np.full((48, 400, 3), (60, 90, 120), np.uint8)
    bar[4:42, 152:190] = tile
    windows.screenshotBuff = lambda: Image.fromarray(bar).convert("RGBA")
    windows.findHasteIcons = lambda screen: [152]
    assert windows.getHaste() == pytest.approx(29 * (1 + count / 10))


# Eights drawn with the game's font at normal size. The first two were read as 3 and the last as 6.
# The first scores the same against the 3 and the 8 as a live x8 icon on Windows.
EIGHTS = (
    "..###.. .#####. ##...## ##...## .##.### .#####. ##...## #.....# #.....# ##...## .#####. ..###..",
    "..###.. .#####. .#...## ##...## .##.### .#####. ###..## ##....# ##....# ##...## .#####. ..###..",
    "...#... .#####. ###.### ##...## ##...## .#####. ####### ##...## #.....# ##...## ####### .#####.",
)


@pytest.mark.parametrize("platform", ("win32", "darwin"))
@pytest.mark.parametrize("eight", EIGHTS)
def test_an_eight_is_not_read_as_another_digit(monkeypatch, standard_haste, eight, platform):
    monkeypatch.setattr("sys.platform", platform)
    haste = HasteCompensationRevamped(standard_haste.robloxWindow, 29)
    digit = np.array([[pixel == "#" for pixel in row] for row in eight.split()])
    tile = standard_tile(2)
    tile[18:38, 26:38] = 30
    tile[23:35, 28:35][digit] = 243
    bar = np.full((48, 400, 3), (60, 90, 120), np.uint8)
    bar[4:42, 152:190] = tile
    haste.screenshotBuff = lambda: Image.fromarray(bar).convert("RGBA")
    if platform == "win32":
        haste.findHasteIcons = lambda screen: [152]
        assert haste.getHaste() == pytest.approx(29 * 1.8)
    assert haste.readHasteCount(haste.screenshotBuff(), 152) == 8


@pytest.mark.parametrize("coconutFirst", [True, False])
@pytest.mark.parametrize("platform", ["darwin", "win32", "retina"])
def test_coconut_haste_does_not_hide_the_haste_stacks(monkeypatch, haste, platform, coconutFirst):
    if platform == "retina":
        size, tiles = 76, [tile_with(), np.asarray(Image.open(TILE).convert("RGB"))]
    else:
        monkeypatch.setattr("sys.platform", platform)
        window = types.SimpleNamespace(isRetina=False, multi=1, mx=0, my=0, mw=400, yOffset=0)
        haste = HasteCompensationRevamped(window, 29)
        haste.findHasteIcons = lambda screen: [76, 114]
        size, tiles = 38, [standard_tile(2), standard_tile(2)]
        tiles[0][18:] = 240
        tiles[1][18:38, 14:] = 30
        tiles[1][18:38, 14:38] = standard_tile(10)[18:38, 14:38]
    bar = np.full((48 * size // 38, 400 * size // 38, 3), (60, 90, 120), np.uint8)
    top = 4 * size // 38
    bar[top:top + size, 2 * size:4 * size] = np.hstack(tiles if coconutFirst else tiles[::-1])
    haste.screenshotBuff = lambda: Image.fromarray(bar).convert("RGBA")
    assert haste.getHaste() == pytest.approx((29 + 10) * 2)


@pytest.mark.parametrize("scale", (1, 2))
@pytest.mark.parametrize("row", (0, 3, 47))
def test_white_scenery_around_the_icons_is_not_haste(haste, standard_haste, row, scale):
    """White hives behind the edge of the buff bar read as haste, so the last steps to the hive came up short."""
    reader = haste if scale == 2 else standard_haste
    reader.hasteFigure = None    # Windows finds haste by the figure on its icon instead
    bar = np.full((48 * scale, 400 * scale, 3), (60, 90, 120), np.uint8)
    for left in (200, 300):    # two of them also counted as Coconut Haste
        bar[row * scale:(row + 1) * scale, left * scale:(left + 30) * scale] = 240
    reader.screenshotBuff = lambda: Image.fromarray(bar).convert("RGBA")
    assert reader.getHaste() == pytest.approx(29)
    # the time-left bar still counts on the icon's first and last row
    for iconRow in (4, 41):
        real = bar.copy()
        real[iconRow * scale:(iconRow + 1) * scale, 76 * scale:114 * scale] = 240
        reader.screenshotBuff = lambda: Image.fromarray(real).convert("RGBA")
        assert reader.getHaste() == pytest.approx(31.9)


def real_crop(name):
    """Part of a 1920x1080 Mac buff bar."""
    return np.asarray(Image.open(os.path.join(os.path.dirname(TILE), name)).convert("RGB"))


def haste_on(reader, bar):
    reader.screenshotBuff = lambda: Image.fromarray(bar).convert("RGBA")
    return reader.getHaste()


@pytest.mark.parametrize("top", (0, 48))
def test_real_white_scenery_is_not_haste(standard_haste, top):
    """A pillar and a red and white sign, each with the exact white of the time-left bar."""
    scenery = real_crop("haste-scenery.png")[top:top + 48]
    assert haste_on(standard_haste, scenery) == pytest.approx(29)
    # nor is it a second haste icon, which would count as Coconut Haste
    bar = np.hstack([scenery, np.zeros((48, 80, 3), np.uint8)])
    bar[4:42, 140:178] = standard_tile(2)
    assert haste_on(standard_haste, bar) == pytest.approx(29 * 1.2)


# the first has a bear morph beside it, and its number is too small to read while it pops in
@pytest.mark.parametrize("name, top, speed", (
    ("haste-popping-in.png", 0, (29 + 4) * 1.1), ("haste-popping-in.png", 48, 31.9),
    ("haste-coconut.png", 0, (29 + 10) * 1.1),
))
def test_real_haste_is_still_found(standard_haste, name, top, speed):
    """An icon that is popping in, one with the scenery showing through, and haste beside Coconut Haste."""
    assert haste_on(standard_haste, real_crop(name)[top:top + 48]) == pytest.approx(speed)


def faded(tile, rows, alpha=0.6, behind=(60, 90, 120)):
    """The icon running out: its top rows dim towards what is behind it."""
    tile = tile.copy()
    tile[:rows] = (tile[:rows] * (1 - alpha) + np.array(behind) * alpha).astype(np.uint8)
    return tile


def buff_bar(width=400):
    return np.full((48, width, 3), (60, 90, 120), np.uint8)


def plain_haste():
    tile = standard_tile(2)
    tile[18:] = 240
    return tile


@pytest.mark.parametrize("fadingFirst", (True, False))
def test_haste_running_out_beside_coconut_haste(standard_haste, fadingFirst):
    tiles = [faded(plain_haste(), 30), plain_haste()]
    bar = buff_bar()
    bar[4:42, 152:228] = np.hstack(tiles if fadingFirst else tiles[::-1])
    assert haste_on(standard_haste, bar) == pytest.approx((29 + 10) * 1.1)


def test_grey_scenery_beside_a_fading_icon_leaves_its_count(standard_haste):
    tile = plain_haste()
    tile[18:, 14:] = standard_tile(10)[18:, 14:]
    bar = buff_bar()
    bar[4:42, 146:152] = 100
    bar[4:42, 152:190] = faded(tile, 11, 0.2)
    assert haste_on(standard_haste, bar) == pytest.approx(58)


def test_haste_cut_off_at_the_right_edge(standard_haste):
    bar = buff_bar()
    bar[4:42, 388:] = plain_haste()[:, :12]
    assert haste_on(standard_haste, bar) == pytest.approx(31.9)


@pytest.mark.parametrize("cut", (22, 23, 24))
def test_haste_cut_off_at_the_left_edge_keeps_both_digits(haste, cut):
    bar = np.full((96, 800, 3), (60, 90, 120), np.uint8)
    bar[8:84, :76 - cut] = np.asarray(Image.open(TILE).convert("RGB"))[:, cut:]
    assert haste_on(haste, bar) == pytest.approx(58)


@pytest.mark.parametrize("white", (237, 240, 243))
@pytest.mark.parametrize("rows", (20, 30))
def test_haste_running_out_in_front_of_a_white_wall(standard_haste, white, rows):
    """A wall of nearly the icon's own white leaves it hardly any edge."""
    bar = buff_bar()
    bar[:, 110:230] = white
    bar[4:42, 152:190] = faded(plain_haste(), rows, 0.7, (white,) * 3)
    reader = standard_haste
    found = haste_on(reader, bar)
    reader.mayBeHaste = lambda *args: True     # what the white line alone reads
    assert found == haste_on(reader, bar)


def test_scenery_is_read_under_the_windows_setup(monkeypatch, haste):
    monkeypatch.setattr(sys, "platform", "win32")
    window = types.SimpleNamespace(isRetina=False, multi=1, mx=0, my=0, mw=400, yOffset=0)
    reader = HasteCompensationRevamped(window, 29)
    reader.hasteFigure = None
    assert haste_on(reader, real_crop("haste-scenery.png")[:48]) == pytest.approx(29)


def report_haste(bar, multi):
    """Where the report's sampler finds the first haste icon."""
    color, size = UPTIME_BUFF_COLORS["haste"]
    detector = BuffDetector(types.SimpleNamespace(multi=multi, isRetina=multi == 2))
    return detector.detectBuffColorInImage(bar[:, :, ::-1], color, size, y1=30 * multi,
                                           variation=UPTIME_BUFF_COLOR_VARIATIONS["haste"], searchDirection=6)


def test_report_finds_haste_and_not_the_numbers_on_other_buffs():
    """The white digits of x529, x1000 and x31 were taken for haste, and x31 read as 11 stacks."""
    bar = np.asarray(Image.open(os.path.join(os.path.dirname(TILE), "buff-bar-retina.png")).convert("RGB"))
    assert report_haste(bar, 2)[0] == 836
    assert not report_haste(bar[:, :836], 2)


@pytest.mark.parametrize("count", [2, 4])
def test_report_finds_real_standard_haste_icons(count):
    bar = np.zeros((45, 200, 3), np.uint8)
    bar[4:42, 76:114] = standard_tile(count)
    assert report_haste(bar, 1)[0] == 76
