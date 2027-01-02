'''Runs the real auto planter pass over simulated hours, with a fake game'''
import ast
import datetime
import json
import time as real_time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

import modules.macro_loop as macro_loop
from modules.macro import planter_bonus_loot, planter_plan
from modules.misc import planter_clock, settingsManager
from modules.quest_planning import make_quest_objectives
from test_macro_loop_skip import _make_stub_macro, _StopAfterPasses

HOUR = 3600
STEP = 10 * 60


def _clock(now):
    '''The time module, but the time is the simulated one'''
    fake = SimpleNamespace(**{name: getattr(real_time, name) for name in dir(real_time) if not name.startswith("_")})
    fake.time = lambda: now[0]
    fake.sleep = lambda _seconds: None
    return fake


@pytest.mark.parametrize("schedule", ["default", "clock"])
def test_a_bonus_planter_in_a_set_time_slot_grows_in_full(monkeypatch, tmp_path, schedule):
    now = [real_time.mktime((2026, 6, 10, 9, 0, 0, 0, 0, -1))]
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 2,
        "auto_max_planters": 1, "auto_planter_candy": True, "auto_planter_paper": True,
        "auto_field_stump": True, "auto_field_sunflower": True, "auto_field_dandelion": True,
        # the first planter goes in another field, so the bonus one isn't slowed by a used field
        "auto_priority_0_nectar": "satisfying", "auto_priority_0_min": 90,
        "auto_priority_2_nectar": "motivating",
        "auto_planters_collect_auto": False, "auto_planters_collect_full": True,
        "planter_slot1_schedule": schedule, "planter_slot1_times": "12:00",
        "planter_bonus_loot": False, "planter_drops_after_nectar": False,
    }
    placed, harvested = [], []
    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            now[0] += STEP
        # once the normal planter is in, a bonus drop comes off cooldown
        if placed:
            game.macro.setdat["planter_bonus_loot"] = True
        if passes[0] > 12 * HOUR / STEP:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module
    fake = macro_module.macro
    game = SimpleNamespace(macro=None)

    def start(self):
        game.macro = self
        self.buffDetector = SimpleNamespace(
            nectars=list(planter_plan.nectarNames), screenshotBuffArea=lambda: None,
            getNectar=lambda *_args: 0.0, getNectars=lambda: [0.0] * 5)

    for name, method in {
        "start": start,
        "placePlanter": lambda self, planter, field, *_args: placed.append((now[0], planter, field)) or True,
        "collectPlanter": lambda self, planter, field: harvested.append((now[0], planter, field)) or True,
        "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(fake, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    for module in (macro_loop, planter_clock, planter_plan, planter_bonus_loot):
        monkeypatch.setattr(module, "time", _clock(now))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # on_pass raised it to end the loop after 12 simulated hours

    state = planter_bonus_loot.loadState()
    summary = [(datetime.datetime.fromtimestamp(when).strftime("%H:%M"), planter, field) for when, planter, field in placed]
    assert len(placed) <= 4, summary
    assert len(harvested) >= 2
    assert any(key.startswith("candy_glue") for key in state), (summary, state)


def _run_passes(monkeypatch, tmp_path, settings, count, detector, now=None, **methods):
    '''Run the real macro loop for this many passes, with the buff bar and the given macro methods faked'''
    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > count:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(nectars=list(planter_plan.nectarNames), **detector)

    for name, method in {
        "start": start, "collectPlanter": lambda self, *_args: True, "getTiming": lambda self, name: 0, **methods,
    }.items():
        monkeypatch.setattr(macro_module.macro, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    if now:
        for module in (macro_loop, planter_clock, planter_plan, planter_bonus_loot):
            monkeypatch.setattr(module, "time", _clock(now))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    with pytest.raises(_StopAfterPasses):
        macro_loop._run_macro(status, None, update_gui, run, skip_task)


@pytest.mark.parametrize("due", [False, True], ids=["empty", "harvest-and-replace"])
def test_ready_sprouts_leave_spare_time_for_planters(monkeypatch, tmp_path, due):
    from modules.macro import macro, planters, sprouts

    now = [real_time.time()]
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "task_list": ["planters", "collect_sprouts"], "planters_mode": 1,
        "planter_slot1_rule": "leftover", "cycle1_1_planter": "paper", "cycle1_1_field": "clover",
        "manual_planters_collect_full": False, "manual_planters_collect_every": 1,
    }
    actions = []
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    methods = {name: method for name, method in vars(sprouts.SproutMixin).items() if not name.startswith("__")}

    def run():
        _run_passes(monkeypatch, tmp_path, settings, 1, {"getNectars": lambda: [0.0] * 5}, now=now,
                    timingSnapshot=macro.timingSnapshot, questWantsCollect=lambda self, item: False,
                    placePlanterInCycle=macro.placePlanterInCycle, directPath=lambda self, field: False,
                    sproutBeansUsed=0,
                    findHotbarSlot=lambda self, item: None,
                    placePlanter=lambda self, planter, field, glitter: actions.append(("place", field)) or True,
                    collectPlanter=lambda self, planter, field: actions.append(("harvest", field)) or True,
                    gather=lambda self, field, override: actions.append(("gather", field)), **methods)

    if due:
        run()
        now[0] = settingsManager.loadUserLiteral("manualplanters.txt")["harvestTimes"][0] + 1
        actions.clear()
    settings["sprouts_enable"] = True
    run()
    expected = [("harvest", "clover")] if due else []
    assert actions == expected + [("place", "clover"), ("gather", "sunflower")]
    assert settingsManager.loadUserLiteral("manualplanters.txt")["harvestTimes"][0] == now[0] + HOUR


@pytest.mark.parametrize("wait, level, drops", [(False, 10.0, True), (True, 10.0, False), (True, 60.0, True)],
                         ids=["off", "under-target", "target-met"])
def test_planter_drops_can_wait_for_the_nectar_targets(monkeypatch, tmp_path, wait, level, drops):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "task_list": ["planters"], "task_priority_order": ["planters"], "planters_mode": 2,
        "auto_max_planters": 1, "auto_planter_candy": True, "auto_field_stump": True,
        "auto_priority_0_nectar": "satisfying", "auto_priority_0_min": 50, "auto_priority_2_nectar": "none",
        "auto_upkeep_nectars": 1, "planter_bonus_loot": True, "planter_drops_after_nectar": wait,
    }
    asked = []
    monkeypatch.setattr(planter_plan, "readNectar", lambda _detector: dict.fromkeys(planter_plan.nectarNames, level))
    monkeypatch.setattr(planter_bonus_loot, "choosePicks", lambda *_args: ([("candy", "stump")], []))
    _run_passes(monkeypatch, tmp_path, settings, 1, {},
                placePlanter=lambda self, planter, field, *_args: asked.append((planter, field)) or True)
    assert (("candy", "stump") in asked) is drops


