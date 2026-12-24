import json

import pytest

from modules.macro import planters
from modules.reports import statistics
from modules.reports.hourly import HourlyReport


def test_report_stats_are_recorded_once_and_survive_the_hourly_reset(statisticsFile, tmp_path, monkeypatch):
    monkeypatch.setattr(statistics.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    report = HourlyReport()
    report.addHourlyStat("bosses", 1)
    report.addHourlyStat("honey_per_min", 5000)
    report.addHourlyStat("vic_defeats", 1)
    report.addHourlyStat("gathering_time", 60)
    report.resetHourlyStats()
    report.addHourlyStat("disconnects", 1)
    report.saveHourlyReportData()
    statistics.flush()

    assert list(json.loads(statisticsFile.read_text())["days"].values()) == [{"bosses": 1, "gathering_time": 60, "disconnects": 1}]
    assert json.loads(statisticsFile.read_text())["session"]["totals"] == {"bosses": 1, "gathering_time": 60, "disconnects": 1}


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


def test_a_harvest_found_on_the_second_look_is_counted(monkeypatch):
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    monkeypatch.setattr(planters.time, "sleep", lambda seconds: None)
    collector = Collector(message=False, check=True)
    looks = []

    def goToPlanter(*args):
        looks.append(None)
        collector.inventory = len(looks) > 1  # the planter only shows up in the inventory later
        return len(looks) == 1

    collector.goToPlanter = goToPlanter
    collector.collectPlanter("red clay", "clover", returnToHive=False)
    assert statistics.payload()["session"]["totals"]["planter_harvests"] == 1


def test_every_report_theme_has_a_bug_run_color():
    from modules.reports.interactive import _themeColors
    from modules.reports.theme import THEMES

    assert all("bug_run" in palette for palette in THEMES.values())
    assert _themeColors({}).get("bug", "").startswith("#")


T = 10 ** 12


@pytest.mark.parametrize("start, readings, expected", [
    (8.45, [228.46, 228.47, 228.48, 228.49, 228.5], 228.45),  # lost its first two digits
    (9.99, [230.01, 230.02, 230.03, 230.04, 230.05], 229.99),  # the lost digits went up since
    (8.45, [0, 228.46, 28.47, 228.48, 228.49, 228.5], 228.45),  # failed and short reads along the way
    (228.45, [228.46, 228.47, 228.48, 228.49, 228.5], 228.45),  # nothing lost
    (9.99, [10.01, 10.02, 10.03, 10.04, 10.05], 9.99),  # grew by a digit for real
    (8.45, [14.1, 14.2, 14.3, 14.4, 14.5], 8.45),  # a difference lost digits don't explain
    (0.0123, [10.06, 10.07, 10.08, 10.09, 10.1], 0.0123),  # a small start and a big conversion
    (228.45, [228.46, 1228.47, 1228.48, 228.49, 228.5], 228.45),  # two readings with an extra digit
    (0, [228.46, 228.47, 228.48, 228.49, 228.5], 0),  # no start read at all
])
def test_start_honey_gets_its_lost_digits_back(statisticsFile, tmp_path, monkeypatch, start, readings, expected):
    monkeypatch.setattr(statistics.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    report = HourlyReport()
    report.setSessionStats(round(start * T), 1)
    for honey in readings:
        report.addHourlyStat("honey_per_min", round(honey * T))
    assert report.hourlyReportStats["start_honey"] == round(expected * T)
