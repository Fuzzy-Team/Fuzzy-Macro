import re

from hypothesis import given, example, strategies as st

from modules.reports.drawer import HourlyReportDrawer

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
