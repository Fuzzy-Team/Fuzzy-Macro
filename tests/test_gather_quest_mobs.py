import ast
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.macro import gather

SOURCE = Path(gather.__file__).read_text(encoding="utf-8")


def end_of_gather(owner, returnType, walkToHive, readyAt):
    """Run the real quest mob and death checks and everything gather() does after its loop, without a field."""
    function = next(node for node in ast.walk(ast.parse(SOURCE)) if isinstance(node, ast.FunctionDef) and node.name == "gather")
    checks = sorted((node for node in ast.walk(function) if isinstance(node, ast.If)
                     and ast.unparse(node.test) in ("respawnedQuestMobs and (not self.died)", "self.died")),
                    key=lambda node: node.lineno)
    assert len(checks) == 2
    checks[1].orelse = []  # the other reasons to end a gather
    interrupted = next(index for index, node in enumerate(function.body)
                       if isinstance(node, ast.If) and ast.unparse(node.test) == "keepGathering")
    after = [node for node in function.body[interrupted:]
             if not (isinstance(node, ast.FunctionDef) and node.name == "walkToHive")]
    code = "\n".join(["def run():", "    keepGathering, readyQuestMobs = True, []", "    while True:",
                      *(textwrap.indent(ast.unparse(node), " " * 8) for node in checks), "        break",
                      *(textwrap.indent(ast.unparse(node), " " * 4) for node in after)])
    namespace = dict(vars(gather), self=owner, returnType=returnType, walkToHive=walkToHive,
                     respawnedQuestMobs=readyAt, stopGather=lambda: owner.events.append("stop gather"),
                     honeyWreathPending=False, endedForBalloon=False, endedForFullBag=False,
                     isHiveHubField=False, isSproutGather=False, patternRunner=SimpleNamespace(active_pattern="e_lol"))
    exec(code, namespace)
    namespace["run"]()


def macro(monkeypatch, **settings):
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    owner = gather.GatherMixin()
    owner.events = events = []
    owner.setdat, owner.died, owner.lastConvertTime = settings, False, time.time()
    owner.finishedPattern = None
    owner.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    owner.questGatherInterruptMobs = {"polar bear": {"ladybug"}}
    owner.isBalloonEveryDue = lambda: False
    owner.getBackpack = lambda: 60
    owner.clear_task_status = lambda: None
    monkeypatch.setattr(gather.time, "sleep", lambda seconds: None)
    owner.reset = lambda convert=True, **kwargs: events.append(("reset", convert)) or True
    owner.hasMobRespawned = lambda mob, field: True
    owner.location, owner.serverGeneration, owner.conversions = "spawn", 4, 3
    def kill(mob, field):
        events.append(("kill", mob, field))
        owner.location = field
    owner.killMob = kill
    owner.findQuest = lambda giver, **kwargs: events.append(("read", giver)) or []
    return owner, events


LADYBUGS = [("ladybug", "strawberry"), ("ladybug", "clover")]
FIGHT = [("kill", "ladybug", "strawberry"), ("kill", "ladybug", "clover"), ("read", "polar bear"), ("reset", False)]


@pytest.mark.parametrize("returnType, trip", [("walk", "walk home"), ("reset", ("reset", True))])
def test_quest_mobs_wait_until_the_pollen_is_converted(monkeypatch, returnType, trip):
    owner, events = macro(monkeypatch)
    def walk_home(convertAtHive=True):
        assert convertAtHive
        events.append("walk home")
        return True
    end_of_gather(owner, returnType, walk_home, LADYBUGS)
    assert events == ["stop gather", trip, *FIGHT]
    assert owner.questGatherInterruptMobs == {"polar bear": set()}  # a finished quest stops interrupting
    assert owner.finishedPattern is None  # the gather was cut short, so Compare Patterns leaves it out


def test_a_stop_on_the_way_home_skips_the_fight(monkeypatch):
    owner, events = macro(monkeypatch)
    def stopped_at_the_hive():
        monkeypatch.setattr(gather, "is_stopped", lambda: True)
        return True
    end_of_gather(owner, "walk", stopped_at_the_hive, LADYBUGS)
    assert events == ["stop gather"]


@pytest.mark.parametrize("returnType", ["walk", "reset", "rejoin", "whirligig"])
def test_a_failed_trip_home_leaves_the_fight_for_the_next_pass(monkeypatch, returnType):
    owner, events = macro(monkeypatch)
    owner.reset = owner.rejoin = lambda *args, **kwargs: False
    owner.useItemInInventory = lambda item: True
    owner._tryConvert = lambda **kwargs: False  # a conversion that timed out and could not rejoin
    end_of_gather(owner, returnType, lambda **kwargs: False, LADYBUGS)
    assert events == ["stop gather"]
    assert owner.questGatherInterruptMobs == {"polar bear": {"ladybug"}}


@pytest.mark.parametrize("returnType", ["walk", "reset", "rejoin", "whirligig"])
@pytest.mark.parametrize("converted", [True, False])
def test_a_trip_home_that_rejoined_only_counts_once_the_pollen_is_converted(monkeypatch, returnType, converted):
    owner, events = macro(monkeypatch)
    def trip(*args, **kwargs):  # reports success even when the conversion after the rejoin lost the server again
        owner.serverGeneration += 1
        owner.conversions += converted
        return True
    owner.killReadyQuestMobs = lambda mobs: events.append("fight")
    owner.useItemInInventory = lambda item: True
    owner.rejoin = owner._tryConvert = trip
    if returnType == "reset":
        owner.reset = trip
    end_of_gather(owner, returnType, trip, LADYBUGS)
    assert ("fight" in events) == converted


def test_a_dead_player_resets_instead_of_walking_home_or_fighting(monkeypatch):
    owner, events = macro(monkeypatch)
    owner.died = True
    end_of_gather(owner, "walk", lambda **kwargs: events.append("walk home"), LADYBUGS)
    assert events == ["stop gather", ("reset", True)]


def test_mobs_killed_on_the_way_are_not_visited_again(monkeypatch):
    owner, events = macro(monkeypatch)
    owner.hasMobRespawned = lambda mob, field: field == "clover"
    owner.killReadyQuestMobs(LADYBUGS)
    assert events == FIGHT[1:]


def test_no_ready_mobs_left_means_no_extra_reset(monkeypatch):
    owner, events = macro(monkeypatch)
    owner.hasMobRespawned = lambda mob, field: False
    owner.killReadyQuestMobs(LADYBUGS)
    assert events == [("read", "polar bear")]


def test_a_failed_trip_to_the_mob_still_returns_to_the_hive(monkeypatch):
    owner, events = macro(monkeypatch)
    owner.killMob = lambda mob, field: None  # the cannon was not found, so the location is still "spawn"
    owner.killReadyQuestMobs(LADYBUGS)
    assert owner.location == "spawn" and events[-1] == ("reset", False)


def test_a_stop_during_the_last_fight_does_not_reset(monkeypatch):
    owner, events = macro(monkeypatch)
    owner.killMob = lambda mob, field: monkeypatch.setattr(gather, "is_stopped", lambda: True)
    owner.killReadyQuestMobs(LADYBUGS[-1:])
    assert events == []
