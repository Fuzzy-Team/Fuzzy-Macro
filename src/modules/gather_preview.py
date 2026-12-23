"""The Gather tab's field preview: where a gather starts, where its sprinklers go and the path its pattern walks.

Distances are in studs from the field center, x right and y up, as the camera faces when the player lands in the
field. The path is relative to the gather start, before the camera turn setting and the field's walls, which the map
applies so it can follow a drag. The pattern file runs for real with a keyboard that records moves instead of pressing keys. It follows the
macro's keyboard code: walk(k, t) covers 28·t studs, tileWait(n) covers 4·n − ⅛ studs, held keys add up and the
camera turn keys rotate the keys' directions by 45°.
"""

import builtins
import math
import os
import random
import sys
import time as realTime
import types

from modules.field_layout import (
    STUDS_PER_FLOWER,
    STUDS_PER_MS,
    STUDS_PER_TILE,
    landingFieldMap,
    sprinklerCount,
    sprinklerOffsetTiles,
    sprinklerSpots,
    startLocationMs,
)
from modules.gather_session import AI_PATTERNS, FALLBACK_PATTERN, field_pattern_variables, pattern_supports_field

DIRECTIONS = {"w": (0, 1), "s": (0, -1), "a": (-1, 0), "d": (1, 0)}
TURN_DEGREES = 45
MAX_MOVES = 20000
MAX_SECONDS = 2
SAFE_MODULES = {"math": math, "random": random}


class NeedsMacro(Exception):
    """The pattern uses something only the running macro has, such as the screen."""


class Recorder:
    def __init__(self, movespeed):
        self.movespeed = movespeed
        self.yaw = 0
        self.x = self.y = self.t = 0.0
        self.held = []
        self.path = [(0.0, 0.0)]
        self.moves = 0

    def heading(self):
        dx = sum(DIRECTIONS[k][0] for k in self.held if k in DIRECTIONS)
        dy = sum(DIRECTIONS[k][1] for k in self.held if k in DIRECTIONS)
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return None
        angle = math.radians(self.yaw)
        dx, dy = dx/length, dy/length
        return dx*math.cos(angle) - dy*math.sin(angle), dx*math.sin(angle) + dy*math.cos(angle)

    def advance(self, seconds, studs):
        if seconds <= 0:
            return
        self.t += seconds
        heading = self.heading()
        if heading is None or studs <= 0:
            return
        self.moves += 1
        if self.moves > MAX_MOVES:
            raise RuntimeError(f"it makes more than {MAX_MOVES} moves, so it may loop forever")
        self.x += heading[0]*studs
        self.y += heading[1]*studs
        self.path.append((self.x, self.y))

    def down(self, key):
        key = str(key).lower()
        if key not in self.held:
            self.held.append(key)

    def up(self, key):
        key = str(key).lower()
        if key in self.held:
            self.held.remove(key)

    def hold(self, seconds):
        self.advance(seconds, self.movespeed*seconds)

    def tiles(self, n):
        studs = max(0.0, n*STUDS_PER_TILE - 1/8)
        self.advance(studs/self.movespeed, studs)


