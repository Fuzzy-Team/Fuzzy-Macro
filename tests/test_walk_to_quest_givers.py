"""With Walk to Fields on, quest givers that have a walking route are reached without the cannon."""
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from modules.macro import quests
from modules.macro.navigation import NavigationMixin

ROOT = Path(__file__).resolve().parents[1]
WALKED = sorted(path.stem for path in (ROOT / "paths/ramp_to_quest").glob("*.py"))


class Host(quests.QuestMixin, NavigationMixin):
    def __init__(self, walkToFields):
        self.setdat = {"walk_to_fields": walkToFields}
        self.location = "spawn"
        self.logger = mock.Mock()
        self.keyboard = mock.Mock()
        self.trip = []

    def reset(self, **_kwargs):
        self.location = "spawn"
        return True

    def walkToRamp(self):
        self.trip.append("ramp")

    def cannon(self):
        self.trip.append("cannon")
        return True

    def runPath(self, path):
        self.trip.append(path)

    def isBesideE(self, words, log=False):
        return True


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.chdir(ROOT / "src")
    monkeypatch.setattr(quests, "time", SimpleNamespace(sleep=lambda seconds: None))
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)


@pytest.mark.parametrize("giver, walkToFields, trip", [
    ("polar bear", True, ["ramp", "ramp_to_quest/polar bear"]),
    ("brown bear", True, ["ramp", "ramp_to_quest/brown bear"]),
    ("black bear", True, ["ramp", "ramp_to_quest/black bear"]),
    ("polar bear", False, ["cannon", "quests/polar bear"]),
    ("riley bee", True, ["cannon", "quests/riley bee"]),  # no walking route yet
    ("bucko bee", True, ["ramp", "quests/bucko bee"]),  # starts at a field
])
def test_the_cannon_is_only_used_without_a_walking_route(giver, walkToFields, trip):
    host = Host(walkToFields)
    assert host.goToQuestGiver(giver, "submit quest") is True
    assert host.trip == trip


def test_a_missed_quest_giver_is_walked_to_again():
    host = Host(True)
    host.isBesideE = lambda words, log=False: host.trip.count("ramp") == 2
    assert host.goToQuestGiver("polar bear", "submit quest") is True
    assert host.trip == ["ramp", "ramp_to_quest/polar bear"] * 2


@pytest.mark.parametrize("giver", WALKED)
def test_the_routes_only_walk_and_turn(giver):
    """No jumps or gliders, so a new player can use them."""
    host = Host(True)
    host.setdat["movespeed"] = 28
    host.runPath = lambda path: NavigationMixin.runPath(host, path)
    host.runPath(f"ramp_to_quest/{giver}")
    assert host.keyboard.method_calls
    for name, args, _ in host.keyboard.method_calls:
        if name == "press":
            assert args[0] in (",", ".")
        else:
            assert name in ("tileWalk", "multiTileWalk") and set(args[0]) <= set("wasd") and args[1] > 0


def test_it_lines_up_with_the_ramp_before_a_walking_route():
    """Haste that runs out on the way leaves the player short of the ramp, and the routes measure from its side."""
    host = Host(True)
    host.keyboard.tileWalk.side_effect = lambda *step: host.trip.append(step)
    assert host.travelToField("", "Polar Bear", walk=True)
    assert host.trip == ["ramp", ("d", 5)]
