"""Shared code for the AI gather patterns.

AiPattern at the end of this file is what they are built on. It holds the settings, runtime, start-up, sprinkler
position and error handling, so a pattern file only has how it reads the screen and where it goes.

Pattern files installed by an older version can still run against this file, so keep the names they use."""

from __future__ import annotations

import bisect
import math
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path

import cv2
import numpy as np

from modules.controls.sleep import InterruptRequested, is_paused, is_stopped
from modules.logging import app_log, terminal
from modules.misc.modelManager import CoreMLModel, import_coreml

# None before macOS 12.3, where AI Gather uses the ONNX models instead.
ct = import_coreml()

# Optional: the ONNX tests on Windows run without either.
try:
    import mss
except Exception:
    mss = None

try:
    from PIL import Image, ImageGrab  # noqa: F401  (patterns read agc.Image)
except Exception:
    Image = None
    ImageGrab = None


ROBLOX_VIEWPORT_WIDTH = 1364
ROBLOX_VIEWPORT_HEIGHT = 732
AT_CROP = (186, 128, 186, 124)  # left, top, right, bottom
INPUT_WIDTH = ROBLOX_VIEWPORT_WIDTH - AT_CROP[0] - AT_CROP[2]
INPUT_HEIGHT = ROBLOX_VIEWPORT_HEIGHT - AT_CROP[1] - AT_CROP[3]
SPRINKLER_INPUT_WIDTH = 736
SPRINKLER_INPUT_HEIGHT = 736
NMS_THRESHOLD = 0.5
ONNX_END2END_HEAD = "onnx_node!/model.23/Concat_3"
ONNX_END2END_TOPK = 300  # /model.23/TopK and TopK_1 in both old token and sprinkler models.
# Tiles past a field's half-size a sprinkler detection may sit before it is ignored; matches LEASH_HARD_MARGIN.
FIELD_BOUND_MARGIN = 2.5
# For patterns that ask to recover_outside: a sprinkler that keeps showing up on one spot outside the field means the tracked position is wrong, not the sprinkler.
LOST_LOOKS = 3
LOST_SECONDS = 5.0
LOST_SPOT_RADIUS = 2.0
# A sprinkler outside the field is only believed once the tracked position is itself this far outside it,
# and that sprinkler has been seen in one place for this long with none inside the field.
LOST_POSITION_MARGIN = 1.0
LOST_POSITION_CONFIRM_S = 3.0
LOST_POSITION_MIN_SIGHTINGS = 4
_LOST_POSITION_MAX_GAP_S = 2.5
_LOST_POSITION_SPOT_RADIUS = 1.5
LEASH_HARD_MARGIN = 2.5

MIN_MOVE_DISTANCE = 0.08
TARGET_LOCK_LOST_TIMEOUT = 0.9
TARGET_LOCK_SWITCH_DISTANCE = 1.25
TARGET_LOCK_SWITCH_SCORE_MULTIPLIER = 2.25

FRAME_POSE_LAG_S = 0.08
_WALK_HISTORY_MAX_AGE_S = 10.0

TILES_PER_FLOWER = 3.908 / 4
FIELD_EDGE_ROOM = 1.5       # tiles short of the last flowers that tokens are still walked to
MAX_WIDTH = 8               # the widest a gather can be set to

NORMALIZED_CAL_RATIOS = [
    (0.395314, 0.427995),
    (0.597795, 0.430686),
    (0.320584, 0.721513),
    (0.670597, 0.722439),
]

LABELS_SPRINKLER = {
    0: "Sprinkler",
    1: "Supreme",
}

LABELS_TOKENS = {
    0: "Activated Target", 1: "Baby Love", 2: "Beamstorm", 3: "Beesmas Cheer Token",
    4: "Black Bear Morph", 5: "Bloom", 6: "Blue Bomb Sync", 7: "Blue Boost",
    8: "Blueberry", 9: "Bomb", 10: "Brown Bear Morph", 11: "Coconut",
    12: "ComboCoconut", 13: "Duped Baby Love", 14: "Duped Beamstorm",
    15: "Duped Beesmas Cheer Token", 16: "Duped Black Bear Morph",
    17: "Duped Blue Bomb Sync", 18: "Duped Blue Boost", 19: "Duped Blueberry",
    20: "Duped Bomb", 21: "Duped Brown Bear Morph", 22: "Duped Festive Blessing Token",
    23: "Duped Festive Gift Token", 24: "Duped Festive Mark Token", 25: "Duped Fetch",
    26: "Duped Flame Fuel", 27: "Duped Focus", 28: "Duped Fuzz Bombs Token",
    29: "Duped Glitch Token", 30: "Duped Glob", 31: "Duped Gumdrop Barrage",
    32: "Duped Haste", 33: "Duped Honey Mark Token", 34: "Duped Honey Token",
    35: "Duped Impale", 36: "Duped Inferno Token", 37: "Duped Inflate Balloons",
    38: "Duped Inspire Token", 39: "Duped Jelly Bean", 40: "Duped Map Corruption",
    41: "Duped Mark Surge Token", 42: "Duped Melody", 43: "Duped Mind Hack",
    44: "Duped Mother Bear Morph", 45: "Duped Panda Bear Morph", 46: "Duped Pineapple",
    47: "Duped Polar Bear Morph", 48: "Duped Pollen Haze", 49: "Duped Pollen Mark Token",
    50: "Duped Pulse", 51: "Duped Puppy Love", 52: "Duped Rage Token",
    53: "Duped Rain Cloud", 54: "Duped Red Bomb Sync", 55: "Duped Red Boost",
    56: "Duped Science Bear Morph", 57: "Duped Scratch", 58: "Duped Snowflake",
    59: "Duped Snowglobe Shake", 60: "Duped Strawberry", 61: "Duped Summon Frog Token",
    62: "Duped Sunflower Seed", 63: "Duped Surprise Party", 64: "Duped Tabby Love",
    65: "Duped Target Practice Token", 66: "Duped Token Link", 67: "Duped Tornado",
    68: "Duped Treat", 69: "Duped Triangulate Token", 70: "Duped White Boost",
    71: "Falling Star", 72: "Festive Blessing Token", 73: "Festive Gift Token",
    74: "Festive Mark Station", 75: "Festive Mark Token", 76: "Fetch",
    77: "Flame Fuel", 78: "Focus", 79: "Fully Collected Target",
    80: "Fuzz Bombs Token", 81: "Glitch Token", 82: "Glob",
    83: "Gumdrop Barrage", 84: "Haste", 85: "Honey Mark Station",
    86: "Honey Mark Token", 87: "Honey Token", 88: "Impale",
    89: "Inferno Token", 90: "Inflate Balloons", 91: "Inspire Token",
    92: "Jelly Bean", 93: "Map Corruption", 94: "Mark Surge Token",
    95: "Melody", 96: "Mind Hack", 97: "Mother Bear Morph",
    98: "Panda Bear Morph", 99: "Pineapple", 100: "Polar Bear Morph",
    101: "Pollen Haze", 102: "Pollen Mark Station", 103: "Pollen Mark Token",
    104: "Precise Mark Station", 105: "Precise Mark Target", 106: "Pulse",
    107: "Puppy Love", 108: "Rage Token", 109: "Rain Cloud",
    110: "Red Bomb Sync", 111: "Red Boost", 112: "Science Bear Morph",
    113: "Scratch", 114: "Smiley", 115: "Snowflake",
    116: "Snowglobe Shake", 117: "Strawberry", 118: "Summon Frog Token",
    119: "Sunflower Seed", 120: "Surprise Party", 121: "Tabby Love",
    122: "Target Practice Token", 123: "TennisBall", 124: "Token Link",
    125: "Tornado", 126: "Treat", 127: "Triangulate Token",
    128: "Unactivated Target", 129: "White Boost",
}


def src_root():
    """Return the macro `src/` directory (parent of `modules/`)."""
    return Path(__file__).resolve().parents[2]


MODEL_DIR = (src_root() / "data" / "models").resolve()


def coreml_available():
    """Return whether Core ML loaded successfully in this environment."""
    return ct is not None


def coerce_float(value, default):
    try:
        return float(value)
    except Exception:
        return float(default)


def coerce_int(value, default):
    try:
        return int(float(value))
    except Exception:
        return int(default)


def coerce_text(value, default=""):
    if value is None:
        return default
    return str(value).strip()


def coerce_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y", "on", "enabled", "enable"):
        return True
    if text in ("0", "false", "no", "n", "off", "disabled", "disable"):
        return False
    return bool(default)


def parse_token_names(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        items = value
    else:
        items = str(value).replace("\n", ",").split(",")
    out = []
    seen = set()
    for item in items:
        name = str(item).strip()
        if name and name not in seen:
            out.append(name)
            seen.add(name)
    return out


def preferred_token_weights(value, default_weights):
    names = parse_token_names(value)
    if not names:
        return dict(default_weights)

    max_weight = 100
    step = 5
    out = {}
    for index, name in enumerate(names):
        out[name] = max(max_weight - (index * step), 5)
    return out


def ignored_token_names(value, default_names):
    names = parse_token_names(value)
    if not names:
        return set(default_names)
    return set(names)


def check_missing_models(tag, model_names):
    try:
        from modules.misc.modelManager import ensure_missing_models

        result = ensure_missing_models(model_names)
        if result.get("downloaded"):
            terminal.info(f"[{tag}] Downloaded missing AI model(s): {', '.join(result['downloaded'])}")
            app_log.tell(tag, "Downloaded the AI models it needs.", "bright green")
        failures = result.get("failures")
        if failures:
            terminal.warn(f"[{tag}] Could not download AI model(s): {'; '.join(f'{name}: {reason}' for name, reason in failures.items())}")
            app_log.tell(tag, f"Could not download {'some' if result.get('downloaded') else 'any'} of the AI models it needs."
                              f" The reason is in {app_log.detailsPlace()}.", "orange", every=3600)
        return result
    except Exception as exc:
        terminal.warn(f"[{tag}] Could not check missing AI models: {exc}")
        app_log.tell(tag, "Could not download the AI models it needs. Check your internet connection.", "orange", every=3600)
        return {"failures": {"model download": str(exc)}}


def debug_log(tag, message, debug_mode, min_interval=0.0, key=None, log_times=None):
    if not debug_mode:
        return
    if log_times is None:
        log_times = {}

    now = time.time()
    log_key = key or message
    last = log_times.get(log_key, 0.0)
    if min_interval > 0 and now - last < min_interval:
        return

    log_times[log_key] = now
    terminal.info(f"[{tag}][debug] {message}")


def get_runtime_state(owner, attr_name, global_name, globals_dict):
    state = getattr(owner, attr_name, None) if owner is not None else None
    if not isinstance(state, dict):
        state = globals_dict.get(global_name)
    elif not state.get("_retired"):
        return state

    if not isinstance(state, dict):
        state = {}
    elif state.get("_retired"):
        # Leave late writes on the old dict. start_runtime closes the old capture session on rebuild.
        state = {"capture": state.get("capture")}
    globals_dict[global_name] = state

    if owner is not None:
        setattr(owner, attr_name, state)

    return state


def default_points(screen_w, screen_h):
    # Roblox fixes the vertical field of view, so a tile's size in pixels follows the window's height. A wider or
    # narrower window only shows more or less at the sides.
    reference_w = screen_h * ROBLOX_VIEWPORT_WIDTH / ROBLOX_VIEWPORT_HEIGHT
    return np.array(
        [
            [int(round(screen_w / 2 + (nx - 0.5) * reference_w)), int(round(ny * screen_h))]
            for nx, ny in NORMALIZED_CAL_RATIOS
        ],
        dtype=np.float32,
    )


def compute_homography(capture_width, capture_height):
    points = default_points(capture_width, capture_height)
    destination = np.array(
        [[-5, -5], [5, -5], [-5, 5], [5, 5]],
        dtype=np.float32,
    )
    homography, _ = cv2.findHomography(points, destination, cv2.RANSAC)
    return homography


def preprocess_coreml_image(frame, input_width, input_height):
    if frame.shape[1] != int(input_width) or frame.shape[0] != int(input_height):
        frame = cv2.resize(frame, (int(input_width), int(input_height)), interpolation=cv2.INTER_LINEAR)

    # CoreMLModel accepts BGRA/BGR numpy directly and avoids a PIL round-trip.
    if frame.ndim == 3 and frame.shape[2] == 4:
        return np.ascontiguousarray(frame)
    return cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA)


def letterbox_rgb(frame, input_width, input_height):
    """Apply Ultralytics-style centered letterboxing and retain its inverse transform."""
    if frame.ndim == 3 and frame.shape[2] == 4:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGRA2RGB)
    else:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    frame_height, frame_width = rgb.shape[:2]
    scale = min(input_width / float(frame_width), input_height / float(frame_height))
    resized_width = max(1, int(round(frame_width * scale)))
    resized_height = max(1, int(round(frame_height * scale)))
    resized = cv2.resize(rgb, (resized_width, resized_height), interpolation=cv2.INTER_LINEAR)
    pad_x = (input_width - resized_width) // 2
    pad_y = (input_height - resized_height) // 2
    letterboxed = np.full((input_height, input_width, 3), 114, dtype=np.uint8)
    letterboxed[pad_y:pad_y + resized_height, pad_x:pad_x + resized_width] = resized
    return letterboxed, {"scale": scale, "pad_x": pad_x, "pad_y": pad_y}


def preprocess_petal_image(frame, input_width, input_height):
    letterboxed, transform = letterbox_rgb(frame, input_width, input_height)
    # CoreMLModel accepts BGRA numpy; letterbox_rgb already produced RGB, so swap once.
    return cv2.cvtColor(letterboxed, cv2.COLOR_RGB2BGRA), transform


def _rgb_to_nchw_float32(rgb):
    height, width, channels = rgb.shape
    out = np.empty((1, channels, height, width), dtype=np.float32)
    for c in range(channels):
        np.copyto(out[0, c], rgb[:, :, c])
    out /= np.float32(255.0)
    return out


def preprocess_petal_onnx_image(frame, input_width, input_height):
    letterboxed, transform = letterbox_rgb(frame, input_width, input_height)
    return _rgb_to_nchw_float32(letterboxed), transform


def preprocess_onnx_image(frame, input_width, input_height):
    if frame.shape[1] != int(input_width) or frame.shape[0] != int(input_height):
        frame = cv2.resize(frame, (int(input_width), int(input_height)), interpolation=cv2.INTER_LINEAR)

    if frame.ndim == 3 and frame.shape[2] == 4:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGRA2RGB)
    else:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    return _rgb_to_nchw_float32(rgb)


