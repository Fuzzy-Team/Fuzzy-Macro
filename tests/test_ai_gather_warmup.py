"""A warm-up that leaves the AI unusable must switch to the fallback before the gather travels.

Runs the shipped fuzzy_ai_gather pattern through the real GatherPatternRunner. Only the model
download, the model files, the screen capture and the keyboard are replaced.
"""
import ast
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules import gather_session
from modules.controls.sleep import InterruptRequested
from modules.gather_session import GatherPatternRunner, field_pattern_variables
from modules.logging import terminal
from modules.misc import ai_gather_common as agc
from modules.misc import modelManager
from modules.misc.settings_defaults import AI_TOKEN_ORDERS

REPO = Path(__file__).resolve().parents[1]
SHIPPED = REPO / "settings" / "defaults" / "patterns"
FIELD_SETTING = {"size": "m", "width": 5}
# e_lol walks once before and after its four sweeps and twice per step in each of them: 2 + 12 * width
E_LOL_WALKS = 2 + 12 * FIELD_SETTING["width"]


class _Keys:
    """Counts what a pattern asks the keyboard to do."""

    def __init__(self):
        self.walks = []
        self.multi_walks = []

    def walk(self, key, seconds):
        self.walks.append(key)

    def multiWalk(self, keys, seconds):
        self.multi_walks.append(tuple(keys))

    def press(self, key):
        pass

    def releaseMovement(self):
        pass


def _project(tmp_path):
    """A macro install whose patterns are the shipped ones; e_lol is only a fallback."""
    root = tmp_path / "macro"
    (root / "settings" / "patterns").mkdir(parents=True, exist_ok=True)
    (root / "settings" / "defaults" / "patterns").mkdir(parents=True, exist_ok=True)
    shutil.copy(SHIPPED / "fuzzy_ai_gather.py", root / "settings" / "patterns" / "fuzzy_ai_gather.py")
    shutil.copy(SHIPPED / "e_lol.py", root / "settings" / "defaults" / "patterns" / "e_lol.py")
    return root


def _owner():
    return SimpleNamespace(keyboard=_Keys(), robloxWindow=None)


def _namespace(owner, warmup_only):
    return {
        "self": owner,
        **field_pattern_variables(FIELD_SETTING),
        "pattern_ai_warmup_only": warmup_only,
        "setPatternYaw": lambda _yaw: None,
    }


def _runner(root, alerts, fatal_exceptions=()):
    return GatherPatternRunner(
        str(root), "fuzzy_ai_gather",
        alert=lambda failed_pattern, error: alerts.append((failed_pattern, error)),
        fatal_exceptions=fatal_exceptions,
    )


@pytest.fixture(autouse=True)
def no_keyboard(monkeypatch):
    """The runner releases movement through its own import; keep that away from the real keyboard."""
    monkeypatch.setattr(gather_session, "keyboard", _Keys())


@pytest.fixture
def no_models(tmp_path, monkeypatch):
    """The token model is missing and downloading it fails, as on a fresh offline install."""
    models = tmp_path / "models"
    models.mkdir(exist_ok=True)
    monkeypatch.setattr(agc, "MODEL_DIR", models)
    monkeypatch.setattr(
        modelManager, "ensure_missing_models",
        lambda names: {"failures": {name: "no network in this test" for name in names}},
    )
    return models


@pytest.fixture
def usable_models(tmp_path, monkeypatch):
    return _install_usable_models(monkeypatch, tmp_path / "models")


def _install_usable_models(monkeypatch, models):
    """The model files are on disk; loading them and capturing the screen are the only stubs."""
    models.mkdir(exist_ok=True)
    (models / "token_detection_standard.onnx").write_bytes(b"")
    (models / "sprinkler_detection_standard.onnx").write_bytes(b"")
    monkeypatch.setattr(agc, "MODEL_DIR", models)
    monkeypatch.setattr(agc, "coreml_available", lambda: False)
    monkeypatch.setattr(agc, "load_onnx_model", lambda path: (SimpleNamespace(path=str(path)), None, None))
    monkeypatch.setattr(
        agc, "build_capture",
        lambda viewport, backend="auto": {"backend": "test", "viewport": viewport, "width": 1364, "height": 732},
    )
    return models


def _failed_warmup(tmp_path, alerts):
    root = _project(tmp_path)
    owner = _owner()
    runner = _runner(root, alerts)
    namespace = _namespace(owner, True)
    return owner, runner, namespace


