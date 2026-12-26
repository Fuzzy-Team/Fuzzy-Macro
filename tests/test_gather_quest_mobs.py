import ast
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.macro import gather

SOURCE = Path(gather.__file__).read_text(encoding="utf-8")


def end_of_gather(owner, returnType, walkToHive, readyAt):
    """Run the real quest mob check and everything gather() does after its loop, without a field."""
    function = next(node for node in ast.walk(ast.parse(SOURCE)) if isinstance(node, ast.FunctionDef) and node.name == "gather")
    check = next(node for node in ast.walk(function) if isinstance(node, ast.If)
                 and ast.unparse(node.test).startswith("respawnedQuestMobs"))
    interrupted = next(index for index, node in enumerate(function.body)
                       if isinstance(node, ast.If) and ast.unparse(node.test) == "keepGathering")
    after = [node for node in function.body[interrupted:]
             if not (isinstance(node, ast.FunctionDef) and node.name == "walkToHive")]
    code = "\n".join(["def run():", "    keepGathering, readyQuestMobs = True, []", "    while True:",
                      textwrap.indent(ast.unparse(check), " " * 8), "        break",
                      *(textwrap.indent(ast.unparse(node), " " * 4) for node in after)])
    namespace = dict(vars(gather), self=owner, returnType=returnType, walkToHive=walkToHive,
                     respawnedQuestMobs=readyAt, stopGather=lambda: owner.events.append("stop gather"),
                     honeyWreathPending=False, endedForBalloon=False, endedForFullBag=False,
                     isHiveHubField=False, isSproutGather=False)
    exec(code, namespace)
    namespace["run"]()


def macro(monkeypatch, **settings):
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    owner = gather.GatherMixin()
    owner.events = events = []
    owner.setdat, owner.died, owner.lastConvertTime = settings, False, time.time()
    owner.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    owner.questGatherInterruptMobs = {"polar bear": {"ladybug"}}
    owner.isBalloonEveryDue = lambda: False
    owner.getBackpack = lambda: 60
    owner.reset = lambda convert=True, **kwargs: events.append(("reset", convert)) or True
    owner.hasMobRespawned = lambda mob, field: True
    owner.killMob = lambda mob, field: events.append(("kill", mob, field))
    owner.findQuest = lambda giver, **kwargs: events.append(("read", giver)) or []
    return owner, events


LADYBUGS = [("ladybug", "strawberry"), ("ladybug", "clover")]
FIGHT = [("kill", "ladybug", "strawberry"), ("kill", "ladybug", "clover"), ("read", "polar bear")]


@pytest.mark.parametrize("returnType, trip", [("walk", "walk home"), ("reset", ("reset", True))])
def test_quest_mobs_wait_until_the_pollen_is_converted(monkeypatch, returnType, trip):
    owner, events = macro(monkeypatch)
    end_of_gather(owner, returnType, lambda **kwargs: events.append("walk home") or True, LADYBUGS)
    assert events == ["stop gather", trip, *FIGHT]
    assert owner.questGatherInterruptMobs == {"polar bear": set()}  # a finished quest stops interrupting


def test_a_stop_on_the_way_home_skips_the_fight(monkeypatch):
    owner, events = macro(monkeypatch)
    stop = lambda **kwargs: monkeypatch.setattr(gather, "is_stopped", lambda: True)
    end_of_gather(owner, "walk", stop, LADYBUGS)
    assert events == ["stop gather"]


@pytest.mark.parametrize("returnType", ["walk", "reset", "rejoin", "whirligig"])
def test_a_failed_trip_home_leaves_the_fight_for_the_next_pass(monkeypatch, returnType):
    owner, events = macro(monkeypatch)
    monkeypatch.setattr(gather.time, "sleep", lambda seconds: None, raising=False)
    owner.reset = owner.rejoin = lambda *args, **kwargs: False
    owner.useItemInInventory = lambda item: True
    owner._tryConvert = lambda **kwargs: False  # a conversion that timed out and could not rejoin
    end_of_gather(owner, returnType, lambda **kwargs: False, LADYBUGS)
    assert events == ["stop gather"]
    assert owner.questGatherInterruptMobs == {"polar bear": {"ladybug"}}


def test_a_dead_player_does_not_walk_home(monkeypatch):
    owner, events = macro(monkeypatch)
    owner.died = True
    end_of_gather(owner, "walk", lambda **kwargs: events.append("walk home"), LADYBUGS)
    assert events == []


def test_mobs_killed_on_the_way_are_not_visited_again(monkeypatch):
    owner, events = macro(monkeypatch)
    owner.hasMobRespawned = lambda mob, field: field == "clover"
    owner.killReadyQuestMobs(LADYBUGS)
    assert events == FIGHT[1:]
