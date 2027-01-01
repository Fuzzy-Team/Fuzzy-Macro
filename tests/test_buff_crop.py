"""Which part of a buff tile the stack count is read from."""
import types
from pathlib import Path

import cv2
import numpy as np
import pytest

from modules.reports import buffs

TESTS = Path(__file__).parent
YELLOW, DARK = (60, 250, 250), (40, 40, 40)


def cropWidth(scale, tileRight, monkeypatch, buff="blessing", path="icon"):
    """Width of the crop read for a tile starting at the second slot, drawn up to column tileRight."""
    tile = 38 * scale
    screen = np.full((45 * scale, 400 * scale, 4), 255, np.uint8)
    screen[..., :3] = DARK
    screen[-42 * scale:-3 * scale, tile:tileRight, :3] = YELLOW
    detector = buffs.BuffDetector(types.SimpleNamespace(isRetina=scale == 2, multi=scale, display_type="retina"))
    widths = []
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust",
                        lambda img, transform, **kwargs: widths.append(img.shape[1]) or "29")
    if path == "icon":
        template = np.zeros((23 * scale, 34 * scale, 3), np.uint8)
        monkeypatch.setattr(buffs, "adjustImage", lambda *args: template)
        monkeypatch.setattr(buffs, "locateTransparentImage", lambda *args, **kwargs: (0.9, (tile, 6 * scale)))
        detector.getBuffsWithImage({buff: ["top", True, True]}, screen=screen)
    else:
        rect = (tile + 16 * scale, 30 * scale, 10 * scale, 6 * scale)
        detector.getBuffQuantityFromDetectedRect(screen, rect, buff=buff)
    return widths[0], detector.buffSize + 5


@pytest.mark.parametrize("path", ["icon", "colour"])
@pytest.mark.parametrize("scale", [1, 2])
def test_crop_stops_at_the_next_tile(monkeypatch, scale, path):
    width, _ = cropWidth(scale, 76 * scale, monkeypatch, path=path)
    assert width == 38 * scale


@pytest.mark.parametrize("scale", [1, 2])
def test_enlarged_tile_keeps_the_wide_crop(monkeypatch, scale):
    width, wide = cropWidth(scale, 80 * scale, monkeypatch)
    assert width == wide


@pytest.mark.parametrize("buff", ["bloat", "tide_blessing"])
def test_decimal_stacks_keep_the_wide_crop(monkeypatch, buff):
    width, wide = cropWidth(2, 152, monkeypatch, buff=buff, path="colour")
    assert width == wide


def reader(scale, display_type="retina"):
    return buffs.BuffDetector(types.SimpleNamespace(isRetina=scale == 2, multi=scale, display_type=display_type))


@pytest.mark.parametrize("image, scale, buff, slot", [
    ("buff-bar-retina", 2, "bloat", 1), ("buff-bar-retina", 2, "focus", 5), ("buff-bar-retina", 2, "balloon_aura", 9),
    ("buff-counts-standard", 1, "focus", 2), ("buff-counts-standard", 1, "reindeerfetch", 4),
    ("buff-counts-standard", 1, "balloon_aura", 5),
])
def test_colour_crop_starts_inside_its_own_tile(monkeypatch, image, scale, buff, slot):
    """Balloon Aura x6 was reported as 10, the number on the tile before it."""
    tiles = cv2.imread(str(TESTS / f"{image}.png"))[-(82 if scale == 2 else 38):]
    tile = 38 * scale
    screen = np.zeros((45 * scale, tiles.shape[1], 3), np.uint8)
    screen[-tiles.shape[0] - (0 if scale == 2 else 3):][:tiles.shape[0]] = tiles
    screen = screen[:, :(slot + 1) * tile]
    detector = reader(scale)
    color, size = buffs.UPTIME_BUFF_COLORS[buff]
    rect = detector.detectBuffColorInImage(screen, color, size, y1=30 * scale, y2=50 * scale,
                                           variation=buffs.UPTIME_BUFF_COLOR_VARIATIONS[buff], searchDirection=7)
    assert rect and slot * tile <= rect[0] + rect[2] // 2 < (slot + 1) * tile
    crops = []
    monkeypatch.setattr(detector, "_readDigits", lambda *args: None)  # this is about the text reader's crop
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda img, *args, **kwargs: crops.append(img) or "1")
    # Room to the right, so the crop isn't pushed left by the end of the strip.
    screen = np.pad(screen, ((0, 0), (0, 100 * scale), (0, 0)))
    detector.getBuffQuantityFromDetectedRect(screen, rect, buff=buff)
    own = screen[max(0, screen.shape[0] - detector.buffSize - 2):, slot * tile:(slot + 1) * tile]
    np.testing.assert_array_equal(crops[0][:, :tile], own[:crops[0].shape[0]])


