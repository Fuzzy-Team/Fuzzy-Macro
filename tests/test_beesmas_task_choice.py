"""Turning off single tasks of a Beesmas quest, to do them by hand."""
import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from modules.macro import gather, quests
from modules.misc import settingsManager
from modules import macro_loop
from modules.misc.macro_profile import MacroProfileStore, MacroProfileValidationError, _parse_setting
from modules.quest_planning import (BEESMAS_QUESTS, beesmas_quest_task_keys, beesmas_quest_tasks, beesmas_task_key,
                                    blocked_beesmas_row, choose_quest_gather, load_quest_catalog, loot_tasks,
                                    make_quest_objectives, objective_allowed)
from test_planter_loop import _run_brown_bear_row, _run_passes

SPIRIT = "spirit bear's galentine's shrine"
STOCKINGS = "brown bear's stockings"
FIELD_SETTINGS = {field: {"shape": "cornerxe_snake", "goo": True} for field in ("rose", "spider", "pine tree")}


def rows(giver, title, statuses=None):
    actions = load_quest_catalog()[giver][title]
    return make_quest_objectives(giver, title, actions, statuses or ["incomplete"] * len(actions))


def settings(off=(), **extra):
    return {**settingsManager.getDefaultProfileSettings(), "bees": 50, "spirit_bear_quest": True,
            "quest_use_jelly_beans": True, "quest_donate_wind_shrine": True, "quest_play_memory_match": True,
            "quest_beesmas_off_tasks": [beesmas_task_key(SPIRIT, action) for action in off], **extra}


def test_spirit_bear_with_only_the_petal_task_on():
    objectives = rows("spirit bear", SPIRIT)
    chosen = settings(off=[row["action"] for row in objectives if row["kind"] != "gatherpetal"])
    assert [row["action"] for row in objectives if objective_allowed(row, chosen)] == ["gatherpetal_white"]
    selected = choose_quest_gather(objectives, chosen, FIELD_SETTINGS)
    assert [row["action"] for row in selected["objectives"]] == ["gatherpetal_white"]


def test_a_task_choice_does_not_touch_a_normal_quest():
    off = settings(off=["gatherpetal_white", "pollen_white"])
    for action in ("gatherpetal_white", "pollen_white"):
        normal, = make_quest_objectives("spirit bear", "spirit research", [action], ["incomplete"])
        assert objective_allowed(normal, off)
        assert not blocked_beesmas_row(normal, off, FIELD_SETTINGS)


def test_a_task_turned_off_brings_no_drop_source():
    row = next(row for row in rows("brown bear", STOCKINGS) if row["action"] == "loot_5_field dice")
    chosen = {"spider": True, "spider_loot": True, "quest_blender_item": "field dice"}
    assert loot_tasks(row, chosen)
    assert loot_tasks(row, {**chosen, "quest_beesmas_off_tasks": [beesmas_task_key(STOCKINGS, row["action"])]}) == []


def test_every_beesmas_task_has_its_own_key():
    catalog = load_quest_catalog()
    keys = [beesmas_task_key(title, action) for quests in catalog.values() for title, actions in quests.items()
            if title in BEESMAS_QUESTS for action in actions]
    assert len(keys) == len(set(keys))


def test_the_task_list_says_what_each_task_needs():
    quests = beesmas_quest_tasks({**settings(), "quest_use_jelly_beans": False,
                                  "quest_beesmas_off_tasks": [beesmas_task_key(SPIRIT, "pollen_white")]},
                                 {"rose": {"goo": False}})
    assert len(quests) == len(BEESMAS_QUESTS)
    spirit = next(quest for quest in quests if quest["giver"] == "Spirit Bear")
    assert spirit["title"] == "Spirit Bear's Galentine's Shrine"
    tasks = {task["label"]: task for task in spirit["tasks"]}
    assert not tasks["Collect White Pollen"]["on"]
    assert tasks["Catch White Bloom Petals"]["need"] is None
    assert tasks["Use 400 Jelly Beans"]["need"] == "Needs Jelly Beans on in Quest Items"
    assert tasks["Collect Goo in Rose"]["need"] == "Needs goo on for the Rose field"
    assert tasks["Grow A Rosebud To Level 10"]["manual"]


