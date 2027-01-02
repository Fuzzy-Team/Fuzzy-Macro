import math
import os
import threading
from types import SimpleNamespace

import pytest

from modules.controls.sleep import InterruptRequested
from modules.gather_session import PATTERN_FIELDS, GatherPatternRunner, pattern_supports_field
from modules.misc import ai_gather_common as agc
from modules.misc import settingsManager
from modules.misc.settings_defaults import AI_TOKEN_ORDERS, DEFAULT_AI_PATTERN_PRESETS, PATTERN_SCRIPTS
from modules.quest_planning import AI_PATTERN_FIELDS, FIELDS, ai_pattern_for_field, make_quest_objectives, quest_gather_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_each_color_has_its_own_fields_and_mixed_ai_has_all():
    fields = [field for pattern in AI_PATTERN_FIELDS for field in PATTERN_FIELDS[pattern]]
    assert len(fields) == len(set(fields)) and set(fields) <= set(FIELDS)
    assert all(pattern_supports_field("fuzzy_ai_gather", field) for field in (*FIELDS, "hive hub"))
    assert pattern_supports_field("red_ai_gather", "Pepper")
    assert not pattern_supports_field("red_ai_gather", "pine_tree")


def test_a_color_ai_in_the_wrong_field_becomes_mixed_ai():
    assert ai_pattern_for_field("red_ai_gather", "spider") == "fuzzy_ai_gather"
    assert ai_pattern_for_field("red_ai_gather", "hive hub") == "fuzzy_ai_gather"
    assert ai_pattern_for_field("red_ai_gather", "rose") == "red_ai_gather"
    assert ai_pattern_for_field("pine_dupe", "rose") == "pine_dupe"     # other limited patterns still use e_lol


def test_a_quest_with_the_wrong_color_ai_gathers_with_mixed_ai():
    objective = make_quest_objectives("", "", ["pollen_white"], ["unknown"])[0]
    settings = {"quest_objective_pollen_white_pattern": "red_ai_gather"}
    for field, pattern in (("spider", "fuzzy_ai_gather"), ("rose", "red_ai_gather")):
        resolved = quest_gather_settings(objective, field, settings, {field: {"shape": "e_lol", "start_location": "top"}})
        assert (resolved["shape"], resolved["start_location"]) == (pattern, "center")
    settings["show_disabled_patterns"] = True       # lets every pattern run in every field
    assert quest_gather_settings(objective, "spider", settings, {"spider": {"shape": "e_lol"}})["shape"] == "red_ai_gather"


def test_every_ai_pattern_is_listed_and_shipped(monkeypatch):
    shipped = os.path.join(ROOT, "settings", "defaults", "patterns")
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: shipped)
    assert set(DEFAULT_AI_PATTERN_PRESETS) <= set(settingsManager.getAvailablePatterns())
    assert set(AI_TOKEN_ORDERS) == set(DEFAULT_AI_PATTERN_PRESETS) - {"blooms_ai"}


@pytest.mark.parametrize("name, script", {"renamed": "red_ai_gather", **PATTERN_SCRIPTS}.items())
def test_a_shared_pattern_runs_the_other_file_and_reports_its_errors(tmp_path, monkeypatch, name, script):
    monkeypatch.setitem(PATTERN_SCRIPTS, name, script)
    monkeypatch.setitem(DEFAULT_AI_PATTERN_PRESETS, name, {})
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


@pytest.mark.parametrize("script", ["fuzzy_ai_gather", "red_ai_gather", "blooms_ai"])
def test_an_interrupt_is_not_a_failed_ai_pattern(monkeypatch, script):
    path = os.path.join(ROOT, "settings", "defaults", "patterns", f"{script}.py")

    def stop_with(error):
        def start_scanners(*_args, **_kwargs):
            raise error
        return start_scanners

    macro = SimpleNamespace(keyboard=SimpleNamespace(multiWalk=lambda *_args: None))
    monkeypatch.setattr(agc, "start_runtime", lambda runtime, *_args: runtime.update(ready=True))
    with open(path, encoding="utf-8") as pattern_file:
        code = compile(pattern_file.read(), path, "exec")

    def run_cycle():
        exec(code, {"self": macro, "math": math, "size": 1, "sizeword": "m", "width": 3,
                    "tcfbkey": "w", "afcfbkey": "s", "tclrkey": "a", "afclrkey": "d"})

    monkeypatch.setattr(agc, "start_scanners", stop_with(InterruptRequested(1)))
    with pytest.raises(InterruptRequested):
        run_cycle()
    runtime = getattr(macro, f"_{script}_state")
    assert runtime["ready"]
    assert runtime.get("pose_tracking_enabled", False) == (script == "fuzzy_ai_gather")    # the others place targets themselves

    monkeypatch.setattr(agc, "start_scanners", stop_with(RuntimeError("no screen")))
    run_cycle()
    assert (runtime["ready"], runtime["error"]) == (False, "no screen")


def test_a_scanner_thread_starts_once_and_can_start_again():
    scanned = threading.Event()
    runtime = {"ready": True}
    for _ in range(2):
        scanned.clear()
        agc.ensure_scanner_thread(runtime, lambda _runtime: scanned.set(), 0.01)
        thread = runtime["scanner_thread"]
        agc.ensure_scanner_thread(runtime, lambda _runtime: None, 0.01)
        assert runtime["scanner_thread"] is thread and scanned.wait(5)
        agc.stop_scanner_thread(runtime)
        assert runtime["scanner_thread"] is None and not thread.is_alive()
