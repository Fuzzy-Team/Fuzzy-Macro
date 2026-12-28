import datetime
import subprocess
import sys
import types
from pathlib import Path

import pytest

from modules.macro import core, inventory, planters
from modules.macro.planters import PlanterMixin
from modules.misc import hotbar_limit, settingsManager
from test_hotbar import clock, makeMacro, pressed  # noqa: F401 (fixtures)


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
    host.pressHotbarSlot(1)
    assert hotbar_limit.available(host.setdat, 1)


def test_a_dropped_timed_press_is_not_counted(clock, pressed, monkeypatch):
    monkeypatch.setattr(core.keyboard, "pagPress", lambda key: False)
    host = makeMacro(hotbar1_use_when="always", hotbar1_daily_limit=1)
    host.useHotbar()
    assert hotbar_limit.available(host.setdat, 1)


def test_the_keyboard_says_when_a_key_was_not_sent(monkeypatch):
    from modules.controls import keyboard as module
    monkeypatch.setattr(module.virtual_display, "input_allowed", lambda kind: False)
    monkeypatch.setattr(module, "is_paused", lambda: False)
    monkeypatch.setattr(module, "_holdFor", lambda *args, **kwargs: None)
    monkeypatch.setattr(module.keyboard, "keyUp", lambda *args: None)
    assert module.keyboard(16, False, None).press("1") is False


def test_a_planter_comes_from_the_inventory_when_its_slot_was_just_used_up(monkeypatch):
    class Placed(Exception):
        pass

    host = PlanterMixin.__new__(PlanterMixin)
    host.setdat = {"planter_hotbar_paper_slot": 1, "hotbar1_daily_limit": 1}
    host.logger = types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
    host.hourlyReport = types.SimpleNamespace(addHourlyStat=lambda *args: None)
    host.blueTextScreen = lambda: None
    host.goToPlanter = lambda *args: hotbar_limit.take(host.setdat, 1)  # someone else takes it on the way

    def find(name, stop_event=None):
        host.planterCoords = (3, 4)

    def use(x, y):
        raise Placed((x, y))

    host.findPlanterInInventory = find
    host.refindPlanterInInventory = lambda name: None
    host.useItemInInventory = use
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    with pytest.raises(Placed, match="3, 4"):
        host.placePlanter("Paper", "sunflower", False)
