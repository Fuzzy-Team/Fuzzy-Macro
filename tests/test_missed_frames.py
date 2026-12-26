"""A single missed frame must not end a search or count towards giving up."""
from unittest.mock import MagicMock

import numpy as np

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
    runner._scroll_inventory_down = lambda: scrolls.append(1)
    runner._find_item_in_visible_inventory = lambda _name: (5, 5) if len(scrolls) >= 10 else None
    monkeypatch.setattr(autoGiftedBasicBee, "mouse", MagicMock())
    monkeypatch.setattr(autoGiftedBasicBee.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(autoGiftedBasicBee, "mssScreenshotNP", lambda *_args: np.zeros((10, 10, 4), np.uint8))

    # scroll 3 shows the same frame as scroll 2
    monkeypatch.setattr(autoGiftedBasicBee, "average_hash", lambda _image: 2 if len(scrolls) == 3 else len(scrolls))
    assert runner._find_item_in_inventory("royal jelly") == (5, 5)

    # at the end of the list every frame is the same
    scrolls.clear()
    runner._find_item_in_visible_inventory = lambda _name: None
    monkeypatch.setattr(autoGiftedBasicBee, "average_hash", lambda _image: 1)
    assert runner._find_item_in_inventory("royal jelly") is None
    assert len(scrolls) == 4
