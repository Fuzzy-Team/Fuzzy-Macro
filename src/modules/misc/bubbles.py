"""Finds the bubbles of a blue hive's bees on the gather camera and where on the field they are.

They pop when the player walks through them. That is only worth a walk during a Pop Star, when every pop makes its bonus
bigger, so Blue AI reads the buff bar for it. The model is optional: without it nothing is found."""
import math
import time

from modules.logging import terminal
from modules.misc import ai_gather_common as agc, balloons

CONFIDENCE = 0.5
KEEP_SECONDS = 1.0
POPPED_RADIUS = 2.0           # tiles. Bubbles this close to the player pop
POPPED_SECONDS = 6.0          # a spot isn't walked to again for this long, so a wrong find can't hold the player there
STAR_CHECK_INTERVAL = 1.0
STAR_GRACE = 4.0              # the icon jumps when its count changes, and can't be read for a moment
_BUFF_BAR = 33, 78            # rows below the window's yOffset, the same as BuffDetector.screenshotBuffArea
_INPUT_WIDTH, _INPUT_HEIGHT = 640, 384
_CENTER_HEIGHT = 1.8          # tiles from the field to a bubble's middle
_COREML_OUTPUT = "var_1225"
_GOLD = 1                     # class id. 0 is a blue one


def load_model(tag):
    """The runtime entries of the bubble model. bubble_session is None when it can't be used."""
    names = [("bubble_detection.onnx", "opencv_onnx")]
    if agc.coreml_available():
        names.insert(0, ("bubble_detection.mlmodelc", "coreml"))
    found, _ = agc.existing_models(tag, [(agc.MODEL_DIR / name, kind) for name, kind in names], [names[0][0]])
    for path, kind in found:
        try:
            session, input_name, output = (
                agc.load_coreml_model(path, _COREML_OUTPUT) if kind == "coreml" else agc.load_onnx_model(path))
            return {"bubble_session": session, "bubble_model_kind": kind, "bubble_input": input_name, "bubble_output": output}
        except Exception as exc:
            terminal.warn(f"[{tag}] Could not load {path.name}: {exc}")
    return {"bubble_session": None}


def _is_balloon(box, bar):
    """Whether a gold find is really a gold balloon: those have their pollen bar in the middle."""
    x1, y1, x2, y2 = box
    return 0.3 < (bar[0] - x1) / (x2 - x1) < 0.7 and 0.25 < (bar[1] - y1) / (y2 - y1) < 0.7


def find_bubbles(runtime, frame):
    """The bubbles in a frame as (right, forward, gold), in tiles from the player."""
    preprocess = agc.preprocess_coreml_image if runtime["bubble_model_kind"] == "coreml" else agc.preprocess_onnx_image
    output = agc.run_model(runtime, "bubble", preprocess(frame, _INPUT_WIDTH, _INPUT_HEIGHT))
    height, width = frame.shape[:2]
    scale_x, scale_y = width / _INPUT_WIDTH, height / _INPUT_HEIGHT
    found = []
    bars = None
    for (x1, y1, x2, y2), class_id, _confidence in agc.postprocess(output, CONFIDENCE):
        box = x1 * scale_x, y1 * scale_y, x2 * scale_x, y2 * scale_y
        if class_id == _GOLD:
            if bars is None:
                bars = [bar for _spot, bar in balloons.find_bars(frame)]
            if any(_is_balloon(box, bar) for bar in bars):
                continue
        spot = balloons.spot_at_height((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, width, height, _CENTER_HEIGHT)
        if spot:
            found.append((*spot, class_id == _GOLD))
    return found


def look(runtime, frame):
    """Update where the bubbles are from a scanned frame."""
    if runtime.get("bubble_session") is None:
        return
    try:
        balloons.remember(runtime, "bubbles", lambda: find_bubbles(runtime, frame), KEEP_SECONDS)
    except Exception as exc:
        runtime["bubble_session"] = None
        terminal.warn(f"The bubble model failed, so bubbles are ignored: {exc}")


def watch_pop_star(runtime, frame, macro, log):
    """Look for the Pop Star on the buff bar of a scanned frame, which is there only while the star is active. A bar that
    can't be read counts as no star. Returns whether a star is active."""
    now = time.monotonic()
    history = runtime.get("_walk_history")
    if "star_checked" not in runtime or history is not runtime.get("star_history"):
        runtime.update(star_history=history, star_checked=-math.inf, pop_star=None)
    if now - runtime["star_checked"] < STAR_CHECK_INTERVAL:
        return pop_star_active(runtime)
    runtime["star_checked"] = now
    try:
        top = macro.robloxWindow.yOffset
        found = macro.buffDetector.findDrainedPopStar(frame[top + _BUFF_BAR[0]:top + _BUFF_BAR[1]])
    except Exception as exc:
        found = None
        log(f"could not read the buff bar for the Pop Star: {exc}", min_interval=10.0, key="pop_star_error")
    star = runtime.get("pop_star")
    if found and star:
        star["seen"] = now
    elif found:
        runtime["pop_star"] = {"started": now, "seen": now, "steps": 0, "reached": 0}
        log("Pop Star started")
    elif star and now - star["seen"] > STAR_GRACE:
        end_pop_star(runtime, log)
    return pop_star_active(runtime)


def pop_star_active(runtime):
    return bool(runtime.get("pop_star")) and runtime.get("star_history") is runtime.get("_walk_history")


def end_pop_star(runtime, log):
    star = runtime.get("pop_star")
    runtime["pop_star"] = None
    if star:
        log(f"Pop Star ended after {star['seen'] - star['started']:.0f}s: {star['steps']} walks to bubbles, "
            f"{star['reached']} of them reached one")


def count_walk(runtime, reached):
    star = runtime.get("pop_star")
    if star:
        star["steps"] += 1
        star["reached"] += reached


def _popped(runtime):
    """Where bubbles were popped lately. Kept without the position corrections, which can change afterwards."""
    now = time.monotonic()
    dx, dy = runtime.get("_anchor_shift", (0.0, 0.0))
    return [(x + dx, y + dy) for x, y, when in runtime.get("popped_bubbles", []) if now - when <= POPPED_SECONDS]


def next_bubble(runtime, over_field, x, y, allowed, reach):
    """The bubble to walk to, or None. By the balloons, if there are any.

    Those within reach tiles come first, because bubbles last only a few seconds, then the gold ones, then the nearest."""
    popped = _popped(runtime)
    choices = [
        (math.hypot(bx - x, by - y) > reach, not gold, math.hypot(bx - x, by - y), (bx, by))
        for bx, by, gold in balloons.known(runtime, "bubbles")
        if allowed(bx, by)
        and (not over_field or balloons.shade_at(over_field, bx, by, balloons.SHADE_RADIUS + balloons.NEAR_SHADE))
        and not balloons.shade_at(popped, bx, by, POPPED_RADIUS)
    ]
    return min(choices)[3] if choices else None


def pop(runtime, x, y):
    """Remember that the player walked through the bubbles around a point."""
    now = time.monotonic()
    dx, dy = runtime.get("_anchor_shift", (0.0, 0.0))
    recent = [spot for spot in runtime.get("popped_bubbles", []) if now - spot[2] <= POPPED_SECONDS]
    runtime["popped_bubbles"] = recent + [(x - dx, y - dy, now)]
