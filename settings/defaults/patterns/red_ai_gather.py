"""
Pattern: Red AI
Description: Plays Precise Bee's targets for a red hive. It fills all three to keep Precision up, takes only the
far one for Precise Marks the rest of the time, stands in marks and stays put when nothing is worth walking to.
Best for: Red hives with Precise Bee in Pepper, Rose or Strawberry.
Width and size: How far from the start it goes for tokens, up to the whole field at width 8. Targets, Precise
Marks and, while Precision is needed, Target Practice tokens are followed across the whole field at any width.

Uses the same token and sprinkler models as Fuzzy AI Gather. The decisions are in modules/misc/red_ai.py.
"""

import math
import time
from collections import deque

import cv2
import numpy as np

from modules.controls.sleep import InterruptRequested, is_stopped, paused_seconds
from modules.misc import ai_gather_common as agc
from modules.misc import red_ai

CYCLE_SECONDS = 1.0         # then the gather checks its time limit, and the buffs and the sprinkler are looked at again
# The player stands still for that, up to a second, and a target only lasts about three. So while there are targets
# to walk to it isn't done until this long after the last time.
TARGET_CYCLE_SECONDS = 4.0
PACE_CHANGE = 0.2       # a walk is planned again when the real pace turns out to be this much off
SCAN_INTERVAL = 0.05
LEASH_HARD_MARGIN = 2.5
# Tiles past the last flowers that targets are still followed. The far ones often lie right on the edge, so this
# is room for position error.
FIELD_EDGE_MARGIN = 2.0
MOVES_BEFORE_RECALIBRATION = 10
RECALIBRATION_INTERVAL = 1.5
SPRINKLER_SEEN_CONFIDENCE = 0.3     # enough to know the sprinkler is where it should be
SPRINKLER_LOOK_WAIT = 0.15
MAX_FRAME_AGE = 1.0     # seconds; an older picture doesn't show where the player is
PATH_POINTS = 2000      # about 20 seconds of walking
# Start emptying the bag this many percent before the gather's backpack limit ends the gather.
CONVERT_BEFORE_LIMIT = 10
STACK_READ_INTERVAL = 4.0   # reading the number of Precision stacks takes about a tenth of a second

(
    SPRINKLER_CONFIDENCE_THRESHOLD,
    MAX_SPRINKLER_DISTANCE,
    TARGET_SPRINKLER_LABEL,
    FIELD_DRIFT_COMPENSATION,
    FIELD_DIMENSIONS,
    USE_SPRINKLER_MODEL_FOR_DRIFT_COMPENSATION,
    CAPTURE_BACKEND,
    DEBUG_MODE,
    _RECORD_VIDEO,
    _RECORD_VIDEO_FPS,
) = agc.common_pattern_settings(globals(), 0.6, 10.0, False, False, 12.0)
LIVE_OVERLAY = agc.coerce_bool(globals().get("pattern_live_overlay"), False)
CONFIDENCE_THRESHOLD = agc.coerce_float(globals().get("pattern_confidence_threshold"), 0.3)
BACKPACK_LIMIT = agc.coerce_float(globals().get("pattern_backpack_limit"), 100.0)
STAND_ON_TARGETS = agc.coerce_bool(globals().get("pattern_stand_on_targets"), False)
PLAN = red_ai.make_plan(globals().get("pattern_red_ai_plan"))
TOKEN_ORDER = tuple(agc.preferred_token_weights(globals().get("pattern_preferred_tokens"), {}))
# the token lists never turn targets or marks off here
IGNORED_TOKENS = agc.ignored_token_names(globals().get("pattern_ignored_tokens"), set()) - set(red_ai.TARGET_KINDS) - set(red_ai.MARK_REACH)
_DEBUG_LOG_TIMES = {}

