"""Reports keep counting through spent honey, large conversions and misreads, and only read buffs from the buff bar."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.reports import buffs, interactive
from modules.reports.buffs import BuffDetector, TILE_FILL_COLORS
from modules.reports.final import FinalReport

B = 10 ** 9
START = 200 * B
STEADY = [START + minute * B for minute in range(60)]


def earned(series):
    return (FinalReport._normalizeCumulativeHoneySeries(series, baseline=START)[-1] - START) / B


def test_spent_honey_does_not_hide_what_was_earned_after_it():
    series = [honey - (50 * B if minute >= 30 else 0) for minute, honey in enumerate(STEADY)]
    assert earned(series) == pytest.approx(59, abs=1)
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    assert values[-1] - spent == series[-1]


def test_a_large_conversion_is_counted_in_full():
    series = [START + minute * B // 10 + minute // 20 * 20 * B for minute in range(60)]
    assert earned(series) == pytest.approx(45.9)


@pytest.mark.parametrize("misread", [
    lambda honey: honey % (100 * B),
    lambda honey: honey // 10,
], ids=["first digit lost", "last digit lost"])
@pytest.mark.parametrize("minutes", [1, 3, 8])
def test_misread_honey_is_neither_spent_nor_earned(misread, minutes):
    series = [misread(honey) if 30 <= minute < 30 + minutes else honey for minute, honey in enumerate(STEADY)]
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    assert (values[-1], spent) == (STEADY[-1], 0)
    assert values == sorted(values) and values[45] == STEADY[45]


@pytest.mark.parametrize("misread", [lambda honey: honey % (100 * B), lambda honey: honey // 10])
def test_a_long_misread_is_undone_once_the_digits_are_back(misread):
    series = [misread(honey) if 20 <= minute < 45 else honey for minute, honey in enumerate(STEADY)]
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    assert (values[-1], spent) == (STEADY[-1], 0)


def test_a_long_misread_that_ends_in_the_newest_reading_is_undone():
    series = [honey % (100 * B) if 20 <= minute < 45 else honey for minute, honey in enumerate(STEADY[:46])]
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    assert (values[-1], spent) == (STEADY[45], 0)


def test_a_purchase_right_after_a_long_misread_does_not_count_it_as_earned():
    series = [honey % (100 * B) if 20 <= minute < 45 else honey - (40 * B if minute > 45 else 0) for minute, honey in enumerate(STEADY)]
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    assert values[-1] - spent == series[-1]
    assert values[-1] - START == pytest.approx(59 * B, abs=2 * B)


def test_a_long_misread_that_loses_more_digits_is_undone_at_once():
    honey = [480 * B + minute * B // 2 for minute in range(80)]
    series = [value % (100 * B) if 10 <= minute < 70 else value for minute, value in enumerate(honey)]
    values, spent = FinalReport._normalizeHoney(series, baseline=honey[0])
    assert values[-1] - spent == honey[-1]
    assert values[-1] - honey[0] == pytest.approx(honey[-1] - honey[0], abs=B)


@pytest.mark.parametrize("after", [5, 1, 0])
def test_one_high_misread_does_not_undo_spent_honey(after):
    held = [10 * B + minute * B // 2 for minute in range(21)]
    series = [START] * 6 + held + [280 * B] + [21 * B + minute * B for minute in range(after)]
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    real = 20 * B + after * B
    assert values[-1] - spent == pytest.approx(real, abs=5 * B)
    assert values[-1] - START == pytest.approx(real - 10 * B, abs=5 * B)


def test_an_extra_digit_in_the_newest_reading_does_not_undo_spent_honey():
    series = [200 * B] * 6 + [10 * B + minute * B // 2 for minute in range(21)] + [200 * B]
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    assert values[-1] - spent == pytest.approx(20 * B, abs=5 * B)


def test_a_conversion_the_size_of_a_small_purchase_is_earned():
    series = [100 * B] * 5 + [90 * B + minute * B // 2 for minute in range(19)] + [109 * B + minute * B // 2 for minute in range(10)]
    values, spent = FinalReport._normalizeHoney(series, baseline=series[0])
    assert (values[-1] - series[0], spent) == (23.5 * B, 10 * B)


def test_a_short_read_with_a_wrong_last_digit_is_not_spent_honey():
    series = [10509 * B // 100 + minute * B // 100 for minute in range(10)] + [508 * B // 100 + minute * B // 100 for minute in range(8)]
    series += [7527 * B // 100 + minute * B // 100 for minute in range(20)]
    values, spent = FinalReport._normalizeHoney(series, baseline=series[0])
    assert values[-1] - spent == series[-1]
    assert values[-1] - series[0] < B


def test_a_round_price_that_drops_a_digit_is_spent_honey():
    series = [105 * B + minute * B // 100 for minute in range(10)] + [51 * B // 10 + minute * B // 100 for minute in range(50)]
    values, spent = FinalReport._normalizeHoney(series, baseline=series[0])
    assert values[-1] - spent == series[-1]
    assert values[-1] - series[0] == pytest.approx(0.58 * B, abs=0.02 * B)


def test_interactive_report_shows_the_honey_held_after_spending():
    series = [honey - (50 * B if minute >= 30 else 0) for minute, honey in enumerate(STEADY)]
    honey, spent = interactive._honeySeries(series, START)
    assert honey[-1] - spent == series[-1]


def test_honey_needs_two_matching_reads():
    pytest.importorskip("mss")
    from modules.macro.reports import ReportMixin
    reads = iter([22219405142, 222194051427, 222194051427, 1])
    assert ReportMixin.getSettledHoney(SimpleNamespace(getHoney=lambda: next(reads))) == 222194051427
    reads = iter([0, 0])
    assert ReportMixin.getSettledHoney(SimpleNamespace(getHoney=lambda: next(reads))) == 0
    for values, usual in (([5, 0, 0], 5), ([5, 50, 500, 5000], 5000)):  # no two reads agree
        for agreedOnly, honey in ((False, usual), (True, 0)):
            reads = iter(values)
            assert ReportMixin.getSettledHoney(SimpleNamespace(getHoney=lambda: next(reads)), agreedOnly) == honey


@pytest.mark.parametrize("texts, honey", [
    (["ney 5,038,974,954,126"], 5038974954126),
    (["ney 5,038,974,954,126 (+691,035/sec)"], 5038974954126),
    (["ney 5,038,974,954,12îšŚš", "ney 5,038,974,954,126"], 5038974954126),  # the last digit read as letters
    (["ney 548,684, 793,094", "ney 548,684,793,094"], 548684793094),
    (["ney 5,038,974,954,126îŚę"], 5038974954126),  # letters after a whole number
    (["ney 5,038,974,954,12îš", "ney 5,038,974,954, 12îŚ"], 0),
    (["ney 5,038974954126"], 5038974954126), (["ney 5038974954126"], 5038974954126),  # commas missed
    (["ney 12"], 12), ([""], 0),
])
def test_honey_with_a_short_comma_group_is_read_again(monkeypatch, texts, honey):
    pytest.importorskip("mss")
    from PIL import Image
    from modules.macro import reports
    monkeypatch.setattr(reports, "mssScreenshot", lambda *args: Image.new("RGB", (245, 36)))
    texts = {36: texts[0], 72: texts[-1]}
    monkeypatch.setattr(reports.ocr, "ocrFunc", lambda image: [[None, (texts[image.height], 1)]])
    host = reports.ReportMixin()
    host.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, yOffset=21)
    assert host.getHoney() == honey


def test_the_converting_message_says_where_the_balloon_honey_comes_from():
    pytest.importorskip("mss")
    from modules.macro.hive import convertReport
    start, end = 15236907330975, 15278461330975
    made = ["Honey made from the balloon: 41.554B", "Your honey went from 15,236,907,330,975 to 15,278,461,330,975"]
    assert convertReport("3m 10s", None, start, end) == ("Finished converting (Time: 3m 10s)", made)
    title, lines = convertReport("5m 01s", 5, start, end)
    assert title == "Stopped converting at the 5 min limit (Time: 5m 01s)"
    assert lines == made + ["The balloon isn't finished. The number on it is the honey still left in it."]
    # no line rather than a wrong number when the honey could not be read
    assert convertReport("1m 00s", None, start, 0)[1] == convertReport("1m 00s", 5, 0, end)[1] == []


def test_honey_is_read_once_when_the_macro_is_stopping(monkeypatch):
    pytest.importorskip("mss")
    from modules.macro import reports
    monkeypatch.setattr(reports, "is_stopped", lambda: True)
    reads = iter([222194051427])
    assert reports.ReportMixin.getSettledHoney(SimpleNamespace(getHoney=lambda: next(reads))) == 222194051427


def detector():
    return BuffDetector(SimpleNamespace(multi=2, isRetina=True, display_type="retina"))


def bar(name):
    return cv2.imread(str(Path(__file__).with_name(f"{name}.png")))


@pytest.mark.parametrize("name, width, found", [
    ("buff-bar-beesmas-retina", 16, {"bomb_combo": 9, "festive_blessing": 13, "beesmas_cheer": 15, "science_enhancement": 2}),
    ("buff-bar-puppy-retina", 15, {"puppy_love": 11, "science_enhancement": 2}),
])
def test_buffs_are_found_on_their_own_tile(name, width, found):
    screen = bar(name)
    assert detector().buffBarWidth(screen) == width * 76
    tiles = {key: detector().findFillTile(screen, key) for key in TILE_FILL_COLORS if key != "bomb_combo" or key in found}
    assert {key: tile[0] // 76 for key, tile in tiles.items() if tile} == found


@pytest.mark.parametrize("tiles", [1, 12])
def test_the_bar_is_read_at_the_scale_it_was_captured_at(tiles):
    retina = bar("buff-bar-puppy-retina")
    screen = np.full((45, 836, 3), (45, 181, 23), np.uint8)
    screen[:, :tiles * 38] = cv2.resize(retina, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)[:, :tiles * 38]
    assert detector().buffBarWidth(screen) == tiles * 38
    assert (detector().findFillTile(screen, "puppy_love") or [None])[0] == (11 * 38 if tiles == 12 else None)


def test_balloon_aura_is_measured_on_its_own_tile_at_the_captured_scale():
    screen = np.zeros((45, 836, 3), np.uint8)
    screen[:, :38] = [buffs.UPTIME_BUFF_COLORS["balloon_aura"][0] >> shift & 0xFF for shift in (0, 8, 16)]
    assert [detector().balloonAuraShare(screen, x) for x in (10, 50)] == [1, 0]


def test_scenery_without_tiles_has_no_buff_bar():
    screen = np.full((90, 1672, 3), (45, 181, 23), np.uint8)
    assert detector().buffBarWidth(screen) == 0
    assert detector().getFillTileStacks(screen, "festive_blessing") == "0"


def test_a_nectar_missed_once_is_looked_for_again(monkeypatch):
    monkeypatch.setattr(buffs.time, "sleep", lambda _: None)
    reader = detector()
    reader.screenshotBuffArea = lambda: None
    reads = {name: iter([40, 90]) for name in reader.nectars}
    reads["satisfying"] = iter([0, 25, 90])
    reader.getNectar = lambda nectar, screen: next(reads[nectar])
    assert reader.getNectars() == [40, 40, 40, 40, 25]


BEFORE = STEADY[:10]
UNREADABLE = [0] * 100


def read_between_gaps(first, count):
    """count rising readings from first, each after a long stretch where honey could not be read."""
    return [value for index in range(count) for value in UNREADABLE + [first + index * B // 1000]]


@pytest.mark.parametrize("drop, reads_needed", [(50 * B, 5), (200 * B, 15)], ids=["spent", "spent to fewer digits"])
def test_spending_is_confirmed_by_readings_after_unreadable_stretches(drop, reads_needed):
    for reads, expected in ((reads_needed - 1, 0), (reads_needed, drop)):
        series = BEFORE + read_between_gaps(BEFORE[-1] - drop, reads)
        assert FinalReport._normalizeHoney(series, baseline=START)[1] == expected


def test_a_spike_is_checked_against_the_reading_after_an_unreadable_stretch():
    series = BEFORE + [BEFORE[-1] + 500 * B] + UNREADABLE + [BEFORE[-1] + B]
    assert max(FinalReport._normalizeHoney(series, baseline=START)[0]) == BEFORE[-1] + B


def lines_run(function, *args):
    """Lines executed, counting every pass of a loop or comprehension. Unlike time, this is the same on any computer."""
    count = 0

    def trace(frame, event, arg):
        nonlocal count
        count += event == "line"
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        function(*args)
    finally:
        sys.settrace(previous)
    return count


@pytest.mark.parametrize("read_every", [1, 10], ids=["every reading", "mostly unreadable"])
def test_repairing_honey_takes_time_in_proportion_to_the_session(read_every):
    def work(minutes):
        series = [START + minute * B if minute % read_every == 0 else 0 for minute in range(minutes)]
        return lines_run(FinalReport._normalizeHoney, series, START)

    # four times the session is about four times the work, not sixteen
    assert work(4000) < work(1000) * 6


def shrink(screen, *slots):
    """Draw these tiles smaller over scenery, as a buff that just changed is."""
    screen = screen.copy()
    for slot in slots:
        tile = screen[8:84, slot * 76:(slot + 1) * 76].copy()
        screen[:, slot * 76:(slot + 1) * 76] = (90, 90, 90)
        screen[16:76, slot * 76 + 8:slot * 76 + 68] = cv2.resize(tile, (60, 60), interpolation=cv2.INTER_AREA)
    return screen


def test_the_buff_bar_continues_past_two_shrunken_tiles():
    screen = shrink(bar("buff-bar-beesmas-retina"), 10, 11)
    assert detector().buffBarWidth(screen) == 16 * 76
    assert detector().findFillTile(screen, "festive_blessing")[0] // 76 == 13


def test_no_stats_file_is_not_a_failed_history_save(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(interactive.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(interactive.settingsManager, "getUserDataDir", lambda: str(tmp_path))
    interactive.archiveSession(SimpleNamespace(), {})
    assert capsys.readouterr().out == ""
    assert not (tmp_path / "report_history").exists()


def test_permission_error_on_stats_file_still_warns(monkeypatch, tmp_path, capsys):
    if os.name != "posix" or os.geteuid() == 0:
        pytest.skip("needs POSIX file permissions, which root bypasses")
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "hourly_report_stats.pkl").write_bytes(b"fixture")
    monkeypatch.setattr(interactive.settingsManager, "getUserDataPath", lambda name: str(locked / name))
    monkeypatch.setattr(interactive.settingsManager, "getUserDataDir", lambda: str(locked))
    os.chmod(locked, 0)
    try:
        interactive.archiveSession(SimpleNamespace(), {})
    finally:
        os.chmod(locked, 0o700)  # let tmp_path cleanup remove it
    assert "Could not save the session to the report history" in capsys.readouterr().out


def test_the_home_summary_has_the_last_sessions_totals(monkeypatch, tmp_path):
    from modules.reports import statistics
    from modules.reports.hourly import HourlyReport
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
