"""Task rules in the real task queue, against a stubbed macro."""
from contextlib import nullcontext
from copy import deepcopy
from queue import Queue
from types import SimpleNamespace

import pytest

import modules.macro_loop as macro_loop
from modules.quest_planning import blocked_beesmas_row, make_quest_objectives
from modules.controls.sleep import INTERRUPT_RESET, INTERRUPT_SKIP, InterruptRequested
from test_macro_loop_skip import _make_stub_macro, _StopAfterPasses


def _settings(order, rules=None, **extra):
    return {
        "macro_mode": "normal",
        "task_priority_order": order,
        "task_rules": rules or {},
        "fields": ["rose"],
        "fields_enabled": [True],
        "stinger_hunt": False,
        "mondo_buff": False,
        "Auto_Field_Boost": False,
        "planters_mode": 0,
        "boost_seperate": 0,
        "honey_dispenser": True,
        "wealth_clock": True,
        "rhino_beetle": False,
        "bees": 50,
        **extra,
    }


def _run(monkeypatch, tmp_path, settings, passes=1, hooks=None, stubs=None, saved=None, requests=None):
    """Run the loop for a number of passes and return (tasks run, idle sleeps, webhooks)."""
    count = [0]

    def on_pass():
        count[0] += 1
        if count[0] > passes:
            raise _StopAfterPasses()

    mode_runs_task = macro_loop.settingsManager.modeRunsTask
    run, skip_task, status, update_gui, calls, webhooks = _make_stub_macro(
        monkeypatch, settings, {**(hooks or {}), "on_pass": on_pass})
    monkeypatch.setattr(macro_loop.settingsManager, "modeRunsTask", mode_runs_task)
    if "time" in (hooks or {}):
        monkeypatch.setattr(macro_loop.time, "time", hooks["time"])
    monkeypatch.setattr(macro_loop, "is_stopped", (hooks or {}).get("is_stopped", lambda: False))
    monkeypatch.setattr(macro_loop.mouse, "click", (hooks or {}).get("click", lambda: None))
    monkeypatch.setattr(macro_loop.appManager, "isRobloxPlayerFocused", lambda: True)
    monkeypatch.setattr(macro_loop.virtual_display, "active", lambda: False)
    import modules.macro as real_macro_module
    fake = real_macro_module.macro
    if "mobs" in (hooks or {}):
        monkeypatch.setattr(real_macro_module, "regularMobTypesInFields", hooks["mobs"])
    timings = {}
    sleeps = []

    def collect(self, name):
        calls.append(("collect", name))
        outcome = (hooks or {}).get("collect_saves", lambda _name: True)(name)
        if outcome:
            timings[name] = len(calls)

    monkeypatch.setattr(fake, "collect", collect)
    for attribute, value in {
        "getTiming": lambda self, name: timings.get(name, 0),
        "questWantsCollect": lambda self, name: False,
        "beesmasSkips": lambda self, name: False,
        "backOffFailedQuestCollect": lambda self, name: None,
        "questItemIsShort": lambda self, objective: False,
        "questFieldSettings": lambda self: self.fieldSettings,
        "fireflyField": lambda self, field: None,
        **(stubs or {}),
    }.items():
        monkeypatch.setattr(fake, attribute, value, raising=False)
    monkeypatch.setattr(real_macro_module, "collectData", {"honey_dispenser": None, "wealth_clock": None})
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop.settingsManager, "saveUserJson", lambda name, data: (saved if saved is not None else {}).update(data))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda seconds, *_: sleeps.append(seconds))
    monkeypatch.setattr(macro_loop.time, "sleep", sleeps.append)
    monkeypatch.setattr(macro_loop.time, "localtime", lambda _now: __import__("time").gmtime(12 * 3600), raising=False)
    monkeypatch.setattr(macro_loop.time, "monotonic", lambda: 0.0, raising=False)
    original_start = fake.start

    def start(self):
        original_start(self)
        self.fieldSettings = {"rose": {"shape": "e_lol"}}
        self.collectCooldowns = {"honey_dispenser": 3600, "wealth_clock": 3600, "red_booster": 3600}

    monkeypatch.setattr(fake, "start", start)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task, planterCommandQueue=requests)
    except _StopAfterPasses:
        pass  # the stub raised it to stop the loop once the passes under test have run
    return [call for call in calls if call[0] != "reset"], sleeps, webhooks


ORDER = ["collect_honey_dispenser", "gather_rose", "collect_wealth_clock"]
HONEY, ROSE, CLOCK = ("collect", "honey_dispenser"), ("gather", "rose"), ("collect", "wealth_clock")


def test_without_rules_the_queue_runs_in_order(monkeypatch, tmp_path):
    calls, _, _ = _run(monkeypatch, tmp_path, _settings(ORDER), passes=2)
    assert calls == [HONEY, ROSE, CLOCK] * 2


def test_a_blocked_task_is_left_out(monkeypatch, tmp_path):
    rules = {"gather_rose": {"when": "night"}, "collect_wealth_clock": {"from": "13:00", "to": "14:00"}}
    calls, _, _ = _run(monkeypatch, tmp_path, _settings(ORDER, rules))
    assert calls == [HONEY]


def test_a_held_task_is_reported_once_after_it_is_turned_on(monkeypatch, tmp_path, capsys):
    checks, heldBefore = [], []

    def turnsOnLater(macro, name):
        if name == "wealth_clock":
            checks.append(name)
            if len(checks) == 4:
                heldBefore.append(capsys.readouterr().out)
            macro.setdat["wealth_clock"] = len(checks) >= 4
        return False

    _run(monkeypatch, tmp_path, _settings(ORDER, {"collect_wealth_clock": {"when": "night"}}, wealth_clock=False),
         passes=8, stubs={"questWantsCollect": turnsOnLater})
    assert len(checks) > 5 and "Holding" not in heldBefore[0]
    assert capsys.readouterr().out.count("Holding collect wealth clock back") == 1


