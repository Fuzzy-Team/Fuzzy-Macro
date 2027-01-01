'''A setting saved while the macro runs reaches the running loop, through the real loop and the real bot commands'''
import json
import threading
import time
from contextlib import nullcontext
from unittest import mock

import pytest

import modules.macro_loop as macro_loop
from modules.macro import core, planter_plan
from modules import gather_session
from modules.misc import settingsManager
from modules.quest_planning import make_quest_objectives
from test_blender_quantity import craft
from test_discordBot import discord_app, profile  # noqa: F401
from test_macro_loop_skip import _make_stub_macro, _StopAfterPasses


def _live_macro(monkeypatch, tmp_path, during_gather, passes=1, stubs=None, hooks=None):
    '''Run the real loop on the real test profile, reloading settings with the macro's own method'''
    count = [0]

    def on_pass():
        count[0] += 1
        if count[0] > passes:
            raise _StopAfterPasses()

    def gather(macro, field, _skip, clock, calls):
        during_gather(field, calls)
        clock[0] += 600.0
        return True

    run, skip_task, status, update_gui, calls, _webhooks = _make_stub_macro(
        monkeypatch, {}, {"on_pass": on_pass, "gather": gather, **(hooks or {})})
    from modules import macro as macro_module
    monkeypatch.setattr(macro_module, "collectData", {name: None for name in (stubs or {}).get("collectCooldowns", ())})
    fake = macro_module.macro
    real = core.macro

    def start(self):
        self._loadedProfile = settingsManager.loadMacroProfile()
        self.setdat = settingsManager.loadMacroProfile()["settings"]
        self.fieldSettings = settingsManager.loadFields()
        self.tadAltSync = mock.Mock()
        self.hasteCompensation = mock.Mock()
        self._fieldBoosterGlitterLock = threading.Lock()
        self._fieldBoosterGlitterGeneration = 0
        self._reportedProfileProblems = []
        self.collectCooldowns = {**self.collectCooldowns, **(stubs or {}).get("collectCooldowns", {})}

    def placePlanterInCycle(self, slot, *_args):
        calls.append(("placePlanter", slot))

    for name, method in {
        "start": start,
        "checkAndReloadSettings": real.checkAndReloadSettings,
        "applySavedSettings": real.applySavedSettings,
        "reportProfileProblems": lambda self, profile: None,
        "_applySettingsState": lambda self: None,
        "placePlanterInCycle": placePlanterInCycle,
        "fireflyField": lambda self, field: None,
        "questFieldSettings": lambda self: self.fieldSettings,
        "getTiming": lambda self, name: 0,
        **(stubs or {}),
    }.items():
        monkeypatch.setattr(fake, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)
    monkeypatch.setattr(macro_loop.time, "localtime", lambda _now: time.gmtime(12 * 3600), raising=False)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass
    return calls


def _save(**settings):
    from modules.discord_bot import discordBot

    settingsManager.saveDictProfileSettings(settings)
    discordBot.clear_settings_cache()


@pytest.mark.parametrize("before, command, places", [
    (1, "disabletask", False),
    (0, "enabletask", True),
], ids=["off", "on"])
def test_planters_switched_during_a_gather_apply_to_the_next_task(discord_app, monkeypatch, tmp_path, before, command, places):  # noqa: F811
    _save(task_priority_order=["gather_sunflower", "planters"], fields=["sunflower"], fields_enabled=[True],
          planters_mode=before, cycle1_1_planter="paper", cycle1_1_field="clover")

    def during_gather(_field, _calls):
        discord_app.command(command, "planters")

    calls = _live_macro(monkeypatch, tmp_path, during_gather)
    assert any(call[0] == "placePlanter" for call in calls) is places, calls


def _gathered(calls):
    return [call[1] for call in calls if call[0] == "gather"]


THREE = ["sunflower", "clover", "dandelion"]


def _two_gathers(**settings):
    _save(**{"task_priority_order": ["gather_sunflower", "gather_clover"], "fields": ["sunflower", "clover"],
             "fields_enabled": [True, True], "planters_mode": 0, **settings})


def _once(action):
    '''Do something during the first gather only'''
    done = []

    def during_gather(*_args):
        if not done:
            done.append(True)
            action()

    return during_gather


