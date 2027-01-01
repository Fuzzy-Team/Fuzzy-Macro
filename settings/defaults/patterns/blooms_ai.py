"""
Pattern: BloomsAI
Description: Finds blooms, waits for them to pop, then sweeps around them to collect petals.
Best for: Petal-focused gathering using bloom detection.
Width: Expands the leash radius and the idle patrol square.
Size: Scales each movement step so the pattern still respects the GUI controls.

Requirements:
- pyobjc-framework-CoreML
- opencv-python
- numpy
- mss or Pillow
- bloom_detection_standard.mlmodelc/.onnx, bloom_detection_light.mlmodelc/.onnx, or bloom_detection_mini.mlmodelc/.onnx
- sprinkler_detection_standard.mlmodelc or sprinkler_detection_standard.onnx

- Version 2.4
"""

import math
import re
import threading
import time

from modules.misc import ai_gather_common as agc

MODEL_DIR = agc.MODEL_DIR
SPRINKLER_CONFIDENCE_THRESHOLD = 0.6
SPRINKLER_SOFT_CONFIDENCE_THRESHOLD = 0.35
RUNTIME_VERSION = 46
MIN_TOKEN_DISTANCE = 0.3
MAX_SPRINKLER_DISTANCE = 10.0
DEBUG_MODE = False
RECORD_VIDEO = False
RECORD_VIDEO_FPS = 12.0
CONTINUOUS_SCAN_INTERVAL = 0.08
FEED_READ_INTERVAL = 3.0
FEED_LINE_LIFETIME = 6.0
PETALS_PER_READ = 3
PETAL_FEED_LINE = re.compile(r"\+\s*(\d[\d,.]*)\s*hon\w*\s*\(\s*from\s+(\w+)\s+bloom\s*pet")
CONTINUOUS_MIN_REPLAN_DISTANCE = 0.08
TARGET_LOCK_LOST_TIMEOUT = 0.9
TARGET_LOCK_SWITCH_SCORE_MULTIPLIER = 2.25
TARGET_LOCK_SWITCH_DISTANCE = 1.25
BLOOM_APPROACH_STEP = 3.0
ANCHOR_SETTLE_TIME = 0.3
ANCHOR_REFRESH_INTERVAL = 0.35
ANCHOR_MAX_PASSIVE_DISTANCE = 8.0
LEASH_HARD_MARGIN = 2.5
BLOOM_LABEL = "Bloom"
PETAL_ORBIT_RADIUS = 2.3
PETAL_ORBIT_DURATION = 2.0
# Petals are gone about 1.6 s after the pop, and a bloom this close is not missed by the model.
BLOOM_POPPED_TIMEOUT = 0.3
PETAL_ORBIT_CORNERS = 6
PETAL_ORBIT_MIN_RADIUS = 1.0
BLOOM_MAX_DISTANCE = 20.0
BLOOM_EDGE_MARGIN = 1.0
BLOOM_SETTLE_DISTANCE = 0.25
BLOOM_MIN_CONFIDENCE = 0.50
BLOOM_SPRINKLER_ANCHOR_INTERVAL = 0.35
TILES_PER_FLOWER = 3.908 / 4.0
# The start spot can be a couple of tiles off the middle. A bloom is always on its field, so reach that much further for one.
FIELD_LANDING_ERROR = 1.5
BLOOM_FORCE_ANCHOR_DISTANCE = 4.0
BLOOM_CONTACT_DEAD_ZONE = 0.5
BLOOM_CONTACT_MAX_MOVE = 0.3
BLOOM_CONTACT_MOVE_COOLDOWN = 0.25
BLOOM_CONTACT_CONFIRMATIONS = 3
BLOOM_CONTACT_MAX_TOTAL_MOVE = 1.2
BLOOM_WORK_TIMEOUT = 2.0
IDLE_SQUARE_SIDE = 1.2
IDLE_SPRINKLER_NEAR = 0.85
IDLE_RETURN_STEP = 1.35
IDLE_PATROL_MAX_SIDES = 4
IDLE_SPRINKLER_MAX_AGE = 1.25
BLOOM_MODEL_VARIANTS = {
    "standard": (
        "Standard",
        "bloom_detection_standard.mlmodelc",
        "bloom_detection_standard.onnx",
        960,
        "var_1555",
    ),
    "light": (
        "Light",
        "bloom_detection_light.mlmodelc",
        "bloom_detection_light.onnx",
        768,
        "var_1444",
    ),
    "mini": (
        "Mini",
        "bloom_detection_mini.mlmodelc",
        "bloom_detection_mini.onnx",
        512,
        "var_1440",
    ),
}

# The Bloom-only model emits class 0.
LABELS_BLOOMS = {
    0: BLOOM_LABEL,
}

IGNORED_TOKENS = set()
_DEBUG_LOG_TIMES = {}


(
    SPRINKLER_CONFIDENCE_THRESHOLD,
    MAX_SPRINKLER_DISTANCE,
    TARGET_SPRINKLER_LABEL,
    FIELD_DRIFT_COMPENSATION,
    FIELD_DIMENSIONS,
    USE_SPRINKLER_MODEL_FOR_DRIFT_COMPENSATION,
    CAPTURE_BACKEND,
    DEBUG_MODE,
    RECORD_VIDEO,
    RECORD_VIDEO_FPS,
) = agc.common_pattern_settings(
    globals(),
    SPRINKLER_CONFIDENCE_THRESHOLD,
    MAX_SPRINKLER_DISTANCE,
    DEBUG_MODE,
    RECORD_VIDEO,
    RECORD_VIDEO_FPS,
)
# The field's real size in flowers, (forward, right), when the macro knows it.
FIELD_SIZE = globals().get("pattern_field_size") if FIELD_DRIFT_COMPENSATION else None
LEASH_SIZE = FIELD_SIZE or FIELD_DIMENSIONS
LIVE_OVERLAY = agc.coerce_bool(globals().get("pattern_live_overlay"), False)
MIN_TOKEN_DISTANCE = agc.coerce_float(globals().get("pattern_min_token_distance"), MIN_TOKEN_DISTANCE)
BLOOM_MODEL_SELECTION = agc.coerce_text(
    globals().get("pattern_blooms_ai_model"),
    "Standard",
).strip().lower()
if BLOOM_MODEL_SELECTION not in BLOOM_MODEL_VARIANTS:
    BLOOM_MODEL_SELECTION = "standard"
IGNORED_TOKENS = agc.ignored_token_names(globals().get("pattern_ignored_tokens"), IGNORED_TOKENS)
# BloomsAI exists specifically to target blooms. Field token-ranking defaults may
# ignore Bloom for normal gathering, but that setting must never apply here.
IGNORED_TOKENS.discard(BLOOM_LABEL)


size, width = agc.parse_size_and_width(size, sizeword, width)


def _debug_log(message, min_interval=0.0, key=None):
    agc.debug_log("blooms_ai", message, DEBUG_MODE, min_interval=min_interval, key=key, log_times=_DEBUG_LOG_TIMES)


def _runtime_state():
    return agc.get_runtime_state(self, "_blooms_ai_state", "_BLOOMS_AI_STATE", globals())


