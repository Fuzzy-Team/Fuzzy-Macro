"""
Pattern: Fuzzy AI Gather
Description: Uses CoreML models for token targeting and sprinkler returns.
Best for: Blue-focused gathering where you want token chasing instead of a fixed path.
Width: Expands the leash radius and target clustering range.
Size: Scales each movement step so the pattern still respects the GUI controls.

Requirements:
- pyobjc-framework-CoreML
- opencv-python
- numpy
- mss or Pillow
- token_detection_standard.mlmodelc or token_detection_standard.onnx
- sprinkler_detection_standard.mlmodelc or sprinkler_detection_standard.onnx

- Version 2.3
"""

import heapq
import math
import threading
import time

from modules.misc import ai_gather_common as agc
from modules.misc import star_shower

cv2 = agc.cv2
np = agc.np

INPUT_WIDTH = agc.INPUT_WIDTH
INPUT_HEIGHT = agc.INPUT_HEIGHT
MODEL_DIR = agc.MODEL_DIR
CONFIDENCE_THRESHOLD = 0.3
SPRINKLER_CONFIDENCE_THRESHOLD = 0.6
IDLE_RETURN_INTERVAL = 1.5
NO_TARGET_SWEEP_INTERVAL = 0.35
NO_TOKEN_RECALIBRATION_TIMEOUT = 12.0
MOVEMENTS_BEFORE_RECALIBRATION = 10
SPRINKLER_ARRIVAL_THRESHOLD = 0.8
MAX_SPRINKLER_DISTANCE = 10.0
SPRINKLER_RESCAN_ATTEMPTS = 3
SPRINKLER_RESCAN_DELAY = 0.3
DEBUG_MODE = False
RECORD_VIDEO = False
RECORD_VIDEO_FPS = 12.0
CONTINUOUS_SCAN_INTERVAL = 0.08
CONTINUOUS_MIN_REPLAN_DISTANCE = 0.08
TARGET_LOCK_REACHED_DISTANCE = 0.18
TARGET_LOCK_LOST_TIMEOUT = 0.9
TARGET_LOCK_SWITCH_SCORE_MULTIPLIER = 2.25
TARGET_LOCK_SWITCH_DISTANCE = 1.25
ANCHOR_REFRESH_INTERVAL = 0.75
ANCHOR_MAX_PASSIVE_DISTANCE = 8.0
LEASH_HARD_MARGIN = 2.5
LEASH_NEAR_TOKEN_ALLOWANCE = 2.25
TILES_PER_FLOWER = 3.908 / 4
STAR_EDGE_MARGIN = 0.5  # tiles to stay away from the field's edge while catching stars
STAR_RETURN_DISTANCE = 1.0
PLAYER_HIDES = 2.0  # tiles around the player where the character can hide a disk

PREFERRED_TOKENS = {}
IGNORED_TOKENS = set()
_DEBUG_LOG_TIMES = {}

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
CATCH_STARS = agc.coerce_bool(globals().get("pattern_catch_star_shower"), False)
FIELD_SIZE = globals().get("pattern_field_size")
FIELD_CENTER = globals().get("pattern_field_center")
LIVE_OVERLAY = agc.coerce_bool(globals().get("pattern_live_overlay"), False)
CONFIDENCE_THRESHOLD = agc.coerce_float(globals().get("pattern_confidence_threshold"), CONFIDENCE_THRESHOLD)
IDLE_RETURN_INTERVAL = agc.coerce_float(globals().get("pattern_idle_return_interval"), IDLE_RETURN_INTERVAL)
NO_TOKEN_RECALIBRATION_TIMEOUT = agc.coerce_float(
    globals().get("pattern_no_token_recalibration_timeout"),
    NO_TOKEN_RECALIBRATION_TIMEOUT,
)
MOVEMENTS_BEFORE_RECALIBRATION = agc.coerce_int(
    globals().get("pattern_movements_before_recalibration"),
    MOVEMENTS_BEFORE_RECALIBRATION,
)
SPRINKLER_ARRIVAL_THRESHOLD = agc.coerce_float(
    globals().get("pattern_sprinkler_arrival_threshold"),
    SPRINKLER_ARRIVAL_THRESHOLD,
)
SPRINKLER_RESCAN_ATTEMPTS = agc.coerce_int(
    globals().get("pattern_sprinkler_rescan_attempts"),
    SPRINKLER_RESCAN_ATTEMPTS,
)
SPRINKLER_RESCAN_DELAY = agc.coerce_float(
    globals().get("pattern_sprinkler_rescan_delay"),
    SPRINKLER_RESCAN_DELAY,
)
PREFERRED_TOKENS = agc.preferred_token_weights(globals().get("pattern_preferred_tokens"), PREFERRED_TOKENS)
PREFERRED_TOKEN_RANKS = {name: index for index, name in enumerate(PREFERRED_TOKENS.keys())}
IGNORED_TOKENS = agc.ignored_token_names(globals().get("pattern_ignored_tokens"), IGNORED_TOKENS)
NO_SPRINKLER = globals().get("pattern_sprinkler_spots") == []  # the Hive Hub blocks sprinklers
FIELD_DRIFT_COMPENSATION = FIELD_DRIFT_COMPENSATION and not NO_SPRINKLER
SPROUT_IDLE_SQUARE = agc.coerce_bool(globals().get("pattern_sprout_idle_square"), False) and not NO_SPRINKLER


