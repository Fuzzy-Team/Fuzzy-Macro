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
                        lambda img, transform, buff=None: widths.append(img.shape[1]) or "29")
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
