"""Run the ONNX detection models on the GPU with ONNX Runtime's DirectML provider (Windows).

read_net(path) returns an object with the same setInput / forward / getLayerNames calls as an
OpenCV DNN net, so each loader changes by one line and every "opencv_onnx" code path keeps
working unchanged. Where DirectML isn't available (macOS, Linux, CPU-only onnxruntime) or the
setting says CPU, it returns cv2.dnn.readNetFromONNX(path), exactly as before.

General settings:
  inference_backend  "auto" (DirectML when available, else OpenCV) | "gpu" | "cpu" (OpenCV)
  max_model_fps      cap on runs per second for each loaded model, so several Roblox clients can
                     share one GPU (default 30; 0 = no cap)
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import numpy as np

BACKENDS = ("auto", "gpu", "cpu")
DEFAULT_MAX_FPS = 30.0
MIN_MAX_FPS = 1.0  # a lower cap would leave a scan sleeping too long to stop
# Laptops list the built-in graphics first, so ask for the fast card. Without this option Windows' first one is used.
DML_OPTIONS = ({"performance_preference": "high_performance", "device_filter": "gpu"}, {})
# ai_gather_common reads an end2end export at this layer under OpenCV (whose TopK is broken).
# ONNX Runtime runs TopK correctly, so for those models forward() converts the end2end result
# back into that head's layout and the existing decoder handles it.
END2END_HEAD = "onnx_node!/model.23/Concat_3"

_printed = set()
_printed_lock = threading.Lock()
# DirectML sessions in one process share one GPU device, and running two of them at once from
# different threads fails inside DirectML ("DmlCommandRecorder ... Unspecified error"). So GPU
# runs in a process take turns; separate macro processes (one per Roblox client) don't need to.
_gpu_lock = threading.Lock()


def _print_once(key, message):
    with _printed_lock:
        if key in _printed:
            return
        _printed.add(key)
    print(message)


def read_settings():
    """(backend, max_fps) from the current profile's general settings, with safe defaults."""
    try:
        from modules.misc import settingsManager

        settings = settingsManager.loadAllSettings() or {}
    except Exception:
        settings = {}
    backend = str(settings.get("inference_backend") or "auto").strip().lower()
    if backend not in BACKENDS:
        backend = "auto"
    try:
        max_fps = float(settings.get("max_model_fps", DEFAULT_MAX_FPS))
    except (TypeError, ValueError):
        max_fps = DEFAULT_MAX_FPS
    if not max_fps > 0:  # also catches nan
        return backend, 0.0
    return backend, max(max_fps, MIN_MAX_FPS)


def directml_available():
    try:
        import onnxruntime
    except Exception:
        return False
    try:
        return "DmlExecutionProvider" in onnxruntime.get_available_providers()
    except Exception:
        return False


def choose_backend(setting):
    """'directml' or 'opencv' for an inference_backend setting."""
    if setting == "cpu":
        return "opencv"
    if directml_available():
        return "directml"
    if setting == "gpu" and sys.platform == "win32":
        _print_once(
            "gpu_missing",
            "[Inference] GPU was chosen but DirectML isn't available (install onnxruntime-directml "
            "with install_dependencies.bat); using the CPU.",
        )
    return "opencv"


def end2end_to_head(output):
    """[1, K, 6] rows of x1, y1, x2, y2, conf, class -> [1, 4+nc, K] head layout, one class score per row."""
    rows = np.asarray(output, dtype=np.float32).reshape(-1, 6)
    classes = np.clip(np.rint(rows[:, 5]).astype(np.int64), 0, None)
    nc = int(classes.max()) + 1 if len(classes) else 1
    head = np.zeros((len(rows), 4 + nc), dtype=np.float32)
    head[:, :4] = rows[:, :4]
    head[np.arange(len(rows)), 4 + classes] = rows[:, 4]
    return head.T[None]


def _read_varint(data, i):
    value = shift = 0
    while True:
        byte = data[i]
        i += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, i
        shift += 7


def dml_compatible_model(data):
    """The model bytes with a default-domain opset of 22 relabelled 21, or None if nothing changes.

    DirectML in onnxruntime-directml 1.23 has no kernels for opset-22 Conv and MaxPool, so an
    opset-22 export (the bloom models) runs those on the CPU, slower than plain OpenCV. Opset 22
    only added bfloat16 types to those ops; for float32 graphs 21 means the same thing. Both
    numbers are one-byte varints, so the patch is a single byte in ModelProto.opset_import.
    """
    data = bytes(data)
    patch_at = []
    i = 0
    try:
        while i < len(data):
            key, i = _read_varint(data, i)
            field, wire = key >> 3, key & 7
            if wire == 0:
                _, i = _read_varint(data, i)
            elif wire == 1:
                i += 8
            elif wire == 5:
                i += 4
            elif wire == 2:
                length, i = _read_varint(data, i)
                start, i = i, i + length
                if field == 8:  # OperatorSetIdProto: 1 = domain, 2 = version
                    j, domain, version_at = start, b"", None
                    while j < i:
                        sub_key, j = _read_varint(data, j)
                        if sub_key == (1 << 3 | 2):
                            n, j = _read_varint(data, j)
                            domain, j = data[j:j + n], j + n
                        elif sub_key == (2 << 3 | 0):
                            version_at = j
                            _, j = _read_varint(data, j)
                        else:
                            return None
                    if domain in (b"", b"ai.onnx") and version_at is not None and data[version_at] == 22:
                        patch_at.append(version_at)
            else:
                return None
    except IndexError:
        return None
    if not patch_at:
        return None
    patched = bytearray(data)
    for position in patch_at:
        patched[position] = 21
    return bytes(patched)