def test_a_short_planter_file_does_not_stop_a_protect_nectar_slot(monkeypatch, tmp_path):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
        "cycle1_2_planter": "paper", "cycle1_2_field": "dandelion", "planter_slot2_rule": "nectar",
    }
    # no harvest times: the planter task pads them in memory, but the file stays short until something changes
    (tmp_path / "manualplanters.txt").write_text("{'planters': ['', '', ''], 'fields': ['', '', '']}")
    placed = []
    _run_passes(monkeypatch, tmp_path, settings, 1, {"getNectars": lambda: [0.0] * 5},
                placePlanterInCycle=lambda self, slot, *_args: placed.append(slot))

    assert 1 in placed


def test_a_slot_schedule_leaves_the_other_auto_slots_alone(monkeypatch, tmp_path):
    now = [real_time.mktime((2026, 6, 10, 9, 0, 0, 0, 0, -1))]
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 2,
        "auto_max_planters": 3, "auto_planter_candy": True, "auto_planter_paper": True, "auto_planter_plastic": True,
        "auto_field_stump": True, "auto_field_sunflower": True, "auto_field_dandelion": True,
        "auto_priority_0_nectar": "motivating", "auto_priority_0_min": 90,
        "auto_priority_1_nectar": "satisfying", "auto_priority_1_min": 90,
        "auto_priority_2_nectar": "comforting", "auto_priority_2_min": 90,
        "auto_planters_collect_auto": False, "auto_planters_collect_full": False,
        "auto_planters_collect_every": 1,
        "planter_slot1_schedule": "timer", "planter_slot1_hours": 0.5,
    }
    reads = []
    load = planter_clock._load
    monkeypatch.setattr(planter_clock, "_load", lambda: reads.append(1) or load())
    _run_passes(monkeypatch, tmp_path, settings, 1,
                {"screenshotBuffArea": lambda: None, "getNectar": lambda *_args: 0.0, "getNectars": lambda: [0.0] * 5},
                now=now, placePlanter=lambda self, *_args: True, directPath=lambda self, *_args: False)

    saved = json.loads((tmp_path / "auto_planters.json").read_text())["planters"]
    assert [planter["harvest_time"] - now[0] for planter in saved] == [HOUR / 2, HOUR, HOUR]
    assert [planter["scheduled"] for planter in saved] == [True, False, False]
    # not once for every option the plan compares
    assert len(reads) < 50


