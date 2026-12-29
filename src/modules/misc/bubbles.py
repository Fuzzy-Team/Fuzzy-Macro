"""Finds the bubbles of a blue hive's bees on the gather camera and where on the field they are.

They pop when the player walks through them. The model is optional: without it nothing is found."""
import math
import time

from modules.logging import terminal
from modules.misc import ai_gather_common as agc, balloons

CONFIDENCE = 0.5
KEEP_SECONDS = 1.0
POPPED_RADIUS = 2.0           # tiles. Bubbles this close to the player pop
POPPED_SECONDS = 6.0          # a spot isn't walked to again for this long, so a wrong find can't hold the player there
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


def find_bubbles(runtime, frame):
    """The bubbles in a frame as (right, forward, gold), in tiles from the player."""
    preprocess = agc.preprocess_coreml_image if runtime["bubble_model_kind"] == "coreml" else agc.preprocess_onnx_image
    output = agc.run_model(runtime, "bubble", preprocess(frame, _INPUT_WIDTH, _INPUT_HEIGHT))
    height, width = frame.shape[:2]
    found = []
    for (x1, y1, x2, y2), class_id, _confidence in agc.postprocess(output, CONFIDENCE):
        spot = balloons.spot_at_height(
            (x1 + x2) / 2 * width / _INPUT_WIDTH, (y1 + y2) / 2 * height / _INPUT_HEIGHT, width, height, _CENTER_HEIGHT)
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


def _popped(runtime):
    """Where bubbles were popped lately. Kept without the position corrections, which can change afterwards."""
    now = time.monotonic()
    dx, dy = runtime.get("_anchor_shift", (0.0, 0.0))
    return [(x + dx, y + dy) for x, y, when in runtime.get("popped_bubbles", []) if now - when <= POPPED_SECONDS]


def next_bubble(runtime, over_field, x, y, allowed):
    """The bubble to walk to: by the balloons, if there are any, the gold ones first and then the nearest. Or None."""
    popped = _popped(runtime)
    choices = [
        (not gold, math.hypot(bx - x, by - y), (bx, by))
        for bx, by, gold in balloons.known(runtime, "bubbles")
        if allowed(bx, by)
        and (not over_field or balloons.shade_at(over_field, bx, by, balloons.SHADE_RADIUS + balloons.NEAR_SHADE))
        and not balloons.shade_at(popped, bx, by, POPPED_RADIUS)
    ]
    return min(choices)[2] if choices else None


def pop(runtime, x, y):
    """Remember that the player walked through the bubbles around a point."""
    now = time.monotonic()
    dx, dy = runtime.get("_anchor_shift", (0.0, 0.0))
    recent = [spot for spot in runtime.get("popped_bubbles", []) if now - spot[2] <= POPPED_SECONDS]
    runtime["popped_bubbles"] = recent + [(x - dx, y - dy, now)]