size, width = agc.parse_size_and_width(size, sizeword, width)


def _debug_log(message, min_interval=0.0, key=None):
    agc.debug_log("fuzzy_ai_gather", message, DEBUG_MODE, min_interval=min_interval, key=key, log_times=_DEBUG_LOG_TIMES)


def _runtime_state():
    return agc.get_runtime_state(self, "_fuzzy_ai_gather_state", "_FUZZY_AI_GATHER_STATE", globals())


def _sprinkler_kwargs():
    return {
        "confidence_threshold": SPRINKLER_CONFIDENCE_THRESHOLD,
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
        "max_distance": MAX_SPRINKLER_DISTANCE,
        "target_label": TARGET_SPRINKLER_LABEL,
        "debug_log_fn": _debug_log,
    }


def onGatherEnd():
    runtime = _runtime_state()
    runtime.pop("star_shower", None)
    runtime.pop("star_return", None)
    agc.shutdown_runtime(runtime, _debug_log)


def _preprocess_token_frame(cropped, runtime):
    if cropped.shape[1] != INPUT_WIDTH or cropped.shape[0] != INPUT_HEIGHT:
        cropped = cv2.resize(cropped, (INPUT_WIDTH, INPUT_HEIGHT), interpolation=cv2.INTER_LINEAR)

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


def _record_debug_frame(runtime, frame, detections, target):
    if not agc.prepare_recording(runtime, frame, "fuzzy_ai_gather", RECORD_VIDEO, RECORD_VIDEO_FPS, _debug_log):
        return

    overlay = agc.recording_overlay_base(
        runtime, target, TARGET_SPRINKLER_LABEL, FIELD_DRIFT_COMPENSATION, USE_SPRINKLER_MODEL_FOR_DRIFT_COMPENSATION
    )
    overlay.update({
        "detections": list(detections),
        "token_model_label": runtime.get("token_model_label", "Standard"),
        "token_model_kind": runtime.get("token_model_kind", "unknown"),
        "rejected_tokens": list(runtime.get("last_rejected_tokens", [])),
        "preferred_tokens": list(PREFERRED_TOKENS.keys())[:8],
        "ignored_count": len(IGNORED_TOKENS),
        "updated_at": time.time(),
    })
    runtime["latest_recording_overlay"] = overlay


def _annotate_recording_frame(runtime, frame):
    annotated = agc.bgr_frame(frame)

    overlay = runtime.get("latest_recording_overlay", {})
    detections = overlay.get("detections", [])
    agc.draw_detection_boxes(
        annotated, runtime, detections, overlay.get("target"), LABELS_TOKENS, IGNORED_TOKENS
    )
    agc.draw_sprinkler_box(annotated, overlay.get("sprinkler") or {})

    status_lines = agc.base_status_lines(
        overlay,
        f"token_model={overlay.get('token_model_label', 'Standard')} ({overlay.get('token_model_kind', 'unknown')}) tokens={len(detections)} candidates={overlay.get('candidate_count', 0)} pos=({overlay.get('current_x', 0.0):.2f},{overlay.get('current_y', 0.0):.2f}) moves={overlay.get('movement_count', 0)}",
    )
    rejected = overlay.get("rejected_tokens", [])
    if rejected:
        summary = []
        for item in rejected[:4]:
            name = item.get("name", f"class {item.get('class_id', '?')}")
            reason = item.get("reason", "?")
            if "distance" in item:
                summary.append(f"{name}:{reason}:{item['distance']:.1f}")
            elif "future_dist" in item:
                summary.append(f"{name}:{reason}:{item['future_dist']:.1f}")
            else:
                summary.append(f"{name}:{reason}")
        status_lines.append("skip " + ", ".join(summary))
    agc.draw_status_and_timing(annotated, status_lines, overlay)

    return annotated


def _discard_stale_scan(runtime, stop_event):
    with agc.scan_lock_for(runtime):
        if not agc.scan_stopped(stop_event):
            runtime.update(latest_target=None, latest_targets=[], locked_target=None, latest_detections=[])
    return [], None


def _look_for_stars(runtime, stars, frame):
    homography = runtime["homography"]
    disks = star_shower.find_disks(frame, homography)
    frame_time = runtime.get("token_frame_time") or time.monotonic()
    with agc.scan_lock_for(runtime):
        x, y = agc.pose_at(runtime, frame_time)
        shift_x, shift_y = runtime.get("_anchor_shift", (0.0, 0.0))
    height, width = frame.shape[:2]
    x, y = x - shift_x, y - shift_y

    def in_view(at_x, at_y):
        # The player hides a disk they stand on.
        right, forward = at_x - x, at_y - y
        return math.hypot(right, forward) > PLAYER_HIDES and star_shower.on_screen(right, forward, homography, width, height)

    stars.see([(x + right, y + forward) for right, forward in disks], frame_time, in_view)


