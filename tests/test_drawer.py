import base64
import io
import os
import pickle
import time
import re
import threading
from datetime import datetime
from types import SimpleNamespace

import pytest
from hypothesis import given, example, strategies as st
from PIL import Image

from modules.misc import settingsManager
from modules.reports.buffs import NATRO_BUFF_CHARACTER_TEMPLATES, capUptimeStacks, uptimeChartMax
from modules.reports import drawer
from modules.reports.drawer import HourlyReportDrawer
from modules.reports.final import FinalReportDrawer
from modules.reports.hourly import HourlyReport
from modules.submacros.hasteCompensation import HasteCompensationRevamped

_SECONDS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def _display(seconds, units=None):
    # displayTime does not use any drawer state
    if units is None:
        return HourlyReportDrawer.displayTime(None, seconds)
    return HourlyReportDrawer.displayTime(None, seconds, units)


@given(st.integers(0, 10**8))
@example(1)
@example(60)
@example(3601)
def test_display_time_adds_back_to_the_input(seconds):
    """A duration of exactly one of a unit (1s, 1m, 1h) used to drop that unit."""
    out = _display(seconds)
    total = sum(int(n) * _SECONDS[u] for n, u in re.findall(r"(\d+)([wdhms])", out))
    assert total == seconds or (seconds == 0 and out == "0s")


@given(st.integers(0, 10**8), st.sets(st.sampled_from("wdhms"), min_size=1))
def test_display_time_only_uses_requested_units(seconds, units):
    """Only the requested units may appear in the output."""
    out = _display(seconds, sorted(units))
    if out == "0s":  # nothing to show in the requested units
        return
    assert set(re.findall(r"\d+([a-z])", out)) <= units


def test_unfound_buff_stack_falls_back_to_the_uptime_samples():
    """The detector returns "0" as text when the buff is not on screen; that must not hide the uptime sample."""
    drawer = HourlyReportDrawer.__new__(HourlyReportDrawer)  # these helpers use no drawer state
    value = lambda stack: drawer._hourlyBuffValue(
        "wealth_clock", ["wealth_clock"], [stack], {"wealth_clock": [0, 3, 0]})
    assert value("0") == 3
    assert value(0) == 3
    assert value("4") == "4"


def test_uptime_samples_never_exceed_the_buff_stack_cap():
    """A misread stack (haste x1000) used to fill the report graph and inflate its average."""
    report = HourlyReport.__new__(HourlyReport)  # recording a sample only needs these
    report.uptimeBuffsValues, report.sessionUptimeBuffsValues = {}, {}
    report.sessionUptimeSampleCount, report.sessionUptimeStride = 0, 1
    report.buffGatherIntervals, report.sessionBuffGatherIntervals = [0] * 600, []
    report.recordUptimeSample(0, {"haste": 1000, "inspire": 37, "blue_boost": 31},
                              monitoredBuffs=["haste", "inspire", "blue_boost"])
    recorded = {key: values[0] for key, values in report.sessionUptimeBuffsValues.items()}
    assert recorded == {"haste": 10, "inspire": 37, "blue_boost": 10}


def test_hive_combo_stacks_are_kept_but_misreads_are_not():
    """Hive combos raise some caps (11x Red Boost is real); anything they can't reach still counts as the usual cap."""
    assert [capUptimeStacks("red_boost", value) for value in (10, 11, 16, 17, 10000)] == [10, 11, 16, 10, 10]
    assert [capUptimeStacks("haste", value) for value in (12, 13)] == [12, 10]
    assert capUptimeStacks("inspire", 51) == 50  # no combo raises it


def test_buff_chart_grows_only_when_a_combo_raised_the_stacks():
    assert uptimeChartMax("boost", [[0, 4], None, [10, None]]) == 10
    assert uptimeChartMax("boost", [[0, 13], [11], []]) == 13


