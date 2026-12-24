"""The Gather tab's field preview: where a gather starts, where its sprinklers go and the path its pattern walks.

Distances are in studs from the field center, x right and y up, as the camera faces when the player lands. The path is
relative to the start, before the camera turn and the walls, which the map applies so it can follow a drag."""

import builtins
import functools
import json
import math
import os
import random
import subprocess
import sys
import types

MAX_SECONDS = 5
MAX_MOVES = 20000

#(width, height, the hives' side, {side: studs from the field's edge to the wall, negative inside the field}, (white, red, blue) flowers)
FIELD_MAPS = {
    "sunflower": (132, 80, "left", {"right": 41, "top": 3.5}, (0.7, 0.15, 0.15)),
    "dandelion": (72, 144, "right", {"right": 0.5, "top": 21}, (0.85, 0.05, 0.1)),
    "mushroom": (128, 92, "bottom", {"top": 0, "left": 4, "right": 3}, (0.3, 0.7, 0)),
    "blue flower": (68, 172, "right", {"left": 0, "right": 0, "top": 24}, (0.3, 0, 0.7)),
    "clover": (104, 116, "top", {"top": 4, "left": 47.5}, (0.34, 0.33, 0.33)),
    "strawberry": (104, 88, "left", {"right": 0, "top": 0}, (0.25, 0.75, 0)),
    "spider": (112, 104, "bottom", {"top": -4}, (1, 0, 0)),
    "bamboo": (72, 156, "right", {"left": 0, "top": 4}, (0.25, 0, 0.75)),
    "pineapple": (132, 92, "bottom", {"top": 0, "left": 0}, (0.9, 0.05, 0.05)),
    "stump": (108, 100, "right", {}, (0.18, 0.07, 0.75)),
    "cactus": (132, 72, "top", {"left": 3}, (0.06, 0.47, 0.47)),
    "pumpkin": (132, 68, "bottom", {"top": 0, "right": 3}, (0.6, 0.2, 0.2)),
    "pine tree": (92, 124, "bottom", {"top": 3, "left": 0}, (0.15, 0, 0.85)),
    "rose": (80, 124, "left", {"right": 3, "bottom": 0}, (0.15, 0.85, 0)),
    "mountain top": (96, 112, "top", {"bottom": 21}, (0, 0.5, 0.5)),
    "pepper": (108, 84, "left", {"right": 19, "left": 22.3, "top": 12}, (0.15, 0.85, 0)),
    "coconut": (120, 84, "top", {"top": 5, "right": 0, "left": 0}, (0.9, 0.1, 0)),
}

#rocks and other solid things the player can't walk through, as (west, south, east, north)
FIELD_SOLIDS = {
    #the rock past the upper left corner, which corner patterns push against
    "sunflower": [(-90, 24, -66, 49)],
}


class RecordingKeyboard:
    """The macro's keyboard, but it records where the moves would take the player instead of pressing keys."""

    def __init__(self, movespeed):
        self.movespeed = movespeed
        self.yaw = 0
        self.seconds = 0.0
        self.held = set()
        self.path = [(0.0, 0.0)]

    def _move(self, studs, keys=()):
        """Hold these keys as well as the ones already down for this many studs, then let go of them."""
        self.held.update(keys)
        if studs > 0:
            self.seconds += studs/self.movespeed
            right = ("d" in self.held) - ("a" in self.held)
            up = ("w" in self.held) - ("s" in self.held)
            if right or up:
                if len(self.path) > MAX_MOVES:
                    raise RuntimeError(f"it makes more than {MAX_MOVES} moves, so it may loop forever")
                angle = math.atan2(up, right) + math.radians(self.yaw)
                x, y = self.path[-1]
                self.path.append((x + math.cos(angle)*studs, y + math.sin(angle)*studs))
        self.held.difference_update(keys)
        return True

    def keyDown(self, k, pause=True):
        self.held.add(k)

    def keyUp(self, k, pause=True):
        self.held.discard(k)

    def hold(self, seconds):
        self._move(seconds*self.movespeed)

    def timeWait(self, duration, until=None):
        return self._move(28*duration)

    predictiveTimeWait = timeWait

    def tileWait(self, n, hasteCap=0, until=None):
        return self._move(4*n - 1/8)

    def walk(self, k, t, applyHaste=True, method="predictive", until=None):
        self._move(28*t, [k])

    def multiWalk(self, keys, t, applyHaste=True, method="predictive"):
        self._move(28*t, keys)

    def press(self, key, delay=0.02):
        self.yaw += {",": 45, ".": -45}.get(key, 0)
        self._move(delay*self.movespeed, [key])

    def slowPress(self, k):
        self.press(k, 0.08)

    def multiTileWalk(self, keys, tiles, applyHaste=True):
        return self._move(4*tiles - 1/8 if applyHaste else 28*tiles/8.3, keys)

    def tileWalk(self, key, tiles, applyHaste=True):
        self.multiTileWalk([key], tiles, applyHaste)

    def getMoveSpeed(self):
        return self.movespeed

    currentSpeed = getMoveSpeed

    def releaseMovement(self):
        self.held.difference_update(("w", "a", "s", "d", "space"))

    def write(self, *args, **kwargs):
        pass

    pagPress = write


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


