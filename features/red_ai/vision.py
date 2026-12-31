"""How Red AI reads the screen, on top of the helpers every AI pattern shares."""
import math
import threading
import time

from modules.misc import ai_gather_common as agc

cv2 = agc.cv2
np = agc.np

TILES_PER_FLOWER = 3.908 / 4
FIELD_EDGE_ROOM = 1.5       # tiles short of the last flowers that tokens are still walked to
MAX_WIDTH = 8               # the widest a gather can be set to
# A sprinkler that keeps showing up on one spot outside the field means the tracked position is wrong, not the sprinkler.
LOST_LOOKS = 3
LOST_SECONDS = 5.0
LOST_SPOT_RADIUS = 2.0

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


def compute_homography(screen_w, screen_h):
    """The shared one stretches with the window. Roblox fixes the vertical field of view, so a tile's size in pixels follows
    the window's height, and a wider or narrower window only shows more or less at the sides."""
    reference_w = screen_h * agc.ROBLOX_VIEWPORT_WIDTH / agc.ROBLOX_VIEWPORT_HEIGHT
    points = np.array(
        [
            [int(round(screen_w / 2 + (nx - 0.5) * reference_w)), int(round(ny * screen_h))]
            for nx, ny in agc.NORMALIZED_CAL_RATIOS
        ],
        dtype=np.float32,
    )
    corners = np.array([[-5, -5], [5, -5], [-5, 5], [5, 5]], dtype=np.float32)
    homography, _ = cv2.findHomography(points, corners, cv2.RANSAC)
    return homography


def _preprocess(runtime, cropped):
    if cropped.shape[1] != agc.INPUT_WIDTH or cropped.shape[0] != agc.INPUT_HEIGHT:
        cropped = cv2.resize(cropped, (agc.INPUT_WIDTH, agc.INPUT_HEIGHT), interpolation=cv2.INTER_LINEAR)
    has_alpha = cropped.ndim == 3 and cropped.shape[2] == 4
    if runtime["token_model_kind"] == "opencv_onnx":
        rgb = cv2.cvtColor(cropped, cv2.COLOR_BGRA2RGB if has_alpha else cv2.COLOR_BGR2RGB)
        return rgb.transpose(2, 0, 1)[None].astype(np.float32) / np.float32(255.0)
    # Core ML takes BGRA as it is
    return np.ascontiguousarray(cropped) if has_alpha else cv2.cvtColor(cropped, cv2.COLOR_BGR2BGRA)


def scan_token_frame(runtime, scan_interval, confidence_threshold):
    """Run the token model on the newest frame. Returns the frame, the detections and the seconds spent on the
    screenshot, preprocessing, inference and decoding. The frame is None when the capture has stalled."""
    started = time.time()
    frame = agc.next_scan_frame(runtime, scan_interval)
    if frame is None:
        return None, [], (time.time() - started, 0.0, 0.0, 0.0)
    cropped = agc.crop_rect(frame, runtime["token_crop"])
    captured = time.time()
    image = _preprocess(runtime, cropped)
    preprocessed = time.time()
    output = agc.run_model(runtime, "token", image)
    inferred = time.time()
    detections = agc.decode_detections(runtime, "token", output, confidence_threshold)
    decoded = time.time()
    return frame, detections, (captured - started, preprocessed - captured, inferred - preprocessed, decoded - inferred)


