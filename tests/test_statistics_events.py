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


@pytest.mark.parametrize("pollen", [True, False])
@pytest.mark.parametrize("start, reads, expected", [
    (8_451_234_567_890, [FULL], FULL),  # lost its first two digits
    (51_234_567_890, [200_051_234_567_890], 200_051_234_567_890),  # and the zeros after them
    (503_897_495_412, [5_038_974_954_126], 5_038_974_954_126),  # lost its last digit
    (503_897_495_412, [0, 503_897_495_412, 5_038_974_954_126], 5_038_974_954_126),  # with bad reads before two good ones
    (FULL, [FULL], FULL),  # nothing lost
    (FULL, [8_451_234_567_890], FULL),  # the second read lost them
    (FULL, [0], FULL),  # the second read failed
    (1_234_567_891, [11_234_567_891, 1_234_567_891], 1_234_567_891),  # one read gained a digit
    (FULL, [FULL + 3 * B], FULL),  # honey arrived in between
    (9_990 * B, [10_010 * B], 9_990 * B),  # and grew it by a digit
    (100 * B, [1000 * B], 100 * B),
    (100_000_000, [1_100_000_000], 100_000_000),  # a round reward after a small start
    (1_234_567_891, [0, 11_234_567_891, 0, 0], 1_234_567_891),  # the only usable read gained a digit
    (503_897_495_412, [5_038_974_954_126, 0, 503_897_495_412, 5_038_974_954_126], 503_897_495_412),  # no two reads agreed
    (0, [FULL], FULL),  # the start couldn't be read
    (0, [0, FULL, 0, 0], 0),  # and no two reads agreed
    (0, [0], 0),
])
def test_start_honey_gets_its_lost_digits_back(statisticsFile, tmp_path, monkeypatch, start, reads, expected, pollen):
    pytest.importorskip("mss")
    from modules.macro import hive, reports
    monkeypatch.setattr(statistics.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(hive.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(reports, "is_stopped", lambda: False)
    startAtPress = []

    class Started(Exception):
        pass

    class Host(hive.HiveMixin, reports.ReportMixin):
        startHoneyUnchecked = True
        hourlyReport = HourlyReport()
        keyboard = SimpleNamespace(press=lambda key: startAtPress.append(host.hourlyReport.hourlyReportStats["start_honey"]))

        def getHoney(self):
            return reads.pop(0) if len(reads) > 1 else reads[0]

        def isBesideEImage(self, name):
            return pollen

        def isBesideE(self, *args, **kwargs):
            raise Started

    reads = list(reads)
    host = Host()
    host.hourlyReport.setSessionStats(start, 1)
    for _ in range(2):
        if pollen:
            with pytest.raises(Started):
                host.convert()
        else:
            assert host.convert() is False
        reads = [10 ** 15 + expected]  # it is checked only once
    assert startAtPress == ([expected] * 2 if pollen else [])
    for honey in (start, expected + 20 * B, 10 ** 15 + expected):  # a late reading, then a big conversion
        host.hourlyReport.addHourlyStat("honey_per_min", honey)
    saved = HourlyReport()
    saved.loadHourlyReportData()
    for report in (host.hourlyReport, saved):
        assert (report.hourlyReportStats["start_honey"], report.hourlyReportStats["start_time"]) == (expected, 1)


@pytest.mark.parametrize("pollen", [True, False])
@pytest.mark.parametrize("problem", ["read", "save", "stop"])
def test_a_failed_start_honey_check_does_not_stop_the_conversion(statisticsFile, tmp_path, monkeypatch, capsys, problem, pollen):
    pytest.importorskip("mss")
    from modules.macro import hive, reports
    monkeypatch.setattr(statistics.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(hive.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(reports, "is_stopped", lambda: False)
    start, full = 503_897_495_412, 5_038_974_954_126
    failing = [True]
    presses = []

    class Started(Exception):
        pass

    class Host(hive.HiveMixin, reports.ReportMixin):
        startHoneyUnchecked = True
        hourlyReport = HourlyReport()
        keyboard = SimpleNamespace(press=presses.append)

        def getHoney(self):
            if failing and problem == "stop":
                raise hive.InterruptRequested("stop")
            if failing and problem == "read":
                raise OSError("capture failed")
            return full

        def isBesideEImage(self, name):
            return pollen

        def isBesideE(self, *args, **kwargs):
            raise Started

    def convert():
        if pollen:
            with pytest.raises(Started):
                host.convert()
        else:
            assert host.convert() is False

    host = Host()
    report = host.hourlyReport
    report.setSessionStats(start, 1)
    write = report._writeHourlySnapshot

    def writeSnapshot():
        if failing and problem == "save":
            raise OSError("disk full")
        write()

    monkeypatch.setattr(report, "_writeHourlySnapshot", writeSnapshot)
    if problem == "stop":
        with pytest.raises(hive.InterruptRequested):
            host.convert()
        assert presses == [] and host.startHoneyUnchecked
    else:
        convert()
        assert "Could not check the starting honey" in capsys.readouterr().out
        assert host.startHoneyUnchecked is not pollen  # pressing E ends the check, no prompt leaves it for the next visit
    failing.clear()
    convert()
    assert not host.startHoneyUnchecked
    assert presses == (["e"] * (1 if problem == "stop" else 2) if pollen else [])
    # a read that failed is not repeated once pollen was converted; a failed save keeps the corrected start
    assert report.hourlyReportStats["start_honey"] == (start if problem == "read" and pollen else full)
    report.saveHourlyReportData()
    saved = HourlyReport()
    saved.loadHourlyReportData()
    assert saved.hourlyReportStats["start_honey"] == report.hourlyReportStats["start_honey"]
