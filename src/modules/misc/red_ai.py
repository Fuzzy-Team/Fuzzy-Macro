"""Decisions for the Red AI and White AI gather patterns.

Token AI walks to the best token on screen. A red hive earns more from Precise Bee's targets, so Red AI
plans around them:

- Target Practice puts three targets on the field, and a target counts once the player walks over it.
- Hitting all three adds a stack of Precision and picks up every ability token.
- Hitting only the far (violet) target drops a Precise Mark, which boosts crits while the player stands in it.
- Every target left alone becomes a Red Boost token, and Red Boost charges Scorching Star.
- The bee then shoots the hit targets. Standing on one picks up every ability token and spends Flame Heat to convert
  the bag. Red AI does that when the bag is nearly full, or after every practice when the setting for it is on.

So it fills all three while Precision is missing or about to run out, takes only the far one otherwise, plays
Scorching Star the way Plan says, finishes
every set that already has a near one hit (hitting only some of them earns neither Precision nor a mark),
stays inside marks, and stands still when nothing is worth walking to. The pattern file supplies the
detections and does the walking; nothing here touches the screen or the keyboard.

White AI runs the same plan. A white hive uses Precise Bee too, but has no Scorching Star or Flame Heat, so the
pattern file never reports a star or a full bag for it. It adds Vector Bee's Triangulate: the token opens a
triangle between the spot it lay on, the bee and the player, which collects everything inside after 3 seconds,
and more for each mark it covers. So after taking one while a mark is up, it walks to the mark's far side and
stays where the triangle covers it. The bee's corner can't be seen, so only the other two are planned.

Positions are tiles from where the gather started: x to the right, y away from the camera.
"""
import itertools
import math
import statistics
from collections import deque, namedtuple
from typing import NamedTuple

import cv2
import numpy as np

from modules.misc.ai_gather_common import HOVER_HEIGHT, HOVER_REACH, HOVER_SECONDS, hovers  # noqa: F401
from modules.misc.sense_patterns import TARGET_COLOURS, colour_bounds

TARGET_KINDS = {
    "Unactivated Target": "near",
    "Precise Mark Target": "far",
    "Activated Target": "hit",
    "Fully Collected Target": "hit",
}
# The token model's class for each target colour, in the order TARGET_COLOURS lists them.
TARGET_CLASSES = {"orange": 128, "violet": 105, "green": 0, "purple": 79}
# How sure the model must be of the targets that aren't hit yet. It rates real ones far lower than tokens, because
# flames and bees cover them.
TARGET_CONFIDENCE = {"Unactivated Target": 0.1, "Precise Mark Target": 0.12}

# Tiles from a mark's sign that still count as inside it. Precise Marks reach 4.5 tiles and the others 3.5;
# staying a tile further in allows for position error.
MARK_REACH = {
    "Precise Mark Station": 3.5,
    "Pollen Mark Station": 2.5,
    "Honey Mark Station": 2.5,
    "Festive Mark Station": 2.5,
}

TARGET_RADIUS = 0.75
REACHED = 0.3
CLEAR_DISTANCE = 1.1        # standing or walking this far from a target's middle can't hit it
SAME_TARGET = 1.0           # detections this close together are one target
SAME_SPOT = 0.5             # two in one frame are two targets that overlap, unless they are closer than this
SAME_TOKEN = 0.7
TARGET_MEMORY = 1.5         # the model loses targets for a few frames at a time under flames and bees
TARGET_LIFE = 6.0           # a target the camera has moved off is kept this long, so the walk can come back for it
TARGET_SECONDS = 3.0        # a target is shot at most this long after it shows up, hit or not
MARK_MEMORY = 3.0
TOKEN_MEMORY = 0.5
PRACTICE_TOKEN = "Target Practice Token"     # the three targets only show up once this is taken
PRACTICE_MEMORY = 4.0       # one the camera has moved off is kept this long
PRACTICE_SLACK = 2.0        # far tokens look up to a seventh further away than they are, so one this far past the field's limits is still on it
PRACTICE_EDGE = 1.0         # it is walked to this much closer to the edge than other tokens
PRACTICE_WAIT = 1.2         # after taking one, wait for its targets near the middle of the field this long
MIDDLE_SLACK = 3.0
SET_WAIT = 0.7              # after hitting a target, wait this long for one of its set that flames cover or that isn't up yet
SET_WAIT_REACH = 6.0        # but only this close to the middle: from the edge the last one is often too far to reach in time
HIT_REACH = 2.0             # a target can only have been hit if the player came this close, with room for position error
HIT_CONFIRM = 0.5           # a target still shown as not hit this long after being walked over was missed
SURE_SIGHTINGS = 2          # flames look like a target, or a hit one like a missed one, for a single frame
PROVEN_SIGHTINGS = 4        # seen less often, it is dropped after as many looks without it: petals and flowers can look like one for a moment
NEWEST_SHARE = 0.3          # how much the newest of many sightings moves a spot: enough to follow the tracked position drifting
SET_SECONDS = 8.0           # the three hits of one full set land within this long
SET_SPREAD = 2.0            # targets first seen within this long of each other are one set
HOME_SLACK = 1.5
FIELD_MARGIN = 2.0          # how far the field's limits are past its edge
EDGE_ROOM = 5.0             # the field's limits can be this far past its real edge
SIGN_SLACK = 0.5            # the sign's position wobbles, and that isn't worth a step
SPRINKLER_JUMP = 2.0        # a sprinkler that puts the player further than this from the tracked position is looked at again
SPRINKLER_SAME = 1.0        # two looks this close together agree
SPRINKLER_LOOKS = 3         # more looks before a jump is dropped
SPRINKLER_MISSING = 5.0     # the model loses a sprinkler in view for up to 4 seconds, so after this the position is wrong
SPRINKLER_CHECK = 3.0       # look for the sprinkler this often even while standing still
SEARCH_STEP = 4.0           # the camera shows least of the ground on the player's near side, so that is where to look
SEARCH_STEPS = 3
STAR_REACH = 4.5
HOME_REACH = 5.5            # marks further from the start than this aren't worth leaving the sprinkler for, whatever the width
NEAR_TOKEN = 3.0
SAME_GOAL = 0.4
ROUTE_TARGETS = 5           # how many of the closest targets a route is planned over
ROUTE_SLACK = 1.0           # a route has to be this many tiles shorter to turn the player around

PRECISION_FULL = 8          # stacks that count as built up
PRECISION_SECONDS = 60.0
PRECISION_HOLD = 30.0       # fill a new set this long after the last one, so one missed set doesn't lose the stacks
STAR_GRACE = 5.0            # the buff bar is read about once a second, but not during a run of targets
STAR_APART = 15.0           # a star seen again after this long is a new one
FRESH_PRECISION = 10.0      # a set this shortly before a star counts as its refresh
FAR_WAIT = 0.5              # the far target of a set can be spotted a few frames after the near ones
EXTRA_TRIES = 2             # far targets hit past the marks wanted without seeing those marks, before giving up on them
BAG_HIT_SECONDS = 10.0

TRIANGLE_TOKENS = ("Triangulate Token", "Duped Triangulate Token")
TRIANGLE_SECONDS = 3.0

Goal = namedtuple("Goal", "kind name x y")


