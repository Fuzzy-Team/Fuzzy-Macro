import math
from pathlib import Path

import numpy as np
import pytest

from modules.misc import ai_gather_common as agc
from modules.misc import ort_backend

MODELS = Path(__file__).resolve().parents[1] / "src" / "data" / "models"


class _Arg:
    def __init__(self, name, shape):
        self.name = name
        self.shape = shape


class FakeSession:
    """Stands in for an onnxruntime.InferenceSession."""

    def __init__(self, output, providers=("DmlExecutionProvider", "CPUExecutionProvider")):
        self.output = np.asarray(output, dtype=np.float32)
        self.providers = list(providers)
        self.runs = []

    def get_providers(self):
        return self.providers

    def get_inputs(self):
        return [_Arg("images", [1, 3, 8, 8])]

    def get_outputs(self):
        return [_Arg("output0", list(self.output.shape))]

    def run(self, names, feeds):
        self.runs.append(ort_backend.time.perf_counter())
        return [self.output]


class FakeClock:
    """Replaces the time module in ort_backend, so machine load can't change the pacing tests."""

    def __init__(self, tick):
        self.now = 100.0
        self.tick = tick

    def perf_counter(self):
        return self.now

    def sleep(self, seconds):
        self.now += math.ceil(seconds / self.tick) * self.tick


def _end2end_rows():
    rows = np.zeros((1, 300, 6), dtype=np.float32)
    rows[0, 0] = [10, 20, 50, 60, 0.9, 3]
    rows[0, 1] = [100, 120, 140, 170, 0.6, 0]
    rows[0, 2] = [5, 5, 9, 9, 0.2, 1]  # below the threshold used below
    return rows


def test_end2end_head_decodes_like_the_coreml_path():
    rows = _end2end_rows()
    expected = agc.postprocess_tokens([rows], 0.3)
    head = ort_backend.end2end_to_head(rows)
    assert head.shape == (1, 4 + 4, 300)
    assert agc.postprocess_head([head], 0.3) == expected
    assert [d[1] for d in expected] == [3, 0]


def test_end2end_net_asks_for_the_head_and_converts():
    net = ort_backend.OrtNet("model.onnx", max_fps=0, session=FakeSession(_end2end_rows()))
    assert net.end2end and net.on_gpu
    layers = net.getLayerNames()
    head = agc.ONNX_END2END_HEAD if any("TopK" in n for n in layers) and agc.ONNX_END2END_HEAD in layers else None
    assert head == agc.ONNX_END2END_HEAD
    net.setInput(np.zeros((1, 3, 8, 8)))
    out = net.forward(head)
    assert agc.postprocess_head([out], 0.3) == agc.postprocess_tokens([_end2end_rows()], 0.3)


def test_classic_output_passes_through_unchanged():
    raw = np.random.default_rng(0).random((1, 6, 50)).astype(np.float32)  # [1, 4+nc, N] with nc = 2
    net = ort_backend.OrtNet("model.onnx", max_fps=0, session=FakeSession(raw))
    assert not net.end2end and net.getLayerNames() == []
    net.setInput(np.zeros((1, 3, 8, 8)))
    assert np.array_equal(net.forward(), raw)


@pytest.mark.parametrize("tick", [0.0001, 0.0156])  # a fine timer, and Windows' coarse sleep
def test_max_fps_spaces_out_runs(monkeypatch, tick):
    monkeypatch.setattr(ort_backend, "time", FakeClock(tick))
    session = FakeSession(np.zeros((1, 6, 4)))
    net = ort_backend.OrtNet("model.onnx", max_fps=50, session=session)
    net.setInput(np.zeros((1, 3, 8, 8)))
    for _ in range(101):
        net.forward()
    mean_gap = (session.runs[-1] - session.runs[0]) / 100
    assert mean_gap == pytest.approx(1 / 50, abs=0.0005)


def test_max_fps_does_not_burst_after_a_stall(monkeypatch):
    clock = FakeClock(0.0001)
    monkeypatch.setattr(ort_backend, "time", clock)
    session = FakeSession(np.zeros((1, 6, 4)))
    net = ort_backend.OrtNet("model.onnx", max_fps=50, session=session)
    net.setInput(np.zeros((1, 3, 8, 8)))
    net.forward()
    clock.now += 1.0
    net.forward()
    net.forward()
    assert session.runs[2] - session.runs[1] >= 0.0199


def test_cpu_provider_only_is_reported():
    net = ort_backend.OrtNet("m.onnx", max_fps=0, session=FakeSession(np.zeros((1, 6, 4)), providers=["CPUExecutionProvider"]))
    assert not net.on_gpu


def test_a_gpu_failure_moves_the_model_to_the_cpu(monkeypatch):
    import cv2

    class CpuNet:
        def setInput(self, blob):
            self.blob = blob

        def forward(self, head=None):
            return ("cpu", head)

    loads = []
    monkeypatch.setattr(cv2.dnn, "readNetFromONNX", lambda path: loads.append(path) or CpuNet())
    session = FakeSession(_end2end_rows())
    net = ort_backend.OrtNet("model.onnx", max_fps=0, session=session)
    net.setInput(np.zeros((1, 3, 8, 8)))
    session.run = lambda *_: (_ for _ in ()).throw(RuntimeError("device removed"))
    assert net.forward(agc.ONNX_END2END_HEAD) == ("cpu", agc.ONNX_END2END_HEAD)
    assert net.forward() == ("cpu", None)
    assert loads == ["model.onnx"]


