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


@pytest.mark.parametrize("remaining, defeated, huntsAgain", [(1, True, False), (2, True, True), (None, True, False), (1, False, True)])
def test_a_defeat_counts_before_the_quest_log_is_read_again(monkeypatch, remaining, defeated, huntsAgain):
    monkeypatch.setattr(vicious, "is_stopped", lambda: True)
    macro = night_macro()
    macro.questItemUses = {}
    macro.questObservations["panda bear"][0]["remaining"] = remaining
    macro.location = "spawn"
    macro.set_task_status = lambda *_args, **_kwargs: None
    macro._loadViciousModel = lambda: None
    macro.viciousSearchRoute = lambda: defeated
    macro.hourlyReport = SimpleNamespace(addHourlyStat=lambda *_args: None)
    macro.reset = lambda **_kwargs: True
    macro.stingerHunt()
    macro.huntedThisNight = False  # the next night
    assert macro.stingerHuntDue() is huntsAgain


def clover_macro(monkeypatch, warnAfter=None, field="clover", seenAtEnd=False):
    """Run the real Clover sweep, tracking where the walks leave the player, in tiles from the middle."""
    monkeypatch.setattr(vicious, "sleep", lambda seconds: None)

    class Macro(vicious.ViciousMixin):
        setdat = {}
        vicFields = ["clover"]
        logger = SimpleNamespace(webhook=lambda *_args, **_kwargs: None)
        x = y = walks = 0
        farthest = 0
        fought = None
        visited = []

        def viciousWalk(self, key, tiles):
            dx, dy = {"w": (0, 1), "s": (0, -1), "d": (1, 0), "a": (-1, 0)}[key]
            self.x, self.y = self.x + dx * tiles, self.y + dy * tiles
            self.farthest = max(self.farthest, abs(self.x), abs(self.y))
            self.visited.append((round(self.x, 3), round(self.y, 3)))
            self.walks += 1
            if self.walks == warnAfter:
                self._viciousAttackTarget = (field, 0)

        def viciousFight(self):
            self.fought = (round(self.x, 3), round(self.y, 3))
            return True

        def viciousFightAnnouncedField(self):
            target, self._viciousAttackTarget = getattr(self, "_viciousAttackTarget", None), None
            if target is None:
                return None
            self.fought = target[0]
            return True

        def checkIfVicSummoned(self):
            return seenAtEnd

        def goToField(self, *_args, **_kwargs):
            return True

        reset = viciousTravel = goToField
        set_task_status = ensure_shift_lock_off = viciousResetCamera = viciousActivateChat = viciousReportFight = lambda self, *_args, **_kwargs: None
        checkPauseAndWait = lambda self: False
        _viciousAnnouncementCounts = lambda self: {}

    macro = Macro()
    return macro, macro.viciousSearchRoute()


def test_clover_sweep_covers_the_field_and_stays_inside(monkeypatch):
    macro, result = clover_macro(monkeypatch)
    assert result is False and macro.fought is None
    half = vicious.CLOVER_SWEEP_HALF
    assert macro.farthest == pytest.approx(half)
    assert (macro.x, macro.y) == pytest.approx((half, half))
    assert {x for x, y in macro.visited if y in (half, -half)} >= {-half + i * 2.75 for i in range(9)}


def test_a_warning_stops_the_clover_sweep_and_fights_from_the_middle(monkeypatch):
    macro, result = clover_macro(monkeypatch, warnAfter=20)
    assert result is True and macro.fought == (0, 0)
    assert macro.walks <= 22  # the piece being walked and the two back to the middle


def test_a_warning_for_another_field_leaves_clover(monkeypatch):
    macro, result = clover_macro(monkeypatch, warnAfter=5, field="rose")
    assert result is True and macro.fought == "rose" and macro.walks == 5


def test_a_warning_still_on_screen_after_the_sweep_is_fought(monkeypatch):
    macro, result = clover_macro(monkeypatch, seenAtEnd=True)
    assert result is True and macro.fought == (0, 0)


def test_clover_is_checked_after_the_other_fields(monkeypatch):
    monkeypatch.setattr(vicious.ViciousMixin, "viciousSearchClover", lambda self: True, raising=False)
    result, checked = search_route(monkeypatch, ALL_FIELDS + ["clover"])
    assert result is True and checked[-1] == "Rose"