class RecordingKeyboard:
    def __init__(self, recorder):
        self._r = recorder

    def keyDown(self, k, pause=True):
        self._r.down(k)

    def keyUp(self, k, pause=True):
        self._r.up(k)

    def hold(self, seconds):
        self._r.hold(seconds)

    def tileWait(self, n, hasteCap=0, until=None):
        self._r.tiles(n)
        return True

    def walk(self, k, t, applyHaste=True, method="predictive", until=None):
        self.multiWalk([k], t)

    def multiWalk(self, keys, t, applyHaste=True, method="predictive"):
        for k in keys:
            self._r.down(k)
        try:
            self._r.advance(t*28/self._r.movespeed, 28*t)
        finally:
            for k in keys:
                self._r.up(k)

    def predictiveTimeWait(self, duration, until=None):
        self._r.advance(duration*28/self._r.movespeed, 28*duration)
        return True

    def timeWait(self, duration):
        self._r.advance(duration*28/self._r.movespeed, 28*duration)

    def press(self, key, delay=0.02):
        if key == ",":
            self._r.yaw += TURN_DEGREES
        elif key == ".":
            self._r.yaw -= TURN_DEGREES
        self._r.down(key)
        try:
            self._r.hold(delay)
        finally:
            self._r.up(key)

    def slowPress(self, k):
        self.press(k, 0.08)

    def tileWalk(self, key, tiles, applyHaste=True):
        if applyHaste:
            self._r.down(key)
            try:
                self._r.tiles(tiles)
            finally:
                self._r.up(key)
        else:
            self.press(key, (tiles/8.3)*28/self._r.movespeed)

    def multiTileWalk(self, keys, tiles, applyHaste=True):
        keys = list(keys)
        if tiles <= 0 or not keys:
            return False
        for k in keys:
            self._r.down(k)
        try:
            if applyHaste:
                self._r.tiles(tiles)
            else:
                self._r.hold((tiles/8.3)*28/self._r.movespeed)
        finally:
            for k in reversed(keys):
                self._r.up(k)
        return True

    def getMoveSpeed(self):
        return self._r.movespeed

    def currentSpeed(self):
        return self._r.movespeed

    def releaseMovement(self=None):
        self._r.held[:] = [k for k in self._r.held if k not in ("w", "a", "s", "d", "space")]

    def write(self, text, interval=0.1):
        pass

    def pagPress(self, k):
        pass


class PreviewMacro:
    """Stands in for the gather's self. Anything past the keyboard and settings needs the real macro."""

    def __init__(self, keyboard, setdat):
        self.keyboard = keyboard
        self.setdat = setdat
        self.needed = []

    def checkPauseAndWait(self, *args, **kwargs):
        return False

    def __getattr__(self, name):
        #remembered so the preview can say the pattern needs the macro, even when the pattern catches the error
        if not name.startswith("_"):
            self.needed.append("self." + name)
        raise AttributeError(name)


def runPattern(path, fieldSetting, field, setdat):
    """The path one loop of the pattern walks, starting at (0, 0). Returns (points, seconds) or raises."""
    with open(path, encoding="utf-8") as patternFile:
        code = compile(patternFile.read(), path, "exec")
    try:
        movespeed = float(setdat.get("movespeed", 28) or 28)
    except (TypeError, ValueError):
        movespeed = 28.0
    recorder = Recorder(max(1.0, movespeed))

    def sleep(seconds=0, *args, **kwargs):
        recorder.hold(float(seconds))
        return False

    clock = lambda: recorder.t  # noqa: E731
    fakeTime = types.SimpleNamespace(sleep=sleep, time=clock, monotonic=clock, perf_counter=clock)

    def safeImport(name, *args, **kwargs):
        if name == "time":
            return fakeTime
        if name in SAFE_MODULES:
            return SAFE_MODULES[name]
        raise NeedsMacro(name)

    def blocked(name):
        def call(*args, **kwargs):
            raise NeedsMacro(name)
        return call

    safeBuiltins = dict(vars(builtins))
    safeBuiltins.update(__import__=safeImport, open=blocked("open"), exec=blocked("exec"), eval=blocked("eval"),
                        input=blocked("input"), breakpoint=blocked("breakpoint"))
    macro = PreviewMacro(RecordingKeyboard(recorder), setdat)
    namespace = {"__builtins__": safeBuiltins, "__name__": "pattern", "math": math, "random": random,
                 "self": macro, "sleep": sleep, "time": fakeTime,
                 "fieldSetting": fieldSetting, "field": field}
    namespace.update(field_pattern_variables(fieldSetting))

    deadline = realTime.monotonic() + MAX_SECONDS

    def trace(frame, event, arg):
        if realTime.monotonic() > deadline:
            raise RuntimeError("it took too long to run, so it may loop forever")
        return trace

    previousTrace = sys.gettrace()
    sys.settrace(trace)
    try:
        exec(code, namespace)
    except NeedsMacro:
        raise
    except Exception:
        if macro.needed:
            raise NeedsMacro(macro.needed[0])
        raise
    finally:
        sys.settrace(previousTrace)
    if macro.needed:
        raise NeedsMacro(macro.needed[0])
    return recorder.path, recorder.t