@pytest.mark.parametrize("mode", ["normal", "quest"])
@pytest.mark.parametrize("action", ["gather_clover", "collect_sprouts", "kill_5_spider", "loot_5_field dice"])
def test_a_quest_with_only_turned_off_tasks_left_is_not_worked_on(monkeypatch, tmp_path, mode, action):
    work = []
    _run_brown_bear_row(monkeypatch, tmp_path, action, mode, {
        "task_priority_order": ["quest_brown_bear"], "quest_blender_item": "field dice", "sprouts_enable": True,
        "quest_beesmas_off_tasks": [beesmas_task_key(STOCKINGS, action)],
    }, getNewQuest=lambda self, *_args: work.append("visit"), gather=lambda self, *_args: work.append("gather"),
        killMob=lambda self, *_args: work.append("kill"), blender=lambda self, *_args: work.append("craft"),
        collectSprouts=lambda self: work.append("sprouts"), sproutBeansReady=lambda self: True,
        hasMobRespawned=lambda self, *_args: True)
    assert work == []


@pytest.mark.parametrize("mode", ["normal", "quest"])
def test_a_quest_is_handed_in_once_its_turned_off_tasks_are_done_by_hand(monkeypatch, tmp_path, mode):
    visits = []
    done = make_quest_objectives("brown bear", STOCKINGS, ["gather_clover"], ["complete"])

    def findQuest(self, name, **_kwargs):
        self.questCards[name], self.questObservations[name] = {True: []}, done
        return []

    _run_brown_bear_row(monkeypatch, tmp_path, "gather_clover", mode, {
        "task_priority_order": ["quest_brown_bear"],
        "quest_beesmas_off_tasks": [beesmas_task_key(STOCKINGS, "gather_clover")],
    }, findQuest=findQuest, pendingQuestRows=lambda self, name: [],
        getNewQuest=lambda self, giver, submit: visits.append(submit),
        hourlyReport=SimpleNamespace(addHourlyStat=lambda *_args: None))
    assert visits and visits[0] is True


def test_an_older_profile_has_every_task_on():
    defaults = settingsManager.getDefaultProfileSettings()
    assert defaults["quest_beesmas_off_tasks"] == []
    assert all(task["on"] for quest in beesmas_quest_tasks({}, {}) for task in quest["tasks"])
    saved = [beesmas_task_key(SPIRIT, "pollen_white")]
    assert _parse_setting(str(saved), []) == (saved, False)


def test_the_quest_watch_skips_a_fight_only_a_turned_off_task_still_wants():
    done, = make_quest_objectives("panda bear", "spider slayer 2", ["kill_5_spider"], ["complete"])
    snowbear, = make_quest_objectives("panda bear", "panda bear's snowbear", ["kill_5_spider"], ["incomplete"])
    macro = quests.QuestMixin()
    macro.setdat = {"quest_progress_watch": True,
                    "quest_beesmas_off_tasks": [beesmas_task_key(snowbear["title"], snowbear["action"])]}
    macro.questTaskWatchers = {"kill_spider": [("panda bear", "kill_5_spider")]}
    macro.questObservations = {"panda bear": [done, snowbear]}
    macro.completedQuestWatchObjectives, macro.completedQuestWatchTasks = set(), set()
    macro.deferredQuestObjectives = set()
    macro.findQuest = lambda *_args, **_kwargs: []
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None
    assert macro.startQuestTaskWatch("kill_spider") == {"skip_task": True, "task": "kill_spider"}


def test_a_fought_mob_stops_interrupting_when_only_a_turned_off_task_wants_it(monkeypatch):
    done, = make_quest_objectives("panda bear", "spider slayer 2", ["kill_5_spider"], ["complete"])
    snowbear, = make_quest_objectives("panda bear", "panda bear's snowbear", ["kill_5_spider"], ["incomplete"])
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    macro = gather.GatherMixin()
    macro.setdat = {"quest_beesmas_off_tasks": [beesmas_task_key(snowbear["title"], snowbear["action"])]}
    macro.questGatherInterruptMobs = {"panda bear": {"spider"}}
    macro.questObservations = {"panda bear": [done, snowbear]}
    macro.findQuest = lambda *_args, **_kwargs: ["kill_5_spider"]
    macro.hasMobRespawned = lambda *_args: True
    macro.killMob = macro.reset = lambda *_args, **_kwargs: None
    macro.killReadyQuestMobs([("spider", "spider")])
    assert macro.questGatherInterruptMobs == {"panda bear": set()}