size, width = agc.parse_size_and_width(size, sizeword, width)
TOKEN_AREA = agc.token_area(
    globals().get("pattern_field_flowers"), globals().get("pattern_field_center")
) if globals().get("pattern_field_axis_aligned") else None
LEASH = agc.leash_metrics(width, size, FIELD_DRIFT_COMPENSATION, FIELD_DIMENSIONS, LEASH_HARD_MARGIN, TOKEN_AREA)["hard_leash"]
FIELD = agc.field_bounds(
    globals().get("pattern_field_flowers"), globals().get("pattern_field_center"), FIELD_EDGE_MARGIN
) if globals().get("pattern_field_axis_aligned") else None


def _debug_log(message, min_interval=0.0, key=None):
    agc.debug_log("red_ai_gather", message, DEBUG_MODE, min_interval=min_interval, key=key, log_times=_DEBUG_LOG_TIMES)


def _runtime_state():
    return agc.get_runtime_state(self, "_red_ai_gather_state", "_RED_AI_GATHER_STATE", globals())


def _sprinkler_kwargs():
    return {
        "confidence_threshold": SPRINKLER_CONFIDENCE_THRESHOLD,
        "max_distance": MAX_SPRINKLER_DISTANCE,
        "target_label": TARGET_SPRINKLER_LABEL,
    }


def onGatherEnd():
    state = _runtime_state()
    agc.shutdown_runtime(state, _debug_log)
    # the next gather starts with nothing remembered
    state["red_brain"] = None


def _initialise_runtime():
    return agc.initialise_token_runtime(
        getattr(self, "robloxWindow", None), CAPTURE_BACKEND, "red_ai_gather", _debug_log
    )


def _position(runtime):
    return runtime["current_x"], runtime["current_y"]


def _ground_offset(runtime, name, box):
    """Tiles from the player to a detection, or None for one that can't be placed. relative_distance reads a point 15 px above
    the ground, where tokens float. Targets lie on the ground, a mark's sign stands on it and duped tokens hang high over it."""
    x1, y1, x2, y2 = box
    x, y = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    if name in red_ai.MARK_REACH:
        y = y2
    x, y = agc.model_point_to_capture(runtime, x, y)
    if red_ai.hovers(name):
        return agc.spot_at_height(x, y, runtime["capture"]["width"], runtime["capture"]["height"], red_ai.HOVER_HEIGHT)
    if name in red_ai.MARK_REACH or name in red_ai.TARGET_KINDS:
        y -= 15
    return agc.relative_distance(x, y, runtime["homography"])


def _view(runtime, x, y, area=None):
    """Whether a spot on the ground was inside an area of the frame, for a player at (x, y). Without an area, the part the
    model gets."""
    left, top, crop_w, crop_h = area or runtime["token_crop"]
    to_screen = np.linalg.inv(runtime["homography"])
    edge = crop_h * 0.05    # a target cut off by the edge may not be detected

    def in_view(tx, ty):
        point = np.array([[[tx - x, y - ty]]], dtype=np.float32)
        px, py = cv2.perspectiveTransform(point, to_screen)[0][0]
        return left + edge <= px <= left + crop_w - edge and top + edge <= py <= top + crop_h - edge

    return in_view


def _target_area(runtime, frame):
    """The (left, top, width, height) of a frame to look for target rings in. The model only gets the middle of the frame,
    but a target can lie near the bottom or a side, and is only there for three seconds."""
    top = runtime["token_crop"][1]
    return 0, top, frame.shape[1], frame.shape[0] - top