def test_a_failed_warmup_switches_to_the_fallback_before_the_gather_travels(tmp_path, no_models):
    alerts = []
    owner, runner, namespace = _failed_warmup(tmp_path, alerts)

    assert runner.warmup(namespace) == "e_lol"

    state = owner._fuzzy_ai_gather_state
    assert state["ready"] is False
    assert "No usable token AI model was found" in state["error"]
    assert alerts == [("fuzzy_ai_gather", state["error"])]


def test_the_first_cycle_after_a_failed_warmup_runs_one_fallback_sweep(tmp_path, no_models):
    alerts = []
    owner, runner, namespace = _failed_warmup(tmp_path, alerts)
    runner.warmup(namespace)
    alerts.clear()
    owner.keyboard.walks.clear()
    owner.keyboard.multi_walks.clear()

    namespace["pattern_ai_warmup_only"] = False
    assert runner.run_cycle(namespace, owner=owner) == "e_lol"

    # the AI pattern's own two-repetition fallback sweep must not run next to e_lol's
    assert owner.keyboard.multi_walks == []
    assert len(owner.keyboard.walks) == E_LOL_WALKS
    assert alerts == []

    owner.keyboard.walks.clear()
    assert runner.run_cycle(namespace, owner=owner) == "e_lol"
    assert len(owner.keyboard.walks) == E_LOL_WALKS
    assert owner.keyboard.multi_walks == []


def test_a_successful_warmup_keeps_the_ai_pattern_and_asks_for_nothing(tmp_path, usable_models):
    alerts = []
    owner, runner, namespace = _failed_warmup(tmp_path, alerts)

    assert runner.warmup(namespace) == "fuzzy_ai_gather"

    assert owner._fuzzy_ai_gather_state["ready"] is True
    assert alerts == []
    assert owner.keyboard.walks == [] and owner.keyboard.multi_walks == []


def test_a_leftover_core_ml_model_does_not_stop_the_onnx_download(tmp_path, monkeypatch):
    """A Mac that stops using Core ML still has its Core ML model until the model cleanup runs."""
    models = tmp_path / "models"
    (models / "token_detection_standard.mlmodelc").mkdir(parents=True)
    monkeypatch.setattr(agc, "MODEL_DIR", models)
    monkeypatch.setattr(agc, "coreml_available", lambda: False)
    requested = []
    monkeypatch.setattr(
        modelManager, "ensure_missing_models",
        lambda names: requested.extend(names) or {"failures": {name: "no network in this test" for name in names}},
    )
    owner, runner, namespace = _failed_warmup(tmp_path, [])

    runner.warmup(namespace)

    assert requested == ["token_detection_standard.onnx"]


def test_the_warmup_fetches_a_sprinkler_model_that_is_still_downloading(tmp_path, monkeypatch):
    """A Mac that stops using Core ML can have its token ONNX model before its sprinkler one."""
    models = _install_usable_models(monkeypatch, tmp_path / "models")
    (models / "sprinkler_detection_standard.onnx").unlink()
    (models / "sprinkler_detection_standard.mlmodelc").mkdir()

    def download(names):
        for name in names:
            (models / name).write_bytes(b"")
        return {"downloaded": list(names), "failures": {}}

    monkeypatch.setattr(modelManager, "ensure_missing_models", download)
    owner, runner, namespace = _failed_warmup(tmp_path, [])

    assert runner.warmup(namespace) == "fuzzy_ai_gather"

    state = owner._fuzzy_ai_gather_state
    assert state["sprinkler_model_kind"] == "opencv_onnx"
    assert state["sprinkler_session"].path == str(models / "sprinkler_detection_standard.onnx")


def test_a_later_gather_warms_up_again_after_a_transient_failure(tmp_path, monkeypatch, no_models):
    alerts = []
    root = _project(tmp_path)
    owner = _owner()
    assert _runner(root, alerts).warmup(_namespace(owner, True)) == "e_lol"
    state = owner._fuzzy_ai_gather_state
    assert state["ready"] is False

    # the next gather builds its own runner and namespace over the state the failure left behind
    alerts.clear()
    _install_usable_models(monkeypatch, no_models)
    assert _runner(root, alerts).warmup(_namespace(owner, True)) == "fuzzy_ai_gather"

    assert state["ready"] is True
    assert alerts == []


