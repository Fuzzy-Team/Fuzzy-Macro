"""The totals in the Interactive Report card on Home."""
import os

from modules.reports import interactive, statistics
from modules.reports.hourly import HourlyReport

B = 10 ** 9
START = 200 * B
STEADY = [START + minute * B for minute in range(60)]


def test_the_home_summary_has_the_last_sessions_totals(monkeypatch, tmp_path):
    monkeypatch.setattr(interactive.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(interactive, "_summaryCache", (None, None))
    assert interactive.sessionSummary() == {}

    report = HourlyReport()
    for honey in STEADY:
        report.addHourlyStat("honey_per_min", honey, save=False)
    report.addHourlyStat("bugs", 3)
    report.addHourlyStat("bosses", 1)
    report.addHourlyStat("quests_completed", 2)
    path = tmp_path / "hourly_report_stats.pkl"
    # nothing is shown until the session has a start time
    os.utime(path, (8000, 8000))
    assert interactive.sessionSummary() == {}

    report.setSessionStats(START, 1000)
    statistics.record("planter_harvests", 4)
    os.utime(path, (8200, 8200))
    assert interactive.sessionSummary() == {
        "duration": 7200, "honey": 59 * B, "perHour": 29.5 * B, "mobs": 4, "vicious": 0, "quests": 2, "planters": 4}
