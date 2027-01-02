"""
Pattern: Mixed AI and Blue AI
Description: Uses CoreML models for token targeting and sprinkler returns.
Best for: Gathering where you want token chasing instead of a fixed path.
Blue AI also stays under your balloons: it takes the tokens by them first, and without a token it circles
under the most balloons. While a Pop Star is active and Bubble Bloat is below the amount to keep, it first pops the
bubbles by them, the gold ones before the others.
Width: How far from the start it goes, from close by at 1 to the whole field at 8, and the target clustering range.
Size: Scales each movement step so the pattern still respects the GUI controls.

Requirements:
- pyobjc-framework-CoreML
- opencv-python
- numpy
- mss or Pillow
- token_detection_standard.mlmodelc or token_detection_standard.onnx
- sprinkler_detection_standard.mlmodelc or sprinkler_detection_standard.onnx
- bubble_detection.mlmodelc or bubble_detection.onnx, only for the bubbles

- Version 3.1
"""

import heapq
import math
import time

from modules.misc import ai_gather_common as agc, balloons, bubbles

SPRINKLER_VIEW_DISTANCE = 5.0        # this close the sprinkler is well inside the picture
CONTINUOUS_SCAN_INTERVAL = 0.08
TARGET_LOCK_REACHED_DISTANCE = 0.18
LEASH_NEAR_TOKEN_ALLOWANCE = 2.25
UNDER_TOKEN_DISTANCE = 0.3           # this close to a duped token's spot it stops and waits for it
DUPED_TOKEN_LOST_SECONDS = 0.5       # a duped token not seen for this long is picked up
DUPED_TOKEN_REST_SECONDS = 6.0       # one that stayed isn't tried over and over
AWAY_FROM_BALLOONS_RANK = 1000       # added to a token's rank, so it comes after every token by the balloons
BALLOON_WALK_STEP = 4.0              # tiles walked toward the balloons or a bubble before looking for tokens again

ai = agc.AiPattern("fuzzy_ai_gather", "fuzzy_ai_gather", globals())
IDLE_RETURN_INTERVAL = ai.number("idle_return_interval", 1.5)
NO_TARGET_SWEEP_INTERVAL = ai.number("no_target_sweep_interval", 0.35)
NO_TOKEN_RECALIBRATION_TIMEOUT = ai.number("no_token_recalibration_timeout", 12.0)
MOVEMENTS_BEFORE_RECALIBRATION = ai.whole_number("movements_before_recalibration", 10)
TILES_BEFORE_RECALIBRATION = 40.0    # the tracked position drifts with every tile walked, so long walks count for more
SPRINKLER_ARRIVAL_THRESHOLD = ai.number("sprinkler_arrival_threshold", 0.8)
SPRINKLER_RESCAN_ATTEMPTS = ai.whole_number("sprinkler_rescan_attempts", 3)
SPRINKLER_RESCAN_DELAY = ai.number("sprinkler_rescan_delay", 0.3)
NO_SPRINKLER = ai.setting("sprinkler_spots") == []  # the Hive Hub blocks sprinklers
ai.drift_compensation = ai.drift_compensation and not NO_SPRINKLER
SPROUT_IDLE_SQUARE = ai.flag("sprout_idle_square") and not NO_SPRINKLER
UNDER_BALLOONS = ai.flag("gather_under_balloons")
# Pop bubbles until Bubble Bloat is this high. 0 never does, nor does a sprout gather, which stays at the sprinkler
BUBBLE_BLOAT = ai.number("bubble_bloat", 0) if UNDER_BALLOONS and not SPROUT_IDLE_SQUARE else 0
TOKEN_RANKS = {name: index for index, name in enumerate(ai.preferred_tokens)}

size, width = agc.parse_size_and_width(size, sizeword, width)
TOKEN_AREA = ai.token_area()


def onGatherEnd():
    runtime = ai.runtime    # asking again after finish() can give a new state, without the offset for the walk home
    ai.finish()
    bubbles.end_pop_star(runtime, ai.log)


def _token_labels(runtime):
    return runtime.get("token_labels", agc.LABELS_TOKENS)


def _recording_details(runtime):
    return {
        "token_model_label": runtime.get("token_model_label", "Standard"),
        "token_model_kind": runtime.get("token_model_kind", "unknown"),
        "rejected_tokens": list(runtime.get("last_rejected_tokens", [])),
    }


def _recording_status(overlay):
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