def blessing_and_aura(size):
    if size == "retina":
        sheet = cv2.imread(str(TESTS / "buff-bar-retina.png"))[8:84]
        return sheet[:, 4 * 76:5 * 76], sheet[:, 9 * 76:10 * 76]
    sheet = cv2.imread(str(TESTS / "buff-counts-standard.png"))
    return sheet[:, 114:152], sheet[:, 190:228]


@pytest.mark.parametrize("row, slot", [(0, 4), (1, 4), (2, None)])
def test_blessing_is_found_over_any_scenery_and_not_in_the_blue_feather(monkeypatch, row, slot):
    """Its icon is see-through, so blue or green scenery behind it made a plain image match miss it."""
    monkeypatch.chdir(TESTS.parent / "src")
    strip = cv2.imread(str(TESTS / "buff-bar-blessing-standard.png"))[45 * row:45 * (row + 1)]
    found = reader(1, "built-in").findBlessingIcon(strip)
    assert found is None if slot is None else abs(found - slot * buffs.BUFF_TILE_WIDTH) <= 2


@pytest.mark.parametrize("size, platform", [("standard", "darwin"), ("standard", "win32"), ("retina", "darwin")])
@pytest.mark.parametrize("order", [["blessing", "aura"], ["aura", "blessing"], ["aura"], ["aura running out"]])
def test_blessing_is_not_read_from_the_balloon_aura_tile(monkeypatch, size, platform, order):
    """Both icons are a blue balloon, so Balloon Aura x7 was read as Blessing x7, with or without a Blessing."""
    monkeypatch.chdir(TESTS.parent / "src")
    monkeypatch.setattr("sys.platform", platform)
    blessing, aura = blessing_and_aura(size)
    scale, tile = len(aura) // 38, len(aura)
    running_out = aura.copy()
    yellow = (np.abs(aura.astype(int) - (0x38, 0xFD, 0xFA)) <= 8).all(axis=2)
    yellow[tile // 5:] = False  # the background drains from the top
    running_out[yellow] = (70, 110, 70)
    tiles = [{"blessing": blessing, "aura": aura, "aura running out": running_out}[name] for name in order]
    screen = np.full((45 * scale, 400 * scale, 3), (70, 110, 70), np.uint8)
    screen[-41 * scale:-3 * scale, 2 * tile:(2 + len(tiles)) * tile] = np.hstack(tiles)
    detector = reader(scale, "built-in" if scale == 1 else "retina")
    middles = []
    monkeypatch.setattr(detector, "_tileCropRight", lambda screen, cropX, iconX, buff: middles.append(iconX) or cropX + tile)
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda *args, **kwargs: "25")
    screen = cv2.cvtColor(screen, cv2.COLOR_BGR2BGRA)
    before = screen.copy()
    count, = detector.getBuffsWithImage({"blessing": ["top", True, True]}, screen=screen)
    np.testing.assert_array_equal(screen, before)  # the report reads the other buffs from it next
    if "blessing" in order:
        assert count == "25" and middles[0] // tile == 2 + order.index("blessing")
    else:
        assert count == "0"


