"""Finds a blue hive's balloons on the gather camera and where on the field they give shade.

No AI model knows balloons. Every balloon carries a pollen bar of the same colors and the same size in the game, though,
so the bar's width in the picture tells how far away the balloon is."""
import math
import threading
import time

import cv2
import numpy as np

from modules.misc import ai_gather_common as agc
from modules.misc.ai_gather_common import _CAMERA_BACK, _CAMERA_UP, _FOCAL, _PITCH

SHADE_RADIUS = 5.0            # tiles around the point under a balloon
NEAR_SHADE = 2.0              # a token this close to the shade still counts as by the balloons
MAX_SHADE = 4                 # more balloons than this over one spot don't make a token better
SLOW_LOOK_INTERVAL = 0.4      # seconds between looks that take long. Others look at every scanned frame
KEEP_SECONDS = 3.0            # bees, effects and other balloons cover a bar for a moment
SAME_BALLOON = 1.5
CIRCLE_RADIUS = 2.5
CIRCLE_STEPS = 8

# Colors as blue, green, red: the empty part of the bar and the filled part. Displays shift them a little.
_EMPTY_COLORS = ((0, 85, 0), (60, 130, 60))
_FILLED_COLORS = ((100, 225, 30), (165, 255, 150))
_FADE = np.array(((134, 255, 65), (32, 23, 232)), np.float32)   # of the filled part, from an empty to a full balloon
_BAR_SHAPE = 4.5              # width / height
_BAR_TILES = 1.2              # width in the game
_BAR_HEIGHT = (4.6, 6.4)      # tiles above the field. Grass and leaves of the same green are never up here
_MAX_FRAME_HEIGHT = 1080


def _add_faded(frame, empty, mask, longest):
    """Mark the filled parts that are no longer green.

    Gold balloons, flowers and bees have those colors too, so only a line of one color that ends at the empty part and is
    as long as that color says counts."""
    ys, xs = np.nonzero(empty[:, 5:] & ~mask[:, 3:-2] & ~mask[:, :-5])
    xs += 3   # the pixel between both parts, which can be a mix of them
    colors = frame[ys, xs - 1].astype(np.int16)
    flat = np.abs(colors - frame[ys, xs - 3]).max(axis=1) <= 8
    ys, xs, colors = ys[flat], xs[flat], colors[flat]
    fade = _FADE[1] - _FADE[0]
    faded = ((colors - _FADE[0]) * fade).sum(axis=1) / (fade * fade).sum()
    keep = (np.abs(colors - _FADE[0] - faded[:, None] * fade).max(axis=1) < 25) & (faded > 0.1) & (faded < 1.1)
    for y, x, full in zip(ys[keep].tolist(), xs[keep].tolist(), np.sqrt(faded[keep]).tolist()):
        left = np.abs(frame[y, max(0, x - longest):x].astype(np.int16) - frame[y, x - 1]).max(axis=1) <= 8
        filled = _run(left[::-1])
        if abs(filled / (filled + 1 + _run(empty[y, x + 1:x + longest])) - full) < 0.07:
            mask[y, x - filled:x + 1] = 255


def _run(line):
    """How many values at the start of a line are true."""
    return len(line) if line.all() else int(np.argmin(line != 0))


def _strips(mask, shortest, longest):
    """Every unbroken line of bar color, as (y, x, width) from top to bottom."""
    # the pixel where the filled part ends is a mix of both colors
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, 3), np.uint8))
    lines = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, shortest), np.uint8))
    edges = np.diff(np.pad(lines, ((0, 0), (1, 1))).astype(np.int16), axis=1)
    ys, starts = np.nonzero(edges > 0)
    widths = np.nonzero(edges < 0)[1] - starts
    keep = widths <= longest
    return zip(ys[keep].tolist(), starts[keep].tolist(), widths[keep].tolist())


def _boxes(strips):
    """Joins the lines above and below a bar's text into (x, y, width, height)."""
    bars = {}
    for y, x, width in strips:
        bar = next((bars[key] for key in ((x + dx, width + dw) for dx in (0, -1, 1, -2, 2) for dw in (0, -1, 1, -2, 2))
                    if key in bars), None)
        if bar and y - bar[0] <= width / _BAR_SHAPE + 1:
            bar[1] = y
        else:
            bars[(x, width)] = [y, y]
    return [(x, top, width, bottom - top + 1) for (x, width), (top, bottom) in bars.items()]


def bars_of(runtime, frame):
    """find_bars for the frame being scanned, which the looks for balloons and for bubbles share."""
    taken = runtime.get("token_frame_time")
    with runtime.setdefault("bars_lock", threading.Lock()):
        last = runtime.get("bars")
        if last is None or last[0] is not frame or last[1] != taken:
            last = runtime["bars"] = frame, taken, find_bars(frame)
        return last[2]


def find_balloons(runtime, frame):
    """The points under the balloons in a frame, as tiles (right, forward) from the player."""
    found = bars_of(runtime, frame)
    agc.show_boxes(runtime, "balloon", [
        (x - width / 2, y - width / _BAR_SHAPE / 2, x + width / 2, y + width / _BAR_SHAPE / 2, "Balloon")
        for _spot, (x, y, width) in found])
    return [spot for spot, _bar in found]


