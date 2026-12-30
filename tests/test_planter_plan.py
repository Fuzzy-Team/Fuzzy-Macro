import json
import datetime
import threading
import time
from types import SimpleNamespace

import pytest

from modules.macro import planter_bonus_loot, planter_plan
from modules.misc import settingsManager
from modules.misc.formatting import formatHMS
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


@pytest.mark.parametrize("text", ["20.30", "8.30, 20.30", "8, 20", "8.30"])
def test_set_times_are_saved_as_typed(tmp_path, text):
    store = MacroProfileStore(
        str(tmp_path), settingsManager.getDefaultProfileSettings(),
        settingsManager.getDefaultGeneralSettings(), settingsManager.loadDefaultFields(),
        field_normalizer=settingsManager.normalizeFieldSettings)
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "settings.txt").write_text("planters_mode=1\n")
    store.initialize("p")
    store.apply_change("p", "profile", "planter_slot1_times", text)
    assert store.load_settings("p")["settings"]["planter_slot1_times"] == text
    path = str(tmp_path / "p" / "settings.txt")
    assert settingsManager.readSettingsFile(path, settingsManager.getDefaultProfileSettings())["planter_slot1_times"] == text


def test_times_of_day(clock):
    assert planter_plan.readTimes("20:30, 8:00, 8:00, 25:00, 9:75, noon")[0] == [(8, 0), (20, 30)]
    setdat = {"planter_slot1_schedule": "clock", "planter_slot1_times": "9:15, 12:00"}
    # 9:15 is under the minimum grow time away, so the planter waits for noon
    assert planter_plan.scheduledHarvest(setdat, 0) == clock.now + 3 * HOUR
    clock.held = HOUR
    assert planter_plan.scheduledHarvest(setdat, 0) == clock.now + 2 * HOUR
    assert planter_plan.scheduledHarvest({"planter_slot1_schedule": "clock"}, 0) is None


def test_a_negative_number_is_not_a_time():
    assert planter_plan.readTimes("-1:00, -12:30")[0] == []
    assert planter_plan.readTimes("8:00-20:00")[0] == [(8, 0), (20, 0)]


def test_a_time_the_clock_change_skips_does_not_jump_the_queue(monkeypatch):
    # 2:30 doesn't exist on the night the clocks go forward, so it comes out as 3:30
    made = {(2, 30): 3.5 * HOUR, (3, 0): 3 * HOUR}
    monkeypatch.setattr(planter_plan, "time", SimpleNamespace(
        mktime=lambda parts: made[parts[3:5]] + (parts[2] - 1) * 24 * HOUR))
    monkeypatch.setattr(planter_plan.datetime, "datetime", SimpleNamespace(
        fromtimestamp=lambda when: SimpleNamespace(date=lambda: datetime.date(2027, 3, 1))))
    assert planter_plan.nextClockTime([(2, 30), (3, 0)], 0) == 3 * HOUR


def test_an_early_harvest_keeps_the_scheduled_time(clock):
    setdat = {"planter_slot2_schedule": "timer", "planter_slot2_hours": 3, "planter_schedule_restart": False}
    start = clock.now
    assert planter_plan.scheduledHarvest(setdat, 1) == start + 3 * HOUR
    clock.now = start + HOUR
    assert planter_plan.scheduledHarvest(setdat, 1) == start + 3 * HOUR


@pytest.mark.parametrize("restart, expected", [(True, 7), (False, 6)])
def test_timer_after_a_late_harvest(clock, restart, expected):
    setdat = {"planter_slot2_schedule": "timer", "planter_slot2_hours": 3, "planter_schedule_restart": restart}
    start = clock.now
    assert planter_plan.scheduledHarvest(setdat, 1) == start + 3 * HOUR
    clock.now = start + 4 * HOUR
    assert planter_plan.scheduledHarvest(setdat, 1) == start + expected * HOUR