def _scan_once(runtime):
    stop_event = runtime.get("scanner_stop_event")
    started = time.time()
    asked = time.monotonic()
    frame, detections, timings = agc.scan_token_frame(
        runtime, SCAN_INTERVAL, min(CONFIDENCE_THRESHOLD, *red_ai.TARGET_CONFIDENCE.values()))
    taken = runtime["token_frame_time"]
    # How old it was when read, so that a slow model doesn't make every picture too old.
    if asked - taken > MAX_FRAME_AGE:
        with agc.scan_lock_for(runtime):
            if not agc.scan_stopped(stop_event):
                runtime["red_brain"].forget()
        return
    if taken == runtime.get("red_scanned"):
        return      # it would count as a second sighting
    runtime["red_scanned"] = taken
    labels = runtime["token_labels"]
    detections = red_ai.sure_detections(detections, labels, CONFIDENCE_THRESHOLD)
    rings = [(agc.capture_box_to_model(runtime, box), class_id, 1.0)
             for class_id, box in red_ai.find_target_rings(frame, _target_area(runtime, frame), runtime["homography"])]
    detections = red_ai.merge_rings(detections, rings, labels)
    placed = [(labels[class_id], _ground_offset(runtime, labels[class_id], box))
              for box, class_id, _confidence in detections if class_id in labels]
    offsets = [(name, *spot) for name, spot in placed if spot]
    delay = runtime["red_delay"]
    history = runtime["red_path"]
    path = tuple(history)
    delay.learn(path, runtime["token_frame_time"], offsets)
    shown_at = runtime["token_frame_time"] - delay.seconds
    runtime["red_pace"].learn(shown_at, offsets)
    x, y = red_ai.position_at(path, shown_at, _position(runtime))
    was_near = red_ai.came_near(path, shown_at - red_ai.TARGET_LIFE, (x, y))
    seen = [(name, x + tx, y + ty) for name, tx, ty in offsets]
    _debug_log(f"frame delay={delay.seconds:.2f}s pace={runtime['red_pace'].scales}", 5.0, "delay")
    scored = time.time()
    with agc.scan_lock_for(runtime):
        # A scan that outlived its scanner being stopped must not reach the next gather.
        # Neither must one whose spots were placed before the position was corrected.
        if agc.scan_stopped(stop_event) or runtime["red_path"] is not history:
            return
        # When the frame was taken, not now: a slow computer reads it seconds later, and it may still show what the
        # player has picked up or hit since.
        runtime["red_brain"].observe(seen, runtime["token_frame_time"], _view(runtime, x, y), was_near,
                                     _view(runtime, x, y, _target_area(runtime, frame)))
        runtime["latest_scan_time"] = time.time()
    agc.record_scan_timing(runtime, _debug_log, *timings, time.time() - scored, time.time() - started)
    agc.publish_live_overlay(runtime, LIVE_OVERLAY, detections, None, labels, IGNORED_TOKENS)


def _target_waiting(runtime):
    with agc.scan_lock_for(runtime):
        return runtime["red_brain"].target_waiting(_position(runtime), time.monotonic())


def _read_precision(runtime, strip):
    """The (stacks, seconds left) of Precision on the buff bar, or None."""
    scale = self.buffDetector._stripScale(strip)
    found = red_ai.find_precision(strip, scale)
    if found is None:
        return None
    left, share = found
    stacks = runtime["red_brain"].icon_stacks or 0
    # stacks only go away together with the icon, so a full count needs no second look
    if (stacks < PLAN.stacks and time.monotonic() - runtime.get("stacks_read_at", -math.inf) >= STACK_READ_INTERVAL
            and not _target_waiting(runtime)):
        runtime["stacks_read_at"] = time.monotonic()
        try:
            icon = red_ai.BUFF_TILE * scale
            stacks = float(self.buffDetector.getBuffQuantityFromDetectedRect(strip, (left, 0, icon, icon), xOffset=0))
        except ValueError:
            stacks = 0
        stacks = int(stacks) if stacks <= 10 else 0     # a misread, so keep filling
    return stacks, share * red_ai.PRECISION_SECONDS


def _read_buffs(runtime):
    strip = cv2.cvtColor(self.buffDetector.screenshotBuffArea(), cv2.COLOR_BGRA2BGR)
    precision = _read_precision(runtime, strip)
    star = red_ai.star_running(strip, self.buffDetector._stripScale(strip))
    convert_at = BACKPACK_LIMIT if BACKPACK_LIMIT <= CONVERT_BEFORE_LIMIT else BACKPACK_LIMIT - CONVERT_BEFORE_LIMIT
    bag_full = self.getBackpack() >= convert_at
    with agc.scan_lock_for(runtime):
        runtime["red_brain"].read_buffs(time.monotonic(), precision, star, bag_full)