def _sprinkler_kwargs():
    return {
        "confidence_threshold": SPRINKLER_CONFIDENCE_THRESHOLD,
        "soft_confidence_threshold": SPRINKLER_SOFT_CONFIDENCE_THRESHOLD,
        "max_distance": MAX_SPRINKLER_DISTANCE,
        "target_label": TARGET_SPRINKLER_LABEL,
    }


def _anchor_kwargs():
    return {
        "field_drift_compensation": FIELD_DRIFT_COMPENSATION,
        "use_sprinkler_model": USE_SPRINKLER_MODEL_FOR_DRIFT_COMPENSATION,
        "anchor_refresh_interval": ANCHOR_REFRESH_INTERVAL,
        "max_passive_distance": ANCHOR_MAX_PASSIVE_DISTANCE,
        "confidence_threshold": SPRINKLER_CONFIDENCE_THRESHOLD,
        "soft_confidence_threshold": SPRINKLER_SOFT_CONFIDENCE_THRESHOLD,
        "max_distance": MAX_SPRINKLER_DISTANCE,
        "target_label": TARGET_SPRINKLER_LABEL,
        "debug_log_fn": _debug_log,
    }


def _petal_feed_loop(counts, stop_event):
    """Estimates petals caught from the honey feed. The feed keeps one line per petal colour
    ("+21,300 Honey (from Blue Bloom Petal)") and raises its amount as each petal lands, so a rise
    is at least one more petal. Petals are worth very different amounts, so a rise only counts as
    several petals when it's at least 1.5x the last petal, and as no more than PETALS_PER_READ.
    A colour that left the feed, or comes back lower, is a new bloom. Reads once more after the
    stop so petals from the last few seconds are counted."""
    tracked = {}
    while True:
        stopping = stop_event.wait(FEED_READ_INTERVAL)
        now = time.time()
        lines = {}
        for amount, colour in PETAL_FEED_LINE.findall(self.readBlueText()):
            lines[colour] = max(lines.get(colour, 0), int(re.sub(r"\D", "", amount)))
        for colour, amount in lines.items():
            last_amount, last_seen, per_petal = tracked.get(colour, (0, 0.0, 0))
            if now - last_seen > FEED_LINE_LIFETIME or amount < last_amount:
                counts["blooms"] += 1
                last_amount, per_petal = 0, 0
            rise = amount - last_amount
            if rise > 0:
                petals = min(PETALS_PER_READ, max(1, int(rise / (per_petal * 1.5)))) if per_petal else 1
                counts["petals"] += petals
                per_petal = rise / petals
            tracked[colour] = (max(amount, last_amount), now, per_petal)
        if stopping:
            return


def _stop_petal_feed(runtime):
    """Signals the feed reader before the runtime is cleared, since the clear loses its stop event."""
    stop_event = runtime.get("petal_feed_stop")
    if stop_event is not None:
        stop_event.set()


def _ensure_petal_counter(runtime):
    thread = runtime.get("petal_feed_thread")
    if thread is not None and thread.is_alive():
        return
    # Each gather gets its own totals, so a read that outlives the gather can't add to the next one.
    counts = {"blooms": 0, "petals": 0}
    stop_event = threading.Event()
    thread = threading.Thread(target=_petal_feed_loop, args=(counts, stop_event), daemon=True)
    runtime["petal_counts"] = counts
    runtime["petal_feed_stop"] = stop_event
    runtime["petal_feed_thread"] = thread
    thread.start()


def onGatherEnd():
    runtime = _runtime_state()
    stop_event = runtime.pop("petal_feed_stop", None)
    if stop_event is not None:
        stop_event.set()
    thread = runtime.pop("petal_feed_thread", None)
    if thread is not None:
        thread.join(timeout=2.0)
    counts = runtime.pop("petal_counts", None) or {"blooms": 0, "petals": 0}
    agc.shutdown_runtime(runtime, _debug_log)
    if counts["blooms"]:
        self.logger.webhook("", f"Blooms AI: caught about {counts['petals']} petals from {counts['blooms']} blooms", "light blue")


def _record_debug_frame(runtime, frame, detections, target):
    if not agc.prepare_recording(runtime, frame, "blooms_ai", RECORD_VIDEO, RECORD_VIDEO_FPS, _debug_log):
        return

    now = time.time()
    overlay = agc.recording_overlay_base(
        runtime, target, TARGET_SPRINKLER_LABEL, FIELD_DRIFT_COMPENSATION, USE_SPRINKLER_MODEL_FOR_DRIFT_COMPENSATION
    )
    overlay.update({
        "detections": list(detections),
        "raw_detection_count": len(detections),
        "bloom_mode": runtime.get("bloom_mode", "patrol"),
        "active_bloom": dict(runtime.get("active_bloom", {})) if isinstance(runtime.get("active_bloom"), dict) else None,
        "bloom_contact_distance": runtime.get("bloom_contact_distance", 0.0),
        "petal_orbit_center": tuple(runtime["petal_orbit_center"]) if isinstance(runtime.get("petal_orbit_center"), (tuple, list)) else None,
        "petal_orbit_deadline": runtime.get("petal_orbit_deadline", 0.0),
        "petal_orbit_index": runtime.get("petal_orbit_index"),
        "petal_counts": dict(runtime.get("petal_counts") or {}),
        "updated_at": now,
    })
    runtime["latest_recording_overlay"] = overlay


def _annotate_recording_frame(runtime, frame):
    annotated = agc.bgr_frame(frame)

    overlay = runtime.get("latest_recording_overlay", {})
    detections = overlay.get("detections", [])
    agc.draw_detection_boxes(annotated, runtime, detections, overlay.get("target"), LABELS_BLOOMS, IGNORED_TOKENS)

    agc.draw_sprinkler_box(annotated, overlay.get("sprinkler") or {})

    status_lines = agc.base_status_lines(
        overlay,
        f"mode={overlay.get('bloom_mode', 'patrol')} blooms={len(detections)} candidates={overlay.get('candidate_count', 0)} pos=({overlay.get('current_x', 0.0):.2f},{overlay.get('current_y', 0.0):.2f}) moves={overlay.get('movement_count', 0)}",
    )
    active_bloom = overlay.get("active_bloom") or {}
    if active_bloom:
        status_lines.append(
            f"active_bloom=({active_bloom.get('tx', 0.0):.2f},{active_bloom.get('ty', 0.0):.2f}) contact={overlay.get('bloom_contact_distance', 0.0):.2f}/{BLOOM_CONTACT_MAX_TOTAL_MOVE:.2f}"
        )
    petal_counts = overlay.get("petal_counts") or {}
    status_lines.append(f"petal blooms={petal_counts.get('blooms', 0)} petals={petal_counts.get('petals', 0)}")
    orbit_center = overlay.get("petal_orbit_center")
    if isinstance(orbit_center, (tuple, list)) and len(orbit_center) == 2:
        seconds_left = max(0.0, float(overlay.get("petal_orbit_deadline", 0.0)) - time.time())
        status_lines.append(
            f"petal_orbit=({orbit_center[0]:.2f},{orbit_center[1]:.2f}) corner={int(overlay.get('petal_orbit_index') or 0) + 1} left={seconds_left:.1f}s"
        )
    agc.draw_status_and_timing(annotated, status_lines, overlay)
    return annotated


