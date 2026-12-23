import pytest

from modules.macro import planters
from modules.reports import statistics


class Keyboard:
    def press(self, key):
        pass

    def multiWalk(self, keys, seconds):
        pass


class Collector(planters.PlanterMixin):
    """collectPlanter with the game replaced: whether the harvest message and the inventory show the planter."""
    def __init__(self, message, inventory=False, check=False, reached=True):
        self.message, self.inventory, self.reached = message, inventory, reached
        self.setdat = {"planters_mode": 1, "manual_planters_check": check, "planters_collect_loot": False}
        self.keyboard = Keyboard()
        self.logger = type("Logger", (), {"webhook": lambda *args, **kwargs: None})()
        self.hourlyReport = type("Report", (), {"addHourlyStat": lambda *args: None})()

    def set_task_status(self, *args, **kwargs):
        pass

    def goToPlanter(self, *args):
        return self.reached

    def clickYes(self):
        pass

    def confirmPlanterHarvest(self, planter):
        return self.message

    def findPlanterInInventory(self, name):
        self.planterCoords = (1, 1) if self.inventory else None

    def toggleInventory(self, state):
        pass

    def setMobTimer(self, field):
        pass

    def reset(self):
        pass


@pytest.mark.parametrize("planter, kwargs, harvests", [
    ("red clay", {"message": True}, 1),
    ("red clay", {"message": False, "inventory": True}, 1),
    ("red clay", {"message": False}, 0),
    ("red clay", {"message": True, "check": True, "inventory": True}, 1),
    ("red clay", {"message": True, "check": True}, 1),  # looked at three times, harvested once
    ("red clay", {"message": False, "reached": False, "inventory": True}, 0),  # already picked up
    ("paper", {"message": True}, 0),  # paper's message is never read
    ("paper", {"message": True, "check": True, "inventory": True}, 1),
])
def test_only_proven_planter_harvests_are_counted(monkeypatch, planter, kwargs, harvests):
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    monkeypatch.setattr(planters.time, "sleep", lambda seconds: None)
    Collector(**kwargs).collectPlanter(planter, "clover", returnToHive=False)
    totals = statistics.payload()["session"]["totals"]
    assert totals.get("planter_harvests", 0) == harvests