def _scan_tokens_once(runtime):
    stop_event = runtime.get("scanner_stop_event")
    stars = runtime.get("star_shower")
    detection_start = time.time()
    screenshot_start = time.time()
    full_frame = agc.next_scan_frame(runtime, CONTINUOUS_SCAN_INTERVAL)
    if full_frame is None:
        return _discard_stale_scan(runtime, stop_event)
    if stars is not None:
        _look_for_stars(runtime, stars, full_frame)
    token_frame = agc.crop_rect(full_frame, runtime["token_crop"])
    screenshot_elapsed = time.time() - screenshot_start
    preprocess_start = time.time()
    image = _preprocess_token_frame(token_frame, runtime)
    preprocess_elapsed = time.time() - preprocess_start
    inference_start = time.time()
    output = agc.run_model(runtime, "token", image)
    inference_elapsed = time.time() - inference_start
    postprocess_start = time.time()
    detections = agc.decode_detections(runtime, "token", output, CONFIDENCE_THRESHOLD)
    postprocess_elapsed = time.time() - postprocess_start
    # A scan that outlived its scanner being stopped must not store a target for the next gather.
    if agc.scan_stopped(stop_event):
        return detections, None
    if agc.capture_stalled(runtime):
        return _discard_stale_scan(runtime, stop_event)
    scoring_start = time.time()
    target = agc.best_target_with_anchor_retry(runtime, detections, _find_best_token, _anchor_kwargs())
    scoring_elapsed = time.time() - scoring_start
    total_elapsed = time.time() - detection_start

    agc.record_scan_timing(
        runtime, _debug_log, screenshot_elapsed, preprocess_elapsed, inference_elapsed,
        postprocess_elapsed, scoring_elapsed, total_elapsed,
    )
    _record_debug_frame(runtime, full_frame, detections, target)
    agc.publish_live_overlay(runtime, LIVE_OVERLAY, detections, target, LABELS_TOKENS, IGNORED_TOKENS)

    now = time.time()
    with agc.scan_lock_for(runtime):
        if agc.scan_stopped(stop_event):
            return detections, target
        runtime["latest_detections"] = detections
        lineup = runtime.get("latest_targets")
        runtime["latest_target"] = (dict(lineup[0]) if lineup else None) if target is not None else None
        runtime["latest_scan_time"] = now

    return detections, target


def _get_importance(token_name):
    return PREFERRED_TOKENS.get(token_name, 1)


def _get_priority_rank(token_name):
    return PREFERRED_TOKEN_RANKS.get(token_name, len(PREFERRED_TOKEN_RANKS) + 100)


def _candidate_priority_rank(candidate):
    if not isinstance(candidate, dict):
        return len(PREFERRED_TOKEN_RANKS) + 100
    return int(candidate.get("priority_rank", _get_priority_rank(candidate.get("name", ""))))


def _token_metrics():
    metrics = agc.leash_metrics(width, size, FIELD_DRIFT_COMPENSATION, FIELD_DIMENSIONS, LEASH_HARD_MARGIN)
    metrics.update({
        "max_consider": metrics["max_leash"] + 1.0 + (0.15 * width),
        "cluster_radius": 1.6 + (0.1 * width),
        "toward_home_bonus": 1.4,
        "away_from_home_penalty": 0.8,
        "cluster_bonus_per_token": 0.25,
    })
    return metrics


def _beyond_leash(metrics, future_dist, distance):
    return future_dist > metrics["hard_leash"] and (
        metrics["field_bounded"] or distance > LEASH_NEAR_TOKEN_ALLOWANCE
    )