def postprocess(output, confidence_threshold):
    """Decode classic YOLO ONNX output shaped [1, 4+nc, N]."""
    outputs = np.squeeze(output[0])
    if outputs.ndim != 2 or outputs.shape[0] < 5:
        return []

    class_probs = outputs[4:, :]
    confidences = np.max(class_probs, axis=0)
    mask = confidences > confidence_threshold
    if not np.any(mask):
        return []

    filtered_confidences = confidences[mask]
    class_ids = np.argmax(class_probs[:, mask], axis=0)
    boxes_data = outputs[:4, mask]
    cx, cy, box_w, box_h = boxes_data
    x1 = cx - box_w / 2.0
    y1 = cy - box_h / 2.0
    boxes = np.stack((x1, y1, box_w, box_h), axis=1)

    indices = cv2.dnn.NMSBoxes(
        boxes.tolist(),
        filtered_confidences.tolist(),
        confidence_threshold,
        NMS_THRESHOLD,
    )

    detections = []
    if len(indices) > 0:
        for index in np.array(indices).flatten():
            bx, by, bw, bh = boxes[index]
            detections.append(((bx, by, bx + bw, by + bh), int(class_ids[index]), float(filtered_confidences[index])))
    return detections


def postprocess_tokens(output, confidence_threshold):
    """Decode CoreML end2end output shaped [1, max_det, 6] as xyxy/conf/cls."""
    pred = output[0]
    if pred.ndim != 3 or pred.shape[0] < 1 or pred.shape[2] < 6:
        return []

    detections = []
    for row in pred[0]:
        x1, y1, x2, y2, confidence, class_id = row[:6]
        confidence = float(confidence)
        if confidence < confidence_threshold:
            continue

        x1 = float(x1)
        y1 = float(y1)
        x2 = float(x2)
        y2 = float(y2)
        if x2 <= x1 or y2 <= y1:
            continue

        detections.append(((x1, y1, x2, y2), int(round(float(class_id))), confidence))
    return detections


def postprocess_head(output, confidence_threshold):
    """Decode the raw head tensor of an end2end export, shaped [1, 4+nc, N] as xyxy boxes then class scores."""
    pred = output[0][0].T
    anchors, classes = np.nonzero(pred[:, 4:] > confidence_threshold)
    rows = np.column_stack((pred[anchors, :4], pred[anchors, 4 + classes], classes))
    rows = rows[np.argsort(-rows[:, 4], kind="stable")]
    return postprocess_tokens([rows[None]], confidence_threshold)[:ONNX_END2END_TOPK]


def decode_detections(runtime, prefix, output, confidence_threshold):
    if runtime.get(f"{prefix}_model_kind") == "opencv_onnx":
        if runtime.get(f"{prefix}_output"):
            return postprocess_head(output, confidence_threshold)
        return postprocess(output, confidence_threshold)
    return postprocess_tokens(output, confidence_threshold)


def build_capture(viewport, capture_backend="auto"):
    from modules.screen import virtual_display, windows_scale
    if virtual_display.active():
        virtual_display.state(require_window=True)
        width, height = virtual_display.size()
        return {"backend": "fuzzy", "viewport": viewport, "width": width, "height": height}
    if viewport is not None:
        left = int(getattr(viewport, "mx", 0))
        top = int(getattr(viewport, "my", 0))
        width_px = int(getattr(viewport, "mw", 0))
        height_px = int(getattr(viewport, "mh", 0))
    else:
        left = 0
        top = 0
        width_px = 0
        height_px = 0

    backend = (capture_backend or "auto").lower()
    if backend in ("auto", "mss") and mss is not None:
        from modules.screen.mss_session import new_mss, primary_monitor
        session = new_mss()
        if width_px <= 0 or height_px <= 0:
            monitor = primary_monitor(session.monitors)
            left = int(monitor["left"])
            top = int(monitor["top"])
            grab_w, grab_h = int(monitor["width"]), int(monitor["height"])
            scale = windows_scale.primary()
            width_px, height_px = int(grab_w / scale), int(grab_h / scale)
        else:
            left, top, grab_w, grab_h = windows_scale.toScreenArea(left, top, width_px, height_px)
        monitor = {"left": left, "top": top, "width": grab_w, "height": grab_h}
        return {
            "backend": "mss",
            "viewport": viewport,
            "session": session,
            "monitor": monitor,
            "scale": grab_w / width_px,
            "width": width_px,
            "height": height_px,
        }

    if backend in ("auto", "pil", "pillow") and ImageGrab is not None:
        if width_px <= 0 or height_px <= 0:
            grab_w, grab_h = _grab_pillow({}).size
            scale = windows_scale.primary()
            width_px, height_px = int(grab_w / scale), int(grab_h / scale)
            left = 0
            top = 0
        else:
            left, top, grab_w, grab_h = windows_scale.toScreenArea(left, top, width_px, height_px)
        return {
            "backend": "pil",
            "viewport": viewport,
            "bbox": (left, top, left + grab_w, top + grab_h),
            "scale": grab_w / width_px,
            "width": width_px,
            "height": height_px,
        }

    raise RuntimeError(f"No supported capture backend found for '{backend}'. Install mss or Pillow.")


def _grab_pillow(capture):
    from modules.screen.capture_timing import timed
    # Pillow otherwise crops secondary-monitor coordinates out of the primary screen.
    desktop = sys.platform == "win32" and capture.get("viewport") is not None
    return timed("pillow", ImageGrab.grab)(bbox=capture.get("bbox"), all_screens=desktop)


def normalize_capture_frame(frame, capture):
    """Return a frame in the logical point space used by the AI geometry."""
    if cv2 is None or getattr(frame, "shape", None) is None or len(frame.shape) < 2:
        return frame
    width_px = int(capture.get("width") or 0)
    height_px = int(capture.get("height") or 0)
    if width_px <= 0 or height_px <= 0:
        return frame
    if frame.shape[1] == width_px and frame.shape[0] == height_px:
        return frame
    return cv2.resize(frame, (width_px, height_px), interpolation=cv2.INTER_AREA)


def mss_grab_to_array(session, monitor, capture=None):
    from modules.screen import screen_stream
    frame = screen_stream.grab(monitor["left"], monitor["top"], monitor["width"], monitor["height"])
    if frame is None:
        shot = session.grab(monitor)
        frame = np.frombuffer(shot.raw, dtype=np.uint8).reshape((shot.height, shot.width, 4))
    if capture is not None:
        frame = normalize_capture_frame(frame, capture)
    return frame


def grab_frame(runtime):
    capture = runtime["capture"]
    if capture["backend"] == "fuzzy":
        from modules.screen.screenshot import mssScreenshotNP
        return mssScreenshotNP(0, 0, capture["width"], capture["height"])
    if capture["backend"] == "mss":
        monitor = capture["monitor"]
        return mss_grab_to_array(capture["session"], monitor, capture=capture)

    image = _grab_pillow(capture)
    frame = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
    return normalize_capture_frame(frame, capture)



def crop_rect(frame, rect):
    left, top, width_px, height_px = rect
    return frame[top:top + height_px, left:left + width_px]


_RUNTIME_INIT_LOCK = threading.Lock()


def init_frame_mailbox(runtime):
    with _RUNTIME_INIT_LOCK:
        if runtime.get("frame_lock") is None:
            runtime["frame_lock"] = threading.Lock()
        runtime.setdefault("latest_frame", None)
        runtime.setdefault("latest_frame_time", 0.0)
        runtime.setdefault("latest_frame_id", 0)
        runtime.setdefault("token_last_frame_id", 0)
        runtime.setdefault("sprinkler_last_frame_id", 0)
        if runtime.get("frame_cond") is None:
            runtime["frame_cond"] = threading.Condition(runtime["frame_lock"])


def publish_frame(runtime, frame, *, stop_event=None):
    viewport = runtime.get("capture", {}).get("viewport")
    if getattr(viewport, "questMenuVisibleForAI", False):
        # The quest panel uses logical screen coordinates; capture pixels may be Retina-scaled.
        capture = runtime["capture"]
        right = min(frame.shape[1], round(300 * frame.shape[1] / capture["width"]))
        top = round(150 * frame.shape[0] / capture["height"])
        frame = frame.copy()
        frame[top:, :right] = 0
    cond = runtime.get("frame_cond")
    if cond is None:
        init_frame_mailbox(runtime)
        cond = runtime["frame_cond"]
    with cond:
        if stop_event is not None and stop_event.is_set():
            return None
        runtime["latest_frame"] = frame
        runtime["latest_frame_time"] = time.monotonic()
        frame_id = int(runtime.get("latest_frame_id", 0)) + 1
        runtime["latest_frame_id"] = frame_id
        cond.notify_all()
        return frame_id


def _fallback_frame(runtime):
    # During a capture outage readers must not borrow another thread's MSS session.
    if runtime.get("pose_tracking_enabled") and runtime.get("capture_thread") is not None:
        return None
    return grab_frame(runtime)


def capture_stalled(runtime):
    # Check the feed after inference too: a slow model alone is not a capture outage.
    return (runtime.get("pose_tracking_enabled") and runtime.get("capture_thread") is not None
            and get_latest_frame(runtime, copy=False)[0] is None)


def _mailbox_frame(runtime):
    # Brief timeouts can reuse a frame. A capture outage must not keep feeding old positions.
    if runtime.get("pose_tracking_enabled") and time.monotonic() - runtime.get("latest_frame_time", 0.0) > 1.0:
        return None
    return runtime.get("latest_frame")


def get_latest_frame(runtime, *, copy=True):
    lock = runtime.get("frame_lock")
    if lock is None:
        return None, 0, 0.0
    with lock:
        frame = _mailbox_frame(runtime)
        frame_id = int(runtime.get("latest_frame_id", 0))
        frame_time = float(runtime.get("latest_frame_time", 0.0))
        if frame is None:
            return None, frame_id, frame_time
        return (frame.copy() if copy else frame), frame_id, frame_time


def wait_for_latest_frame(runtime, *, after_id=0, timeout=0.05, copy=True):
    """Return the newest mailbox frame, waiting briefly for a newer id when possible."""
    last_id = int(after_id or 0)
    cond = runtime.get("frame_cond")
    if cond is None:
        init_frame_mailbox(runtime)
        cond = runtime["frame_cond"]
    with cond:
        cond.wait_for(lambda: runtime.get("latest_frame") is not None and runtime.get("latest_frame_id", 0) > last_id,
                      timeout=max(timeout, 0.0))
        # On timeout use the latest publication, even if the id hasn't advanced.
        frame = _mailbox_frame(runtime)
        if frame is not None and copy:
            frame = frame.copy()
        return frame, runtime.get("latest_frame_id", 0), runtime.get("latest_frame_time", 0.0)


def capture_loop(runtime, interval, debug_log_fn=None):
    """Dedicated capture owner: publishes latest full frames into the mailbox."""
    stop_event = runtime.get("capture_stop_event")
    capture = runtime.get("capture") or {}
    session = None
    try:
        if capture.get("backend") == "mss" and mss is not None:
            from modules.screen.mss_session import new_mss
            session = new_mss()
        while stop_event is not None and not stop_event.is_set():
            started = time.time()
            try:
                if not runtime.get("ready"):
                    return
                if session is not None:
                    frame = mss_grab_to_array(session, capture["monitor"], capture=capture)
                else:
                    frame = grab_frame(runtime)
                publish_frame(runtime, frame, stop_event=stop_event)
            except Exception as exc:
                if debug_log_fn:
                    debug_log_fn(f"capture error: {exc}", min_interval=1.0, key="capture_error")
                time.sleep(max(interval, 0.02))
                continue
            remaining = interval - (time.time() - started)
            time.sleep(max(remaining, 0.0))
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass


def _ensure_thread(runtime, prefix, target, args, kwargs, started_message, debug_log_fn):
    """Start a daemon thread kept under runtime["<prefix>_thread"], unless it is running. runtime["<prefix>_stop_event"]
    stops it."""
    thread = runtime.get(f"{prefix}_thread")
    if thread is not None and thread.is_alive():
        return

    stop_event = runtime.get(f"{prefix}_stop_event")
    if stop_event is None or stop_event.is_set():
        runtime[f"{prefix}_stop_event"] = threading.Event()

    thread = threading.Thread(target=target, args=args, kwargs={"debug_log_fn": debug_log_fn, **kwargs}, daemon=True)
    runtime[f"{prefix}_thread"] = thread
    thread.start()
    if debug_log_fn:
        debug_log_fn(started_message, min_interval=1.0, key=f"{prefix}_started")


def _stop_thread(runtime, prefix):
    if not isinstance(runtime, dict):
        return
    stop_event = runtime.get(f"{prefix}_stop_event")
    if stop_event is not None:
        stop_event.set()
    thread = runtime.get(f"{prefix}_thread")
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=1)
    runtime[f"{prefix}_thread"] = None


def ensure_capture_thread(runtime, interval=0.04, debug_log_fn=None):
    init_frame_mailbox(runtime)
    _ensure_thread(runtime, "capture", capture_loop, (runtime, max(float(interval), 0.008)), {},
                   "continuous capture thread started", debug_log_fn)


def stop_capture_thread(runtime=None):
    _stop_thread(runtime, "capture")
    if isinstance(runtime, dict) and runtime.get("pose_tracking_enabled") and runtime.get("frame_cond") is not None:
        # A new field must wait for its own capture, not the previous field's last frame.
        with runtime["frame_cond"]:
            runtime["latest_frame"] = None
            runtime["latest_frame_time"] = 0.0


def wait_for_capture_ready(runtime, timeout=1.0):
    frame, frame_id, _ = wait_for_latest_frame(runtime, after_id=0, timeout=timeout, copy=False)
    return frame is not None and frame_id > 0


def token_crop_for_capture(capture):
    capture_w = int(capture["width"])
    capture_h = int(capture["height"])

    left = int(round(capture_w * (AT_CROP[0] / ROBLOX_VIEWPORT_WIDTH)))
    top = int(round(capture_h * (AT_CROP[1] / ROBLOX_VIEWPORT_HEIGHT)))
    right = int(round(capture_w * (AT_CROP[2] / ROBLOX_VIEWPORT_WIDTH)))
    bottom = int(round(capture_h * (AT_CROP[3] / ROBLOX_VIEWPORT_HEIGHT)))
    crop_w = max(capture_w - left - right, 1)
    crop_h = max(capture_h - top - bottom, 1)
    resize = crop_w != INPUT_WIDTH or crop_h != INPUT_HEIGHT
    return {"rect": (left, top, crop_w, crop_h), "resize": resize}


def model_point_to_capture(runtime, x, y):
    left, top, crop_w, crop_h = runtime["token_crop"]
    return (
        left + (x * crop_w / float(INPUT_WIDTH)),
        top + (y * crop_h / float(INPUT_HEIGHT)),
    )


def capture_box_to_model(runtime, box):
    left, top, crop_w, crop_h = runtime["token_crop"]
    x1, y1, x2, y2 = box
    return (
        (x1 - left) * INPUT_WIDTH / crop_w,
        (y1 - top) * INPUT_HEIGHT / crop_h,
        (x2 - left) * INPUT_WIDTH / crop_w,
        (y2 - top) * INPUT_HEIGHT / crop_h,
    )


HOVER_HEIGHT = 3.5          # tiles above the field that duped tokens float
HOVER_SECONDS = 1.3         # they only count after the player has stood under them for a second
HOVER_REACH = 0.7           # still under it


def hovers(name):
    """Whether a token floats over the field until the player has stood under it. Smileys only come as duped ones."""
    return name == "Smiley" or name.startswith("Duped ")


