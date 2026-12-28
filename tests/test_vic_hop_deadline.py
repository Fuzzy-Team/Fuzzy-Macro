import re
from types import SimpleNamespace

import pytest

from modules.macro import vicious


def search_route(monkeypatch, leave_after, announced=None):
    """Run the real Vic Hop route with stand-in movement. Every path and every field scan takes a minute."""
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(vicious, "time", SimpleNamespace(time=lambda: clock.now, sleep=lambda seconds: None))
    monkeypatch.setattr(vicious, "sleep", lambda seconds: None)
    scans, logs = [], []

    class Macro(vicious.ViciousMixin):
        setdat = {"macro_mode": "vic", "vic_hop_minutes_per_server": leave_after}
        vicServerStart = 0
        vicFields = ()
        viciousField = None
        keyboard = SimpleNamespace(press=lambda *_args: None)
        logger = SimpleNamespace(webhook=lambda _title, text, *_args, **_kwargs: logs.append(text))

        def viciousFightAnnouncedField(self):
            return True if announced is not None and clock.now >= announced * 60 else None

        def viciousSearchesAllFields(self):
            return True

        def runPath(self, _path):
            clock.now += 60
            return True

        def detectViciousBee(self):
            scans.append(clock.now / 60)
            clock.now += 60

        def set_task_status(self, *_args, **_kwargs):
            pass

        def disableShiftLock(self):
            pass

    result = Macro().viciousSearchRoute()
    checked = [match.group(1) for match in (re.match(r"(.+): no Vicious Bee detected", text) for text in logs) if match]
    return result, checked, scans, [text for text in logs if "moving on" in text]


@pytest.mark.parametrize("minutes,fields", [
    (1, []), (2, ["Pepper"]), (3, ["Pepper"]), (4, ["Pepper", "Mountain Top"]),
    (7, ["Pepper", "Mountain Top", "Spider"]),
])
def test_no_field_is_checked_once_the_servers_minutes_are_up(monkeypatch, minutes, fields):
    """Mountain Top is checked outside the shared search, so it was still scanned after the time ran out."""
    result, checked, scans, moving_on = search_route(monkeypatch, minutes)
    assert result is False
    assert checked == fields
    assert all(scan < minutes for scan in scans)
    assert moving_on == [f"{minutes} minutes in this server, moving on"]


def test_an_announced_vicious_bee_is_still_fought_when_time_is_up(monkeypatch):
    result, checked, _scans, moving_on = search_route(monkeypatch, 3, announced=3)
    assert result is True
    assert checked == ["Pepper"] and not moving_on


def test_no_limit_checks_every_field(monkeypatch):
    result, checked, _scans, moving_on = search_route(monkeypatch, 0)
    assert result is False
    assert checked == ["Pepper", "Mountain Top", "Spider", "Cactus", "Cactus back", "Rose"] and not moving_on
