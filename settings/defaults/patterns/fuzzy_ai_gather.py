"""
Pattern: General AI and Blue AI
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
import time

from modules.misc import ai_gather_common as agc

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
TARGET_LOCK_REACHED_DISTANCE = 0.18
LEASH_NEAR_TOKEN_ALLOWANCE = 2.25

PREFERRED_TOKENS = {}
IGNORED_TOKENS = set()
_DEBUG_LOG_TIMES = {}

LABELS_TOKENS = agc.LABELS_TOKENS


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
SPROUT_IDLE_SQUARE = agc.coerce_bool(globals().get("pattern_sprout_idle_square"), False)


size, width = agc.parse_size_and_width(size, sizeword, width)


def onGatherEnd():
    ai.finish()


def _token_labels(runtime):
    return runtime.get("token_labels", agc.LABELS_TOKENS)


def _recording_details(runtime):
    return {
        "token_model_label": runtime.get("token_model_label", "Standard"),
        "token_model_kind": runtime.get("token_model_kind", "unknown"),
        "rejected_tokens": list(runtime.get("last_rejected_tokens", [])),
    }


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
        f"token_model={overlay.get('token_model_label', 'Standard')} ({overlay.get('token_model_kind', 'unknown')}) tokens={len(overlay.get('detections', []))} candidates={overlay.get('candidate_count', 0)} pos=({overlay.get('current_x', 0.0):.2f},{overlay.get('current_y', 0.0):.2f}) moves={overlay.get('movement_count', 0)}",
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
    return status_lines


def _annotate_recording_frame(runtime, frame):
    return ai.annotate_recording(runtime, frame, _token_labels(runtime), _recording_status)


def _discard_stale_scan(runtime, stop_event):
    with agc.scan_lock_for(runtime):
        if not agc.scan_stopped(stop_event):
            runtime.update(latest_target=None, latest_targets=[], locked_target=None, latest_detections=[])
    return [], None


def _scan_tokens_once(runtime):
    stop_event = runtime.get("scanner_stop_event")
    detection_start = time.time()
    full_frame, detections, timings = agc.scan_token_frame(runtime, CONTINUOUS_SCAN_INTERVAL, CONFIDENCE_THRESHOLD)
    if full_frame is None:
        return _discard_stale_scan(runtime, stop_event)
    # A scan that outlived its scanner being stopped must not store a target for the next gather.
    if agc.scan_stopped(stop_event):
        return detections, None
    if agc.capture_stalled(runtime):
        return _discard_stale_scan(runtime, stop_event)
    scoring_start = time.time()
    target = ai.best_target(runtime, detections, _find_best_token)
    scoring_elapsed = time.time() - scoring_start
    total_elapsed = time.time() - detection_start

    agc.record_scan_timing(runtime, _debug_log, *timings, scoring_elapsed, total_elapsed)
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


def _get_priority_rank(token_name):
    return TOKEN_RANKS.get(token_name, len(TOKEN_RANKS) + 100)


def _token_metrics():
    metrics = ai.leash_metrics(width, size)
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

    labels = _token_labels(runtime)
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
        if token_name in ai.ignored_tokens:
            record_rejected({"name": token_name, "reason": "ignored", "confidence": confidence})
            continue

        tx, ty = agc.box_offset(runtime, box)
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

        score = proximity * direction_score * (math.log(ai.preferred_tokens.get(token_name, 1) + 1.0) + 1.0)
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


def _execute_movement(runtime, tx, ty, update_token_time=True):
    if math.hypot(tx, ty) <= 0.001:
        return False
    moved = ai.walk(runtime, tx, ty)
    if moved and update_token_time:
        runtime["last_token_time"] = time.time()
    return moved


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
    if current_dist > metrics["soft_leash"]:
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

    ai.log(
        f"active sweep move=({tx:.2f},{ty:.2f}) pos=({current_x:.2f},{current_y:.2f})",
        min_interval=0.5,
        key="active_sweep",
    )
    return _execute_movement(runtime, tx, ty)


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
    ai.log(
        f"idle sprinkler square move=({tx:.2f},{ty:.2f}) pos=({current_x:.2f},{current_y:.2f})",
        min_interval=0.5,
        key="idle_sprinkler_square",
    )
    return _execute_movement(runtime, tx, ty, update_token_time=False)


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


def _execute_planned_movement(runtime):
    shift = runtime.get("_anchor_shift")
    target = _select_movement_target(runtime)
    if not target:
        return False

    remaining_x = float(target["future_x"]) - runtime["current_x"]
    remaining_y = float(target["future_y"]) - runtime["current_y"]
    if math.hypot(remaining_x, remaining_y) <= CONTINUOUS_MIN_REPLAN_DISTANCE:
        agc.clear_locked_target(runtime)
        target = _pop_lineup_target(runtime, target)
        if not target:
            return False
        remaining_x = float(next_target["future_x"]) - runtime["current_x"]
        remaining_y = float(next_target["future_y"]) - runtime["current_y"]
        if math.hypot(remaining_x, remaining_y) <= CONTINUOUS_MIN_REPLAN_DISTANCE:
            return False
        agc.lock_target(runtime, target)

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
    return _execute_movement(runtime, remaining_x, remaining_y)


def _find_sprinkler_with_retry(runtime, return_frame_time=False):
    for attempt in range(SPRINKLER_RESCAN_ATTEMPTS):
        result, frame_time = agc.find_sprinkler(runtime, return_frame_time=True, **_sprinkler_kwargs())
        if result:
            ai.log(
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
    ai.log(
        f"recalibrating from pos=({runtime['current_x']:.2f},{runtime['current_y']:.2f}) moves={runtime['movement_count']}",
        min_interval=1.0,
        key="recalibrate_start",
    )
    result, frame_time = _find_sprinkler_with_retry(runtime, return_frame_time=True)
    if not result:
        ai.log("recalibration failed: no sprinkler found", min_interval=1.0, key="recalibrate_failed")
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


def _gather_cycle(runtime):
    ai.refresh_anchor(runtime)

    if _should_recalibrate(runtime):
        _recalibrate(runtime)

def _initialise_runtime():
    return agc.initialise_token_runtime(
        getattr(self, "robloxWindow", None), CAPTURE_BACKEND, "fuzzy_ai_gather", _debug_log,
        annotate_recording_frame=_annotate_recording_frame,
    )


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
        agc.start_scanners(
            runtime, _scan_tokens_once, CONTINUOUS_SCAN_INTERVAL, _sprinkler_kwargs(), _anchor_kwargs(), _debug_log
        )
        if not _execute_planned_movement(runtime):
            _execute_active_sweep(runtime)
        return

    detections = runtime.get("latest_detections", [])
    ai.log(
        f"no target from detections={len(detections)} pos=({runtime['current_x']:.2f},{runtime['current_y']:.2f})",
        min_interval=0.5,
        key="no_target",
    )
    now = time.time()
    rejected_reasons = {item.get("reason") for item in runtime.get("last_rejected_tokens", [])}
    if detections and "hard_leash" in rejected_reasons and _recalibrate(runtime):
        runtime["last_token_time"] = time.time()
        return
    if _execute_sprinkler_idle_square(runtime) if SPROUT_IDLE_SQUARE else _execute_active_sweep(runtime):
        return
    if now - runtime["last_idle_return_time"] >= IDLE_RETURN_INTERVAL:
        runtime["last_idle_return_time"] = now
        if _recalibrate(runtime):
            runtime["last_token_time"] = time.time()


ai.run(
    initialise_fn=lambda: ai.initialise_token_runtime(_annotate_recording_frame),
    ready_message_fn=lambda: f"runtime ready token_model={ai.runtime['token_model_label']} kind={ai.runtime['token_model_kind']} input={ai.runtime['token_input']} output={ai.runtime['token_output']} confidence={ai.confidence} ignored={sorted(ai.ignored_tokens)} record={ai.record_video}",
    scan_fn=_scan_tokens_once,
    scan_interval=CONTINUOUS_SCAN_INTERVAL,
    cycle_fn=_gather_cycle,
    fallback_fn=lambda: ai.fallback_sweep(size, max(1, min(width, 2))),
)
