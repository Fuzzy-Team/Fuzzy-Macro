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


@pytest.mark.parametrize("windows, scroll_pixels", [(True, 200 / 120 * 120), (False, 10)])
@pytest.mark.parametrize("late_frames", [False, True])
@pytest.mark.parametrize("first_place, second_place", [(0, 28), (10, 28), (10, 44)])
def test_the_gifted_basic_bee_search_alternates_between_cached_items_without_drift(
    monkeypatch, windows, scroll_pixels, late_frames, first_place, second_place
):
    # Simulates alternating between Basic Egg (top or mid-list) and Royal Jelly (mid-list or clamped bottom).
    top, row, items = 170, 80, 45
    height = 768
    bottom = height - 60
    places = {"basicegg": first_place, "royaljelly": second_place}
    labels = {"basicegg": "Basic Egg", "royaljelly": "Royal Jelly"}
    now, shown = [0], [None]
    scroll_calls = []
    teleport_calls = []

    def scroll(clicks, pause=False):
        scroll_calls.append((clicks, pause))
        shown[0] = now[0] if late_frames else None
        now[0] = min(items * row - (bottom - top), max(0, now[0] - clicks * scroll_pixels))

    def settle(seconds):
        if seconds >= 0.3:
            shown[0] = None

    def screenshot(_x, y, _w, h):
        return y, h, now[0] if shown[0] is None else shown[0]

    def read(image):
        y, h, position = image
        results = []
        for key, place in places.items():
            name = top + place * row - position + 7
            if name < max(y, top) or name + 18 > min(y + h, bottom):
                continue
            name -= y
            results.append(([(100, name), (200, name + 18)], (labels[key], 1)))
        return results

    fake_mouse = MagicMock(
        IS_WINDOWS=windows,
        scroll=scroll,
        teleport=lambda x, y: teleport_calls.append((x, y)),
    )
    monkeypatch.setattr(autoGiftedBasicBee, "mouse", fake_mouse)
    monkeypatch.setattr(autoGiftedBasicBee.time, "sleep", settle)
    monkeypatch.setattr(autoGiftedBasicBee, "mssScreenshot", screenshot)
    monkeypatch.setattr(autoGiftedBasicBee, "mssScreenshotNP", lambda *_args: np.zeros((10, 10, 4), np.uint8))
    monkeypatch.setattr(autoGiftedBasicBee, "average_hash", lambda _image: screenshot(0, 0, 0, 0)[2])
    monkeypatch.setattr("modules.screen.ocr.ocrRead", read)

    runner = autoGiftedBasicBee.AutoGiftedBasicBeeRunner()
    runner._inventory_open = True
    runner._roblox_window = MagicMock(mx=0, my=0, mh=height, multi=1)

    top_scrolls = []
    real_to_top = runner._scroll_inventory_to_top

    def tracked_to_top():
        top_scrolls.append(len(scroll_calls))
        return real_to_top()

    runner._scroll_inventory_to_top = tracked_to_top

    # Warm up both cached positions, then alternate 4 full cycles.
    for cycle in range(5):
        for item in ("basicegg", "royaljelly"):
            before_top = len(top_scrolls)
            before_teleports = len(teleport_calls)
            _x, y = runner._find_item_in_inventory(item)
            expected = places[item] * row + row / 2
            assert abs(y + now[0] - top - expected) < row / 2, (cycle, item)
            if cycle >= 1 and first_place > 0 and second_place == 28:
                # Mid-list alternating jumps move relatively without resetting to the top.
                assert len(top_scrolls) == before_top
                # One teleport for the initial focus click + at most one to focus the scroll area.
                assert len(teleport_calls) - before_teleports <= 2

    # If a cached item moves later in the list, the cache invalidates and the fallback scan finds it.
    places["royaljelly"] = 36 if second_place != 36 else 20
    _x, y = runner._find_item_in_inventory("royaljelly")
    expected = places["royaljelly"] * row + row / 2
    assert abs(y + now[0] - top - expected) < row / 2

    # Never uses pyautogui's 0.1s per-scroll pause during inventory scrolling.
    assert all(not pause for _clicks, pause in scroll_calls)


def test_jump_inventory_steps_stops_immediately_when_stopped(monkeypatch):
    runner = autoGiftedBasicBee.AutoGiftedBasicBeeRunner()
    runner._roblox_window = MagicMock(mx=0, my=0, mh=768, multi=1)
    runner._scroll_steps = 0
    ticks = []

    def scroll(_clicks, _pause=False):
        ticks.append(1)
        if len(ticks) >= 3:
            runner._stop_event.set()

    monkeypatch.setattr(autoGiftedBasicBee, "mouse", MagicMock(IS_WINDOWS=True, scroll=scroll))
    monkeypatch.setattr(autoGiftedBasicBee.time, "sleep", lambda _s: None)

    with pytest.raises(RuntimeError, match="Stopped by user"):
        runner._jump_inventory_steps(20)
    assert len(ticks) == 3
    assert runner._scroll_steps == 3


def test_find_item_after_scrolling_raises_if_stopped_during_settle_wait(monkeypatch):
    runner = autoGiftedBasicBee.AutoGiftedBasicBeeRunner()
    ocr_called = []

    def stop_during_sleep(_seconds):
        runner._stop_event.set()

    monkeypatch.setattr(autoGiftedBasicBee.time, "sleep", stop_during_sleep)
    runner._find_item_in_visible_inventory = lambda *_a, **_k: ocr_called.append(1) or (10, 10)

    with pytest.raises(RuntimeError, match="Stopped by user"):
        runner._find_item_after_scrolling("royaljelly")
    assert ocr_called == []