def _find_best_token(runtime, detections):
    metrics = _token_metrics()
    with agc.scan_lock_for(runtime):
        history = runtime.get("_walk_history")
        current_x, current_y = agc.pose_at(runtime, runtime.get("token_frame_time"))
        base_shift = runtime.get("_anchor_shift", (0.0, 0.0))
    current_dist = math.hypot(current_x, current_y)

    candidates = []
    rejected = []
    def record_rejected(item):
        if len(rejected) < 8:
            rejected.append(item)

    for box, class_id, confidence in detections:
        token_name = LABELS_TOKENS.get(class_id)
        if not token_name:
            record_rejected({"class_id": class_id, "reason": "unknown", "confidence": confidence})
            continue
        if token_name in IGNORED_TOKENS:
            record_rejected({"name": token_name, "reason": "ignored", "confidence": confidence})
            continue

        x1, y1, x2, y2 = box
        center_x, center_y = agc.model_point_to_capture(runtime, (x1 + x2) / 2.0, (y1 + y2) / 2.0)
        tx, ty = agc.relative_distance(center_x, center_y, runtime["homography"])
        distance = math.hypot(tx, ty)

        if distance > metrics["max_consider"]:
            record_rejected({"name": token_name, "reason": "too_far", "confidence": confidence, "distance": distance, "tx": tx, "ty": ty})
            continue

        future_x = current_x + tx
        future_y = current_y + ty
        future_dist = math.hypot(future_x, future_y)
        if _beyond_leash(metrics, future_dist, distance):
            record_rejected({"name": token_name, "reason": "hard_leash", "confidence": confidence, "distance": distance, "future_dist": future_dist, "tx": tx, "ty": ty})
            continue

        proximity = 1.0 / (0.3 + distance) ** metrics["proximity_exp"]
        dist_change = future_dist - current_dist

        if dist_change < -0.5:
            direction_score = metrics["toward_home_bonus"]
        elif dist_change < 0:
            direction_score = 1.0 + ((metrics["toward_home_bonus"] - 1.0) * 0.5)
        elif dist_change < 0.5:
            direction_score = 1.0
        elif dist_change < 1.5:
            direction_score = metrics["away_from_home_penalty"]
        else:
            direction_score = metrics["away_from_home_penalty"] * 0.7

        if current_dist > metrics["soft_leash"] and future_dist > current_dist:
            direction_score *= metrics["leash_edge_penalty"]
        if future_dist > metrics["max_leash"]:
            direction_score *= metrics["outside_leash_penalty"]

        score = proximity * direction_score * (math.log(_get_importance(token_name) + 1.0) + 1.0)
        candidates.append(
            {
                "name": token_name,
                "box": box,
                "tx": tx,
                "ty": ty,
                "future_x": future_x,
                "future_y": future_y,
                "score": score,
                "priority_rank": _get_priority_rank(token_name),
                "confidence": confidence,
            }
        )

    if not candidates:
        runtime["last_candidate_count"] = 0
        runtime["last_rejected_tokens"] = rejected
        with agc.scan_lock_for(runtime):
            if history is runtime.get("_walk_history"):
                runtime["latest_targets"] = []
        return None

    cluster_radius = metrics["cluster_radius"]
    cluster_bonus = metrics["cluster_bonus_per_token"]
    nearby_counts = [0] * len(candidates)
    for i in range(len(candidates)):
        cx = candidates[i]["future_x"]
        cy = candidates[i]["future_y"]
        for j in range(i + 1, len(candidates)):
            if math.hypot(cx - candidates[j]["future_x"], cy - candidates[j]["future_y"]) < cluster_radius:
                nearby_counts[i] += 1
                nearby_counts[j] += 1
    for candidate, nearby in zip(candidates, nearby_counts):
        candidate["score"] *= 1.0 + (nearby * cluster_bonus)

    runtime["last_candidate_count"] = len(candidates)
    runtime["last_rejected_tokens"] = rejected
    ranked_candidates = heapq.nlargest(6, candidates, key=lambda item: (-item["priority_rank"], item["score"]))
    with agc.scan_lock_for(runtime):
        if history is not runtime.get("_walk_history") or agc.scan_stopped(runtime.get("scanner_stop_event")):
            return None
        cur_shift = runtime.get("_anchor_shift", (0.0, 0.0))
        ddx = cur_shift[0] - base_shift[0]
        ddy = cur_shift[1] - base_shift[1]
        if ddx or ddy:
            ranked_candidates = [agc.shift_target_dict(candidate, ddx, ddy) for candidate in ranked_candidates]
        runtime["latest_targets"] = [dict(candidate) for candidate in ranked_candidates]
    return ranked_candidates[0]


def _execute_movement(tx, ty, update_token_time=True, until=None):
    magnitude = math.hypot(tx, ty)
    if magnitude <= 0.001:
        return False

    runtime = _runtime_state()
    if until is None and CATCH_STARS:
        until = lambda: _next_star(runtime) is not None  # noqa: E731
    moved = agc.walk_tracked(runtime, self.keyboard, tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey, until=until)
    if moved and update_token_time:
        runtime["last_token_time"] = time.time()
    return moved


def _star_spot(x, y):
    """Where to stand for a star landing at (x, y), or None when that is outside the field."""
    at_x, at_y = x, y
    in_field = bool(FIELD_SIZE and FIELD_CENTER)
    if in_field:
        reach_y, reach_x = (max(0.0, side * TILES_PER_FLOWER / 2 - STAR_EDGE_MARGIN) for side in FIELD_SIZE)
        at_x = min(max(x, FIELD_CENTER[0] - reach_x), FIELD_CENTER[0] + reach_x)
        at_y = min(max(y, FIELD_CENTER[1] - reach_y), FIELD_CENTER[1] + reach_y)
        if math.hypot(at_x - x, at_y - y) > star_shower.STAND_WITHIN:
            return None
    # Without a known field or a corrected position, stay as close to the start as tokens have to be.
    if not (in_field and FIELD_DRIFT_COMPENSATION) and math.hypot(at_x, at_y) > _token_metrics()["hard_leash"]:
        return None
    return at_x, at_y


def _next_star(runtime):
    """The spot to stand on now to catch falling stars, as (right, up) tiles from the player, or None."""
    stars = runtime.get("star_shower")
    if stars is None:
        return None
    with agc.scan_lock_for(runtime):
        x, y = agc.pose_at(runtime, math.inf)  # where a walk that is still going has got to
        shift_x, shift_y = runtime.get("_anchor_shift", (0.0, 0.0))

    def allowed(disk):
        spot = _star_spot(disk[0] + shift_x, disk[1] + shift_y)
        return spot and (spot[0] - shift_x, spot[1] - shift_y)

    tiles_per_second = self.keyboard.currentSpeed() / 4
    spot = stars.next_spot(x - shift_x, y - shift_y, tiles_per_second, time.monotonic(), allowed)
    return spot and (spot[0] + shift_x - x, spot[1] + shift_y - y)