def box_offset(runtime, box, name=""):
    """Tiles from the player to the middle of a detection. None for a duped token that can't be placed, which only happens
    when its name is given."""
    x1, y1, x2, y2 = box
    x, y = model_point_to_capture(runtime, (x1 + x2) / 2.0, (y1 + y2) / 2.0)
    if hovers(name):
        return spot_at_height(x, y, runtime["capture"]["width"], runtime["capture"]["height"], HOVER_HEIGHT)
    return relative_distance(x, y, runtime["homography"])


def bgr_frame(frame):
    if frame.ndim == 3 and frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    return frame.copy()


def recording_dir():
    path = src_root() / "data" / "user" / "fuzzy_ai_recordings"
    path.mkdir(parents=True, exist_ok=True)
    return path


def draw_label(frame, text, x, y, color):
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.45
    thickness = 1
    (text_w, text_h), baseline = cv2.getTextSize(text, font, font_scale, thickness)
    y = max(y, text_h + 6)
    cv2.rectangle(frame, (x, y - text_h - baseline - 4), (x + text_w + 4, y + 2), color, -1)
    cv2.putText(frame, text, (x + 2, y - baseline - 1), font, font_scale, (0, 0, 0), thickness, cv2.LINE_AA)


def write_recording_frame(runtime, writer, annotated, debug_log_fn=None):
    try:
        with runtime["recording_lock"]:
            if writer["kind"] == "ffmpeg":
                process = writer.get("process")
                if process and process.stdin and process.poll() is None:
                    process.stdin.write(annotated.tobytes())
            else:
                writer["writer"].write(annotated)
    except Exception as exc:
        if debug_log_fn:
            debug_log_fn(f"recording write failed: {exc}", min_interval=5.0, key="record_write_failed")
        release_video_writer(runtime, debug_log_fn=debug_log_fn)


def recording_thread(runtime, debug_log_fn=None):
    fps = max(float(runtime.get("record_video_fps", 12.0)), 1.0)
    frame_interval = 1.0 / fps
    next_frame_time = time.time()
    stop_event = runtime.get("recording_stop_event")
    last_frame_id = 0

    while stop_event is not None and not stop_event.is_set():
        now = time.time()
        if now < next_frame_time:
            time.sleep(min(next_frame_time - now, 0.05))
            continue

        try:
            frame, frame_id, _ = wait_for_latest_frame(
                runtime,
                after_id=last_frame_id,
                timeout=frame_interval,
                copy=False,
            )
            if stop_event.is_set():
                return
            last_frame_id = frame_id
            if frame is None:
                frame = _fallback_frame(runtime)
                if frame is None:
                    continue
            annotate_fn = runtime.get("annotate_recording_frame")
            annotated = annotate_fn(runtime, frame) if callable(annotate_fn) else bgr_frame(frame)
            writer = runtime.get("video_writer")
            if writer is None:
                return
            write_recording_frame(runtime, writer, annotated, debug_log_fn=debug_log_fn)
        except Exception as exc:
            if debug_log_fn:
                debug_log_fn(f"recording frame failed: {exc}", min_interval=5.0, key="record_frame_failed")

        next_frame_time += frame_interval
        if next_frame_time < time.time() - frame_interval:
            next_frame_time = time.time() + frame_interval


def ensure_video_writer(runtime, frame, *, filename_prefix, record_video, record_video_fps, debug_log_fn=None):
    if not record_video or cv2 is None:
        return None

    writer = runtime.get("video_writer")
    if writer is not None:
        return writer

    bgr = bgr_frame(frame)
    height, width_px = bgr.shape[:2]
    filename = f"{filename_prefix}_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
    output_path = recording_dir() / filename
    runtime["record_video_fps"] = record_video_fps

    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        command = [
            ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{width_px}x{height}",
            "-r",
            str(max(record_video_fps, 1.0)),
            "-i",
            "-",
            "-an",
            # libx264 with yuv420p refuses odd frame sizes
            "-vf",
            "pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "frag_keyframe+empty_moov+default_base_moof",
            str(output_path),
        ]
        try:
            process = subprocess.Popen(command, stdin=subprocess.PIPE)
            writer = {"kind": "ffmpeg", "process": process, "path": str(output_path)}
        except Exception as exc:
            if debug_log_fn:
                debug_log_fn(f"ffmpeg recording failed to start: {exc}", min_interval=5.0, key="record_ffmpeg_failed")

    if writer is None:
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        cv_writer = cv2.VideoWriter(str(output_path), fourcc, max(record_video_fps, 1.0), (width_px, height))
        if not cv_writer.isOpened():
            runtime["video_writer"] = None
            if debug_log_fn:
                debug_log_fn(f"video recording failed to open: {output_path}", min_interval=5.0, key="record_open_failed")
            return None
        writer = {"kind": "opencv", "writer": cv_writer, "path": str(output_path)}

    runtime["video_writer"] = writer
    runtime["video_path"] = str(output_path)
    runtime["recording_stop_event"] = threading.Event()
    runtime["recording_lock"] = threading.Lock()
    runtime["recording_thread"] = threading.Thread(
        target=recording_thread,
        args=(runtime,),
        kwargs={"debug_log_fn": debug_log_fn},
        daemon=True,
    )
    runtime["recording_thread"].start()
    if debug_log_fn:
        debug_log_fn(f"recording video to {output_path}")
    return writer


def release_video_writer(runtime=None, debug_log_fn=None):
    if not isinstance(runtime, dict):
        return
    writer = runtime.get("video_writer")
    if writer is None:
        return

    stop_event = runtime.get("recording_stop_event")
    if stop_event is not None:
        stop_event.set()
    thread = runtime.get("recording_thread")
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=2)
    killed = False
    try:
        if isinstance(writer, dict) and writer.get("kind") == "ffmpeg":
            process = writer.get("process")
            if process and process.stdin:
                try:
                    process.stdin.close()
                except Exception:
                    pass
            if process:
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        killed = True
                        process.wait(timeout=2)
        else:
            writer["writer"].release()
    except Exception:
        pass
    runtime["video_writer"] = None
    runtime["recording_thread"] = None
    runtime["recording_stop_event"] = None
    if not killed and runtime.get("video_path") and debug_log_fn:
        debug_log_fn(f"saved recording: {runtime['video_path']}")


def update_detection_fps(runtime, elapsed):
    if elapsed <= 0:
        return
    fps = 1.0 / elapsed
    previous = runtime.get("detection_fps")
    runtime["detection_fps"] = fps if previous is None else ((previous * 0.8) + (fps * 0.2))
    runtime["last_detection_ms"] = elapsed * 1000.0


def load_coreml_model(model_path, compiled_output_name="var_1445"):
    if ct is None:
        raise RuntimeError("Core ML needs an Apple Silicon Mac on macOS 12.3 or later.")
    return CoreMLModel(model_path), "image", compiled_output_name


def load_onnx_model(model_path):
    from modules.misc import ort_backend
    model = ort_backend.read_net(model_path)
    # OpenCV runs an end2end export's TopK step wrongly (boxes come out scrambled), so those
    # models are read at their raw head and decode_detections does the top-k. The head's layer
    # name is the "output" for ONNX models; None means run the whole network.
    layers = model.getLayerNames()
    head = ONNX_END2END_HEAD if any("TopK" in name for name in layers) and ONNX_END2END_HEAD in layers else None
    return model, None, head


def delete_model_path(model_path, debug_log_fn=None):
    try:
        path = Path(model_path)
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    except Exception as exc:
        if debug_log_fn:
            debug_log_fn(
                f"could not delete alternate model {model_path}: {exc}",
                min_interval=10.0,
                key=f"delete_model_{model_path}",
            )


# A model this slow keeps the processor busy, and Roblox needs it too.
SLOW_SCAN_SECONDS = 0.06
MAX_SCAN_REST = 1.0  # or the last sprinkler sighting is too old to walk by


def run_model(runtime, prefix, image):
    """Run a model. A pattern with "scan_rests" also rests that many times as long as a slow scan took."""
    def rest_after(seconds):
        times = runtime.get("scan_rests", {}).get(prefix, 0)
        return min(seconds * times, MAX_SCAN_REST) if seconds > SLOW_SCAN_SECONDS else 0

    # One run at a time. Blooms scans after each walk while its scanner thread is also running, and two threads
    # in one OpenCV model mix up its data: it sees blooms everywhere, or crashes the macro.
    with runtime.setdefault(f"{prefix}_run_lock", threading.Lock()):
        started = time.monotonic()
        expected = runtime.get(f"{prefix}_scan_seconds", 0)
        if rest_after(expected):
            # Two threads look for the sprinkler. Without this, one starts while the other's slow scan still runs.
            runtime[f"{prefix}_rest_until"] = started + expected + rest_after(expected)
        output = _run_model(runtime, prefix, image)
        ended = time.monotonic()
        runtime[f"{prefix}_scan_seconds"] = ended - started
        runtime[f"{prefix}_rest_until"] = ended + rest_after(ended - started)
    return output


def rest_left(runtime, prefix):
    """Seconds left of the rest after the last scan with this model."""
    now = time.monotonic()
    lost = runtime.get("_lost_sprinkler") if prefix == "sprinkler" else None
    if lost and now - lost["found"] < _LOST_POSITION_MAX_GAP_S:
        return 0.0  # the sightings that correct a wrong position have to follow each other closely
    return max(0.0, runtime.get(f"{prefix}_rest_until", 0.0) - now)


def _run_model(runtime, prefix, image):
    if runtime.get(f"{prefix}_model_kind") == "opencv_onnx":
        session = runtime[f"{prefix}_session"]
        session.setInput(image)
        head = runtime.get(f"{prefix}_output")
        return [session.forward(head) if head else session.forward()]

    return [
        runtime[f"{prefix}_session"].predict(
            {runtime[f"{prefix}_input"]: image}
        )[runtime[f"{prefix}_output"]]
    ]


def relative_distance(x, y, homography):
    point = np.array([[[x, y + 15]]], dtype=np.float32)
    transformed = cv2.perspectiveTransform(point, homography)
    tx, ty = transformed[0][0]
    return float(tx), float(-ty)


# The camera every AI gather sets up, from the same calibration as NORMALIZED_CAL_RATIOS
_FOCAL = 0.714                # of the picture's height
_PITCH = math.radians(33.57)
_CAMERA_BACK = 12.55          # tiles behind the player
_CAMERA_UP = 9.30


def spot_at_height(px, py, width, height, up):
    """The field position, as tiles (right, forward) from the player, of what a frame shows at a pixel, if it is up tiles
    above the field. None where the camera sees nothing at that height."""
    focal = _FOCAL * height
    right, down = (px - width / 2) / focal, (py - height / 2) / focal
    fall = math.sin(_PITCH) + down * math.cos(_PITCH)
    if fall <= 0.05:
        return None
    depth = (_CAMERA_UP - up) / fall
    return right * depth, depth * math.cos(_PITCH) - down * depth * math.sin(_PITCH) - _CAMERA_BACK


def resolve_sprinkler_model(model_dir=None, tag="ai_gather", download=True):
    model_dir = Path(model_dir or MODEL_DIR)
    sprinkler_model_kind = None
    sprinkler_candidate = model_dir / "sprinkler_detection_standard.mlmodelc"
    if coreml_available() and sprinkler_candidate.exists():
        sprinkler_model_kind = "coreml"
    else:
        sprinkler_candidate = model_dir / "sprinkler_detection_standard.onnx"
        if sprinkler_candidate.exists():
            sprinkler_model_kind = "opencv_onnx"
        elif download:
            requested = ["sprinkler_detection_standard.onnx"]
            if coreml_available():
                requested.insert(0, "sprinkler_detection_standard.mlmodelc")
            check_missing_models(tag, requested)
            return resolve_sprinkler_model(model_dir, tag, download=False)
    sprinkler_path = sprinkler_candidate if sprinkler_candidate.exists() else None
    return sprinkler_path, sprinkler_model_kind


def load_sprinkler_session(sprinkler_path, sprinkler_model_kind, debug_log_fn=None):
    if sprinkler_path is None:
        return None, None, None
    if sprinkler_model_kind == "opencv_onnx":
        session, input_name, output_name = load_onnx_model(sprinkler_path)
        delete_model_path(MODEL_DIR / "sprinkler_detection_standard.mlmodelc", debug_log_fn)
        delete_model_path(MODEL_DIR / "sprinkler.mlpackage", debug_log_fn)
        return session, input_name, output_name

    session, input_name, output_name = load_coreml_model(sprinkler_path)
    delete_model_path(MODEL_DIR / "sprinkler_detection_standard.onnx", debug_log_fn)
    delete_model_path(MODEL_DIR / "sprinkler.onnx", debug_log_fn)
    delete_model_path(MODEL_DIR / "sprinkler.mlpackage", debug_log_fn)
    return session, input_name, output_name


def sprinkler_infer_lock(runtime):
    with _RUNTIME_INIT_LOCK:
        if runtime.get("sprinkler_infer_lock") is None:
            runtime["sprinkler_infer_lock"] = threading.Lock()
        return runtime["sprinkler_infer_lock"]


def _infer_sprinkler_coalesced(runtime, frame):
    model_kind = runtime.get("sprinkler_model_kind")
    session = runtime["sprinkler_session"]
    # Both mailbox readers use copy=False. Share only overlapping reads of the same
    # frame, without comparing whole arrays or carrying results into the next scan.
    key = (id(session), model_kind, id(frame))
    with _RUNTIME_INIT_LOCK:
        inflight = runtime.setdefault("sprinkler_inflight", {})
        result = inflight.get(key)
        owner = result is None
        if owner:
            result = inflight[key] = Future()
    if not owner:
        return result.result()

    try:
        if model_kind == "opencv_onnx":
            image = preprocess_onnx_image(frame, SPRINKLER_INPUT_WIDTH, SPRINKLER_INPUT_HEIGHT)
        else:
            image = preprocess_coreml_image(frame, SPRINKLER_INPUT_WIDTH, SPRINKLER_INPUT_HEIGHT)
        with sprinkler_infer_lock(runtime):
            output = run_model(runtime, "sprinkler", image)
        result.set_result(output)
        return output
    except BaseException as exc:
        result.set_exception(exc)
        raise
    finally:
        with _RUNTIME_INIT_LOCK:
            del inflight[key]


def _position_is_lost(runtime, x, y):
    """Whether a sprinkler seen at (x, y), outside the field by the tracked position, is there because that position
    is wrong. Walks that didn't move the player (a pop-up was open, a wall was in the way) shift everything that is seen
    by the same amount, so the sprinkler stays on one wrong spot. find_sprinkler forgets the spot once it finds a
    sprinkler inside the field."""
    now = time.monotonic()
    spot = runtime.get("outside_sprinkler")
    if not spot or math.hypot(x - spot["x"], y - spot["y"]) > LOST_SPOT_RADIUS:
        spot = {"since": now, "looks": 0}
    runtime["outside_sprinkler"] = spot = {**spot, "x": x, "y": y, "looks": spot["looks"] + 1}
    return spot["looks"] >= LOST_LOOKS and now - spot["since"] >= LOST_SECONDS


