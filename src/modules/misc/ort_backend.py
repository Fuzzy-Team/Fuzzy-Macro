"""Windows: run the ONNX detection models on the graphics card with ONNX Runtime's DirectML provider.

read_net(path) returns an object with the setInput / forward / getLayerNames calls of an OpenCV DNN net, so the
"opencv_onnx" code paths work unchanged. Without DirectML it returns OpenCV's own net.
"""
import functools
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from modules.logging import terminal

# Laptops list the built-in graphics first, so ask for the fast card. Without this option Windows' first one is used.
DML_OPTIONS = ({"performance_preference": "high_performance", "device_filter": "gpu"}, {})
# ai_gather_common reads an end2end export at this layer, because OpenCV's TopK is broken. ONNX Runtime's works, so
# forward() turns the finished result back into that layer's layout.
END2END_HEAD = "onnx_node!/model.23/Concat_3"
# Two DirectML runs at once from different threads of one process fail ("DmlCommandRecorder ... Unspecified error").
_gpu_lock = threading.Lock()


@functools.lru_cache(maxsize=None)
def _print_once(message):
    terminal.info(message, "ai")


def read_settings():
    """(backend, max_fps). A cap below 1 would leave a scan sleeping too long to stop; 0 means no cap."""
    from modules.misc import settingsManager
    settings = settingsManager.loadAllSettings()
    try:
        max_fps = float(settings.get("max_model_fps", 30))
    except (TypeError, ValueError):
        max_fps = 30.0
    return settings.get("inference_backend", "auto"), max(max_fps, 1.0) if max_fps > 0 else 0.0


def end2end_to_head(output):
    """[1, K, 6] rows of x1, y1, x2, y2, conf, class -> [1, 4+nc, K] head layout, one class score per row."""
    rows = np.asarray(output, dtype=np.float32).reshape(-1, 6)
    classes = np.clip(np.rint(rows[:, 5]).astype(np.int64), 0, None)
    head = np.zeros((len(rows), 5 + classes.max(initial=0)), dtype=np.float32)
    head[:, :4] = rows[:, :4]
    head[np.arange(len(rows)), 4 + classes] = rows[:, 4]
    return head.T[None]


def dml_compatible_model(data):
    """The model with opset 22 relabelled 21. DirectML has no opset-22 Conv and MaxPool, so the bloom models would run
    those on the CPU. 22 only added bfloat16 to them. The version is written near the end, after the weights."""
    at = data.rfind(b"\x42\x02\x10\x16", max(len(data) - 4096, 0))
    return data if at < 0 else data[:at + 3] + b"\x15" + data[at + 4:]


def graphics_cards():
    """The names of the graphics cards with a driver on this Windows PC. Empty elsewhere."""
    names = []
    if sys.platform != "win32":
        return names
    import winreg
    display_class = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, display_class) as cards:
        for i in range(winreg.QueryInfoKey(cards)[0]):
            number = winreg.EnumKey(cards, i)
            if not number.isdigit():  # the other subkeys aren't cards, and can't be opened
                continue
            try:
                with winreg.OpenKey(cards, number) as card:
                    name = winreg.QueryValueEx(card, "DriverDesc")[0]
            except OSError:
                continue
            if name not in names:
                names.append(name)
    return names


def _opencv_net(path):
    # Given the path, OpenCV can't open a file in a folder with letters like é or 中 in its name on Windows.
    return cv2.dnn.readNetFromONNX(np.fromfile(path, dtype=np.uint8))


def _directml_session(path):
    """An ONNX Runtime session on the graphics card, or None when DirectML isn't there or doesn't start."""
    import onnxruntime as ort
    if "DmlExecutionProvider" not in ort.get_available_providers():
        return None
    options = ort.SessionOptions()
    # DirectML needs these two (ONNX Runtime's DirectML notes).
    options.enable_mem_pattern = False
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.log_severity_level = 3
    model = dml_compatible_model(Path(path).read_bytes())
    for dml in DML_OPTIONS:
        try:
            session = ort.InferenceSession(model, options, providers=[("DmlExecutionProvider", dml), "CPUExecutionProvider"])
        except Exception:
            if not dml:
                raise
            continue
        # ONNX Runtime can quietly move to its own CPU mode, which is slower here than OpenCV
        if session.get_providers()[0] == "DmlExecutionProvider":
            session.disable_fallback()  # it would do the same on a failed run, so forward() never saw the error
            return session
    return None


class OrtNet:
    """An ONNX Runtime session behind OpenCV DNN's setInput / forward calls."""

    def __init__(self, path, session, max_fps):
        self.path = str(path)
        self.session = session
        self.end2end = session.get_outputs()[0].shape[2:] == [6]
        self.interval = 1 / max_fps if max_fps else 0
        self.next_run = 0
        self._turns = threading.Lock()
        self._turn = threading.local()  # .runs: how many runs this thread has waited for but not done yet
        self.cpu_net = None  # OpenCV's net, once the GPU has failed

    def getLayerNames(self):
        # load_onnx_model asks for the head of end2end exports only when it sees TopK.
        return ["TopK", END2END_HEAD] if self.end2end else []

    def setInput(self, blob):
        self.blob = np.ascontiguousarray(blob, dtype=np.float32)

    def forward(self, head=None):
        wait_turn(self)
        self._turn.runs = max(getattr(self._turn, "runs", 0) - 1, 0)
        if self.cpu_net is None:
            try:
                with _gpu_lock:
                    output = self.session.run(None, {self.session.get_inputs()[0].name: self.blob})[0]
                return end2end_to_head(output) if head is not None and self.end2end else output
            except Exception as exc:
                # A driver reset or a full card loses the session for good, so the rest runs on the CPU.
                terminal.warn(f"{Path(self.path).name} failed on the GPU ({exc}); using the CPU.", "ai")
                self.cpu_net = _opencv_net(self.path)
                self.session = None  # frees the graphics card's memory
                self.interval = 0  # the cap is only for the graphics card
        self.cpu_net.setInput(self.blob)
        return self.cpu_net.forward(head) if head is not None else self.cpu_net.forward()


def wait_turn(net, runs=1):
    """Wait until the frame cap allows this thread's next run. Call it before a screenshot, so the model sees a new one.
    Several runs on one screenshot go straight after each other, and the next wait is that much longer."""
    if not isinstance(net, OrtNet) or not net.interval or getattr(net._turn, "runs", 0):
        return
    with net._turns:
        # Windows' sleep wakes up to 15.6 ms late, so count from when this run is due, not from when it wakes.
        now = time.perf_counter()
        due = net.next_run if now - net.next_run < net.interval else now
        net.next_run = due + net.interval * runs
    net._turn.runs = runs
    time.sleep(max(due - now, 0))


def read_net(path):
    """A DirectML net where the setting and the machine allow it, else OpenCV's net."""
    backend, max_fps = read_settings()
    if sys.platform == "win32" and backend != "cpu":
        name = Path(path).name
        try:
            session = _directml_session(path)
            _print_once(f"{name} runs on the {'GPU (DirectML)' if session else 'CPU, DirectML is not available'}")
            if session:
                return OrtNet(path, session, max_fps)
        except Exception as exc:
            _print_once(f"Could not load {name} on the GPU ({exc}); using the CPU.")
    return _opencv_net(path)