def test_limits_count_runs_across_passes(monkeypatch, tmp_path):
    rules = {"gather_rose": {"per_session": 1}, "collect_wealth_clock": {"per_hour": 2}}
    calls, _, _ = _run(monkeypatch, tmp_path, _settings(ORDER, rules), passes=3)
    assert calls.count(ROSE) == 1
    assert calls.count(CLOCK) == 2
    assert calls.count(HONEY) == 3


@pytest.mark.parametrize("order", [["collect_honey_dispenser", "collect_wealth_clock"], ["collect_honey_dispenser", "kill_rhino_beetle"]])
def test_a_request_counts_for_no_rule_and_the_task_it_cut_off_still_does(monkeypatch, tmp_path, order):
    """It arrives before the second task begins. A bug goes on with its other fields; a collect waits for its next turn."""
    requests, saved, killed, cut = Queue(), {}, [], order[1]

    def saves(name):
        if name == "honey_dispenser":
            requests.put({"action": "task", "task": "collect_treat_dispenser"})
        return True

    calls, _, _ = _run(monkeypatch, tmp_path, _settings(order, {task: {"per_hour": 5} for task in order}, rhino_beetle=True), saved=saved, requests=requests,
                       hooks={"collect_saves": saves, "mobs": {"clover": ["rhino_beetle"], "blue flower": ["rhino_beetle"]},
                              "killMob": lambda *_args: killed.append(True)},
                       stubs={"hasMobRespawned": lambda *_args, **_kwargs: not killed})
    assert calls[:2] == [HONEY, ("collect", "treat_dispenser")]
    assert "collect_treat_dispenser" not in saved and len(saved["collect_honey_dispenser"]) == 1
    assert len(killed) == (cut in saved) == cut.startswith("kill_")


def test_before_gather_runs_ahead_of_the_gather(monkeypatch, tmp_path):
    rules = {"collect_wealth_clock": {"before_gather": True}}
    calls, _, _ = _run(monkeypatch, tmp_path, _settings(ORDER, rules))
    assert calls == [HONEY, CLOCK, ROSE]


def test_before_gather_waits_when_nothing_gathers(monkeypatch, tmp_path):
    rules = {"collect_wealth_clock": {"before_gather": True}, "gather_rose": {"when": "night"}}
    settings = _settings(["gather_rose", "collect_wealth_clock"], rules)
    calls, sleeps, _ = _run(monkeypatch, tmp_path, settings, passes=3)
    assert calls == []
    assert len(sleeps) == 3  # the passes with nothing to do wait instead of spinning


def test_only_a_task_the_queue_would_run_ends_a_cooldown_gather(monkeypatch, tmp_path):
    ready = []
    profile = {"profile": "p", "settings": {}, "fields": {}}
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: profile)
    monkeypatch.setattr(macro_loop, "quest_giver_order", lambda _settings: [])

    def gather(self, field, settingsOverride, questObjective, stopWhen):
        self._loadedProfile = profile
        ready.append(stopWhen())

    def cooldown_gather_ends(rules):
        ready.clear()
        _run(monkeypatch, tmp_path, _settings(["collect_wealth_clock"], rules, cooldown_field="rose"),
             stubs={"gather": gather, "timingSnapshot": lambda self: nullcontext()})
        return ready

    # held all pass: the clock's timer is up but its rule keeps it out
    assert cooldown_gather_ends({"collect_wealth_clock": {"when": "night"}}) == [False]
    # waits for a gather, so it runs ahead of this one instead of ending it
    assert cooldown_gather_ends({"collect_wealth_clock": {"before_gather": True}}) == [False]


@pytest.mark.parametrize("mode", ["normal", "bug"])
@pytest.mark.parametrize("night, confirmed, hunts", [(False, True, 0), (True, False, 0), (True, True, 1)],
                         ids=["day", "shade", "night"])
def test_the_queue_hunts_stingers_only_at_night(monkeypatch, tmp_path, mode, night, confirmed, hunts):
    hunted = []

    def reload(self):
        self.night = night
        return False

    def hunt(self):
        hunted.append(1)
        self.night = False

    _run(monkeypatch, tmp_path, _settings(["stinger_hunt"], stinger_hunt=True, macro_mode=mode),
         stubs={"checkAndReloadSettings": reload, "confirmNight": lambda self: confirmed, "stingerHunt": hunt})
    assert len(hunted) == hunts


@pytest.mark.parametrize("mode, task, needed, hunts", [
    ("quest", False, True, 1), ("quest", True, False, 0), ("normal", False, True, 1), ("normal", False, False, 0)])
def test_a_quest_hunts_with_the_task_off(monkeypatch, tmp_path, mode, task, needed, hunts):
    """The real rules for when a hunt is due, in the real loop."""
    from modules.macro.vicious import ViciousMixin
    hunted = []

    def reload(self):
        self.night, self.huntedThisNight, self.vicFields = True, bool(hunted), ["rose"]
        return False

    def hunt(self):
        hunted.append(1)
        self.huntedThisNight = True

    _run(monkeypatch, tmp_path, _settings(["stinger_hunt"], stinger_hunt=task, macro_mode=mode),
         stubs={"checkAndReloadSettings": reload, "stingerHunt": hunt,
                "stingerHuntOn": ViciousMixin.stingerHuntOn, "stingerHuntDue": ViciousMixin.stingerHuntDue,
                "pendingQuestObjectives": lambda self, kind: [{"id": 1}] if needed and kind == "vicious" else []})
    assert len(hunted) == hunts