@pytest.mark.parametrize("threshold, places", [(0, False), (70, True)])
def test_a_failed_nectar_reading_never_places_at_threshold_zero(monkeypatch, tmp_path, threshold, places):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
        "cycle1_2_planter": "paper", "cycle1_2_field": "dandelion", "planter_slot2_rule": "nectar",
        "planter_rule_nectar": threshold,
    }
    placed = []

    def getNectars():
        raise OSError("no buff bar")

    _run_passes(monkeypatch, tmp_path, settings, 1, {"getNectars": getNectars},
                placePlanterInCycle=lambda self, slot, *_args: placed.append(slot))

    assert (1 in placed) == places


def test_a_waiting_nectar_slot_does_not_read_the_buff_bar_every_pass(monkeypatch, tmp_path):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
        "cycle1_2_planter": "paper", "cycle1_2_field": "dandelion", "planter_slot2_rule": "nectar",
    }
    reads = []
    _run_passes(monkeypatch, tmp_path, settings, 10,
                {"getNectars": lambda: reads.append(1) or [90.0] * 5},
                placePlanterInCycle=lambda self, *_args: None)

    # one for the slot, one for the forecast after the planters pass
    assert 1 <= len(reads) <= 2


def test_a_protect_nectar_slot_reads_again_after_its_harvest(monkeypatch, tmp_path):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
        "cycle1_2_planter": "paper", "cycle1_2_field": "dandelion", "planter_slot2_rule": "nectar",
    }
    (tmp_path / "manualplanters.txt").write_text(str({
        "cycles": [1, 1, 1], "planters": ["", "paper", ""], "fields": ["", "dandelion", ""],
        "harvestTimes": [0, 1, 0], "gatherFields": ["", "", ""], "nectarEst": [0, 0, 0]}))
    harvested, placed = [], []
    _run_passes(monkeypatch, tmp_path, settings, 1,
                {"getNectars": lambda: [90.0 if harvested else 10.0] * 5},
                placePlanterInCycle=lambda self, slot, *_args: placed.append(slot),
                collectPlanter=lambda self, *_args: harvested.append(1) or True)

    assert harvested and 1 not in placed, placed


def test_a_failed_nectar_reading_is_tried_again(monkeypatch, tmp_path):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
    }
    reads = []

    def getNectars():
        reads.append(1)
        if len(reads) == 1:
            raise OSError("no buff bar")
        return [50.0] * 5

    _run_passes(monkeypatch, tmp_path, settings, 2, {"getNectars": getNectars},
                placePlanterInCycle=lambda self, *_args: None)

    assert len(reads) == 2
    assert planter_plan.loadNectarReading()