class Plan(NamedTuple):
    """When to go for all three targets and when only for the far (purple) one, from the Red AI settings."""
    stacks: int = PRECISION_FULL            # all three below this much Precision
    refresh_at: float = PRECISION_SECONDS - PRECISION_HOLD  # and with this many seconds of it left
    far_only: bool = True                   # otherwise only the far one while there is no star
    star_refresh: bool = True               # one full set when a star starts
    star_far: int = 0                       # then this many far ones
    star_marks: int = 1                     # and only far ones while fewer Precise Marks than this are up


def make_plan(settings):
    """A Plan from a gather field's settings. A missing or unreadable one keeps its default."""
    settings, default = settings or {}, Plan()

    def number(name, fallback, low, high):
        try:
            return min(high, max(low, int(float(settings[f"red_ai_{name}"]))))
        except (KeyError, TypeError, ValueError, OverflowError):
            return int(fallback)
    return Plan(
        number("precision_stacks", default.stacks, 1, 10),
        number("precision_seconds", default.refresh_at, 0, 55),
        bool(settings.get("red_ai_purple_only", default.far_only)),
        bool(settings.get("red_ai_star_refresh", default.star_refresh)),
        number("star_purple", default.star_far, 0, 3),
        number("star_marks", default.star_marks, 0, 3),
    )


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


# --- reading targets ---


# Seen from above, a target is a ring of one size anywhere on the field. The bees' beams have the same colours but are
# straight, so they only cross a ring's outline in a few places and carry on past it.
RING_INNER, RING_OUTER = 0.75, 1.15     # tiles from a target's middle to the edges of its ring
RING_PAST = 1.6                         # a beam still shows between the ring's edge and this far out
RING_VIEW = (-15, -16, 15, 9)           # tiles around the player that are searched: left, far, right, near
RING_SCALE = 10                         # pixels per tile in the view from above
RING_SLICES = 12
RING_SLICES_NEEDED = 5                  # the ring has gaps, and flames and bees cover parts of it
_reach = math.ceil(RING_PAST * RING_SCALE)
_across, _down = np.meshgrid(np.arange(-_reach, _reach + 1), np.arange(-_reach, _reach + 1))
_from_middle = np.hypot(_across, _down) / RING_SCALE
_RING = (_from_middle >= RING_INNER) & (_from_middle <= RING_OUTER)
_RING_HOLE = _from_middle < 0.6
_slice = ((np.arctan2(_down, _across) + math.pi) / (2 * math.pi) * RING_SLICES).astype(int) % RING_SLICES


def _slices(area):
    """The part of an area in each slice, weighted so that a mask times it is how full that part is."""
    parts = np.stack([area & (_slice == part) for part in range(RING_SLICES)]).reshape(RING_SLICES, -1).astype(np.float32)
    return parts / parts.sum(axis=1, keepdims=True)


_RING_PARTS = _slices(_RING)
_PAST_PARTS = _slices((_from_middle > RING_OUTER + 0.1) & (_from_middle <= RING_PAST))


def find_target_rings(frame, rect, homography):
    """Targets by their exact colours and ring shape, as (class id, box) in frame pixels. rect is the (left, top,
    width, height) to search and homography turns frame pixels into tiles. Every fog level's colours are tried
    together. This sees the violet target, which the model rarely does, and works on frames where the model loses
    the others."""
    if frame is None or frame.size == 0:
        return []
    frame_h, frame_w = frame.shape[:2]
    left, top, width, height = (int(value) for value in rect)
    x1, x2 = max(0, min(frame_w, left)), max(0, min(frame_w, left + width))
    y1, y2 = max(0, min(frame_h, top)), max(0, min(frame_h, top + height))
    if x2 <= x1 or y2 <= y1:
        return []
    view_left, view_far, view_right, view_near = RING_VIEW
    to_above = np.array([[RING_SCALE, 0, _reach - view_left * RING_SCALE],
                         [0, RING_SCALE, _reach - view_far * RING_SCALE], [0, 0, 1]], float) @ homography
    size = (view_right - view_left) * RING_SCALE + 2 * _reach, (view_near - view_far) * RING_SCALE + 2 * _reach
    crop = np.ascontiguousarray(frame[y1:y2, x1:x2, :3])
    # nearest keeps the exact colours
    above = cv2.warpPerspective(crop, to_above @ np.array([[1, 0, x1], [0, 1, y1], [0, 0, 1]], float), size,
                                flags=cv2.INTER_NEAREST)
    to_frame = np.linalg.inv(to_above)
    rings = []
    for index, name in enumerate(("orange", "violet", "green", "green", "purple")):
        if index == 3:      # the Scorching Star greens lie inside the normal ones
            continue
        mask = np.zeros(above.shape[:2], np.uint8)
        for colours in TARGET_COLOURS.values():
            mask |= cv2.inRange(above, *colour_bounds(colours[index]))
        if not cv2.countNonZero(mask):
            continue
        filled = cv2.matchTemplate(mask, _RING.astype(np.uint8), cv2.TM_CCORR) / (255.0 * _RING.sum())
        peaks = (filled >= 0.2) & (filled >= cv2.dilate(filled, np.ones((5, 5))))
        spots = [(int(x), int(y)) for y, x in zip(*np.nonzero(peaks))]
        kept = []
        while spots:
            found = []
            for x, y in spots:
                part = mask[y:y + 2 * _reach + 1, x:x + 2 * _reach + 1].astype(np.float32) / 255
                slices = int(((_RING_PARTS @ part.ravel() >= 0.25) & (_PAST_PARTS @ part.ravel() < 0.25)).sum())
                # a mark's circle has a target's green but is filled in
                if slices >= RING_SLICES_NEEDED and part[_RING_HOLE].mean() < 0.6:
                    found.append((slices, float(filled[y, x]), x, y))
            if not found:
                break
            _, _, x, y = max(found)
            kept.append((x + _reach, y + _reach))
            # without this ring, the spots that only borrowed its outline no longer look like one
            mask[y:y + 2 * _reach + 1, x:x + 2 * _reach + 1][_from_middle <= RING_OUTER + 0.1] = 0
            spots = [(x, y) for _, _, x, y in found if distance((x + _reach, y + _reach), kept[-1]) >= RING_SCALE]
        for x, y in kept:
            outline = [(x + RING_SCALE * RING_OUTER * math.cos(angle), y + RING_SCALE * RING_OUTER * math.sin(angle))
                       for angle in np.linspace(0, 2 * math.pi, 16, endpoint=False)]
            points = cv2.perspectiveTransform(np.array([[(x, y)] + outline], np.float32), to_frame)[0]
            (cx, cy), (half_w, half_h) = points[0], np.ptp(points[1:], axis=0) / 2
            rings.append((TARGET_CLASSES[name], tuple(float(v) for v in (cx - half_w, cy - half_h, cx + half_w, cy + half_h))))
    return rings


def _overlaps(a, b):
    x, y = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    pad = max(a[2] - a[0], b[2] - b[0]) * 0.25
    return b[0] - pad <= x <= b[2] + pad and b[1] - pad <= y <= b[3] + pad