def _scan_tokens_once(runtime):
    stop_event = runtime.get("scanner_stop_event")
    # Revision and walk state are read before the frame is requested: a walk that
    # starts or ends while the frame is awaited must discard the scan, while a
    # sprinkler anchor correction (which moves the tracked pose, not the camera) must not.
    movement_revision = int(runtime.get("movement_revision", 0))
    scan_movement_active = bool(runtime.get("movement_active"))
    detection_start = time.time()
    screenshot_start = time.time()
    frame = agc.next_scan_frame(runtime, CONTINUOUS_SCAN_INTERVAL)
    screenshot_elapsed = time.time() - screenshot_start
    preprocess_start = time.time()
    if runtime.get("bloom_model_kind") == "opencv_onnx":
        image, transform = agc.preprocess_petal_onnx_image(
            frame,
            runtime["bloom_input_width"],
            runtime["bloom_input_height"],
        )
    else:
        image, transform = agc.preprocess_petal_image(
            frame,
            runtime["bloom_input_width"],
            runtime["bloom_input_height"],
        )
    preprocess_elapsed = time.time() - preprocess_start
    inference_start = time.time()
    output = agc.run_model(runtime, "bloom", image)
    inference_elapsed = time.time() - inference_start
    postprocess_start = time.time()
    # Idle sprinkler patrol keeps walking while watching for blooms, so allow
    # bloom publishes during that movement so the square can abort instantly.
    idle_patrol = bool(runtime.get("idle_patrol_active"))
    scan_stale = (not idle_patrol) and (
        runtime.get("movement_active")
        or int(runtime.get("movement_revision", 0)) != movement_revision
    )
    detections = _process_bloom_detections(
        runtime,
        output,
        transform,
    )
    postprocess_elapsed = time.time() - postprocess_start
    # A scan that outlived its scanner being stopped must not store a target for the next gather.
    if agc.scan_stopped(stop_event):
        return detections, None
    scoring_start = time.time()
    previous_candidate_count = runtime.get("last_candidate_count", 0)
    previous_rejected_tokens = runtime.get("last_rejected_tokens", [])
    # Scoring reads the live pose, as on base; the anchor retry updates that pose
    # before it re-scores, so the second call sees the correction.
    target = agc.best_target_with_anchor_retry(runtime, detections, _find_best_token, _anchor_kwargs())
    scoring_elapsed = time.time() - scoring_start
    total_elapsed = time.time() - detection_start

    agc.record_scan_timing(
        runtime, _debug_log, screenshot_elapsed, preprocess_elapsed, inference_elapsed,
        postprocess_elapsed, scoring_elapsed, total_elapsed,
    )
    _record_debug_frame(runtime, frame, detections, target)
    agc.publish_live_overlay(runtime, LIVE_OVERLAY, detections, target, LABELS_BLOOMS, IGNORED_TOKENS)

    # Discard only scans a walk touched: one already running when the scan started,
    # one running at publish, or one whose revision changed. An anchor correction
    # moves the tracked pose without moving the camera, so the frame stays valid.
    if not idle_patrol and (
        scan_movement_active
        or runtime.get("movement_active")
        or int(runtime.get("movement_revision", 0)) != movement_revision
    ):
        scan_stale = True

    if scan_stale:
        runtime["last_candidate_count"] = previous_candidate_count
        runtime["last_rejected_tokens"] = previous_rejected_tokens
        runtime["latest_bloom_candidates"] = []
        return runtime.get("latest_detections", []), runtime.get("latest_target")

    now = time.time()
    with agc.scan_lock_for(runtime):
        if agc.scan_stopped(stop_event):
            return detections, runtime.get("latest_target")
        runtime["latest_detections"] = detections
        runtime["latest_target"] = target
        runtime["latest_scan_time"] = now
        runtime["movement_requires_fresh_scan"] = False

    return detections, target


def _token_metrics():
    metrics = agc.leash_metrics(width, size, FIELD_DRIFT_COMPENSATION, FIELD_DIMENSIONS, LEASH_HARD_MARGIN)
    if FIELD_SIZE:
        radius = min(FIELD_SIZE) * TILES_PER_FLOWER / 2.0 + FIELD_LANDING_ERROR
        metrics.update(max_leash=radius, hard_leash=radius, soft_leash=radius * 0.625, field_bounded=True)
    metrics["max_consider"] = max(BLOOM_MAX_DISTANCE, metrics["max_leash"] + 1.0)
    return metrics


def _leash_distance(x, y):
    """Distance from the leash origin with each axis scaled by the field's half size on that axis,
    so the narrow side counts one-for-one and a long field lets the character roam along its length.
    Fields are rectangles, so the larger axis decides and the corners stay reachable.
    LEASH_SIZE is (forward, right)."""
    try:
        forward, right = (float(value) for value in LEASH_SIZE)
        narrow = min(forward, right)
        if narrow <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return math.hypot(x, y)
    return max(abs(x) * narrow / right, abs(y) * narrow / forward)


def _field_center(runtime):
    """Field centre in the pattern frame, (right, up) tiles, or (0,0) when it is unknown.
    Returning the old start origin on missing or malformed data keeps the old box exactly."""
    if not FIELD_DRIFT_COMPENSATION:
        return (0.0, 0.0)
    dimensions = runtime.get("field_dimensions")
    center = runtime.get("field_center")
    if not (
        isinstance(dimensions, (list, tuple))
        and len(dimensions) >= 2
        and isinstance(center, (list, tuple))
        and len(center) >= 2
    ):
        return (0.0, 0.0)
    forward = agc.coerce_float(dimensions[0], 0.0)
    right = agc.coerce_float(dimensions[1], 0.0)
    center_x = agc.coerce_float(center[0], float("nan"))
    center_y = agc.coerce_float(center[1], float("nan"))
    if forward <= 0 or right <= 0 or not all(
        math.isfinite(value) for value in (forward, right, center_x, center_y)
    ):
        return (0.0, 0.0)
    # Normalise -0.0 so the Center-start box keeps exactly the old zero origin.
    return (center_x + 0.0, center_y + 0.0)


def _ring_contains(x, y, center_x, center_y, radius, corners):
    """True when (x, y) is inside or on the regular polygon of the ring.
    Cross products against each edge so a flower the ring passes through still counts;
    a flower beyond a side does not."""
    for index in range(corners):
        angle = 2.0 * math.pi * index / corners
        next_angle = 2.0 * math.pi * (index + 1) / corners
        edge_x = radius * (math.cos(next_angle) - math.cos(angle))
        edge_y = radius * (math.sin(next_angle) - math.sin(angle))
        point_x = x - center_x - radius * math.cos(angle)
        point_y = y - center_y - radius * math.sin(angle)
        if edge_x * point_y - edge_y * point_x < -1e-9:
            return False
    return True


