"""Turning off single tasks of a Beesmas quest, to do them by hand."""
from types import SimpleNamespace

import pytest

from modules.misc import settingsManager
from modules.misc.macro_profile import MacroProfileStore, MacroProfileValidationError, _parse_setting
from modules.quest_planning import (BEESMAS_QUESTS, beesmas_quest_tasks, beesmas_task_key, blocked_beesmas_row,
                                    choose_quest_gather, load_quest_catalog, loot_tasks, make_quest_objectives,
                                    objective_allowed)
from test_planter_loop import _run_brown_bear_row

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


@pytest.mark.parametrize("value", ["pollen_white", {"a": 1}, [1]])
def test_only_a_list_of_tasks_can_be_saved(value):
    store = MacroProfileStore("/nonexistent-profiles-dir", settingsManager.getDefaultProfileSettings(),
                              settingsManager.getDefaultGeneralSettings(), settingsManager.loadDefaultFields(),
                              field_normalizer=settingsManager.normalizeFieldSettings)
    with pytest.raises(MacroProfileValidationError):
        store._validate("quest_beesmas_off_tasks", value, {}, {})