def _look_beside(runtime, frame):
    """Look for the balloons and bubbles at the same time as for the tokens, so they all show the same moment."""
    if not UNDER_BALLOONS:
        return []
    looks = [agc.run_beside(balloons.look, runtime, frame)]
    if BUBBLE_BLOAT and bubbles.watch_pop_star(runtime, frame, self, ai.log):
        bubbles.watch_bloat(runtime, self, ai.log)
    if bubbles.wanted(runtime, BUBBLE_BLOAT):
        looks.append(agc.run_beside(bubbles.look, runtime, frame))
    else:
        agc.show_boxes(runtime, "bubble", [])
    return looks


def _scan_tokens_once(runtime):
    stop_event = runtime.get("scanner_stop_event")
    detection_start = time.time()
    full_frame, detections, timings = agc.scan_token_frame(
        runtime, CONTINUOUS_SCAN_INTERVAL, ai.confidence, lambda frame: _look_beside(runtime, frame))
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

    agc.record_scan_timing(runtime, ai.log, *timings, scoring_elapsed, total_elapsed)
    ai.record_scan(runtime, full_frame, detections, target, lambda: _recording_details(runtime))
    ai.show_scan(runtime, detections, target, _token_labels(runtime))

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
    metrics = ai.leash_metrics(width, size, TOKEN_AREA)
    metrics.update({
        "max_consider": metrics["view"] + 1.0 + (0.15 * width),
        "cluster_radius": 1.6 + (0.1 * width),
        "toward_home_bonus": 1.4,
        "away_from_home_penalty": 0.8,
        "cluster_bonus_per_token": 0.25,
    })
    return metrics


def _beyond_leash(metrics, future_x, future_y, distance):
    if TOKEN_AREA and not agc.in_area(TOKEN_AREA, future_x, future_y):
        return True
    return math.hypot(future_x, future_y) > metrics["hard_leash"] and (
        metrics["field_bounded"] or distance > LEASH_NEAR_TOKEN_ALLOWANCE
    )


def _stood_under(runtime, shift):
    """The duped token the player was last under, where position corrections put it now. None after a while."""
    last = runtime.get("stood_under")
    if not last or time.monotonic() > last["until"]:
        return None
    return agc.shift_target_dict(last, shift[0] - last["shift"][0], shift[1] - last["shift"][1])