def _find_best_token(runtime, detections):
    scan_time = time.time()
    metrics = _token_metrics()
    current_x = runtime["current_x"]
    current_y = runtime["current_y"]
    field_center_x, field_center_y = _field_center(runtime)
    current_dist = _leash_distance(current_x - field_center_x, current_y - field_center_y)
    candidates = []
    visible_blooms = []
    rejected = []
    def record_rejected(item):
        if len(rejected) < 8:
            rejected.append(item)

    for box, class_id, confidence in detections:
        token_name = LABELS_BLOOMS[class_id]

        x1, y1, x2, y2 = box
        center_x, center_y = agc.model_point_to_capture(runtime, (x1 + x2) / 2.0, (y1 + y2) / 2.0)
        tx, ty = agc.relative_distance(center_x, center_y, runtime["homography"])
        distance = math.hypot(tx, ty)
        future_x = current_x + tx
        future_y = current_y + ty
        bloom = {
            "name": token_name,
            "box": box,
            "tx": tx,
            "ty": ty,
            "future_x": future_x,
            "future_y": future_y,
            "score": 0.0,
            "confidence": confidence,
            "seen_at": scan_time,
            "pose": (current_x, current_y),
        }
        visible_blooms.append(bloom)

        if distance < MIN_TOKEN_DISTANCE:
            record_rejected({"name": token_name, "reason": "too_close", "confidence": confidence, "distance": distance, "tx": tx, "ty": ty})
            continue
        if distance > metrics["max_consider"]:
            record_rejected({"name": token_name, "reason": "too_far", "confidence": confidence, "distance": distance, "tx": tx, "ty": ty})
            continue

        future_dist = _leash_distance(future_x - field_center_x, future_y - field_center_y)
        # Walks run long under haste, so skip blooms the approach could carry off the field.
        # A field-bounded leash already holds back a fifth of the field for that.
        edge_margin = 0.0 if metrics["field_bounded"] else min(BLOOM_EDGE_MARGIN, 0.2 * metrics["hard_leash"])
        if future_dist > metrics["hard_leash"] - edge_margin:
            record_rejected({"name": token_name, "reason": "hard_leash", "confidence": confidence, "distance": distance, "future_dist": future_dist, "tx": tx, "ty": ty})
            continue
        proximity = 1.0 / (0.3 + distance) ** metrics["proximity_exp"]
        home_bonus = 1.0 / (0.25 + future_dist) ** 0.2
        if current_dist > metrics["soft_leash"] and future_dist > current_dist:
            home_bonus *= metrics["leash_edge_penalty"]
        if future_dist > metrics["max_leash"]:
            home_bonus *= metrics["outside_leash_penalty"]
        score = proximity * home_bonus * (0.8 + confidence)
        candidates.append({**bloom, "score": score})

    runtime["last_candidate_count"] = len(candidates)
    runtime["last_rejected_tokens"] = rejected
    runtime["latest_bloom_candidates"] = visible_blooms
    return max(candidates, key=lambda item: item["score"], default=None)


class _WalkKeys:
    """The keyboard, with each walk shortened by the time its keys are down but not counted.

    Sending a key takes about 10 ms on macOS, and a diagonal sends several while a key is
    already down. Uncounted, every step runs about half a tile long and the position drifts."""

    def __init__(self, keyboard):
        self._keyboard = keyboard
        self._down = []
        self._since = 0.0
        self._event = 0.0

    def __getattr__(self, name):
        return getattr(self._keyboard, name)

    def keyDown(self, key, pause=True):
        if not self._down:
            # The first read after a rest waits on the screen, so do it before the walk starts.
            self._keyboard.currentSpeed()
        self._down.append(key)
        self._keyboard.keyDown(key, pause)
        if len(self._down) == 1:
            self._since = time.perf_counter()

    def keyUp(self, key, pause=True):
        # The first call releases every key, in the order they were pressed, so both keys of a
        # diagonal are down for equally long. A key that fails to release gets a second try.
        error = None
        for held in self._down * 2:
            if held not in self._down:
                continue
            started = time.perf_counter()
            try:
                self._keyboard.keyUp(held, pause)
                self._down.remove(held)
            except Exception as exc:
                error = exc
            self._event = min(time.perf_counter() - started, 0.03)
        if self._down:
            raise error

    def tileWait(self, tiles, *args, **kwargs):
        # Pressing and releasing each cost part of a key event outside the timed walk.
        uncounted = time.perf_counter() - self._since + self._event
        head = uncounted * self._keyboard.currentSpeed() / 4.0
        return self._keyboard.tileWait(max(tiles - head, 0.05), *args, **kwargs)


walk_keys = _WalkKeys(getattr(self, "keyboard", None))


def _execute_movement(tx, ty):
    magnitude = math.hypot(tx, ty)
    if magnitude <= 0.001:
        return False

    runtime = _runtime_state()
    runtime["movement_revision"] = int(runtime.get("movement_revision", 0)) + 1
    moved = agc.walk_tracked(runtime, walk_keys, tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey)
    runtime["last_move_end"] = time.time()

    if moved:
        with agc.scan_lock_for(runtime):
            runtime["latest_target"] = None
            runtime["latest_bloom_candidates"] = []
            runtime["latest_scan_time"] = 0.0
            runtime["movement_requires_fresh_scan"] = True

    return moved


def _execute_movement_to_target(tx, ty):
    return agc.move_if_far_enough(tx, ty, CONTINUOUS_MIN_REPLAN_DISTANCE, _execute_movement)


def _idle_square_side():
    return max(0.7, min(2.0, IDLE_SQUARE_SIDE + (0.15 * max(size - 1.0, 0.0)) + (0.1 * max(width - 1, 0))))


def _idle_square_sides(side):
    """Relative axis-aligned sides. No inward correction — the loop itself keeps alignment."""
    return (
        (side, 0.0),
        (0.0, side),
        (-side, 0.0),
        (0.0, -side),
    )


def _bloom_seen_for_patrol(runtime):
    target = agc.latest_target(runtime)
    return isinstance(target, dict) and target.get("name") == BLOOM_LABEL


def _latest_sprinkler_offset(runtime):
    """Return (tx, ty, distance) toward a recently seen sprinkler, or None."""
    detection = runtime.get("last_sprinkler_detection")
    if not isinstance(detection, dict) or not detection:
        return None
    age = time.time() - float(detection.get("time", 0.0))
    if age > IDLE_SPRINKLER_MAX_AGE:
        return None
    tx = float(detection.get("tx", 0.0))
    ty = float(detection.get("ty", 0.0))
    distance = float(detection.get("distance", math.hypot(tx, ty)))
    if distance <= 0.001:
        return None
    return tx, ty, distance


def _execute_interruptible_patrol_move(runtime, tx, ty):
    magnitude = math.hypot(tx, ty)
    if magnitude <= 0.001:
        return False, False

    runtime["movement_revision"] = int(runtime.get("movement_revision", 0)) + 1
    runtime["movement_active"] = True
    moved_x = 0.0
    moved_y = 0.0
    interrupted = False
    try:
        moved_x, moved_y, interrupted = agc.interruptible_movement(
            walk_keys,
            tx,
            ty,
            tcfbkey,
            afcfbkey,
            tclrkey,
            afclrkey,
            should_stop=lambda: _bloom_seen_for_patrol(runtime),
        )
        if abs(moved_x) > 1e-9 or abs(moved_y) > 1e-9:
            runtime["current_x"] += moved_x
            runtime["current_y"] += moved_y
            runtime["movement_count"] += 1
    finally:
        runtime["movement_active"] = False
        runtime["last_move_end"] = time.time()

    if abs(moved_x) > 1e-9 or abs(moved_y) > 1e-9:
        with agc.scan_lock_for(runtime):
            if interrupted:
                # Keep bloom detections so the next tick can chase immediately.
                runtime["movement_requires_fresh_scan"] = False
            else:
                runtime["latest_target"] = None
                runtime["latest_bloom_candidates"] = []
                runtime["latest_scan_time"] = 0.0
                runtime["movement_requires_fresh_scan"] = True

    return (abs(moved_x) > 1e-9 or abs(moved_y) > 1e-9), interrupted