class _WalkHistory:
    """The walked path as (time, x, y) points, to look up where a frame was taken."""

    def __init__(self):
        self.lock = threading.RLock()
        self.knots = []
        self.cum_x = 0.0
        self.cum_y = 0.0
        # The part of the path that current_x and current_y already include
        self.counted_x = 0.0
        self.counted_y = 0.0
        self.segment = None
        self.last_anchor_frame = 0.0

    def begin_segment(self, dx, dy):
        with self.lock:
            self.segment = (self.cum_x, self.cum_y, float(dx), float(dy))
            self.progress(0.0)

    def progress(self, fraction):
        """Record how much of the segment is walked. The keyboard calls this on every tick, so a
        position looked up mid-walk is the same one the finished walk gives for that time."""
        now = time.monotonic()  # before any wait for the lock, which is not walking
        with self.lock:
            x, y, dx, dy = self.segment
            fraction = min(fraction, 1.0)  # the last tick can run past the end
            self.cum_x = x + (dx * fraction)
            self.cum_y = y + (dy * fraction)
            self.knots.append((now, self.cum_x, self.cum_y))
            while len(self.knots) > 2 and self.knots[1][0] < now - _WALK_HISTORY_MAX_AGE_S:
                self.knots.pop(0)

    def cancel_walk(self):
        with self.lock:
            self.cum_x = self.counted_x
            self.cum_y = self.counted_y
            self.knots.clear()

    def sample(self, when):
        with self.lock:
            if not self.knots:
                return self.cum_x, self.cum_y
            idx = bisect.bisect_left(self.knots, (float(when),))
            if idx == 0:
                return self.knots[0][1:]
            if idx == len(self.knots):
                return self.knots[-1][1:]
            t0, x0, y0 = self.knots[idx - 1]
            t1, x1, y1 = self.knots[idx]
            frac = (when - t0) / (t1 - t0)
            return x0 + ((x1 - x0) * frac), y0 + ((y1 - y0) * frac)


def enable_pose_tracking(runtime):
    """Enable timestamped mid-walk pose tracking on a gather runtime."""
    with _RUNTIME_INIT_LOCK:
        if runtime.get("_walk_history") is None:
            runtime["_walk_history"] = _WalkHistory()
        runtime["pose_tracking_enabled"] = True


def pose_at(runtime, frame_time=None):
    """Return the estimated (x, y) position when a frame captured at frame_time was rendered."""
    history = runtime.get("_walk_history")
    if history is None or not frame_time:
        return float(runtime.get("current_x", 0.0)), float(runtime.get("current_y", 0.0))
    with history.lock:
        hx, hy = history.sample(float(frame_time) - FRAME_POSE_LAG_S)
        return (
            float(runtime.get("current_x", 0.0)) + hx - history.counted_x,
            float(runtime.get("current_y", 0.0)) + hy - history.counted_y,
        )


def walk_displacement_since(runtime, frame_time):
    """Return the (dx, dy) displacement walked between frame_time and now."""
    history = runtime.get("_walk_history")
    if history is None or not frame_time:
        return 0.0, 0.0
    with history.lock:
        then_x, then_y = history.sample(float(frame_time) - FRAME_POSE_LAG_S)
        now_x, now_y = history.sample(time.monotonic())
        return now_x - then_x, now_y - then_y


def _segment_delta(tx, ty, segment_type, distance):
    if segment_type == "diagonal":
        component = min(abs(tx), abs(ty))
        return (
            math.copysign(component, tx) if component else 0.0,
            math.copysign(component, ty) if component else 0.0,
        )
    if abs(ty) >= abs(tx):
        return 0.0, math.copysign(distance, ty)
    return math.copysign(distance, tx), 0.0


def shift_target_dict(target, dx, dy):
    if not isinstance(target, dict):
        return target
    fx = target.get("future_x")
    fy = target.get("future_y")
    if (
        isinstance(fx, bool) or isinstance(fy, bool)
        or not isinstance(fx, (int, float)) or not isinstance(fy, (int, float))
    ):
        return target
    fx_f = float(fx)
    fy_f = float(fy)
    if not (math.isfinite(fx_f) and math.isfinite(fy_f)):
        return target
    updated = dict(target)
    updated["future_x"] = fx_f + dx
    updated["future_y"] = fy_f + dy
    return updated


def _confirm_lost_position(runtime, seen_x, seen_y, when, tracked_outside):
    """True once repeated sightings show that the tracked position is wrong, not that the sprinkler
    belongs to another field. seen_x and seen_y are where the tracked position puts the sprinkler."""
    with _RUNTIME_INIT_LOCK:
        seen = runtime.get("_lost_sprinkler")
        if seen is not None:
            gap = when - seen["last"]
            if gap < 0:
                return False
            if gap > _LOST_POSITION_MAX_GAP_S or math.hypot(seen_x - seen["x"], seen_y - seen["y"]) > _LOST_POSITION_SPOT_RADIUS:
                seen = None
        if seen is None:
            # Only asked at the first sighting: the gather walks back towards the field straight away.
            if tracked_outside:
                runtime["_lost_sprinkler"] = {"x": seen_x, "y": seen_y, "first": when, "last": when, "count": 1,
                                              "found": time.monotonic()}  # a slow scan ends long after its frame
            else:
                runtime.pop("_lost_sprinkler", None)
            return False
        if when > seen["last"]:
            seen.update(last=when, count=seen["count"] + 1, found=time.monotonic())
        return seen["count"] >= LOST_POSITION_MIN_SIGHTINGS and when - seen["first"] >= LOST_POSITION_CONFIRM_S


def find_sprinkler(
    runtime,
    frame=None,
    *,
    confidence_threshold,
    max_distance,
    target_label=None,
    soft_confidence_threshold=None,
    soft_radius=2.5,
    frame_time=None,
    return_frame_time=False,
    recover_outside=False,
):
    """Find the sprinkler. Bees and effects covering it lower the model's confidence, so
    with a soft threshold a weaker detection still counts when it sits within soft_radius
    tiles of where the dead-reckoned position says the sprinkler should be. A sprinkler outside the field is
    ignored until _confirm_lost_position says that the position is wrong. A pattern that only looks now and then sets
    recover_outside to go by _position_is_lost instead."""
    if runtime.get("sprinkler_session") is None:
        runtime["last_sprinkler_status"] = "model_missing"
        return (None, 0.0) if return_frame_time else None

    if frame is None:
        from modules.misc import ort_backend
        ort_backend.wait_turn(runtime["sprinkler_session"])
        frame, _, frame_time = get_latest_frame(runtime, copy=False)
        if frame is None:
            frame = _fallback_frame(runtime)
            if frame is None:
                return (None, 0.0) if return_frame_time else None
            frame_time = time.monotonic()
    used_frame_time = float(frame_time) if frame_time else 0.0
    history = runtime.get("_walk_history")
    output = _infer_sprinkler_coalesced(runtime, frame)
    # Inference can outlive the scanner's bounded join at the end of a gather.
    if history is not runtime.get("_walk_history") or capture_stalled(runtime):
        return (None, 0.0) if return_frame_time else None
    at_x, at_y = pose_at(runtime, used_frame_time)
    decode_threshold = confidence_threshold
    if soft_confidence_threshold is not None:
        decode_threshold = min(confidence_threshold, soft_confidence_threshold)
    detections = decode_detections(runtime, "sprinkler", output, decode_threshold)

    scale_x = runtime["capture"]["width"] / float(SPRINKLER_INPUT_WIDTH)
    scale_y = runtime["capture"]["height"] / float(SPRINKLER_INPUT_HEIGHT)

    field_bounds = runtime.get("field_dimensions")
    if isinstance(field_bounds, (list, tuple)) and len(field_bounds) >= 2:
        forward = coerce_float(field_bounds[0], 0.0)
        right = coerce_float(field_bounds[1], 0.0)
        if forward > 0 and right > 0:
            field_bounds = (forward * 18.0 / 4000.0, right * 18.0 / 4000.0)
        else:
            field_bounds = None
    else:
        field_bounds = None

    # Offset of the field centre from where the pattern started, (right, up) tiles.
    # Missing or malformed means the start was not placed (for example skip_travel),
    # so the bounds check is skipped rather than anchored to the wrong point.
    field_center = runtime.get("field_center")
    if isinstance(field_center, (list, tuple)) and len(field_center) >= 2:
        center_x = coerce_float(field_center[0], float("nan"))
        center_y = coerce_float(field_center[1], float("nan"))
        field_center = (center_x, center_y) if math.isfinite(center_x) and math.isfinite(center_y) else None
    else:
        field_center = None

    best = None
    best_distance = float("inf")
    best_any = None
    best_any_distance = float("inf")
    outside = []
    status = "no_detection"
    for box, class_id, confidence in detections:
        label = LABELS_SPRINKLER.get(class_id)

        x1, y1, x2, y2 = box
        center_x = ((x1 + x2) / 2.0) * scale_x
        center_y = ((y1 + y2) / 2.0) * scale_y
        tx, ty = relative_distance(center_x, center_y, runtime["homography"])
        distance = math.hypot(tx, ty)
        scaled_box = (x1 * scale_x, y1 * scale_y, x2 * scale_x, y2 * scale_y)

        if distance > max_distance:
            continue

        if field_bounds is not None and field_center is not None:
            half_forward, half_right = field_bounds
            if (
                abs(at_x + tx - field_center[0]) > half_right + FIELD_BOUND_MARGIN
                or abs(at_y + ty - field_center[1]) > half_forward + FIELD_BOUND_MARGIN
            ):
                if confidence >= confidence_threshold and (not target_label or label == target_label):
                    outside.append((tx, ty, distance, label, confidence, scaled_box))
                continue

        if confidence < confidence_threshold:
            spot_x, spot_y = nearest_sprinkler_spot(runtime, tx, ty, frame_time=frame_time)
            seen_x = at_x + tx
            seen_y = at_y + ty
            if math.hypot(seen_x - spot_x, seen_y - spot_y) > soft_radius:
                continue

        if distance < best_any_distance:
            best_any_distance = distance
            best_any = (tx, ty, distance, label, confidence, scaled_box)

        if target_label and label != target_label:
            status = f"label_mismatch:{label or 'unknown'}"
            continue

        if distance < best_distance:
            best_distance = distance
            best = (tx, ty, distance, label, confidence, scaled_box)

    if best:
        runtime["outside_sprinkler"] = None
    if best_any is not None:
        runtime.pop("_lost_sprinkler", None)
    if recover_outside:
        nearest = min(outside, key=lambda item: item[2]) if outside and not best else None
        if nearest and _position_is_lost(runtime, at_x + nearest[0], at_y + nearest[1]):
            best = nearest
    # Without pose tracking, a frame taken mid-walk cannot be placed.
    elif best_any is None and outside and (history is not None or not runtime.get("movement_active")):
        spots = runtime.get("sprinkler_spots") or [(0.0, 0.0)]
        # With one sprinkler placed, two in view means at least one is not ours.
        if len(outside) == 1 or len(spots) > 1:
            tx, ty, distance = min(outside, key=lambda item: item[2])[:3]
            spot_x, spot_y = nearest_sprinkler_spot(runtime, tx, ty, frame_time=frame_time)
            half_forward, half_right = field_bounds
            center_x, center_y = field_center
            # Believing it must put the player back where a gather can walk.
            if (
                abs(spot_x - tx - center_x) <= half_right + FIELD_BOUND_MARGIN
                and abs(spot_y - ty - center_y) <= half_forward + FIELD_BOUND_MARGIN
                and _confirm_lost_position(
                    runtime, at_x + tx, at_y + ty, used_frame_time or time.monotonic(),
                    abs(at_x - center_x) > half_right + LOST_POSITION_MARGIN
                    or abs(at_y - center_y) > half_forward + LOST_POSITION_MARGIN,
                )
            ):
                best = min(outside, key=lambda item: item[2])
                status = "target_match"

    overlay_detection = best or best_any
    if overlay_detection:
        tx, ty, distance, label, confidence, scaled_box = overlay_detection
        runtime["last_sprinkler_detection"] = {
            "tx": tx,
            "ty": ty,
            "distance": distance,
            "label": label,
            "confidence": confidence,
            "box": scaled_box,
            "target_match": bool(best),
            "time": time.time(),
        }
        status = "target_match" if best else status
    else:
        runtime["last_sprinkler_detection"] = {}
    runtime["last_sprinkler_status"] = status
    return (best, used_frame_time) if return_frame_time else best




def sprinkler_spots(value):
    """The pattern_sprinkler_spots setting as (right, up) tile offsets from where the pattern
    started. Sprinklers that place more than one spread them across the field; one sprinkler
    sits where the pattern starts."""
    try:
        spots = [(float(x), float(y)) for x, y in value]
    except (TypeError, ValueError):
        spots = []
    return spots or [(0.0, 0.0)]


def nearest_sprinkler_spot(runtime, tx, ty, frame_time=None):
    """The placed sprinkler closest to where a sprinkler seen at (tx, ty) would be,
    judged from the tracked position. Anchoring to it keeps the position measured from
    where the pattern started, whichever sprinkler is on screen."""
    at_x, at_y = pose_at(runtime, frame_time)
    seen_x = at_x + tx
    seen_y = at_y + ty
    spots = runtime.get("sprinkler_spots") or [(0.0, 0.0)]
    return min(spots, key=lambda spot: math.hypot(seen_x - spot[0], seen_y - spot[1]))


def field_safe_radius(field_dimensions, fallback=None):
    """Convert the narrow field axis to a conservative center-to-edge tile radius."""
    try:
        narrow_axis = min(float(value) for value in field_dimensions if float(value) > 0)
    except (TypeError, ValueError):
        return fallback

    # Field dimensions are reference-speed milliseconds. At 18 studs/second
    # and roughly four studs per flower tile, 800 ms is about 3.6 tiles. Keep
    # twenty percent in reserve for imperfect movement and field geometry.
    return round(narrow_axis * 18.0 / 4000.0 * 0.8, 3)


def sprinkler_anchor_should_run(
    runtime,
    *,
    field_drift_compensation,
    use_sprinkler_model,
    anchor_refresh_interval,
    force=False,
):
    """Throttle only position anchoring — detection can still run every scan."""
    if not (field_drift_compensation and use_sprinkler_model):
        return False
    if runtime.get("sprinkler_session") is None:
        return False
    if runtime.get("movement_active") and not force and not runtime.get("pose_tracking_enabled"):
        return False
    if not force and time.time() - runtime.get("last_anchor_time", 0.0) < anchor_refresh_interval:
        return False
    return True


def _shift_position(runtime, dx, dy):
    """Move the tracked position and every pending target. Call with the scan and history locks held."""
    if not (dx or dy):
        return
    runtime["current_x"] = float(runtime.get("current_x", 0.0)) + dx
    runtime["current_y"] = float(runtime.get("current_y", 0.0)) + dy
    sx, sy = runtime.get("_anchor_shift", (0.0, 0.0))
    runtime["_anchor_shift"] = (sx + dx, sy + dy)
    if isinstance(runtime.get("latest_target"), dict):
        runtime["latest_target"] = shift_target_dict(runtime["latest_target"], dx, dy)
    if isinstance(runtime.get("locked_target"), dict):
        runtime["locked_target"] = shift_target_dict(runtime["locked_target"], dx, dy)
    lineup = runtime.get("latest_targets")
    if isinstance(lineup, list):
        runtime["latest_targets"] = [shift_target_dict(item, dx, dy) for item in lineup]