@pytest.mark.parametrize("mode", [1, 2])
def test_a_set_time_stays_put_when_time_is_held(clock, mode):
    setdat = {"planters_mode": mode, "planter_slot1_schedule": "clock", "planter_slot1_times": "12:00",
              "planter_slot2_schedule": "timer", "planter_slot2_hours": 3}
    noon = clock.now + 3 * HOUR
    due = [planter_plan.scheduledHarvest(setdat, 0), planter_plan.scheduledHarvest(setdat, 1), 0]

    def save():
        if mode == 1:
            settingsManager.saveUserLiteral("manualplanters.txt", {
                "planters": ["candy", "paper", ""], "fields": ["sunflower", "dandelion", ""],
                "harvestTimes": list(due), "nectarEst": [1, 1, 0]})
        else:
            settingsManager.saveUserJson("auto_planters.json", {"planters": [
                {"planter": name, "field": "sunflower", "harvest_time": when}
                for name, when in zip(["candy", "paper", ""], due)]})

    def saved():
        if mode == 1:
            return settingsManager.loadUserLiteral("manualplanters.txt")["harvestTimes"]
        return [slot["harvest_time"] for slot in settingsManager.loadUserJson("auto_planters.json")["planters"]]

    save()
    clock.now += 8 * HOUR
    clock.held = 8 * HOUR
    # the forecast is right before the file is put back
    assert [row[2] for row in planter_plan.placedPlanters(setdat)] == [noon - 8 * HOUR, due[1]]
    for _ in range(2):
        planter_plan.keepSetTimes(setdat)
        # noon has passed, so it is due now; the timer slot stays held
        assert saved() == [noon - 8 * HOUR, due[1], 0]
        assert saved()[0] < clock.now - clock.held
    save()  # a copy from before the stop, saved over it
    planter_plan.keepSetTimes(setdat)
    assert saved()[0] == noon - 8 * HOUR

    # collected, then placed on another schedule: the old time of day is forgotten
    setdat["planter_slot1_schedule"] = "default"
    assert planter_plan.scheduledHarvest(setdat, 0) is None
    due[0] = 1234.0
    save()
    planter_plan.keepSetTimes(setdat)
    assert saved()[0] == 1234.0


@pytest.mark.parametrize("harvest, held, resumed, bonus, placed, saved_gain, expected", [
    ("12:00", 2, 2, False, True, 12.5, 4.2),  # one of three hours left to grow
    ("12:00", 4, 4.5, False, True, 12.5, 2.1),  # already due, half an hour of actual growth
    ("12:00", 4, 7.5, False, True, 12.5, 14.6),  # overdue, past the planned three hours
    ("12:00", 4, 8, False, True, 12.5, 16.7),  # overdue, at full growth
    ("12:00", 4, 9, False, True, 12.5, 16.7),  # overdue, cap growth at four hours
    ("12:00", 4, 4, False, True, 12.5, 0),  # no growth after leaving immediately
    ("18:00", 2, 2, False, True, 16.7, 16.7),  # still has time to grow fully
    ("12:00", 2, 2, True, True, 12.5, 12.5),  # bonus planters ignore the set time
    ("12:00", 2, 2, False, False, 12.5, 12.5),  # older rows lack a placement time
    ("12:00", 0, 1, False, True, 12.5, 12.5),  # no held time since this placement
])
def test_fixed_time_auto_planter_forecast_accounts_for_held_growth(
        clock, harvest, held, resumed, bonus, placed, saved_gain, expected):
    setdat = {"planters_mode": 2, "planter_slot1_schedule": "clock", "planter_slot1_times": harvest}
    start = clock.now
    due = planter_plan.scheduledHarvest(setdat, 0)
    slot = {
        "planter": "candy", "field": "cactus", "scheduled": True, "bonus": bonus,
        "placed_time": start if placed else 0, "harvest_time": due,
        "natural_grow_duration": 4 * HOUR, "grow_duration": due - start,
        "nectar_est_percent": saved_gain,
    }
    settingsManager.saveUserJson("auto_planters.json", {"planters": [slot]})
    clock.now += resumed * HOUR
    clock.held = held * HOUR

    # The GUI can ask before the macro restores the deadline on disk, or afterward.
    for restore in (False, True):
        if restore:
            planter_plan.keepSetTimes(setdat)
        _, _, forecast_due, gain = planter_plan.placedPlanters(setdat, projectGrowth=True)[0]
        assert forecast_due == due - (clock.held if not bonus else 0)
        assert gain == expected
        assert planter_plan.placedPlanters(setdat)[0][3] == saved_gain


def test_an_interval_forecast_keeps_its_estimate_when_time_is_held(clock):
    setdat = {"planters_mode": 2, "planter_slot1_schedule": "timer", "planter_slot1_hours": 3}
    start = clock.now
    due = planter_plan.scheduledHarvest(setdat, 0)
    settingsManager.saveUserJson("auto_planters.json", {"planters": [{
        "planter": "candy", "field": "cactus", "scheduled": True, "placed_time": start,
        "harvest_time": due, "grow_duration": 3 * HOUR, "natural_grow_duration": 4 * HOUR,
        "nectar_est_percent": 12.5,
    }]})
    clock.now += 2 * HOUR
    clock.held = 2 * HOUR
    assert planter_plan.placedPlanters(setdat, projectGrowth=True) == [("candy", "cactus", due, 12.5)]


