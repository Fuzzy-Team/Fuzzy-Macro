import ast
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from modules.misc import ai_gather_common as agc
from modules.misc import ort_backend, settingsManager

BLOB = np.zeros((1, 3, 8, 8))


class FakeClock:
    """Replaces the time module in ort_backend, so machine load can't change the pacing tests."""

    def __init__(self, tick=0.0001):
        self.now = 100.0
        self.tick = tick

    def perf_counter(self):
        return self.now

    def sleep(self, seconds):
        self.now += np.ceil(seconds / self.tick) * self.tick


def make_net(output=np.zeros((1, 6, 4), dtype=np.float32), max_fps=0):
    """An OrtNet around a stand-in for an ONNX Runtime session. net.runs holds the time of each run."""
    session = MagicMock()
    session.get_outputs.return_value = [SimpleNamespace(shape=list(output.shape))]
    net = ort_backend.OrtNet("model.onnx", session, max_fps)
    net.runs = []
    session.run.side_effect = lambda *_: net.runs.append(ort_backend.time.perf_counter()) or [output]
    net.setInput(BLOB)
    return net


def end2end_rows():
    rows = np.zeros((1, 300, 6), dtype=np.float32)
    rows[0, 0] = [10, 20, 50, 60, 0.9, 3]
    rows[0, 1] = [100, 120, 140, 170, 0.6, 0]
    rows[0, 2] = [5, 5, 9, 9, 0.2, 1]  # below the threshold used below
    return rows


def test_graphics_cards_are_read_from_the_display_drivers(monkeypatch):
    class Key(str):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    cards = {"0000": "Built-in", "0001": "Fast card", "0002": "Fast card", "Properties": None}

    def open_key(parent, name):
        if name == "Properties":
            raise PermissionError
        return Key(name)

    winreg = SimpleNamespace(HKEY_LOCAL_MACHINE=0, OpenKey=open_key,
                             QueryInfoKey=lambda key: (len(cards), 0, 0),
                             EnumKey=lambda key, i: list(cards)[i],
                             QueryValueEx=lambda key, name: (cards[key], 1))
    monkeypatch.setitem(sys.modules, "winreg", winreg)
    monkeypatch.setattr(ort_backend.sys, "platform", "win32")
    assert ort_backend.graphics_cards() == ["Built-in", "Fast card"]
    monkeypatch.setattr(ort_backend.sys, "platform", "darwin")
    assert ort_backend.graphics_cards() == []


def test_end2end_models_decode_like_the_coreml_path():
    rows = end2end_rows()
    net = make_net(rows)
    assert agc.ONNX_END2END_HEAD in net.getLayerNames()
    head = net.forward(agc.ONNX_END2END_HEAD)
    assert head.shape == (1, 4 + 4, 300)
    found = agc.postprocess_head([head], 0.3)
    assert found == agc.postprocess_tokens([rows], 0.3) and [d[1] for d in found] == [3, 0]


def test_other_models_pass_through_unchanged():
    raw = np.random.default_rng(0).random((1, 6, 50)).astype(np.float32)  # [1, 4+nc, N] with nc = 2
    net = make_net(raw)
    assert net.getLayerNames() == [] and np.array_equal(net.forward(), raw)


@pytest.mark.parametrize("tick", [0.0001, 0.0156])  # a fine timer, and Windows' coarse sleep
def test_max_fps_spaces_out_runs(monkeypatch, tick):
    monkeypatch.setattr(ort_backend, "time", FakeClock(tick))
    net = make_net(max_fps=50)
    for _ in range(101):
        net.forward()
    assert (net.runs[-1] - net.runs[0]) / 100 == pytest.approx(1 / 50, abs=0.0005)


