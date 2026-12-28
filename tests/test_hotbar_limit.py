import datetime
import types

import pytest

from modules.macro import core, inventory
from modules.misc import hotbar_limit, settingsManager
from test_hotbar import clock, makeMacro, pressed  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def day(monkeypatch, tmp_path):
    day = types.SimpleNamespace(today=lambda: datetime.date(2026, 1, 1))
    monkeypatch.setattr(hotbar_limit, "date", day)
    monkeypatch.setattr(hotbar_limit.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    # the fixtures above replace saveUserLiteral, which is shared by both modules
    monkeypatch.setattr(hotbar_limit, "_save",
                        lambda uses: (tmp_path / hotbar_limit.FILE).write_text(str({"day": day.today().isoformat(), "uses": uses})))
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
    for _ in range(4):
        host.useHotbar()
        clock.now += 60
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