def apply_sprinkler_anchor_result(
    runtime, result, *, max_passive_distance, debug_log_fn=None, frame_time=None, history=None
):
    """Correct the tracked position from a sprinkler result. history is the walk history from when the scan
    began, so a result that outlived its gather is dropped."""
    runtime["last_anchor_time"] = time.time()
    if not result:
        return False

    tx, ty, distance, label, confidence = result[:5]
    if distance > max_passive_distance:
        return False

    old_x = runtime.get("current_x", 0.0)
    old_y = runtime.get("current_y", 0.0)
    history = history or runtime.get("_walk_history")
    if history is not None and frame_time:
        with scan_lock_for(runtime):
            with history.lock:
                # The passive scanner and forced retry can finish out of capture order.
                if history is not runtime.get("_walk_history") or frame_time < history.last_anchor_frame:
                    return False
                history.last_anchor_frame = frame_time
                at_x, at_y = pose_at(runtime, frame_time)
                spot_x, spot_y = nearest_sprinkler_spot(runtime, tx, ty, frame_time=frame_time)
                _shift_position(runtime, (spot_x - tx) - at_x, (spot_y - ty) - at_y)
    else:
        with scan_lock_for(runtime):
            spot_x, spot_y = nearest_sprinkler_spot(runtime, tx, ty)
            runtime["current_x"] = spot_x - tx
            runtime["current_y"] = spot_y - ty
    # Sightings collected against the old position say nothing about the new one.
    runtime.pop("_lost_sprinkler", None)
    runtime["last_anchor"] = {
        "x": runtime["current_x"],
        "y": runtime["current_y"],
        "sprinkler_tx": tx,
        "sprinkler_ty": ty,
        "distance": distance,
        "label": label,
        "confidence": confidence,
        "time": time.time(),
    }
    if debug_log_fn:
        debug_log_fn(
            f"anchor refreshed from sprinkler label={label} confidence={confidence:.2f} "
            f"pos=({old_x:.2f},{old_y:.2f})->({runtime['current_x']:.2f},{runtime['current_y']:.2f})",
            min_interval=1.0,
            key="anchor_refresh",
        )
    return True


def maybe_apply_sprinkler_anchor(
    runtime,
    result,
    *,
    field_drift_compensation,
    use_sprinkler_model,
    anchor_refresh_interval,
    max_passive_distance,
    force=False,
    debug_log_fn=None,
    frame_time=None,
    history=None,
    # the shared anchor dict also carries these detection settings, which
    # refresh_sprinkler_anchor uses; a result that is already found does not.
    confidence_threshold=None,
    soft_confidence_threshold=None,
    max_distance=None,
    target_label=None,
):
    if not sprinkler_anchor_should_run(
        runtime,
        field_drift_compensation=field_drift_compensation,
        use_sprinkler_model=use_sprinkler_model,
        anchor_refresh_interval=anchor_refresh_interval,
        force=force,
    ):
        return False
    return apply_sprinkler_anchor_result(
        runtime,
        result,
        max_passive_distance=max_passive_distance,
        debug_log_fn=debug_log_fn,
        frame_time=frame_time,
        history=history,
    )


def refresh_sprinkler_anchor(
    runtime,
    *,
    field_drift_compensation,
    use_sprinkler_model,
    anchor_refresh_interval,
    max_passive_distance,
    confidence_threshold,
    max_distance,
    target_label=None,
    soft_confidence_threshold=None,
    force=False,
    debug_log_fn=None,
):
    if not sprinkler_anchor_should_run(
        runtime,
        field_drift_compensation=field_drift_compensation,
        use_sprinkler_model=use_sprinkler_model,
        anchor_refresh_interval=anchor_refresh_interval,
        force=force,
    ):
        return False
    history = runtime.get("_walk_history")
    result, used_frame_time = find_sprinkler(
        runtime,
        confidence_threshold=confidence_threshold,
        max_distance=max_distance,
        target_label=target_label,
        soft_confidence_threshold=soft_confidence_threshold,
        return_frame_time=True,
    )
    return apply_sprinkler_anchor_result(
        runtime,
        result,
        max_passive_distance=max_passive_distance,
        debug_log_fn=debug_log_fn,
        frame_time=used_frame_time,
        history=history,
    )


def movement_keys(tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey):
    fb_key = tcfbkey if ty >= 0 else afcfbkey
    lr_key = afclrkey if tx >= 0 else tclrkey
    return fb_key, lr_key


def movement_segments(tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey):
    diagonal_component = min(abs(tx), abs(ty))
    diagonal_distance = math.sqrt(2) * diagonal_component
    axial_distance = abs(abs(tx) - abs(ty))
    fb_key, lr_key = movement_keys(tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey)

    segments = []
    if diagonal_distance >= 0.01:
        segments.append(("diagonal", [fb_key, lr_key], diagonal_distance))

    if axial_distance >= 0.01:
        if abs(ty) >= abs(tx):
            segments.append(("axial", [fb_key], axial_distance))
        else:
            segments.append(("axial", [lr_key], axial_distance))

    return segments


def tile_walk(keyboard, key, tiles, *, report_completion=False, **wait_options):
    if tiles <= 0:
        return False

    try:
        keyboard.keyDown(key, False)
        finished = keyboard.tileWait(tiles, **wait_options)
    finally:
        keyboard.keyUp(key, False)
    return finished if report_completion else True


def tile_multi_walk(keyboard, keys, tiles, *, report_completion=False, **wait_options):
    if tiles <= 0:
        return False

    try:
        for key in keys:
            keyboard.keyDown(key, False)
        finished = keyboard.tileWait(tiles, **wait_options)
    finally:
        for key in reversed(keys):
            try:
                keyboard.keyUp(key, False)
            except Exception:
                pass
    return finished if report_completion else True


def interruptible_tile_walk(keyboard, keys, tiles, should_stop=None):
    """Hold movement keys until the distance is covered, Stop is requested or should_stop() returns True.

    Returns (tiles_walked, interrupted).
    """
    if is_stopped() or (should_stop is not None and should_stop()):
        return 0.0, True

    # One timed walk: a wait per small chunk would add its head start and sleep error every time.
    try:
        for key in keys:
            keyboard.keyDown(key, False)
        finished = keyboard.tileWait(tiles, until=should_stop)
    finally:
        for key in reversed(keys):
            keyboard.keyUp(key, False)
    # tileWait takes off a 1/8 stud head start, which isn't progress when the move never started.
    if not finished and keyboard.walkLeft >= tiles * 4 - 1 / 8:
        return 0.0, True
    # Stop can arrive on the final sleep or while releasing the keys.
    return tiles - keyboard.walkLeft / 4, not finished or is_stopped()


def interruptible_movement(
    keyboard,
    tx,
    ty,
    tcfbkey,
    afcfbkey,
    tclrkey,
    afclrkey,
    should_stop=None,
    chunk_tiles=None,  # no longer used; customised copies of the pattern still pass it
):
    """Walk a relative (tx, ty) move that should_stop() can end early.

    Returns (moved_x, moved_y, interrupted).
    """
    magnitude = math.hypot(tx, ty)
    if magnitude <= 0.001:
        return 0.0, 0.0, False

    moved_x = 0.0
    moved_y = 0.0
    for segment_type, keys, distance in movement_segments(tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey):
        seg_tx, seg_ty = _segment_delta(tx, ty, segment_type, distance)
        walked, interrupted = interruptible_tile_walk(
            keyboard,
            keys,
            distance,
            should_stop=should_stop,
        )
        frac = walked / distance
        moved_x += seg_tx * frac
        moved_y += seg_ty * frac
        if interrupted:
            return moved_x, moved_y, True

    return moved_x, moved_y, False


def same_token_candidate(a, b, switch_distance):
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    if a.get("name") != b.get("name"):
        return False
    ax = a.get("future_x")
    ay = a.get("future_y")
    bx = b.get("future_x")
    by = b.get("future_y")
    if ax is None or ay is None or bx is None or by is None:
        return False
    return math.hypot(float(ax) - float(bx), float(ay) - float(by)) <= switch_distance


def latest_target(runtime):
    with scan_lock_for(runtime):
        target = runtime.get("latest_target")
    return dict(target) if isinstance(target, dict) else target


def locked_target(runtime):
    lock = runtime.get("locked_target")
    return dict(lock) if isinstance(lock, dict) else None


def set_locked_target(runtime, target):
    if isinstance(target, dict):
        target = dict(target)
    with scan_lock_for(runtime):
        runtime["locked_target"] = target


def clear_locked_target(runtime):
    set_locked_target(runtime, None)


def lock_target(runtime, target):
    """Keep walking to a target from now on. Returns it, or None without one."""
    if not target:
        return None
    target["locked_at"] = target["last_seen"] = time.time()
    set_locked_target(runtime, target)
    return target


def distance_left(runtime, target):
    """How far the player still is from a target, as (tx, ty)."""
    return float(target["future_x"]) - runtime["current_x"], float(target["future_y"]) - runtime["current_y"]


def follow_target(runtime, latest, reached_distance, next_target, outranks=None):
    """The target to walk to: the locked one until it is reached, gone or clearly beaten by the latest one.

    next_target(locked, reached) picks what comes after the locked target. outranks(latest, locked) can switch early."""
    locked = locked_target(runtime)
    if not locked:
        return lock_target(runtime, latest)

    if math.hypot(*distance_left(runtime, locked)) <= reached_distance:
        clear_locked_target(runtime)
        return lock_target(runtime, next_target(locked, True))

    now = time.time()
    last_seen = float(locked.get("last_seen", locked.get("locked_at", now)))
    if latest and same_token_candidate(locked, latest, TARGET_LOCK_SWITCH_DISTANCE):
        locked.update(latest)
        locked["last_seen"] = now
        set_locked_target(runtime, locked)
        return locked
    if latest and outranks and outranks(latest, locked):
        return lock_target(runtime, latest)
    if now - last_seen <= TARGET_LOCK_LOST_TIMEOUT:
        return locked
    if latest and latest.get("score", 0.0) >= locked.get("score", 0.0) * TARGET_LOCK_SWITCH_SCORE_MULTIPLIER:
        return lock_target(runtime, latest)
    clear_locked_target(runtime)
    return lock_target(runtime, next_target(locked, False))


def scanner_loop(runtime, scan_fn, interval, debug_log_fn=None, on_error=None):
    stop_event = runtime.get("scanner_stop_event")
    while stop_event is not None and not stop_event.is_set():
        scan_started = time.time()
        try:
            if not runtime.get("ready"):
                return
            scan_fn(runtime)
        except Exception as exc:
            runtime["ready"] = False
            runtime["error"] = str(exc)
            if on_error:
                on_error(exc)
            if debug_log_fn:
                debug_log_fn(f"scanner error: {exc}", min_interval=1.0, key="scanner_error")
            return
        remaining = interval - (time.time() - scan_started)
        time.sleep(max(remaining, 0.01))
        rest = rest_left(runtime, "bloom")
        if rest:
            stop_event.wait(rest)


def ensure_scanner_thread(runtime, scan_fn, interval, debug_log_fn=None, on_error=None):
    _ensure_thread(runtime, "scanner", scanner_loop, (runtime, scan_fn, interval), {"on_error": on_error},
                   "continuous token scanner started", debug_log_fn)


def stop_scanner_thread(runtime=None):
    _stop_thread(runtime, "scanner")


def sprinkler_scanner_loop(
    runtime,
    interval,
    find_kwargs,
    anchor_kwargs,
    debug_log_fn=None,
    apply_fn=None,
):
    """Independent sprinkler loop reading frames from the capture mailbox."""
    from modules.misc import ort_backend
    stop_event = runtime.get("sprinkler_scanner_stop_event")
    while stop_event is not None and not stop_event.is_set():
        scan_started = time.time()
        try:
            if not runtime.get("ready"):
                return
            # A scan the anchor would throw away still costs CPU the token scanner needs, which doubles its time on slow Macs.
            # While the boxes are shown, a quick model scans anyway, so the sprinkler's box keeps up with the others.
            keep_up = runtime.get("boxes_shown") and runtime.get("sprinkler_scan_seconds", math.inf) <= SLOW_SCAN_SECONDS
            if apply_fn is None and not keep_up and not sprinkler_anchor_should_run(
                runtime,
                field_drift_compensation=anchor_kwargs["field_drift_compensation"],
                use_sprinkler_model=anchor_kwargs["use_sprinkler_model"],
                anchor_refresh_interval=anchor_kwargs["anchor_refresh_interval"],
            ):
                time.sleep(max(interval, 0.05))
                continue

            # The pattern also scans for the sprinkler itself, so look again after waiting.
            rest = rest_left(runtime, "sprinkler")
            if rest:
                stop_event.wait(rest)
                continue

            ort_backend.wait_turn(runtime["sprinkler_session"])
            after_id = int(runtime.get("sprinkler_last_frame_id", 0))
            frame, frame_id, frame_time = wait_for_latest_frame(
                runtime,
                after_id=after_id,
                timeout=max(interval, 0.02),
                copy=False,
            )
            if frame is None:
                time.sleep(0.01)
                continue
            runtime["sprinkler_last_frame_id"] = frame_id

            history = runtime.get("_walk_history")
            result = find_sprinkler(runtime, frame=frame, frame_time=frame_time, **find_kwargs)
            if stop_event.is_set():
                return
            if apply_fn is not None:
                apply_fn(runtime, result)
            else:
                maybe_apply_sprinkler_anchor(runtime, result, frame_time=frame_time, history=history, **anchor_kwargs)
        except Exception as exc:
            if debug_log_fn:
                debug_log_fn(f"sprinkler scanner error: {exc}", min_interval=1.0, key="sprinkler_scanner_error")
            time.sleep(max(interval, 0.05))
            continue

        remaining = interval - (time.time() - scan_started)
        time.sleep(max(remaining, 0.0))


def ensure_sprinkler_scanner_thread(
    runtime,
    interval,
    find_kwargs,
    anchor_kwargs,
    debug_log_fn=None,
    apply_fn=None,
):
    if runtime.get("sprinkler_session") is None:
        return
    _ensure_thread(runtime, "sprinkler_scanner", sprinkler_scanner_loop, (runtime, interval, find_kwargs, anchor_kwargs),
                   {"apply_fn": apply_fn}, "continuous sprinkler scanner started", debug_log_fn)


def stop_sprinkler_scanner_thread(runtime=None):
    _stop_thread(runtime, "sprinkler_scanner")


def stop_all_scanner_threads(runtime=None):
    stop_scanner_thread(runtime)
    stop_sprinkler_scanner_thread(runtime)
    recording_stop = runtime.get("recording_stop_event") if isinstance(runtime, dict) else None
    if recording_stop is not None:
        recording_stop.set()
    stop_capture_thread(runtime)


def require_vision_deps():
    return cv2, np


