"""Reports keep counting through spent honey, large conversions and misreads, and only read buffs from the buff bar."""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.reports import buffs, drawer, hourly, interactive, item_monitor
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


@pytest.mark.parametrize("gatherMinutes, bag, hint", [
    # the guide's charts: the bag at each minute of a gather, then of the trip home
    (3, [35, 70, 97, 30, 0], "Likely overfilling: the bag was full in under 6 minutes in 5 of 5 gathers"),
    (10, [2, 5, 5, 8, 10, 12, 12, 10, 18, 98, 50, 0], "Likely underfilling: the bag was still under 50% near the end of 5 of 5 gathers"),
    (11, [2, 5, 5, 8, 10, 12, 12, 20, 24, 24, 28, 10], "Likely underfilling: the bag was still under 50% near the end of 5 of 5 gathers"),
    (9, [10, 15, 25, 35, 45, 55, 62, 70, 98, 40, 0], None),  # ideal
    (3, [10, 15, 20, 5, 0], None),  # cut short by something else
    (10, [0] * 12, None),  # the bag was never read
])
def test_the_interactive_report_says_when_the_bag_fills_too_fast_or_too_slowly(gatherMinutes, bag, hint):
    def report(cycles):
        gather = [0] * 10 + ([1] * gatherMinutes * 10 + [0] * (len(bag) - gatherMinutes) * 10) * cycles
        return interactive._fillHint({"t0": 60, "step": 60, "values": [0] + bag * cycles}, {"t0": 0, "step": 6, "gather": gather})

    assert report(5) == hint
    assert report(2) is None  # too few gathers to say


@pytest.mark.parametrize("stride", [1, 4])
def test_the_session_bag_and_gathers_stay_put_while_the_same_minute_is_saved_again(stride):
    start = 1_800_000_000  # the start of a minute
    placed = set()
    for samples in range(301, 311):  # saves six seconds apart, from 30:00 to 30:54
        kept = [1] * len(range(0, samples, stride))
        report = SimpleNamespace(
            hourlyReportStats={"start_time": start}, sessionReportStats={"honey_per_min": [1] * 31, "backpack_per_min": list(range(1, 32))},
            sessionUptimeStride=stride, sessionUptimeSampleCount=samples,
            sessionUptimeBuffsValues={"focus": kept}, sessionBuffGatherIntervals=kept)
        data = interactive._session(report, start + (samples - 1) * 6, ["focus"])
        placed.add((data["backpack"]["t0"], tuple(data["backpack"]["values"]), data["buffs"]["t0"]))
    assert placed == {(0, tuple(range(1, 32)), 0)}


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
    monkeypatch.setattr(reports.ocr, "ocrFunc", lambda image: [textBox(texts[image.height], 0, 200)])
    host = reports.ReportMixin()
    host.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, yOffset=21)
    assert host.getHoney() == honey


def textBox(text, left, right, top=8):
    return [((left, top), (right, top), (right, top + 20), (left, top + 20)), (text, 1)]


def readHoney(monkeypatch, plain, clean=()):
    """The honey read from these text boxes, and how many pictures were read."""
    pytest.importorskip("mss")
    from PIL import Image
    from modules.macro import reports
    monkeypatch.setattr(reports, "mssScreenshot", lambda *args: Image.new("RGB", (245, 36)))
    reads = []

    def ocrFunc(image):
        # a black picture stays black until the outline is removed, which turns it white
        reads.append(image)
        return list(clean if image.getpixel((0, 0)) == (255, 255, 255) else plain)

    monkeypatch.setattr(reports.ocr, "ocrFunc", ocrFunc)
    host = reports.ReportMixin()
    host.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, yOffset=21)
    return host.readHoney(), len(reads)


def test_a_number_with_every_comma_is_read_once(monkeypatch):
    assert readHoney(monkeypatch, [textBox("Honey", 0, 40), textBox("349,315", 50, 120)]) == (349315, 1)


@pytest.mark.parametrize("plain, clean, honey", [
    ("3495315", "349,315", 349315),
    ("3085155,653", "308,155,653", 308155653),
    ("726,9305038", "726,930,038", 726930038),
    ("308.155653", "308,155,653", 308155653),
])
def test_a_number_missing_commas_is_read_again_without_the_outline(monkeypatch, plain, clean, honey):
    assert readHoney(monkeypatch, [textBox(plain, 50, 150)], [textBox(clean, 50, 150)]) == (honey, 2)