def find_bars(frame):
    """The balloons in a frame, as the point under each and its pollen bar's (x, y, width) in the picture, from the bar's
    middle."""
    frame_height, frame_width = frame.shape[:2]
    scale = 1.0
    if frame_height > _MAX_FRAME_HEIGHT:
        scale = _MAX_FRAME_HEIGHT / frame_height
        frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        frame_height, frame_width = frame.shape[:2]
    if frame.shape[2] == 4:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    focal = _FOCAL * frame_height
    empty = cv2.inRange(frame, *_EMPTY_COLORS)
    mask = empty | cv2.inRange(frame, *_FILLED_COLORS)
    _add_faded(frame, empty, mask, int(_BAR_TILES * focal / 2.5))
    found = []
    for x, y, width, height in _boxes(_strips(mask, max(18, int(_BAR_TILES * focal / 30)), _BAR_TILES * focal / 2.5)):
        if abs(height - width / _BAR_SHAPE) > max(2.0, width / 40):   # small bars are only a few pixels high
            continue
        depth = _BAR_TILES * focal / width
        right = (x + width / 2 - frame_width / 2) / focal * depth
        down = (y + height / 2 - frame_height / 2) / focal * depth
        up = _CAMERA_UP - depth * math.sin(_PITCH) - down * math.cos(_PITCH)
        if not _BAR_HEIGHT[0] < up < _BAR_HEIGHT[1]:
            continue
        text = frame[y:y + height, x:x + width].min(axis=2) > 110
        if text.mean() < 0.05:   # the amount of pollen is written on it in white
            continue
        found.append((
            (right, depth * math.cos(_PITCH) - down * math.sin(_PITCH) - _CAMERA_BACK),
            ((x + width / 2) / scale, (y + height / 2) / scale, width / scale)))
    return found


def shade_at(balloons, x, y, radius=SHADE_RADIUS):
    """How many balloons are over a point."""
    return sum(math.hypot(x - bx, y - by) <= radius for bx, by in balloons)


def best_spot(balloons, x, y, allowed):
    """The point under the most balloons that allowed(x, y) lets the player go to, or None. The nearest of equals."""
    spots = [((ax + bx) / 2, (ay + by) / 2) for i, (ax, ay) in enumerate(balloons) for bx, by in balloons[i:]]
    spots = [spot for spot in spots if allowed(*spot)]
    return max(spots, key=lambda spot: (shade_at(balloons, *spot), -math.hypot(spot[0] - x, spot[1] - y)), default=None)


def look(runtime, frame):
    """Update where the balloons are from a scanned frame."""
    remember(runtime, "balloons", lambda: find_balloons(runtime, frame), KEEP_SECONDS)


def remember(runtime, key, find, keep_seconds):
    """Update the spots kept under key with what find() sees, as tiles (right, forward, ...) from the player. A slow
    find() only runs every SLOW_LOOK_INTERVAL."""
    now = time.monotonic()
    with agc.scan_lock_for(runtime):
        history = runtime.get("_walk_history")
        seen = runtime.get(key)
        if seen and seen["history"] is history and seen.get("slow") and now - seen["looked"] < SLOW_LOOK_INTERVAL:
            return
        x, y = agc.pose_at(runtime, runtime.get("token_frame_time"))
        shift = runtime.get("_anchor_shift", (0.0, 0.0))
    found = [(x + right, y + forward, *more) for right, forward, *more in find()]
    slow = time.monotonic() - now > agc.SLOW_SCAN_SECONDS
    with agc.scan_lock_for(runtime):
        if history is not runtime.get("_walk_history"):
            return   # that gather is over
        old = _known(runtime, now, key)
        moved = _moved(runtime, shift)
        found = [(bx + moved[0], by + moved[1], now, *more) for bx, by, *more in found]
        found += [spot for spot in old if not shade_at([new[:2] for new in found], *spot[:2], SAME_BALLOON)]
        runtime[key] = {
            "history": history, "looked": now, "shift": runtime.get("_anchor_shift", (0.0, 0.0)), "spots": found,
            "keep": keep_seconds, "slow": slow}


def _moved(runtime, shift):
    """How far the sprinkler corrected the tracked position since shift."""
    current = runtime.get("_anchor_shift", (0.0, 0.0))
    return current[0] - shift[0], current[1] - shift[1]


def _known(runtime, now, key):
    seen = runtime.get(key)
    if not seen or seen["history"] is not runtime.get("_walk_history"):
        return []
    dx, dy = _moved(runtime, seen["shift"])
    return [(x + dx, y + dy, when, *more) for x, y, when, *more in seen["spots"] if now - when <= seen["keep"]]


def known(runtime, key="balloons"):
    """The points under the balloons seen lately, as tiles from where the gather started. Or what else key remembers."""
    with agc.scan_lock_for(runtime):
        return [spot[:2] + spot[3:] for spot in _known(runtime, time.monotonic(), key)]


def next_step(balloons, x, y, step_index, allowed):
    """The next point of a circle under the most balloons, or None without balloons to go to.

    Bees gather around the player, and their bubbles pop when the player walks through them, so it keeps circling."""
    spot = best_spot(balloons, x, y, allowed)
    if spot is None:
        return None
    if math.hypot(spot[0] - x, spot[1] - y) > CIRCLE_RADIUS + 1.0:
        return spot
    angle = 2 * math.pi * (step_index % CIRCLE_STEPS) / CIRCLE_STEPS
    point = spot[0] + CIRCLE_RADIUS * math.cos(angle), spot[1] + CIRCLE_RADIUS * math.sin(angle)
    return point if allowed(*point) else spot