def initialise_token_runtime(viewport, capture_backend, tag, debug_log_fn):
    """Load the token and sprinkler models and the capture. The models are the ones Fuzzy AI Gather uses."""
    agc.require_vision_deps()
    candidates = [(agc.MODEL_DIR / "token_detection_standard.onnx", "opencv_onnx", agc.load_onnx_model)]
    if agc.coreml_available():
        candidates.insert(0, (agc.MODEL_DIR / "token_detection_standard.mlmodelc", "coreml", agc.load_coreml_model))
    if not any(path.exists() for path, _kind, _load in candidates):
        failures = agc.check_missing_models(tag, [path.name for path, _kind, _load in candidates]).get("failures", {})
        if not any(path.exists() for path, _kind, _load in candidates):
            detail = f" Download attempt failed: {'; '.join(failures.values())}" if failures else ""
            raise FileNotFoundError(f"No token AI model was found in {agc.MODEL_DIR}.{detail}")

    errors = []
    for token_path, token_kind, load in candidates:
        if not token_path.exists():
            continue
        try:
            token_session, token_input, token_output = load(token_path)
            break
        except Exception as exc:
            errors.append(f"{token_path.name}: {exc}")
            print(f"[{tag}] token model load failed: {errors[-1]}")
    else:
        raise RuntimeError("Could not load any token AI model: " + "; ".join(errors))

    capture = agc.build_capture(viewport, capture_backend)
    token_crop = agc.token_crop_for_capture(capture)["rect"]
    homography = compute_homography(capture["width"], capture["height"])
    if homography is None:
        raise RuntimeError("Could not compute the Red AI homography.")

    sprinkler_path, sprinkler_kind = agc.resolve_sprinkler_model(tag=tag)
    sprinkler_session, sprinkler_input, sprinkler_output = agc.load_sprinkler_session(
        sprinkler_path, sprinkler_kind, debug_log_fn)
    debug_log_fn(f"capture backend={capture['backend']} size={capture['width']}x{capture['height']} crop={token_crop} "
                 f"token_model={token_path} sprinkler_model={sprinkler_path or 'missing'}")
    return {
        "capture": capture,
        "token_crop": token_crop,
        "token_session": token_session,
        "token_input": token_input,
        "token_output": token_output,
        "token_model_kind": token_kind,
        "token_labels": LABELS_TOKENS,
        "sprinkler_session": sprinkler_session,
        "sprinkler_input": sprinkler_input,
        "sprinkler_output": sprinkler_output,
        "sprinkler_model_kind": sprinkler_kind,
        "homography": homography,
        "current_x": 0.0,
        "current_y": 0.0,
        "movement_count": 0,
        "last_idle_return_time": time.time(),
        "last_timing_ms": {},
        "latest_detections": [],
        "latest_scan_time": 0.0,
        "movement_active": False,
        "scan_lock": threading.Lock(),
        "sprinkler_infer_lock": threading.Lock(),
        "scanner_stop_event": None,
        "scanner_thread": None,
    }


def start_scanners(runtime, scan_fn, scan_interval, debug_log_fn):
    """Start the capture and token threads, running one scan first if none has happened. There is no sprinkler thread:
    Red AI corrects its position itself."""
    agc.ensure_capture_thread(runtime, interval=0.04, debug_log_fn=debug_log_fn)
    agc.wait_for_capture_ready(runtime, timeout=1.0)
    # The previous gather left its stop event set; the first scan must not read that as a stop.
    stop_event = runtime.get("scanner_stop_event")
    if stop_event is None or stop_event.is_set():
        runtime["scanner_stop_event"] = threading.Event()
    if not runtime.get("latest_scan_time"):
        scan_fn(runtime)
    agc.ensure_scanner_thread(runtime, scan_fn, scan_interval, debug_log_fn=debug_log_fn)


def _position_is_lost(runtime, x, y):
    """Whether a sprinkler seen at (x, y), outside the field by the tracked position, is there because that position
    is wrong. Walks that didn't move the player (a pop-up was open, a wall was in the way) shift everything that is seen
    by the same amount, so the sprinkler stays on one wrong spot."""
    now = time.monotonic()
    spot = runtime.get("outside_sprinkler")
    if not spot or math.hypot(x - spot["x"], y - spot["y"]) > LOST_SPOT_RADIUS:
        spot = {"since": now, "looks": 0}
    runtime["outside_sprinkler"] = spot = {**spot, "x": x, "y": y, "looks": spot["looks"] + 1}
    return spot["looks"] >= LOST_LOOKS and now - spot["since"] >= LOST_SECONDS


def find_sprinkler(runtime, frame, *, confidence_threshold, max_distance, target_label, soft_confidence_threshold):
    """The shared search, which skips sprinklers outside the field. One of those is only believed once
    _position_is_lost says that the tracked position is wrong."""
    found = agc.find_sprinkler(
        runtime, frame, confidence_threshold=confidence_threshold, max_distance=max_distance, target_label=target_label,
        soft_confidence_threshold=soft_confidence_threshold)
    if found:
        runtime["outside_sprinkler"] = None
        return found
    if frame is None or not runtime.get("field_dimensions") or not runtime.get("field_center"):
        return None     # nothing was skipped
    outside = agc.find_sprinkler(
        {**runtime, "field_dimensions": None}, frame, confidence_threshold=confidence_threshold,
        max_distance=max_distance, target_label=target_label)
    if outside and _position_is_lost(runtime, runtime["current_x"] + outside[0], runtime["current_y"] + outside[1]):
        return outside
    return None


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


def hard_leash(width, size, field_drift_compensation, field_dimensions, hard_margin, area):
    """How far from the start tokens may be. With an area it grows evenly from close to the start at width 1 to the whole
    field at MAX_WIDTH. Without one it is the leash the other AI patterns use."""
    if area is None:
        return agc.leash_metrics(width, size, field_drift_compensation, field_dimensions, hard_margin)["hard_leash"]
    left, bottom, right, top = area
    whole_field = math.hypot(max(-left, right), max(-bottom, top))
    nearest = min(5.0 + (0.35 * size), whole_field)
    return nearest + (whole_field - nearest) * min(max(width - 1, 0) / (MAX_WIDTH - 1), 1.0)