@pytest.mark.parametrize("mode", ["normal", "field"])
def test_a_gather_switched_off_during_another_is_not_run(discord_app, monkeypatch, tmp_path, mode):  # noqa: F811
    _two_gathers(macro_mode=mode, task_priority_order=["gather_" + field for field in THREE], fields=THREE,
                 fields_enabled=[True] * 3)
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: discord_app.command("disabletask", "gather_clover")))
    assert _gathered(calls) == ["sunflower", "dandelion"]


def test_a_gather_switched_on_during_another_runs_in_the_same_pass(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(fields_enabled=[True, False])
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: discord_app.command("enabletask", "gather_clover")))
    assert _gathered(calls) == ["sunflower", "clover"]


def test_a_task_moved_during_a_gather_is_followed_without_repeating_any(discord_app, monkeypatch, tmp_path):  # noqa: F811
    order = ["gather_sunflower", "gather_clover", "gather_dandelion"]
    _two_gathers(task_priority_order=order, fields=["sunflower", "clover", "dandelion"], fields_enabled=[True] * 3)
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: discord_app.command("movetask", "gather_dandelion", 2)))
    assert _gathered(calls) == ["sunflower", "dandelion", "clover"]
    assert settingsManager.loadAllSettings()["task_priority_order"] == [order[0], order[2], order[1]]


@pytest.mark.parametrize("mode", ["normal", "field"])
def test_a_mode_changed_during_a_gather_ends_the_pass(discord_app, monkeypatch, tmp_path, mode):  # noqa: F811
    _two_gathers(macro_mode=mode)
    other = "field" if mode == "normal" else "normal"
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: _save(macro_mode=other)), passes=2)
    # the second pass starts the list again in the new mode
    assert _gathered(calls) == ["sunflower", "sunflower", "clover"]


def test_manual_planters_turned_off_are_not_gathered_for_and_are_remembered(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(task_priority_order=["planters", "gather_sunflower", "gather_dandelion"], fields=["sunflower", "dandelion"],
          fields_enabled=[True, True], planters_mode=1)
    planted = str({"planters": ["paper", "", ""], "fields": ["clover", "", ""], "gatherFields": ["clover", "", ""],
                   "harvestTimes": [10**10, 0, 0], "cycles": [1, 1, 1]})
    (tmp_path / "manualplanters.txt").write_text(planted)
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: discord_app.command("disabletask", "planters")))
    assert _gathered(calls) == ["sunflower", "dandelion"]
    assert (tmp_path / "manualplanters.txt").read_text() == planted


def test_saved_settings_keep_what_the_pass_changed_in_memory(monkeypatch):
    saved = {"wealth_clock": False, "ant_pass_dispenser": False, "movespeed": 30, "cooldown_field": "none"}
    macro = core.macro.__new__(core.macro)
    macro._loadedProfile = {"profile": "a", "settings": dict(saved), "fields": {}}
    macro.setdat = {**saved, "wealth_clock": True, "ant_pass_dispenser": True, "cooldown_field": "rose"}  # a quest turned both on

    def reload():
        now = {**saved, "movespeed": 35, "cooldown_field": "clover"}  # a saved value wins
        macro._loadedProfile = {"profile": "a", "settings": dict(now), "fields": {}}
        macro.setdat = now
        return True

    macro.checkAndReloadSettings = reload
    assert macro.applySavedSettings() == (True, False)
    assert macro.setdat == {"wealth_clock": True, "ant_pass_dispenser": True, "movespeed": 35, "cooldown_field": "clover"}


@pytest.mark.parametrize("setting, value, said", [
    ("use_1080p_virtual_display", "on", "next time the macro is started"),
    ("max_model_fps", "20", "stopped and started"),
    ("bees", "40", None),
])
def test_setting_says_when_a_change_has_to_wait(discord_app, setting, value, said):  # noqa: F811
    reply = discord_app.command("setting", setting, value).send_message.await_args.args[0]
    if said:
        assert said in reply
    else:
        assert "applies" not in reply and "is now" in reply
        assert settingsManager.loadAllSettings()[setting] == int(value)


