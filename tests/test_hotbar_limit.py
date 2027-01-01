import datetime
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from modules.controls.sleep import InterruptRequested
from modules.macro import core, gather, inventory, planters
from modules.macro.afb import AFBMixin
from modules.macro.planters import PlanterMixin
from modules.misc import hotbar_limit, settingsManager
from test_hotbar import _gatherHost, clock, makeMacro, pressed  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def day(monkeypatch, tmp_path):
    day = types.SimpleNamespace(today=lambda: datetime.date(2026, 1, 1))
    monkeypatch.setattr(hotbar_limit, "date", day)
    monkeypatch.setattr(hotbar_limit.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    # the fixtures above replace saveUserLiteral, which is shared by both modules
    monkeypatch.setattr(hotbar_limit, "_save",
                        lambda today, uses: (tmp_path / hotbar_limit.FILE).write_text(str({"day": today, "uses": uses})))
    return day


def test_off_by_default_and_counts_nothing(tmp_path):
    settings = settingsManager.getDefaultProfileSettings()
    assert all(settings[f"hotbar{slot}_daily_limit"] == 0 for slot in range(1, 8))
    assert all(hotbar_limit.take(settings, 1) for _ in range(100))
    assert not (tmp_path / hotbar_limit.FILE).exists()


@pytest.mark.parametrize("value", ["", None, "lots", -3, float("inf"), float("nan")])
def test_a_broken_limit_is_no_limit(value):
    assert hotbar_limit.daily_limit({"hotbar1_daily_limit": value}, 1) == 0


def test_uses_stop_at_the_limit_and_start_again_the_next_day(day):
    settings = {"hotbar1_daily_limit": 2, "hotbar2_daily_limit": 2}
    assert [hotbar_limit.take(settings, 1) for _ in range(3)] == [True, True, False]
    assert not hotbar_limit.available(settings, 1)
    assert hotbar_limit.available(settings, 2)
    hotbar_limit.give_back(settings, 1)
    assert hotbar_limit.available(settings, 1)
    day.today = lambda: datetime.date(2026, 1, 2)
    assert [hotbar_limit.take(settings, 1) for _ in range(3)] == [True, True, False]


def test_an_unreadable_count_file_starts_over(tmp_path):
    (tmp_path / hotbar_limit.FILE).write_text("not a count")
    assert hotbar_limit.take({"hotbar1_daily_limit": 1}, 1)


def test_a_timed_slot_presses_once_when_one_use_is_left(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_daily_limit=3)
    counts = []
    for _ in range(4):
        host.useHotbar()
        counts.append(len(pressed))
        clock.now += 60
    assert counts == [2, 3, 3, 3]
    assert pressed == ["1", "1", "1"]


def test_a_needed_item_is_not_pressed_past_the_limit(monkeypatch):
    keys = []
    host = makeMacro(hotbar1_daily_limit=1, hotbar1_item="whirligig")
    host.keyboard = types.SimpleNamespace(press=keys.append)
    host.checkPauseAndWait = host.raiseIfInterrupted = lambda: False
    monkeypatch.setattr(inventory, "is_stopped", lambda: False)
    monkeypatch.setattr(inventory, "is_paused", lambda: False)
    monkeypatch.setattr(inventory, "time", types.SimpleNamespace(time=lambda: 0, sleep=lambda secs: None))
    monkeypatch.setattr(host, "_loadHotbarTimings", dict)
    monkeypatch.setattr(inventory.settingsManager, "saveUserLiteral", lambda name, value: None)
    assert host.useItem("whirligig")
    assert not host.useItem("whirligig")
    assert keys == ["1"]


def test_an_inventory_item_counts_one_use(clock, pressed, monkeypatch):
    host = makeMacro(hotbar1_use_when="always", hotbar1_from_inventory=True, hotbar1_item="gumdrops", hotbar1_daily_limit=2)
    host.isGathering = True
    used = []
    host.useItemInInventory = lambda item: used.append(item) or True
    for _ in range(4):
        host.useInventoryTimers()
        clock.now += 3600
    assert used == ["gumdrops", "gumdrops"]


LIMIT_ONE = {"hotbar1_daily_limit": 1}


def test_a_count_that_cannot_be_saved_holds_the_press_back(monkeypatch):
    def fail(today, uses):
        raise PermissionError("locked")
    monkeypatch.setattr(hotbar_limit, "_save", fail)
    assert hotbar_limit.take(LIMIT_ONE, 1) is False
    hotbar_limit.give_back(LIMIT_ONE, 1)


def test_a_count_that_cannot_be_read_holds_the_press_back(monkeypatch):
    def fail(path, mode):
        raise PermissionError("locked")
    monkeypatch.setattr(hotbar_limit, "readFile", fail)
    assert not hotbar_limit.available(LIMIT_ONE, 1)
    assert not hotbar_limit.take(LIMIT_ONE, 1)


def test_a_use_counted_across_midnight_keeps_its_own_day(day, tmp_path):
    dates = iter([datetime.date(2026, 1, 1), datetime.date(2026, 1, 2)])
    day.today = lambda: next(dates)
    (tmp_path / hotbar_limit.FILE).write_text(str({"day": "2026-01-01", "uses": {}}))
    assert hotbar_limit.take(LIMIT_ONE, 1)
    assert "2026-01-01" in (tmp_path / hotbar_limit.FILE).read_text()


def test_another_process_cannot_also_take_the_last_use(tmp_path):
    other = f"""
import datetime, sys
sys.path.insert(0, sys.argv[1])
from modules.misc import hotbar_limit, settingsManager
settingsManager.getUserDataPath = lambda name: sys.argv[2] + "/" + name
hotbar_limit.date = type("Day", (), {{"today": staticmethod(lambda: datetime.date(2026, 1, 1))}})
print("ready", flush=True)
print(hotbar_limit.take({LIMIT_ONE!r}, 1))
"""
    source = str(Path(hotbar_limit.__file__).parents[2])
    with hotbar_limit._locked():
        child = subprocess.Popen([sys.executable, "-c", other, source, str(tmp_path)], stdout=subprocess.PIPE, text=True)
        assert child.stdout.readline().strip() == "ready"
        with pytest.raises(subprocess.TimeoutExpired):
            child.wait(timeout=1)
        hotbar_limit._save("2026-01-01", {1: 1})
    assert child.communicate(timeout=30)[0].strip() == "False"


def timedItemHost(clock, **settings):
    host = makeMacro(hotbar1_use_when="always", hotbar1_from_inventory=True, hotbar1_item="gumdrops",
                     hotbar1_daily_limit=1, **settings)
    host.isGathering = True
    return host


def test_a_timed_item_is_counted_before_it_is_used(clock, pressed):
    host = timedItemHost(clock)
    availableDuringUse = []
    host.useItemInInventory = lambda item: availableDuringUse.append(hotbar_limit.available(host.setdat, 1)) or True
    host.useInventoryTimers()
    assert availableDuringUse == [False]


def test_a_timed_item_that_was_not_used_is_not_counted(clock, pressed):
    host = timedItemHost(clock)
    host.useItemInInventory = lambda item: False
    host.useInventoryTimers()
    assert hotbar_limit.available(host.setdat, 1)


def test_a_timed_item_is_left_when_its_last_use_just_went(clock, pressed, monkeypatch):
    host = timedItemHost(clock)
    due = host._hotbarSlotDue

    def dueThenTakenElsewhere(*args, **kwargs):
        result = due(*args, **kwargs)
        hotbar_limit.take(host.setdat, 1)
        return result

    used = []
    monkeypatch.setattr(host, "_hotbarSlotDue", dueThenTakenElsewhere)
    host.useItemInInventory = lambda item: used.append(item) or True
    host.useInventoryTimers()
    assert used == []


def test_a_dropped_key_is_not_counted(monkeypatch):
    host = makeMacro(hotbar1_daily_limit=1)
    host.keyboard = types.SimpleNamespace(press=lambda key: False)
    host.checkPauseAndWait = host.raiseIfInterrupted = lambda: False
    monkeypatch.setattr(inventory, "is_stopped", lambda: False)
    monkeypatch.setattr(inventory, "is_paused", lambda: False)
    monkeypatch.setattr(host, "_loadHotbarTimings", dict)
    monkeypatch.setattr(inventory.settingsManager, "saveUserLiteral", lambda name, value: None)
    saved = []
    monkeypatch.setattr(inventory.settingsManager, "saveUserLiteral", lambda name, value: saved.append(name))
    assert not host.pressHotbarSlot(1)
    assert saved == []
    assert hotbar_limit.available(host.setdat, 1)
    host.setdat["hotbar1_daily_limit"] = 0  # without a limit the press is recorded as before
    assert host.pressHotbarSlot(1)
    assert saved == ["hotbar_timings.txt"]


def test_a_dropped_timed_press_is_not_counted(clock, pressed, monkeypatch):
    monkeypatch.setattr(core.keyboard, "pagPress", lambda key: False)
    host = makeMacro(hotbar1_use_when="always", hotbar1_daily_limit=1)
    host.useHotbar()
    assert core.settingsManager.loadUserLiteral("hotbar_timings.txt") == {}
    assert hotbar_limit.available(host.setdat, 1)


def test_a_planter_comes_from_the_inventory_when_its_slot_was_just_used_up(monkeypatch):
    class Placed(Exception):
        pass

    host = PlanterMixin.__new__(PlanterMixin)
    host.setdat = {"planter_hotbar_paper_slot": 1, "hotbar1_daily_limit": 1}
    host.logger = types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
    host.hourlyReport = types.SimpleNamespace(addHourlyStat=lambda *args: None)
    host.blueTextScreen = lambda: None
    host.inventorySearchAvailable = lambda: False
    host.goToPlanter = lambda *args: hotbar_limit.take(host.setdat, 1)  # someone else takes it on the way

    def find(name, stop_event=None):
        host.planterCoords = (3, 4)

    def use(name, x, y):
        raise Placed((x, y))

    host.findPlanterInInventory = find
    host.refindPlanterInInventory = lambda name: None
    host.useItemInInventory = use
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    with pytest.raises(Placed, match="3, 4"):
        host.placePlanter("Paper", "sunflower", False)


def test_a_saved_count_that_is_not_a_number_is_ignored(tmp_path):
    (tmp_path / hotbar_limit.FILE).write_text(str({"day": "2026-01-01", "uses": {1: "lots", 2: 1}}))
    assert hotbar_limit.take(LIMIT_ONE, 1)
    assert not hotbar_limit.available({"hotbar2_daily_limit": 1}, 2)


def test_a_used_up_dice_slot_does_not_interrupt_a_gather():
    host = AFBMixin.__new__(AFBMixin)
    host.setdat = {"AFB_rebuff": 1, "AFB_glitter": False, "AFB_dice": "field dice", "AFB_slotD": 1,
                   "AFB_slotG": 2, "hotbar1_daily_limit": 1}
    host.AFBglitter = False
    host._AFBTimeLimitReached = lambda: False
    host.hasAFBRespawned = lambda name, cooldown: True
    assert host.canAFBInterruptGather()
    hotbar_limit.take(host.setdat, 1)
    assert not host.canAFBInterruptGather()
    assert not host.AFBDiceReady()


def test_glue_dispenser_is_not_due_while_its_gumdrop_slot_is_used_up():
    host = makeMacro(glue_dispenser_use_gumdrop_slot=True, goo_slot=2, hotbar2_daily_limit=1)
    assert host.hasRespawned("glue_dispenser", 10, timing=0)
    hotbar_limit.take(host.setdat, 2)
    assert not host.hasRespawned("glue_dispenser", 10, timing=0)
    assert host.hasRespawned("wreath", 10, timing=0)


def sproutGather(monkeypatch, messages, sent=True):
    """A Sprouts gather with one Magic Bean use left today. messages is what the game says after a press."""
    host = _gatherHost(monkeypatch, [])
    host.stumpTapDue.return_value = False
    host.stingerHuntDue.return_value = False
    host.setdat.update(hotbar1_daily_limit=1, sprouts_magic_bean_slot=1)
    host.sproutBeansUsed = 0
    host.getBackpack.return_value = 0
    host.canUseSproutBeanSlot = lambda slot: True
    host._sproutBeanLimit = host._sproutGatherBeanLimit = lambda: 10
    host._sproutFinalLootSeconds = lambda: 0
    host.sproutReplantFallbackSeconds = lambda rarity: 0
    host.blueSproutMessageInfo = lambda: messages
    host.isSproutCompletionMessage = lambda text: False
    host.blueTextImageSearch = lambda name: False
    host.markSproutBeanUsed = lambda: setattr(host, "sproutBeansUsed", host.sproutBeansUsed + 1)
    host.unmarkSproutBeanUsed = lambda: setattr(host, "sproutBeansUsed", host.sproutBeansUsed - 1)
    host.keyboard.press = lambda key, *args: None if key != "1" or sent else False
    monkeypatch.setattr(gather, "time", types.SimpleNamespace(time=time.time, monotonic=time.monotonic, sleep=lambda secs: None))
    cycles = []

    def run_cycle(*args, **kwargs):
        cycles.append(1)
        assert len(cycles) < 5, "the gather kept retrying a used up Magic Bean slot"
        return "e_lol"

    monkeypatch.setattr(gather.GatherSession, "run_cycle", run_cycle)
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True, "plant_sprout": True, "sprout_magic_bean_slot": 1},
                              stopWhen=lambda: not sent and bool(cycles))
    return host