def _walk_toward_sprinkler_if_far(runtime, side):
    """If the sprinkler is visible/known and far away, walk toward it. Returns (handled, interrupted)."""
    sprinkler = _latest_sprinkler_offset(runtime)
    if sprinkler is not None:
        sx, sy, sdist = sprinkler
        if sdist > IDLE_SPRINKLER_NEAR:
            step = min(IDLE_RETURN_STEP, sdist)
            scale = step / sdist
            tx, ty = sx * scale, sy * scale
            _debug_log(
                f"patrol walking to sprinkler move=({tx:.2f},{ty:.2f}) distance={sdist:.2f}",
                min_interval=0.25,
                key="idle_return",
            )
            moved, interrupted = _execute_interruptible_patrol_move(runtime, tx, ty)
            return True, interrupted or moved

    current_x = float(runtime.get("current_x", 0.0))
    current_y = float(runtime.get("current_y", 0.0))
    home_dist = math.hypot(current_x, current_y)
    if home_dist > max(IDLE_SPRINKLER_NEAR, side * 0.75):
        step = min(IDLE_RETURN_STEP, home_dist)
        scale = step / home_dist
        tx, ty = -current_x * scale, -current_y * scale
        _debug_log(
            f"patrol returning toward sprinkler origin move=({tx:.2f},{ty:.2f}) distance={home_dist:.2f}",
            min_interval=0.25,
            key="idle_return",
        )
        moved, interrupted = _execute_interruptible_patrol_move(runtime, tx, ty)
        return True, interrupted or moved

    return False, False


def _execute_sprinkler_patrol(runtime):
    """Walk to the sprinkler when far, then box-walk around it until a bloom appears."""
    if runtime.get("movement_requires_fresh_scan") and not runtime.get("idle_patrol_active"):
        return False

    side = _idle_square_side()
    sides = _idle_square_sides(side)
    runtime["idle_patrol_active"] = True
    moved_any = False
    try:
        if _bloom_seen_for_patrol(runtime):
            return False

        handled, result = _walk_toward_sprinkler_if_far(runtime, side)
        if handled:
            return result

        square_index = int(runtime.get("idle_square_index", 0)) % len(sides)
        for _ in range(IDLE_PATROL_MAX_SIDES):
            if _bloom_seen_for_patrol(runtime):
                _debug_log("sprinkler patrol interrupted by bloom", min_interval=0.1, key="idle_interrupt")
                return True

            # If we drift away mid-lap, walk back toward the sprinkler before continuing.
            handled, result = _walk_toward_sprinkler_if_far(runtime, side)
            if handled:
                moved_any = moved_any or result
                if _bloom_seen_for_patrol(runtime):
                    return True
                continue

            tx, ty = sides[square_index]
            _debug_log(
                f"sprinkler patrol square side={square_index + 1}/{len(sides)} "
                f"move=({tx:.2f},{ty:.2f}) side={side:.2f}",
                min_interval=0.25,
                key="idle_square",
            )
            moved, interrupted = _execute_interruptible_patrol_move(runtime, tx, ty)
            moved_any = moved_any or moved
            if interrupted:
                _debug_log("sprinkler patrol interrupted by bloom", min_interval=0.1, key="idle_interrupt")
                runtime["idle_square_index"] = square_index
                return True

            square_index = (square_index + 1) % len(sides)
            runtime["idle_square_index"] = square_index

        return moved_any
    finally:
        runtime["idle_patrol_active"] = False


def _placed(runtime, bloom):
    """The bloom, moved along with any correction of the tracked position since its pose.
    A walk is not a correction, so it has to update the pose."""
    pose = (float(runtime.get("current_x", 0.0)), float(runtime.get("current_y", 0.0)))
    old_x, old_y = bloom.get("pose") or pose
    return {**agc.shift_target_dict(bloom, pose[0] - old_x, pose[1] - old_y), "pose": pose}


def _active_bloom_detection(runtime):
    if runtime.get("movement_requires_fresh_scan"):
        return None

    active = runtime.get("active_bloom")
    if not isinstance(active, dict):
        return None
    active = runtime["active_bloom"] = _placed(runtime, active)
    candidates = runtime.get("latest_bloom_candidates", [])
    for candidate in candidates if isinstance(candidates, list) else []:
        candidate = _placed(runtime, candidate)
        if agc.same_token_candidate(active, candidate, TARGET_LOCK_SWITCH_DISTANCE):
            runtime["active_bloom"] = dict(candidate)
            return dict(candidate)
    return None


def _reached_bloom(runtime, target):
    """Close enough for the petals to land around the character. A lost target can still be far away."""
    return math.hypot(
        float(target["future_x"]) - runtime["current_x"], float(target["future_y"]) - runtime["current_y"]
    ) <= PETAL_ORBIT_RADIUS


def _start_bloom_work(runtime, target):
    runtime["bloom_mode"] = "work"
    runtime["active_bloom"] = {**target, "pose": (runtime["current_x"], runtime["current_y"])}
    runtime["bloom_work_started"] = time.time()
    # A bloom that popped during the approach was last seen before now.
    runtime["bloom_last_visible_time"] = float(target.get("seen_at") or time.time())
    runtime["bloom_contact_vector"] = None
    runtime["bloom_contact_confirmations"] = 0
    runtime["bloom_contact_last_seen_at"] = 0.0
    runtime["bloom_contact_last_move_time"] = 0.0
    runtime["bloom_contact_distance"] = 0.0
    agc.clear_locked_target(runtime)


def _resync_anchor(runtime):
    """Re-measure the position from the sprinkler once the character has stopped."""
    time.sleep(0.1)
    return agc.refresh_sprinkler_anchor(runtime, force=True, **_anchor_kwargs())


def _start_petal_orbit(runtime):
    active_bloom = runtime.get("active_bloom")
    if not isinstance(active_bloom, dict):
        return False
    active_bloom = _placed(runtime, active_bloom)
    runtime["bloom_mode"] = "orbit"
    runtime["petal_orbit_center"] = (
        agc.coerce_float(active_bloom.get("future_x"), float(runtime.get("current_x", 0.0))),
        agc.coerce_float(active_bloom.get("future_y"), float(runtime.get("current_y", 0.0))),
    )
    runtime["petal_orbit_deadline"] = time.time() + PETAL_ORBIT_DURATION
    runtime["petal_orbit_index"] = None
    runtime["active_bloom"] = None
    agc.clear_locked_target(runtime)
    return True


def _finish_petal_orbit(runtime):
    runtime["bloom_mode"] = "patrol"
    runtime["active_bloom"] = None
    runtime["petal_orbit_center"] = None
    runtime["petal_orbit_deadline"] = 0.0
    runtime["petal_orbit_index"] = None
    agc.clear_locked_target(runtime)
    _resync_anchor(runtime)