def _runPattern(path, movespeed, setdat, variables):
    """Run the pattern file for real, except that it can't press keys, see the screen, open files or wait."""
    keyboard = RecordingKeyboard(movespeed)
    macro = PreviewMacro(keyboard, setdat)

    def sleep(seconds=0, *args, **kwargs):
        keyboard.hold(float(seconds))
        return False

    def needs(name, *args, **kwargs):
        macro.needed.append(name)
        raise ImportError(name)

    def clock():
        return keyboard.seconds

    fakeTime = types.SimpleNamespace(sleep=sleep, time=clock, monotonic=clock, perf_counter=clock)
    modules = {"math": math, "random": random, "time": fakeTime}
    safeBuiltins = {**vars(builtins), "print": lambda *args, **kwargs: None,
                    "__import__": lambda name, *args, **kwargs: modules[name] if name in modules else needs(name)}
    safeBuiltins.update((name, functools.partial(needs, name)) for name in ("open", "exec", "eval", "input", "breakpoint"))
    error = ""
    try:
        with open(path, encoding="utf-8") as patternFile:
            code = compile(patternFile.read(), path, "exec")
        exec(code, {"__builtins__": safeBuiltins, "__name__": "pattern", "self": macro, "sleep": sleep, **modules, **variables})
    except BaseException as failure:
        error = str(failure) or type(failure).__name__
    return {"needs": macro.needed, "error": error, "path": keyboard.path, "seconds": keyboard.seconds}


def runPattern(*request):
    """_runPattern in its own process, so a pattern that never ends can be stopped."""
    worker = "import json, sys; from modules.gather_preview import _runPattern; print(json.dumps(_runPattern(*json.load(sys.stdin))))"
    try:
        process = subprocess.run([sys.executable, "-c", worker], input=json.dumps(request, default=str), timeout=MAX_SECONDS,
                                 stdout=subprocess.PIPE, text=True, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    except subprocess.TimeoutExpired:
        return {"needs": [], "error": "it took too long to run, so it may loop forever"}
    return json.loads(process.stdout)


def buildPreview(field, fieldSetting, setdat, patternsDir):
    """Everything the preview draws for one gather-list entry."""
    #imported here so the pattern's process doesn't load the macro
    from modules.gather_session import AI_PATTERNS, FALLBACK_PATTERN, field_pattern_variables, pattern_supports_field
    from modules.macro.game_data import startLocationDimensions
    from modules.macro.gather import STUDS_PER_FLOWER, STUDS_PER_MS, STUDS_PER_TILE, sprinklerCount, sprinklerSpots
    from modules.misc.settingsManager import normalizeFieldSettings

    if field not in FIELD_MAPS:
        return {"map": None, "note": "This field has no map to preview."}
    fieldSetting = normalizeFieldSettings(field, fieldSetting)
    movespeed = max(1.0, float(setdat.get("movespeed") or 28))

    #the same tiles as the gather: walk to the start location, then to the sprinkler offset
    dims = startLocationDimensions[field]
    up, right = [ms*fieldSetting["distance"]/10*STUDS_PER_MS/STUDS_PER_TILE for ms in dims]
    location = fieldSetting["start_location"]
    base = (right*(("right" in location) - ("left" in location)),
            up*(("upper" in location or "top" in location) - ("lower" in location or "bottom" in location)))
    offset = [float(fieldSetting.get(key) or 0)*STUDS_PER_FLOWER/STUDS_PER_TILE for key in ("sprinkler_offset_x", "sprinkler_offset_y")]
    start = (base[0] + offset[0], base[1] + offset[1])
    count = sprinklerCount.get(str(setdat.get("sprinkler_type", "")).strip().lower(), 1)
    spacing = float(setdat.get("sprinkler_spacing") or 0)
    if count == 1 or not setdat.get("spread_sprinklers", True):
        spots = [start]
    elif spacing > 0:
        spots = sprinklerSpots(count, dims, start, spacing)
    else:
        spots = [(x + offset[0], y + offset[1]) for x, y in sprinklerSpots(count, dims, base)]

    result = {
        "field": field,
        "map": {**dict(zip(("width", "height", "hives", "walls", "flowers"), FIELD_MAPS[field])), "solids": FIELD_SOLIDS.get(field, [])},
        "start": [tiles*STUDS_PER_TILE for tiles in start],
        "sprinklers": [[x*STUDS_PER_TILE, y*STUDS_PER_TILE] for x, y in spots],
        "studsPerFlower": STUDS_PER_FLOWER,
        "movespeed": round(movespeed, 1),
        #the gather walks back to the sprinkler after every loop
        "driftCompensation": bool(fieldSetting.get("field_drift_compensation")),
        "path": [], "seconds": 0, "note": "",
    }
    pattern = fieldSetting["shape"]
    if pattern in AI_PATTERNS:
        return {**result, "note": "AI patterns choose where to go while gathering, so there is no fixed path to show."}
    path = os.path.join(patternsDir, pattern + ".py")
    problem = ""
    if not setdat.get("show_disabled_patterns") and not pattern_supports_field(pattern, field):
        problem = f"{pattern} doesn't run in this field"
    elif not os.path.isfile(path):
        problem = f"The pattern file {pattern}.py was not found"
    if problem:
        #the gather falls back to the shipped pattern, not the user's copy of it
        result["note"] = f"{problem}, so the gather uses {FALLBACK_PATTERN}."
        path = os.path.join(os.path.dirname(patternsDir), "defaults", "patterns", FALLBACK_PATTERN + ".py")
    run = runPattern(path, movespeed, setdat, {"field": field, "fieldSetting": fieldSetting, **field_pattern_variables(fieldSetting)})
    if run["needs"]:
        result["note"] = f"This pattern reads the game while it runs ({run['needs'][0]}), so its path can only be seen in a real gather."
    elif run["error"]:
        result["note"] = f"The pattern could not be previewed: {run['error']}"
    else:
        result["path"] = [[round(x, 2), round(y, 2)] for x, y in run["path"]]
        result["seconds"] = round(run["seconds"], 1)
    return result