@pytest.mark.parametrize("cooldown_field", ["none", "rose"])
@pytest.mark.parametrize("mode", ["normal", "quest"])
def test_a_task_done_by_hand_while_nothing_else_runs_is_seen(monkeypatch, tmp_path, mode, cooldown_field):
    start = time.time()
    now, visits = [start], []
    rows_left = make_quest_objectives("brown bear", STOCKINGS, ["gather_clover"], ["incomplete"])
    rows_done = make_quest_objectives("brown bear", STOCKINGS, ["gather_clover"], ["complete"])

    def findQuest(self, name, **_kwargs):
        left = [] if now[0] - start >= 600 else ["gather_clover"]
        self.questCards[name], self.questObservations[name] = {True: left}, rows_left if left else rows_done
        return left

    def nextPass(self):
        now[0] += 400
        return False

    def gather(self, _field, _settings, _objective, stopWhen):
        self._loadedProfile = {"profile": "p", "settings": {}, "fields": {}}
        assert not stopWhen()
        now[0] += 600
        assert stopWhen()

    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile",
                        lambda: {"profile": "p", "settings": {}, "fields": {}})
    _run_brown_bear_row(monkeypatch, tmp_path, "gather_clover", mode, {
        "task_priority_order": ["quest_brown_bear"], "cooldown_field": cooldown_field,
        "quest_beesmas_off_tasks": [beesmas_task_key(STOCKINGS, "gather_clover")],
    }, now=now, findQuest=findQuest, checkAndReloadSettings=nextPass, gather=gather,
        timingSnapshot=lambda self: nullcontext(),
        # at the hive, so idling doesn't reset, which would count as work and reread anyway
        location=property(lambda self: "spawn", lambda self, _value: None),
        captureQuestScreenshots=lambda self, **_kwargs: self.fieldSettings.update(rose={}) or [],
        pendingQuestRows=lambda self, name: self.questCards[name][True],
        getNewQuest=lambda self, giver, submit: visits.append(submit),
        hourlyReport=SimpleNamespace(addHourlyStat=lambda *_args: None))
    assert visits and all(visits)


@pytest.mark.parametrize("missed, visited", [((1,), False), ((1, 3), False), ((1, 2), True)])
def test_one_missed_reread_does_not_send_the_macro_to_the_giver(monkeypatch, tmp_path, missed, visited):
    now, steps, reads, visits = [time.time()], [1, 700] * 9, [], []
    rows = make_quest_objectives("brown bear", STOCKINGS, ["gather_clover"], ["incomplete"])

    def findQuest(self, name, **_kwargs):
        seen = len(reads) not in missed
        reads.append(now[0])
        self.questCards[name] = {True: ["gather_clover"] if seen else None}
        self.questObservations[name] = rows if seen else None
        return self.questCards[name][True]

    def nextPass(self):
        now[0] += steps.pop()  # the read is reused on every other pass
        return False

    _run_brown_bear_row(monkeypatch, tmp_path, "gather_clover", "quest", {
        "quest_beesmas_off_tasks": [beesmas_task_key(STOCKINGS, "gather_clover")],
    }, passes=9, now=now, findQuest=findQuest, checkAndReloadSettings=nextPass,
        location=property(lambda self: "spawn", lambda self, _value: None),
        pendingQuestRows=lambda self, name: self.questCards[name][True],
        getNewQuest=lambda self, giver, submit: visits.append(giver) or ["gather_clover"])
    assert len(reads) > max(missed)
    assert bool(visits) is visited


def test_an_import_skips_tasks_that_are_not_a_list():
    skipped = []
    saved = [beesmas_task_key(SPIRIT, "pollen_white")]
    assert settingsManager._checkImportedSettings({"quest_beesmas_off_tasks": "pollen_white"}, skipped) == {}
    assert skipped
    assert settingsManager._checkImportedSettings({"quest_beesmas_off_tasks": saved}, []) == {
        "quest_beesmas_off_tasks": saved}