# Tiles of a red hive's buff bar on a Retina Mac, in order: Haste, Precision x6, Focus, Flame Fuel, Scorching Star,
# Dark Heat x4, Pollen Mark, Baby Love, Honey Mark, Flame Heat (its last quarter was cut off and is filled in with
# its red) and the game's Precise Mark icon.
RED_TILES = {"precision": 1, "flame_fuel": 3, "dark_heat": 5, "flame_heat": 9, "precise_mark": 10}


def red_bar(scale, slots=range(11), start=2):
    sheet = cv2.imread(str(TESTS / "red-buffs-retina.png"))
    tile = 38 * scale
    tiles = [cv2.resize(sheet[:, slot * 76:(slot + 1) * 76], (tile, tile), interpolation=cv2.INTER_AREA) for slot in slots]
    screen = np.full((45 * scale, 700 * scale, 3), (70, 110, 70), np.uint8)
    bottom = len(screen) - (3 if scale == 1 else 4)
    screen[bottom - tile:bottom, start * tile:(start + len(tiles)) * tile] = np.hstack(tiles)
    return screen, bottom


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("key", list(buffs.TILE_UPTIME_BUFFS))
def test_red_hive_buffs_are_told_apart(scale, key):
    detector, slot = reader(scale), RED_TILES[key]
    screen, _ = red_bar(scale)
    left, _ = detector.findBuffTile(screen, key)
    assert left == (2 + slot) * 38 * scale
    screen, _ = red_bar(scale, [other for other in range(11) if other != slot])
    assert detector.findBuffTile(screen, key) is None


def test_other_buffs_and_plain_colours_are_not_red_hive_buffs():
    for name, scale in (("buff-bar-retina", 2), ("buff-counts-standard", 1)):
        tiles = cv2.imread(str(TESTS / f"{name}.png"))[-(82 if scale == 2 else 38):]
        screen = np.zeros((45 * scale, tiles.shape[1], 3), np.uint8)
        screen[-tiles.shape[0] - (0 if scale == 2 else 3):][:tiles.shape[0]] = tiles
        assert not [key for key in buffs.TILE_UPTIME_BUFFS if reader(scale).findBuffTile(screen, key)]
    for key, (background, *_) in buffs.TILE_UPTIME_BUFFS.items():
        wall = np.full((90, 800, 3), [background >> shift & 0xFF for shift in (0, 8, 16)], np.uint8)
        assert reader(2).findBuffTile(wall, key) is None


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("filled", [1.0, 0.5, 0.2, 0.05])
def test_flame_heat_is_read_from_how_full_its_tile_is(scale, filled):
    screen, bottom = red_bar(scale, [5, 9, 1])
    tile = 38 * scale
    area = screen[bottom - tile:bottom, 3 * tile:4 * tile]
    empty = area[:round(tile * (1 - filled))]
    empty[(np.abs(empty.astype(int) - (6, 26, 232)) <= 10).all(axis=2)] = (46, 54, 56)
    assert reader(scale).readBuffTile(screen, "flame_heat") == pytest.approx(1 + filled, abs=0.04)


@pytest.mark.parametrize("key, crop_slot", [("precision", 1), ("dark_heat", 5)])
def test_red_hive_stacks_are_read_from_their_own_tile(monkeypatch, key, crop_slot):
    detector = reader(2)
    crops = []
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda img, *args, **kwargs: crops.append(img) or "6")
    screen, _ = red_bar(2)
    assert detector.readBuffTile(screen, key) == 6
    left = (2 + crop_slot) * 76
    np.testing.assert_array_equal(crops[0][:, :76], screen[90 - 78:, left:left + 76])