def _catch_stars(runtime):
    """Go to where the next star lands and wait there. Once they have all landed, go back to where gathering stopped.
    Returns False when there is nothing to do."""
    stars = runtime.get("star_shower")
    if stars is None:
        return False
    version = stars.version
    star = _next_star(runtime)
    with agc.scan_lock_for(runtime):
        shift_x, shift_y = runtime.get("_anchor_shift", (0.0, 0.0))
        here = runtime["current_x"] - shift_x, runtime["current_y"] - shift_y
    if star is None:
        start = runtime.pop("star_return", None)
        if start is None:
            return False
        back_x, back_y = start[0] - here[0], start[1] - here[1]
        if math.hypot(back_x, back_y) > STAR_RETURN_DISTANCE and not _execute_movement(back_x, back_y):
            runtime["star_return"] = start  # another star came
        else:
            agc.terminal.info("No more falling stars, gathering again", "ai")
        return True

    if "star_return" not in runtime:
        runtime["star_return"] = here
        agc.terminal.info("Star Shower: catching the falling stars", "ai")
    if math.hypot(*star) <= star_shower.STAND_WITHIN:
        time.sleep(0.03)
    else:
        _execute_movement(*star, until=lambda: stars.version != version)
    return True


def _execute_movement_to_target(tx, ty):
    return agc.move_if_far_enough(tx, ty, CONTINUOUS_MIN_REPLAN_DISTANCE, _execute_movement)


def _execute_idle_movement(tx, ty):
    return _execute_movement(tx, ty, update_token_time=False)


