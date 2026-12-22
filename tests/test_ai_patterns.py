import os

import pytest

from modules.gather_session import PATTERN_FIELDS, GatherPatternRunner, pattern_supports_field
from modules.misc import settingsManager
from modules.misc.settings_defaults import AI_TOKEN_ORDERS, DEFAULT_AI_PATTERN_PRESETS, PATTERN_SCRIPTS
from modules.quest_planning import FIELDS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_each_color_has_its_own_fields_and_general_ai_has_all():
    colors = ("red_ai_gather", "blue_ai_gather", "white_ai_gather")
    fields = [field for pattern in colors for field in PATTERN_FIELDS[pattern]]
    assert len(fields) == len(set(fields)) and set(fields) <= set(FIELDS)
    assert all(pattern_supports_field("fuzzy_ai_gather", field) for field in (*FIELDS, "hive hub"))
    assert pattern_supports_field("blue_ai_gather", "pine_tree")
    assert not pattern_supports_field("blue_ai_gather", "pepper")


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