@pytest.mark.parametrize("mode", [1, 2])
def test_an_error_while_gathering_in_a_planter_field_is_not_hidden(monkeypatch, tmp_path, mode):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": mode, "auto_max_planters": 0,
    }
    later = real_time.time() + 9 * HOUR
    (tmp_path / "manualplanters.txt").write_text(str({
        "cycles": [1, 1, 1], "planters": ["paper", "", ""], "fields": ["dandelion", "", ""],
        "harvestTimes": [later, 0, 0], "gatherFields": ["dandelion", "", ""], "nectarEst": [0, 0, 0]}))
    (tmp_path / "auto_planters.json").write_text(json.dumps(
        {"gather": True, "planters": [{"planter": "paper", "field": "dandelion", "harvest_time": later}]}))

    def gather(*_args):
        raise OSError("the display is gone")

    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, calls, _webhooks = _make_stub_macro(
        monkeypatch, settings, {"on_pass": on_pass, "gather": gather})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(
            nectars=list(planter_plan.nectarNames), screenshotBuffArea=lambda: None,
            getNectar=lambda *_args: 0.0, getNectars=lambda: [0.0] * 5)

    monkeypatch.setattr(macro_module.macro, "start", start)
    monkeypatch.setattr(macro_module.macro, "getTiming", lambda self, name: 0, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    with pytest.raises(OSError, match="the display is gone"):
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    assert ("gather", "dandelion") in calls


def _manual_settings(*planters):
    """Manual planters with one cycle, where slot i takes planters[i] in its own field."""
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields_enabled": [False], "planters_mode": 1,
    }
    for slot, field in enumerate(("dandelion", "sunflower", "clover"), start=1):
        settings[f"cycle1_{slot}_planter"] = planters[slot - 1]
        settings[f"cycle1_{slot}_field"] = field
    return settings


@pytest.mark.parametrize("file", ["", None])
def test_the_same_planter_is_not_placed_in_two_slots(monkeypatch, tmp_path, file):
    """A planter can only be in one field at a time. The first pass after Clear Planter Timers checked the fields only."""
    if file is not None:
        (tmp_path / "manualplanters.txt").write_text(file)
    placed = []

    def place(self, slot, cycle, nextField):
        placed.append(slot)
        settings = self.setdat
        return settings[f"cycle{cycle}_{slot + 1}_planter"], settings[f"cycle{cycle}_{slot + 1}_field"], 10 ** 12, False

    _run_passes(monkeypatch, tmp_path, _manual_settings("paper", "paper", "tacky"), 3, {}, placePlanterInCycle=place)
    assert placed == [0, 2]


@pytest.mark.parametrize("trip", ["harvest", "place"])
@pytest.mark.parametrize("cleared", [True, False])
def test_planter_timers_cleared_during_a_trip_stay_cleared(monkeypatch, tmp_path, trip, cleared):
    file = tmp_path / "manualplanters.txt"
    due = 0 if trip == "harvest" else 10 ** 12
    out = {"cycles": [1, 1, 1], "planters": ["paper", "tacky", "candy"], "fields": ["dandelion", "sunflower", "clover"],
           "gatherFields": ["", "", ""], "harvestTimes": [due, 10 ** 12, 10 ** 12], "nectarEst": [0, 0, 0]}
    if trip == "place":
        out["planters"][0] = out["fields"][0] = ""
    file.write_text(str(out))
    onDisk = []  # what each trip saved

    def clear():
        if cleared:
            file.write_text("")  # what the button does

    def harvest(self, *_args):
        clear()
        return True

    def place(self, slot, cycle, nextField):
        if trip == "place" and slot == 0:
            clear()
        else:
            onDisk.append(ast.literal_eval(file.read_text())["planters"])
        return out["planters"][slot] or "paper", ("dandelion", "sunflower", "clover")[slot], 10 ** 12, False

    _run_passes(monkeypatch, tmp_path, _manual_settings("paper", "tacky", "candy"), 1, {},
                collectPlanter=harvest, placePlanterInCycle=place)
    onDisk.append(ast.literal_eval(file.read_text())["planters"])
    others = ["", ""] if cleared else ["tacky", "candy"]
    assert onDisk[0] == [("paper" if trip == "place" else ""), *others]