def _walk(runtime, end, should_stop):
    """Walk to a position, tracking where the player is on the way. Returns whether it got there."""
    path = runtime["red_path"]
    lock = agc.scan_lock_for(runtime)
    pace = runtime["red_pace"]
    runtime["movement_active"] = True
    moved = False
    with lock:
        start_pos = _position(runtime)
        path.append((time.monotonic(), *start_pos))
    try:
        tx, ty = end[0] - start_pos[0], end[1] - start_pos[1]
        for kind, keys, tiles in agc.movement_segments(tx, ty, tcfbkey, afcfbkey, tclrkey, afclrkey):
            if is_stopped() or self.keyboard.currentSpeed() <= 0:
                return False
            moved = True
            with lock:
                start_x, start_y = _position(runtime)
            step_x = math.copysign(math.sqrt(0.5), tx) if kind == "diagonal" else (math.copysign(1, tx) if abs(tx) > abs(ty) else 0.0)
            step_y = math.copysign(math.sqrt(0.5), ty) if kind == "diagonal" else (0.0 if abs(tx) > abs(ty) else math.copysign(1, ty))
            walked, last, paused = 0.0, time.perf_counter(), paused_seconds()
            scale = pace.scale(self.keyboard.currentSpeed())

            def place(distance):
                with lock:
                    runtime["current_x"] = start_x + step_x * distance
                    runtime["current_y"] = start_y + step_y * distance
                    path.append((time.monotonic(), runtime["current_x"], runtime["current_y"]))

            def tick():
                nonlocal walked, last, paused
                now, was_paused = time.perf_counter(), paused
                dt = now - last
                last, paused = now, paused_seconds()
                # nothing is walked during a pause; a slow tick without one still held the keys
                speed = max(0.0, self.keyboard.currentSpeed())
                if paused == was_paused:
                    step = speed * dt / 4
                    pace.step(time.monotonic(), step_x * step, step_y * step, speed)
                    walked = min(tiles, walked + step * scale)
                    place(walked)
                # plan again when the player turns out to go much further, or less far, than this walk was timed for
                return should_stop() or abs(pace.scale(speed) - scale) > PACE_CHANGE

            try:
                for key in keys:
                    self.keyboard.keyDown(key, False)
                finished = self.keyboard.tileWait(tiles / scale, until=tick)
            finally:
                for key in reversed(keys):
                    try:
                        self.keyboard.keyUp(key, False)
                    except Exception:
                        # Keep releasing the remaining held keys even if one keyUp fails.
                        pass
            if not finished or is_stopped() or self.keyboard.currentSpeed() <= 0:
                return False
            place(tiles)
        return True
    finally:
        if moved:
            runtime["movement_count"] += 1
        runtime["movement_active"] = False


def _position_error(runtime, looked_at):
    """How far the tracked position is off as (x, y), measured from the sprinkler, or None when it isn't found. Also whether
    any sign of it was seen: effects often cover it, and a weak detection is too vague to measure from. That is None without
    a new picture to look at. looked_at: the ids of the pictures already used, which can't confirm themselves."""
    frame, frame_id, taken_at = agc.get_latest_frame(runtime, copy=False)
    if frame is not None:
        if frame_id in looked_at or time.monotonic() - taken_at > MAX_FRAME_AGE:
            return None, None
        looked_at.add(frame_id)
    found = agc.find_sprinkler(runtime, frame, **{**_sprinkler_kwargs(), "soft_confidence_threshold": SPRINKLER_SEEN_CONFIDENCE,
                                             "recover_outside": True})
    if not found:
        return None, False
    if found[4] < SPRINKLER_CONFIDENCE_THRESHOLD:
        return None, True
    # From its foot, which is where it stands. The middle is higher up on the screen, so it looks a tile or two further away.
    x1, _top, x2, foot = found[5]
    seen_x, seen_y = agc.relative_distance((x1 + x2) / 2.0, foot - 15, runtime["homography"])
    spot_x, spot_y = agc.nearest_sprinkler_spot(runtime, seen_x, seen_y)
    # the frame shows where the player was a moment ago
    shown_at = (taken_at if frame is not None else time.monotonic()) - runtime["red_delay"].seconds
    x, y = red_ai.position_at(runtime["red_path"], shown_at, _position(runtime))
    return (spot_x - seen_x - x, spot_y - seen_y - y), True