def sure_detections(detections, labels, threshold):
    """The model's detections it is sure enough of. It can report one target as two kinds, so of the targets on
    one spot only the surest stays."""
    kept, targets = [], []
    for box, class_id, confidence in sorted(detections, key=lambda d: -d[2]):
        name = labels.get(class_id)
        if confidence < min(threshold, TARGET_CONFIDENCE.get(name, threshold)):
            continue
        if name in TARGET_KINDS:
            if any(_overlaps(box, other) for other in targets):
                continue
            targets.append(box)
        kept.append((box, class_id, confidence))
    return kept


def merge_rings(detections, rings, labels):
    """Model detections plus the colour rings (box, class id, confidence), both in model pixels. A ring
    replaces the model's own target on the same spot, because the colour is exact. The model also reads a
    glowing Smiley token as a finished target, so one that sits on a token is dropped."""
    kept = []
    for box, class_id, confidence in detections:
        name = labels.get(class_id)
        if name in TARGET_KINDS and any(_overlaps(box, ring[0]) for ring in rings):
            continue
        if name == "Fully Collected Target" and any(
                other_id != class_id and labels.get(other_id) not in TARGET_KINDS and _overlaps(box, other)
                for other, other_id, _ in detections):
            continue
        kept.append((box, class_id, confidence))
    return kept + list(rings)


# --- reading the buff bar ---

BUFF_TILE = 38                      # pixels between buff icons, which start at the window's left edge
PRECISION_COLOUR = 0x8F4EB4
STAR_REDS = (0, 25, 185), (42, 80, 255)     # BGR around the star's 0xFF3400


def _buff_tiles(strip, scale):
    """The icons in BuffDetector's BGR capture of the buff bar. They stand 2 pixels above its bottom."""
    size = BUFF_TILE * scale
    bottom = strip.shape[0] - 2 * scale
    for left in range(0, strip.shape[1] - size + 1, size):
        yield left, strip[max(0, bottom - size):bottom, left:left + size]


def _share(tile, box, low, high):
    """How much of a box, in fractions of the icon, lies between two colours."""
    height, width = tile.shape[:2]
    left, top, right, bottom = box
    part = tile[int(top * height):int(bottom * height), int(left * width):int(right * width)]
    return cv2.inRange(part, low, high).mean() / 255


def find_precision(strip, scale):
    """The left edge of the Precision icon and the share of its minute that is left, or None. The purple drains
    from the top as the time runs out, and nothing is found in the last few seconds. Dark Heat has the same
    purple, but only Precision has the black pick handle."""
    low, high = colour_bounds(PRECISION_COLOUR, 28)
    for left, tile in _buff_tiles(strip, scale):
        if (_share(tile, (0.08, 0.7, 0.27, 0.87), low, high) < 0.6
                or _share(tile, (0.46, 0.35, 0.54, 0.62), (0, 0, 0), (75, 75, 75)) < 0.7):
            continue
        height, width = tile.shape[:2]
        rows = cv2.inRange(tile[:, int(0.08 * width):int(0.27 * width)], low, high).mean(axis=1) > 127
        return left, 1 - int(rows.argmax()) / height
    return None


def star_running(strip, scale):
    """Whether the bar shows Scorching Star: a red star in the middle of an icon that isn't red at its sides.
    Stinger and Flame Heat are red icons too, but their red is the background. The red leaf has no left arm."""
    return any(_share(tile, (0.42, 0.37, 0.58, 0.53), *STAR_REDS) > 0.6
               and _share(tile, (0.2, 0.4, 0.3, 0.46), *STAR_REDS) > 0.3
               and _share(tile, (0.0, 0.3, 0.11, 0.95), *STAR_REDS) < 0.2
               and _share(tile, (0.9, 0.3, 1.0, 0.6), *STAR_REDS) < 0.2
               for _, tile in _buff_tiles(strip, scale))


# --- walking ---


def position_at(history, when, current):
    """Where the player was at a frame's time, from (time, x, y) points kept while walking. Frames are a
    moment old by the time they are read, which is most of a tile at red hive speeds."""
    points = tuple(history)
    if not points or when >= points[-1][0]:
        return current
    for (t1, x1, y1), (t2, x2, y2) in zip(reversed(points[:-1]), reversed(points[1:])):
        if t1 <= when:
            part = (when - t1) / (t2 - t1) if t2 > t1 else 0.0
            return x1 + (x2 - x1) * part, y1 + (y2 - y1) * part
    return points[0][1], points[0][2]


class FrameDelay:
    """How long before its time stamp a frame shows the player where the walking put them: the game answers a key a moment
    late, and the screen and the capture add to that. Uncorrected, everything seen on the run is placed up to two tiles too
    far ahead. Every computer differs, so it is learned from things that stay put while the player starts, stops and turns."""
    CHOICES = [step * 0.02 for step in range(16)]
    START = 0.1
    GAP = 0.25, 0.6         # seconds between two frames that are compared
    FORGET = 0.99
    NEEDED = 5.0            # squared tiles of difference between the choices before one is trusted

    def __init__(self):
        self.seconds = self.START
        self.frames = deque(maxlen=30)      # (time, {name: offset}) for things there is only one of
        self.errors = np.zeros(len(self.CHOICES))

    def learn(self, history, when, offsets):
        """offsets: (label, x, y) in tiles from the player for every detection in the frame."""
        names = [name for name, _, _ in offsets]
        single = {name: (x, y) for name, x, y in offsets if names.count(name) == 1 and name not in TARGET_KINDS}
        earlier = next((f for f in self.frames if self.GAP[0] <= when - f[0] <= self.GAP[1]), None)
        self.frames.append((when, single))
        if earlier is None or len(history) < 2:
            return
        walked = []
        for delay in self.CHOICES:
            (x1, y1), (x2, y2) = (position_at(history, t - delay, history[-1][1:]) for t in (earlier[0], when))
            walked.append((x2 - x1, y2 - y1))
        for name in single.keys() & earlier[1].keys():
            moved = earlier[1][name][0] - single[name][0], earlier[1][name][1] - single[name][1]
            errors = np.array([distance(moved, walk) for walk in walked])
            if errors.min() < 1:        # further off, it is another one of the same kind
                self.errors = self.errors * self.FORGET + errors ** 2
        if self.errors.max() - self.errors.min() >= self.NEEDED:
            self.seconds = self.CHOICES[int(self.errors.argmin())]