def require_coreml_or_raise():
    if ct is None:
        raise RuntimeError("CoreML AI gathering needs an Apple Silicon Mac on macOS 12.3 or later.")
    return ct


# --- Helpers shared by the AI gather patterns ---


def common_pattern_settings(
    pattern_globals,
    sprinkler_confidence_threshold,
    max_sprinkler_distance,
    debug_mode,
    record_video,
    record_video_fps,
):
    """Read the settings both patterns share from their `pattern_*` globals.

    The arguments are the pattern's built-in defaults. Returns, in order:
    sprinkler confidence, max sprinkler distance, target sprinkler label,
    field drift compensation, field dimensions, sprinkler-model drift compensation,
    capture backend, debug mode, record video, record video fps.
    """
    get = pattern_globals.get
    return (
        coerce_float(get("pattern_sprinkler_confidence_threshold"), sprinkler_confidence_threshold),
        coerce_float(get("pattern_max_sprinkler_distance"), max_sprinkler_distance),
        coerce_text(get("pattern_target_sprinkler_label"), "") or None,
        coerce_bool(get("pattern_field_drift_compensation"), False),
        get("pattern_field_dimensions"),
        coerce_bool(get("pattern_use_sprinkler_model_for_drift_compensation"), False),
        coerce_text(get("pattern_capture_backend"), "auto").lower(),
        coerce_bool(get("pattern_debug_mode"), debug_mode),
        coerce_bool(get("pattern_record_video"), record_video),
        coerce_float(get("pattern_record_video_fps"), record_video_fps),
    )


def parse_size_and_width(size, sizeword, width):
    """Turn the field's size/width pattern variables into a float size and int width."""
    try:
        size = float(size)
    except Exception:
        if sizeword.lower() == "xs":
            size = 0.25
        elif sizeword.lower() == "s":
            size = 0.5
        elif sizeword.lower() == "l":
            size = 1.5
        elif sizeword.lower() == "xl":
            size = 2
        else:
            size = 1

    try:
        width = int(width)
    except Exception:
        width = 1
    return size, width


def shutdown_runtime(runtime, debug_log_fn):
    workers = (runtime.get("scanner_thread"), runtime.get("sprinkler_scanner_thread"), runtime.get("capture_thread"))
    stop_all_scanner_threads(runtime)
    stop_live_overlay()
    # Either scanner can anchor, and a late capture can feed an old frame to a new scan.
    if any(worker is not None and worker.is_alive() for worker in workers):
        runtime["_retired"] = True
    elif runtime.get("frame_cond") is not None and runtime.get("latest_frame") is not None:
        with runtime["frame_cond"]:
            runtime["latest_frame"] = None
            runtime["latest_frame_time"] = 0.0
    runtime["gather_end_offset"] = (
        coerce_float(runtime.get("current_x", 0.0), 0.0),
        coerce_float(runtime.get("current_y", 0.0), 0.0),
    )
    # The next gather starts back at the field's start spot, so its tracked position starts at zero.
    runtime["current_x"] = runtime["current_y"] = 0.0
    # Drop per-gather tracking so the next gather cannot act on a target, scan time or mode from this one.
    # Held under the scan lock so a scanner still publishing cannot write between these values; scans that
    # outlive the stop are dropped by scan_stopped() at their publish.
    with scan_lock_for(runtime):
        runtime.update({
            "latest_target": None,
            "latest_targets": [],
            "locked_target": None,
            "latest_scan_time": 0.0,
            "latest_detections": [],
            "latest_bloom_candidates": [],
            "movement_requires_fresh_scan": False,
            "bloom_mode": "patrol",
            "active_bloom": None,
            "petal_orbit_center": None,
            "petal_orbit_deadline": 0.0,
            "petal_orbit_index": None,
            "movement_count": 0,
            "tiles_walked": 0.0,
            "last_anchor_time": 0.0,
            "last_move_end": 0.0,
            "movement_active": False,
            "idle_patrol_active": False,
            "last_token_time": time.time(),
            "last_no_target_sweep_time": time.time(),
            "sweep_index": 0,
            "last_idle_return_time": time.time(),
            "idle_square_index": 0,
            "last_sprinkler_detection": {},
            "outside_sprinkler": None,
            "last_rejected_tokens": [],
            "_walk_history": None,
            "_lost_sprinkler": None,
            "_anchor_shift": (0.0, 0.0),
            "pose_tracking_enabled": False,
            "token_frame_time": 0.0,
        })
    release_video_writer(runtime, debug_log_fn=debug_log_fn)


def start_runtime(runtime, initialise_fn, debug_log_fn, ready_message_fn):
    """Fill `runtime` from initialise_fn; on failure leave it not ready with the error text."""
    # A closed mss session cannot be reused, so it is only released when the runtime is rebuilt.
    session = (runtime.get("capture") or {}).get("session")
    if session is not None:
        try:
            session.close()
        except Exception:
            pass
    try:
        runtime.clear()
        runtime.update(initialise_fn())
        runtime["ready"] = True
        runtime["error"] = ""
        debug_log_fn(ready_message_fn())
    except Exception as exc:
        runtime["ready"] = False
        runtime["error"] = str(exc)
        debug_log_fn(f"initialisation failed: {exc}")


def start_scanners(runtime, scan_fn, scan_interval, sprinkler_kwargs, anchor_kwargs, debug_log_fn, sprinkler_apply_fn=None):
    """Start the capture, token and sprinkler threads, running one scan first if none has happened.
    Without anchor_kwargs the pattern corrects its position itself, and there is no sprinkler thread."""
    ensure_capture_thread(runtime, interval=0.04, debug_log_fn=debug_log_fn)
    wait_for_capture_ready(runtime, timeout=1.0)
    # The previous gather left its stop event set; the first scan must not read that as a stop.
    stop_event = runtime.get("scanner_stop_event")
    if stop_event is None or stop_event.is_set():
        runtime["scanner_stop_event"] = threading.Event()
    # Blooms deliberately resets latest_scan_time to force a synchronous post-walk scan.
    scanner = runtime.get("scanner_thread") if runtime.get("pose_tracking_enabled") else None
    if not runtime.get("latest_scan_time") and (scanner is None or not scanner.is_alive()):
        scan_fn(runtime)
    ensure_scanner_thread(
        runtime,
        scan_fn,
        scan_interval,
        debug_log_fn=debug_log_fn,
        on_error=lambda _exc: release_video_writer(runtime, debug_log_fn=debug_log_fn),
    )
    if anchor_kwargs is None:
        return
    ensure_sprinkler_scanner_thread(
        runtime,
        scan_interval,
        sprinkler_kwargs,
        anchor_kwargs,
        debug_log_fn=debug_log_fn,
        apply_fn=sprinkler_apply_fn,
    )


def next_scan_frame(runtime, scan_interval):
    """Newest captured frame, or a direct grab when the capture thread has nothing new."""
    from modules.misc import ort_backend
    ort_backend.wait_turn(runtime.get("token_session"))
    ort_backend.wait_turn(runtime.get("bloom_session"))
    after_id = int(runtime.get("token_last_frame_id", 0))
    frame, frame_id, frame_time = wait_for_latest_frame(
        runtime,
        after_id=after_id,
        timeout=max(scan_interval, 0.02),
        copy=False,
    )
    if frame is None:
        frame = _fallback_frame(runtime)
        if frame is None:
            return None
        runtime["token_frame_time"] = time.monotonic()
        return frame
    runtime["token_last_frame_id"] = frame_id
    runtime["token_frame_time"] = float(frame_time) if frame_time else 0.0
    return frame


def preprocess_token_frame(runtime, cropped):
    input_width = int(runtime.get("token_input_width", INPUT_WIDTH))
    input_height = int(runtime.get("token_input_height", INPUT_HEIGHT))
    if cropped.shape[1] != input_width or cropped.shape[0] != input_height:
        cropped = cv2.resize(cropped, (input_width, input_height), interpolation=cv2.INTER_LINEAR)

    if runtime.get("token_model_kind") == "opencv_onnx":
        if cropped.ndim == 3 and cropped.shape[2] == 4:
            rgb = cv2.cvtColor(cropped, cv2.COLOR_BGRA2RGB)
        else:
            rgb = cv2.cvtColor(cropped, cv2.COLOR_BGR2RGB)
        out = np.empty((1, 3, rgb.shape[0], rgb.shape[1]), dtype=np.float32)
        for c in range(3):
            np.copyto(out[0, c], rgb[:, :, c])
        out /= np.float32(255.0)
        return out

    # CoreMLModel accepts BGRA/BGR numpy directly.
    if cropped.ndim == 3 and cropped.shape[2] == 4:
        return np.ascontiguousarray(cropped)
    return cv2.cvtColor(cropped, cv2.COLOR_BGR2BGRA)


def run_beside(fn, *args):
    """Run fn on a thread of its own. Returns a Future with its result."""
    future = Future()

    def work():
        try:
            future.set_result(fn(*args))
        except BaseException as exc:
            future.set_exception(exc)
    threading.Thread(target=work, daemon=True).start()
    return future


def scan_token_frame(runtime, scan_interval, confidence_threshold, look_beside=None):
    """Run the token model on the newest frame. Returns the frame, the detections and the seconds spent on the
    screenshot, preprocessing, inference and decoding. The frame is None when the capture has stalled.

    look_beside(frame) can start other looks at the same frame with run_beside and return them. They run at the same time
    as the token model and are finished when this returns."""
    started = time.time()
    full_frame = next_scan_frame(runtime, scan_interval)
    if full_frame is None:
        return None, [], (time.time() - started, 0.0, 0.0, 0.0)
    beside = look_beside(full_frame) if look_beside else []
    token_frame = crop_rect(full_frame, runtime["token_crop"])
    captured = time.time()
    image = preprocess_token_frame(runtime, token_frame)
    preprocessed = time.time()
    output = run_model(runtime, "token", image)
    inferred = time.time()
    detections = decode_detections(runtime, "token", output, confidence_threshold)
    input_width = float(runtime.get("token_input_width", INPUT_WIDTH))
    input_height = float(runtime.get("token_input_height", INPUT_HEIGHT))
    if input_width != INPUT_WIDTH or input_height != INPUT_HEIGHT:
        scale_x = INPUT_WIDTH / input_width
        scale_y = INPUT_HEIGHT / input_height
        detections = [
            ((box[0] * scale_x, box[1] * scale_y, box[2] * scale_x, box[3] * scale_y), class_id, confidence)
            for box, class_id, confidence in detections
        ]
    for look in beside:
        look.result()
    decoded = time.time()
    return full_frame, detections, (captured - started, preprocessed - captured, inferred - preprocessed, decoded - inferred)


def existing_models(tag, candidates, download_names):
    """The candidates, tuples that start with a path, that are on disk. Downloads them when none is. Also returns why a
    download failed, to end an error message with."""
    found = [candidate for candidate in candidates if candidate[0].exists()]
    if found:
        return found, ""
    failures = check_missing_models(tag, download_names).get("failures", {})
    detail = f" Download attempt failed: {'; '.join(failures.values())}" if failures else ""
    return [candidate for candidate in candidates if candidate[0].exists()], detail


def base_runtime(capture, token_crop, sprinkler_model, debug_log_fn, annotate_recording_frame=None):
    """The part of a starting runtime that every pattern has. sprinkler_model is what resolve_sprinkler_model returned."""
    homography = compute_homography(capture["width"], capture["height"])
    if homography is None:
        raise RuntimeError("Could not compute AI gather homography.")
    sprinkler_session, sprinkler_input, sprinkler_output = load_sprinkler_session(*sprinkler_model, debug_log_fn)
    now = time.time()
    return {
        "capture": capture,
        "token_crop": token_crop,
        "sprinkler_session": sprinkler_session,
        "sprinkler_input": sprinkler_input,
        "sprinkler_output": sprinkler_output,
        "sprinkler_model_kind": sprinkler_model[1],
        "homography": homography,
        "current_x": 0.0,
        "current_y": 0.0,
        "movement_count": 0,
        "movement_active": False,
        "last_move_end": 0.0,
        "last_token_time": now,
        "last_idle_return_time": now,
        "last_no_target_sweep_time": now,
        "sweep_index": 0,
        "idle_square_index": 0,
        "initialised_at": now,
        "video_writer": None,
        "video_path": "",
        "detection_fps": None,
        "last_detection_ms": None,
        "last_timing_ms": {},
        "latest_detections": [],
        "latest_target": None,
        "latest_targets": [],
        "locked_target": None,
        "latest_scan_time": 0.0,
        "last_anchor_time": 0.0,
        "last_anchor": {},
        "last_sprinkler_detection": {},
        "last_sprinkler_status": "",
        "scan_lock": threading.Lock(),
        "sprinkler_infer_lock": threading.Lock(),
        "scanner_stop_event": None,
        "scanner_thread": None,
        "annotate_recording_frame": annotate_recording_frame,
    }


def initialise_token_runtime(viewport, capture_backend, tag, debug_log_fn, annotate_recording_frame=None):
    """Load the token and sprinkler models and the capture: the starting runtime of a pattern that reads tokens."""
    require_vision_deps()

    coreml_ok = coreml_available()
    standard_candidates = [
        (MODEL_DIR / "token_detection_standard.mlmodelc", "coreml", LABELS_TOKENS, "Standard", INPUT_WIDTH, INPUT_HEIGHT),
        (MODEL_DIR / "token_detection_standard.onnx", "opencv_onnx", LABELS_TOKENS, "Standard", INPUT_WIDTH, INPUT_HEIGHT),
    ]
    if not coreml_ok:
        standard_candidates = standard_candidates[1:]  # a leftover Core ML model must not stop the ONNX download
    download_names = ["token_detection_standard.onnx"] + (["token_detection_standard.mlmodelc"] if coreml_ok else [])
    token_candidates, detail = existing_models(tag, standard_candidates, download_names)
    if not token_candidates:
        raise FileNotFoundError(
            f"No usable token AI model was found after attempting to download it. "
            f"Checked Standard models in {MODEL_DIR}.{detail}"
        )
    token_path, token_model_kind, token_labels, token_model_label, token_input_width, token_input_height = token_candidates[0]
    if token_model_kind == "coreml":
        require_coreml_or_raise()

    sprinkler_path, sprinkler_model_kind = resolve_sprinkler_model(tag=tag)

    capture = build_capture(viewport, capture_backend)
    token_crop_info = token_crop_for_capture(capture)
    token_left, token_top, token_width, token_height = token_crop_info["rect"]
    token_monitor = None
    token_bbox = None
    if capture["backend"] == "mss":
        monitor = capture["monitor"]
        token_monitor = {
            "left": int(monitor["left"] + token_left),
            "top": int(monitor["top"] + token_top),
            "width": int(token_width),
            "height": int(token_height),
        }
    elif capture["backend"] == "pil":
        left, top, _right, _bottom = capture["bbox"]
        token_bbox = (
            int(left + token_left),
            int(top + token_top),
            int(left + token_left + token_width),
            int(top + token_top + token_height),
        )
    debug_log_fn(
        f"capture backend={capture['backend']} size={capture['width']}x{capture['height']} token_capture={token_monitor or token_bbox or token_crop_info['rect']} token_resize={token_crop_info['resize']} token_model={token_path} sprinkler_model={sprinkler_path or 'missing'}"
    )

    token_load_errors = []
    token_session = token_input = token_output = None
    for candidate_path, candidate_kind, candidate_labels, candidate_label, candidate_width, candidate_height in token_candidates:
        try:
            if candidate_kind == "opencv_onnx":
                token_session, token_input, token_output = load_onnx_model(candidate_path)
            else:
                token_session, token_input, token_output = load_coreml_model(candidate_path)
            token_path = candidate_path
            token_model_kind = candidate_kind
            token_labels = candidate_labels
            token_model_label = candidate_label
            token_input_width = candidate_width
            token_input_height = candidate_height
            break
        except Exception as exc:
            error_message = f"{candidate_label} ({candidate_path.name}): {exc}"
            token_load_errors.append(error_message)
            print(f"[{tag}] token model load failed: {error_message}")
    else:
        raise RuntimeError("Could not load any token AI model: " + "; ".join(token_load_errors))

    if token_path.name == "token_detection_standard.onnx":
        delete_model_path(MODEL_DIR / "token_detection_standard.mlmodelc", debug_log_fn)
    elif token_path.name == "token_detection_standard.mlmodelc":
        delete_model_path(MODEL_DIR / "token_detection_standard.onnx", debug_log_fn)

    return {
        **base_runtime(capture, token_crop_info["rect"], (sprinkler_path, sprinkler_model_kind), debug_log_fn, annotate_recording_frame),
        "token_frame_is_crop": token_monitor is not None or token_bbox is not None,
        "token_session": token_session,
        "token_input": token_input,
        "token_output": token_output,
        "token_model_kind": token_model_kind,
        "token_model_label": token_model_label,
        "token_model_path": str(token_path),
        "token_labels": dict(token_labels),
        "token_input_width": token_input_width,
        "token_input_height": token_input_height,
    }