def _recalibrate(runtime):
    """Correct the tracked position from the sprinkler, and go looking for it when it should be in view but isn't. Like
    General AI, this runs whatever the drift settings are, because the gather skips its own drift correction for AI patterns."""
    now, watch, brain = time.time(), runtime["red_sprinkler"], runtime["red_brain"]
    if (now - runtime.get("last_idle_return_time", 0.0) < RECALIBRATION_INTERVAL
            or not watch.due(now, runtime["movement_count"] >= MOVES_BEFORE_RECALIBRATION)):
        return
    # a target can have shown up while the buffs were read
    if now - runtime.get("last_idle_return_time", 0.0) < TARGET_CYCLE_SECONDS and _target_waiting(runtime):
        return
    runtime["last_idle_return_time"] = now
    time.sleep(0.06)  # let a frame from after the last step arrive
    seen = looked = False
    looked_at = set()

    def look():
        nonlocal seen, looked
        error, sign = _position_error(runtime, looked_at)
        looked = looked or sign is not None
        seen = seen or bool(sign and error is None)
        return error

    shift = red_ai.confirmed_shift(look, lambda: time.sleep(SPRINKLER_LOOK_WAIT), lambda: _target_waiting(runtime))
    if not looked:
        return      # the capture has stalled, so the sprinkler isn't missing
    x, y = _position(runtime)
    spot = agc.nearest_sprinkler_spot(runtime, -x, -y)
    seen = seen or shift is not None
    # one too far off to be found isn't missing
    close = red_ai.distance(spot, (x, y)) < 0.9 * MAX_SPRINKLER_DISTANCE
    search = watch.looked(now, seen, close and _view(runtime, x, y)(*spot))
    with agc.scan_lock_for(runtime):
        if seen:
            brain.search = None
        if shift is None:
            if search:
                _debug_log(f"sprinkler missing, searching from ({x:.2f},{y:.2f})")
                brain.search_back((x, y))
            return
        dx, dy = shift
        runtime["current_x"], runtime["current_y"] = x + dx, y + dy
        # a new path, so a scan that placed what it saw from the old one can tell
        runtime["red_path"] = deque(((when, px + dx, py + dy) for when, px, py in runtime["red_path"]), maxlen=PATH_POINTS)
        brain.shift(dx, dy)
        goal = runtime["red_goal"]
        runtime["red_goal"] = goal and goal._replace(x=goal.x + dx, y=goal.y + dy)
        runtime["movement_count"] = 0
    _debug_log(f"position corrected by ({dx:.2f},{dy:.2f}) from the sprinkler")


def _check_up(runtime):
    """Read the buffs and correct the position, unless there is a target to walk to and it was done a moment ago."""
    now = time.monotonic()
    if now - runtime["red_checked_at"] < TARGET_CYCLE_SECONDS and _target_waiting(runtime):
        return
    runtime["red_checked_at"] = now
    _read_buffs(runtime)
    _recalibrate(runtime)


def _cycle_going(runtime, started):
    goal = runtime.get("red_goal")
    limit = TARGET_CYCLE_SECONDS if goal and goal.kind == "target" else CYCLE_SECONDS
    return runtime.get("ready") and time.monotonic() - started < limit