def test_max_fps_does_not_burst_after_a_stall(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(ort_backend, "time", clock)
    net = make_net(max_fps=50)
    net.forward()
    clock.now += 1.0
    net.forward()
    net.forward()
    assert net.runs[2] - net.runs[1] >= 0.0199


def test_the_frame_cap_is_waited_out_before_the_screenshot(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(ort_backend, "time", clock)
    net = make_net(max_fps=10)
    net.forward()
    taken = []
    monkeypatch.setattr(agc, "wait_for_latest_frame", lambda *a, **k: taken.append(clock.now) or ("frame", 1, 0))
    agc.next_scan_frame({"token_session": net}, 0.02)
    net.forward()
    assert taken == [pytest.approx(100.1, abs=0.001)] and net.runs[1] == taken[0]  # nothing left to wait for


def drift_check(net, taken, monkeypatch):
    fieldDriftCompensation = pytest.importorskip("modules.submacros.fieldDriftCompensation", exc_type=ImportError)
    drift = fieldDriftCompensation.fieldDriftCompensation.__new__(fieldDriftCompensation.fieldDriftCompensation)
    drift.__dict__.update(_sprinkler_model_failed=False, _sprinkler_session=net, robloxWindow=MagicMock(mh=700))
    monkeypatch.setattr(fieldDriftCompensation, "mssScreenshotNP", lambda *_: taken() or np.zeros((8, 8, 4), np.uint8))
    monkeypatch.setattr(drift, "getSprinklerInImage", lambda _image: (net.forward(), None)[1])
    return drift.getSprinklerLocation


def anchor_check(net, taken, monkeypatch):
    monkeypatch.setattr(agc, "get_latest_frame", lambda *a, **k: taken() or ("frame", 1, 0))
    monkeypatch.setattr(agc, "_infer_sprinkler_coalesced", lambda *_: net.forward())
    monkeypatch.setattr(agc, "decode_detections", lambda *_: [])
    runtime = {"sprinkler_session": net, "capture": {"width": 736, "height": 736}}
    return lambda: agc.find_sprinkler(runtime, confidence_threshold=0.5, max_distance=5)


def scanner_check(net, taken, monkeypatch):
    stop = MagicMock()
    runtime = {"ready": True, "sprinkler_session": net, "sprinkler_scanner_stop_event": stop}
    monkeypatch.setattr(agc, "wait_for_latest_frame", lambda *a, **k: taken() or ("frame", 1, 0))
    monkeypatch.setattr(agc, "find_sprinkler", lambda *a, **k: net.forward())

    def scan_once():
        stop.is_set.side_effect = [False, True]
        agc.sprinkler_scanner_loop(runtime, 0, {}, {}, apply_fn=lambda *_: None)
    return scan_once


def pine_dupe_check(net, taken, monkeypatch):
    source = (Path(__file__).parents[1] / "settings/defaults/patterns/pine_dupe.py").read_text(encoding="utf-8")
    boxes = next(node for node in ast.parse(source).body if getattr(node, "name", "") == "pine_duped_boxes")
    monkeypatch.setattr(agc, "token_crop_for_capture", lambda _size: {"rect": (0, 0, 8, 8)})
    monkeypatch.setattr(agc, "preprocess_onnx_image", lambda *_: BLOB)
    monkeypatch.setattr(agc, "decode_detections", lambda *_: [])
    monkeypatch.setattr(agc, "run_model", lambda *_: net.forward())
    scope = {"self": SimpleNamespace(robloxWindow=SimpleNamespace(mx=0, my=0, mw=8, mh=8)), "_DUPED_CLASS_IDS": (),
             "pine_token_model": {"token_session": net, "token_model_kind": "opencv_onnx"},
             "captureRegionBGR": lambda *_: taken() or np.zeros((8, 8, 3), np.uint8)}
    exec(compile(ast.Module([boxes], []), "pine_dupe.py", "exec"), scope)
    return scope["pine_duped_boxes"]


@pytest.mark.parametrize("make_check, runs", [(drift_check, 1), (anchor_check, 1), (scanner_check, 1), (pine_dupe_check, 2)])
def test_checks_wait_before_they_take_a_frame(monkeypatch, make_check, runs):
    clock = FakeClock()
    monkeypatch.setattr(ort_backend, "time", clock)
    net = make_net(max_fps=5)
    taken = []
    check = make_check(net, lambda: taken.append(clock.now), monkeypatch)
    check()
    check()
    assert net.runs == [when for when in taken for _ in range(runs)]  # no run waits after its screenshot
    assert taken[1] - taken[0] == pytest.approx(0.2 * runs, abs=0.001)


@pytest.mark.parametrize("max_fps, version", [(1, "slow"), (5, "fast"), (0, "fast")])
def test_a_low_frame_cap_corrects_drift_without_holding_the_keys(monkeypatch, max_fps, version):
    module = pytest.importorskip("modules.submacros.fieldDriftCompensation", exc_type=ImportError)
    drift = module.fieldDriftCompensation.__new__(module.fieldDriftCompensation)
    drift.__dict__.update(_sprinkler_type_map={}, _sprinkler_session=make_net(max_fps=max_fps))
    monkeypatch.setattr(module.settingsManager, "loadAllSettings", lambda: {"use_sprinkler_model_for_drift_compensation": True})
    monkeypatch.setattr(drift, "_load_sprinkler_model", lambda: True)
    monkeypatch.setattr(module.fieldDriftCompensation, "getSprinklerLocation", lambda _self: None)
    used = []
    monkeypatch.setattr(drift, "slowFieldDriftCompensation", lambda *_: used.append("slow"))
    monkeypatch.setattr(drift, "fastFieldDriftCompensation", lambda *_: used.append("fast"))
    drift.run()
    assert used == [version]


def test_two_threads_wait_for_turns_of_their_own(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(ort_backend, "time", clock)
    net = make_net(max_fps=10)
    ort_backend.wait_turn(net)
    ort_backend.wait_turn(net)  # the same turn, not used yet
    assert clock.now == 100
    other = threading.Thread(target=ort_backend.wait_turn, args=(net,))
    other.start()
    other.join()
    assert clock.now == pytest.approx(100.1, abs=0.001)


def test_a_gpu_failure_moves_the_model_to_the_cpu(monkeypatch, tmp_path):
    cpu = MagicMock()
    load = MagicMock(return_value=cpu)
    monkeypatch.setattr(ort_backend.cv2.dnn, "readNetFromONNX", load)
    clock = FakeClock()
    monkeypatch.setattr(ort_backend, "time", clock)
    net = make_net(max_fps=1)
    net.path = str(tmp_path / "model.onnx")
    (tmp_path / "model.onnx").write_bytes(b"model")
    net.session.run.side_effect = RuntimeError("device removed")
    assert net.forward("head") is cpu.forward.return_value and net.forward() is cpu.forward.return_value
    assert [call.args for call in cpu.forward.call_args_list] == [("head",), ()]
    assert bytes(load.call_args.args[0]) == b"model"
    assert net.session is None and clock.now == 100  # the card's memory is free and its frame cap is gone


@pytest.mark.parametrize("backend, platform, providers, starts, tries", [
    ("auto", "win32", ["DmlExecutionProvider"], lambda options: True, 1),
    ("gpu", "win32", ["DmlExecutionProvider"], lambda options: not options, 2),  # no fast-card option here
    ("auto", "win32", ["DmlExecutionProvider"], lambda options: False, 2),
    ("auto", "win32", ["CPUExecutionProvider"], None, 0),
    ("cpu", "win32", ["DmlExecutionProvider"], None, 0),
    ("gpu", "darwin", ["DmlExecutionProvider"], None, 0),
])
def test_opencv_is_used_unless_directml_starts(monkeypatch, tmp_path, backend, platform, providers, starts, tries):
    path = tmp_path / "m.onnx"
    path.write_bytes(b"")
    tried, made = [], []

    def session(model, options, providers):
        tried.append(providers[0][1])
        started = "DmlExecutionProvider" if starts(tried[-1]) else "CPUExecutionProvider"
        made.append(MagicMock(get_providers=lambda: [started]))
        return made[-1]

    monkeypatch.setitem(sys.modules, "onnxruntime", MagicMock(InferenceSession=session, get_available_providers=lambda: providers))
    monkeypatch.setattr(ort_backend, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(ort_backend, "read_settings", lambda: (backend, 30))
    monkeypatch.setattr(ort_backend.cv2.dnn, "readNetFromONNX", lambda model: "opencv-net" if isinstance(model, np.ndarray) else model)
    net = ort_backend.read_net(path)
    assert (net == "opencv-net") is not (tries > 0 and starts(tried[-1]))
    assert len(tried) == tries
    if net != "opencv-net":
        net.session.disable_fallback.assert_called_once_with()  # else a failed run would move to ONNX Runtime's CPU mode


def test_opset_22_is_relabelled_21():
    model = b"\x08\x0a" + bytes(9000) + b"\x42\x02\x10%c" + b"r\x07end2end"
    assert ort_backend.dml_compatible_model(model % 22) == model % 21
    assert ort_backend.dml_compatible_model(model % 17) == model % 17


@pytest.mark.parametrize("saved, used", [("12", 12), ("x", 30), (0.001, 1), (0, 0), (-5, 0), ("nan", 0)])
def test_the_frame_cap_is_always_usable(monkeypatch, saved, used):
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {"inference_backend": "gpu", "max_model_fps": saved})
    assert ort_backend.read_settings() == ("gpu", used)


@pytest.mark.skipif(sys.platform != "win32", reason="runs a line of run_macro.bat")
@pytest.mark.parametrize("installing", [True, False])
def test_the_launcher_notices_a_running_installer(tmp_path, installing):
    launcher = (Path(__file__).resolve().parents[1] / "run_macro.bat").read_text(encoding="utf-8")
    line = next(line for line in launcher.splitlines() if "exit [int][bool]" in line)
    command = line.split('-Command "', 1)[1].rstrip('"')
    (tmp_path / "install_dependencies.bat").write_text("@ping -n 60 127.0.0.1 >nul\n")
    installer = subprocess.Popen(["cmd", "/c", "install_dependencies.bat"], cwd=tmp_path) if installing else None
    try:
        checked = subprocess.run(["powershell", "-NoProfile", "-Command", command], timeout=50,
                                 env={**os.environ, "PYTHON_EXE": str(tmp_path / "python.exe")})
        assert checked.returncode == installing
    finally:
        if installer:
            subprocess.run(["taskkill", "/PID", str(installer.pid), "/T", "/F"], capture_output=True)
            installer.wait(timeout=30)


@pytest.mark.skipif(sys.platform != "win32", reason="runs a line of run_macro.bat")
@pytest.mark.parametrize("code, pauses", [(0, False), (1, True), (-1073741819, True)])
def test_the_launcher_window_stays_open_after_a_crash(tmp_path, code, pauses):
    """A crash in a native library ends with a negative code, and the window closed before anyone could read it."""
    launcher = (Path(__file__).resolve().parents[1] / "run_macro.bat").read_text(encoding="utf-8")
    (tmp_path / "main.py").write_text(f"import os\nos._exit({code})\n")
    (tmp_path / "last_line.bat").write_text("@echo off\n" + launcher.splitlines()[-1] + "\n")
    ran = subprocess.run(["cmd", "/c", "last_line.bat"], cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True,
                         timeout=50, env={**os.environ, "PYTHON_EXE": sys.executable})
    assert bool(ran.stdout.strip()) is pauses