def _execute_petal_orbit(runtime):
    if time.time() >= float(runtime.get("petal_orbit_deadline", 0.0)):
        _finish_petal_orbit(runtime)
        return True

    field_center_x, field_center_y = _field_center(runtime)
    center = runtime.get("petal_orbit_center")
    if isinstance(center, (tuple, list)) and len(center) == 2:
        center_x = agc.coerce_float(center[0], float("nan"))
        center_y = agc.coerce_float(center[1], float("nan"))
        if math.isfinite(center_x) and math.isfinite(center_y):
            center = (center_x - field_center_x, center_y - field_center_y)
    if not isinstance(center, (tuple, list)) or len(center) != 2:
        _finish_petal_orbit(runtime)
        return True

    # Use the same reserved field boundary as the approach. Clip each axis so
    # a bloom near one edge can still be swept along the other axis.
    max_radius = _token_metrics()["hard_leash"]
    try:
        forward, right = (float(value) for value in LEASH_SIZE)
        narrow = min(forward, right)
        if narrow <= 0:
            raise ValueError
        max_x, max_y = max_radius * right / narrow, max_radius * forward / narrow
    except (TypeError, ValueError):
        max_x = max_y = None
    if max_x is not None and FIELD_SIZE:
        # Stay on the field even when the start spot was off the middle, stretched only as far as the bloom itself.
        max_x = max(right * TILES_PER_FLOWER / 2.0 - FIELD_LANDING_ERROR, abs(center[0]))
        max_y = max(forward * TILES_PER_FLOWER / 2.0 - FIELD_LANDING_ERROR, abs(center[1]))

    corners = PETAL_ORBIT_CORNERS
    # Fit the six corners inside the leash instead of clipping them onto it:
    # shift the centre inward, and shrink only when the leash is narrower than
    # the ring. Corners stay distinct because nothing is clipped. A leash too
    # small for PETAL_ORBIT_MIN_RADIUS keeps the old radius and clip below.
    radius = PETAL_ORBIT_RADIUS
    orbit_x, orbit_y = float(center[0]), float(center[1])
    if max_x is not None:
        fit_radius = min(radius, max_x, max_y / math.sin(2.0 * math.pi / corners))
        if fit_radius >= PETAL_ORBIT_MIN_RADIUS:
            fit_y = fit_radius * math.sin(2.0 * math.pi / corners)
            fitted_x = max(-(max_x - fit_radius), min(max_x - fit_radius, orbit_x))
            fitted_y = max(-(max_y - fit_y), min(max_y - fit_y, orbit_y))
            # In the leash corner triangles no in-leash ring can hold the flower,
            # and the clipped ring still passes through it where the fitted one
            # can sit over a tile away; keep the clipped ring there.
            if _ring_contains(center[0], center[1], fitted_x, fitted_y, fit_radius, corners):
                radius, orbit_x, orbit_y = fit_radius, fitted_x, fitted_y
    # The first lap must reach all six corners even if a slow walk pushes it
    # past the deadline; later laps keep the original time guard.
    lap = 0
    while lap == 0 or time.time() < float(runtime.get("petal_orbit_deadline", 0.0)):
        points = []
        for index in range(corners):
            angle = 2.0 * math.pi * index / corners
            point_x = orbit_x + radius * math.cos(angle)
            point_y = orbit_y + radius * math.sin(angle)
            if max_x is not None:
                point_x = max(-max_x, min(max_x, point_x))
                point_y = max(-max_y, min(max_y, point_y))
            else:
                point_radius = _leash_distance(point_x, point_y)
                if point_radius > max_radius:
                    point_x *= max_radius / point_radius
                    point_y *= max_radius / point_radius
            points.append((point_x, point_y))
        start = min(
            range(corners),
            key=lambda index: math.hypot(
                points[index][0] + field_center_x - float(runtime.get("current_x", 0.0)),
                points[index][1] + field_center_y - float(runtime.get("current_y", 0.0)),
            ),
        )
        executed = 0
        first_lap = lap == 0
        for step in range(corners):
            if not first_lap and time.time() >= float(runtime.get("petal_orbit_deadline", 0.0)):
                break
            orbit_index = (start + step) % corners
            target_x = points[orbit_index][0] + field_center_x
            target_y = points[orbit_index][1] + field_center_y
            move_x = target_x - float(runtime.get("current_x", 0.0))
            move_y = target_y - float(runtime.get("current_y", 0.0))
            # The planner drops a move whose diagonal and axial components are
            # both under 0.01; skipping that corner keeps the sweep going.
            if not agc.movement_segments(move_x, move_y, tcfbkey, afcfbkey, tclrkey, afclrkey):
                continue
            executed += 1
            runtime["petal_orbit_index"] = orbit_index
            _debug_log(
                f"orbiting popped bloom corner={orbit_index + 1}/{corners} move=({move_x:.2f},{move_y:.2f})",
                min_interval=0.25,
                key="petal_orbit",
            )
            if not _execute_movement(move_x, move_y):
                _finish_petal_orbit(runtime)
                return True
        if executed == 0:
            # Nothing in this lap is executable, so stop instead of spinning.
            break
        lap += 1

    _finish_petal_orbit(runtime)
    return True


def _execute_bloom_sequence(runtime):
    mode = runtime.get("bloom_mode", "patrol")
    now = time.time()
    if mode == "work":
        if runtime.get("movement_requires_fresh_scan"):
            return True
        bloom = _active_bloom_detection(runtime)
        if bloom and now - runtime.get("bloom_work_started", now) > BLOOM_WORK_TIMEOUT:
            # The bees are not popping it, so there are no petals to collect.
            _debug_log("bloom work timed out, abandoning bloom", min_interval=0.25, key="bloom_timeout")
            runtime["bloom_mode"] = "patrol"
            runtime["active_bloom"] = None
            agc.clear_locked_target(runtime)
            return False
        if bloom:
            runtime["bloom_last_visible_time"] = now
            tx = float(bloom.get("tx", 0.0))
            ty = float(bloom.get("ty", 0.0))
            distance = math.hypot(tx, ty)
            seen_at = float(bloom.get("seen_at", now))
            if seen_at <= runtime.get("bloom_contact_last_seen_at", 0.0):
                return True
            runtime["bloom_contact_last_seen_at"] = seen_at

            if distance <= BLOOM_CONTACT_DEAD_ZONE:
                runtime["bloom_contact_vector"] = None
                runtime["bloom_contact_confirmations"] = 0
                return True

            previous = runtime.get("bloom_contact_vector")
            if isinstance(previous, (tuple, list)) and len(previous) == 2:
                same_direction = (previous[0] * tx) + (previous[1] * ty) > 0.0
                filtered_tx = (previous[0] * 0.65) + (tx * 0.35)
                filtered_ty = (previous[1] * 0.65) + (ty * 0.35)
                confirmations = runtime.get("bloom_contact_confirmations", 0) + 1 if same_direction else 1
            else:
                filtered_tx, filtered_ty = tx, ty
                confirmations = 1
            runtime["bloom_contact_vector"] = (filtered_tx, filtered_ty)
            runtime["bloom_contact_confirmations"] = confirmations

            if confirmations < BLOOM_CONTACT_CONFIRMATIONS:
                return True
            if now - runtime.get("bloom_contact_last_move_time", 0.0) < BLOOM_CONTACT_MOVE_COOLDOWN:
                return True

            filtered_distance = math.hypot(filtered_tx, filtered_ty)
            remaining_budget = BLOOM_CONTACT_MAX_TOTAL_MOVE - runtime.get("bloom_contact_distance", 0.0)
            move_distance = min(
                BLOOM_CONTACT_MAX_MOVE,
                max(filtered_distance - BLOOM_CONTACT_DEAD_ZONE, 0.0),
                remaining_budget,
            )
            if move_distance <= CONTINUOUS_MIN_REPLAN_DISTANCE:
                return True
            scale = move_distance / filtered_distance
            runtime["bloom_contact_confirmations"] = 0
            runtime["bloom_contact_last_move_time"] = now
            runtime["bloom_contact_distance"] += move_distance
            moved = _execute_movement(filtered_tx * scale, filtered_ty * scale)
            runtime["active_bloom"]["pose"] = (runtime["current_x"], runtime["current_y"])
            return moved

        if now - runtime.get("bloom_last_visible_time", now) < BLOOM_POPPED_TIMEOUT:
            return True
        _start_petal_orbit(runtime)
        mode = "orbit"

    if mode == "orbit":
        return _execute_petal_orbit(runtime)
    return False


