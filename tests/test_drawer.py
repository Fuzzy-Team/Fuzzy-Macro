import base64
import io
import pickle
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