def _is_end2end(shape):
    return len(shape) == 3 and shape[2] == 6 and shape[1] != 6


class OrtNet:
    """An ONNX Runtime session behind OpenCV DNN's setInput / forward calls."""

    def __init__(self, path, max_fps=DEFAULT_MAX_FPS, providers=None, session=None):
        if session is None:
            import onnxruntime as ort

            options = ort.SessionOptions()
            # DirectML needs these two (ONNX Runtime's DirectML notes).
            options.enable_mem_pattern = False
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            options.log_severity_level = 3
            providers = providers or ["DmlExecutionProvider", "CPUExecutionProvider"]
            model = str(path)
            if "DmlExecutionProvider" in providers:
                with open(path, "rb") as handle:
                    model = dml_compatible_model(handle.read()) or model
                for dml in DML_OPTIONS:
                    chosen = [(name, dml) if name == "DmlExecutionProvider" else name for name in providers]
                    try:
                        session = ort.InferenceSession(model, sess_options=options, providers=chosen)
                    except Exception:
                        if not dml:
                            raise
                        continue
                    if session.get_providers()[0] == "DmlExecutionProvider":
                        break
            else:
                session = ort.InferenceSession(model, sess_options=options, providers=providers)
        self.session = session
        self.path = str(path)
        self.providers = list(session.get_providers())
        self._input = session.get_inputs()[0].name
        output = session.get_outputs()[0]
        self._output = output.name
        self.end2end = _is_end2end(output.shape)
        self._min_interval = 1.0 / max_fps if max_fps and max_fps > 0 else 0.0
        self._last_run = None
        self._blob = None
        self._lock = threading.Lock()
        self._cpu_net = None  # OpenCV's net, once the GPU has failed

    @property
    def on_gpu(self):
        return bool(self.providers) and self.providers[0] == "DmlExecutionProvider"

    def getLayerNames(self):
        # load_onnx_model asks for the head of end2end exports only when it sees TopK.
        return ["TopK", END2END_HEAD] if self.end2end else []

    def setInput(self, blob):
        self._blob = np.ascontiguousarray(blob, dtype=np.float32)

    def wait_turn(self):
        """Wait until the frame cap allows the next run. Call it before taking a screenshot, so the model sees a new one."""
        wait = (self._last_run or 0) - time.perf_counter()
        if self._min_interval and wait > 0:
            time.sleep(wait)

    def forward(self, head=None):
        with self._lock:
            if self._min_interval:
                # Runs go in fixed slots. On Windows (Python 3.10) sleep wakes up to a timer tick
                # (~15.6 ms) late, so the next slot counts from where this one was due, not from
                # when it woke: the average then lands on the cap instead of well below it.
                now = time.perf_counter()
                if self._last_run is not None and now < self._last_run:
                    time.sleep(self._last_run - now)
                start = time.perf_counter()
                due = self._last_run
                slot = due if due is not None and start - due < self._min_interval else start
                self._last_run = slot + self._min_interval  # when the next run is due
            blob = self._blob
            if self.on_gpu and self._cpu_net is None:
                try:
                    with _gpu_lock:
                        output = self.session.run([self._output], {self._input: blob})[0]
                except Exception as exc:
                    # A driver reset or a full card loses the session for good, so the rest runs on the CPU.
                    import cv2

                    print(f"[Inference] {Path(self.path).name} failed on the GPU ({exc}); using the CPU.")
                    self._cpu_net = cv2.dnn.readNetFromONNX(self.path)
            if self._cpu_net is not None:
                self._cpu_net.setInput(blob)
                return self._cpu_net.forward(head) if head is not None else self._cpu_net.forward()
            if not self.on_gpu:
                output = self.session.run([self._output], {self._input: blob})[0]
        if head is not None and self.end2end:
            return end2end_to_head(output)
        return output


def read_net(path, setting=None, max_fps=None):
    """A DirectML-backed net where the setting and the machine allow it, else OpenCV's net."""
    if setting is None or max_fps is None:
        saved_setting, saved_fps = read_settings()
        setting = saved_setting if setting is None else setting
        max_fps = saved_fps if max_fps is None else max_fps
    name = Path(str(path)).name
    if choose_backend(setting) == "directml":
        try:
            net = OrtNet(path, max_fps=max_fps)
            if net.on_gpu:
                _print_once(("loaded", name), f"[Inference] {name} runs on the GPU (DirectML)")
                return net
            # ONNX Runtime quietly moved to its own CPU mode, which is slower here than OpenCV
            _print_once(("cpu", name), f"[Inference] DirectML did not start for {name}; using the CPU.")
        except Exception as exc:
            _print_once(("failed", name), f"[Inference] Could not load {name} on the GPU ({exc}); using the CPU.")
    import cv2

    return cv2.dnn.readNetFromONNX(str(path))
