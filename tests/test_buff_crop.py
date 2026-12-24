"""Where the stack-count crop of a buff tile ends."""
import types

import numpy as np
import pytest

from modules.reports import buffs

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