@pytest.mark.parametrize("text, expected", [
    ("8:00 PM", [(20, 0)]),
    ("8:30pm, 9 am", [(9, 0), (20, 30)]),
    ("12:00 AM, 12pm", [(0, 0), (12, 0)]),
    ("8 p.m.", [(20, 0)]),
    ("8  pm", [(20, 0)]),
    ("20.30.", [(20, 30)]),
    ("8pm-10pm", [(20, 0), (22, 0)]),
    ("13pm, 0am, 8, 1.5, 8 amber", []),
    ("8:00pm10:00pm", [(20, 0), (22, 0)]),
    ("1:00pm2:00pm", [(13, 0), (14, 0)]),
    ("8:00 - 20:00 and 9 P.M.", [(8, 0), (20, 0), (21, 0)]),
    ("9:00 p m, 10 p. m.", [(21, 0), (22, 0)]),
])
def test_times_of_day_with_am_and_pm(text, expected):
    assert planter_plan.readTimes(text)[0] == expected


@pytest.mark.parametrize("text, unread", [
    ("8, 13pm, 24:00, 8p, noon", ["8", "13pm", "24:00", "8p", "noon"]),
    ("8:00pmx", ["8:00pmx"]),
    ("-1:00", ["-1:00"]),
    ("8:00, 20:30", []),
    ("", []),
])
def test_times_that_cannot_be_read_are_listed(text, unread):
    assert planter_plan.readTimes(text)[1] == unread


def test_the_nectar_threshold_stays_a_percentage():
    assert planter_plan.nectarThreshold({"planter_rule_nectar": 500}) == 100
    assert planter_plan.nectarThreshold({"planter_rule_nectar": -5}) == 0


def test_a_bonus_planter_has_no_set_time(clock):
    setdat = {"planters_mode": 2, "planter_slot1_schedule": "clock", "planter_slot1_times": "12:00"}
    noon = planter_plan.scheduledHarvest(setdat, 0)
    clock.held = HOUR
    assert planter_plan.dueTimes(setdat, [("candy", noon, False)]) == [noon - HOUR]
    assert planter_plan.dueTimes(setdat, [("candy", 1234.0, True)]) == [1234.0]
    assert planter_plan.dueTimes(setdat, [("", 0, False)]) == [0]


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


def test_a_pair_that_gives_two_drops_takes_its_best_rank_once(tmp_path, monkeypatch):
    loot = planter_bonus_loot
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    setdat = {"planter_bonus_loot": True, "planter_monthly_waxes": True}
    for field in ("stump", "clover", "spider", "cactus"):
        setdat[f"auto_field_{field}"] = True
    listed = []
    order = loot.orderPicks
    monkeypatch.setattr(loot, "orderPicks",
                        lambda setdat, rows, *args: (listed.extend(row[:2] for row in rows), order(setdat, rows, *args))[1])
    # red clay in clover gives caustic wax and starts the stinger chain
    setdat["planter_drop_order"] = ["caustic_wax", "glue", "stingers"]
    picks = loot.choosePicks(setdat, ["candy", "red_clay"], ["mountain top", "cactus"], 3, {}, lambda field: 0)[0]
    assert picks[:2] == [("red_clay", "clover"), ("candy", "stump")]
    assert len(listed) == len(set(listed))


def test_every_rankable_drop_names_a_real_cooldown():
    loot = planter_bonus_loot
    known = {row[2] for row in loot.WAXES + loot.SINGLES + loot.SEQUENCES + loot.REPEATS}
    for _, keys in loot.DROPS.values():
        assert keys and set(keys) <= known