def _gather_warmup_block():
    """The real warm-up block of gather(), so the call site itself is what runs."""
    source = (REPO / "src" / "modules" / "macro" / "gather.py").read_text(encoding="utf-8")
    gather = next((node for node in ast.walk(ast.parse(source))
                   if isinstance(node, ast.FunctionDef) and node.name == "gather"), None)
    block = (next((node for node in ast.walk(gather)
                   if isinstance(node, ast.If) and ast.unparse(node.test) == "pattern in AI_TOKEN_ORDERS"), None)
             if gather is not None else None)
    assert gather is not None and block is not None, "gather()'s AI warm-up block was not found"
    module = ast.Module(body=[ast.parse("preloadedAIGatherNameSpace = None").body[0], block], type_ignores=[])
    return compile(ast.fix_missing_locations(module), "gather.py", "exec")


def test_the_gather_call_site_hands_the_macro_to_the_warmup(tmp_path, no_models):
    """The pattern keeps its state on the macro, so a warm-up that is not told who the macro is
    cannot see that the AI is unusable."""
    import modules.macro.pattern_environment as patternEnvironment

    alerts = []
    root = _project(tmp_path)
    owner = _owner()
    owner._fuzzy_ai_gather_state = {"ready": False, "error": "left by an earlier gather"}
    runner = _runner(root, alerts, fatal_exceptions=(InterruptRequested,))
    env = {
        "pattern": "fuzzy_ai_gather",
        "self": owner,
        "isSproutGather": False,
        "normalized_field": "pine tree",
        "fieldSetting": FIELD_SETTING,
        "field_pattern_variables": field_pattern_variables,
        "patternEnvironment": patternEnvironment,
        "patternRunner": runner,
        "terminal": terminal,
        "AI_TOKEN_ORDERS": AI_TOKEN_ORDERS,
        "ai_state_name": gather_session.ai_state_name,
        "InterruptRequested": InterruptRequested,
    }
    env["self"].aiGatherPatternVariables = lambda *_args: {}

    exec(_gather_warmup_block(), env)

    assert env["pattern"] == "e_lol"
    assert alerts == [("fuzzy_ai_gather", owner._fuzzy_ai_gather_state["error"])]


def test_a_warmup_that_raises_still_falls_back_once(tmp_path):
    alerts = []
    root = _project(tmp_path)
    (root / "settings" / "patterns" / "fuzzy_ai_gather.py").write_text('raise RuntimeError("broken pattern")')
    runner = _runner(root, alerts)

    assert runner.warmup({}) == "e_lol"
    assert alerts == [("fuzzy_ai_gather", "broken pattern")]


def test_a_warmup_of_a_pattern_that_is_not_an_ai_one_is_unchanged(tmp_path):
    alerts = []
    root = _project(tmp_path)
    (root / "settings" / "patterns" / "skillet.py").write_text('ran = True\n')
    owner = _owner()
    runner = GatherPatternRunner(str(root), "skillet", alert=lambda *args: alerts.append(args))
    namespace = _namespace(owner, True)

    assert runner.warmup(namespace) == "skillet"
    assert namespace["ran"] is True
    assert alerts == []


def test_a_warmup_interrupted_by_stop_is_not_turned_into_a_fallback(tmp_path):
    alerts = []
    root = _project(tmp_path)
    (root / "settings" / "patterns" / "fuzzy_ai_gather.py").write_text('raise InterruptRequested("stop")\n')
    runner = _runner(root, alerts, fatal_exceptions=(InterruptRequested,))

    with pytest.raises(InterruptRequested):
        runner.warmup({"InterruptRequested": InterruptRequested})

    assert runner.active_pattern == "fuzzy_ai_gather"
    assert alerts == []


def test_a_cycle_interrupted_by_stop_is_not_turned_into_a_fallback(tmp_path):
    alerts = []
    root = _project(tmp_path)
    (root / "settings" / "patterns" / "fuzzy_ai_gather.py").write_text('raise InterruptRequested("stop")\n')
    runner = _runner(root, alerts, fatal_exceptions=(InterruptRequested,))

    with pytest.raises(InterruptRequested):
        runner.run_cycle({"InterruptRequested": InterruptRequested})

    assert runner.active_pattern == "fuzzy_ai_gather"
    assert alerts == []
