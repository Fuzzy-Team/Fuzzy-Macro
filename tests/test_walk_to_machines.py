"""With Walk to Machines on, machines that have a walking route are reached without the cannon."""
from pathlib import Path
from unittest import mock

import pytest

from modules.macro import collectibles, mobs, vicious
from modules.macro.game_data import collectData, fieldBoosterData
from modules.macro.navigation import NavigationMixin

ROOT = Path(__file__).resolve().parents[1]
WALKED = sorted(path.stem for path in (ROOT / "paths/ramp_to_collect").glob("*.py"))


class Host(collectibles.CollectiblesMixin, NavigationMixin):
    def __init__(self, walkToMachines, walkToFields=False):
        self.setdat = {"walk_to_machines": walkToMachines, "walk_to_fields": walkToFields}
        self.location = "spawn"
        self.logger = mock.Mock()
        self.keyboard = mock.Mock()
        self.hourlyReport = mock.Mock()
        self.collectCooldowns = {}
        self.trip = []

    def set_task_status(self, *_args, **_kwargs):
        pass

    def reset(self, **_kwargs):
        self.location = "spawn"
        return True

    def walkToRamp(self):
        self.trip.append("ramp")

    def cannon(self, **_kwargs):
        self.trip.append("cannon")
        return True

    def runPath(self, path, fileMustExist=True):
        self.trip.append(path)

    def isBesideE(self, words, log=False):
        return ""

    def checkPauseAndWait(self):
        return False

    def saveTiming(self, *_args, **_kwargs):
        pass

    def hasRespawned(self, *_args, **_kwargs):
        return True


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.chdir(ROOT / "src")
    monkeypatch.setattr(collectibles.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)


@pytest.mark.parametrize("objective, walkToMachines, walkToFields, trip", [
    ("wealth_clock", True, False, ["ramp", "ramp_to_collect/wealth_clock"]),
    ("wealth_clock", False, True, ["cannon", "collect/wealth_clock"]),
    ("mountain_booster", True, False, ["ramp", "ramp_to_collect/mountain_booster"]),
    ("red_booster", False, True, ["ramp", "collect/red_booster"]),  # starts at a field
    ("red_booster", True, False, ["cannon", "collect/red_booster"]),
    ("strawberry_dispenser", True, True, ["cannon", "collect/strawberry_dispenser"]),  # no walking route
])
def test_the_cannon_is_only_used_without_a_walking_route(objective, walkToMachines, walkToFields, trip):
    host = Host(walkToMachines, walkToFields)
    host.collect(objective)
    assert host.trip == trip * 3


@pytest.mark.parametrize("walkToMachines, trip, steps", [
    (True, ["ramp", "ramp_to_collect/honeystorm"], ["s"] * 10),
    (False, ["cannon", "collect/stockings"], ["a", "s", "d"] + ["s"] * 10),
])
def test_honey_storm_walks_to_its_own_pad(walkToMachines, trip, steps):
    """The steps from the Stockings circle to the pad only belong to the cannon trip."""
    host = Host(walkToMachines)
    host.collect("honeystorm")
    assert host.trip == trip
    assert [call.args[0] for call in host.keyboard.walk.call_args_list] == steps


@pytest.mark.parametrize("walkToMachines, start, route", [
    (True, "ramp", "ramp_to_collect"), (False, "cannon", "collect"),
])
def test_the_sticker_printer_and_blender_walk_too(walkToMachines, start, route):
    host = Host(walkToMachines)
    host.collectStickerPrinter()
    assert host.trip == [start, f"{route}/sticker_printer"] * 2

    host = Host(walkToMachines)
    host.setdat.update(blender_slots=1, blender_item_1="blue extract", blender_repeat_1=1, blender_repeat_inf_1=True)
    host.blender({"item": 1, "collectTime": 1})
    assert host.trip == [start, f"{route}/blender"] * 2


def test_every_route_belongs_to_a_machine():
    assert WALKED
    assert set(WALKED) <= {*collectData, *fieldBoosterData, "sticker_printer", "blender"}


@pytest.mark.parametrize("route", [f"ramp_to_collect/{place}" for place in WALKED] + ["ramp_to_field/cactus"])
def test_the_routes_only_walk_and_turn(route):
    """No jumps or gliders, so a new player can use them. Runs the legs the routes share too."""
    host = Host(True)
    host.setdat["movespeed"] = 28
    host.runPath = lambda path: NavigationMixin.runPath(host, path)
    host.runPath(route)
    assert host.keyboard.method_calls
    for name, args, _ in host.keyboard.method_calls:
        if name == "press":
            assert args[0] in (",", ".")
        else:
            assert name in ("tileWalk", "multiTileWalk") and set(args[0]) <= set("wasd") and args[1] > 0


def test_the_stump_snail_and_vicious_bee_walks_line_up_with_the_ramp():
    class Hunter(mobs.MobMixin, vicious.ViciousMixin, Host):
        goToField = placeSprinkler = mock.Mock(return_value=False)

    for walk, start in ((True, ["ramp", ("d", 5)]), (False, ["cannon"])):
        host = Hunter(False, walkToFields=walk)
        host.keyboard.tileWalk.side_effect = lambda *step: host.trip.append(step)
        assert host.viciousTravel("rose")
        assert host.trip == start
        host.trip.clear()
        assert not host.stumpSnail()
        assert host.trip == start * 3