@pytest.mark.parametrize("count", range(1, 13))
def test_haste_count_reads_every_stack_up_to_the_combo_cap(count):
    """12 used to read as 2 and 11 as 10, because only one digit was matched."""
    haste = HasteCompensationRevamped.__new__(HasteCompensationRevamped)
    haste.robloxWindow = SimpleNamespace(isRetina=False, multi=1)
    haste.countBitmaps = haste._loadCountBitmaps()
    screen = Image.new("RGBA", (200, 48), (40, 40, 40, 255))
    digits = [int(digit) for digit in str(count)] if count > 1 else []
    for i, digit in enumerate(digits):
        if digit:  # there is no template for 0
            glyph = Image.open(io.BytesIO(base64.b64decode(NATRO_BUFF_CHARACTER_TEMPLATES[digit]))).convert("RGBA")
            screen.alpha_composite(glyph, (92 - 6 * (len(digits) - i), 24))
    assert haste.readHasteCount(screen, 58) == count


def test_saved_stacks_above_the_cap_are_cut_on_load(tmp_path, monkeypatch):
    path = tmp_path / "stats.pkl"
    path.write_bytes(pickle.dumps({"hourlyReportStats": {}, "uptimeBuffsValues": {"haste": [0, 31, 4]},
                                   "sessionUptimeBuffsValues": {"haste": [20]}}))
    report = HourlyReport.__new__(HourlyReport)
    report._saveLock, report._dirty = threading.RLock(), False
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(path))
    report.loadHourlyReportData(quarantine=False)
    assert report.uptimeBuffsValues == {"haste": [0, 10, 4]}
    assert report.sessionUptimeBuffsValues == {"haste": [10]}


def drawnReport(monkeypatch, now, start, readings, slots, cardLayout=True, session=False):
    """Draws a report of steady 1M/s honey with a Melody that is on in every sample. Returns the honey and backpack
    values it plots and the texts it writes."""
    moment = datetime.fromisoformat(now)

    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment

    monkeypatch.setattr(drawer, "datetime", Now)
    monkeypatch.setattr(drawer, "time", SimpleNamespace(time=moment.timestamp))
    monkeypatch.setattr(drawer, "loadUserLiteral", lambda name: [])
    plotted, texts = [], []
    kind = FinalReportDrawer if session else HourlyReportDrawer
    if cardLayout:
        points = kind._points
        monkeypatch.setattr(kind, "_points", lambda self, values, box, top: plotted.append(list(values)) or points(self, values, box, top))
        text = kind._text
        monkeypatch.setattr(kind, "_text", lambda self, x, y, words, *args, **kwargs: texts.append(words) or text(self, x, y, words, *args, **kwargs))
    else:
        area = kind._drawAreaSeries
        monkeypatch.setattr(kind, "_drawAreaSeries", lambda self, graph, values, *args, **kwargs: plotted.append(list(values)) or area(self, graph, values, *args, **kwargs))
    startTime = datetime.fromisoformat(start).timestamp()
    stats = {"start_time": startTime, "start_honey": 10 ** 9, "backpack_per_min": [50] * readings}
    honey = [0] + [10 ** 6] * (readings - 1)
    melody = {"melody": [int(slots[0] <= i < slots[1]) for i in range(600)]}
    kwargs = dict(configuredUptimeBuffs=["melody"], configuredHourlyBuffs=[])
    report = kind(24, cardLayout=cardLayout)
    if session:
        report.drawFinalReport(stats, {"total_session_time": moment.timestamp() - startTime}, honey, 0, [10 ** 9], [], [], "",
                               melody, melody["melody"], **kwargs)
    else:
        report.drawHourlyReport(stats, moment.timestamp() - startTime, honey, 0, 0, [10 ** 9], [], [], "", melody, melody["melody"], **kwargs)
    report.releaseCanvas()
    return plotted[0], plotted[1], texts


def uptime(texts):
    return texts[texts.index("Melody") + 2]