def test_the_hints_name_what_blocks_a_task():
    def need(extra, label):
        quests_ = beesmas_quest_tasks(settings(**extra), {"rose": {"goo": True}})
        return next(task["need"] for quest in quests_ for task in quest["tasks"] if task["label"] == label)

    goo = {"quest_objective_gathergoo_rose_goo": "off"}
    assert need(goo, "Collect Goo in Rose") == "Needs Use Goo set to On for this objective in Objectives"
    fields = {"stinger_" + field: False for field in ("pepper", "mountain_top", "rose", "cactus", "spider")}
    assert need(fields, "Defeat 5 Vicious Bees") == "Needs a Stinger Hunt field on"
    assert need({**fields, "stinger_rose": True}, "Defeat 5 Vicious Bees") is None


@pytest.mark.parametrize("value", ["pollen_white", {"a": 1}, [1]])
def test_only_a_list_of_tasks_can_be_saved(value):
    store = MacroProfileStore("/nonexistent-profiles-dir", settingsManager.getDefaultProfileSettings(),
                              settingsManager.getDefaultGeneralSettings(), settingsManager.loadDefaultFields(),
                              field_normalizer=settingsManager.normalizeFieldSettings)
    with pytest.raises(MacroProfileValidationError):
        store._validate("quest_beesmas_off_tasks", value, {}, {})


ONETT_LID_ART = "onett's yard art on the lid"
SCIENCE_LIGHTS = "science bear's beesmas lights"


def _run_onett_case(monkeypatch, tmp_path, *, only_beesmas, beesmas_statuses, normal_rows=(), passes=3, **methods):
    """only_beesmas can be a function, for a setting that changes during the run."""
    only_beesmas_now = only_beesmas if callable(only_beesmas) else lambda: only_beesmas
    saved, notices, gathered = [], [], []
    beesmas_actions = load_quest_catalog()["onett"][ONETT_LID_ART]
    beesmas_objs = make_quest_objectives("onett", ONETT_LID_ART, beesmas_actions, beesmas_statuses)
    normal_objs = list(normal_rows)
    settings_ = {
        **settingsManager.getDefaultProfileSettings(),
        "fields_enabled": [False],
        "bees": 50,
        "onett_quest": True,
        "quest_beesmas": True,
        "quest_only_beesmas": only_beesmas_now(),
        "macro_mode": "quest",
        "task_priority_order": ["quest_onett"],
    }
    finds = []

    def findQuest(self, name, **_kwargs):
        finds.append(name)
        beesmas_skipped = name in getattr(self, "skippedBeesmasQuests", ())
        if beesmas_skipped and only_beesmas_now():
            return None
        kept = [] if beesmas_skipped else beesmas_objs
        self.questObservations[name] = (normal_objs + kept) or None
        self.questCards[name] = {}
        if normal_objs:
            self.questCards[name][False] = [r["action"] for r in normal_objs if r["status"] != "complete"]
        if not beesmas_skipped:
            self.questCards[name][True] = [r["action"] for r in beesmas_objs if r["status"] != "complete"]
        return [r["action"] for r in (normal_objs + kept) if r["status"] != "complete"]

    def start(self):
        self.manualQuestNotices, self.questItemShort, self.questCollectBackoff = {}, {}, {}
        self.skippedBeesmasQuests = set()
        self.questMenuOpen = False
        self._loadedProfile = {"profile": "scanned", "settings": dict(settings_)}
        self.logger = SimpleNamespace(
            webhook=lambda title, body, *args, **kwargs: notices.append((title, body)),
            log=lambda *args, **kwargs: None,
        )
        self.hourlyReport = SimpleNamespace(addHourlyStat=lambda *_args: None)
        self.fieldSettings = {"mountain top": {"shape": "cornerxe_snake"}}

    monkeypatch.setattr(macro_loop.settingsManager, "addToProfileList", lambda *change: saved.append(change))
    _run_passes(monkeypatch, tmp_path, settings_, passes, {},
                start=start, findQuest=findQuest,
                questFieldSettings=lambda self: self.fieldSettings,
                pendingQuestRows=lambda self, name: [r["action"] for r in (self.questObservations.get(name) or []) if r["status"] != "complete"],
                getNewQuest=lambda self, *_args: None,
                captureQuestScreenshots=lambda self, **_kwargs: [],
                questItemIsShort=lambda self, row: False,
                questItemsLeft=lambda self, row: 0,
                pendingQuestObjectives=lambda self, kind: [
                    row for rows in self.questObservations.values() if rows
                    for row in rows if row["kind"] == kind and row["status"] != "complete"
                ],
                questWantsCollect=lambda self, name: False,
                directPath=lambda self, *_args: False,
                noteWork=lambda self, *_args: None,
                gather=lambda self, field, *_args: gathered.append(field),
                onlyBeesmasQuests=lambda self, giver: only_beesmas_now() and giver != "polar bear",
                doesBeesmasQuests=lambda self: True, **methods)
    return saved, notices, gathered, finds