def test_backend_choice(monkeypatch):
    monkeypatch.setattr(ort_backend, "directml_available", lambda: False)
    assert ort_backend.choose_backend("cpu") == "opencv"
    assert ort_backend.choose_backend("auto") == "opencv"
    assert ort_backend.choose_backend("gpu") == "opencv"
    monkeypatch.setattr(ort_backend, "directml_available", lambda: True)
    assert ort_backend.choose_backend("cpu") == "opencv"
    assert ort_backend.choose_backend("auto") == "directml"
    assert ort_backend.choose_backend("gpu") == "directml"


def test_read_net_falls_back_to_opencv(monkeypatch):
    calls = []
    monkeypatch.setattr(ort_backend, "directml_available", lambda: False)
    import cv2

    monkeypatch.setattr(cv2.dnn, "readNetFromONNX", lambda p: calls.append(p) or "opencv-net")
    assert ort_backend.read_net("x.onnx", setting="auto", max_fps=30) == "opencv-net"
    assert calls == ["x.onnx"]


def _model_proto(version, domain=b""):
    """A minimal ModelProto: ir_version, a graph placeholder, then opset_import."""
    opset = (b"\x0a" + bytes([len(domain)]) + domain if domain else b"") + b"\x10" + bytes([version])
    return b"\x08\x0a" + b"\x3a\x03abc" + b"\x42" + bytes([len(opset)]) + opset


def test_opset_22_is_relabelled_21():
    patched = ort_backend.dml_compatible_model(_model_proto(22))
    assert patched == _model_proto(21)
    assert ort_backend.dml_compatible_model(_model_proto(17)) is None
    assert ort_backend.dml_compatible_model(_model_proto(22, b"com.microsoft")) is None
    assert ort_backend.dml_compatible_model(b"\x08") is None  # truncated: left alone


def test_settings_defaults(monkeypatch):
    from modules.misc import settingsManager

    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {"inference_backend": "GPU", "max_model_fps": "12"})
    assert ort_backend.read_settings() == ("gpu", 12.0)
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {"inference_backend": "nonsense", "max_model_fps": "x"})
    assert ort_backend.read_settings() == ("auto", 30.0)


def test_a_tiny_frame_cap_is_raised_so_scans_can_stop(monkeypatch):
    from modules.misc import settingsManager

    for saved, used in ((0.001, 1.0), (0, 0.0), (-5, 0.0), ("nan", 0.0), (12, 12.0)):
        monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {"max_model_fps": saved})
        assert ort_backend.read_settings()[1] == used


def test_the_frame_cap_is_waited_out_before_the_screenshot(monkeypatch):
    clock = FakeClock(0.0001)
    monkeypatch.setattr(ort_backend, "time", clock)
    net = ort_backend.OrtNet("model.onnx", max_fps=10, session=FakeSession(np.zeros((1, 6, 4))))
    net.setInput(np.zeros((1, 3, 8, 8)))
    net.forward()
    taken = []
    monkeypatch.setattr(agc, "wait_for_latest_frame", lambda *a, **k: taken.append(clock.now) or ("frame", 1, 0))
    agc.next_scan_frame({"token_session": net}, 0.02)
    assert taken[0] == pytest.approx(100.1, abs=0.001)
    net.forward()
    assert clock.now == taken[0]  # nothing left to wait for once the frame is taken


def _fake_onnxruntime(monkeypatch, starts):
    """onnxruntime whose DirectML starts only when starts(options) says so."""
    import sys
    import types

    tried = []

    def session(model, sess_options, providers):
        options = dict(providers[0][1])
        tried.append(options)
        return FakeSession(np.zeros((1, 6, 4)), ["DmlExecutionProvider"] if starts(options) else ["CPUExecutionProvider"])

    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(
        SessionOptions=types.SimpleNamespace, ExecutionMode=types.SimpleNamespace(ORT_SEQUENTIAL=0),
        InferenceSession=session, get_available_providers=lambda: ["DmlExecutionProvider"]))
    return tried


@pytest.mark.parametrize("starts, used, tries", [
    (lambda options: True, "gpu", 1),
    (lambda options: not options, "gpu", 2),  # the fast-card option isn't supported here
    (lambda options: False, "opencv", 2),
])
def test_directml_that_does_not_start_uses_opencv(monkeypatch, tmp_path, starts, used, tries):
    import cv2

    path = tmp_path / "m.onnx"
    path.write_bytes(b"")
    tried = _fake_onnxruntime(monkeypatch, starts)
    monkeypatch.setattr(cv2.dnn, "readNetFromONNX", lambda p: "opencv-net")
    net = ort_backend.read_net(path, setting="auto", max_fps=0)
    assert (net == "opencv-net") is (used == "opencv")
    assert len(tried) == tries and tried[0]["performance_preference"] == "high_performance"


@pytest.mark.skipif(not ort_backend.directml_available(), reason="DirectML not installed")
@pytest.mark.parametrize("name", ["sprinkler_detection_standard.onnx", "bloom_detection_mini.onnx"])
def test_directml_matches_opencv_on_real_models(name):
    path = MODELS / name
    if not path.exists():
        pytest.skip(f"{name} not downloaded")
    import cv2

    net = ort_backend.OrtNet(path, max_fps=0)
    assert net.on_gpu
    size = 736 if "sprinkler" in name else 512
    x = np.random.default_rng(1).random((1, 3, size, size)).astype(np.float32)
    reference = cv2.dnn.readNetFromONNX(str(path))
    reference.setInput(x)
    net.setInput(x)
    assert float(np.max(np.abs(reference.forward() - net.forward()))) < 0.01