@pytest.mark.parametrize("cardLayout", [True, False])
def test_the_first_hour_is_drawn_from_when_the_macro_started(monkeypatch, cardLayout):
    """20 minutes of readings used to fill the whole hour, and a buff that was always on read 33%."""
    honey, backpack, texts = drawnReport(monkeypatch, "2026-12-26T15:00:05", "2026-12-26T14:40:00", 20, (400, 600), cardLayout)
    assert honey == [0] * 41 + [10 ** 6] * 19
    assert backpack == [0] * 40 + [50] * 20
    if cardLayout:
        assert uptime(texts) == "100%"


@pytest.mark.parametrize("cardLayout", [True, False])
def test_a_report_asked_for_during_the_hour_stops_at_now(monkeypatch, cardLayout):
    honey, backpack, texts = drawnReport(monkeypatch, "2026-12-26T14:30:03", "2026-12-26T10:00:00", 31, (0, 301), cardLayout)
    assert honey == [0] + [10 ** 6] * 30 + [0] * 29
    assert backpack == [50] * 31 + [0] * 29
    if cardLayout:
        assert uptime(texts) == "100%"


def test_minutes_missed_by_a_rejoin_do_not_move_the_first_hour(monkeypatch):
    honey, backpack, _ = drawnReport(monkeypatch, "2026-12-26T15:00:05", "2026-12-26T14:40:00", 15, (400, 600))
    assert len(honey) == len(backpack) == 60
    assert backpack == [0] * 40 + [50] * 20


@pytest.mark.parametrize("readings", [60, 50])
@pytest.mark.parametrize("cardLayout", [True, False])
def test_a_full_hour_is_drawn_as_it_was_read(monkeypatch, cardLayout, readings):
    honey, backpack, texts = drawnReport(monkeypatch, "2026-12-26T15:00:05", "2026-12-26T10:00:00", readings, (0, 300), cardLayout)
    assert honey == [0] + [10 ** 6] * (readings - 1)
    assert backpack == [50] * readings
    if cardLayout:
        assert uptime(texts) == "50%"


@pytest.mark.parametrize("cardLayout", [True, False])
def test_a_session_report_still_fills_its_own_time_axis(monkeypatch, cardLayout):
    honey, backpack, texts = drawnReport(monkeypatch, "2026-12-26T15:00:05", "2026-12-26T14:40:00", 20, (400, 600), cardLayout, session=True)
    assert honey == [0] + [10 ** 6] * 19
    assert backpack == [50] * 20
    if cardLayout:
        assert uptime(texts) == "33%"