@pytest.mark.parametrize("clean", ["", "5,052", "1,234,567,890,123", "349315"])
def test_a_worse_read_without_the_outline_is_not_used(monkeypatch, clean):
    assert readHoney(monkeypatch, [textBox("5052209227", 50, 150)], [textBox(clean, 50, 150)])[0] == 5052209227


# a popup over the number, so neither read is it
@pytest.mark.parametrize("plain, clean", [("49,9672", "49,967"), ("40,267,", "40,267"), ("50,68750325313", "50,687,033,213")])
def test_a_covered_number_is_not_guessed(monkeypatch, plain, clean):
    assert readHoney(monkeypatch, [textBox(plain, 50, 150)], [textBox(clean, 50, 150)])[0] is None


# a comma that was read, or a digit other than a 5, is not the reader taking a comma for a digit
@pytest.mark.parametrize("plain, clean", [("1234,567,890", "34,567,890"), ("349315789", "34,315,789"),
                                          ("123567890", "12,567,890")])
def test_a_shorter_read_without_the_outline_keeps_the_first(monkeypatch, plain, clean):
    honey = int(plain.replace(",", ""))
    assert readHoney(monkeypatch, [textBox(plain, 50, 150)], [textBox(clean, 50, 150)])[0] == honey


@pytest.mark.parametrize("boxes, honey", [
    # split over two boxes, listed right one first
    ([textBox(",338 ", 215, 250, top=6), textBox("Honey", 0, 40), textBox("39,644,257", 50, 218)], 39644257338),
    ([textBox("790,007,", 50, 120), textBox("744", 122, 160)], 790007744),
    # the rate lost its "(+", and popups sit on their own line
    ([textBox("533,110/sec", 190, 240), textBox("5,038,974", 50, 150)], 5038974),
    ([textBox("15", 0, 30, top=34), textBox("49,644,882", 50, 150)], 49644882),
    ([textBox("15", 0, 30, top=17), textBox("49,644,882", 50, 150)], 49644882),
    # the end of the number boxed twice
    ([textBox("349,315", 50, 150), textBox("315", 110, 150)], 349315),
    ([textBox("349,315", 50, 150), textBox("315", 111, 152)], 349315),
])
def test_text_boxes_are_read_left_to_right(monkeypatch, boxes, honey):
    assert readHoney(monkeypatch, boxes)[0] == honey


def test_the_converting_message_says_where_the_balloon_honey_comes_from():
    pytest.importorskip("mss")
    from modules.macro.hive import convertReport
    start, end = 15236907330975, 15278461330975
    made = ["Honey made from the balloon: 41.554B", "Your honey went from 15,236,907,330,975 to 15,278,461,330,975"]
    assert convertReport("3m 10s", None, start, end) == ("Finished converting (Time: 3m 10s)", made)
    assert convertReport("3m 10s", None, start, end, exact=True)[1] == ["Honey made from the balloon: 41,554,000,000", made[1]]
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


def keepReports(monkeypatch, folder, **profiles):
    """Save each profile with its own number of past sessions to keep; None is a profile from before the setting."""
    settings = interactive.settingsManager
    monkeypatch.setattr(settings, "getUserDataDir", lambda: str(folder))
    monkeypatch.setattr(settings, "getProfilesDir", lambda: str(folder / "profiles"))
    monkeypatch.setattr(settings, "getProfilePath", lambda name: str(folder / "profiles" / name))
    for name, keep in profiles.items():
        (folder / "profiles" / name).mkdir(parents=True, exist_ok=True)
        text = "hourly_report_time_format=24\n" + ("" if keep is None else "report_history_sessions=%s\n" % keep)
        (folder / "profiles" / name / "generalsettings.txt").write_text(text)


def savedSessions(count):
    for start in range(1, count + 1):
        interactive._saveEntry("session", {"kind": "session", "origin": start, "honey": {"total": [0, 1]}, "earned": 1,
                                           "perHour": 1, "sessionTime": 600, "counts": {}})
    return [entry["id"] for entry in interactive.listHistory()["sessions"]]