def test_days_left_keep_a_drop_from_being_planted(tmp_path, monkeypatch):
    loot = planter_bonus_loot
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    now = time.time()
    monkeypatch.setattr(loot, "time", SimpleNamespace(time=lambda: now))
    setdat = {"planter_bonus_loot": True, "planter_monthly_waxes": True, "auto_field_stump": True}

    def picks():
        return set(loot.choosePicks(setdat, ["petal", "candy"], ["strawberry"], 9, {}, lambda field: 0)[0])

    wax, glue = ("petal", "dandelion"), ("candy", "stump")
    assert picks() >= {wax}
    loot.saveState({"candy_glue_counter": 1})
    assert glue in picks()
    loot.setDropCooldowns({"petal_caustic": 12.5, "candy_glue_datetime": 3})
    assert not picks() & {wax, glue}
    left = {row["id"]: row["left"] for row in loot.dropCooldowns() if row["left"]}
    assert left == {"petal_caustic": 12.5, "candy_glue_datetime": 3}

    now += 12.5 * 86400
    assert picks() >= {wax}
    loot.setDropCooldowns({"petal_caustic": 12.5})
    loot.setDropCooldowns({"petal_caustic": 0})
    assert wax in picks()


@pytest.mark.parametrize("days", [-1, 31.5, float("nan")])
def test_days_left_outside_the_cooldown_save_nothing(tmp_path, monkeypatch, days):
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    with pytest.raises(ValueError):
        planter_bonus_loot.setDropCooldowns({"petal_swirl": 5, "petal_caustic": days})
    assert not any(row["left"] for row in planter_bonus_loot.dropCooldowns())


def test_a_harvest_and_an_edit_at_the_same_time_are_both_kept(tmp_path, monkeypatch):
    loot = planter_bonus_loot
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    save, harvests = loot.saveState, []

    def saveDuringHarvest(state):
        """A planter is harvested after the edit read the file and before it saves."""
        if not harvests:
            harvests.append(threading.Thread(target=loot.trackHarvest, args=("candy", "stump", True)))
            harvests[0].start()
            harvests[0].join(0.5)
        save(state)

    monkeypatch.setattr(loot, "saveState", saveDuringHarvest)
    loot.setDropCooldowns({"petal_caustic": 12.5})
    harvests[0].join(10)
    state = loot.loadState()
    assert state["petal_caustic"] > time.time()
    assert state["candy_glue_counter"] == 1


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


def test_a_shorter_interval_applies_after_an_early_harvest(clock):
    setdat = {"planter_slot1_schedule": "timer", "planter_slot1_hours": 4, "planter_schedule_restart": False}
    first = planter_plan.scheduledHarvest(setdat, 0)
    clock.now += HOUR
    # collected early, and the interval unchanged keeps the same harvest
    assert planter_plan.scheduledHarvest(setdat, 0) == first
    assert planter_plan.scheduledHarvest({**setdat, "planter_slot1_hours": 1}, 0) == clock.now + HOUR


def test_a_set_time_is_chosen_from_when_the_planter_was_placed(clock):
    setdat = {"planter_slot1_schedule": "clock", "planter_slot1_times": "9:15, 12:00"}
    # placed early enough for 9:15 to count, though the schedule is read later
    early = planter_plan.scheduledHarvest(setdat, 0, clock.now - HOUR)
    assert early == clock.now + 0.25 * HOUR


def test_a_schedule_that_cannot_be_read_is_not_saved_over(clock, monkeypatch):
    saved = []

    def unreadable(_name):
        raise OSError("busy")

    monkeypatch.setattr(planter_plan.settingsManager, "loadUserJson", unreadable)
    monkeypatch.setattr(planter_plan.settingsManager, "saveUserJson", lambda *args: saved.append(args))
    setdat = {"planter_slot1_schedule": "timer", "planter_slot1_hours": 1}
    assert planter_plan.scheduledHarvest(setdat, 0) == clock.now + HOUR
    assert not saved


def test_importing_planter_settings_keeps_set_times_as_typed(monkeypatch):
    saved = {}
    monkeypatch.setattr(settingsManager, "saveDictProfileSettings", saved.update)
    settingsManager.importPlanterSettings(json.dumps({
        "planter_slot1_times": "20.30", "planter_slot2_times": "8.30, 20.30", "planter_slot1_hours": "4",
    }))
    assert saved == {"planter_slot1_times": "20.30", "planter_slot2_times": "8.30, 20.30", "planter_slot1_hours": 4}


def test_a_wait_over_a_day_is_not_wrapped():
    assert formatHMS(87300) == "24:15:00"
    assert formatHMS(86400) == "24:00:00"


def test_a_half_hour_rhythm_is_not_skipped_by_replanting(clock):
    setdat = {"planter_slot1_schedule": "timer", "planter_slot1_hours": 0.5, "planter_schedule_restart": False}
    first = planter_plan.scheduledHarvest(setdat, 0)
    clock.now = first + 30
    assert planter_plan.scheduledHarvest(setdat, 0) == first + 1800