@pytest.fixture(name="savedHour")
def saved_hour_fixture(monkeypatch, tmp_path):
    pytest.importorskip("mss")
    import numpy as np
    from modules.macro import reports
    from modules.reports import hourly
    from modules.screen import virtual_display

    host = reports.ReportMixin()
    host.setdat = {"item_monitor": False, "hourly_report_uptime_buffs": ["melody"], "hourly_report_hourly_buffs": []}
    host.status = SimpleNamespace(value="gather_rose")
    host.robloxWindow = SimpleNamespace(yOffset=0)
    host.multi = 1
    host.prevMin = host.prevSec = -1
    host.buffDetector = SimpleNamespace(
        getBuffsWithImage=lambda keys: [0] * len(keys), getNectars=lambda: [0] * 5,
        screenshotBuffArea=lambda: np.zeros((90, 320, 4), dtype=np.uint8), buffBarWidth=lambda screen: 320,
        detectBuffColorInImage=lambda *args, **kwargs: (1, 1, 2, 2) if host.melody else None)
    host.logger = SimpleNamespace(webhook=lambda *args, **kwargs: pytest.fail(str(args)))
    clock = SimpleNamespace(time=lambda: host.now)
    for module in (reports, drawer, hourly):
        monkeypatch.setattr(module, "time", clock)
    dates = SimpleNamespace(now=lambda: datetime.fromtimestamp(host.now), fromtimestamp=datetime.fromtimestamp)
    for module in (reports, drawer):
        monkeypatch.setattr(module, "datetime", dates)
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(hourly, "saveReportCanvas", lambda canvas, path: None)
    plots, texts = [], []
    for name, index in (("_points", 0), ("_drawAreaSeries", 1), ("_text", 2)):
        original = getattr(HourlyReportDrawer, name)

        def observe(self, *args, index=index, original=original, **kwargs):
            if index == 2:
                texts.append(args[index])
            elif len(plots) < 2:
                plots.append(list(args[index]))
            return original(self, *args, **kwargs)

        monkeypatch.setattr(HourlyReportDrawer, name, observe)

    def run(start, duration, request, cards=True, off=0, old=False):
        host.now = host.lastHourlyReport = start
        host.getSettledHoney = lambda: 10**11 + int((host.now - start) // 60) * 60 * 10**6
        host.getBackpack = lambda: 11 + int((host.now - start) // 60)
        host.hourlyReport = HourlyReport(host.buffDetector)
        host.hourlyReport.setSessionStats(host.getSettledHoney(), start)
        for second in range(0, duration + 1, 6):
            host.now = start + second
            host.melody = second <= duration - off
            host.hourlyReportBackgroundOnce()
        path = tmp_path / "hourly_report_stats.pkl"
        if old:
            data = pickle.loads(path.read_bytes())
            if old == "unlabelled":
                data.pop("reportHour", None)
            data.pop("sampleRanges", None)
            path.write_bytes(pickle.dumps(data))
        os.utime(path, (host.now, host.now))
        host.now = request
        report = HourlyReport(host.buffDetector)
        report.loadHourlyReportData()
        # A disconnect can write the snapshot again hours after sampling stopped.
        report.addHourlyStat("disconnects", 1)
        report.saveHourlyReportData()
        os.utime(path, (request, request))
        report = HourlyReport(host.buffDetector)
        report.loadHourlyReportData()
        report.generateHourlyReport({**host.setdat, "hourly_report_card_layout": cards})
        assert report.sessionReportStats == host.hourlyReport.sessionReportStats | {"disconnects": 1}
        return report.hourlyReportDrawer._timeLabels(), plots[0], plots[1], texts

    return run


@pytest.mark.parametrize("cards", [True, False])
def test_stopped_hour_keeps_all_readings_at_their_minutes(savedHour, cards):
    labels, honey, pack, texts = savedHour(datetime(2026, 12, 26, 14, 40).timestamp(), 600,
                                          datetime(2026, 12, 26, 15, 2).timestamp(), cards)
    assert pack == [0] * 40 + list(range(11, 22)) + [0] * 9
    assert honey == [0] * 41 + [10**6] * 10 + [0] * 9
    assert labels[0] == "14:00"
    if cards:
        assert uptime(texts) == "100%"


def test_first_minute_is_not_the_end_of_the_previous_hour(savedHour):
    start = datetime(2026, 12, 26, 15).timestamp()
    labels, _, pack, texts = savedHour(start, 30, start + 32)
    assert labels[0] == "15:00"
    assert pack == [11] + [0] * 59
    assert uptime(texts) == "100%"


def test_uptime_counts_real_off_samples_but_not_idle_time(savedHour):
    start = datetime(2026, 12, 26, 14, 40).timestamp()
    _, _, _, texts = savedHour(start, 54, start + 300, off=24)
    assert uptime(texts) == "60%"


@pytest.mark.parametrize("old", ["unlabelled", "hour_only"])
def test_an_older_save_uses_the_saved_time(savedHour, old):
    start = datetime(2026, 12, 26, 14, 40).timestamp()
    labels, _, pack, texts = savedHour(start, 600, start + 1320, old=old)
    assert labels[0] == "14:00"
    assert pack[40:51] == list(range(11, 22))
    assert uptime(texts) == "100%"


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs a local clock with DST")
def test_spring_forward_labels_the_hour_before_the_jump(savedHour, monkeypatch):
    try:
        with monkeypatch.context() as zone:
            zone.setenv("TZ", "America/New_York")
            time.tzset()
            start = datetime(2026, 3, 8, 1, 40).timestamp()
            labels, _, pack, texts = savedHour(start, 1194, start + 1206)
            assert labels[0] == "01:00" and labels[-1] == "03:00"
            assert pack[40:] == list(range(11, 31))
            assert uptime(texts) == "100%"
    finally:
        time.tzset()


def test_a_reading_from_before_the_first_night_server_stays_out_of_the_next_hour(savedHour, monkeypatch):
    # Vic Hop reads honey right after Start, but its session starts at the first night server.
    start = datetime(2026, 12, 26, 15, 40).timestamp()

    class EarlyReading(HourlyReport):
        def setSessionStats(self, honey, startTime):
            self.recordHourSlot(datetime(2026, 12, 26, 14).timestamp(), 60, 10)
            self.recordHourSlot(datetime(2026, 12, 26, 14).timestamp(), 600, 100)
            self.reportHour = datetime(2026, 12, 26, 15).timestamp()  # The report loop moves the hour until the session starts.
            for stat, value in (("honey_per_min", honey), ("backpack_per_min", 5)):
                self.addHourlyStat(stat, value)
            super().setSessionStats(honey, startTime)

    monkeypatch.setitem(savedHour.__globals__, "HourlyReport", EarlyReading)
    labels, honey, pack, texts = savedHour(start, 600, start + 630)
    assert labels[0] == "15:00"
    assert pack == [0] * 40 + list(range(11, 22)) + [0] * 9
    assert honey == [0] * 41 + [10**6] * 10 + [0] * 9
    assert uptime(texts) == "100%"


def test_a_new_start_in_the_same_hour_keeps_its_own_minutes(tmp_path, monkeypatch):
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    report = HourlyReport(SimpleNamespace())
    report.recordHourSlot(3600, 60, 10)
    report.resetHourlyStats()
    report.recordHourSlot(3600, 60, 40)
    assert report.sampleRanges[60] == (40, 41)


@pytest.mark.parametrize("ranges, reportHour, expected", [
    ({"hour": 3600, 60: (58, 60)}, 3600, {"hour": 3600, 60: (5, 60)}),  # the 01:00 report is still due
    ({"hour": 3600, 60: (58, 60)}, 7200, {"hour": 7200, 60: (5, 6)}),
    ({60: (0, 5)}, 7200, {"hour": 7200, 60: (0, 6)}),  # saved before the hour was
], ids=["report-due", "new-hour", "older-save"])
def test_a_reading_starts_new_ranges_only_after_the_last_report(ranges, reportHour, expected):
    report = HourlyReport(SimpleNamespace())
    report.sampleRanges, report.reportHour = ranges, reportHour
    report.recordHourSlot(7200, 60, 5)
    assert (report.sampleRanges, report.reportHour) == (expected, reportHour)


def test_session_time_clears_the_legacy_pie(monkeypatch):
    from PIL import ImageDraw

    pies, labels = [], []
    drawPie, drawText = ImageDraw.ImageDraw.pieslice, ImageDraw.ImageDraw.text

    def pie(self, box, *args, **kwargs):
        pies.append(box)
        return drawPie(self, box, *args, **kwargs)

    def text(self, xy, words, *args, **kwargs):
        if words == "Session Time":
            labels.append(self.textbbox(xy, words, font=kwargs["font"]))
        return drawText(self, xy, words, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "pieslice", pie)
    monkeypatch.setattr(ImageDraw.ImageDraw, "text", text)
    drawnReport(monkeypatch, "2026-12-26T15:00:00", "2026-12-26T14:00:00", 60, (0, 600), False)
    assert labels[0][3] < max(box[1] for box in pies)