def _execute_active_sweep(runtime):
    now = time.time()
    if now - runtime.get("last_no_target_sweep_time", 0.0) < NO_TARGET_SWEEP_INTERVAL:
        return False

    runtime["last_no_target_sweep_time"] = now
    metrics = _token_metrics()
    step = max(0.18, min(0.45, 0.18 + (0.05 * size)))
    sweep_index = int(runtime.get("sweep_index", 0))
    runtime["sweep_index"] = sweep_index + 1

    current_x = runtime["current_x"]
    current_y = runtime["current_y"]
    current_dist = math.hypot(current_x, current_y)
    if NO_SPRINKLER:
        # Nothing to stay near, so walk between the middle and the corners of a square, a tile at a time to turn off
        # for a token. After a token further out, go through the middle first.
        if current_dist > metrics["soft_leash"]:
            sweep_index |= 1
        reach = 0 if sweep_index % 2 else metrics["soft_leash"] * 0.7
        side_x, side_y = ((1, 1), (-1, 1), (-1, -1), (1, -1))[sweep_index // 2 % 4]
        corner_x, corner_y = side_x * reach, side_y * reach
        runtime["sweep_index"] = sweep_index + 1
        tx, ty = corner_x - current_x, corner_y - current_y
        distance = math.hypot(tx, ty)
        if distance > 1:
            tx, ty = tx / distance, ty / distance
            runtime["sweep_index"] = sweep_index  # not at this corner yet
    elif current_dist > metrics["soft_leash"]:
        scale = min(step / max(current_dist, 0.001), 1.0)
        tx = -current_x * scale
        ty = -current_y * scale
    else:
        sweep = (
            (step, 0.0),
            (0.0, step),
            (-step, 0.0),
            (0.0, -step),
            (step * 0.7, step * 0.7),
            (-step * 0.7, step * 0.7),
            (-step * 0.7, -step * 0.7),
            (step * 0.7, -step * 0.7),
        )
        tx, ty = sweep[sweep_index % len(sweep)]

    _debug_log(
        f"active sweep move=({tx:.2f},{ty:.2f}) pos=({current_x:.2f},{current_y:.2f})",
        min_interval=0.5,
        key="active_sweep",
    )
    return _execute_movement(tx, ty)


def _execute_sprinkler_idle_square(runtime):
    now = time.time()
    if now - runtime.get("last_no_target_sweep_time", 0.0) < NO_TARGET_SWEEP_INTERVAL:
        return False

    runtime["last_no_target_sweep_time"] = now
    current_x = runtime.get("current_x", 0.0)
    current_y = runtime.get("current_y", 0.0)
    spot_x, spot_y = agc.nearest_sprinkler_spot(runtime, 0.0, 0.0)
    current_dist = math.hypot(current_x - spot_x, current_y - spot_y)
    if current_dist > SPRINKLER_ARRIVAL_THRESHOLD:
        if now - runtime.get("last_idle_return_time", 0.0) >= IDLE_RETURN_INTERVAL:
            runtime["last_idle_return_time"] = now
            return _recalibrate(runtime)
        return False

    step = max(0.06, min(0.12, 0.08 + (0.01 * min(int(width), 4))))
    square_index = int(runtime.get("idle_square_index", 0))
    runtime["idle_square_index"] = square_index + 1
    square = (
        (step, 0.0),
        (0.0, step),
        (-step, 0.0),
        (0.0, -step),
    )
    tx, ty = square[square_index % len(square)]
    _debug_log(
        f"idle sprinkler square move=({tx:.2f},{ty:.2f}) pos=({current_x:.2f},{current_y:.2f})",
        min_interval=0.5,
        key="idle_sprinkler_square",
    )
    return _execute_idle_movement(tx, ty)


def _latest_target_lineup(runtime):
    with agc.scan_lock_for(runtime):
        lineup = runtime.get("latest_targets", [])
    if not isinstance(lineup, list):
        return []
    return [dict(target) for target in lineup if isinstance(target, dict)]


def _pop_lineup_target(runtime, excluded=None):
    with agc.scan_lock_for(runtime):
        lineup = runtime.get("latest_targets", [])
        for index, target in enumerate(list(lineup)):
            if not isinstance(target, dict):
                continue
            if excluded and agc.same_token_candidate(excluded, target, TARGET_LOCK_SWITCH_DISTANCE):
                continue
            runtime["latest_targets"] = lineup[index + 1:]
            return dict(target)
        runtime["latest_targets"] = []
    return None


def _select_movement_target(runtime):
    latest_lineup = _latest_target_lineup(runtime)
    latest = latest_lineup[0] if latest_lineup else agc.latest_target(runtime)
    locked = agc.locked_target(runtime)
    now = time.time()

    if locked:
        remaining_x = float(locked.get("future_x", runtime["current_x"])) - runtime["current_x"]
        remaining_y = float(locked.get("future_y", runtime["current_y"])) - runtime["current_y"]
        remaining = math.hypot(remaining_x, remaining_y)
        if remaining <= TARGET_LOCK_REACHED_DISTANCE:
            agc.clear_locked_target(runtime)
            next_target = _pop_lineup_target(runtime, excluded=locked) or latest
            if next_target:
                next_target["locked_at"] = now
                next_target["last_seen"] = now
                agc.set_locked_target(runtime, next_target)
            return next_target

        last_seen = float(locked.get("last_seen", locked.get("locked_at", now)))
        if latest and agc.same_token_candidate(locked, latest, TARGET_LOCK_SWITCH_DISTANCE):
            locked.update(latest)
            locked["last_seen"] = now
            agc.set_locked_target(runtime, locked)
            return locked

        if latest and _candidate_priority_rank(latest) < _candidate_priority_rank(locked):
            latest["locked_at"] = now
            latest["last_seen"] = now
            agc.set_locked_target(runtime, latest)
            return latest

        if now - last_seen <= TARGET_LOCK_LOST_TIMEOUT:
            return locked

        if latest and latest.get("score", 0.0) >= locked.get("score", 0.0) * TARGET_LOCK_SWITCH_SCORE_MULTIPLIER:
            latest["locked_at"] = now
            latest["last_seen"] = now
            agc.set_locked_target(runtime, latest)
            return latest

        agc.clear_locked_target(runtime)
        next_target = _pop_lineup_target(runtime, excluded=locked) or latest
        if next_target:
            next_target["locked_at"] = now
            next_target["last_seen"] = now
            agc.set_locked_target(runtime, next_target)
        return next_target

    if latest:
        latest["locked_at"] = now
        latest["last_seen"] = now
        agc.set_locked_target(runtime, latest)
    return latest


def _execute_planned_movement(runtime):
    shift = runtime.get("_anchor_shift")
    target = _select_movement_target(runtime)
    if not target:
        return False

    remaining_x = float(target["future_x"]) - runtime["current_x"]
    remaining_y = float(target["future_y"]) - runtime["current_y"]
    if math.hypot(remaining_x, remaining_y) <= CONTINUOUS_MIN_REPLAN_DISTANCE:
        agc.clear_locked_target(runtime)
        next_target = _pop_lineup_target(runtime, excluded=target)
        if not next_target:
            return False
        remaining_x = float(next_target["future_x"]) - runtime["current_x"]
        remaining_y = float(next_target["future_y"]) - runtime["current_y"]
        if math.hypot(remaining_x, remaining_y) <= CONTINUOUS_MIN_REPLAN_DISTANCE:
            return False
        next_target["locked_at"] = time.time()
        next_target["last_seen"] = next_target["locked_at"]
        agc.set_locked_target(runtime, next_target)
        target = next_target

    # An anchor can move even a locked target past the boundary after scoring.
    if shift != runtime.get("_anchor_shift") or _beyond_leash(
        _token_metrics(), math.hypot(target["future_x"], target["future_y"]), math.hypot(remaining_x, remaining_y)
    ):
        agc.clear_locked_target(runtime)
        return False
    _debug_log(
        f"moving toward planned target={target['name']} remaining=({remaining_x:.2f},{remaining_y:.2f}) score={target['score']:.2f}",
        min_interval=0.25,
        key="planned_move",
    )
    return _execute_movement_to_target(remaining_x, remaining_y)


def _find_sprinkler_with_retry(runtime, return_frame_time=False):
    for attempt in range(SPRINKLER_RESCAN_ATTEMPTS):
        result, frame_time = agc.find_sprinkler(runtime, return_frame_time=True, **_sprinkler_kwargs())
        if result:
            _debug_log(
                f"sprinkler found on attempt {attempt + 1}: label={result[3]} confidence={result[4]:.2f} distance={result[2]:.2f}",
                min_interval=1.0,
                key="sprinkler_found",
            )
            return (result, frame_time) if return_frame_time else result
        _debug_log(
            f"sprinkler scan attempt {attempt + 1}/{SPRINKLER_RESCAN_ATTEMPTS} found no match",
            min_interval=1.0,
            key="sprinkler_missing",
        )
        if attempt < SPRINKLER_RESCAN_ATTEMPTS - 1:
            time.sleep(SPRINKLER_RESCAN_DELAY)
    return (None, 0.0) if return_frame_time else None


def _clear_targets(runtime, reset_spot=None, frame_time=0.0):
    with agc.scan_lock_for(runtime):
        if reset_spot is not None:
            history = runtime["_walk_history"]
            with history.lock:
                # Don't undo a newer passive fix received during the return walk.
                if frame_time >= history.last_anchor_frame:
                    sx, sy = runtime.get("_anchor_shift", (0.0, 0.0))
                    runtime["_anchor_shift"] = (
                        sx + reset_spot[0] - runtime["current_x"],
                        sy + reset_spot[1] - runtime["current_y"],
                    )
                    runtime["current_x"], runtime["current_y"] = reset_spot
                    runtime.pop("_lost_sprinkler", None)
        runtime.update(latest_target=None, latest_targets=[], locked_target=None)


def _recalibrate(runtime):
    if NO_SPRINKLER:
        return False
    _debug_log(
        f"recalibrating from pos=({runtime['current_x']:.2f},{runtime['current_y']:.2f}) moves={runtime['movement_count']}",
        min_interval=1.0,
        key="recalibrate_start",
    )
    result, frame_time = _find_sprinkler_with_retry(runtime, return_frame_time=True)
    if not result:
        _debug_log("recalibration failed: no sprinkler found", min_interval=1.0, key="recalibrate_failed")
        return False

    tx, ty, distance, _label, _confidence = result[:5]
    spot_x, spot_y = agc.nearest_sprinkler_spot(runtime, tx, ty, frame_time=frame_time)
    walked_dx, walked_dy = agc.walk_displacement_since(runtime, frame_time)
    tx -= walked_dx
    ty -= walked_dy
    if not (math.isfinite(tx) and math.isfinite(ty)):
        return False
    distance = math.hypot(tx, ty)
    history = runtime["_walk_history"]
    with history.lock:
        if frame_time < history.last_anchor_frame:
            return False
        history.last_anchor_frame = frame_time
    if distance >= SPRINKLER_ARRIVAL_THRESHOLD:
        _debug_log(f"returning to sprinkler: move=({tx:.2f},{ty:.2f}) distance={distance:.2f}")
        if not _execute_movement(tx, ty):
            return False

    _clear_targets(runtime, (spot_x, spot_y), frame_time)
    runtime["movement_count"] = 0
    runtime["last_idle_return_time"] = time.time()
    runtime["last_anchor_time"] = time.time()
    _debug_log("recalibration complete")
    return True


def _should_recalibrate(runtime):
    if runtime["movement_count"] >= MOVEMENTS_BEFORE_RECALIBRATION:
        return True

    last_token_time = runtime.get("last_token_time", 0.0)
    if last_token_time and (time.time() - last_token_time) > NO_TOKEN_RECALIBRATION_TIMEOUT:
        return True

    return False


def _fallback_pattern():
    _debug_log("running fallback sweep pattern", min_interval=1.0, key="fallback")
    travel = 0.12 * max(size, 0.75)
    for _ in range(max(1, min(int(width), 2))):
        self.keyboard.multiWalk([tcfbkey, tclrkey], travel)
        self.keyboard.multiWalk([afcfbkey, afclrkey], travel)
        self.keyboard.multiWalk([tcfbkey, afclrkey], travel)
        self.keyboard.multiWalk([afcfbkey, tclrkey], travel)


def _initialise_runtime():
    agc.require_vision_deps()

    coreml_ok = agc.coreml_available()
    standard_candidates = [
        (MODEL_DIR / "token_detection_standard.mlmodelc", "coreml", "Standard"),
        (MODEL_DIR / "token_detection_standard.onnx", "opencv_onnx", "Standard"),
    ]
    if not coreml_ok:
        standard_candidates = standard_candidates[1:]  # a leftover Core ML model must not stop the ONNX download
    token_candidates = [candidate for candidate in standard_candidates if candidate[0].exists()]
    download_result = {}
    if not token_candidates:
        missing_model_names = ["token_detection_standard.onnx"]
        if coreml_ok:
            missing_model_names.append("token_detection_standard.mlmodelc")
        download_result = agc.check_missing_models("fuzzy_ai_gather", missing_model_names)
        token_candidates = [candidate for candidate in standard_candidates if candidate[0].exists()]
    if not token_candidates:
        failures = download_result.get("failures", {})
        detail = f" Download attempt failed: {'; '.join(failures.values())}" if failures else ""
        raise FileNotFoundError(
            f"No usable token AI model was found after attempting to download it. "
            f"Checked Standard models in {MODEL_DIR}.{detail}"
        )
    token_path, token_model_kind, token_model_label = token_candidates[0]
    if token_model_kind == "coreml":
        agc.require_coreml_or_raise()

    sprinkler_path, sprinkler_model_kind = agc.resolve_sprinkler_model(tag="fuzzy_ai_gather")

    capture = agc.build_capture(getattr(self, "robloxWindow", None), CAPTURE_BACKEND)
    token_crop_info = agc.token_crop_for_capture(capture)
    _debug_log(
        f"capture backend={capture['backend']} size={capture['width']}x{capture['height']} token_capture={token_crop_info['rect']} token_resize={token_crop_info['resize']} token_model={token_path} sprinkler_model={sprinkler_path or 'missing'}"
    )

    homography = agc.compute_homography(capture["width"], capture["height"])
    if homography is None:
        raise RuntimeError("Could not compute AI gather homography.")

    token_load_errors = []
    token_session = token_input = token_output = None
    for candidate_path, candidate_kind, candidate_label in token_candidates:
        try:
            if candidate_kind == "opencv_onnx":
                token_session, token_input, token_output = agc.load_onnx_model(candidate_path)
            else:
                token_session, token_input, token_output = agc.load_coreml_model(candidate_path)
            token_path = candidate_path
            token_model_kind = candidate_kind
            token_model_label = candidate_label
            break
        except Exception as exc:
            error_message = f"{candidate_label} ({candidate_path.name}): {exc}"
            token_load_errors.append(error_message)
            print(f"[fuzzy_ai_gather] token model load failed: {error_message}")
    else:
        raise RuntimeError("Could not load any token AI model: " + "; ".join(token_load_errors))

    if token_path.name == "token_detection_standard.onnx":
        agc.delete_model_path(MODEL_DIR / "token_detection_standard.mlmodelc", _debug_log)
    elif token_path.name == "token_detection_standard.mlmodelc":
        agc.delete_model_path(MODEL_DIR / "token_detection_standard.onnx", _debug_log)

    sprinkler_session, sprinkler_input, sprinkler_output = agc.load_sprinkler_session(
        sprinkler_path,
        sprinkler_model_kind,
        _debug_log,
    )

    return {
        "capture": capture,
        "token_crop": token_crop_info["rect"],
        "token_session": token_session,
        "token_input": token_input,
        "token_output": token_output,
        "token_model_kind": token_model_kind,
        "token_model_label": token_model_label,
        "token_model_path": str(token_path),
        "sprinkler_session": sprinkler_session,
        "sprinkler_input": sprinkler_input,
        "sprinkler_output": sprinkler_output,
        "sprinkler_model_kind": sprinkler_model_kind,
        "homography": homography,
        "current_x": 0.0,
        "current_y": 0.0,
        "movement_count": 0,
        "last_token_time": time.time(),
        "last_idle_return_time": time.time(),
        "last_no_target_sweep_time": time.time(),
        "sweep_index": 0,
        "idle_square_index": 0,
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
        "movement_active": False,
        "scan_lock": threading.Lock(),
        "sprinkler_infer_lock": threading.Lock(),
        "scanner_stop_event": None,
        "scanner_thread": None,
        "annotate_recording_frame": _annotate_recording_frame,
    }


runtime = _runtime_state()
if not runtime.get("ready"):
    agc.start_runtime(
        runtime,
        _initialise_runtime,
        _debug_log,
        lambda: f"runtime ready token_model={runtime['token_model_label']} kind={runtime['token_model_kind']} input={runtime['token_input']} output={runtime['token_output']} confidence={CONFIDENCE_THRESHOLD} ignored={sorted(IGNORED_TOKENS)} record={RECORD_VIDEO}",
    )


warmup_only = agc.coerce_bool(globals().get("pattern_ai_warmup_only"), False)

if not runtime.get("ready"):
    print(f"[fuzzy_ai_gather] {runtime.get('error', 'initialisation failed')}")
    if not warmup_only:
        _fallback_pattern()
elif warmup_only:
    _debug_log("warmup complete; movement skipped", min_interval=0.5, key="warmup")
else:
    try:
        runtime["sprinkler_spots"] = agc.sprinkler_spots(globals().get("pattern_sprinkler_spots"))
        runtime["field_dimensions"] = FIELD_DIMENSIONS if FIELD_DRIFT_COMPENSATION else None
        runtime["field_center"] = globals().get("pattern_field_center") if FIELD_DRIFT_COMPENSATION else None
        agc.enable_pose_tracking(runtime)
        if CATCH_STARS:
            runtime.setdefault("star_shower", star_shower.StarShower())
        agc.start_scanners(
            runtime, _scan_tokens_once, CONTINUOUS_SCAN_INTERVAL, _sprinkler_kwargs(), _anchor_kwargs(), _debug_log
        )
        agc.refresh_sprinkler_anchor(runtime, **_anchor_kwargs())

        catching = _catch_stars(runtime)
        if not catching and _should_recalibrate(runtime):
            _recalibrate(runtime)

        target = agc.locked_target(runtime) or agc.latest_target(runtime)
        if catching:
            pass
        elif target:
            _debug_log(
                f"target={target['name']} confidence={target['confidence']:.2f} score={target['score']:.2f} planned=({target['future_x']:.2f},{target['future_y']:.2f})",
                min_interval=0.25,
                key="target",
            )
            if not _execute_planned_movement(runtime):
                _execute_active_sweep(runtime)
        else:
            detections = runtime.get("latest_detections", [])
            _debug_log(
                f"no target from detections={len(detections)} pos=({runtime['current_x']:.2f},{runtime['current_y']:.2f})",
                min_interval=0.5,
                key="no_target",
            )
            now = time.time()
            rejected_reasons = {item.get("reason") for item in runtime.get("last_rejected_tokens", [])}
            recalibrated = False
            if detections and "hard_leash" in rejected_reasons and _recalibrate(runtime):
                runtime["last_token_time"] = time.time()
                recalibrated = True

            if recalibrated:
                pass
            elif SPROUT_IDLE_SQUARE and _execute_sprinkler_idle_square(runtime):
                pass
            elif not SPROUT_IDLE_SQUARE and _execute_active_sweep(runtime):
                pass
            elif now - runtime["last_idle_return_time"] >= IDLE_RETURN_INTERVAL:
                runtime["last_idle_return_time"] = now
                if _recalibrate(runtime):
                    runtime["last_token_time"] = time.time()
    except Exception as exc:
        runtime["ready"] = False
        runtime["error"] = str(exc)
        agc.release_video_writer(runtime, debug_log_fn=_debug_log)
        print(f"[fuzzy_ai_gather] runtime error: {exc}")
        _fallback_pattern()
