import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

import pytest

from modules.controls import sleep
from modules.reports import statistics
from modules.reports.hourly import HourlyReport

NOON = datetime(2026, 5, 10, 12).timestamp()


class Clock:
    """The statistics module's clocks, moved by hand."""
    def __init__(self, wall):
        self.wall, self.elapsed = wall, 100000.0

    def time(self):
        return self.wall

    def monotonic(self):
        return self.elapsed

    def advance(self, seconds):
        self.wall += seconds
        self.elapsed += seconds


@pytest.fixture
def clock(monkeypatch):
    clock = Clock(NOON)

    class Date(statistics.date):
        @classmethod
        def today(cls):
            return datetime.fromtimestamp(clock.wall).date()

    monkeypatch.setattr(statistics, "time", clock)
    monkeypatch.setattr(statistics, "date", Date)
    monkeypatch.setattr(statistics, "pauses_since", lambda start: [])
    return clock


def saved(path):
    return json.loads(path.read_text())


def test_report_stats_are_recorded_once_and_survive_the_hourly_reset(statisticsFile, clock, tmp_path, monkeypatch):
    monkeypatch.setattr(statistics.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    report = HourlyReport()
    report.addHourlyStat("bosses", 1)
    report.addHourlyStat("honey_per_min", 5000)
    report.addHourlyStat("vic_defeats", 1)
    clock.advance(60)
    report.addHourlyStat("gathering_time", 60)
    report.resetHourlyStats()
    report.addHourlyStat("disconnects", 1)
    report.saveHourlyReportData()
    statistics.flush()

    assert saved(statisticsFile)["days"] == {"2026-05-10": {"bosses": 1, "gathering_time": 60, "disconnects": 1}}
    assert saved(statisticsFile)["session"]["totals"] == {"bosses": 1, "gathering_time": 60, "disconnects": 1}


def test_durations_wait_for_the_next_write_and_counts_do_not(statisticsFile, clock):
    statistics.record("gathering_time", 30)
    clock.advance(5)
    statistics.record("converting_time", 5)
    assert "converting_time" not in saved(statisticsFile)["days"]["2026-05-10"]
    statistics.record("quests_completed", 1)
    assert saved(statisticsFile)["days"]["2026-05-10"] == {
        "gathering_time": 30, "converting_time": 5, "quests_completed": 1}


def test_a_duration_across_midnight_is_split(statisticsFile, clock):
    clock.wall = datetime(2026, 5, 11, 0, 1).timestamp()
    statistics.record("gathering_time", 180)
    days = saved(statisticsFile)["days"]
    assert days["2026-05-10"] == {"gathering_time": 120}
    assert days["2026-05-11"] == {"gathering_time": 60}


def test_paused_time_and_nested_durations_are_counted_once(statisticsFile, clock, monkeypatch):
    end = clock.elapsed
    monkeypatch.setattr(statistics, "pauses_since", lambda start: [(end - 500, end - 400)])
    clock.advance(-100)
    statistics.record("converting_time", 50)  # a convert inside a longer task
    clock.advance(100)
    statistics.record("misc_time", 600)
    statistics.flush()
    assert saved(statisticsFile)["days"]["2026-05-10"] == {"converting_time": 50, "misc_time": 450}


def test_clock_changes_and_unknown_stats_are_ignored(statisticsFile, clock):
    for amount in (-3600, 0, float("nan"), float("inf"), statistics.MAX_EVENT_SECONDS + 1):
        statistics.record("gathering_time", amount)
    statistics.record("honey_per_min", 10)
    statistics.flush()
    assert not statisticsFile.exists()


def test_pauses_are_remembered(monkeypatch):
    class State:
        value = 6

    monkeypatch.setattr(sleep, "_run_state", State())
    monkeypatch.setattr(sleep, "_pausedSince", None)
    monkeypatch.setattr(sleep, "_pausedTotal", 0.0)
    monkeypatch.setattr(sleep, "_pauses", type(sleep._pauses)(maxlen=4))
    start = time.monotonic()
    assert len(sleep.pauses_since(start)) == 1
    State.value = 2
    assert len(sleep.pauses_since(start)) == 1
    assert sleep.pauses_since(time.monotonic() + 1) == []


def test_a_new_session_keeps_the_history(statisticsFile, clock):
    statistics.record("bosses", 1)
    statistics.startSession()
    statistics.record("vicious_bees", 1)
    data = statistics.payload()
    assert data["session"] == {"started": NOON, "totals": {"vicious_bees": 1}}
    assert data["days"]["2026-05-10"] == {"bosses": 1, "vicious_bees": 1}
    assert data["today"] == "2026-05-10"


def test_old_days_fold_into_one_total(statisticsFile, clock, monkeypatch):
    monkeypatch.setattr(statistics, "MAX_DAYS", 3)
    for _ in range(5):
        statistics.record("bosses", 1)
        clock.advance(timedelta(days=1).total_seconds())
    data = saved(statisticsFile)
    assert sorted(data["days"]) == ["2026-05-12", "2026-05-13", "2026-05-14"]
    assert data["older"] == {"bosses": 2}


def test_a_damaged_file_is_set_aside(statisticsFile, clock):
    statisticsFile.parent.mkdir(parents=True)
    statisticsFile.write_bytes(b'{"version": 1, "days"')
    assert statistics.load()["days"] == {}
    assert statisticsFile.read_bytes() == b'{"version": 1, "days"'  # reading never moves it
    statistics.record("bosses", 1)
    assert saved(statisticsFile)["days"]["2026-05-10"] == {"bosses": 1}
    assert os.path.exists(f"{statisticsFile}.corrupt")


def test_a_newer_file_is_left_alone(statisticsFile, clock):
    statisticsFile.parent.mkdir(parents=True)
    newer = '{"version": 2, "days": {}}'
    statisticsFile.write_text(newer)
    statistics.record("bosses", 1)
    statistics.startSession()
    assert statisticsFile.read_text() == newer
    assert statistics.load()["newer"] is True


def test_a_failed_write_is_retried_without_losing_the_old_file(statisticsFile, clock, monkeypatch):
    statistics.record("bosses", 1)
    before = statisticsFile.read_text()
    with monkeypatch.context() as broken:
        def fail(source, destination):
            raise OSError("disk full")
        broken.setattr(statistics, "replaceFile", fail)
        statistics.record("bosses", 1)
    assert statisticsFile.read_text() == before
    assert not list(statisticsFile.parent.glob("*.tmp"))
    statistics.flush()
    assert saved(statisticsFile)["days"]["2026-05-10"] == {"bosses": 2}


def test_several_processes_add_to_the_same_file(statisticsFile):
    script = (
        "import sys\n"
        "from modules.reports import statistics\n"
        "statistics._path = lambda: sys.argv[1]\n"
        "for _ in range(20):\n"
        "    statistics.record('bosses', 1)\n"
    )
    statisticsFile.parent.mkdir(parents=True)
    workers = [subprocess.Popen([sys.executable, "-c", script, str(statisticsFile)],
                                env={**os.environ, "PYTHONPATH": os.getcwd()}) for _ in range(3)]
    assert [worker.wait(timeout=60) for worker in workers] == [0, 0, 0]
    assert sum(day.get("bosses", 0) for day in saved(statisticsFile)["days"].values()) == 60
