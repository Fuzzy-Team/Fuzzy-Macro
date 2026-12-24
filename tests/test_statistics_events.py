import json
from types import SimpleNamespace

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


B = 10 ** 9
FULL = 228_451_234_567_890


@pytest.mark.parametrize("start, before_converting, later, expected", [
    (8_451_234_567_890, FULL, FULL + 5 * B, FULL),  # lost its first two digits
    (51_234_567_890, 200_051_234_567_890, 200_052 * B, 200_051_234_567_890),  # and the zeros after them
    (503_897_495_412, 5_038_974_954_126, 5_038_975_248_153, 5_038_974_954_126),  # lost its last digit
    (8_451_234_567_890, FULL, 0, 8_451_234_567_890),  # not confirmed yet
    (503_897_495_412, 503_897_495_412, 5_038_974_954_126, 503_897_495_412),  # real honey after a correct start
    (100 * B, 100 * B, 1000 * B, 100 * B),
    (100 * B, 1000 * B, 1001 * B, 100 * B),
    (FULL, FULL, FULL + 5 * B, FULL),  # nothing lost
    (FULL, 8_451_234_567_890, FULL + 5 * B, FULL),  # the second read lost them
    (FULL, 0, FULL + 5 * B, FULL),  # the second read failed
    (FULL, 1_228_451_234_567_890, FULL + 5 * B, FULL),  # the second read gained a digit
    (FULL, FULL + 3 * B, FULL + 5 * B, FULL),  # honey arrived in between
    (9_990 * B, 10_010 * B, 10_020 * B, 9_990 * B),  # and grew it by a digit
    (100_000_000, 100_000_000, 1_100_000_000, 100_000_000),  # a big conversion after a small start
    (100_000_000, 1_100_000_000, 1_100_500_000, 100_000_000),  # a round reward before it
    (0, FULL, FULL + 5 * B, 0),  # no start read at all
])
def test_start_honey_gets_its_lost_digits_back(statisticsFile, tmp_path, monkeypatch, start, before_converting, later, expected):
    monkeypatch.setattr(statistics.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    report = HourlyReport()
    report.setSessionStats(start, 1)
    report.checkStartHoney(before_converting)
    for honey in (0, later, later + B):
        report.addHourlyStat("honey_per_min", honey if later else 0)
    assert report.hourlyReportStats["start_honey"] == expected


@pytest.mark.parametrize("pollen", [True, False])
def test_start_honey_is_checked_once_before_converting(monkeypatch, pollen):
    pytest.importorskip("mss")
    from modules.macro import hive
    monkeypatch.setattr(hive.time, "sleep", lambda seconds: None)
    events = []

    class Started(Exception):
        pass

    def started(*args, **kwargs):
        raise Started

    host = hive.HiveMixin()
    host.startHoneyUnchecked = True
    host.getHoney = lambda: 5
    host.hourlyReport = SimpleNamespace(checkStartHoney=lambda honey: events.append(honey))
    host.keyboard = SimpleNamespace(press=events.append)
    host.isBesideEImage = lambda name: pollen
    host.isBesideE = started
    for _ in range(2):
        if pollen:
            with pytest.raises(Started):
                host.convert()
        else:
            assert host.convert() is False
    assert events == ([5, "e", "e"] if pollen else [5])