def test_beesmas_quest_with_only_manual_tasks_left_is_auto_disabled(monkeypatch, tmp_path):
    actions = load_quest_catalog()["onett"][ONETT_LID_ART]
    statuses = ["complete" if not a.startswith("manual_") else "incomplete" for a in actions]
    saved, notices, gathered, finds = _run_onett_case(
        monkeypatch, tmp_path, only_beesmas=True, beesmas_statuses=statuses, passes=3)
    expected_keys = beesmas_quest_task_keys("onett", ONETT_LID_ART)
    assert expected_keys and saved == [("scanned", "quest_beesmas_off_tasks", expected_keys)]
    assert gathered == []
    assert len(finds) == 1
    assert len(notices) == 1
    assert "Only manual tasks left. Disabled this Beesmas quest:" in notices[0][1]
    assert "Catch 250 Lobs" in notices[0][1]


def test_auto_disabling_beesmas_quest_keeps_normal_quest_running(monkeypatch, tmp_path):
    actions = load_quest_catalog()["onett"][ONETT_LID_ART]
    statuses = ["complete" if not a.startswith("manual_") else "incomplete" for a in actions]
    normal = make_quest_objectives("onett", "star journey 1", ["gather_mountain top"], ["incomplete"])
    saved, notices, gathered, _finds = _run_onett_case(
        monkeypatch, tmp_path, only_beesmas=False, beesmas_statuses=statuses, normal_rows=normal, passes=2)
    assert saved == [("scanned", "quest_beesmas_off_tasks", beesmas_quest_task_keys("onett", ONETT_LID_ART))]
    assert "mountain top" in gathered
    assert [title for title, body in notices if "Disabled this Beesmas quest" in body] == [
        "Onett - Onett's Yard Art On The Lid"
    ]


def test_turning_off_only_beesmas_brings_the_giver_back(monkeypatch, tmp_path):
    actions = load_quest_catalog()["onett"][ONETT_LID_ART]
    statuses = ["complete" if not a.startswith("manual_") else "incomplete" for a in actions]
    normal = make_quest_objectives("onett", "star journey 1", ["gather_mountain top"], ["incomplete"])
    checks = []

    def reload_settings(self):
        checks.append(True)
        return len(checks) == 3  # the switch goes off before the third pass

    _saved, _notices, gathered, finds = _run_onett_case(
        monkeypatch, tmp_path, only_beesmas=lambda: len(checks) < 3, beesmas_statuses=statuses,
        normal_rows=normal, passes=4, checkAndReloadSettings=reload_settings)
    assert len(finds) >= 2
    assert "mountain top" in gathered


def test_switching_tasks_off_keeps_newer_edits_and_the_other_profile(monkeypatch, tmp_path):
    store = MacroProfileStore(str(tmp_path), settingsManager.getDefaultProfileSettings(),
                              settingsManager.getDefaultGeneralSettings(), settingsManager.loadDefaultFields(),
                              field_normalizer=settingsManager.normalizeFieldSettings)
    monkeypatch.setattr(settingsManager, "_getMacroProfileStore", lambda: store)
    keys = beesmas_quest_task_keys("onett", ONETT_LID_ART)
    for name in ("scanned", "selected"):
        (tmp_path / name).mkdir()
        for filename, values in ((store.PROFILE_FILE, settingsManager.getDefaultProfileSettings()),
                                 (store.GENERAL_FILE, settingsManager.getDefaultGeneralSettings())):
            settingsManager.saveDict(str(tmp_path / name / filename), values)
    store.apply_change("scanned", "profile", "quest_beesmas_off_tasks", ["edited later", keys[0]])
    before = (tmp_path / "selected" / store.PROFILE_FILE).read_text()

    settingsManager.addToProfileList("scanned", "quest_beesmas_off_tasks", keys)

    saved = settingsManager.readSettingsFile(str(tmp_path / "scanned" / store.PROFILE_FILE))
    assert saved["quest_beesmas_off_tasks"] == ["edited later"] + keys
    assert (tmp_path / "selected" / store.PROFILE_FILE).read_text() == before


