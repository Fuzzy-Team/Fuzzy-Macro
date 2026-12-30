"""A single missed frame must not end a search or count towards giving up."""
from unittest.mock import MagicMock

import numpy as np
import pytest

from modules.macro import vicious_sense
from modules.submacros import autoGiftedBasicBee


def test_only_misses_in_a_row_realign_the_vicious_fight(monkeypatch):
    seen = iter([False, True, False, True, False, True, False, False, False])
    fight = vicious_sense.SenseFight(MagicMock(), "rose", lambda: None)
    fight.macro.mondoFrame.return_value = np.zeros((100, 100, 3), np.uint8)
    current = [False]
    fight.macro.mondoHealthBar.side_effect = lambda _frame, green: (1, 1) if current[0] else None
    fight.greenUntil = 0
    fight.sprinklerSearch = lambda: None
    fight.hold = fight.setSpace = lambda *_args: None
    monkeypatch.setattr(vicious_sense, "sleep", lambda _seconds: None)
    realigned = []
    fight.fieldAlign = lambda: realigned.append(step)

    for step, current[0] in enumerate(seen):
        fight.align()

    assert realigned == [8]


def test_the_gifted_basic_bee_search_scrolls_past_a_lagged_frame(monkeypatch):
    runner = autoGiftedBasicBee.AutoGiftedBasicBeeRunner.__new__(autoGiftedBasicBee.AutoGiftedBasicBeeRunner)
    runner._inventory_open = True
    runner._roblox_window = MagicMock(mx=0, my=0)
    runner._scroll_steps = None
    runner._cached_inventory_positions = {}
    runner._raise_if_stopped = runner._scroll_inventory_to_top = lambda: None
    scrolls = []
    runner._scroll_inventory_down = lambda steps=1: scrolls.append(steps)
    runner._find_item_in_visible_inventory = lambda _name, whole_list=False: (5, 5) if len(scrolls) >= 10 else None
    monkeypatch.setattr(autoGiftedBasicBee, "mouse", MagicMock())
    monkeypatch.setattr(autoGiftedBasicBee.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(autoGiftedBasicBee, "mssScreenshotNP", lambda *_args: np.zeros((10, 10, 4), np.uint8))

    # scroll 3 shows the same frame as scroll 2
    monkeypatch.setattr(autoGiftedBasicBee, "average_hash", lambda _image: 2 if len(scrolls) == 3 else len(scrolls))
    assert runner._find_item_in_inventory("royal jelly") == (5, 5)

    # at the end of the list every frame is the same
    scrolls.clear()
    runner._find_item_in_visible_inventory = lambda _name, whole_list=False: None
    monkeypatch.setattr(autoGiftedBasicBee, "average_hash", lambda _image: 1)
    assert runner._find_item_in_inventory("royal jelly") is None
    assert scrolls == [1, 1, 1, 1, -1]


@pytest.mark.parametrize("late_frames", [False, True])
@pytest.mark.parametrize("height", [768, 1080])
@pytest.mark.parametrize("windows, scroll_pixels", [(True, 200 / 120 * 100), (True, 200 / 120 * 150), (False, 10)])
def test_the_gifted_basic_bee_search_finds_royal_jelly_anywhere(monkeypatch, windows, scroll_pixels, height, late_frames):
    # 45 items, 80 pixels each. A Windows wheel notch is 120 units and moves the list about 100 to 150 pixels.
    top, row, items = 170, 80, 45
    bottom = height - 60
    now, shown = [0], [0]

    def scroll(clicks, _pause=False):
        shown[0] = now[0] if late_frames else None
        now[0] = min(items * row - (bottom - top), max(0, now[0] - clicks * scroll_pixels))

    def settle(seconds):
        if seconds >= 0.3:
            shown[0] = None

    def screenshot(_x, y, _w, h):
        return y, h, now[0] if shown[0] is None else shown[0]

    def read(image):
        y, h, position = image
        name = top + place * row - position + 7
        if name < max(y, top) or name + 18 > min(y + h, bottom):
            return []
        name -= y
        if place % 2:  # the Windows text reader can split the name in two
            return [
                ([(150, name), (200, name + 20)], ("Jelly", 1)),
                ([(100, name + 25), (200, name + 43)], ("Transforms a bee", 1)),
                ([(94, name + 2), (150, name + 20)], ("Royal", 1)),
            ]
        return [([(100, name), (200, name + 18)], ("Royal Jelly", 1))]

    monkeypatch.setattr(autoGiftedBasicBee, "mouse", MagicMock(IS_WINDOWS=windows, scroll=scroll))
    monkeypatch.setattr(autoGiftedBasicBee.time, "sleep", settle)
    monkeypatch.setattr(autoGiftedBasicBee, "mssScreenshot", screenshot)
    monkeypatch.setattr(autoGiftedBasicBee, "mssScreenshotNP", lambda *_args: np.zeros((10, 10, 4), np.uint8))
    monkeypatch.setattr(autoGiftedBasicBee, "average_hash", lambda _image: screenshot(0, 0, 0, 0)[2])
    monkeypatch.setattr("modules.screen.ocr.ocrRead", read)
    for place in range(items):
        now[0], shown[0] = 0, None
        runner = autoGiftedBasicBee.AutoGiftedBasicBeeRunner()
        runner._inventory_open = True
        runner._roblox_window = MagicMock(mx=0, my=0, mh=height, multi=1)
        for _ in range(2):  # the second search jumps to where the first one ended
            _x, y = runner._find_item_in_inventory("royaljelly")
            assert abs(y + now[0] - top - (place * row + row / 2)) < row / 2, place
