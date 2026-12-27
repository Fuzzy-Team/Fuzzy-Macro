"""Stack counts the text reader got wrong."""
import types
from pathlib import Path

import cv2
import numpy as np
import pytest

from modules.reports import buffs

TESTS = Path(__file__).parent


@pytest.fixture(autouse=True)
def inSource(monkeypatch):
    monkeypatch.chdir(TESTS.parent / "src")


def reader(scale):
    return buffs.BuffDetector(types.SimpleNamespace(isRetina=scale == 2, multi=scale, display_type="retina"))


# Real tiles the text reader took for x6, x710, x1, x9 and x1 (standard), and x6, x1, x7, x7 and x1 (Retina)
@pytest.mark.parametrize("image, scale, counts", [
    ("standard", 1, [("bomb_combo", "9"), ("bomb_combo", "10"), ("bomb_combo", "8"), ("focus", "6"),
                     ("balloon_aura", "3")]),
    ("retina", 2, [("bomb_combo", "9"), ("bomb_combo", "3"), ("focus", "2"), ("balloon_aura", "2"),
                   ("balloon_aura", "7")]),
])
def test_the_digits_are_read_from_the_tile(monkeypatch, image, scale, counts):
    screen = cv2.imread(str(TESTS / f"buff-stacks-misread-{image}.png"))
    detector = reader(scale)
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda *args, **kwargs: "text reader")
    tile = 38 * scale
    for slot, (buff, count) in enumerate(counts):
        rect = (slot * tile + 16 * scale, 30 * scale, 10 * scale, 6 * scale)
        assert detector.getBuffQuantityFromDetectedRect(screen, rect, buff=buff) == count


def test_counts_the_digits_cannot_settle_go_to_the_text_reader():
    # the tiles are x2, x4, x3, x25, x6, x7, x9, x10, x31 and x8
    tiles = cv2.imread(str(TESTS / "buff-counts-standard.png"))
    screen = np.zeros((45, tiles.shape[1], 3), np.uint8)
    screen[4:4 + tiles.shape[0]] = tiles
    detector = reader(1)
    assert [detector._readDigits(screen, slot * 38) for slot in range(10)] == [2, 4, 3, None, 6, 7, 9, 10, None, 8]


def test_an_x10_with_its_1_missed_is_not_read_as_a_3():
    screen = cv2.imread(str(TESTS / "buff-stacks-misread-standard.png"))
    screen[29:41, 62:65] = 39  # paints over the 1 on the x10 tile
    assert reader(1)._readDigits(screen, 38) is None


@pytest.mark.parametrize("first, enlarged, count, extraReads", [
    ("100", "x1000", "1000", 1),
    ("1", "x1000", "1000", 1),
    ("100", "100g", "100", 1),  # not a whole count
    ("100", "x71000", "100", 1),
    ("52", "x5", "52", 1),
    ("1000", "x1000", "1000", 0),
])
def test_tabby_below_its_cap_is_read_again_enlarged(monkeypatch, first, enlarged, count, extraReads):
    detector = reader(2)
    monkeypatch.setattr(buffs.ocr, "ocrLib", "ocrmac")
    template = np.zeros((46, 68, 3), np.uint8)
    monkeypatch.setattr(buffs, "adjustImage", lambda *args: template)
    monkeypatch.setattr(buffs, "locateTransparentImage", lambda *args, **kwargs: (0.9, (76, 12)))
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda *args, **kwargs: first)
    reads = []
    monkeypatch.setattr(detector, "_readText", lambda image: reads.append(image) or enlarged)
    screen = np.zeros((90, 800, 4), np.uint8)
    assert detector.getBuffsWithImage({"tabby_love": ["top", True, True]}, screen=screen) == [count]
    assert len(reads) == extraReads
