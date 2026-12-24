import time
from types import SimpleNamespace

import pytest

from modules.macro import planter_bonus_loot, planter_plan
from modules.misc import settingsManager
from modules.misc.macro_profile import MacroProfileStore
from modules.misc.settings_defaults import DEFAULT_PROFILE_SETTINGS

HOUR = 3600


@pytest.fixture
def clock(tmp_path, monkeypatch):
    '''A temporary user folder, a settable wall clock and no held time'''
    state = SimpleNamespace(now=time.mktime((2026, 6, 10, 9, 0, 0, 0, 0, -1)), held=0.0)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(planter_plan, "heldSeconds", lambda: state.held)
    monkeypatch.setattr(planter_plan, "time", SimpleNamespace(time=lambda: state.now, mktime=time.mktime))
    return state


def test_nothing_set_leaves_planters_alone(clock):
    for slot in range(3):
        assert planter_plan.rule(DEFAULT_PROFILE_SETTINGS, slot) == "always"
        assert not planter_plan.isScheduled(DEFAULT_PROFILE_SETTINGS, slot)
        assert planter_plan.scheduledHarvest(DEFAULT_PROFILE_SETTINGS, slot) is None
    assert planter_bonus_loot.dropRanking(DEFAULT_PROFILE_SETTINGS) == []


def test_older_profile_gets_the_new_defaults(tmp_path):
    profiles = tmp_path / "profiles"
    store = MacroProfileStore(
        str(profiles), settingsManager.getDefaultProfileSettings(),
        settingsManager.getDefaultGeneralSettings(), settingsManager.loadDefaultFields(),
        field_normalizer=settingsManager.normalizeFieldSettings)
    profile = profiles / "old"
    profile.mkdir(parents=True)
    (profile / "settings.txt").write_text("planters_mode=1\n")
    store.initialize("old")
    loaded = store.load_settings("old")["settings"]
    assert loaded["planters_mode"] == 1
    assert loaded["planter_slot1_rule"] == "always"
    assert loaded["planter_slot3_schedule"] == "default"
    assert loaded["planter_drop_order"] == []


def test_times_of_day(clock):
    assert planter_plan.clockTimes("20:30, 8:00, 8:00, 25:00, 9:75, noon") == [(8, 0), (20, 30)]
    setdat = {"planter_slot1_schedule": "clock", "planter_slot1_times": "9:15, 12:00"}
    # 9:15 is under the minimum grow time away, so the planter waits for noon
    assert planter_plan.scheduledHarvest(setdat, 0) == clock.now + 3 * HOUR
    clock.held = HOUR
    assert planter_plan.scheduledHarvest(setdat, 0) == clock.now + 2 * HOUR
    assert planter_plan.scheduledHarvest({"planter_slot1_schedule": "clock"}, 0) is None


@pytest.mark.parametrize("restart, expected", [(True, 7), (False, 6)])
def test_timer_after_a_late_harvest(clock, restart, expected):
    setdat = {"planter_slot2_schedule": "timer", "planter_slot2_hours": 3, "planter_schedule_restart": restart}
    start = clock.now
    assert planter_plan.scheduledHarvest(setdat, 1) == start + 3 * HOUR
    clock.now = start + 4 * HOUR
    assert planter_plan.scheduledHarvest(setdat, 1) == start + expected * HOUR


def test_forecast_drains_and_adds_nectar(clock):
    reading = {"time": clock.now - 24 * HOUR / 10, "values": dict.fromkeys(planter_plan.nectarNames, 50.0)}
    field, nectar = next(iter(planter_plan.FIELD_NECTAR.items()))
    current, steps = planter_plan.forecast(
        reading, [("paper", field, 24 * HOUR / 5, 30.0), ("paper", field, -60, 90.0)], clock.now)
    assert current[nectar] == pytest.approx(40)
    assert [step["seconds"] for step in steps] == [0, 24 * HOUR / 5]
    assert steps[0]["nectar"][nectar] == 100
    assert steps[1]["nectar"][nectar] == 100  # 80 left, plus 30, capped


def test_nectar_reading_round_trip(clock):
    assert planter_plan.loadNectarReading() is None
    values = dict.fromkeys(planter_plan.nectarNames, 12.5)
    planter_plan.saveNectarReading(values)
    assert planter_plan.loadNectarReading() == {"time": clock.now, "values": values}


def test_ranked_drops_limit_and_order_the_bonus_picks(tmp_path, monkeypatch):
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    setdat = {"planter_bonus_loot": True}
    for field in ("stump", "clover", "spider", "cactus"):
        setdat[f"auto_field_{field}"] = True

    def picks(order):
        setdat["planter_drop_order"] = order
        return planter_bonus_loot.choosePicks(setdat, ["candy", "red_clay"], [], 3, {}, lambda field: 0)[0]

    glue, stingers = ("candy", "stump"), ("red_clay", "clover")
    assert picks(["stingers", "glue"]) == [stingers, glue]
    assert picks(["glue", "stingers"]) == [glue, stingers]
    assert picks(["glue"]) == [glue]


def test_every_rankable_drop_names_a_real_cooldown():
    loot = planter_bonus_loot
    known = {row[2] for row in loot.WAXES + loot.SINGLES + loot.SEQUENCES + loot.REPEATS}
    for _, keys in loot.DROPS.values():
        assert keys and set(keys) <= known


def test_nectar_read_looks_again_for_a_missed_icon(monkeypatch):
    from modules.reports import buffs

    # the detector's own order, which isn't the order of nectarNames
    levels = {"comforting": 40, "invigorating": 10, "motivating": 55, "refreshing": 20, "satisfying": 60}
    misses = {"motivating": 1}

    class Detector:
        nectars = dict.fromkeys(levels)
        getNectars = buffs.BuffDetector.getNectars

        def screenshotBuffArea(self):
            return None

        def getNectar(self, name, screen=None):
            if misses.get(name):
                misses[name] -= 1
                return 0
            return levels[name]

    monkeypatch.setattr(buffs, "time", SimpleNamespace(sleep=lambda seconds: None))
    assert planter_plan.readNectar(Detector()) == levels