@pytest.mark.parametrize("profiles, kept, limit", [
    ({"main": None}, 10, 10),
    ({"main": 3}, 3, 3),
    ({"main": 15}, 15, 15),
    ({"main": 0}, 30, None),
    ({"main": 3, "other": 12}, 12, 12),  # both add to one history, so switching profile must not delete reports
    ({"main": 3, "other": 0}, 30, None),
    ({"main": "abc"}, 30, None),  # unreadable: nothing is deleted
    ({"main": True}, 30, None),  # not a number
])
def test_as_many_past_sessions_are_kept_as_the_player_asks_for(monkeypatch, tmp_path, profiles, kept, limit):
    keepReports(monkeypatch, tmp_path, **profiles)
    assert savedSessions(30) == ["session-%d" % start for start in range(30, 30 - kept, -1)]
    assert len(list((tmp_path / "report_history").glob("session-*.json"))) == kept
    assert interactive.listHistory()["limits"] == {"sessions": limit, "hours": 24}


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


class HourlyLoop:
    """The macro's report loop with a clock moved by hand, one look a minute and a honey bar that gains 1B a minute."""
    def __init__(self, monkeypatch, folder, start):
        pytest.importorskip("mss")
        from modules.macro import reports
        self.reports, self.now, self.sent, self.lump = reports, datetime.fromisoformat(start).timestamp(), [], (0, 0)
        self.started, self.paused = self.now, 0
        loop = self

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.fromtimestamp(loop.now)

        clock = SimpleNamespace(time=lambda: loop.now, monotonic=lambda: loop.now, sleep=lambda seconds: None)
        for module in (reports, drawer, interactive):
            monkeypatch.setattr(module, "datetime", Clock)
            monkeypatch.setattr(module, "time", clock)
        monkeypatch.setattr(hourly, "time", clock)
        monkeypatch.setattr(hourly, "saveReportCanvas", lambda canvas, path: None)
        monkeypatch.setattr(hourly.settingsManager, "getUserDataPath", lambda name: str(folder / name))
        monkeypatch.setattr(hourly.settingsManager, "getUserDataDir", lambda: str(folder))
        self.report = hourly.HourlyReport(SimpleNamespace(getBuffsWithImage=lambda found: [0] * len(found), getNectars=lambda: [0] * 5))
        self.report.resetAllStats()
        assert self.report.reportHour == 0
        self.report.reportHour = reports.hourStart(self.now)  # what the macro does when it starts
        host = self.host = reports.ReportMixin()
        host.setdat, host.hourlyReport = {"item_monitor": False}, self.report
        host.itemMonitor = SimpleNamespace(reset_hourly=lambda: None)
        host.logger = SimpleNamespace(webhook=lambda *args, **kwargs: pytest.fail(str(args)), hourlyReport=self.send)
        host.status, host.prevMin, host.prevSec, host.lastHourlyReport = SimpleNamespace(value=""), -1, -1, 0
        host.readHoney, host.getBackpack = self.honey, lambda: 50

    def honey(self):
        at, amount = self.lump
        return int(START + (self.now - self.started - self.paused) * B / 60 + (amount if at and self.now >= at else 0))

    def send(self, *args, **kwargs):
        self.sent.append((datetime.fromtimestamp(self.now).strftime("%H:%M"), self.report.hourlyReportDrawer._timeLabels()[0]))

    def begin(self):
        self.report.setSessionStats(self.honey(), self.now)

    def runUntil(self, end):
        while self.now < datetime.fromisoformat(end).timestamp():
            self.host.hourlyReportBackgroundOnce()
            self.now += 60

    def hours(self):
        """Honey of the finished hours in B, oldest first."""
        return [round(hour["honey"] / B, 2) for hour in hourly.settingsManager.loadUserLiteral("hourly_report_history.txt")][::-1]


def test_full_hours_are_reported_once_and_add_up_to_the_session(monkeypatch, tmp_path):
    """The honey made between the last reading of an hour and the first of the next used to be in no hour."""
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T13:00:05")
    loop.begin()
    loop.lump = datetime(2026, 12, 26, 14, 59, 30).timestamp(), 20 * B  # a conversion after the last reading
    loop.runUntil("2026-12-26T16:01:00")
    assert loop.sent == [("14:00", "13:00"), ("15:00", "14:00"), ("16:00", "15:00")]
    assert loop.hours() == [59, 60, 80]
    # the session also has the first reading of the hour that has just begun
    assert loop.report.sessionHoney() / B == sum(loop.hours()) + 1
    saved = [interactive.loadEntry(hour["id"]) for hour in interactive.listHistory()["hours"]][::-1]
    assert [round(hour["earned"] / B, 2) for hour in saved] == loop.hours()
    assert [hour["from"] for hour in saved] == [0, 0, 0]
    assert [round(hour["perHour"] / B, 2) for hour in interactive.listHistory()["hours"]][::-1] == [60, 60, 80]