def _select_movement_target(runtime):
    if runtime.get("movement_requires_fresh_scan"):
        return None

    latest = agc.latest_target(runtime)
    locked = agc.locked_target(runtime)
    now = time.time()

    if locked:
        remaining_x = float(locked.get("future_x", runtime["current_x"])) - runtime["current_x"]
        remaining_y = float(locked.get("future_y", runtime["current_y"])) - runtime["current_y"]
        remaining = math.hypot(remaining_x, remaining_y)
        if remaining <= BLOOM_SETTLE_DISTANCE:
            agc.clear_locked_target(runtime)
            return None

        last_seen = float(locked.get("last_seen", locked.get("locked_at", now)))
        if latest and agc.same_token_candidate(locked, latest, TARGET_LOCK_SWITCH_DISTANCE):
            locked.update(latest)
            locked["last_seen"] = now
            agc.set_locked_target(runtime, locked)
            return locked

        if now - last_seen <= TARGET_LOCK_LOST_TIMEOUT:
            return locked

        if latest and latest.get("score", 0.0) >= locked.get("score", 0.0) * TARGET_LOCK_SWITCH_SCORE_MULTIPLIER:
            latest["locked_at"] = now
            latest["last_seen"] = now
            agc.set_locked_target(runtime, latest)
            return latest

        agc.clear_locked_target(runtime)
        if latest:
            latest["locked_at"] = now
            latest["last_seen"] = now
            agc.set_locked_target(runtime, latest)
        return latest

    if latest:
        latest["locked_at"] = now
        latest["last_seen"] = now
        agc.set_locked_target(runtime, latest)
    return latest


def _execute_planned_movement(runtime):
    target = _select_movement_target(runtime)
    if not target:
        return False

    remaining_x = float(target["future_x"]) - runtime["current_x"]
    remaining_y = float(target["future_y"]) - runtime["current_y"]
    remaining_distance = math.hypot(remaining_x, remaining_y)
    if remaining_distance <= BLOOM_SETTLE_DISTANCE:
        agc.clear_locked_target(runtime)
        return False
    _debug_log(
        f"moving toward planned target={target['name']} remaining=({remaining_x:.2f},{remaining_y:.2f}) score={target['score']:.2f}",
        min_interval=0.25,
        key="planned_move",
    )
    # Walk long approaches in steps so each fresh scan corrects the walking error.
    if remaining_distance > BLOOM_APPROACH_STEP:
        scale = BLOOM_APPROACH_STEP / remaining_distance
        remaining_x *= scale
        remaining_y *= scale
    return _execute_movement_to_target(remaining_x, remaining_y)


def _process_bloom_detections(runtime, output, transform):
    detections = agc.decode_detections(runtime, "bloom", output, BLOOM_MIN_CONFIDENCE)
    blooms = []
    scale = float(transform["scale"])
    pad_x = float(transform["pad_x"])
    pad_y = float(transform["pad_y"])
    capture_width = float(runtime["capture"]["width"])
    capture_height = float(runtime["capture"]["height"])
    for (x1, y1, x2, y2), class_id, confidence in detections:
        if class_id != 0 or confidence < BLOOM_MIN_CONFIDENCE:
            continue
        capture_box = (
            max(0.0, min(capture_width, (x1 - pad_x) / scale)),
            max(0.0, min(capture_height, (y1 - pad_y) / scale)),
            max(0.0, min(capture_width, (x2 - pad_x) / scale)),
            max(0.0, min(capture_height, (y2 - pad_y) / scale)),
        )
        blooms.append((agc.capture_box_to_model(runtime, capture_box), 0, confidence))
    return blooms


def _apply_bloom_sprinkler_result(runtime, result):
    if not _bloom_sprinkler_anchor_should_run(runtime):
        return False
    return agc.maybe_apply_sprinkler_anchor(
        runtime,
        result,
        field_drift_compensation=FIELD_DRIFT_COMPENSATION,
        use_sprinkler_model=USE_SPRINKLER_MODEL_FOR_DRIFT_COMPENSATION,
        anchor_refresh_interval=ANCHOR_REFRESH_INTERVAL,
        max_passive_distance=ANCHOR_MAX_PASSIVE_DISTANCE,
        force=force_anchor_needed(runtime),
        debug_log_fn=_debug_log,
    )


def _bloom_sprinkler_anchor_should_run(runtime):
    now = time.time()
    # A frame grabbed while walking shows the sprinkler at the wrong offset.
    if runtime.get("movement_active") or now - runtime.get("last_move_end", 0.0) < ANCHOR_SETTLE_TIME:
        return False
    force = force_anchor_needed(runtime)
    if not force and now - runtime.get("last_anchor_time", 0.0) < BLOOM_SPRINKLER_ANCHOR_INTERVAL:
        return False
    return agc.sprinkler_anchor_should_run(
        runtime,
        field_drift_compensation=FIELD_DRIFT_COMPENSATION,
        use_sprinkler_model=USE_SPRINKLER_MODEL_FOR_DRIFT_COMPENSATION,
        anchor_refresh_interval=ANCHOR_REFRESH_INTERVAL,
        force=force,
    )


def _refresh_bloom_sprinkler_anchor(runtime):
    if agc.rest_left(runtime, "sprinkler") or not _bloom_sprinkler_anchor_should_run(runtime):
        return False
    return agc.refresh_sprinkler_anchor(
        runtime,
        force=force_anchor_needed(runtime),
        **_anchor_kwargs(),
    )


def force_anchor_needed(runtime):
    return math.hypot(runtime.get("current_x", 0.0), runtime.get("current_y", 0.0)) >= BLOOM_FORCE_ANCHOR_DISTANCE