def buildPreview(field, fieldSetting, setdat, patternsDir):
    """Everything the preview draws for one gather-list entry."""
    from modules.macro.game_data import fieldFaceNorthKeys, startLocationDimensions

    field = str(field).replace("_", " ").lower()
    fieldSetting = fieldSetting if isinstance(fieldSetting, dict) else {}
    setdat = setdat if isinstance(setdat, dict) else {}
    dims = startLocationDimensions.get(field)
    result = {"field": field, "map": None, "half": None, "start": [0, 0], "sprinklers": [], "path": [], "seconds": 0,
              "pattern": str(fieldSetting.get("shape", "")), "note": "", "studsPerFlower": STUDS_PER_FLOWER,
              #the gather walks back to the sprinkler after every loop
              "driftCompensation": bool(fieldSetting.get("field_drift_compensation", False))}
    fieldMap = landingFieldMap(field, fieldFaceNorthKeys.get(field))
    if not dims or not dims[0] or not fieldMap:
        result["note"] = "This field has no map to preview."
        return result
    result["map"] = fieldMap
    result["half"] = [dims[1]*STUDS_PER_MS, dims[0]*STUDS_PER_MS]

    try:
        result["movespeed"] = round(float(setdat.get("movespeed", 28) or 28), 1)
    except (TypeError, ValueError):
        result["movespeed"] = 28
    try:
        distance = float(fieldSetting.get("distance", 1) or 0)
    except (TypeError, ValueError):
        distance = 0.0
    up, right = startLocationMs(dims, str(fieldSetting.get("start_location", "center")).lower(), distance)
    offset = sprinklerOffsetTiles(fieldSetting)
    startTiles = (right*STUDS_PER_MS/STUDS_PER_TILE + offset[0], up*STUDS_PER_MS/STUDS_PER_TILE + offset[1])
    result["start"] = [startTiles[0]*STUDS_PER_TILE, startTiles[1]*STUDS_PER_TILE]

    sprinklerType = str(setdat.get("sprinkler_type", "")).strip().lower()
    count = sprinklerCount.get(sprinklerType, 1)
    spots = [startTiles]
    sprinklerMode = {"count": 1, "spacing": 0.0}
    if count > 1 and setdat.get("spread_sprinklers", True):
        try:
            spacing = max(0.0, float(setdat.get("sprinkler_spacing", 0) or 0))
        except (TypeError, ValueError):
            spacing = 0.0
        sprinklerMode = {"count": count, "spacing": spacing}
        if spacing > 0:
            spots = sprinklerSpots(count, dims, startTiles, spacing)
        else:
            base = (startTiles[0] - offset[0], startTiles[1] - offset[1])
            spots = [(x + offset[0], y + offset[1]) for x, y in sprinklerSpots(count, dims, base, 0)]
    result["sprinklerMode"] = sprinklerMode
    result["sprinklers"] = [[x*STUDS_PER_TILE, y*STUDS_PER_TILE] for x, y in spots]

    pattern = result["pattern"]
    if pattern in AI_PATTERNS:
        result["note"] = "AI patterns choose where to go while gathering, so there is no fixed path to show."
        return result
    if not setdat.get("show_disabled_patterns", False) and not pattern_supports_field(pattern, field):
        result["note"] = f"{pattern} doesn't run in this field, so the gather uses {FALLBACK_PATTERN}."
        pattern = FALLBACK_PATTERN
    name = os.path.basename(pattern)
    path = os.path.join(patternsDir, name + ".py")
    if not name or name != pattern or not os.path.isfile(path):
        result["note"] = f"The pattern file {pattern}.py was not found."
        return result
    try:
        points, seconds = runPattern(path, fieldSetting, field, setdat)
    except NeedsMacro as error:
        result["note"] = f"This pattern reads the game while it runs ({error}), so its path can only be seen in a real gather."
        return result
    except Exception as error:
        result["note"] = f"The pattern could not be previewed: {error}"
        return result
    result["path"] = [[round(x, 2), round(y, 2)] for x, y in points]
    result["seconds"] = round(seconds, 1)
    return result