def test_the_queue_hunts_a_vicious_bee_seen_by_day(monkeypatch, tmp_path):
    hunted = []

    def reload(self):
        self._viciousAttackTarget = ("rose", 990)  # the loop's clock starts at 1000
        return False

    def hunt(self):
        hunted.append(1)
        self._viciousAttackTarget = None

    _run(monkeypatch, tmp_path, _settings(["stinger_hunt"], stinger_hunt=True),
         stubs={"checkAndReloadSettings": reload, "stingerHunt": hunt})
    assert hunted == [1]


def test_a_rule_lifting_ends_a_cooldown_gather_for_a_held_gather(monkeypatch, tmp_path):
    ready = []
    profile = {"profile": "p", "settings": {}, "fields": {}}

    def gather(self, field, settingsOverride, questObjective, stopWhen):
        self._loadedProfile = profile
        ready.append(stopWhen())
        self.night = True
        ready.append(stopWhen())

    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: profile)
    monkeypatch.setattr(macro_loop, "quest_giver_order", lambda _settings: [])
    settings = _settings(["gather_rose"], {"gather_rose": {"when": "night"}}, cooldown_field="rose")
    _run(monkeypatch, tmp_path, settings,
         stubs={"gather": gather, "timingSnapshot": lambda self: nullcontext()})
    assert ready == [False, True]


@pytest.mark.parametrize("cooldownField", ["none", "rose"])
def test_a_skipped_quest_field_leaves_quest_mode_idle(monkeypatch, tmp_path, cooldownField):
    """Every pass rescanned the quests, which counts as a task, so nothing waited or cooldown gathered."""
    profile = {"profile": "p", "settings": {}, "fields": {}}
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: profile)
    monkeypatch.setattr(macro_loop, "quest_giver_order", lambda _settings: ["black bear"])
    monkeypatch.setattr(macro_loop, "canClaimTimedBearQuest", lambda *args: True)
    row = {"id": ("black bear", 0), "giver": "black bear", "title": "rose cutting", "row": 0, "action": "gather_rose", "kind": "gather",
           "field": "rose", "color": "any", "status": "incomplete"}
    skipped, scans, ended = [True], [], []

    def findQuest(self, giver, *args, **kwargs):
        scans.append(giver)
        self.location = "spawn"  # at the hive, so an idle pass has no reset to do
        self.questObservations[giver] = [row]
        return [row["action"]]

    def gather(self, field, settingsOverride, questObjective, stopWhen=None):
        self._loadedProfile = profile
        if stopWhen is None:
            return  # the quest gather itself, once the field is allowed again
        ended.append(stopWhen())
        skipped[0] = False  # the 30 minutes are up
        ended.append(stopWhen())

    _, sleeps, _ = _run(
        monkeypatch, tmp_path, _settings([], macro_mode="quest", black_bear_quest=True, cooldown_field=cooldownField), passes=4,
        stubs={"findQuest": findQuest, "gather": gather, "timingSnapshot": lambda self: nullcontext(),
               "captureQuestScreenshots": lambda self, **kwargs: None, "pendingQuestRows": lambda self, giver: [row["action"]],
               "questFieldSettings": lambda self: {} if skipped[0] else self.fieldSettings,
               "questMenuOpen": False})
    if cooldownField == "none":
        assert len(sleeps) == 4 and len(scans) == 1  # each pass waits, on the one read of the quest
    else:
        assert ended[:2] == [False, True]


def test_retry_cap_stops_a_collect_that_keeps_failing(monkeypatch, tmp_path):
    rules = {"collect_wealth_clock": {"max_retries": 1}}
    calls, _, webhooks = _run(monkeypatch, tmp_path, _settings(["collect_wealth_clock"], rules), passes=4,
                              hooks={"collect_saves": lambda _name: False})
    assert calls == [CLOCK, CLOCK]
    assert any("out of retries" in text for _, text in webhooks)


def test_a_wait_saved_after_failing_still_uses_up_the_retries(monkeypatch, tmp_path):
    macros = []

    def fails_and_waits(name):
        macros[-1].collectBackedOff = name  # what collect does when the Coconut Dispenser can't be reached
        return True

    def notes_macro(self, name):
        macros.append(self)
        return False

    rules = {"collect_wealth_clock": {"max_retries": 0}}
    calls, _, webhooks = _run(monkeypatch, tmp_path, _settings(["collect_wealth_clock"], rules), passes=3,
                              hooks={"collect_saves": fails_and_waits}, stubs={"questWantsCollect": notes_macro})
    assert calls == [CLOCK]
    assert any("out of retries" in text for _, text in webhooks)


def test_a_collect_that_works_keeps_its_retries(monkeypatch, tmp_path):
    rules = {"collect_wealth_clock": {"max_retries": 0}}
    calls, _, _ = _run(monkeypatch, tmp_path, _settings(["collect_wealth_clock"], rules), passes=3)
    assert calls == [CLOCK] * 3


@pytest.mark.parametrize("mode", ["normal", "field"])
@pytest.mark.parametrize("gathered", [False, True])
def test_a_run_stopped_before_it_gathered_is_not_saved(monkeypatch, tmp_path, mode, gathered):
    stopped, saved = [], {}

    def gather(self, field, skip_task, clock, calls):
        stopped.append(True)
        if gathered:
            self.noteWork("gather")
        else:
            self.noteWork("convert_balloon")  # converted on the way there

    settings = _settings(["gather_rose"], {"gather_rose": {"per_hour": 1}}, macro_mode=mode)
    calls, _, _ = _run(monkeypatch, tmp_path, settings, saved=saved,
                       hooks={"gather": gather, "is_stopped": lambda: bool(stopped)})
    assert calls == [ROSE]
    assert ("gather_rose" in saved) is gathered