@pytest.mark.parametrize("change, expected", [
    ({"fields_enabled": [True, True, True]}, ["sunflower", "clover", "dandelion"]),
    ({"task_priority_order": ["gather_sunflower", "gather_dandelion", "gather_clover"], "fields_enabled": [True] * 3},
     ["sunflower", "dandelion", "clover"]),
], ids=["enabled", "moved"])
def test_field_mode_follows_the_list_as_saved_during_a_gather(discord_app, monkeypatch, tmp_path, change, expected):  # noqa: F811
    _two_gathers(macro_mode="field", task_priority_order=["gather_" + field for field in THREE], fields=THREE,
                 fields_enabled=[True, True, False])
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: _save(**change)))
    assert _gathered(calls) == expected


def test_bug_mode_follows_a_mob_switched_on_during_a_kill(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(macro_mode="bug", task_priority_order=["kill_rhino_beetle", "kill_werewolf"], rhino_beetle=True, werewolf=False)

    def killMob(_macro, mob, *_args):
        if mob == "rhino_beetle":
            _save(werewolf=True)
        return True

    calls = _live_macro(monkeypatch, tmp_path, lambda *_args: None, hooks={"killMob": killMob})
    assert "werewolf" in [call[1] for call in calls if call[0] == "killMob"]


def test_mondo_turned_off_during_a_gather_is_not_collected_after_it(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(mondo_buff=True, task_priority_order=["mondo_buff", "gather_sunflower", "gather_clover"])
    up, collected = [], []

    def during_gather(*_args):
        up.append(True)
        discord_app.command("disabletask", "mondo_buff")

    _live_macro(monkeypatch, tmp_path, during_gather, stubs={
        "hasMondoRespawned": lambda self: bool(up), "collectMondoBuff": lambda self: collected.append(True)})
    assert up and not collected


def test_a_mode_change_ends_the_boosted_gather(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(macro_mode="boost", task_priority_order=["collect_blue_booster"], blue_booster=True, boost_seperate=0,
          gather_boosted=True, fields_enabled=[False])
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: _save(macro_mode="field")),
                        hooks={"collect": lambda *_args: "sunflower"})
    assert _gathered(calls) == ["sunflower"]


def _quest_stubs(giver_rows, **extra):
    def findQuest(self, giver, *_args, **_kwargs):
        self.questObservations[giver] = giver_rows
        return [row["action"] for row in giver_rows]

    return {"findQuest": findQuest, "captureQuestScreenshots": lambda self, **_kwargs: None,
            "timingSnapshot": lambda self: nullcontext(),
            "pendingQuestRows": lambda self, giver: [row["action"] for row in giver_rows],
            "questWantsCollect": lambda self, name: False, "questItemIsShort": lambda self, objective: False,
            "questCards": {}, "manualQuestNotices": {}, "skippedBeesmasQuests": set(), "questMenuOpen": False,
            "questCollectBackoff": {}, "pendingQuestObjectives": lambda self, kind: [], "beesmasSkips": lambda self, name: False,
            "backOffFailedQuestCollect": lambda self, name: None, **extra}


@pytest.mark.parametrize("stays_on", [True, False], ids=["kept-on", "turned-off"])
def test_a_quest_giver_turned_off_takes_back_what_it_switched_on(discord_app, monkeypatch, tmp_path, stays_on):  # noqa: F811
    _save(task_priority_order=["gather_sunflower", "kill_rhino_beetle"], fields=["sunflower"], fields_enabled=[True],
          polar_bear_quest=True, rhino_beetle=False, planters_mode=0)
    rows = make_quest_objectives("polar bear", "spooky stew", ["kill_1_rhino_beetle"], ["incomplete"])
    gathering = []

    def killMob(_macro, mob, *_args):
        if gathering:
            gathering.append(mob)
        return True

    def during_gather(*_args):
        if not gathering:
            gathering.append(True)
            _save(polar_bear_quest=stays_on)

    _live_macro(monkeypatch, tmp_path, during_gather, stubs=_quest_stubs(rows), hooks={"killMob": killMob})
    assert ("rhino_beetle" in gathering) is stays_on, gathering


def test_a_mode_change_during_quest_support_work_stops_the_rest_of_it(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(macro_mode="quest", task_priority_order=["quest_polar_bear"], polar_bear_quest=True, planters_mode=0,
          fields_enabled=[False])
    rows = make_quest_objectives("polar bear", "spooky stew", ["collect_wealth_clock", "collect_honey_dispenser"],
                                 ["incomplete", "incomplete"])
    collected = []

    def collect(_macro, name, *_args):
        collected.append(name)
        _save(macro_mode="field")

    stubs = _quest_stubs(rows, collectCooldowns={"wealth_clock": 0, "honey_dispenser": 0})
    _live_macro(monkeypatch, tmp_path, lambda *_args: None, stubs=stubs, hooks={"collect": collect})
    assert collected == ["wealth_clock"]


def test_a_before_gather_task_switched_off_by_the_one_before_it_is_not_run(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(task_priority_order=["collect_honey_dispenser", "collect_wealth_clock", "gather_sunflower"],
          task_rules={"collect_honey_dispenser": {"before_gather": True}, "collect_wealth_clock": {"before_gather": True}},
          honey_dispenser=True, wealth_clock=True, fields=["sunflower"], fields_enabled=[True], planters_mode=0)
    collected = []

    def collect(_macro, name, *_args):
        collected.append(name)
        _save(wealth_clock=False)

    stubs = _quest_stubs([], collectCooldowns={"wealth_clock": 0, "honey_dispenser": 0})
    calls = _live_macro(monkeypatch, tmp_path, lambda *_args: None, stubs=stubs, hooks={"collect": collect})
    assert collected == ["honey_dispenser"] and _gathered(calls) == ["sunflower"]


def test_the_second_entry_of_a_field_moved_during_the_first_runs_once(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(task_priority_order=["gather_pine_tree", "gather_clover"], fields=["pine tree", "pine tree", "clover"],
                 fields_enabled=[True] * 3)
    calls = _live_macro(monkeypatch, tmp_path, _once(
        lambda: _save(task_priority_order=["gather_pine_tree", "gather_clover", "slot:1"])))
    assert _gathered(calls) == ["pine tree", "clover", "pine tree"]


def _auto_planters(monkeypatch, tmp_path, change, **stubs):
    _save(task_priority_order=["planters"], fields=["sunflower"], fields_enabled=[False], planters_mode=2,
          auto_max_planters=3, auto_planter_candy=True, auto_planter_paper=True, auto_planter_plastic=True,
          auto_field_stump=True, auto_field_sunflower=True, auto_field_dandelion=True)
    (tmp_path / "auto_planters.json").write_text(json.dumps(
        {"planters": [settingsManager.emptyAutoPlanterSlot() for _ in range(3)], "gather": True}))
    placed = []
    detector = mock.Mock(nectars=list(planter_plan.nectarNames))
    detector.getNectar.return_value = 0.0
    detector.getNectars.return_value = [0.0] * 5
    calls = _live_macro(monkeypatch, tmp_path, _once(change), stubs={
        "buffDetector": detector, "placePlanter": lambda self, *_args: placed.append(True) or True,
        "collectPlanter": lambda self, *_args: True, "directPath": lambda self, *_args: False,
        "questCollectBackoff": {}, **stubs})
    return placed, calls


def test_auto_planters_turned_off_during_their_gather_place_nothing_more(discord_app, monkeypatch, tmp_path):  # noqa: F811
    placed, calls = _auto_planters(monkeypatch, tmp_path, lambda: discord_app.command("disabletask", "planters"))
    assert len(placed) == 1 and len(_gathered(calls)) == 1, (placed, calls)


@pytest.mark.parametrize("mode", [1, 2])
def test_planters_turned_back_on_keep_manual_or_auto(discord_app, mode):  # noqa: F811
    _save(planters_mode=mode)
    discord_app.command("disabletask", "planters")
    discord_app.command("enabletask", "planters")
    assert settingsManager.loadAllSettings()["planters_mode"] == mode


def test_failures_after_a_change_are_not_forgotten_at_the_next_pass(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(task_priority_order=["ant_challenge", "planters"], ant_challenge=True, planters_mode=1,
          cycle1_1_planter="paper", cycle1_1_field="clover", fields_enabled=[False])
    ants, attempts = [], []

    def antChallenge(self):
        ants.append(True)
        if len(ants) == 1:
            _save(buff_sound_volume=7)  # taken up in the first pass, before the first failure

    _live_macro(monkeypatch, tmp_path, lambda *_args: None, passes=4, stubs={
        "antChallenge": antChallenge, "questCollectBackoff": {},
        "placePlanterInCycle": lambda self, *_args: attempts.append(True) and None})
    assert len(attempts) == 3


def test_switched_off_tasks_do_not_reread_the_profile(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(task_priority_order=["kill_ladybug", "kill_werewolf", "collect_wealth_clock", "gather_sunflower"],
                 ladybug=False, werewolf=False)
    reads = []

    def applySavedSettings(self):
        reads.append(True)
        return core.macro.applySavedSettings(self)

    calls = _live_macro(monkeypatch, tmp_path, lambda *_args: None, stubs={"applySavedSettings": applySavedSettings})
    assert _gathered(calls) == ["sunflower"]
    assert len(reads) <= 2  # the gather and the reset, not the three switched-off tasks


def test_a_blender_repeat_count_leaves_the_running_settings_alone(monkeypatch):
    saved = {"blender_repeat_1": 1, "macro_mode": "field", "wealth_clock": False}
    monkeypatch.setattr(settingsManager, "incrementProfileSetting", lambda *_args: dict(saved))
    host, _ = craft(monkeypatch, "3", "unused", setdat={"blender_repeat_inf_1": False, "blender_repeat_1": 2,
                                                          "macro_mode": "normal", "wealth_clock": True})
    assert (host.setdat["blender_repeat_1"], host.setdat["macro_mode"], host.setdat["wealth_clock"]) == (1, "normal", True)


@pytest.mark.parametrize("mode, order", [
    ("normal", ["gather_sunflower", "gather_clover"]),
    ("field", ["gather_sunflower", "gather_clover"]),
    ("normal", ["slot:0", "slot:1"]),
    ("field", ["slot:0", "slot:1"]),
], ids=["normal", "field", "normal-slots", "field-slots"])
def test_entries_moved_in_the_gather_tab_during_a_gather_each_run_once(discord_app, monkeypatch, tmp_path, mode, order):  # noqa: F811
    _two_gathers(macro_mode=mode, task_priority_order=order)
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: settingsManager.moveGatherEntry(1, "clover", 0)))
    assert _gathered(calls) == ["sunflower", "clover"]


def test_entries_of_one_field_are_told_apart_by_their_settings():
    settings = {"fields": ["pine tree", "pine tree"], "fields_enabled": [True, True],
                "fields_settings": [{"mins": 2}, {"mins": 1}]}  # swapped after the 1 minute entry ran
    assert gather_session.waiting_entries(settings, [(0, ("pine tree", {"mins": 1}))]) == {0}


def test_a_quest_giver_turned_off_during_its_support_work_stops_the_rest(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(macro_mode="quest", task_priority_order=["quest_polar_bear"], polar_bear_quest=True, planters_mode=0,
          fields_enabled=[False])
    rows = make_quest_objectives("polar bear", "spooky stew", ["collect_wealth_clock", "collect_honey_dispenser"],
                                 ["incomplete", "incomplete"])
    collected = []

    def collect(_macro, name, *_args):
        collected.append(name)
        _save(polar_bear_quest=False)

    stubs = _quest_stubs(rows, collectCooldowns={"wealth_clock": 0, "honey_dispenser": 0})
    _live_macro(monkeypatch, tmp_path, lambda *_args: None, stubs=stubs, hooks={"collect": collect})
    assert collected == ["wealth_clock"]


def test_a_mode_change_still_closes_the_quest_menu(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(macro_mode="quest", task_priority_order=["quest_polar_bear"], polar_bear_quest=True, planters_mode=0,
          fields_enabled=[False])
    rows = make_quest_objectives("polar bear", "spooky stew", ["pollen_1000_sunflower"], ["incomplete"])
    closed = []
    stubs = _quest_stubs(rows, questMenuOpen=True, closeQuestMenu=lambda self: closed.append(True))
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: _save(macro_mode="field")), stubs=stubs)
    assert len(_gathered(calls)) == 1 and closed, (calls, closed)


def test_a_mode_change_during_planter_work_still_resets(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(task_priority_order=["planters"], fields_enabled=[False], planters_mode=1,
          cycle1_1_planter="paper", cycle1_1_field="clover")
    log = []

    def place(_self, *_args):
        log.append("place")
        _save(macro_mode="field")

    _live_macro(monkeypatch, tmp_path, lambda *_args: None, stubs={
        "location": "clover", "placePlanterInCycle": place, "reset": lambda self, **_kwargs: log.append("reset")})
    assert log == ["place", "reset"], log


def test_planters_turned_off_in_the_app_are_turned_back_on_in_the_same_mode(discord_app):  # noqa: F811
    _save(planters_mode=2, planters_mode_before_off=1)
    assert settingsManager.applyMacroProfileChange("profile", "planters_mode", 0) == {"ok": True}
    discord_app.command("enabletask", "planters")
    assert settingsManager.loadAllSettings()["planters_mode"] == 2


def test_an_auto_planter_maximum_lowered_during_a_gather_applies_at_once(discord_app, monkeypatch, tmp_path):  # noqa: F811
    placed, calls = _auto_planters(monkeypatch, tmp_path, lambda: _save(auto_max_planters=1))
    assert len(placed) == 1, (placed, calls)


def test_a_fireflies_field_does_not_bring_a_slot_back(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(task_priority_order=["slot:0", "slot:1"])
    asked = []
    calls = _live_macro(monkeypatch, tmp_path, lambda *_args: None, stubs={
        "fireflyField": lambda self, field: asked.append(field) or ("clover" if field == "sunflower" else None)})
    assert _gathered(calls) == ["clover"] and asked.count("sunflower") == 1, (calls, asked)


def test_a_set_time_harvest_replaced_while_planters_are_turned_off_stays_with_auto(discord_app, monkeypatch, tmp_path):  # noqa: F811
    (tmp_path / planter_plan.SCHEDULE_FILE).write_text(json.dumps({"set2_0": 1000.0}))
    _save(planter_slot1_schedule="clock", planter_slot1_times="11:00")

    def change():
        raise AssertionError("placement should be the only thing that runs")

    def place(self, *_args):
        discord_app.command("disabletask", "planters")
        return True

    _auto_planters(monkeypatch, tmp_path, change, placePlanter=place)
    schedule = json.loads((tmp_path / planter_plan.SCHEDULE_FILE).read_text())
    assert set(schedule) == {"set2_0"} and schedule["set2_0"] > 1000, schedule


def test_a_quest_giver_turned_off_no_longer_interrupts_gathers(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(polar_bear_quest=True, planters_mode=0, rhino_beetle=False)
    rows = make_quest_objectives("polar bear", "spooky stew", ["kill_1_rhino_beetle"], ["incomplete"])
    watched = []

    def gather(macro, *_args):
        watched.append(sorted(macro.questGatherInterruptMobs))
        _save(polar_bear_quest=False)
        return True

    _live_macro(monkeypatch, tmp_path, None, stubs=_quest_stubs(rows), hooks={"gather": gather})
    assert watched == [["polar bear"], []]


def test_identical_entries_keep_their_places(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(task_priority_order=["slot:2", "gather_clover", "gather_pine_tree"], fields=["pine tree", "clover", "pine tree"],
          fields_enabled=[True] * 3, fields_settings=[{}] * 3)
    calls = _live_macro(monkeypatch, tmp_path, lambda *_args: None)
    assert _gathered(calls) == ["pine tree", "clover", "pine tree"]


def test_switching_off_the_running_copy_leaves_its_twin(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(task_priority_order=["gather_pine_tree"], fields=["pine tree", "pine tree"], fields_settings=[{}] * 2)
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: _save(fields_enabled=[False, True])))
    assert _gathered(calls) == ["pine tree", "pine tree"]


def test_a_slot_swapped_for_fireflies_does_not_run_after_a_reorder(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(task_priority_order=["slot:0", "slot:1", "slot:2"], fields=["sunflower", "dandelion", "rose"],
                 fields_enabled=[True] * 3)
    night = [True]

    def dawn():
        night.clear()
        _save(task_priority_order=["slot:1", "slot:0", "slot:2"])

    calls = _live_macro(monkeypatch, tmp_path, _once(dawn), stubs={
        "fireflyField": lambda self, field: "rose" if night and field == "sunflower" else None})
    assert _gathered(calls) == ["rose", "dandelion"]
