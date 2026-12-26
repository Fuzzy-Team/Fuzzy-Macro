import os
import types

import pytest

from modules.reports import final, hourly

SAVED = {"tabby_love": "1000", "polar_power": "50", "blessing": "40"}
# Not the detector's order, so a stack drawn by position lands on the wrong buff.
DISPLAYED = ["blessing", "polar_power", "tabby_love"]


def runReport(monkeypatch, readBuffs, saved):
    """The stacks the session report draws, and the report data it leaves behind."""
    drawn = {}

    class Drawer:
        def __init__(self, *args, **kwargs):
            pass

        def releaseCanvas(self):
            pass

        def drawFinalReport(self, hourlyReportStats, sessionStats, honeyPerSec, sessionHoney, onlyValidHourlyHoney,
                            buffQuantity, *args, **kwargs):
            drawn.update(zip(kwargs["configuredHourlyBuffs"], buffQuantity))

    monkeypatch.setattr(final, "FinalReportDrawer", Drawer)
    monkeypatch.setattr(final, "saveReportCanvas", lambda canvas, name: None)
    monkeypatch.setattr(final, "loadReportPlanterData", lambda setdat: "")
    monkeypatch.setattr(final, "enabledFieldPatterns", lambda setdat: ([], {}))
    data = types.SimpleNamespace(
        loadHourlyReportData=lambda: None, buffDetector=types.SimpleNamespace(getBuffsWithImage=readBuffs),
        hourlyReportStats={}, sessionReportStats={"honey_per_min": [1000, 2000]},
        latestBuffKeys=list(saved), latestBuffQuantity=list(saved.values()),
        sessionUptimeBuffsValues={"blessing": [0]})
    final.FinalReport(data).generateFinalReport({
        "hourly_report_hourly_buffs": ",".join(DISPLAYED), "hourly_report_embed_text": False, "item_monitor": False})
    return drawn, dict(zip(data.latestBuffKeys, data.latestBuffQuantity))


def onScreen(stacks):
    return lambda buffs: [stacks.get(key, "0") for key in buffs]


def test_missed_permanent_buffs_keep_their_saved_stack(monkeypatch):
    drawn, _ = runReport(monkeypatch, onScreen({"blessing": "60"}), SAVED)
    assert drawn == {"tabby_love": "1000", "polar_power": "50", "blessing": "60"}


def test_timed_buff_missing_from_the_screen_is_not_reported_from_the_snapshot(monkeypatch):
    """It may have run out since the snapshot."""
    drawn, _ = runReport(monkeypatch, onScreen({"tabby_love": "1000", "polar_power": "50"}), SAVED)
    assert drawn == {"tabby_love": "1000", "polar_power": "50", "blessing": "0"}


def test_found_buffs_beat_the_saved_stack(monkeypatch):
    drawn, _ = runReport(monkeypatch, onScreen({"tabby_love": "1", "polar_power": "51", "blessing": "3"}), SAVED)
    assert drawn == {"tabby_love": "1", "polar_power": "51", "blessing": "3"}


def test_missed_permanent_buffs_without_a_snapshot_stay_zero(monkeypatch):
    drawn, _ = runReport(monkeypatch, onScreen({}), {})
    assert drawn == {"tabby_love": "0", "polar_power": "0", "blessing": "0"}


def test_failed_screen_read_reports_every_saved_stack(monkeypatch):
    def fail(buffs):
        raise OSError("no screen")
    drawn, kept = runReport(monkeypatch, fail, SAVED)
    assert drawn == SAVED
    assert kept == SAVED


def test_report_data_keeps_the_stacks_that_were_reported(monkeypatch):
    """The Vic Hop report saves this data after the session report, and /session falls back on it."""
    drawn, kept = runReport(monkeypatch, onScreen({"polar_power": "51"}), SAVED)
    assert kept == drawn == {"tabby_love": "1000", "polar_power": "51", "blessing": "0"}


@pytest.mark.parametrize("elapsed", [60, 180], ids=["consecutive", "rejoin-gap"])
def test_session_runtime_uses_the_saved_checkpoint_not_the_number_of_readings(monkeypatch, tmp_path, elapsed):
    path = tmp_path / "hourly_report_stats.pkl"
    monkeypatch.setattr(hourly.settingsManager, "getUserDataPath", lambda name: str(path))
    start = 1_770_000_000
    writer = hourly.HourlyReport()
    writer.setSessionStats(1_000, start)
    for honey, backpack in [(1_000, 72), (2_000, 1)]:
        writer.addHourlyStat("honey_per_min", honey, save=False)
        writer.addHourlyStat("backpack_per_min", backpack)
    writer.saveHourlyReportData()
    os.utime(path, (start + elapsed, start + elapsed))

    report = final.FinalReport()
    report.hourlyReport.loadHourlyReportData()
    stats = report.hourlyReport.sessionReportStats
    assert report._deriveSessionTime(stats, stats["honey_per_min"]) == elapsed