def best_target_with_anchor_retry(runtime, detections, find_best_fn, anchor_kwargs):
    """Pick a target; if every candidate was outside the hard leash, re-anchor on the sprinkler and pick again."""
    target = find_best_fn(runtime, detections)
    if (
        target is None
        and not runtime.get("movement_active")
        and any(item.get("reason") == "hard_leash" for item in runtime.get("last_rejected_tokens", []))
        and refresh_sprinkler_anchor(runtime, force=True, **anchor_kwargs)
    ):
        target = find_best_fn(runtime, detections)
    return target


def record_scan_timing(
    runtime,
    debug_log_fn,
    screenshot_elapsed,
    preprocess_elapsed,
    inference_elapsed,
    postprocess_elapsed,
    scoring_elapsed,
    total_elapsed,
):
    """Store per-stage scan timings (seconds in, milliseconds stored) and update the detection FPS."""
    runtime["last_timing_ms"] = {
        "screenshot": screenshot_elapsed * 1000.0,
        "preprocess": preprocess_elapsed * 1000.0,
        "inference": inference_elapsed * 1000.0,
        "postprocess": postprocess_elapsed * 1000.0,
        "scoring": scoring_elapsed * 1000.0,
        "total": total_elapsed * 1000.0,
    }
    debug_log_fn(
        "timing "
        f"screenshot={runtime['last_timing_ms']['screenshot']:.1f}ms "
        f"preprocess={runtime['last_timing_ms']['preprocess']:.1f}ms "
        f"inference={runtime['last_timing_ms']['inference']:.1f}ms "
        f"postprocess={runtime['last_timing_ms']['postprocess']:.1f}ms "
        f"scoring={runtime['last_timing_ms']['scoring']:.1f}ms "
        f"total={runtime['last_timing_ms']['total']:.1f}ms",
        min_interval=1.0,
        key="timing",
    )
    update_detection_fps(runtime, total_elapsed)


def scan_lock_for(runtime):
    """The runtime's scan lock, created on first use."""
    scan_lock = runtime.get("scan_lock")
    if scan_lock is None:
        scan_lock = threading.Lock()
        runtime["scan_lock"] = scan_lock
    return scan_lock


def scan_stopped(stop_event):
    """True when the scanner that began a scan was stopped while that scan ran."""
    return stop_event is not None and stop_event.is_set()


def field_bounds(flowers, center, margin):
    """The (left, bottom, right, top) of the field in tiles, or None when its size or middle is unknown.
    flowers: how many the field is (long, wide). center: the field's middle, as tiles from where the gather started."""
    try:
        half_h, half_w = (float(value) * TILES_PER_FLOWER / 2 for value in flowers)
        x, y = (float(value) for value in center)
    except (TypeError, ValueError):
        return None
    if half_w <= 0 or half_h <= 0:
        return None
    return x - half_w - margin, y - half_h - margin, x + half_w + margin, y + half_h + margin


def token_area(flowers, center):
    """The (left, bottom, right, top) tokens may be walked to in, or None when the field's size or middle is unknown.
    It stops short of the edge, because the tracked position is off by a little. The start is always inside."""
    bounds = field_bounds(flowers, center, -FIELD_EDGE_ROOM)
    if bounds is None:
        return None
    left, bottom, right, top = bounds
    return min(left, 0.0), min(bottom, 0.0), max(right, 0.0), max(top, 0.0)


def in_area(area, x, y):
    left, bottom, right, top = area
    return left <= x <= right and bottom <= y <= top


def leash_metrics(width, size, field_drift_compensation, field_dimensions, hard_margin, area=None):
    """Leash limits and scoring penalties shared by both patterns; each pattern adds its own keys.

    area: the field from token_area. With it the leash grows evenly from close to the start at width 1 to the
    whole field at MAX_WIDTH, and the caller keeps tokens inside the area. Without it the leash is a circle that
    has to fit the field's narrow side when drift compensation is on, whatever the width."""
    configured_leash = 4.0 + (0.45 * max(width - 1, 0)) + (0.35 * size)
    if area is not None:
        left, bottom, right, top = area
        whole_field = math.hypot(max(-left, right), max(-bottom, top))
        nearest = min(5.0 + (0.35 * size), whole_field)
        hard_leash = nearest + (whole_field - nearest) * min(max(width - 1, 0) / (MAX_WIDTH - 1), 1.0)
        max_leash = 0.8 * hard_leash
        return {**_leash_scoring(max_leash), "hard_leash": hard_leash, "field_bounded": True, "view": configured_leash}
    field_radius = field_safe_radius(field_dimensions) if field_drift_compensation else None
    max_leash = min(configured_leash, field_radius) if field_radius is not None else configured_leash
    hard_leash = min(configured_leash + hard_margin, field_radius) if field_radius is not None else configured_leash + hard_margin
    return {**_leash_scoring(max_leash), "hard_leash": hard_leash, "field_bounded": field_radius is not None, "view": max_leash}


def _leash_scoring(max_leash):
    return {
        "max_leash": max_leash,
        "soft_leash": max_leash * 0.625,
        "proximity_exp": 1.25,
        "leash_edge_penalty": 0.45,
        "outside_leash_penalty": 0.35,
    }


def walk_tracked(runtime, keyboard, tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey):
    """Record progress toward (tx, ty). Return True only for a completed, nonempty move."""
    if is_stopped():
        return False
    history = runtime.get("_walk_history") if runtime.get("pose_tracking_enabled") else None
    if runtime.get("pose_tracking_enabled") and history is None:
        history = _WalkHistory()
        runtime["_walk_history"] = history
    if history is not None:
        # The first read after a rest waits on the screen. With the keys down, the player would move before any
        # position is recorded.
        keyboard.currentSpeed()

    def on_progress(value):
        nonlocal fraction
        fraction = min(value, 1.0)
        if history is not None:
            history.progress(fraction)

    fraction = moved_x = moved_y = 0.0
    completed = False
    runtime["movement_active"] = True
    try:
        for segment_type, keys, distance in movement_segments(tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey):
            if is_stopped():
                completed = False
                break
            fraction = 0.0
            seg_dx, seg_dy = _segment_delta(tx, ty, segment_type, distance)
            if history is not None:
                history.begin_segment(seg_dx, seg_dy)
            try:
                if segment_type == "diagonal":
                    finished = tile_multi_walk(keyboard, keys, distance, report_completion=True, on_progress=on_progress)
                else:
                    finished = tile_walk(keyboard, keys[0], distance, report_completion=True, on_progress=on_progress)
            except BaseException:
                if history is not None:
                    history.cancel_walk()
                raise
            if finished:
                on_progress(1.0)
            moved_x += seg_dx * fraction
            moved_y += seg_dy * fraction
            # Stop can arrive on the final sleep or while releasing a key.
            completed = finished and not is_stopped()
            if not completed:
                break
        if completed:
            moved_x, moved_y = tx, ty
        if moved_x or moved_y:
            if history is not None:
                with history.lock:
                    runtime["current_x"] = runtime.get("current_x", 0.0) + moved_x
                    runtime["current_y"] = runtime.get("current_y", 0.0) + moved_y
                    history.counted_x = history.cum_x
                    history.counted_y = history.cum_y
            else:
                runtime["current_x"] += moved_x
                runtime["current_y"] += moved_y
        runtime["tiles_walked"] = runtime.get("tiles_walked", 0.0) + math.hypot(moved_x, moved_y)
        if completed:
            runtime["movement_count"] += 1
    finally:
        runtime["movement_active"] = False
    return completed


def move_if_far_enough(tx, ty, min_distance, move_fn):
    if math.hypot(tx, ty) <= min_distance:
        return False
    return move_fn(tx, ty)


SPRINKLER_RETURN_MIN_TILES = 0.5
SPRINKLER_RETURN_MAX_TILES = 25.0


def return_to_sprinkler(runtime, keyboard, tcfbkey, afcfbkey, tclrkey, afclrkey, is_stopped=None):
    """Walk back to the gather's starting spot using the offset saved at gather shutdown."""
    if not isinstance(runtime, dict):
        return False
    offset = runtime.pop("gather_end_offset", None)
    if not isinstance(offset, (tuple, list)) or len(offset) != 2:
        return False
    raw_x, raw_y = offset
    if (
        isinstance(raw_x, bool)
        or isinstance(raw_y, bool)
        or not isinstance(raw_x, (int, float))
        or not isinstance(raw_y, (int, float))
    ):
        return False
    x, y = float(raw_x), float(raw_y)
    if not (math.isfinite(x) and math.isfinite(y)):
        return False
    dist = math.hypot(x, y)
    if not (SPRINKLER_RETURN_MIN_TILES < dist <= SPRINKLER_RETURN_MAX_TILES):
        return False
    terminal.info(f"Returning ({-x + 0.0:.1f}, {-y + 0.0:.1f}) tiles to start spot", "ai")
    moved = False
    for segment_type, keys, distance in movement_segments(-x, -y, tcfbkey, afcfbkey, tclrkey, afclrkey):
        if is_stopped is not None and is_stopped():
            break
        if segment_type == "diagonal":
            tile_multi_walk(keyboard, keys, distance)
        else:
            tile_walk(keyboard, keys[0], distance)
        moved = True
    return moved


def prepare_recording(runtime, frame, filename_prefix, record_video, record_video_fps, debug_log_fn):
    """Make sure a video writer exists for the debug recording. Returns False when not recording."""
    if not record_video:
        return False
    if runtime.get("video_writer") is None:
        mailbox_frame, _, _ = get_latest_frame(runtime, copy=False)
        frame = mailbox_frame if mailbox_frame is not None else _fallback_frame(runtime)
        if frame is None:
            return False

    writer = ensure_video_writer(
        runtime,
        frame,
        filename_prefix=filename_prefix,
        record_video=record_video,
        record_video_fps=record_video_fps,
        debug_log_fn=debug_log_fn,
    )
    return writer is not None


def recording_overlay_base(runtime, target, target_sprinkler_label, field_drift_compensation, use_sprinkler_model):
    """Overlay fields both patterns draw; each pattern adds its own keys and `updated_at`."""
    return {
        "target": dict(target) if isinstance(target, dict) else None,
        "current_x": runtime.get("current_x", 0.0),
        "current_y": runtime.get("current_y", 0.0),
        "movement_count": runtime.get("movement_count", 0),
        "detection_fps": runtime.get("detection_fps"),
        "last_detection_ms": runtime.get("last_detection_ms"),
        "last_timing_ms": dict(runtime.get("last_timing_ms", {})),
        "candidate_count": runtime.get("last_candidate_count", 0),
        "sprinkler": dict(runtime.get("last_sprinkler_detection", {})),
        "other_boxes": other_boxes(runtime),
        "anchor": dict(runtime.get("last_anchor", {})),
        "sprinkler_status": runtime.get("last_sprinkler_status", ""),
        "target_sprinkler_label": target_sprinkler_label or "",
        "field_drift_compensation": field_drift_compensation,
        "use_sprinkler_model_for_drift_compensation": use_sprinkler_model,
    }


def detection_boxes(runtime, detections, target, labels, ignored_tokens, frame_w, frame_h):
    """Capture-space boxes for the detections as (left, top, right, bottom, text, kind)."""
    target_box = target.get("box") if isinstance(target, dict) else None
    boxes = []
    for box, class_id, confidence in detections:
        token_name = labels.get(class_id, f"class {class_id}")
        x1, y1, x2, y2 = box
        left_f, top_f = model_point_to_capture(runtime, x1, y1)
        right_f, bottom_f = model_point_to_capture(runtime, x2, y2)
        if token_name in ignored_tokens:
            kind = "ignored"
        elif target_box == box:
            kind = "target"
        else:
            kind = "token"
        boxes.append((
            max(0, min(frame_w - 1, int(round(left_f)))),
            max(0, min(frame_h - 1, int(round(top_f)))),
            max(0, min(frame_w - 1, int(round(right_f)))),
            max(0, min(frame_h - 1, int(round(bottom_f)))),
            f"{token_name} {confidence:.2f}",
            kind,
        ))
    return boxes


def sprinkler_detection_box(sprinkler, frame_w, frame_h):
    """The sprinkler detection as one box in the same form as detection_boxes, or None."""
    sprinkler_box = sprinkler.get("box")
    if not sprinkler_box:
        return None
    x1, y1, x2, y2 = sprinkler_box
    match_text = "match" if sprinkler.get("target_match") else "seen"
    return (
        max(0, min(frame_w - 1, int(round(x1)))),
        max(0, min(frame_h - 1, int(round(y1)))),
        max(0, min(frame_w - 1, int(round(x2)))),
        max(0, min(frame_h - 1, int(round(y2)))),
        f"sprinkler {match_text} {sprinkler.get('label', '?')} {sprinkler.get('confidence', 0.0):.2f} d={sprinkler.get('distance', 0.0):.2f}",
        "sprinkler",
    )


def show_boxes(runtime, kind, boxes):
    """Keep what a pattern found besides tokens, as (left, top, right, bottom, text) in the frame, for the overlay, the
    stream and the debug recording."""
    runtime.setdefault("shown_boxes", {})[kind] = (
        time.time(), [(*(int(round(edge)) for edge in box[:4]), box[4], kind) for box in boxes])


