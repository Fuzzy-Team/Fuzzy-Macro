from types import SimpleNamespace

import pytest

from modules.misc import planter_clock, settingsManager
from modules.misc.macro_profile import MacroProfileStore

HOUR = 3600


@pytest.fixture
def clock(tmp_path, monkeypatch):
    '''A planter clock in a temporary user folder, with a settable wall clock and hold setting'''
    state = SimpleNamespace(now=1_000_000.0, hold=True)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(settingsManager, "loadSettings", lambda: {planter_clock.SETTING: state.hold})
    monkeypatch.setattr(planter_clock, "time", SimpleNamespace(time=lambda: state.now))
    return state


def run_macro(clock, seconds):
    planter_clock.beat(resumed=True)
    clock.now += seconds
    planter_clock.beat(resumed=False)


def test_is_the_wall_clock_before_the_macro_has_ever_run(clock):
    assert planter_clock.planterTime() == clock.now


def test_holds_a_timer_while_the_macro_is_not_running(clock):
    run_macro(clock, 60)
    harvest = planter_clock.planterTime() + 2 * HOUR
    clock.now += 5 * HOUR
    # readable while still stopped, before the macro settles the gap
    assert harvest - planter_clock.planterTime() == 2 * HOUR
    planter_clock.beat(resumed=True)
    assert harvest - planter_clock.planterTime() == 2 * HOUR


def test_held_time_is_counted_once_across_restarts(clock):
    run_macro(clock, 60)
    clock.now += HOUR
    # a crash right after settling restarts the process, which settles again
    planter_clock.beat(resumed=True)
    planter_clock.beat(resumed=True)
    clock.now += 5
    planter_clock.beat(resumed=True)
    assert planter_clock.heldSeconds() == HOUR


def test_timers_run_when_holding_is_off(clock):
    clock.hold = False
    run_macro(clock, 60)
    clock.now += 5 * HOUR
    assert planter_clock.planterTime() == clock.now
    run_macro(clock, 60)
    assert planter_clock.heldSeconds() == 0


def test_turning_holding_off_keeps_time_already_held(clock):
    run_macro(clock, 60)
    clock.now += HOUR
    run_macro(clock, 60)
    clock.hold = False
    clock.now += HOUR
    assert planter_clock.heldSeconds() == HOUR


def test_a_slow_beat_while_running_is_not_held(clock):
    planter_clock.beat(resumed=True)
    clock.now += 10 * planter_clock.GRACE_SECONDS
    planter_clock.beat(resumed=False)
    assert planter_clock.heldSeconds() == 0


def test_the_keeper_does_not_record_a_paused_macro(clock, monkeypatch):
    run_macro(clock, 60)
    seen = clock.now
    clock.now += HOUR
    monkeypatch.setattr(planter_clock.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))
    planter_clock.start(SimpleNamespace(value=6))
    assert planter_clock._load() == {"held": 0, "seen": seen}
    planter_clock.start(SimpleNamespace(value=2))
    assert planter_clock._load() == {"held": HOUR, "seen": clock.now}


def test_an_older_profile_gets_holding_turned_off(tmp_path):
    profiles = tmp_path / "profiles"
    store = MacroProfileStore(
        str(profiles), settingsManager.getDefaultProfileSettings(),
        settingsManager.getDefaultGeneralSettings(), settingsManager.loadDefaultFields(),
        field_normalizer=settingsManager.normalizeFieldSettings)
    profile = profiles / "old"
    profile.mkdir(parents=True)
    (profile / "settings.txt").write_text("planters_mode=1\n")
    store.initialize("old")
    assert store.load_settings("old")["settings"][planter_clock.SETTING] is False