@pytest.mark.parametrize("kind", ["unknown", "incomplete_macro", "all_complete"])
def test_beesmas_quest_is_not_disabled_unless_only_known_manual_tasks_remain(monkeypatch, tmp_path, kind):
    actions = load_quest_catalog()["onett"][ONETT_LID_ART]
    if kind == "all_complete":
        statuses = ["complete"] * len(actions)
    else:
        statuses = ["complete" if not a.startswith("manual_") else "incomplete" for a in actions]
        first_macro = next(i for i, a in enumerate(actions) if not a.startswith("manual_"))
        statuses[first_macro] = "unknown" if kind == "unknown" else "incomplete"
    saved, notices, _gathered, _finds = _run_onett_case(
        monkeypatch, tmp_path, only_beesmas=True, beesmas_statuses=statuses, passes=1)
    assert saved == []
    assert not any("Disabled this Beesmas quest" in body for _, body in notices)


def test_find_quest_skips_auto_disabled_beesmas_card():
    macro = quests.QuestMixin()
    macro.setdat = {"quest_beesmas": True, "quest_only_beesmas": True}
    macro.beesmasOn = lambda: True
    macro.skippedBeesmasQuests = {"onett"}
    macro.questCards = {"onett": {True: ["manual_catch 250 lobs"]}}
    macro.questObservations = {"onett": make_quest_objectives("onett", ONETT_LID_ART, ["manual_catch 250 lobs"], ["incomplete"])}
    macro.readQuestCard = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("should not read"))
    assert macro.findQuest("onett") is None
    assert macro.questCards["onett"] == {}
    assert macro.questObservations["onett"] is None


def test_all_manual_beesmas_quest_skips_without_saving_empty_task_list(monkeypatch, tmp_path):
    actions = load_quest_catalog()["science bear"][SCIENCE_LIGHTS]
    assert beesmas_quest_task_keys("science bear", SCIENCE_LIGHTS) == []
    rows_ = make_quest_objectives("science bear", SCIENCE_LIGHTS, actions, ["incomplete"] * len(actions))
    saved, notices, finds = [], [], []
    settings_ = {
        **settingsManager.getDefaultProfileSettings(), "fields_enabled": [False], "bees": 50,
        "science_bear_quest": True, "quest_beesmas": True, "quest_only_beesmas": True,
        "macro_mode": "quest", "task_priority_order": ["quest_science_bear"],
    }

    def findQuest(self, name, **_kwargs):
        finds.append(name)
        if name in getattr(self, "skippedBeesmasQuests", ()):
            return None
        self.questObservations[name] = rows_
        self.questCards[name] = {True: [r["action"] for r in rows_]}
        return [r["action"] for r in rows_]

    def start(self):
        self.manualQuestNotices, self.questItemShort, self.questCollectBackoff = {}, {}, {}
        self.skippedBeesmasQuests = set()
        self.questMenuOpen = False
        self._loadedProfile = {"profile": "scanned", "settings": dict(settings_)}
        self.logger = SimpleNamespace(
            webhook=lambda title, body, *args, **kwargs: notices.append((title, body)),
            log=lambda *args, **kwargs: None,
        )

    monkeypatch.setattr(macro_loop.settingsManager, "addToProfileList", lambda *change: saved.append(change))
    _run_passes(monkeypatch, tmp_path, settings_, 3, {},
                start=start, findQuest=findQuest,
                pendingQuestRows=lambda self, name: [r["action"] for r in (self.questObservations.get(name) or []) if r["status"] != "complete"],
                getNewQuest=lambda self, *_args: None,
                captureQuestScreenshots=lambda self, **_kwargs: [],
                questItemIsShort=lambda self, row: False,
                questItemsLeft=lambda self, row: 0,
                pendingQuestObjectives=lambda self, kind: [
                    row for rows in self.questObservations.values() if rows
                    for row in rows if row["kind"] == kind and row["status"] != "complete"
                ],
                questWantsCollect=lambda self, name: False,
                directPath=lambda self, *_args: False,
                noteWork=lambda self, *_args: None,
                onlyBeesmasQuests=lambda self, giver: True,
                doesBeesmasQuests=lambda self: True)
    assert saved == []
    assert len(finds) == 1
    assert len(notices) == 1
    assert "Disabled this Beesmas quest:" in notices[0][1]