def other_boxes(runtime):
    """The boxes from show_boxes that are recent enough to show, in the same form as detection_boxes."""
    from modules.screen import overlay
    now = time.time()
    return [box for when, boxes in runtime.get("shown_boxes", {}).values() if now - when <= overlay.HOLD for box in boxes]


# BGR, as cv2 draws them.
BOX_COLORS = {"token": (80, 220, 80), "target": (0, 255, 255), "ignored": (120, 120, 120), "sprinkler": (255, 180, 0),
              "balloon": (196, 146, 255), "bubble": (214, 240, 120)}
BOX_THICKNESS = {"token": 1, "target": 2, "ignored": 1, "sprinkler": 3, "balloon": 2, "bubble": 1}


def draw_boxes(annotated, boxes):
    for left, top, right, bottom, text, kind in boxes:
        color = BOX_COLORS[kind]
        cv2.rectangle(annotated, (left, top), (right, bottom), color, BOX_THICKNESS[kind])
        draw_label(annotated, text, left, top - 4, color)


def draw_detection_boxes(annotated, runtime, detections, target, labels, ignored_tokens):
    frame_h, frame_w = annotated.shape[:2]
    draw_boxes(annotated, detection_boxes(runtime, detections, target, labels, ignored_tokens, frame_w, frame_h))


def draw_sprinkler_box(annotated, sprinkler):
    frame_h, frame_w = annotated.shape[:2]
    box = sprinkler_detection_box(sprinkler, frame_w, frame_h)
    if box:
        draw_boxes(annotated, [box])


def capture_origin(capture):
    """Where the capture's top-left corner sits on screen, in points."""
    if capture["backend"] == "fuzzy":
        from modules.screen import virtual_display
        return virtual_display.to_global(0, 0)
    if capture["backend"] == "mss":
        return capture["monitor"]["left"], capture["monitor"]["top"]
    return capture["bbox"][0], capture["bbox"][1]


def overlay_label(name):
    """The name shown over the game. "Pollen Mark Token" reads "Pollen Mark"."""
    return name[:-len(" Token")] if name.endswith(" Token") else name


def publish_live_overlay(runtime, enabled, detections, target, labels, ignored_tokens):
    """Show the current detections, target, sprinkler, balloons and bubbles over the game when the overlay setting is on,
    and on the stream when its setting is on."""
    try:
        from modules.screen import overlay
        if not (enabled or overlay.on_stream):
            return
        capture = runtime["capture"]
        width, height = capture["width"], capture["height"]
        boxes = other_boxes(runtime) + [
            (*box[:4], overlay_label(labels.get(class_id, f"class {class_id}")), box[5])
            for box, (_, class_id, _) in zip(detection_boxes(runtime, detections, target, labels, ignored_tokens, width, height), detections)
        ]
        seen = runtime.get("last_sprinkler_detection") or {}
        # A failed sprinkler scan leaves the old detection in place, so skip it once it is as old as the overlay's hold time.
        sprinkler = sprinkler_detection_box(seen, width, height) if time.time() - seen.get("time", 0.0) <= overlay.HOLD else None
        if sprinkler:
            name = str(seen.get("label") or "Sprinkler")
            boxes.append((*sprinkler[:4], name if name == "Sprinkler" else f"{name} Sprinkler", sprinkler[5]))
        # The boxes are drawn over the real game, which is bigger than the frames at a Windows display scale over 100%.
        scale = capture.get("scale", 1.0)
        if scale != 1.0:
            width, height = round(width * scale), round(height * scale)
            boxes = [(*(round(edge * scale) for edge in box[:4]), *box[4:]) for box in boxes]
        stop_event = runtime.get("scanner_stop_event")
        # The scanner carries on through a pause, so the boxes are held back here and time out.
        shown = {"origin": capture_origin(capture), "size": (width, height), "boxes": boxes,
                 "wanted": lambda: not (scan_stopped(stop_event) or is_stopped() or is_paused())}
        if enabled:
            overlay.publish(**shown)
        if overlay.on_stream:
            overlay.publish_to_stream(**shown)
    except Exception:
        # The overlay is cosmetic; a display or capture hiccup must not stop gathering.
        pass


def stop_live_overlay():
    """End the overlay's helper process, if this gather started one."""
    try:
        from modules.screen import overlay
        overlay.stop()
    except Exception:
        # The overlay is cosmetic; failing to close it must not break the gather's cleanup.
        pass


def base_status_lines(overlay, headline):
    """The headline plus the target, sprinkler and anchor lines; patterns append their own after."""
    target = overlay.get("target")
    status_lines = [
        headline,
        f"target={target['name']} score={target['score']:.2f} move=({target['tx']:.2f},{target['ty']:.2f})" if target else "target=None",
        f"sprinkler_status={overlay.get('sprinkler_status', '')} target={overlay.get('target_sprinkler_label', '') or 'any'} drift={overlay.get('field_drift_compensation')} model={overlay.get('use_sprinkler_model_for_drift_compensation')}",
    ]
    anchor = overlay.get("anchor") or {}
    if anchor:
        age = max(0.0, time.time() - float(anchor.get("time", time.time())))
        status_lines.append(
            f"anchor=({anchor.get('x', 0.0):.2f},{anchor.get('y', 0.0):.2f}) sprinkler=({anchor.get('sprinkler_tx', 0.0):.2f},{anchor.get('sprinkler_ty', 0.0):.2f}) age={age:.1f}s"
        )
    return status_lines


def draw_status_and_timing(annotated, status_lines, overlay):
    """Draw the status lines top-left and the detection FPS and stage timings top-right."""
    frame_w = annotated.shape[1]
    for index, line in enumerate(status_lines):
        draw_label(annotated, line, 10, 24 + (index * 24), (255, 255, 255))

    detection_fps = overlay.get("detection_fps")
    detection_ms = overlay.get("last_detection_ms")
    fps_text = "detect FPS: --" if detection_fps is None else f"detect FPS: {detection_fps:.1f}"
    if detection_ms is not None:
        fps_text += f" ({detection_ms:.0f}ms)"
    (text_w, _text_h), _baseline = cv2.getTextSize(fps_text, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
    draw_label(annotated, fps_text, max(10, frame_w - text_w - 18), 24, (255, 255, 255))
    timing = overlay.get("last_timing_ms") or {}
    if timing:
        timing_text = (
            f"cap {timing.get('screenshot', 0.0):.0f} "
            f"prep {timing.get('preprocess', 0.0):.0f} "
            f"infer {timing.get('inference', 0.0):.0f} "
            f"post {timing.get('postprocess', 0.0):.0f} "
            f"score {timing.get('scoring', 0.0):.0f}ms"
        )
        (timing_w, _timing_h), _timing_baseline = cv2.getTextSize(timing_text, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        draw_label(annotated, timing_text, max(10, frame_w - timing_w - 18), 48, (255, 255, 255))


class AiPattern:
    """What the AI gather patterns share. A pattern file runs again every cycle, so it makes one of these from its own
    globals each time, adds how it reads the screen and moves, and ends with run().

    name: how messages and recordings call the pattern. state_name: the pattern file's name, which the gather looks for
    the runtime under. The patterns of two hive colors can share one."""

    def __init__(self, name, state_name, pattern_globals, *, anchor_refresh_interval=0.75, soft_sprinkler_confidence=None):
        self.name = name
        self.macro = pattern_globals["self"]
        self.keys = tuple(pattern_globals[key] for key in ("tcfbkey", "afcfbkey", "tclrkey", "afclrkey"))
        self._globals = pattern_globals
        self._state_name = f"_{state_name}_state"
        self._log_times = {}
        self._anchor_refresh_interval = anchor_refresh_interval
        self._soft_sprinkler_confidence = soft_sprinkler_confidence
        (
            self.sprinkler_confidence,
            self.max_sprinkler_distance,
            self.sprinkler_label,
            self.drift_compensation,
            self.field_dimensions,
            self.sprinkler_drift_compensation,
            self.capture_backend,
            self.debug,
            self.record_video,
            self.record_video_fps,
        ) = common_pattern_settings(pattern_globals, 0.6, 10.0, False, False, 12.0)
        self.live_overlay = self.flag("live_overlay")
        self.warmup_only = self.flag("ai_warmup_only")
        self.confidence = self.number("confidence_threshold", 0.3)
        self.preferred_tokens = preferred_token_weights(self.setting("preferred_tokens"), {})
        self.ignored_tokens = ignored_token_names(self.setting("ignored_tokens"), set())

    # --- settings and state ---

    def setting(self, name):
        """The gather's pattern_<name> setting, or None."""
        return self._globals.get(f"pattern_{name}")

    def number(self, name, default):
        return coerce_float(self.setting(name), default)

    def whole_number(self, name, default):
        return coerce_int(self.setting(name), default)

    def flag(self, name):
        return coerce_bool(self.setting(name), False)

    @property
    def runtime(self):
        """The state kept between cycles and gathers."""
        return get_runtime_state(self.macro, self._state_name, self._state_name.upper(), self._globals)

    def log(self, message, min_interval=0.0, key=None):
        debug_log(self.name, message, self.debug, min_interval=min_interval, key=key, log_times=self._log_times)

    def token_area(self):
        """Where tokens may be, when the field's size and the start's place in it are known."""
        return token_area(self.setting("field_flowers"), self.setting("field_center")) if self.setting("field_axis_aligned") else None

    def leash_metrics(self, width, size, area=None):
        return leash_metrics(width, size, self.drift_compensation, self.field_dimensions, LEASH_HARD_MARGIN, area)

    # --- sprinkler and position ---

    def sprinkler_kwargs(self):
        return {
            "confidence_threshold": self.sprinkler_confidence,
            "soft_confidence_threshold": self._soft_sprinkler_confidence,
            "max_distance": self.max_sprinkler_distance,
            "target_label": self.sprinkler_label,
        }

    def anchor_rules(self):
        return {
            "field_drift_compensation": self.drift_compensation,
            "use_sprinkler_model": self.sprinkler_drift_compensation,
            "anchor_refresh_interval": self._anchor_refresh_interval,
        }

    def anchor_kwargs(self):
        return {**self.anchor_rules(), **self.sprinkler_kwargs(), "max_passive_distance": 8.0, "debug_log_fn": self.log}

    def find_sprinkler(self, runtime, **options):
        return find_sprinkler(runtime, **self.sprinkler_kwargs(), **options)

    def refresh_anchor(self, runtime, force=False):
        return refresh_sprinkler_anchor(runtime, force=force, **self.anchor_kwargs())

    # --- walking ---

    def walk(self, runtime, tx, ty):
        """Walk an offset in tiles and track the position. Returns whether any key was walked."""
        return walk_tracked(runtime, self.macro.keyboard, tx, ty, *self.keys)

    def fallback_sweep(self, size, repeats=1):
        """A small sweep in place, for a cycle in which the pattern can't run."""
        self.log("running fallback sweep pattern", min_interval=1.0, key="fallback")
        forward, back, left, right = self.keys
        for _ in range(repeats):
            for keys in ([forward, left], [back, right], [forward, right], [back, left]):
                self.macro.keyboard.multiWalk(keys, 0.12 * max(size, 0.75))

    # --- scanning ---

    def best_target(self, runtime, detections, find_best_fn):
        return best_target_with_anchor_retry(runtime, detections, find_best_fn, self.anchor_kwargs())

    def show_scan(self, runtime, detections, target, labels):
        publish_live_overlay(runtime, self.live_overlay, detections, target, labels, self.ignored_tokens)

    def record_scan(self, runtime, frame, detections, target, details_fn):
        """Give the debug recording what this scan saw. details_fn() returns the pattern's own overlay values."""
        if not prepare_recording(runtime, frame, self.name, self.record_video, self.record_video_fps, self.log):
            return
        runtime["latest_recording_overlay"] = {
            **recording_overlay_base(
                runtime, target, self.sprinkler_label, self.drift_compensation, self.sprinkler_drift_compensation),
            "detections": list(detections),
            **details_fn(),
            "updated_at": time.time(),
        }

    def annotate_recording(self, runtime, frame, labels, status_lines_fn):
        """Draw the last recorded scan on a frame, with the lines status_lines_fn(overlay) returns."""
        annotated = bgr_frame(frame)
        overlay = runtime.get("latest_recording_overlay", {})
        draw_boxes(annotated, overlay.get("other_boxes", []))
        draw_detection_boxes(
            annotated, runtime, overlay.get("detections", []), overlay.get("target"), labels, self.ignored_tokens)
        draw_sprinkler_box(annotated, overlay.get("sprinkler") or {})
        draw_status_and_timing(annotated, status_lines_fn(overlay), overlay)
        return annotated

    # --- running ---

    def initialise_token_runtime(self, annotate_recording_frame=None):
        return initialise_token_runtime(
            getattr(self.macro, "robloxWindow", None), self.capture_backend, self.name, self.log,
            annotate_recording_frame=annotate_recording_frame)

    def finish(self):
        """Stop scanning at the end of a gather."""
        shutdown_runtime(self.runtime, self.log)

    def run(self, initialise_fn, ready_message_fn, scan_fn, scan_interval, cycle_fn,
            prepare_fn=None, fallback_fn=None, sprinkler_apply_fn=None, background_anchor=True, track_walks=False):
        """Run one cycle. Loads the models first when needed, and only does that for a warm-up.

        scan_fn(runtime) runs on the scanner thread and cycle_fn(runtime) does the walking. prepare_fn(runtime) runs
        before scanning starts, and fallback_fn() when the pattern can't run. background_anchor: correct the position
        from the sprinkler on a thread of its own; without it the pattern does that itself. track_walks: remember where
        the player was during each walk, to place what a frame shows from where it was taken."""
        runtime = self.runtime
        if not runtime.get("ready"):
            start_runtime(runtime, initialise_fn, self.log, ready_message_fn)
        if not runtime.get("ready"):
            print(f"[{self.name}] {runtime.get('error', 'initialisation failed')}")
            if fallback_fn and not self.warmup_only:
                fallback_fn()
            return
        if self.warmup_only:
            self.log("warmup complete; movement skipped", min_interval=0.5, key="warmup")
            return
        try:
            if prepare_fn:
                prepare_fn(runtime)
            from modules.screen import overlay
            runtime["boxes_shown"] = self.live_overlay or overlay.on_stream or self.record_video
            runtime["sprinkler_spots"] = sprinkler_spots(self.setting("sprinkler_spots"))
            runtime["field_dimensions"] = self.field_dimensions if self.drift_compensation else None
            runtime["field_center"] = self.setting("field_center") if self.drift_compensation else None
            if track_walks:
                enable_pose_tracking(runtime)
            start_scanners(
                runtime, scan_fn, scan_interval, self.sprinkler_kwargs(),
                self.anchor_kwargs() if background_anchor else None, self.log, sprinkler_apply_fn=sprinkler_apply_fn)
            cycle_fn(runtime)
        except InterruptRequested:
            raise   # the macro was told to do something else, so the pattern didn't fail
        except Exception as exc:
            runtime["ready"] = False
            runtime["error"] = str(exc)
            release_video_writer(runtime, debug_log_fn=self.log)
            print(f"[{self.name}] runtime error: {exc}")
            if fallback_fn:
                fallback_fn()
