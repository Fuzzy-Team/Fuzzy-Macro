"""Bug-run loot can opt out of AI Gathering and fall back to the fixed walk."""

from types import SimpleNamespace

from modules.macro.mobs import MobMixin
from modules.misc.settings_defaults import DEFAULT_PROFILE_SETTINGS


def test_bug_run_ai_loot_defaults_on():
    assert DEFAULT_PROFILE_SETTINGS["bug_run_ai_loot"] is True


def test_loot_by_sight_skips_ai_when_toggle_is_off():
    host = SimpleNamespace(setdat={"bug_run_ai_loot": False})
    assert MobMixin.lootBySight(host, "clover") is False