def test_a_pause_over_the_start_of_an_hour_does_not_join_two_hours(monkeypatch, tmp_path):
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T14:01:05")
    loop.begin()
    loop.runUntil("2026-12-26T14:58:00")
    loop.now, loop.paused = loop.now + 240, 240  # 14:58 to 15:02
    loop.runUntil("2026-12-26T16:01:00")
    assert loop.sent == [("15:02", "14:00"), ("16:00", "15:00")]
    assert loop.hours() == [56, 58]
    starts = [datetime.fromtimestamp(hour["start"]).hour for hour in interactive.listHistory()["hours"]]
    assert starts == [15, 14]


def test_a_pause_that_ends_in_a_kick_does_not_join_two_hours(monkeypatch, tmp_path):
    """The app saves the disconnect before it restarts the macro, which made the hour before look like this one."""
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T14:01:05")
    loop.begin()
    loop.runUntil("2026-12-26T14:50:00")
    loop.now, loop.paused = loop.now + 1800, 1800
    app = hourly.HourlyReport(SimpleNamespace())
    app.loadHourlyReportData()
    app.addHourlyStat("disconnects", 1)
    app.saveHourlyReportData()
    loop.report = loop.host.hourlyReport = hourly.HourlyReport(loop.report.buffDetector)  # the new macro process
    loop.report.loadHourlyReportData()
    loop.runUntil("2026-12-26T16:01:00")
    assert loop.sent == [("15:20", "14:00"), ("16:00", "15:00")]


def test_a_report_sent_hours_late_is_kept_as_the_hour_it_covers(monkeypatch, tmp_path):
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T14:01:05")
    loop.begin()
    items = []
    monkeypatch.setattr(item_monitor, "generate_item_report", lambda snapshot, *args, **kwargs: items.append(snapshot["hour_start"]) or ("", None))
    loop.host.setdat["item_monitor"] = True
    loop.host.itemMonitor.get_snapshot = lambda: {"collected_items": {"Honey": 5}}
    loop.host.itemMonitor.tick = loop.host.itemMonitor.update = lambda *args, **kwargs: None
    loop.runUntil("2026-12-26T14:50:00")
    loop.now += 7200
    loop.host.hourlyReportBackgroundOnce()
    assert loop.sent == [("16:50", "14:00")]
    assert [datetime.fromtimestamp(hour["start"]).hour for hour in interactive.listHistory()["hours"]] == [14]
    assert [datetime.fromtimestamp(start).hour for start in items] == [14]


def test_a_clock_set_back_over_the_hour_sends_no_second_report(monkeypatch, tmp_path):
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T14:01:05")
    loop.begin()
    loop.runUntil("2026-12-26T15:00:30")
    loop.now = datetime(2026, 12, 26, 14, 59, 57).timestamp()
    loop.runUntil("2026-12-26T15:10:00")
    assert [covers for _, covers in loop.sent] == ["14:00"]
    assert loop.hours() == [58]


@pytest.mark.parametrize("start", ["2026-12-26T15:00:20", "2026-12-26T14:59:50"])
def test_starting_around_the_hour_sends_no_empty_report(monkeypatch, tmp_path, start):
    loop = HourlyLoop(monkeypatch, tmp_path, start)
    loop.runUntil("2026-12-26T15:02:00")  # still joining the game
    loop.begin()
    loop.runUntil("2026-12-26T15:59:59")
    assert loop.sent == [] and loop.hours() == []
    loop.runUntil("2026-12-26T16:01:00")
    assert loop.sent == [("16:00", "15:00")]


def test_an_hour_without_a_readable_honey_does_not_carry_the_start_over(monkeypatch, tmp_path):
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T13:00:05")
    loop.begin()
    loop.host.readHoney = lambda: None
    loop.runUntil("2026-12-26T14:00:01")
    loop.host.readHoney = loop.honey
    loop.runUntil("2026-12-26T15:01:00")
    assert loop.hours() == [0, 59]