def test_a_used_up_bean_slot_ends_the_sprout_gather_after_final_loot(monkeypatch):
    host = sproutGather(monkeypatch, None)
    assert host.reset.called
    assert host.sproutBeansUsed == 1


def test_a_bean_the_game_refused_still_used_its_daily_press(monkeypatch):
    host = sproutGather(monkeypatch, {"text": "there is already a sprout in this field", "rarity": None})
    assert host.sproutBeansUsed == 0
    assert not hotbar_limit.available(host.setdat, 1)


def test_a_bean_key_that_was_not_sent_counts_no_bean(monkeypatch):
    host = sproutGather(monkeypatch, None, sent=False)
    assert host.sproutBeansUsed == 0
    assert hotbar_limit.available(host.setdat, 1)


@pytest.mark.parametrize("used, left", [(False, True), (True, False)], ids=["before-use", "after-use"])
def test_an_interrupted_inventory_search_keeps_only_a_use_that_was_made(clock, pressed, used, left):
    host = timedItemHost(clock)

    def interrupted(item):
        host.inventoryItemUsed = used
        raise InterruptRequested("skip")

    host.useItemInInventory = interrupted
    with pytest.raises(InterruptRequested):
        host.useInventoryTimers()
    assert hotbar_limit.available(host.setdat, 1) is left