def _step(runtime):
    """Take one decision and walk it. A walk ends early when a newer frame changes the plan."""
    brain, lock = runtime["red_brain"], agc.scan_lock_for(runtime)
    speed = self.keyboard.currentSpeed()
    speed *= runtime["red_pace"].scale(speed) / 4
    with lock:
        brain.speed = speed if speed > 0 else math.inf
        pos = _position(runtime)
        now = time.monotonic()
        goal = brain.choose(pos, now, runtime.get("red_goal"))
        waypoint = goal and red_ai.steer(pos, (goal.x, goal.y), brain.obstacles(now, goal))
        version = brain.version
        mode = brain.mode(now)
    runtime["red_goal"] = goal
    if goal is None or (goal.kind == "shot" and red_ai.distance(pos, waypoint) < red_ai.REACHED):
        _debug_log(f"mode={mode} staying at ({pos[0]:.2f},{pos[1]:.2f})", 0.5, "stay")
        time.sleep(0.05)
        return
    _debug_log(f"mode={mode} goal={goal} via=({waypoint[0]:.2f},{waypoint[1]:.2f})", 0.25, "goal")

    def plan_changed():
        nonlocal version
        if brain.version == version:
            return False
        with lock:
            version = brain.version
            cur = _position(runtime)
            now_inner = time.monotonic()
            if not red_ai.same_goal(goal, brain.choose(cur, now_inner, goal)):
                return True
            obstacles = [
                o for o in brain.obstacles(now_inner, goal)
                if red_ai.distance(o, cur) >= red_ai.CLEAR_DISTANCE
                and red_ai.distance(o, waypoint) >= red_ai.CLEAR_DISTANCE
            ]
            return bool(obstacles) and not red_ai.path_clear(cur, waypoint, obstacles)

    finished = _walk(runtime, waypoint, plan_changed)
    if finished and waypoint == (goal.x, goal.y):
        with lock:
            brain.arrived(goal, time.monotonic())


def _fallback_pattern():
    travel = 0.12 * max(size, 0.75)
    for keys in ((tcfbkey, tclrkey), (afcfbkey, afclrkey), (tcfbkey, afclrkey), (afcfbkey, tclrkey)):
        self.keyboard.multiWalk(list(keys), travel)


runtime = _runtime_state()
if not runtime.get("ready"):
    agc.start_runtime(
        runtime,
        _initialise_runtime,
        _debug_log,
        lambda: f"runtime ready kind={runtime['token_model_kind']} leash={LEASH:.1f} ignored={sorted(IGNORED_TOKENS)}",
    )

warmup_only = agc.coerce_bool(globals().get("pattern_ai_warmup_only"), False)

if not runtime.get("ready"):
    print(f"[red_ai_gather] {runtime.get('error', 'initialisation failed')}")
    if not warmup_only:
        _fallback_pattern()
elif not warmup_only:
    try:
        if runtime.get("red_brain") is None:
            runtime["red_brain"] = red_ai.RedBrain(TOKEN_ORDER, IGNORED_TOKENS, LEASH, FIELD, STAND_ON_TARGETS, TOKEN_AREA, PLAN)
            _debug_log(f"leash={LEASH:.1f} field={FIELD}")
            runtime["red_path"] = deque(maxlen=PATH_POINTS)
            runtime["red_goal"] = None
            runtime["red_checked_at"] = -math.inf
            runtime["red_sprinkler"] = red_ai.SprinklerWatch()
        runtime.setdefault("red_delay", red_ai.FrameDelay())     # kept between gathers
        runtime.setdefault("red_pace", red_ai.WalkPace())
        runtime["sprinkler_spots"] = agc.sprinkler_spots(globals().get("pattern_sprinkler_spots"))
        runtime["field_dimensions"] = FIELD_DIMENSIONS if FIELD_DRIFT_COMPENSATION else None
        runtime["field_center"] = globals().get("pattern_field_center") if FIELD_DRIFT_COMPENSATION else None
        # no background correction: it moves the position after one look, and not what was placed from it
        agc.start_scanners(runtime, _scan_once, SCAN_INTERVAL, _sprinkler_kwargs(), None, _debug_log)
        _check_up(runtime)
        started = time.monotonic()
        while _cycle_going(runtime, started):
            if self.checkPauseAndWait():
                break
            _step(runtime)
    except InterruptRequested:
        raise
    except Exception as exc:
        runtime["ready"] = False
        runtime["error"] = str(exc)
        print(f"[red_ai_gather] runtime error: {exc}")
        _fallback_pattern()
