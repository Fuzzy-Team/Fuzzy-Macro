from types import SimpleNamespace

import pytest

from modules.submacros import alarms


@pytest.fixture
def clock(monkeypatch):
    """The real alarm clock with a stand-in time and profile, and nothing counting or playing in the background."""
    alarm = {"id": "a1", "name": "Tea", "duration": 600, "alert": "sound"}
    now = SimpleNamespace(value=1000.0, profile="main", alarms={"main": [alarm], "copy": [dict(alarm)]})
    monkeypatch.setattr(alarms, "time", SimpleNamespace(monotonic=lambda: now.value))
    monkeypatch.setattr(alarms.settingsManager, "getCurrentProfile", lambda: now.profile)
    monkeypatch.setattr(alarms.settingsManager, "loadAllSettings", lambda: {"alarms": now.alarms[now.profile]})
    monkeypatch.setattr(alarms.AlarmClock, "_ensure_tick_thread", lambda self: None)
    now.clock = alarms.AlarmClock()
    return now


def test_a_duplicated_profile_does_not_take_over_the_running_alarm(clock):
    """A duplicated profile has alarms with the same ids, so it showed the first profile's countdown as its own."""
    clock.clock.start("a1")
    clock.value += 60
    assert clock.clock.status() == [{"id": "a1", "remaining": 540.0, "running": True, "alerting": False}]
    clock.profile = "copy"
    assert clock.clock.status() == [{"id": "a1", "remaining": 600.0, "running": False, "alerting": False}]
    clock.clock.start("a1")
    assert clock.clock.status()[0]["remaining"] == 600.0


def test_switching_profile_silences_the_other_profiles_alert(clock):
    clock.clock.start("a1")
    clock.clock._alerting["a1"] = ("Tea", "sound")
    clock.profile = "copy"
    assert not clock.clock.status()[0]["alerting"]
    assert not clock.clock._alerting


def test_editing_alarms_in_one_profile_keeps_the_countdown(clock):
    clock.clock.start("a1")
    clock.value += 60
    clock.alarms["main"] = [dict(clock.alarms["main"][0], name="Coffee"), {"id": "a2", "duration": 30}]
    assert [(row["remaining"], row["running"]) for row in clock.clock.status()] == [(540.0, True), (30.0, False)]