def test_sprouts_never_press_the_sprinkler_when_the_bean_slot_conflicts(monkeypatch):
    from modules.macro import sprouts
    host = sprouts.SproutMixin()
    host.setdat = dict(sprouts_enable=True, sprinkler_slot=1, sprouts_magic_bean_slot=1, sprouts_field="clover")
    host.sproutBeansUsed = 0
    host.location = "clover"
    host.logger = types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
    slots = []
    host.gather = lambda field, options: slots.append(options["sprout_magic_bean_slot"])
    host.findHotbarSlot = lambda item: 4
    assert host.collectSprouts()
    assert slots == [4]
    host.findHotbarSlot = lambda item: None
    assert not host.collectSprouts()
    assert slots == [4]


def test_bean_detection_requires_a_unique_hotbar_icon(monkeypatch):
    import cv2
    import numpy as np
    from modules.macro import inventory

    host = inventory.InventoryMixin()
    host.robloxWindow = types.SimpleNamespace(mx=0, my=0, mw=1920, mh=1080)
    bar = np.full((100, 525, 4), 200, np.uint8)
    monkeypatch.setattr(inventory, "mssScreenshotNP", lambda *args: bar)
    assert host.findHotbarSlot("magic bean") is None
    icon = cv2.resize(cv2.imread("./images/memorymatch/normal/magic bean.webp", -1), (40, 40))
    bar[12:52, 239:279] = icon
    assert host.findHotbarSlot("magic bean") == 4
    bar[12:52, 89:129] = icon
    assert host.findHotbarSlot("magic bean") is None