class WalkPace:
    """How much further the player really gets than the movespeed read from the buff bar says. A haste icon whose number can't
    be read counts as one stack, and with ten the player then runs almost twice as far as planned: past targets and off
    the field. It is learned from how far everything seen moves during a straight part of a walk."""
    CHOICES = np.arange(16, 53) * 0.05      # 0.8 to 2.6 times as far
    GAP = 0.15, 0.6         # seconds between two frames that are compared
    STEADY = 0.1            # seconds the player must already have been going the same way in both
    WALKED = 1.0            # tiles between them, or there is nothing to tell the choices apart by
    WORST = 1.0             # tiles off that count as no match
    FORGET = 0.9            # stacks come and go
    NEEDED = 1.5            # tiles of difference with the current one before another is trusted

    def __init__(self):
        self.speed = None               # movespeed read from the buff bar
        self.scales = {}                # what was learned at each movespeed read
        self.errors = {}
        self.trail = deque(maxlen=400)  # (time, x, y) going by the movespeed read
        self.frames = deque(maxlen=12)  # (time, [(label, x, y)])

    def scale(self, speed):
        """At a movespeed not walked at yet, the usual one: a buff that isn't read at all speeds up every reading alike. It
        takes two readings to agree, because a misread haste icon is only wrong at its own."""
        return self.scales.get(round(speed), statistics.median_low([1.0, *self.scales.values()]))

    def step(self, when, dx, dy, speed):
        """The keys were held for dx, dy tiles at the movespeed read."""
        if speed != self.speed:
            self.speed = speed
            self.trail.clear()
            self.frames.clear()
        _, x, y = self.trail[-1] if self.trail else (0, 0.0, 0.0)
        self.trail.append((when, x + dx, y + dy))

    def learn(self, when, offsets):
        """when: the moment the frame shows. offsets: (label, x, y) in tiles from the player for every detection in it."""
        speed, trail, frames = self.speed, tuple(self.trail), tuple(self.frames)
        self.frames.append((when, offsets))
        if speed is None or len(trail) < 2 or when > trail[-1][0]:
            return
        for before, earlier in frames:
            if self.GAP[0] <= when - before <= self.GAP[1]:
                walked = self._straight(trail, before, when)
                if walked is not None:
                    self._compare(round(speed), walked, earlier, offsets)
                    return

    def _straight(self, trail, before, when):
        """The tiles walked between two moments as an array, or None when the player started, stopped or turned."""
        points = [np.array(position_at(trail, t, trail[-1][1:])) for t in (before - self.STEADY, before, when - self.STEADY, when)]
        steps = points[1] - points[0], points[3] - points[2], points[2] - points[1]
        lengths = [np.linalg.norm(step) for step in steps]
        if min(lengths[:2]) < 0.7 * self.STEADY * (self.speed or 0) / 4 or np.linalg.norm(points[3] - points[1]) < self.WALKED:
            return None
        ways = [step / length for step, length in zip(steps, lengths) if length]
        return points[3] - points[1] if all(way @ ways[0] > 0.98 for way in ways) else None

    def _compare(self, speed, walked, earlier, offsets):
        errors = []
        for name, x, y in earlier:
            moved = [(x - tx, y - ty) for label, tx, ty in offsets if label == name]
            if moved:
                off = np.linalg.norm(np.array(moved)[:, None] - self.CHOICES[None, :, None] * walked, axis=2).min(axis=0)
                if off.min() < self.WORST / 2:
                    errors.append(np.minimum(off, self.WORST))
        if not errors:
            return
        total = self.errors[speed] = self.errors.get(speed, 0) * self.FORGET + np.mean(errors, axis=0)
        self.scales[speed] = self.scale(speed)      # one that turns out right counts too
        now = int(np.abs(self.CHOICES - self.scales[speed]).argmin())
        if total[now] - total.min() >= self.NEEDED:
            self.scales[speed] = float(self.CHOICES[int(total.argmin())])


def confirmed_shift(look, wait, hurry=lambda: False):
    """How far the tracked position is off as (x, y), or None. look() measures it from the sprinkler in a new frame, or returns
    None when there is none. The model sometimes takes something else for the sprinkler, mostly while the real one is out
    of view, but not on the same spot in two frames. wait() lets a new frame arrive. hurry(): whether there is something better
    to do than a third look."""
    shift = look()
    if shift is None or distance(shift, (0, 0)) <= SPRINKLER_JUMP:
        return shift
    for _ in range(SPRINKLER_LOOKS):
        wait()
        again = look()
        if again and distance(again, shift) <= SPRINKLER_SAME:
            return again
        if hurry():
            break
    return None


class SprinklerWatch:
    """Decides when to look for the sprinkler, and when it has been missing for so long that the tracked position must be wrong."""

    def __init__(self):
        self.looked_at = -math.inf
        self.found = False          # without one placed there is nothing to search for
        self.missing_since = None
        self.searches = 0

    def due(self, now, moved):
        return moved or self.missing_since is not None or now - self.looked_at >= SPRINKLER_CHECK

    def looked(self, now, seen, expected):
        """expected: whether the sprinkler should be in view from the tracked position. Returns whether to go and search for it."""
        self.looked_at = now
        if seen:
            self.found = True
            self.searches = 0
        if seen or not expected or not self.found:
            self.missing_since = None
            return False
        if self.missing_since is None:
            self.missing_since = now
        if now - self.missing_since < SPRINKLER_MISSING or self.searches >= SEARCH_STEPS:
            return False
        self.searches += 1
        # the next step only has to wait for the walk and a look
        self.missing_since = now - SPRINKLER_MISSING
        return True


def came_near(history, since, current):
    """Whether the player has been within HIT_REACH of a spot since a time, as a function of the spot. history: the same
    points position_at takes."""
    been = [current]
    for when, x, y in reversed(tuple(history)):
        been.append((x, y))
        if when < since:
            break       # where the player still was at that time
    return lambda x, y: any(distance(spot, (x, y)) <= HIT_REACH for spot in been)


def walk_path(start, end):
    """The corner points of a walk: the diagonal first, then what is left of the longer axis."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    diagonal = min(abs(dx), abs(dy))
    return [start, (start[0] + math.copysign(diagonal, dx), start[1] + math.copysign(diagonal, dy)), end]


def _point_to_segment(point, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    along = 0.0 if not length else max(0.0, min(1.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length))
    return distance(point, (a[0] + along * dx, a[1] + along * dy))


def path_clear(start, end, obstacles, radius=CLEAR_DISTANCE):
    points = walk_path(start, end)
    return all(_point_to_segment(o, a, b) >= radius for o in obstacles for a, b in zip(points, points[1:]))


def steer(start, end, obstacles):
    """Where to walk next so the way to end misses the obstacles, or end itself when nothing is in the way.
    An obstacle the player or the end already touches can't be avoided, so it is left out."""
    obstacles = [o for o in obstacles if distance(o, start) >= CLEAR_DISTANCE and distance(o, end) >= CLEAR_DISTANCE]
    if path_clear(start, end, obstacles):
        return end
    best, best_cost = end, math.inf
    for obstacle in obstacles:
        for step in range(16):
            angle = step * math.pi / 8
            via = (obstacle[0] + 1.5 * math.cos(angle), obstacle[1] + 1.5 * math.sin(angle))
            if distance(via, start) < REACHED or not path_clear(start, via, obstacles):
                continue
            cost = distance(start, via) + distance(via, end) + (0 if path_clear(via, end, obstacles) else 3)
            if cost < best_cost:
                best, best_cost = via, cost
    return best


# --- deciding ---


