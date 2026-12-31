"""Bug-run loot can opt out of AI Gathering and fall back to the fixed walk."""

from types import SimpleNamespace

from modules.macro import mobs
from modules.macro.mobs import MobMixin
from modules.misc.settings_defaults import DEFAULT_PROFILE_SETTINGS


def test_bug_run_ai_loot_defaults_on():
    assert DEFAULT_PROFILE_SETTINGS["bug_run_ai_loot"] is True


def test_loot_by_sight_skips_ai_when_toggle_is_off():
    host = SimpleNamespace(setdat={"bug_run_ai_loot": False})
    assert MobMixin.lootBySight(host, "clover") is False


def test_looting_does_not_leave_for_falling_stars(monkeypatch, tmp_path):
    from modules.misc import ai_gather_common as agc

    seen = {}

    class Runner:
        active_pattern = "none"  # stop right after the warmup

        def __init__(self, *args, **kwargs):
            pass

        warmup = staticmethod(seen.update)
        finish = staticmethod(lambda nameSpace: None)

    (tmp_path / "token_detection_standard.onnx").touch()
    monkeypatch.setattr(agc, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(mobs, "GatherPatternRunner", Runner)
    host = SimpleNamespace(
        setdat={"catch_star_shower": True}, fieldSettings={}, mobLootTokens=lambda mob: ("", ""), _fuzzy_ai_gather_state={},
        keyboard=SimpleNamespace(releaseMovement=lambda: None),
        aiGatherPatternVariables=lambda *args, **kwargs: {"pattern_catch_star_shower": True},
    )
    assert MobMixin.lootBySight(host, "clover") is False
    assert seen["pattern_catch_star_shower"] is False
