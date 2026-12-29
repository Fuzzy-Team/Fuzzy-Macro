import re
from types import SimpleNamespace

import pytest

from modules.macro import vicious

ALL_FIELDS = ["pepper", "mountain top", "rose", "cactus", "spider"]


def search_route(monkeypatch, fields, announced_after=None):
    """Run the real Stinger Hunt route with stand-in movement."""
    monkeypatch.setattr(vicious, "sleep", lambda seconds: None)
    logs, paths = [], []

    class Macro(vicious.ViciousMixin):
        setdat = {}
        vicFields = fields
        keyboard = SimpleNamespace(press=lambda *_args: None)
        logger = SimpleNamespace(webhook=lambda title, text, *_args, **_kwargs: logs.append((title, text)))

        def viciousFightAnnouncedField(self):
            return True if announced_after is not None and len(paths) >= announced_after else None

        def runPath(self, path):
            paths.append(path)
            return True

        def detectViciousBee(self):
            return False

        def set_task_status(self, *_args, **_kwargs):
            pass

        def disableShiftLock(self):
            pass

    result = Macro().viciousSearchRoute()
    assert {title for title, _ in logs} == {"Stinger Hunt"}
    return result, [match.group(1) for match in (re.match(r"(.+): no Vicious Bee detected", text) for _, text in logs) if match]


def test_every_chosen_field_is_checked(monkeypatch):
    assert search_route(monkeypatch, ALL_FIELDS) == (False, ["Pepper", "Mountain Top", "Spider", "Cactus", "Cactus back", "Rose"])


def test_an_announced_bee_ends_the_search(monkeypatch):
    # Two paths in: Pepper is done and the macro is walking to Mountain Top.
    assert search_route(monkeypatch, ALL_FIELDS, announced_after=2) == (True, ["Pepper"])


def night_macro(status="incomplete", **settings):
    from modules.macro.quests import QuestMixin
    from modules.quest_planning import make_quest_objectives

    class Macro(vicious.ViciousMixin, QuestMixin):
        setdat = {"stinger_hunt": False, "panda_bear_quest": True, **settings}
        vicFields, night, huntedThisNight = ["rose"], True, False
        questItemUses, questItemShort = {}, {}
        questObservations = {"panda bear": make_quest_objectives("panda bear", "panda bear's snowbear", ["vicious_5"], [status])}

    return Macro()


@pytest.mark.parametrize("mode", ["normal", "quest"])
def test_a_quest_for_vicious_bees_hunts_with_the_task_off(mode):
    macro = night_macro(macro_mode=mode)
    assert macro.stingerHuntDue() and macro.setdat["stinger_hunt"] is False
    macro.huntedThisNight = True
    assert not macro.stingerHuntDue()  # one hunt a night
    macro.night = macro.huntedThisNight = False
    assert not macro.stingerHuntDue()


@pytest.mark.parametrize("status, settings", [
    ("complete", {}),
    ("unknown", {}),
    ("incomplete", {"quest_stinger_hunt": False}),
    ("incomplete", {"panda_bear_quest": False}),
    ("incomplete", {"macro_mode": "alt"}),
    ("incomplete", {"macro_mode": "boost"}),
    ("complete", {"macro_mode": "quest", "stinger_hunt": True}),
])
def test_no_hunt_when_no_quest_needs_one(status, settings):
    assert not night_macro(status, **settings).stingerHuntDue()


def test_the_task_still_hunts_without_a_quest():
    assert night_macro("complete", stinger_hunt=True).stingerHuntDue()
