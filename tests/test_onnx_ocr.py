import sys
import types

import pytest

from modules.screen import onnx_ocr


class Options:
    enable_cpu_mem_arena = True


class ConfigurableOptions(Options):
    def __init__(self):
        self.entries = {}

    def add_session_config_entry(self, key, value):
        self.entries[key] = value


@pytest.mark.parametrize("optionsType", [ConfigurableOptions, Options])
def test_text_sessions_release_memory_and_do_not_spin(monkeypatch, optionsType):
    created = []

    class Session:
        def __init__(self, path, options, providers):
            created.append(options)

        def get_inputs(self):
            return [types.SimpleNamespace(name="x")]

    fake = types.SimpleNamespace(SessionOptions=optionsType, InferenceSession=Session)
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    monkeypatch.setattr(onnx_ocr.modelManager, "ensure_missing_models", lambda names: {"failures": {}})
    monkeypatch.setattr(onnx_ocr, "_sessions", None)
    monkeypatch.setattr(onnx_ocr, "_inputNames", None)

    onnx_ocr.load()

    assert len(created) == 2
    for options in created:
        assert options.enable_cpu_mem_arena is False
        if optionsType is ConfigurableOptions:
            assert options.entries == {"session.intra_op.allow_spinning": "0"}


@pytest.mark.parametrize("macVersion, usesOnnx", [("10.15.8", True), ("10.16", False), ("13.7", False), ("", True)])
def test_a_leftover_ocrmac_only_counts_where_apple_vision_is_used(monkeypatch, macVersion, usesOnnx):
    """On macOS 10.15 it hid the ONNX reader, and the macro crashed importing easyocr."""
    monkeypatch.setattr("importlib.util.find_spec", lambda name: name in ("ocrmac", "onnxruntime") or None)
    monkeypatch.setattr(onnx_ocr.modelManager.platform, "mac_ver", lambda: (macVersion, ("", "", ""), ""))
    assert onnx_ocr.modelManager.onnx_text_reading() is usesOnnx