@pytest.mark.parametrize("mode", ["normal", "field"])
def test_a_gather_is_saved_before_stop_can_end_the_process(monkeypatch, tmp_path, mode):
    saved, on_disk_mid_gather = {}, {}

    def gather(self, field, skip_task, clock, calls):
        clock[0] += 60
        self.noteWork("gather")
        # the app terminates the macro here, so only what is already saved survives
        on_disk_mid_gather.update(deepcopy(saved))
        clock[0] += 600

    settings = _settings(["gather_rose"], {"gather_rose": {"per_hour": 5}}, macro_mode=mode)
    _run(monkeypatch, tmp_path, settings, hooks={"gather": gather}, saved=saved)
    assert on_disk_mid_gather == {"gather_rose": [1060.0]}
    assert saved == {"gather_rose": [1660.0]}  # a gather that ends is still one run, timed from its end


def test_a_sprout_run_is_saved_before_the_task_ends(monkeypatch, tmp_path):
    saved, on_disk_mid_run = {}, {}

    def collectSprouts(self):
        self.noteWork("gather")  # what planting the bean reports
        on_disk_mid_run.update(deepcopy(saved))
        return True

    settings = _settings(["collect_sprouts"], {"collect_sprouts": {"per_hour": 5}}, sprouts_enable=True)
    _run(monkeypatch, tmp_path, settings, stubs={"collectSprouts": collectSprouts, "sproutBeansReady": lambda self: 1}, saved=saved)
    assert list(on_disk_mid_run) == ["collect_sprouts"]
    assert len(saved["collect_sprouts"]) == 1


@pytest.mark.parametrize("used, night, moon, planted, waited", [
    (0, False, True, 0, True), (0, True, True, 1, False), (2, True, True, 0, True),
    (3, True, True, 0, True), (5, True, True, 0, True), (5, False, False, 0, True), (2, False, False, 1, False),
], ids=["day", "night", "night's amount used", "night's amount lowered", "limit", "limit without moon sprouts", "beans left without moon sprouts"])
def test_the_cooldown_field_runs_when_there_is_no_sprout_to_plant(monkeypatch, tmp_path, used, night, moon, planted, waited):
    """Moon Sprouts by day, and Sprouts with every bean used, ran as an empty task that counted as work."""
    from modules.macro import sprouts

    gathered = []

    def reload(self):
        self.night = night
        return False

    def gather(self, field, skip_task, clock, calls):
        gathered.append(field)

    real = {name: method for name, method in vars(sprouts.SproutMixin).items() if not name.startswith("__")}
    settings = _settings(["collect_sprouts"], cooldown_field="rose", sprouts_enable=True, sprouts_max_beans=5,
                         moon_sprouts_enable=moon, moon_sprouts_count=2, sprouts_field="clover")
    _run(monkeypatch, tmp_path, settings, hooks={"gather": gather},
         stubs={**real, "sproutBeansUsed": used, "moonSproutsStart": 0, "sproutLimitLoggedAt": 0, "checkAndReloadSettings": reload,
                "findHotbarSlot": lambda self, item: None})
    assert gathered.count("clover") == planted
    assert ("rose" in gathered) == waited


@pytest.mark.parametrize("enabled", [True, False])
def test_a_moon_sprout_ends_the_cooldown_gather_at_night(monkeypatch, tmp_path, enabled):
    from modules.macro import sprouts

    ready = []
    profile = {"profile": "p", "settings": {}, "fields": {}}

    def gather(self, field, settingsOverride, questObjective, stopWhen):
        self._loadedProfile = profile
        for self.night in (False, True):
            ready.append(stopWhen())
        self.sproutBeansUsed = 1
        ready.append(stopWhen())
        self.sproutBeansUsed = 5
        for now[0] in range(1000, 5000, 100):
            assert not stopWhen()

    now = [0]
    monkeypatch.setattr(sprouts, "time", SimpleNamespace(time=lambda: now[0]))
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: profile)
    monkeypatch.setattr(macro_loop, "quest_giver_order", lambda _settings: [])
    real = {name: method for name, method in vars(sprouts.SproutMixin).items() if not name.startswith("__")}
    settings = _settings(["collect_sprouts"], cooldown_field="rose", sprouts_enable=enabled, sprouts_max_beans=5,
                         moon_sprouts_enable=True, moon_sprouts_count=1)
    _, _, webhooks = _run(monkeypatch, tmp_path, settings,
        stubs={**real, "gather": gather, "timingSnapshot": lambda self: nullcontext(), "sproutBeansUsed": 0,
               "moonSproutsStart": 0, "sproutLimitLoggedAt": 0})
    assert ready == [False, enabled, False]
    assert webhooks.count(("Sprouts", "Sprout bean limit reached")) == enabled  # said once, not every minute


@pytest.mark.parametrize("action", [INTERRUPT_SKIP, INTERRUPT_RESET])
def test_a_skipped_or_reset_run_counts_once(monkeypatch, tmp_path, capsys, action):
    saved, raised = {}, []

    def gather(self, field, skip_task, clock, calls):
        if not raised:
            raised.append(True)
            raise InterruptRequested(action)

    settings = _settings(["gather_rose"], {"gather_rose": {"per_hour": 5}})
    calls, _, _ = _run(monkeypatch, tmp_path, settings, hooks={"gather": gather}, saved=saved)
    assert calls == [ROSE] * (2 if action == INTERRUPT_RESET else 1)
    assert len(saved["gather_rose"]) == 1
    assert "Task ended early: gather (rose), after " in capsys.readouterr().out


def test_blender_arguments_do_not_stop_the_loop(monkeypatch, tmp_path):
    ran = []

    def blender(self, data):
        ran.append(data)

    settings = _settings(["blender"], blender_enable=True)
    stubs = {"blender": blender}
    _run(monkeypatch, tmp_path, settings, stubs=stubs)
    assert ran and isinstance(ran[0], dict)