@pytest.mark.parametrize("scale, display", [(1, 2), (2, 1)])
@pytest.mark.parametrize("key", list(buffs.TILE_UPTIME_BUFFS))
def test_red_hive_buffs_are_read_on_a_screen_with_another_scale(monkeypatch, scale, display, key):
    detector, crops = reader(display), []
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda img, *args, **kwargs: crops.append(img) or "6")
    monkeypatch.setattr(detector, "_readDigits", lambda *args: 0)
    screen, _ = red_bar(scale)
    found = detector.findBuffTile(screen, key)
    assert found and found[0] == (2 + RED_TILES[key]) * 38 * scale
    expected = 2.0 if key == "flame_heat" else 1 if buffs.BUFF_RENDER_CONFIG[key][0] == "binary" else 6
    assert detector.readBuffTile(screen, key) == pytest.approx(expected, abs=0.04)
    if crops:  # the count is read from its own tile, all of it
        left = found[0]
        np.testing.assert_array_equal(crops[0][:, :38 * scale], screen[-crops[0].shape[0]:, left:left + 38 * scale])


@pytest.mark.parametrize("scale, display", [(1, 2), (2, 1)])
def test_scorching_star_is_found_on_a_screen_with_another_scale(scale, display):
    detector = reader(display)
    for slots in ([9, 4], [slot for slot in range(11) if slot != 4]):
        screen = red_bar(scale, slots)[0]
        assert detector.findBuffColour(screen, "scorching_star") == reader(scale).findBuffColour(screen, "scorching_star")


@pytest.mark.parametrize("scale, display", [(1, 2), (2, 1)])
def test_colours_are_found_on_a_screen_with_another_scale(scale, display):
    screen = np.zeros((45 * scale, 200 * scale, 3), np.uint8)
    screen[32 * scale:40 * scale, 50 * scale:60 * scale] = 200
    found = reader(display).detectBuffColorInImage(screen, 0xc8c8c8, (8, 1), y1=30 * scale)
    assert found == reader(scale).detectBuffColorInImage(screen, 0xc8c8c8, (8, 1), y1=30 * scale) != []


@pytest.mark.parametrize("scale, display", [(1, 2), (2, 1)])
@pytest.mark.parametrize("key, slot", [("precision", 1), ("focus", 5)])
def test_every_stack_reader_gets_the_same_picture_on_a_screen_with_another_scale(monkeypatch, scale, display, key, slot):
    screen, _ = red_bar(scale)
    rect = ((2 + slot) * 38 * scale, 0, 38 * scale, 38 * scale)

    def pictures(detector):
        seen = []
        monkeypatch.setattr(detector, "_readText", lambda image, *_args: seen.append(np.asarray(image)) or "")
        monkeypatch.setattr(detector, "_readDigits", lambda *_args: 0)
        detector.getBuffQuantityFromDetectedRect(screen, rect, xOffset=0, buff=key)
        return seen

    expected, seen = pictures(reader(scale)), pictures(reader(display))
    assert len(seen) == len(expected)
    for picture, wanted in zip(seen, expected):
        np.testing.assert_array_equal(picture, wanted)


@pytest.mark.parametrize("scale", [1, 2])
def test_scorching_star_is_found_behind_its_count_and_flame_heat_is_not_it(scale):
    detector = reader(scale)
    assert not detector.findBuffColour(red_bar(scale, [slot for slot in range(11) if slot != 4])[0], "scorching_star")
    assert detector.findBuffColour(red_bar(scale, [9, 4])[0], "scorching_star")


@pytest.mark.parametrize("text, expected", [("×4", 4), ("x101", 1), ("4", 1)])
def test_small_dark_heat_count_against_the_flame(monkeypatch, text, expected):
    detector = reader(1)
    screen, _ = red_bar(1)
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda *args, **kwargs: "1")

    def read(image):
        assert image.size == (176, 96)
        assert np.asarray(image).min() == 0
        return text

    monkeypatch.setattr(detector, "_readText", read)
    assert detector.readBuffTile(screen, "dark_heat") == expected
