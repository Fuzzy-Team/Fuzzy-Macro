from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

NO_FIXTURE_CHECK = hsettings(suppress_health_check=[HealthCheck.function_scoped_fixture])  # the patches are idempotent

from modules.misc import cooldowns, settingsManager
import modules.macro.game_data  # noqa: F401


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