def _run_brown_bear_row(monkeypatch, tmp_path, action, mode, settings, title="brown bear's stockings", passes=3,
                        collects=None, **methods):
    """A few passes with one unfinished Beesmas row as the only quest work."""
    settings = {**settingsManager.getDefaultProfileSettings(), "fields_enabled": [False], "bees": 50,
                "brown_bear_quest": True, "macro_mode": mode, **settings}
    rows = make_quest_objectives("brown bear", title, [action], ["incomplete"], [5])

    def findQuest(self, name, **_kwargs):
        self.questCards[name], self.questObservations[name] = {True: [action]}, rows
        return [action]

    def start(self):
        if collects:  # the stub macro has none of its own
            from modules import macro as macro_module
            monkeypatch.setattr(macro_module, "collectData", dict.fromkeys(collects))
            self.collectCooldowns = collects
        self.manualQuestNotices, self.questItemShort, self.questCollectBackoff = {}, {}, {}
        self.questMenuOpen = False
        self.buffDetector = SimpleNamespace(nectars=list(planter_plan.nectarNames), screenshotBuffArea=lambda: None,
                                            getNectar=lambda *_args: 0.0, getNectars=lambda: [0.0] * 5)

    _run_passes(monkeypatch, tmp_path, settings, passes, {}, **{
        "start": start, "findQuest": findQuest, "getNewQuest": lambda self, *_args: [action],
        "captureQuestScreenshots": lambda self, **_kwargs: [], "pendingQuestRows": lambda self, name: [action],
        "questItemIsShort": lambda self, row: row in self.questItemShort, "questItemsLeft": lambda self, row: 5,
        "pendingQuestObjectives": lambda self, kind: [
            row for row in rows if row["kind"] == kind and row["id"] not in self.questItemShort],
        "questWantsCollect": lambda self, name: False, "directPath": lambda self, *_args: False,
        "noteWork": lambda self, *_args: None, **methods})


@pytest.mark.parametrize("storm, tokens", [(True, True), (True, False), (False, True)],
                         ids=["both-on", "tokens-off", "storm-off"])
def test_a_honey_token_row_summons_the_honey_storm_in_quest_mode(monkeypatch, tmp_path, storm, tokens):
    collected = []
    _run_brown_bear_row(
        monkeypatch, tmp_path, "token_honey", "quest",
        {"task_list": [], "task_priority_order": [], "honeystorm": storm, "honeystorm_collect_tokens": tokens},
        collects={"honeystorm": 1}, hasRespawned=lambda self, *_args: True,
        beesmasSkips=lambda self, _task: False, collect=lambda self, name: collected.append(name),
        fieldSettings={}, questFieldSettings=lambda self: {})
    assert ("honeystorm" in collected) is (storm and tokens)


@pytest.mark.parametrize("mode", ["normal", "quest"])
def test_satisfying_nectar_uses_the_auto_planters(monkeypatch, tmp_path, mode):
    placed = []
    _run_brown_bear_row(monkeypatch, tmp_path, "nectar_satisfying", mode, {
        "task_priority_order": ["planters"], "planters_mode": 2, "auto_max_planters": 1, "auto_planter_paper": True,
    }, placePlanter=lambda self, name, field, *_args: placed.append((name, field)) or True)
    assert placed[0][1] in ("pumpkin", "sunflower", "pineapple")