def test_blender_starts_again_once_a_slot_can_be_crafted(monkeypatch, tmp_path):
    """Starting once with nothing to craft saved -1, and Blender then stayed off however its slots were set."""
    from unittest import mock
    import modules.macro.collectibles as collectibles

    saved = {"item": 1, "collectTime": 0}
    trips = []
    monkeypatch.setattr(macro_loop.settingsManager, "loadUserLiteral", lambda name: dict(saved))
    monkeypatch.setattr(collectibles.settingsManager, "saveUserLiteral", lambda name, value: saved.update(value))

    def blender(self, data):
        host = SimpleNamespace(
            setdat=self.setdat, hourlyReport=mock.Mock(), logger=mock.Mock(), set_task_status=lambda *args, **kwargs: None,
            walkPath=lambda folder, place: None,
            travelToField=lambda field, place, **kwargs: trips.append(place))  # gives up on the way there
        collectibles.CollectiblesMixin.blender(host, data)

    def run(**slots):
        settings = _settings(["blender"], blender_enable=True, blender_slots=2, **{
            "blender_item_1": "blue extract", "blender_repeat_1": 0, "blender_repeat_inf_1": False,
            "blender_item_2": "none", "blender_repeat_2": 1, "blender_repeat_inf_2": False, **slots})
        _run(monkeypatch, tmp_path, settings, passes=2, stubs={"blender": blender})

    run()  # the default slots: nothing can be crafted
    assert saved == {"item": 0, "collectTime": -1} and not trips
    run()
    assert not trips  # and it doesn't try again while that stays so
    run(blender_item_1="enzymes", blender_repeat_1=1, blender_repeat_inf_1=True, blender_item_2="glitter")
    assert trips

    trips.clear()
    saved.update(item=1, collectTime=macro_loop.time.time() + 3600)
    run(blender_item_1="enzymes", blender_repeat_inf_1=True)
    assert not trips  # a craft that is still running is left alone


@pytest.mark.parametrize("rules", [{"per_session": 1}, {"per_session": 1, "before_gather": True}])
def test_one_regular_mob_run_covers_every_ready_field(monkeypatch, tmp_path, rules):
    killed = []

    def killMob(self, mob, field):
        killed.append(field)

    stubs = {
        "killMob": killMob,
        "bugRunAllows": lambda self, mob, field: True,
        "hasMobRespawned": lambda self, mob, field: field not in killed,
    }
    hooks = {"mobs": {"clover": ["ladybug"], "mushroom": ["ladybug"], "strawberry": ["ladybug"]}}
    settings = _settings(["kill_ladybug", "gather_rose"], {"kill_ladybug": rules}, ladybug=True)
    _run(monkeypatch, tmp_path, settings, passes=2, hooks=hooks, stubs=stubs)
    assert killed == ["clover", "mushroom", "strawberry"]


def test_an_unhashable_group_reference_is_ignored():
    from modules.task_rules import effective_rules

    settings = {"task_rules": {"gather_rose": {"group": ["x"], "per_hour": 1}}, "task_groups": {}}
    assert effective_rules("gather_rose", settings) == {"per_hour": 1}


def test_a_task_run_ahead_of_a_gather_does_not_count_the_gather(monkeypatch, tmp_path):
    saved, stopped = {}, []
    rules = {"collect_honey_dispenser": {"before_gather": True}, "gather_rose": {"per_session": 5}}
    _run(monkeypatch, tmp_path, _settings(["collect_honey_dispenser", "gather_rose"], rules), saved=saved,
         hooks={"is_stopped": lambda: bool(stopped)},
         stubs={"gather": lambda self, *_args: stopped.append(True)})  # Stop on the way to the field
    assert "collect_honey_dispenser" in saved
    assert "gather_rose" not in saved