@pytest.mark.parametrize("savedHour, savedAgo, hour", [
    (datetime(2026, 12, 26, 14).timestamp(), 0, 14), (0, 0, 15), (0, 600, 14), (0, None, 15)])
def test_a_restarted_macro_knows_which_hour_its_saved_stats_are_from(monkeypatch, savedHour, savedAgo, hour):
    """A crash at 14:55 with the restart at 15:05 must still report the hour from 14:00."""
    pytest.importorskip("mss")
    from modules.macro import core
    now = datetime(2026, 12, 26, 15, 5).timestamp()
    monkeypatch.setattr(core, "time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr(core.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(core.FailureRecorder, "start", lambda self: self)
    nothing = lambda *args, **kwargs: None
    host = SimpleNamespace(
        logger=SimpleNamespace(), resetAFBSessionTimings=nothing, tadAltSync=SimpleNamespace(initialize_alts=nothing), setdat={}, run=None, conversions=0,
        hourlyReport=SimpleNamespace(loadHourlyReportData=nothing, reportHour=savedHour, snapshotSavedAt=0 if savedAgo is None else now - savedAgo),
        robloxWindow=SimpleNamespace(multi=1), background=nothing, hourlyReportBackground=nothing, rejoin=lambda: False)
    assert core.macro.start(host) is False
    assert datetime.fromtimestamp(host.hourlyReport.reportHour) == datetime(2026, 12, 26, hour)


def test_a_late_item_report_is_labelled_with_the_hour_it_covers(monkeypatch):
    labels = []
    monkeypatch.setattr(item_monitor.ItemReportDrawer, "_drawTimeline", lambda self, *args: labels.append(self._base._timeLabels()[0]))
    monkeypatch.setattr(item_monitor.ItemReportDrawer, "_drawTopThree", lambda *args: None)
    items = {"collected_items": {"Honey": 5}}
    for snapshot in ({**items, "hour_start": datetime(2026, 12, 26, 3).timestamp()}, items):
        item_monitor.ItemReportDrawer().draw(snapshot)
    assert labels[0] == "03:00"
    ended = datetime.now()
    assert labels[1] in {(ended - timedelta(minutes=minutes)).strftime("%H:00") for minutes in (0, 1, 2)}


def test_without_a_pause_each_hour_is_reported_when_it_ends(monkeypatch, tmp_path):
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T13:20:05")
    loop.begin()
    loop.runUntil("2026-12-26T15:01:00")
    assert loop.sent == [("14:00", "13:00"), ("15:00", "14:00")]
    assert loop.hours()[0] == 39  # the first hour has no hour before it to start from
    assert loop.report.sessionHoney() / B == 100
    assert len(loop.report.sessionReportStats["honey_per_min"]) == 101


@pytest.mark.parametrize("scale", [1, 2])
def test_nectar_retries_a_tinted_fragment_but_keeps_a_low_fill(monkeypatch, scale):
    reader = BuffDetector(SimpleNamespace(multi=scale, isRetina=scale == 2, display_type="retina"))
    monkeypatch.setattr(buffs, "adjustImage", lambda *args: None)
    monkeypatch.setattr(buffs, "locateTransparentImage", lambda *args: (1, (2 * scale, 0)))
    monkeypatch.setattr(buffs.time, "sleep", lambda _: None)
    reader.nectars = {"comforting": reader.nectars["comforting"]}
    frame = np.zeros((45 * scale, 40 * scale, 4), np.uint8)
    frame[38 * scale:40 * scale, :4 * scale] = (179, 158, 126, 255)
    low = frame.copy()
    low[36 * scale:40 * scale] = (179, 158, 126, 255)
    frames = iter([frame, low])
    reader.screenshotBuffArea = lambda: next(frames)
    assert reader.getNectars() == [10]


def test_a_nectar_that_fails_to_read_keeps_the_others(monkeypatch):
    reader = BuffDetector(SimpleNamespace(multi=1, isRetina=False, display_type="retina"))
    monkeypatch.setattr(buffs.time, "sleep", lambda _: None)
    captures = []

    def capture():
        captures.append(1)
        if len(captures) == 2:
            raise OSError("capture")

    def read(name, screen):
        if name in broken:
            raise ValueError(name)
        return level

    reader.screenshotBuffArea, reader.getNectar = capture, read
    level, broken = 0, set()
    assert reader.getNectars() == [0] * 5  # a failed capture doesn't hide that the bar has no nectar
    captures.clear()
    level, broken = 99, {"invigorating"}
    assert dict(zip(reader.nectars, reader.getNectars())) == {name: 0 if name in broken else 99 for name in reader.nectars}
    broken = set(reader.nectars)
    with pytest.raises(ValueError):
        reader.getNectars()


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("image, tile", [("buff-bar-retina", 10), ("buff-bar-beesmas-retina", 12), ("buff-bar-puppy-retina", None)])
def test_pop_star_is_found_on_real_buff_bars(image, tile, scale):
    reader = BuffDetector(SimpleNamespace(multi=scale, isRetina=scale == 2, display_type="retina"))
    bar = cv2.imread(str(Path(__file__).parent / f"{image}.png"))
    if scale == 1:
        bar = cv2.resize(bar, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    found = reader.findDrainedPopStar(bar)
    assert (found and found[0]) == (tile and tile * 38 * scale)


@pytest.mark.parametrize("scale", [1, 2])
def test_two_animated_tiles_and_a_final_haste(monkeypatch, tmp_path, scale):
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T13:00:06")
    host = loop.host
    host.multi = scale
    host.robloxWindow = SimpleNamespace(multi=scale, isRetina=scale == 2, yOffset=0, display_type="retina")
    host.buffDetector = reader = BuffDetector(host.robloxWindow)
    host.setdat["hourly_report_uptime_buffs"] = ["blessing", "popstar", "bomb_combo", "haste", "melody"]
    host.hasteCompensation = SimpleNamespace(readHasteCount=lambda screen, x: 3 if 114 * scale <= x < 124 * scale else 9)
    frame = np.zeros((45, 220, 4), np.uint8)
    frame[6:44, :38, :3] = (42, 189, 182)
    frame[10:25, 8:24, :3] = (227, 82, 48)
    frame[:, 38:81, :3] = (114, 103, 81)
    frame[12:30, 45:64, :3] = (220, 207, 142)
    frame[14:19, 50:55, :3] = (241, 234, 201)
    frame[6:44, 114:152, :3] = 240
    frame[3:, 81:119, :3] = 39
    frame[35:, 86:116, :3] = 243
    reader.screenshotBuffArea = lambda: cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    reader.getBuffQuantityFromDetectedRect = lambda screen, rect, **kw: {0: "45", 81 * scale: "10"}[rect[0]]
    host.hourlyReportBackgroundOnce()
    for key, count in (("blessing", 45), ("popstar", 1), ("bomb_combo", 10), ("haste", 3), ("melody", 0)):
        assert loop.report.uptimeBuffsValues[key][1] == count

    monkeypatch.setattr(buffs.virtual_display, "active", lambda: True)
    assert reader.buffConditionsMet(["popstar"])
    frame[14:19, 50:55, :3] = 0
    assert not reader.buffConditionsMet(["popstar"])


@pytest.mark.parametrize("row, count", [(0, 29), (1, 29), (2, 0)])
def test_the_blessing_row_is_read_over_any_scenery(monkeypatch, tmp_path, row, count):
    """Its tile is see-through: over yellow scenery the row stayed empty while the sidebar read the buff."""
    monkeypatch.chdir(Path(__file__).parents[1] / "src")
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T13:00:06")
    host = loop.host
    host.multi = 1
    host.robloxWindow = SimpleNamespace(multi=1, isRetina=False, yOffset=0, display_type="built-in")
    host.buffDetector = reader = BuffDetector(host.robloxWindow)
    host.setdat["hourly_report_uptime_buffs"] = ["blessing"]
    sheet = cv2.imread(str(Path(__file__).parent / "buff-bar-blessing-standard.png"))
    strip = cv2.cvtColor(sheet[45 * row:45 * (row + 1)], cv2.COLOR_BGR2BGRA)
    reader.screenshotBuffArea = lambda: strip.copy()
    slots = []
    reader.getBuffQuantityFromImgOcrRobust = lambda *args, **kwargs: "29"
    crop = reader._tileCropRight
    reader._tileCropRight = lambda screen, cropX, iconX, buff: slots.append(iconX // 38) or crop(screen, cropX, iconX, buff)
    host.hourlyReportBackgroundOnce()
    assert loop.report.uptimeBuffsValues["blessing"][1] == count
    assert slots == ([4] if count else [])