def _initialise_runtime():
    agc.require_vision_deps()

    model_label, model_coreml, model_onnx, model_size, model_output = BLOOM_MODEL_VARIANTS[BLOOM_MODEL_SELECTION]
    all_candidates = [
        (MODEL_DIR / model_coreml, "coreml"),
        (MODEL_DIR / model_onnx, "opencv_onnx"),
    ]
    if not agc.coreml_available():
        all_candidates = all_candidates[1:]  # a leftover Core ML model must not stop the ONNX download
    bloom_candidates = [candidate for candidate in all_candidates if candidate[0].exists()]
    download_result = {}
    if not bloom_candidates:
        download_result = agc.check_missing_models("blooms_ai", [path.name for path, _ in all_candidates])
        bloom_candidates = [candidate for candidate in all_candidates if candidate[0].exists()]
    if not bloom_candidates:
        failures = download_result.get("failures", {})
        detail = f" Download attempt failed: {'; '.join(failures.values())}" if failures else ""
        raise FileNotFoundError(
            f"No Bloom-only AI model was found for {model_label} "
            f"({model_coreml} or {model_onnx}).{detail}"
        )
    bloom_path, bloom_model_kind = bloom_candidates[0]
    if bloom_model_kind == "coreml":
        agc.require_coreml_or_raise()

    sprinkler_path, sprinkler_model_kind = agc.resolve_sprinkler_model(tag="blooms_ai")

    capture = agc.build_capture(getattr(self, "robloxWindow", None), CAPTURE_BACKEND)
    token_crop_info = agc.token_crop_for_capture(capture)
    _debug_log(
        f"capture backend={capture['backend']} size={capture['width']}x{capture['height']} bloom_model={bloom_path} sprinkler_model={sprinkler_path or 'missing'}"
    )

    homography = agc.compute_homography(capture["width"], capture["height"])
    if homography is None:
        raise RuntimeError("Could not compute BloomsAI homography.")

    if bloom_model_kind == "opencv_onnx":
        bloom_session, bloom_input, bloom_output = agc.load_onnx_model(bloom_path)
    else:
        bloom_session, bloom_input, bloom_output = agc.load_coreml_model(
            bloom_path,
            compiled_output_name=model_output,
        )

    sprinkler_session, sprinkler_input, sprinkler_output = agc.load_sprinkler_session(
        sprinkler_path,
        sprinkler_model_kind,
        _debug_log,
    )

    return {
        "runtime_version": RUNTIME_VERSION,
        "capture": capture,
        "token_crop": token_crop_info["rect"],
        "bloom_session": bloom_session,
        "bloom_input": bloom_input,
        "bloom_output": bloom_output,
        "bloom_model_kind": bloom_model_kind,
        "bloom_model_selection": BLOOM_MODEL_SELECTION,
        "bloom_model_label": model_label,
        "bloom_input_width": model_size,
        "bloom_input_height": model_size,
        "sprinkler_session": sprinkler_session,
        "sprinkler_input": sprinkler_input,
        "sprinkler_output": sprinkler_output,
        "sprinkler_model_kind": sprinkler_model_kind,
        "homography": homography,
        "current_x": 0.0,
        "current_y": 0.0,
        "movement_count": 0,
        "last_move_end": 0.0,
        "video_writer": None,
        "video_path": "",
        "detection_fps": None,
        "last_detection_ms": None,
        "last_timing_ms": {},
        "latest_detections": [],
        "latest_target": None,
        "latest_bloom_candidates": [],
        "locked_target": None,
        "latest_scan_time": 0.0,
        "last_anchor_time": 0.0,
        "last_anchor": {},
        "last_sprinkler_detection": {},
        "last_sprinkler_status": "",
        "movement_active": False,
        "movement_revision": 0,
        "movement_requires_fresh_scan": False,
        "idle_square_index": 0,
        "idle_patrol_active": False,
        "scan_lock": threading.Lock(),
        "sprinkler_infer_lock": threading.Lock(),
        # For slow computers. The sprinkler model is the larger one, and the sprinkler stays put.
        "scan_rests": {"bloom": 1, "sprinkler": 3},
        "scanner_stop_event": None,
        "scanner_thread": None,
        "bloom_mode": "patrol",
        "active_bloom": None,
        "bloom_last_visible_time": 0.0,
        "bloom_contact_vector": None,
        "bloom_contact_confirmations": 0,
        "bloom_contact_last_seen_at": 0.0,
        "bloom_contact_last_move_time": 0.0,
        "bloom_contact_distance": 0.0,
        "petal_orbit_center": None,
        "petal_orbit_deadline": 0.0,
        "petal_orbit_index": None,
        "annotate_recording_frame": _annotate_recording_frame,
    }


runtime = _runtime_state()
if (
    runtime.get("runtime_version") != RUNTIME_VERSION
    or runtime.get("bloom_model_selection") != BLOOM_MODEL_SELECTION
):
    _stop_petal_feed(runtime)
    agc.shutdown_runtime(runtime, _debug_log)
    runtime = _runtime_state()
    runtime["ready"] = False
if not runtime.get("ready"):
    _stop_petal_feed(runtime)
    agc.start_runtime(
        runtime,
        _initialise_runtime,
        _debug_log,
        lambda: f"runtime ready bloom_model={runtime['bloom_model_label']} kind={runtime['bloom_model_kind']} input={runtime['bloom_input']} output={runtime['bloom_output']} bloom_confidence={BLOOM_MIN_CONFIDENCE} record={RECORD_VIDEO}",
    )


if not runtime.get("ready"):
    print(f"[blooms_ai] {runtime.get('error', 'initialisation failed')}")
else:
    try:
        runtime["sprinkler_spots"] = agc.sprinkler_spots(globals().get("pattern_sprinkler_spots"))
        runtime["field_dimensions"] = FIELD_DIMENSIONS if FIELD_DRIFT_COMPENSATION else None
        runtime["field_center"] = globals().get("pattern_field_center") if FIELD_DRIFT_COMPENSATION else None
        agc.start_scanners(
            runtime,
            _scan_tokens_once,
            CONTINUOUS_SCAN_INTERVAL,
            _sprinkler_kwargs(),
            _anchor_kwargs(),
            _debug_log,
            sprinkler_apply_fn=_apply_bloom_sprinkler_result,
        )
        _refresh_bloom_sprinkler_anchor(runtime)
        _ensure_petal_counter(runtime)

        target = agc.locked_target(runtime) or agc.latest_target(runtime)
        bloom_mode = runtime.get("bloom_mode", "patrol")
        if bloom_mode in ("work", "orbit"):
            _execute_bloom_sequence(runtime)
        elif target:
            _debug_log(
                f"target={target['name']} confidence={target['confidence']:.2f} score={target['score']:.2f} planned=({target['future_x']:.2f},{target['future_y']:.2f})",
                min_interval=0.25,
                key="target",
            )
            if not _execute_planned_movement(runtime):
                # After a step the old detections are stale. Wait for a fresh scan
                # instead of treating the pause as arriving at the bloom.
                if (
                    target.get("name") == BLOOM_LABEL
                    and not runtime.get("movement_requires_fresh_scan")
                    and _reached_bloom(runtime, target)
                ):
                    _start_bloom_work(runtime, target)
                    _execute_bloom_sequence(runtime)
        else:
            detections = runtime.get("latest_detections", [])
            _debug_log(
                f"no target from detections={len(detections)} pos=({runtime['current_x']:.2f},{runtime['current_y']:.2f})",
                min_interval=0.5,
                key="no_target",
            )
            _execute_sprinkler_patrol(runtime)
    except Exception as exc:
        runtime["ready"] = False
        runtime["error"] = str(exc)
        agc.release_video_writer(runtime, debug_log_fn=_debug_log)
        print(f"[blooms_ai] runtime error: {exc}")