def test_a_booster_held_for_a_gather_still_asks_the_field_alts_to_prepare(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(macro_loop, "broadcast_to_field_alts", lambda _setdat, message: sent.append(message))
    settings = _settings(["collect_red_booster", "gather_rose"], {"collect_red_booster": {"before_gather": True}},
                         red_booster=True)
    _run(monkeypatch, tmp_path, settings)
    assert sent == [macro_loop.PREP.format("red")]


def test_a_sprout_run_counts_once_its_bean_is_planted(monkeypatch):
    from unittest import mock

    import modules.macro.gather as gather

    events = []

    class Stopped(Exception):
        pass

    def stop(_seconds):
        raise Stopped()  # the process ends while the bean is still being checked

    monkeypatch.setattr(gather.time, "sleep", stop, raising=False)
    host = mock.MagicMock()
    host.setdat = {}
    host.location = "sunflower"
    host.fieldSettings = {"sunflower": {
        "shape": "e_lol", "mins": 1, "turn": "none", "turn_times": 0, "shift_lock": False, "invert_lr": False,
        "invert_fb": False, "size": "m", "width": 1, "distance": 1, "start_location": "center", "backpack": 95,
        "return": "reset", "field_drift_compensation": False}}
    host.canUseSproutBeanSlot.return_value = True
    host._sproutFinalLootSeconds.return_value = 0
    host._sproutBeanLimit.return_value = 1
    host._sproutGatherBeanLimit.return_value = 1
    host.sproutBeansUsed = 0
    host.markSproutBeanUsed.side_effect = lambda: events.append("planted")
    host.noteWork.side_effect = events.append
    with pytest.raises(Stopped):
        gather.GatherMixin.gather(host, "sunflower", {"plant_sprout": True, "skip_travel": True})
    assert events == ["planted", "gather"]


@pytest.mark.parametrize("quest_tasks", [["collect_wealth_clock"], []])
def test_a_task_inserted_by_a_quest_ignores_its_rule_in_normal_mode(monkeypatch, tmp_path, quest_tasks):
    monkeypatch.setattr(macro_loop, "quest_giver_order", lambda _settings: ["black_bear"])
    monkeypatch.setattr(macro_loop, "canClaimTimedBearQuest", lambda _giver: True)
    stubs = {
        "findQuest": lambda self, giver, *args, **kwargs: list(quest_tasks),
        "captureQuestScreenshots": lambda self, **kwargs: None,
    }
    settings = _settings(["collect_wealth_clock"], {"collect_wealth_clock": {"when": "night"}})
    calls, _, _ = _run(monkeypatch, tmp_path, settings, stubs=stubs)
    assert calls == ([CLOCK] if quest_tasks else [])


@pytest.mark.parametrize("title, enabled, run", [
    ("riley bee's honeyday candles", False, False),
    ("riley bee's honeyday candles", True, True),
    ("rampage", False, True),
])
def test_a_beesmas_ant_row_runs_the_challenge_only_when_it_is_on(monkeypatch, tmp_path, title, enabled, run):
    monkeypatch.setattr(macro_loop, "quest_giver_order", lambda _settings: ["riley bee"])
    fought = []

    def findQuest(self, giver, *args, **kwargs):
        self.questObservations[giver] = make_quest_objectives(giver, title, ["kill_10_fireant"], ["incomplete"])
        self.questObservations[giver] += make_quest_objectives(giver, "rampage", ["kill_10_fireant"], ["complete"])
        return ["kill_10_fireant"]

    stubs = {
        "findQuest": findQuest,
        "antChallenge": lambda self: fought.append(1),
        "questCollectBackoff": {},
        "captureQuestScreenshots": lambda self, **kwargs: None,
    }
    settings = {**_settings(["collect_wealth_clock"], {}), "macro_mode": "quest", "ant_challenge": enabled,
                "ant_pass_dispenser": False}
    _run(monkeypatch, tmp_path, settings, stubs=stubs, hooks={})
    assert bool(fought) is run


@pytest.mark.parametrize("field, quest, blocked", [
    ({}, "auto", True), ({"goo": True}, "auto", False), ({}, "on", False), ({"goo": True}, "off", True),
])
def test_a_beesmas_goo_row_uses_gumdrops_only_when_goo_is_on(field, quest, blocked):
    row = make_quest_objectives("spirit bear", "spirit bear's galentine's shrine", ["gathergoo_rose"], ["incomplete"])[0]
    settings = {"quest_objective_gathergoo_rose_goo": quest}
    assert blocked_beesmas_row(row, settings, {"rose": field}) is blocked
    normal = {**row, "title": "clean-up"}
    assert not blocked_beesmas_row(normal, settings, {"rose": field})


def test_a_badge_scan_that_finds_it_done_does_not_count_a_run(monkeypatch, tmp_path):
    saved = {}
    settings = _settings(["badge_sunflower"], {"badge_sunflower": {"per_session": 1}}, sunflower_badge=True)
    stubs = {
        "findBadge": lambda self, badgeId, keepBadgeMenuOpen=True: {"status": "done", "tier": "bronze"},
        "moveMouseToDefault": lambda self: None,
    }
    _run(monkeypatch, tmp_path, settings, stubs=stubs, saved=saved)
    assert "badge_sunflower" not in saved


@pytest.mark.parametrize("status, tier, expected", [("done", "grandmaster", 1), ("not_found", None, 3)])
def test_only_a_finished_badge_is_not_scanned_again(monkeypatch, tmp_path, status, tier, expected):
    scans = []

    def findBadge(self, badgeId, keepBadgeMenuOpen=True):
        scans.append(badgeId)
        return {"status": status, "tier": tier}

    stubs = {"findBadge": findBadge, "moveMouseToDefault": lambda self: None}
    _run(monkeypatch, tmp_path, _settings(["badge_sunflower"], {}, sunflower_badge=True), passes=3, stubs=stubs)
    assert scans == ["sunflower"] * expected


def _claimBadge(monkeypatch, tmp_path, found, claimed, passes):
    """Runs the badge task with these findBadge and claimBadgeReward results. Returns the number of scans,
    the tiers claimed and the number of gathers."""
    scans, claims, gathers = [], [], []

    def findBadge(self, badgeId, keepBadgeMenuOpen=True):
        scans.append(badgeId)
        return dict(found[min(len(scans), len(found)) - 1])

    def claimBadgeReward(self, badgeId, info):
        claims.append(info["tier"])
        return dict(claimed[min(len(claims), len(claimed)) - 1])

    stubs = {"findBadge": findBadge, "claimBadgeReward": claimBadgeReward, "moveMouseToDefault": lambda self: None,
             "gather": lambda self, *args, **kwargs: gathers.append(args[0])}
    _run(monkeypatch, tmp_path, _settings(["badge_sunflower"], {}, sunflower_badge=True), passes=passes, stubs=stubs)
    return len(scans), claims, len(gathers)


def test_a_grandmaster_claim_is_tried_once_more_before_the_badge_is_finished(monkeypatch, tmp_path):
    ready = {"status": "claimable", "tier": "grandmaster"}
    assert _claimBadge(monkeypatch, tmp_path, [ready], [ready], 4) == (2, ["grandmaster"] * 2, 0)


def test_claiming_hotshot_does_not_finish_a_claimable_grandmaster(monkeypatch, tmp_path):
    hotshot, ready = {"status": "claimable", "tier": "hotshot"}, {"status": "claimable", "tier": "grandmaster"}
    done = {"status": "done", "tier": "grandmaster"}
    # The second scan is the one after gathering, in the same pass.
    assert _claimBadge(monkeypatch, tmp_path, [hotshot, ready], [ready, done], 3) == (2, ["hotshot", "grandmaster"], 1)


def test_a_reset_during_a_badge_scan_does_not_count_a_run(monkeypatch, tmp_path):
    saved = {}
    scans = [0]

    def findBadge(self, badgeId, keepBadgeMenuOpen=True):
        scans[0] += 1
        if scans[0] == 1:
            raise InterruptRequested(INTERRUPT_RESET)
        return {"status": "done", "tier": "bronze"}

    settings = _settings(["badge_sunflower"], {"badge_sunflower": {"per_session": 1}}, sunflower_badge=True)
    stubs = {
        "findBadge": findBadge,
        "moveMouseToDefault": lambda self: None,
    }
    _run(monkeypatch, tmp_path, settings, stubs=stubs, saved=saved)
    assert scans == [2]
    assert "badge_sunflower" not in saved


def test_saving_a_mob_blender_or_sticker_sprout_cooldown_notes_the_work(monkeypatch):
    from types import SimpleNamespace
    from unittest import mock

    import modules.macro.collectibles as collectibles
    import modules.macro.mobs as mobs
    import modules.macro.sprouts as sprouts

    noted = []
    monkeypatch.setattr(mobs, "regularMobTypesInFields", {"clover": ["ladybug"]})
    monkeypatch.setattr(mobs.settingsManager, "getUserDataPath", lambda name: name)
    monkeypatch.setattr(mobs.settingsManager, "saveDict", lambda path, timings: None)
    host = SimpleNamespace(setdat={}, hourlyReport=mock.Mock(), noteWork=noted.append,
                           getTiming=lambda: {"ladybug_clover": 0}, formatMobTimingName=lambda m, f: f"{m}_{f}",
                           hasMobRespawned=lambda m, f, timing=None: True)
    mobs.MobMixin.setMobTimer(host, "clover")
    assert noted == ["kill_ladybug"]

    monkeypatch.setattr(collectibles.settingsManager, "saveUserLiteral", lambda name, value: None)
    host = SimpleNamespace(setdat={"blender_slots": 0}, hourlyReport=mock.Mock(), noteWork=noted.append,
                           set_task_status=lambda *a, **k: None, logger=mock.Mock())
    collectibles.CollectiblesMixin.blender(host, {"item": 0, "collectTime": 0}, None)
    assert noted[-1] == "blender"

    monkeypatch.setattr(sprouts.settingsManager, "getUserDataPath", lambda name: name)
    monkeypatch.setattr(sprouts.settingsManager, "saveSettingFile", lambda *a, **k: None)
    class Stop(Exception):
        pass
    def gather(self, *args):
        raise Stop()
    host = SimpleNamespace(setdat={"sticker_sprout_gather_minutes": 8}, noteWork=noted.append,
                           stickerSproutReady=lambda: True, stickerSproutTimingAnchor=lambda: 0,
                           stickerSproutDetectedAt=0, stickerSproutInterruptRequested=False,
                           collectCooldowns={}, logger=mock.Mock(), gather=gather)
    with pytest.raises(Stop):
        sprouts.SproutMixin.collectStickerSprout(host)
    assert noted[-1] == "sticker_sprout"


@pytest.mark.parametrize("mode", ["normal", "bug"])
def test_a_mob_run_that_walks_on_to_another_mob_keeps_that_mobs_rules(monkeypatch, tmp_path, mode):
    chained, saved = [], {}

    def killMob(self, mob, field):
        if not self.chainKillHeld("spider"):
            self.noteChainedKill("spider")
            chained.append("spider")

    stubs = {
        "killMob": killMob,
        "bugRunAllows": lambda self, mob, field: True,
        "hasMobRespawned": lambda self, mob, field: True,
    }
    hooks = {"mobs": {"clover": ["ladybug"]}}
    settings = _settings(["kill_ladybug"], {"kill_spider": {"per_session": 1}}, ladybug=True, macro_mode=mode)
    _run(monkeypatch, tmp_path, settings, passes=3, hooks=hooks, stubs=stubs, saved=saved)
    assert chained == ["spider"]
    assert len(saved["kill_spider"]) == 1


def test_a_mob_held_by_its_rules_is_left_out_of_the_walk(monkeypatch):
    from types import SimpleNamespace

    import modules.macro.mobs as mobs

    monkeypatch.setattr(mobs, "regularMobTypesInFields", {"clover": ["ladybug", "rhino_beetle"]})
    host = SimpleNamespace(setdat={"ladybug": True, "rhino_beetle": True}, bugRunAllows=lambda mob, field: True,
                           hasMobRespawned=lambda mob, field: True, chainKillHeld=lambda mob: mob == "ladybug")
    assert mobs.MobMixin.getRespawnedMobs(host, "clover") == ["rhino_beetle"]


@pytest.mark.parametrize("mode", ["normal", "field"])
def test_gathers_that_wait_for_a_conversion_run_when_nothing_else_can(monkeypatch, tmp_path, mode):
    """The startup conversion comes before the queue, and only a gather brings the next one, so this waited for good."""
    settings = _settings(["gather_rose"], {"gather_rose": {"after_convert": True}}, macro_mode=mode, cooldown_field="none")
    calls, sleeps, _ = _run(monkeypatch, tmp_path, settings, passes=4, stubs={"conversions": 1})
    assert calls == [ROSE] * 2
    assert len(sleeps) == 2  # one pass with nothing to do before each gather


def test_a_task_that_runs_every_pass_does_not_keep_a_waiting_gather_held(monkeypatch, tmp_path):
    settings = _settings(ORDER, {"gather_rose": {"after_convert": True}}, wealth_clock=False, cooldown_field="rose")
    calls, _, _ = _run(monkeypatch, tmp_path, settings, passes=4, stubs={"conversions": 1})
    assert calls == [HONEY, HONEY, ROSE, HONEY, HONEY, ROSE]


def test_a_collect_waits_again_once_a_held_gather_has_run(monkeypatch, tmp_path):
    rules = {"gather_rose": {"after_convert": True}, "collect_wealth_clock": {"after_convert": True}}
    settings = _settings(["gather_rose", "collect_wealth_clock"], rules, cooldown_field="none")
    calls, _, _ = _run(monkeypatch, tmp_path, settings, passes=2, stubs={"conversions": 1})
    assert calls == [ROSE]


def test_a_waiting_collect_does_not_hold_up_the_cooldown_field(monkeypatch, tmp_path):
    """It ran on every pass, so the pass never got to the cooldown gather that it waits for."""
    settings = _settings(["collect_honey_dispenser", "collect_wealth_clock"],
                         {"collect_wealth_clock": {"after_convert": True}}, fields_enabled=[False], cooldown_field="rose")
    calls, _, _ = _run(monkeypatch, tmp_path, settings, passes=3, stubs={"conversions": 1})
    assert CLOCK not in calls


def test_an_idle_pass_lets_a_waiting_collect_run_where_nothing_gathers(monkeypatch, tmp_path):
    rules = {"collect_wealth_clock": {"after_convert": True}}
    settings = _settings(["collect_wealth_clock"], rules, macro_mode="resources", cooldown_field="none")
    calls, _, _ = _run(monkeypatch, tmp_path, settings, passes=2, stubs={"conversions": 1})
    assert calls == [CLOCK]


def test_a_collect_still_waits_for_a_conversion_while_something_gathers(monkeypatch, tmp_path):
    settings = _settings(ORDER, {"collect_wealth_clock": {"after_convert": True}})
    calls, _, _ = _run(monkeypatch, tmp_path, settings, passes=3, stubs={"conversions": 1})
    assert calls == [HONEY, ROSE] * 3


def test_a_collect_that_gathers_keeps_other_tasks_waiting_for_a_conversion(monkeypatch, tmp_path):
    held = []

    def collect(self, name):
        self.noteWork("gather")  # GatherMixin.gather does this when Clover or a sprout task calls it
        held.append(self.taskHeld("collect_wealth_clock"))

    settings = _settings(["collect_honey_dispenser"], {"collect_wealth_clock": {"after_convert": True}},
                         fields_enabled=[False], cooldown_field="none")
    _run(monkeypatch, tmp_path, settings, passes=3, stubs={"conversions": 1, "collect": collect})
    assert held == [True] * 3


@pytest.mark.parametrize("mode", ["normal", "field"])
def test_roblox_is_kept_awake_while_every_field_is_held(monkeypatch, tmp_path, mode):
    clicks, clock = [], iter(range(1000, 10**6, 5))
    settings = _settings(["gather_rose"], {"gather_rose": {"when": "night"}}, macro_mode=mode, cooldown_field="none")
    calls, _, _ = _run(monkeypatch, tmp_path, settings, passes=20, hooks={
        "time": lambda: next(clock), "click": lambda: clicks.append(next(clock))})
    assert calls == [] and len(clicks) > 1
    assert all(later - earlier >= 60 for earlier, later in zip(clicks, clicks[1:]))


@pytest.mark.parametrize("mode", ["normal", "boost", "field"])
def test_duplicate_gathers_run_in_individual_priority_slots(monkeypatch, tmp_path, mode):
    settings = _settings(["slot:2", "collect_wealth_clock", "gather_rose"],
                         macro_mode=mode, fields=["rose", "rose", "rose"],
                         fields_enabled=[True, False, True],
                         fields_settings=[{"mins": 3}, {"mins": 5}, {"mins": 7}])
    minutes = []

    def gather(self, field, override, *args):
        minutes.append(override["mins"])

    def collect(self, name):
        minutes.append(name)

    _run(monkeypatch, tmp_path, settings, stubs={"gather": gather, "collect": collect})
    assert minutes == ([7, "wealth_clock", 3] if mode == "normal" else [7, 3])


def test_field_mode_gathers_what_is_on_when_the_order_names_only_a_field_that_is_off(monkeypatch, tmp_path):
    settings = _settings(["gather_clover"], macro_mode="field", fields=["rose", "clover", "sunflower"],
                         fields_enabled=[True, False, False])
    gathered = []
    _run(monkeypatch, tmp_path, settings, stubs={"gather": lambda self, field, *args: gathered.append(field)})
    assert gathered == ["rose"]


def test_separate_gather_slots_obey_field_rules(monkeypatch, tmp_path):
    settings = _settings(["gather_rose", "collect_wealth_clock", "slot:1"],
                         {"gather_rose": {"when": "night"}},
                         fields=["rose", "rose"], fields_enabled=[True, True])
    calls, _, _ = _run(monkeypatch, tmp_path, settings)
    assert calls == [CLOCK]


@pytest.mark.parametrize("mode", ["normal", "bug"])
def test_the_ant_challenge_waits_while_out_of_passes(monkeypatch, tmp_path, mode):
    """With no pass and the free dispenser off, every pass walked there again for nothing."""
    trips, backoff = [], {}

    def antChallenge(self):
        trips.append(1)
        backoff["ant_challenge"] = macro_loop.time.time()

    settings = {**_settings(["ant_challenge"], {}), "macro_mode": mode, "ant_challenge": True}
    _run(monkeypatch, tmp_path, settings, passes=3, stubs={"antChallenge": antChallenge, "questCollectBackoff": backoff})
    assert trips == [1]
    backoff["ant_challenge"] -= 30 * 60
    _run(monkeypatch, tmp_path, settings, stubs={"antChallenge": antChallenge, "questCollectBackoff": backoff})
    assert trips == [1, 1]