def test_a_planter_held_by_its_rules_does_not_end_a_quest_cooldown_gather(monkeypatch, tmp_path):
    (tmp_path / "auto_planters.json").write_text(json.dumps({"planters": [
        {"planter": "paper", "field": "clover", "harvest_time": 1, "nectar": "invigorating"}]}))
    profile = {"profile": "p", "settings": {}, "fields": {}}
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: profile)
    ended = []

    def gather(self, _field, _settings, _objective, stopWhen):
        self._loadedProfile = profile
        self.night = False
        ended.append(stopWhen())
        self.night = True
        ended.append(stopWhen())
        self.night = False

    _run_brown_bear_row(monkeypatch, tmp_path, "nectar_satisfying", "quest", {
        "task_priority_order": ["planters"], "planters_mode": 2, "auto_max_planters": 1, "auto_planter_paper": True,
        "cooldown_field": "rose", "task_rules": {"planters": {"when": "night"}},
    }, now=[real_time.time()], gather=gather, timingSnapshot=lambda self: nullcontext(),
        captureQuestScreenshots=lambda self, **_kwargs: self.fieldSettings.update(rose={}) or [])
    assert ended[:2] == [False, True]


@pytest.mark.parametrize("mode", ["normal", "quest"])
@pytest.mark.parametrize("item, crafts", [("field dice", [("field dice", 5)]), ("none", [])])
def test_a_quest_crafts_once_and_only_the_chosen_item(monkeypatch, tmp_path, mode, item, crafts):
    made = []
    _run_brown_bear_row(monkeypatch, tmp_path, "loot_5_field dice", mode, {
        "task_priority_order": ["quest_brown_bear"], "quest_blender_item": item,
    }, blender=lambda self, _data, craft=None: made.append(craft))  # a craft that never starts
    assert made == crafts


@pytest.mark.parametrize("loot, trips", [(True, 1), (False, 0)])
def test_quest_mode_visits_mondo_for_micro_converters(monkeypatch, tmp_path, loot, trips):
    visits = []
    _run_brown_bear_row(monkeypatch, tmp_path, "loot_5_micro-converter", "quest", {
        "task_priority_order": [], "mondo_buff": True, "mondo_buff_loot": loot,
    }, hasMondoRespawned=lambda self: not visits, collectMondoBuff=lambda self: visits.append(1),
        location=property(lambda self: "spawn", lambda self, _value: None))  # at the hive there is no reset to check after
    assert len(visits) == trips


@pytest.mark.parametrize("mode", ["normal", "quest"])
def test_a_giver_without_a_beesmas_quest_is_not_visited_when_only_those_are_done(monkeypatch, tmp_path, mode):
    """Talking with no Beesmas card accepts a normal quest, so Only Beesmas leaves the giver alone."""
    events = []
    monkeypatch.setattr(macro_loop, "canClaimTimedBearQuest", lambda *_args: False)  # its normal quest is on cooldown

    def findQuest(self, name, **_kwargs):
        events.append("read")
        self.questCards[name], self.questObservations[name] = {True: None}, None

    _run_brown_bear_row(monkeypatch, tmp_path, "loot_5_field dice", mode, {"task_priority_order": ["quest_brown_bear"]},
                        findQuest=findQuest, onlyBeesmasQuests=lambda self, _giver: True,
                        getNewQuest=lambda self, *args: events.append(args))
    assert "read" in events and not any(isinstance(event, tuple) for event in events)


