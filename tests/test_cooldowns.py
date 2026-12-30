import time

import pytest
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

NO_FIXTURE_CHECK = hsettings(suppress_health_check=[HealthCheck.function_scoped_fixture])  # the patches are idempotent

from modules.misc import cooldowns, settingsManager


def _rows(monkeypatch, settings, timings):
    monkeypatch.setattr(settingsManager, "readSettingsFile", lambda path: dict(timings))
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: name)
    monkeypatch.setattr(settingsManager, "loadUserText", lambda name: "3600")
    return dict(cooldowns.get_cooldown_rows(settings))


@NO_FIXTURE_CHECK
@given(st.booleans(), st.integers(0, 2 * 10**9))
def test_sticker_sprout_row_follows_its_watch_setting(monkeypatch, watch, last):
    """Sticker Sprout never showed in the cooldown rows even with its watch setting on."""
    rows = _rows(monkeypatch, {"sticker_sprout_watch": watch}, {"sticker_sprout": last})
    assert ("sticker_sprout" in rows) == watch
    if watch:
        assert rows["sticker_sprout"] == last + 3 * 60 * 60


@NO_FIXTURE_CHECK
@given(st.dictionaries(st.sampled_from(["sticker_printer", "sticker_stack", "sticker_sprout_watch"]), st.booleans()),
       st.integers(0, 10**9))


def test_cooldown_rows_are_sorted_and_only_enabled(monkeypatch, settings, last):
    """Rows come back soonest first and never include a disabled item."""
    monkeypatch.setattr(settingsManager, "readSettingsFile", lambda path: {"sticker_printer": last})
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: name)
    monkeypatch.setattr(settingsManager, "loadUserText", lambda name: "3600")
    out = cooldowns.get_cooldown_rows(settings)
    assert [r[1] for r in out] == sorted(r[1] for r in out)
    names = {n for n, _ in out}
    assert names <= {k.replace("_watch", "") for k, v in settings.items() if v}


@pytest.fixture
def timings(tmp_path, monkeypatch):
    """A real timings.txt. Returns a function that reads one saved time."""
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(settingsManager, "loadUserText", lambda name: "3600")
    path = str(tmp_path / "timings.txt")
    now = time.time()
    settingsManager.saveDict(path, {name: now for name in ("wind_shrine", "memory_match", "blue_booster", "last_booster")})
    return lambda name: settingsManager.readSettingsFile(path)[name]


@pytest.mark.parametrize("typed", ["wind_shrine", "Wind Shrine", " wind  shrine "])
def test_resetting_a_cooldown_makes_only_that_item_ready(timings, typed):
    settings = {"wind_shrine": True, "memory_match": True}
    before = timings("memory_match")
    done, message = cooldowns.reset_cooldown(typed, settings)
    assert done and "Reset Wind Shrine" in message
    rows = dict(cooldowns.get_cooldown_rows(settings))
    assert rows["wind_shrine"] <= time.time() < rows["memory_match"]
    assert timings("memory_match") == before
    assert cooldowns.reset_cooldown(typed, settings) == (False, "Wind Shrine is already ready.")


@pytest.mark.parametrize("item", ["memory_match", "last_booster", "not an item", ""])
def test_only_an_enabled_item_can_be_reset(timings, item):
    """last_booster and quest states live in the same file, and must not be reset by typing their name."""
    before = timings("memory_match"), timings("last_booster")
    assert not cooldowns.reset_cooldown(item, {"wind_shrine": True})[0]
    assert (timings("memory_match"), timings("last_booster")) == before


def test_a_reset_booster_says_it_still_waits_for_the_other_boosters(timings):
    done, message = cooldowns.reset_cooldown("blue_booster", {"blue_booster": True, "boost_seperate": 15})
    assert done and timings("blue_booster") == 0
    assert "time between boosters" in message and "next pass" not in message