def _find_best_token(runtime, detections):
    metrics = _token_metrics()
    with agc.scan_lock_for(runtime):
        history = runtime.get("_walk_history")
        current_x, current_y = agc.pose_at(runtime, runtime.get("token_frame_time"))
        base_shift = runtime.get("_anchor_shift", (0.0, 0.0))
    current_dist = math.hypot(current_x, current_y)

    labels = _token_labels(runtime)
    over_field = balloons.known(runtime) if UNDER_BALLOONS else []
    stood_under = _stood_under(runtime, base_shift)
    candidates = []
    rejected = []
    def record_rejected(item):
        if len(rejected) < 8:
            rejected.append(item)

    for box, class_id, confidence in detections:
        token_name = labels.get(class_id)
        if not token_name:
            record_rejected({"class_id": class_id, "reason": "unknown", "confidence": confidence})
            continue
        if token_name in ai.ignored_tokens:
            record_rejected({"name": token_name, "reason": "ignored", "confidence": confidence})
            continue

        offset = agc.box_offset(runtime, box, token_name)
        if offset is None:
            record_rejected({"name": token_name, "reason": "not_placed", "confidence": confidence})
            continue
        tx, ty = offset
        distance = math.hypot(tx, ty)

        if distance > metrics["max_consider"]:
            record_rejected({"name": token_name, "reason": "too_far", "confidence": confidence, "distance": distance, "tx": tx, "ty": ty})
            continue

        future_x = current_x + tx
        future_y = current_y + ty
        future_dist = math.hypot(future_x, future_y)
        if agc.same_token_candidate(
                stood_under, {"name": token_name, "future_x": future_x, "future_y": future_y}, agc.TARGET_LOCK_SWITCH_DISTANCE):
            record_rejected({"name": token_name, "reason": "stood_under", "confidence": confidence})
            continue
        if _beyond_leash(metrics, future_x, future_y, distance):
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
        priority_rank = _get_priority_rank(token_name)
        if over_field:
            score *= 1.0 + 0.35 * min(balloons.shade_at(over_field, future_x, future_y), balloons.MAX_SHADE)
            if not balloons.shade_at(over_field, future_x, future_y, balloons.SHADE_RADIUS + balloons.NEAR_SHADE):
                priority_rank += AWAY_FROM_BALLOONS_RANK
        candidates.append(
            {
                "name": token_name,
                "box": box,
                "tx": tx,
                "ty": ty,
                "future_x": future_x,
                "future_y": future_y,
                "score": score,
                "priority_rank": priority_rank,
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
        # the player can have finished waiting under one of these while they were scored
        stood_under = _stood_under(runtime, cur_shift)
        ranked_candidates = [candidate for candidate in ranked_candidates
                             if not agc.same_token_candidate(stood_under, candidate, agc.TARGET_LOCK_SWITCH_DISTANCE)]
        runtime["latest_targets"] = [dict(candidate) for candidate in ranked_candidates]
    return ranked_candidates[0] if ranked_candidates else None


def _execute_movement(runtime, tx, ty, update_token_time=True):
    if math.hypot(tx, ty) <= 0.001:
        return False
    moved = ai.walk(runtime, tx, ty)
    if moved and update_token_time:
        runtime["last_token_time"] = time.time()
    return moved


def _walk_under_balloons(runtime, metrics, step_index):
    """A step toward the most balloons or around under them. Returns whether it walked."""
    x, y = runtime["current_x"], runtime["current_y"]
    point = balloons.next_step(
        balloons.known(runtime), x, y, step_index, lambda px, py: not _beyond_leash(metrics, px, py, math.inf))
    if point is None:
        return False
    tx, ty = point[0] - x, point[1] - y
    scale = min(1.0, BALLOON_WALK_STEP / max(math.hypot(tx, ty), 0.001))
    ai.log(f"walking under balloons move=({tx * scale:.2f},{ty * scale:.2f})", min_interval=0.5, key="under_balloons")
    return _execute_movement(runtime, tx * scale, ty * scale)


def _walk_to_bubble(runtime):
    """A step toward a bubble by the balloons while they are worth popping. Returns whether it walked."""
    if not bubbles.wanted(runtime, BUBBLE_BLOAT):
        return False
    x, y = runtime["current_x"], runtime["current_y"]
    metrics = _token_metrics()
    bubble = bubbles.next_bubble(
        runtime, balloons.known(runtime), x, y, lambda px, py: not _beyond_leash(metrics, px, py, math.inf), BALLOON_WALK_STEP)
    if bubble is None:
        return False
    tx, ty = bubble[0] - x, bubble[1] - y
    scale = min(1.0, BALLOON_WALK_STEP / max(math.hypot(tx, ty), 0.001))
    ai.log(f"walking to a bubble move=({tx * scale:.2f},{ty * scale:.2f})", min_interval=0.5, key="bubble")
    bubbles.count_walk(runtime, scale == 1.0)
    if scale == 1.0:
        bubbles.pop(runtime, *bubble)
    agc.clear_locked_target(runtime)   # by the time the bubbles are gone, another token can be better
    return _execute_movement(runtime, tx * scale, ty * scale)


def _execute_active_sweep(runtime):
    now = time.time()
    if now - runtime.get("last_no_target_sweep_time", 0.0) < NO_TARGET_SWEEP_INTERVAL:
        return False

    runtime["last_no_target_sweep_time"] = now
    metrics = _token_metrics()
    step = max(0.18, min(0.45, 0.18 + (0.05 * size)))
    sweep_index = int(runtime.get("sweep_index", 0))
    runtime["sweep_index"] = sweep_index + 1
    if UNDER_BALLOONS and _walk_under_balloons(runtime, metrics, sweep_index):
        return True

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


def _latest_target(runtime):
    with agc.scan_lock_for(runtime):
        lineup = runtime.get("latest_targets")
        if lineup:
            return dict(lineup[0])
    return agc.latest_target(runtime)


def _pop_lineup_target(runtime, excluded):
    """The best target from the last scan that isn't the excluded one. It and the ones before it leave the list."""
    with agc.scan_lock_for(runtime):
        lineup = runtime.get("latest_targets", [])
        for index, target in enumerate(lineup):
            if not agc.same_token_candidate(excluded, target, agc.TARGET_LOCK_SWITCH_DISTANCE):
                runtime["latest_targets"] = lineup[index + 1:]
                return dict(target)
        runtime["latest_targets"] = []
    return None


def _execute_planned_movement(runtime):
    shift = runtime.get("_anchor_shift")
    latest = _latest_target(runtime)
    target = agc.follow_target(
        runtime, latest, TARGET_LOCK_REACHED_DISTANCE,
        next_target=lambda locked, reached: _pop_lineup_target(runtime, locked) or latest,
        outranks=lambda newer, locked: newer["priority_rank"] < locked["priority_rank"],
    )
    if not target:
        return False

    remaining_x, remaining_y = agc.distance_left(runtime, target)
    if math.hypot(remaining_x, remaining_y) <= agc.MIN_MOVE_DISTANCE:
        agc.clear_locked_target(runtime)
        target = _pop_lineup_target(runtime, target)
        if not target:
            return False
        remaining_x, remaining_y = agc.distance_left(runtime, target)
        if math.hypot(remaining_x, remaining_y) <= agc.MIN_MOVE_DISTANCE:
            return False
        agc.lock_target(runtime, target)

    # An anchor can move even a locked target past the boundary after scoring.
    if shift != runtime.get("_anchor_shift") or _beyond_leash(
        _token_metrics(), target["future_x"], target["future_y"], math.hypot(remaining_x, remaining_y)
    ):
        agc.clear_locked_target(runtime)
        return False
    ai.log(
        f"moving toward planned target={target['name']} remaining=({remaining_x:.2f},{remaining_y:.2f}) score={target['score']:.2f}",
        min_interval=0.25,
        key="planned_move",
    )
    return _execute_movement(runtime, remaining_x, remaining_y)


def _stand_under(runtime, target):
    """Wait under a duped token: it only counts after the player has stood there for a second. Returns whether it waited."""
    if not agc.hovers(target["name"]):
        return False
    now = time.monotonic()
    stand = target.get("stand")
    if math.hypot(*agc.distance_left(runtime, target)) > (agc.HOVER_REACH if stand else UNDER_TOKEN_DISTANCE):
        return False
    stand = dict(stand or {"until": now + agc.HOVER_SECONDS, "seen": now})
    labels = _token_labels(runtime)
    if any(labels.get(class_id) == target["name"] for _box, class_id, _confidence in runtime.get("latest_detections", [])):
        stand["seen"] = now
    latest = _latest_target(runtime)
    if latest and latest["priority_rank"] < target["priority_rank"]:
        return False
    if now >= stand["until"] or now - stand["seen"] > DUPED_TOKEN_LOST_SECONDS:
        with agc.scan_lock_for(runtime):
            runtime["stood_under"] = {
                "name": target["name"], "future_x": target["future_x"], "future_y": target["future_y"],
                "until": now + DUPED_TOKEN_REST_SECONDS, "shift": runtime.get("_anchor_shift", (0.0, 0.0))}
            runtime["latest_targets"] = [
                item for item in runtime.get("latest_targets", [])
                if not agc.same_token_candidate(target, item, agc.TARGET_LOCK_SWITCH_DISTANCE)]
            runtime.update(locked_target=None, latest_target=None)
        return False
    target["stand"] = stand
    target["last_seen"] = runtime["last_token_time"] = time.time()
    agc.set_locked_target(runtime, target)
    ai.log(f"waiting under {target['name']}", min_interval=0.5, key="under_token")
    time.sleep(0.05)
    return True


def _find_sprinkler_with_retry(runtime):
    """The sprinkler and when its frame was taken, or (None, 0.0)."""
    for attempt in range(SPRINKLER_RESCAN_ATTEMPTS):
        result, frame_time = ai.find_sprinkler(runtime, return_frame_time=True)
        if result:
            ai.log(
                f"sprinkler found on attempt {attempt + 1}: label={result[3]} confidence={result[4]:.2f} distance={result[2]:.2f}",
                min_interval=1.0,
                key="sprinkler_found",
            )
            return result, frame_time
        ai.log(
            f"sprinkler scan attempt {attempt + 1}/{SPRINKLER_RESCAN_ATTEMPTS} found no match",
            min_interval=1.0,
            key="sprinkler_missing",
        )
        if attempt < SPRINKLER_RESCAN_ATTEMPTS - 1:
            time.sleep(SPRINKLER_RESCAN_DELAY)
    return None, 0.0


def _reset_position(runtime, spot, frame_time):
    """Put the player on the sprinkler spot it just walked to, and forget the targets placed from the old position."""
    with agc.scan_lock_for(runtime):
        history = runtime["_walk_history"]
        with history.lock:
            # Don't undo a newer passive fix received during the return walk.
            if frame_time >= history.last_anchor_frame:
                sx, sy = runtime.get("_anchor_shift", (0.0, 0.0))
                runtime["_anchor_shift"] = (
                    sx + spot[0] - runtime["current_x"],
                    sy + spot[1] - runtime["current_y"],
                )
                runtime["current_x"], runtime["current_y"] = spot
                runtime.pop("_lost_sprinkler", None)
        runtime.update(latest_target=None, latest_targets=[], locked_target=None)


def _walk_back_to_sprinkler(runtime):
    """Far from it the sprinkler is off screen or too small to find, and the tracked position would go on drifting. Walks to
    where it should be. Returns whether it did."""
    x, y = runtime["current_x"], runtime["current_y"]
    tx, ty = agc.nearest_sprinkler_spot(runtime, 0.0, 0.0)
    tx, ty = tx - x, ty - y
    if math.hypot(tx, ty) < SPRINKLER_VIEW_DISTANCE:
        return False
    ai.log(f"sprinkler not found, walking back to it: move=({tx:.2f},{ty:.2f})")
    # found or not, the next try waits for more walking
    runtime["movement_count"] = 0
    runtime["tiles_walked"] = 0.0
    return _execute_movement(runtime, tx, ty, update_token_time=False)


def _recalibrate(runtime):
    if NO_SPRINKLER:
        return False
    ai.log(
        f"recalibrating from pos=({runtime['current_x']:.2f},{runtime['current_y']:.2f}) moves={runtime['movement_count']}",
        min_interval=1.0,
        key="recalibrate_start",
    )
    result, frame_time = _find_sprinkler_with_retry(runtime)
    if not result and _walk_back_to_sprinkler(runtime):
        result, frame_time = _find_sprinkler_with_retry(runtime)
    if not result:
        ai.log("recalibration failed: no sprinkler found", min_interval=1.0, key="recalibrate_failed")
        return False

    tx, ty = result[:2]
    spot = agc.nearest_sprinkler_spot(runtime, tx, ty, frame_time=frame_time)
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
        ai.log(f"returning to sprinkler: move=({tx:.2f},{ty:.2f}) distance={distance:.2f}")
        if not _execute_movement(runtime, tx, ty):
            return False

    _reset_position(runtime, spot, frame_time)
    runtime["movement_count"] = 0
    runtime["tiles_walked"] = 0.0
    runtime["last_idle_return_time"] = time.time()
    runtime["last_anchor_time"] = time.time()
    ai.log("recalibration complete")
    return True


def _should_recalibrate(runtime):
    if runtime["movement_count"] >= MOVEMENTS_BEFORE_RECALIBRATION or runtime.get("tiles_walked", 0.0) >= TILES_BEFORE_RECALIBRATION:
        return True

    last_token_time = runtime.get("last_token_time", 0.0)
    if last_token_time and (time.time() - last_token_time) > NO_TOKEN_RECALIBRATION_TIMEOUT:
        return True

    return False


def _gather_cycle(runtime):
    ai.refresh_anchor(runtime)

    if _should_recalibrate(runtime):
        _recalibrate(runtime)

    if _walk_to_bubble(runtime):
        return

    target = agc.locked_target(runtime) or agc.latest_target(runtime)
    if target and _stand_under(runtime, target):
        return
    if target:
        ai.log(
            f"target={target['name']} confidence={target['confidence']:.2f} score={target['score']:.2f} planned=({target['future_x']:.2f},{target['future_y']:.2f})",
            min_interval=0.25,
            key="target",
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


def _load_bubble_model(runtime):
    # Mixed AI shares this runtime, so it can be ready without the model.
    if BUBBLE_BLOAT and "bubble_session" not in runtime:
        runtime.update(bubbles.load_model(ai.name))


def _initialise():
    runtime = ai.initialise_token_runtime(_annotate_recording_frame)
    _load_bubble_model(runtime)
    return runtime


ai.run(
    initialise_fn=_initialise,
    prepare_fn=_load_bubble_model,
    ready_message_fn=lambda: f"runtime ready token_model={ai.runtime['token_model_label']} kind={ai.runtime['token_model_kind']} input={ai.runtime['token_input']} output={ai.runtime['token_output']} confidence={ai.confidence} ignored={sorted(ai.ignored_tokens)} record={ai.record_video}",
    scan_fn=_scan_tokens_once,
    scan_interval=CONTINUOUS_SCAN_INTERVAL,
    cycle_fn=_gather_cycle,
    fallback_fn=lambda: ai.fallback_sweep(size, max(1, min(width, 2))),
    track_walks=True,
)