@pytest.mark.parametrize("cancelled, failure", [(True, "search_cancelled"), (False, "missing_inventory")])
def test_a_planter_is_only_missing_when_the_search_could_look_for_it(monkeypatch, cancelled, failure):
    host = PlanterMixin.__new__(PlanterMixin)
    host.setdat = {}
    messages = []
    host.logger = types.SimpleNamespace(webhook=lambda title, desc, *args, **kwargs: messages.append((desc, kwargs.get("ping_category"))))
    host.hourlyReport = types.SimpleNamespace(addHourlyStat=lambda *args: None)
    host.blueTextScreen = lambda: None
    host.inventorySearchAvailable = lambda: True
    host.goToPlanter = lambda planter, field, method, *args: method == "place"
    host.toggleInventory = lambda mode: None
    host.isBesideEImage = host.isBesideE = lambda *args, **kwargs: False
    host.inventorySearchCancelled, host.inventoryHasNoMatch = cancelled, False
    searches = []
    host.findItemInInventory = host._findItemInInventoryByText = lambda *args, **kwargs: searches.append(1)
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    monkeypatch.setattr(planters.time, "sleep", lambda seconds: None)
    assert host.placePlanter("Paper", "sunflower", False) is False
    assert host.lastPlanterPlacementFailure == failure
    assert len(searches) % 2 == 0 or cancelled
    retries = [(desc, ping) for desc, ping in messages if desc.endswith(("in inventory, retrying", "Paper, retrying"))]
    assert retries
    for desc, ping in retries:
        assert ("Roblox was not in front" in desc) is cancelled
        assert (ping is None) is cancelled
