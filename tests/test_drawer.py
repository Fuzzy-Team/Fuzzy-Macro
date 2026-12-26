import base64
import io
import pickle
import re
import threading
from types import SimpleNamespace

import pytest
from hypothesis import given, example, strategies as st
from PIL import Image

from modules.misc import settingsManager
from modules.reports.buffs import NATRO_BUFF_CHARACTER_TEMPLATES, capUptimeStacks, uptimeChartMax
from modules.reports.drawer import HourlyReportDrawer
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