@pytest.mark.parametrize("mode", ["normal", "quest"])
def test_a_finished_beesmas_quest_is_still_handed_in_when_only_those_are_done(monkeypatch, tmp_path, mode):
    events = []
    monkeypatch.setattr(macro_loop, "canClaimTimedBearQuest", lambda *_args: False)

    def findQuest(self, name, **_kwargs):
        self.questCards[name] = {True: []}
        self.questObservations[name] = make_quest_objectives(
            name, "brown bear's stockings", ["loot_5_field dice"], ["complete"], [5])
        return []

    def getNewQuest(self, *args):
        events.append(args)
        self.hourlyReport = SimpleNamespace(addHourlyStat=lambda *_a, **_k: None)
        return []

    _run_brown_bear_row(monkeypatch, tmp_path, "loot_5_field dice", mode, {"task_priority_order": ["quest_brown_bear"]},
                        findQuest=findQuest, onlyBeesmasQuests=lambda self, _giver: True,
                        pendingQuestRows=lambda self, name: [], getNewQuest=getNewQuest)
    assert events[0] == ("brown bear", True)


@pytest.mark.parametrize("mode", ["normal", "quest"])
def test_a_missed_beesmas_card_is_read_again_when_only_those_are_done(monkeypatch, tmp_path, mode):
    """A first miss must not lock the giver out: a later completed Beesmas card is still handed in."""
    events, reads = [], []
    stillMissing = [True]
    monkeypatch.setattr(macro_loop, "canClaimTimedBearQuest", lambda *_args: False)

    def findQuest(self, name, **_kwargs):
        reads.append(1)
        if stillMissing[0]:
            self.questCards[name], self.questObservations[name] = {True: None}, None
            # Cover the first handleQuest's screenshot + live read before the card appears
            if len(reads) >= 2:
                stillMissing[0] = False
            return None
        self.questCards[name] = {True: []}
        self.questObservations[name] = make_quest_objectives(
            name, "brown bear's stockings", ["loot_5_field dice"], ["complete"], [5])
        return []

    def getNewQuest(self, *args):
        events.append(args)
        self.hourlyReport = SimpleNamespace(addHourlyStat=lambda *_a, **_k: None)
        return []

    _run_brown_bear_row(monkeypatch, tmp_path, "loot_5_field dice", mode, {"task_priority_order": ["quest_brown_bear"]},
                        findQuest=findQuest, onlyBeesmasQuests=lambda self, _giver: True,
                        pendingQuestRows=lambda self, name: [], getNewQuest=getNewQuest)
    assert len(reads) > 2 and events and events[0] == ("brown bear", True)


@pytest.mark.parametrize("feed", [True, False])
def test_quests_only_feed_bees_when_allowed(monkeypatch, tmp_path, feed):
    fed = []
    _run_brown_bear_row(monkeypatch, tmp_path, "feed_5_treat", "quest", {
        "task_priority_order": [], "quest_feed_bees": feed}, feedBee=lambda self, *args: fed.append(args))
    assert set(fed) == ({("treat", 5)} if feed else set())


@pytest.mark.parametrize("beans", [0, 1])
def test_quest_mode_gathers_while_there_is_no_sprout_to_plant(monkeypatch, tmp_path, beans):
    profile = {"profile": "p", "settings": {}, "fields": {}}
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: profile)
    ran = []
    _run_brown_bear_row(monkeypatch, tmp_path, "collect_sprouts", "quest", {
        "task_priority_order": [], "sprouts_enable": True, "cooldown_field": "rose",
    }, sproutBeansReady=lambda self: beans, collectSprouts=lambda self: ran.append("sprouts"),
        gather=lambda self, *_args: ran.append("gather"),
        captureQuestScreenshots=lambda self, **_kwargs: self.fieldSettings.update(rose={}) or [])
    assert set(ran) == ({"sprouts"} if beans else {"gather"})


def test_two_givers_wanting_sprouts_get_one_trip_a_pass(monkeypatch, tmp_path):
    trips, passes = [], []

    def findQuest(self, name, **_kwargs):
        if name == "brown bear":
            passes.append(1)
        self.questCards[name] = {True: ["collect_sprouts"]}
        self.questObservations[name] = make_quest_objectives(
            name, "brown bear's stockings", ["collect_sprouts"], ["incomplete"], [5])
        return ["collect_sprouts"]

    _run_brown_bear_row(monkeypatch, tmp_path, "collect_sprouts", "quest", {
        "task_priority_order": [], "sprouts_enable": True, "polar_bear_quest": True,
    }, findQuest=findQuest, sproutBeansReady=lambda self: 1, collectSprouts=lambda self: trips.append(len(passes)))
    assert len(trips) == len(set(trips)) > 0


