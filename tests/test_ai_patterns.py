import os

import pytest

from modules.gather_session import PATTERN_FIELDS, GatherPatternRunner, pattern_supports_field
from modules.misc import settingsManager
from modules.misc.settings_defaults import AI_TOKEN_ORDERS, DEFAULT_AI_PATTERN_PRESETS, PATTERN_SCRIPTS
from modules.quest_planning import FIELDS, ai_pattern_for_field, make_quest_objectives, quest_gather_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_each_color_has_its_own_fields_and_general_ai_has_all():
    colors = ("red_ai_gather", "blue_ai_gather", "white_ai_gather")
    fields = [field for pattern in colors for field in PATTERN_FIELDS[pattern]]
    assert sorted(fields) == sorted(FIELDS)
    assert all(pattern_supports_field("fuzzy_ai_gather", field) for field in (*FIELDS, "hive hub"))
    assert pattern_supports_field("blue_ai_gather", "pine_tree")
    assert not pattern_supports_field("blue_ai_gather", "pepper")


def test_a_color_ai_in_the_wrong_field_becomes_general_ai():
    assert ai_pattern_for_field("red_ai_gather", "spider") == "fuzzy_ai_gather"
    assert ai_pattern_for_field("white_ai_gather", "hive hub") == "fuzzy_ai_gather"
    assert ai_pattern_for_field("blue_ai_gather", "clover") == "blue_ai_gather"
    assert ai_pattern_for_field("pine_dupe", "rose") == "pine_dupe"     # other limited patterns still use e_lol


def test_a_quest_with_the_wrong_color_ai_gathers_with_general_ai():
    objective = make_quest_objectives("", "", ["pollen_white"], ["unknown"])[0]
    settings = {"quest_objective_pollen_white_pattern": "red_ai_gather"}
    for field, pattern in (("spider", "fuzzy_ai_gather"), ("rose", "red_ai_gather")):
        resolved = quest_gather_settings(objective, field, settings, {field: {"shape": "e_lol", "start_location": "top"}})
        assert (resolved["shape"], resolved["start_location"]) == (pattern, "center")


def test_every_ai_pattern_is_listed_and_shipped(monkeypatch):
    shipped = os.path.join(ROOT, "settings", "defaults", "patterns")
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: shipped)
    assert set(DEFAULT_AI_PATTERN_PRESETS) <= set(settingsManager.getAvailablePatterns())
    assert set(AI_TOKEN_ORDERS) == set(DEFAULT_AI_PATTERN_PRESETS) - {"blooms_ai"}


@pytest.mark.parametrize("name, script", PATTERN_SCRIPTS.items())
def test_a_shared_pattern_runs_the_other_file_and_reports_its_errors(tmp_path, name, script):
    for folder in ("settings/patterns", "settings/defaults/patterns"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / f"settings/patterns/{script}.py").write_text(
        f"ran.append(1)\n_{script.upper()}_STATE = {{'ready': len(ran) < 2, 'error': 'no model'}}")
    (tmp_path / "settings/defaults/patterns/e_lol.py").write_text("ran.append('e_lol')")
    alerts, ran = [], []
    runner = GatherPatternRunner(tmp_path, name, lambda *alert: alerts.append(alert))
    assert runner.run_cycle({"ran": ran}) == name and not alerts
    assert runner.run_cycle({"ran": ran}) == "e_lol"
    assert alerts == [(name, "no model")] and ran == [1, 1, "e_lol"]