class RedBrain:
    """Remembers what was seen and picks where to go next. observe() runs on the scanner thread and the rest
    on the gather's thread, so callers hold one lock around every call."""

    def __init__(self, token_order=(), ignored=(), leash=8.0, field=None, stand_on_hits=False, token_area=None,
                 plan=Plan(), triangles=False):
        """leash: how far from the start tokens may be. field: the (left, bottom, right, top) targets and marks
        may be in, because a set is spread over the whole field. Without it they keep to the leash too.
        triangles: stretch the triangle after taking Triangulate.
        token_area: the part of the field tokens may be in, however far the leash reaches.
        stand_on_hits: be shot on a hit target after every Target Practice, not only to empty a nearly full bag."""
        self.token_order = {name: index for index, name in enumerate(token_order)}
        self.ignored = set(ignored)
        self.leash = leash
        self.field = field
        self.token_area = token_area
        self.practice_until = -math.inf
        self.version = 0
        self.targets = []   # {kind, far, x, y, born, seen, spotted, sightings, missed, walked, counted, started, alone}
        self.marks = []     # {name, x, y, seen, sightings}
        self.tokens = []    # {name, x, y, seen, sightings}
        self.taken = []     # tokens just walked over: (name, x, y, time)
        self.under = None   # {name, x, y, until} of the duped token the player is standing under
        self.search = None  # where to walk to find the sprinkler again
        self.hits = deque()
        self.stacks = 0
        self.precision_at = -math.inf
        self.icon_stacks = None     # stacks last read from the buff bar, None while it shows no Precision
        self.icon_known = False
        self.star_seen = -math.inf
        self.speed = math.inf       # tiles a second
        self.bag_full_since = None
        self.stand_on_hits = stand_on_hits
        self.triangles = triangles
        self.triangle = None        # {start, mark, end, until, reached} while one is open over a mark
        self.plan = plan
        self.star_began = -math.inf
        self.star_far = 0           # far targets hit alone in this star
        self.star_tries = 0         # and since enough marks were last up

    # --- what is on the field ---

    def observe(self, seen, now, in_view=None, was_near=None, in_frame=None):
        """seen: (token label, x, y) for every detection in one frame, taken at now. in_view(x, y): whether the frame showed
        that spot. A target there that wasn't detected is gone, one outside it may still be waiting.
        in_frame(x, y): the same for the larger area that is searched for target rings.
        was_near(x, y): whether the player has just been at that spot. Only the player hits targets, so one that looks hit
        anywhere else isn't."""
        self.version += 1
        flashes = []
        for name, x, y in seen:
            if name in TARGET_KINDS:
                kind = TARGET_KINDS[name]
                if kind == "hit" and was_near and not was_near(x, y):
                    if name != "Fully Collected Target":
                        flashes.append((x, y))
                        continue        # green flashes and the circles under falling coconuts look like hit targets
                    kind = "far"        # the violet one is nearly the same colour
                self._see_target(kind, x, y, now)
            elif name in MARK_REACH:
                self._remember(self.marks, name, x, y, now, SAME_TARGET)
            elif name not in self.ignored and not any(
                    name == taken and distance((x, y), (tx, ty)) < SAME_TARGET for taken, tx, ty, _ in self.taken):
                self._remember(self.tokens, name, x, y, now, SAME_TOKEN)
        looked_at = in_frame or in_view or (lambda _x, _y: True)
        for target in self.targets:
            spot = target["x"], target["y"]
            if target["spotted"] != now and looked_at(*spot) and not any(distance(spot, flash) < SAME_TARGET for flash in flashes):
                target["unseen"] += 1
            if in_view and now - target["spotted"] <= TARGET_LIFE and not in_view(target["x"], target["y"]):
                target["seen"] = now
        for token in self.tokens:
            if (in_view and token["name"] == PRACTICE_TOKEN and now - token["spotted"] <= PRACTICE_MEMORY
                    and not in_view(token["x"], token["y"])):
                token["seen"] = now
        self._mark_started_sets()
        self._count_full_set(now)
        gone = [t for t in self.targets if now - t["seen"] > TARGET_MEMORY]
        if any(t["walked"] is None and self._sure(t) and self._still_there(t) for t in gone):
            self.hits.clear()   # one was left, so that set gives no Precision
        self.targets = [t for t in self.targets if t not in gone]
        self.marks = [m for m in self.marks if now - m["seen"] <= MARK_MEMORY]
        if self._marks_up() >= self.plan.star_marks:
            self.star_tries = 0
        self.tokens = [t for t in self.tokens if now - t["seen"] <= TOKEN_MEMORY]
        # one that wasn't picked up isn't tried over and over
        self.taken = [t for t in self.taken
                      if now - t[3] <= (PRACTICE_MEMORY if t[0] == PRACTICE_TOKEN or hovers(t[0]) else 1.0)]

    def shift(self, dx, dy):
        """The tracked position was off by this much, and so was everything placed from it."""
        for item in self.targets + self.marks + self.tokens + ([self.under] if self.under else []):
            item["x"] += dx
            item["y"] += dy
        self.taken = [(name, x + dx, y + dy, when) for name, x, y, when in self.taken]
        if self.triangle:
            for corner in ("start", "mark", "end"):
                x, y = self.triangle[corner]
                self.triangle[corner] = x + dx, y + dy
        self.search = None

    def forget(self):
        """Drop everything remembered from the screen, once it is too old to walk to."""
        self.version += 1       # a walk under way is planned again
        self.targets, self.marks, self.tokens = [], [], []
        self.under = self.search = None

    def search_back(self, position):
        """Walk towards the camera to bring the sprinkler into view. Targets still come first."""
        self.search = position[0], position[1] - SEARCH_STEP

    @staticmethod
    def _remember(known, name, x, y, now, radius):
        same = [item for item in known if item["name"] == name and distance((item["x"], item["y"]), (x, y)) < radius]
        if same:
            item = min(same, key=lambda item: distance((item["x"], item["y"]), (x, y)))
            RedBrain._see_again(item, x, y)
            item["seen"] = item["spotted"] = now
        else:
            known.append({"name": name, "x": x, "y": y, "seen": now, "spotted": now, "sightings": 1})

    @staticmethod
    def _see_again(item, x, y):
        """Nothing on the field moves, but every frame puts it somewhere a little different. Following each one makes the player
        turn back and forth on the way there, so the spot is the average of the sightings."""
        item["sightings"] += 1
        share = max(1 / item["sightings"], NEWEST_SHARE)
        item["x"] += (x - item["x"]) * share
        item["y"] += (y - item["y"]) * share

    def _see_target(self, kind, x, y, now):
        near = [t for t in self.targets if distance((t["x"], t["y"]), (x, y)) < (
            SAME_SPOT if t["spotted"] == now else SAME_TARGET)]
        if not near:
            self.targets.append({"kind": kind, "far": kind == "far", "x": x, "y": y, "born": now, "seen": now, "spotted": now,
                                 "sightings": 1, "unseen": 0, "missed": 0, "walked": now if kind == "hit" else None, "counted": False, "started": False, "alone": False})
            return
        target = min(near, key=lambda t: distance((t["x"], t["y"]), (x, y)))
        self._see_again(target, x, y)
        target.update(seen=now, spotted=now, unseen=0)
        if kind == "hit":
            target.update(kind="hit", missed=0)
            target["walked"] = now if target["walked"] is None else target["walked"]
        elif target["walked"] is not None and now - target["walked"] > HIT_CONFIRM:
            target["missed"] += 1
            if target["missed"] >= SURE_SIGHTINGS:      # still not hit: walk over it again
                if target["alone"]:
                    self.star_far -= 1
                    self.star_tries -= 1
                target.update(kind=kind, walked=None, counted=False, missed=0, alone=False)
        elif target["kind"] == "near" and kind == "far":
            target["kind"] = "far"
        if kind == "far":
            target["far"] = True

    def _mark_started_sets(self):
        """Mark every target of a set that has had a near one hit. A far one hit alone leaves the rest for Red Boost."""
        hits = [t["born"] for t in self.targets if t["walked"] is not None and not t["far"]]
        for target in self.targets:
            if any(abs(target["born"] - born) <= SET_SPREAD for born in hits):
                target["started"] = True

    def _count_full_set(self, now):
        """Count the targets seen turning green, and treat three with none left over as a full set. Far ones hit
        alone come from different sets, so they don't count."""
        far_only = self.mode(now) == "marks"
        for target in self.targets:
            if target["kind"] == "hit" and not target["counted"] and now - target["walked"] > HIT_CONFIRM:
                target["counted"] = True
                if target["started"] or not (far_only or target["alone"]):
                    self.hits.append(target["walked"])
        while self.hits and now - self.hits[0] > SET_SECONDS:
            self.hits.popleft()
        if len(self.hits) >= 3 and not any(self._sure(t) for t in self.open_targets()):
            self.hits.clear()
            if now - self.precision_at > PRECISION_SECONDS:
                self.stacks = 0
            self.stacks = min(10, self.stacks + 1)
            self.precision_at = now

    def open_targets(self):
        return [t for t in self.targets if t["walked"] is None and self._in_field(t) and self._still_there(t)]

    @staticmethod
    def _sure(target):
        return target["sightings"] >= SURE_SIGHTINGS

    @staticmethod
    def _still_there(target):
        return target["sightings"] >= PROVEN_SIGHTINGS or target["unseen"] < target["sightings"]

    def _in_leash(self, item):
        return math.hypot(item["x"], item["y"]) <= self.leash

    def _near_home(self, item):
        return math.hypot(item["x"], item["y"]) <= min(self.leash, HOME_REACH)

    def _in_token_area(self, item):
        if self.token_area is None:
            return self._in_leash(item)
        left, bottom, right, top = self.token_area
        return left <= item["x"] <= right and bottom <= item["y"] <= top

    def _token_spot(self, token):
        """Where to walk for a token. A Target Practice token is wanted right up to the edge of the field, but the walk stays
        on the flowers."""
        spot = token["x"], token["y"]
        if token["name"] != PRACTICE_TOKEN or self.token_area is None or self._in_token_area(token):
            return spot
        left, bottom, right, top = self.token_area
        return (min(max(spot[0], left - PRACTICE_EDGE), right + PRACTICE_EDGE),
                min(max(spot[1], bottom - PRACTICE_EDGE), top + PRACTICE_EDGE))

    def _practice_in_reach(self, token):
        if self.token_area is None or self.field is None:
            return self._in_token_area(token)
        left, bottom, right, top = self.field
        return (left - PRACTICE_SLACK <= token["x"] <= right + PRACTICE_SLACK
                and bottom - PRACTICE_SLACK <= token["y"] <= top + PRACTICE_SLACK)

    def _in_field(self, item):
        if self.field is None:
            return self._in_leash(item)
        left, bottom, right, top = self.field
        return left <= item["x"] <= right and bottom <= item["y"] <= top

    def _in_reach(self, item, now):
        """A star grows in the flames around the player, so it isn't left for a mark on the far side of the field.
        Only the targets of a set that Precision needs are worth that."""
        return self._near_home(item) if self.star_active(now) else self._in_field(item)

    def arrived(self, goal, now):
        """The player reached a goal."""
        if goal.kind == "target":
            alone = self.mode(now) == "star" and self._star_play(now) in ("far", "marks")
            for target in self.targets:
                if target["walked"] is None and distance((target["x"], target["y"]), (goal.x, goal.y)) < SAME_TARGET:
                    target["walked"] = now
                    if alone and target["far"] and not target["started"]:
                        target["alone"] = True
                        self.star_far += 1
                        self.star_tries += 1
            self._mark_started_sets()
        elif goal.kind == "search":
            self.search = None
        elif goal.kind == "token" and hovers(goal.name):
            self.under = {"name": goal.name, "x": goal.x, "y": goal.y, "until": now + HOVER_SECONDS}
        elif goal.kind == "token":
            reached = [t for t in self.tokens if t["name"] == goal.name
                       and distance(self._token_spot(t), (goal.x, goal.y)) < SAME_TARGET]
            self.taken.append((goal.name, goal.x, goal.y, now))
            self.taken += [(goal.name, t["x"], t["y"], now) for t in reached]
            if goal.name == PRACTICE_TOKEN and not self.precision_safe(now):
                self.practice_until = now + PRACTICE_WAIT
            self.tokens = [t for t in self.tokens if t not in reached]
            if self.triangles and goal.name in TRIANGLE_TOKENS:
                self.triangle = self._open_triangle((goal.x, goal.y), now)
        elif goal.kind == "stretch" and self.triangle:
            self.triangle["reached"] = True

    def _standing_under(self, position, now):
        """Whether to stay under a duped token. Once it is gone or has had its time, it is done with."""
        under = self.under
        if not under:
            return False
        spot = under["x"], under["y"]
        if distance(position, spot) > HOVER_REACH:
            self.under = None       # a target came first
            return False
        there = [t for t in self.tokens if t["name"] == under["name"] and distance((t["x"], t["y"]), spot) < SAME_TARGET]
        if there and now < under["until"]:
            return True
        self.under = None
        self.taken.append((under["name"], *spot, now))
        self.tokens = [t for t in self.tokens if t not in there]
        if self.triangles and under["name"] in TRIANGLE_TOKENS:
            self.triangle = self._open_triangle(spot, now)
        return False

    # --- buffs ---

    def read_buffs(self, now, precision, star, bag_full):
        """precision: the (stacks, seconds left) on the buff bar, or None when it shows no Precision. The sets
        counted here only stand in for it until the icon has been seen once."""
        if precision:
            self.icon_known = True
            self.stacks = self.icon_stacks = precision[0]
            self.precision_at = now - (PRECISION_SECONDS - precision[1])
        else:
            self.icon_stacks = None
            if self.icon_known:
                self.stacks = 0
        if star:
            if now - self.star_seen > STAR_APART:
                self.star_began, self.star_far, self.star_tries = now, 0, 0
            self.star_seen = now
        if not bag_full:
            self.bag_full_since = None
        elif self.bag_full_since is None:
            self.bag_full_since = now

    def precision_safe(self, now):
        return self.stacks >= self.plan.stacks and now - self.precision_at < PRECISION_SECONDS - self.plan.refresh_at

    def star_active(self, now):
        return now - self.star_seen <= STAR_GRACE

    def mode(self, now):
        """'star' and 'fill' go for whole sets, 'marks' for the far target of sets not started yet, and 'convert' finishes the set
        it is on and then stands on a hit target to be shot. Being shot spends Flame Heat, so 'convert' never runs during Scorching Star."""
        if self.star_active(now):
            return "star"
        if self.bag_full_since is not None and now - self.bag_full_since <= BAG_HIT_SECONDS:
            return "convert"
        return "marks" if self.plan.far_only and self.precision_safe(now) else "fill"

    def _marks_up(self):
        """How many Precise Marks are close enough to stand in during a star."""
        return sum(m["name"] == "Precise Mark Station" and self._sure(m) and self._near_home(m) for m in self.marks)

    def _star_play(self, now):
        """What a star needs next: 'set' is all three wherever they are, 'far' only far ones, 'marks' only far ones that
        put a mark close by, and 'close' all three close by."""
        if not self.precision_safe(now) or (self.plan.star_refresh and self.precision_at < self.star_began - FRESH_PRECISION):
            return "set"
        if self.star_far < self.plan.star_far:
            return "far"
        if self._marks_up() < self.plan.star_marks and self.star_tries < self.plan.star_marks + EXTRA_TRIES:
            return "marks"
        return "close"

    def _left_alone(self, now):
        """The near targets not to hit, because only the far one of their set is wanted."""
        mode = self.mode(now)
        if mode not in ("marks", "star"):
            return []
        near = [t for t in self.open_targets() if t["kind"] == "near" and not t["started"]]
        play = self._star_play(now) if mode == "star" else "far"
        if play == "far":
            return near

        def left(target):
            far = [t for t in self.targets if t["far"] and abs(t["born"] - target["born"]) <= SET_SPREAD]
            if any(t["alone"] for t in far):
                return True     # hitting the rest now would cost the mark
            return play == "marks" and (any(self._near_home(t) for t in far) if far else now - target["born"] < FAR_WAIT)
        return [t for t in near if left(t)]

    # --- where to go ---

    def target_waiting(self, position, now):
        """Whether there is a target to walk to right now."""
        return self._target_goal(position, now, self.mode(now), None) is not None

    def obstacles(self, now, goal=None):
        """Targets a walk must not touch: the near ones, while they are being left for Red Boost."""
        if goal and goal.kind == "target" and goal.name == "near":
            return []
        return [(t["x"], t["y"]) for t in self._left_alone(now)]

    def choose(self, position, now, current=None):
        """The next Goal, or None to stand still. current is the goal being walked to; it is kept while it is
        still a good one, so close calls don't make the player dither."""
        mode = self.mode(now)
        if mode == "convert":
            goal = self._target_goal(position, now, mode, current) or self._shot_goal(position)
            if goal:
                return goal
        if self.triangle and now >= self.triangle["until"]:
            self.triangle = None
        goal = self._target_goal(position, now, mode, current) or self._last_shot_goal(position, now, mode)
        if goal is None and not self.triangle and self._set_unfinished(position, now):
            return None
        if goal is None and self._standing_under(position, now):
            return None
        if goal is None and self.triangle and (not self.triangle["reached"] or self._pulled_off(position, now, current)):
            self._clear_end(self.triangle, now)     # a target may have turned up there since
            goal = Goal("stretch", "", *self.triangle["end"])
        if goal is None and self.search:
            goal = Goal("search", "", *self.search)
        if goal is None and not self.triangle:
            goal = self._practice_goal(position, now)
        goal = goal or self._token_goal(position, now, mode, current)
        # standing still keeps an open triangle over the mark
        return goal if goal or self.triangle else self._stay_goal(position, now, current)

    def _set_unfinished(self, position, now):
        """Whether a target was just hit and others of its set are wanted but not seen yet. Leaving for a token or a place to
        stand would only make the player turn around when the next one shows up."""
        walked = [t for t in self.targets if t["walked"] is not None and self._sure(t)]
        last = max(walked, key=lambda t: t["walked"], default=None)
        if (last is None or now - last["walked"] > SET_WAIT or now > last["born"] + TARGET_SECONDS
                or last["alone"] or (self.mode(now) == "marks" and not last["started"])
                or distance(position, self._middle()) > SET_WAIT_REACH):
            return False
        return sum(self._sure(t) and abs(t["born"] - last["born"]) <= SET_SPREAD for t in self.targets) < 3

    def _middle(self):
        left, bottom, right, top = self.field or (0.0, 0.0, 0.0, 0.0)
        return (left + right) / 2, (bottom + top) / 2

    def _practice_goal(self, position, now):
        """While Precision needs a set, the closest Target Practice token anywhere on the field: without one no targets show up.
        They land on the far side from the bee, so after taking it the middle is the closest place to all of the field."""
        if self.precision_safe(now) or PRACTICE_TOKEN in self.ignored:
            return None
        if now < self.practice_until and self.field:
            middle = self._middle()
            return Goal("stay", "", *middle) if distance(position, middle) > MIDDLE_SLACK else None
        tokens = [t for t in self.tokens if t["name"] == PRACTICE_TOKEN and self._practice_in_reach(t)]
        spot = min(map(self._token_spot, tokens), key=lambda spot: distance(spot, position), default=None)
        return Goal("token", PRACTICE_TOKEN, *spot) if spot else None

    def _shot_goal(self, position, wanted=lambda _target: True):
        hit = [t for t in self.targets if t["walked"] is not None and self._in_field(t) and wanted(t)]
        nearest = min(hit, key=lambda t: distance((t["x"], t["y"]), position), default=None)
        return Goal("shot", "", nearest["x"], nearest["y"]) if nearest else None

    def _last_shot_goal(self, position, now, mode):
        """With stand_on_hits, the closest hit target the bee hasn't shot yet. Being shot there picks up every ability
        token, so this comes before the tokens."""
        if not self.stand_on_hits or mode == "star":
            return None
        dangers = self.obstacles(now)
        return self._shot_goal(position, lambda t: (
            now + distance((t["x"], t["y"]), position) / self.speed <= t["born"] + TARGET_SECONDS
            and all(distance((t["x"], t["y"]), d) >= CLEAR_DISTANCE for d in dangers)))

    def _open_triangle(self, start, now):
        """The triangle from a Triangulate taken at start, with a place to stand that stretches it over a mark, or
        None when no mark is up."""
        mark = self._mark(start, now)
        if not mark:
            return None
        centre = mark["x"], mark["y"]
        away = distance(start, centre)
        end = centre
        if away > REACHED:
            # past the middle, but still inside the mark, and a tile or more from the edge (field reaches two past it)
            step_x, step_y = (centre[0] - start[0]) / away, (centre[1] - start[1]) / away
            past = 0.7 * MARK_REACH[mark["name"]]
            if self._in_field({"x": centre[0] + step_x * (past + 3), "y": centre[1] + step_y * (past + 3)}):
                end = centre[0] + step_x * past, centre[1] + step_y * past
        triangle = {"start": start, "mark": centre, "reach": MARK_REACH[mark["name"]], "end": end,
                    "until": now + TRIANGLE_SECONDS, "reached": False}
        self._clear_end(triangle, now)
        return triangle

    def _clear_end(self, triangle, now):
        """Move a triangle's end off the targets, to a spot on the flowers and in the mark if there is one."""
        triangle["end"] = self._clear_spot(triangle["end"], self.obstacles(now), lambda o: (
            self._past_flowers(o), distance(o, triangle["mark"]) > triangle["reach"]))

    def _pulled_off(self, position, now, current):
        """Whether a target took the player to where the triangle misses its mark, with time left to walk back to its end."""
        start, mark, end = (self.triangle[corner] for corner in ("start", "mark", "end"))
        back = distance(position, end)
        if back <= REACHED or now + back / self.speed >= self.triangle["until"]:
            return False
        # a walk back is finished, or it would stop as soon as the triangle only just covers the mark
        return (current is not None and current.kind == "stretch"
                or _point_to_segment(mark, start, position) > max(1, _point_to_segment(mark, start, end)))

    def _target_goal(self, position, now, mode, current):
        left_alone = self._left_alone(now)
        targets = [t for t in self.open_targets() if t not in left_alone]
        play = self._star_play(now) if mode == "star" else None
        if mode == "convert" and any(t["walked"] is not None for t in self.targets):
            # the hit ones are only shot when their time is up, so there is time to finish their set but not to start another
            hits = [t["born"] for t in self.targets if t["walked"] is not None]
            targets = [t for t in targets if t["started"] or (
                not self.precision_safe(now) and any(abs(t["born"] - born) <= SET_SPREAD for born in hits))]
        elif play in ("marks", "close"):
            centre = self._mark(position, now) or {"x": 0.0, "y": 0.0}
            targets = [t for t in targets if self._near_home(t) and (
                (play == "marks" and t["kind"] == "far")
                or distance((t["x"], t["y"]), (centre["x"], centre["y"])) <= STAR_REACH)]
        # one that is gone before the player gets there only costs the others
        targets = [t for t in targets
                   if now + distance((t["x"], t["y"]), position) / self.speed <= t["born"] + TARGET_SECONDS]
        # one seen only once may be flames, so it doesn't pull the player off the others
        targets = [t for t in targets if self._sure(t)] or targets
        if not targets:
            return None
        nearest = sorted(targets, key=lambda t: distance((t["x"], t["y"]), position))[:ROUTE_TARGETS]
        # a walk to the far one still picks up near ones that turn up or become wanted on the way
        keep = current and current.kind == "target" and (current.name != "far" or all(t["kind"] == "far" for t in targets))

        def value(order):
            """The targets still there when the player gets to them, then the length of the walk."""
            at, walked, hits = position, 0.0, 0
            for target in order:
                spot = target["x"], target["y"]
                walked += distance(at, spot)
                at = spot
                hits += now + walked / self.speed <= target["born"] + TARGET_SECONDS
            if keep and distance((order[0]["x"], order[0]["y"]), (current.x, current.y)) < SAME_TARGET:
                walked -= ROUTE_SLACK
            return -hits, walked
        return self._as_target_goal(min(itertools.permutations(nearest), key=value)[0])

    @staticmethod
    def _as_target_goal(target):
        return Goal("target", target["kind"], target["x"], target["y"])

    def _token_goal(self, position, now, mode, current):
        dangers = self.obstacles(now)
        mark = self._mark(position, now)
        inside = mark and distance((mark["x"], mark["y"]), position) <= MARK_REACH[mark["name"]]
        best, best_cost = None, (True, math.inf)
        for token in self.tokens:
            spot = token["x"], token["y"]
            # a mark can lie past the leash, and the tokens in it are close by while the player stands there
            beside = inside and distance(spot, (mark["x"], mark["y"])) <= MARK_REACH[mark["name"]]
            # standing in a mark is worth more than a token on the far side of the field
            near = self._near_home(token) if inside else self._in_leash(token)
            if not (beside or (near and self._in_token_area(token))) or any(distance(spot, d) < CLEAR_DISTANCE for d in dangers):
                continue
            if self.triangle and _point_to_segment(self.triangle["mark"], self.triangle["start"], spot) > 1:
                continue    # going there would pull the triangle off the mark
            rank = self.token_order.get(token["name"], len(self.token_order))
            away = distance(spot, position)
            spare = False
            if mode == "star":
                # leaving the marks or the flames costs more than any token is worth
                centre, reach = ((mark["x"], mark["y"]), MARK_REACH[mark["name"]]) if inside else ((0.0, 0.0), STAR_REACH)
                if distance(spot, centre) > reach:
                    continue
            elif rank >= len(self.token_order) / 2 and away > NEAR_TOKEN:
                # not worth passing up a mark or a better token for, but better than standing still
                if mark or rank >= len(self.token_order):
                    continue
                spare = True
            cost = away + 0.1 * rank
            if current and current.kind == "token" and current.name == token["name"] \
                    and distance(spot, (current.x, current.y)) < SAME_TOKEN:
                cost -= 0.75
            if (spare, cost) < best_cost:
                best, best_cost = token, (spare, cost)
        return Goal("token", best["name"], best["x"], best["y"]) if best else None

    def _mark(self, position, now):
        """The mark worth standing in: a Precise Mark before any other, then the closest. Only a Precise Mark is worth
        leaving the sprinkler and the tokens around it for."""
        marks = [m for m in self.marks if self._near_home(m) or (m["name"] == "Precise Mark Station" and self._in_reach(m, now))]
        return min(marks, key=lambda m: (m["name"] != "Precise Mark Station", distance((m["x"], m["y"]), position)),
                   default=None)

    def _stay_goal(self, position, now, current=None):
        """Stand in a mark, or near the middle without one, and off every target that would be hit or shot."""
        mark = self._mark(position, now)
        # a walk to a place to stand is finished, or it would stop on the very edge and need another step
        spot = (current.x, current.y) if current and current.kind == "stay" else position
        if mark:
            centre, reach = (mark["x"], mark["y"]), MARK_REACH[mark["name"]]
            if distance(spot, centre) > reach:
                # the part of the mark closest to the middle of the field
                from_home = math.hypot(*centre)
                pull = min(from_home, reach * 0.6) / from_home if from_home else 0
                spot = centre[0] * (1 - pull), centre[1] * (1 - pull)
            spot = self._on_flowers(spot, centre)
        elif math.hypot(*spot) > HOME_SLACK:
            spot = 0.0, 0.0
        dangers = [(t["x"], t["y"]) for t in self.targets if t["walked"] is not None] + self.obstacles(now)
        spot = self._clear_spot(spot, dangers)
        return None if distance(spot, position) < REACHED else Goal("stay", "", *spot)

    def _on_flowers(self, spot, sign):
        """A mark by the edge of the field reaches past the flowers, but its sign always stands on them. So near an edge
        the player stands no further out than the sign."""
        if self.field is None:
            return spot
        left, bottom, right, top = self.field

        def inward(value, middle, low, high):
            past_low = value < low + EDGE_ROOM and value < middle - SIGN_SLACK
            past_high = value > high - EDGE_ROOM and value > middle + SIGN_SLACK
            return middle if past_low or past_high else value
        return inward(spot[0], sign[0], left, right), inward(spot[1], sign[1], bottom, top)

    def _past_flowers(self, spot):
        if self.field is None:
            return False
        left, bottom, right, top = self.field
        return not (left + FIELD_MARGIN <= spot[0] <= right - FIELD_MARGIN
                    and bottom + FIELD_MARGIN <= spot[1] <= top - FIELD_MARGIN)

    @staticmethod
    def _clear_spot(spot, dangers, drawbacks=lambda _spot: False):
        """The closest place to spot that isn't on a target, from those with the fewest drawbacks."""
        if all(distance(spot, d) >= CLEAR_DISTANCE for d in dangers):
            return spot
        options = [(spot[0] + reach * math.cos(step * math.pi / 8), spot[1] + reach * math.sin(step * math.pi / 8))
                   for reach in (0.6, 1.2, 1.8, 2.4) for step in range(16)]
        # a little past the edge, so it doesn't step again when the target's position wobbles
        free = [o for o in options if all(distance(o, d) >= CLEAR_DISTANCE + 0.2 for d in dangers)]
        return min(free, key=lambda o: (drawbacks(o), round(distance(o, spot), 3), math.hypot(*o)), default=spot)


def same_goal(a, b):
    """Whether a walk to a can carry on now that the plan says b."""
    if a is None or b is None:
        return a is b
    return a.kind == b.kind and a.name == b.name and distance((a.x, a.y), (b.x, b.y)) <= SAME_GOAL