def test_quest_mode_leaves_the_ant_challenge_alone_while_out_of_passes(monkeypatch, tmp_path):
    trips = []

    def antChallenge(self):
        trips.append(1)
        self.questCollectBackoff["ant_challenge"] = real_time.time()

    _run_brown_bear_row(monkeypatch, tmp_path, "kill_10_fireant", "quest", {
        "task_priority_order": [], "ant_challenge": True}, title="rampage", antChallenge=antChallenge)
    assert trips == [1]


def test_a_quest_set_aside_for_an_hour_is_handed_in_after_it(monkeypatch, tmp_path):
    visits = []
    _run_brown_bear_row(monkeypatch, tmp_path, "collect_sprouts", "quest", {"task_priority_order": []},
                        pendingQuestRows=lambda self, _name: [],  # the hour ended after the first read
                        sproutBeansReady=lambda self: 0,
                        hourlyReport=SimpleNamespace(addHourlyStat=lambda *_args: None),
                        getNewQuest=lambda self, _name, submitting: visits.append(submitting) or ["collect_sprouts"],
                        location=property(lambda self: "spawn", lambda self, _value: None))  # idle, so the read is kept
    assert True in visits


@pytest.mark.parametrize("wanted", [True, False])
def test_the_wind_shrine_only_ends_a_quest_cooldown_gather_while_a_row_can_donate(monkeypatch, tmp_path, wanted):
    profile = {"profile": "p", "settings": {}, "fields": {}}
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: profile)
    ended = []

    def gather(self, _field, _settings, _objective, stopWhen):
        self._loadedProfile = profile
        self.collectCooldowns = {"wind_shrine": 1}
        self.questWantsCollect = lambda name: wanted and name == "wind_shrine"
        ended.append(stopWhen())
        self.questWantsCollect = lambda _name: False

    _run_brown_bear_row(monkeypatch, tmp_path, "donate_*", "quest", {
        "task_priority_order": [], "wind_shrine": True, "quest_donate_wind_shrine": True, "cooldown_field": "rose",
    }, now=[real_time.time()], gather=gather, timingSnapshot=lambda self: nullcontext(), beesmasSkips=lambda self, _name: False,
        captureQuestScreenshots=lambda self, **_kwargs: self.fieldSettings.update(rose={}) or [])
    assert set(ended) == {wanted}


@pytest.mark.parametrize("mode, tasks, due", [
    ("quest", ["planters"], True), ("normal", ["planters", "quest_brown_bear"], True), ("normal", ["planters"], False),
])
def test_a_due_hand_in_ends_a_cooldown_gather_only_if_it_can_be_made(monkeypatch, tmp_path, mode, tasks, due):
    profile = {"profile": "p", "settings": {}, "fields": {}}
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: profile)
    ended = []

    def gather(self, _field, _settings, _objective, stopWhen):
        self._loadedProfile = profile
        self.pendingQuestRows = lambda _name: ["collect_sprouts"]
        ended.append(stopWhen())
        self.pendingQuestRows = lambda _name: []
        ended.append(stopWhen())
        self.pendingQuestRows = lambda _name: ["collect_sprouts"]

    _run_brown_bear_row(monkeypatch, tmp_path, "collect_sprouts", mode, {
        "task_list": tasks, "task_priority_order": tasks, "cooldown_field": "rose",
    }, now=[real_time.time()], gather=gather, timingSnapshot=lambda self: nullcontext(), sproutBeansReady=lambda self: 0,
        captureQuestScreenshots=lambda self, **_kwargs: self.fieldSettings.update(rose={}) or [])
    assert ended[:2] == [False, due]
