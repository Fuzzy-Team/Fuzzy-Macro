"""The Gather tab's field preview: where a gather starts, where its sprinklers go and the path its pattern walks.

Distances are in studs from the field center, x right and y up, as the camera faces when the player lands in the
field. The path is relative to the gather start, before the camera turn setting and the field's walls, which the map
applies so it can follow a drag. The pattern file runs for real with a keyboard that records moves instead of pressing keys. It follows the
macro's keyboard code: walk(k, t) covers 28·t studs, tileWait(n) covers 4·n − ⅛ studs, held keys add up and the
camera turn keys rotate the keys' directions by 45°.
"""

import ast
import builtins
import contextlib
import io
import json
import math
import os
import queue
import random
import re
import string
import subprocess
import sys
import threading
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
from modules.controls.sleep import InterruptRequested
from modules.gather_session import (
    AI_PATTERNS,
    FALLBACK_PATTERN,
    coercePatternBool,
    coercePatternInt,
    field_pattern_variables,
    pattern_supports_field,
)

DIRECTIONS = {"w": (0, 1), "s": (0, -1), "a": (-1, 0), "d": (1, 0)}
TURN_DEGREES = 45
MAX_MOVES = 20000
MAX_SECONDS = 2
SRC_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _publicModule(module):
    # A plain namespace keeps module internals and its __builtins__ out of reach.
    return types.SimpleNamespace(**{name: getattr(module, name) for name in dir(module) if not name.startswith("_")})


SAFE_MODULES = {"math": _publicModule(math), "random": _publicModule(random)}
# Only the builtins patterns use. Anything that can reach Python internals is left out.
SAFE_BUILTIN_NAMES = (
    "abs", "all", "any", "ascii", "bin", "bool", "bytearray", "bytes", "callable", "chr", "complex", "dict",
    "divmod", "enumerate", "filter", "float", "format", "frozenset", "hasattr", "hash", "hex", "int", "isinstance",
    "issubclass", "iter", "len", "list", "map", "max", "min", "next", "oct", "ord", "pow", "print", "range",
    "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum", "super", "tuple", "type", "zip",
    "classmethod", "dir", "id", "memoryview", "object", "property", "staticmethod",
) + tuple(sorted(name for name, value in vars(builtins).items()
                 if isinstance(value, type) and issubclass(value, BaseException)))
# Attribute access to private names and these calls are how a pattern could reach module internals.
BLOCKED_NAMES = frozenset(("getattr", "setattr", "delattr", "vars", "locals", "compile"))
# Frames, code and traceback objects lead to the worker's real globals and builtins.
FRAME_ATTRIBUTE_PREFIXES = ("f_", "gi_", "cr_", "ag_", "co_", "tb_")


class NeedsMacro(Exception):
    """The pattern uses something only the running macro has, such as the screen."""


class PreviewTimeout(BaseException):
    """Raised inside the pattern at its deadline; BaseException so a broad except Exception cannot swallow it."""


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


def _validateFormatString(text):
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError:
        return
    for _, fieldName, spec, _ in parsed:
        # A field picks ".name" or a "[__dunder__]" key; a quoted "_key" is one of the pattern's own dict keys.
        if fieldName and (re.search(r"\.['\"]?_", fieldName) or re.search(r"\[['\"]?__", fieldName)):
            raise ValueError("it reads a private attribute, which patterns are not allowed to do")
        if spec and "{" in spec:
            _validateFormatString(spec)


def _readsPrivateAttribute(node):
    name = node.attr
    if name.startswith(FRAME_ATTRIBUTE_PREFIXES):
        return True
    if not name.startswith("__"):
        return False  # a single underscore is a pattern's own helper state; nothing it can reach hides more
    if name in ("__class__", "__name__"):
        return False  # the same class type() already gives, and its name
    call = node.value
    return not (name == "__init__" and isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                and call.func.id == "super")


def _validatePattern(source, path):
    tree = ast.parse(source, path)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and _readsPrivateAttribute(node):
            raise ValueError("it reads a private attribute, which patterns are not allowed to do")
        if (isinstance(node, ast.Attribute) and node.attr in ("format", "format_map") and id(node) not in called):
            # Kept for later, so the literal check below never sees it.
            raise ValueError("it formats a string that is not a literal, which patterns are not allowed to use")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("format", "format_map"):
            if not (isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str)):
                raise ValueError("it formats a string that is not a literal, which patterns are not allowed to use")
            _validateFormatString(node.func.value.value)
        if isinstance(node, ast.Name):
            if node.id in BLOCKED_NAMES or (node.id.startswith("__") and node.id not in ("__name__", "__debug__", "__slots__")):
                raise ValueError(f"it uses {node.id}, which patterns are not allowed to use")


def _runPattern(path, fieldSetting, field, setdat):
    """The path one loop of the pattern walks, starting at (0, 0). Returns (points, seconds) or raises."""
    with open(path, encoding="utf-8") as patternFile:
        source = patternFile.read()
    _validatePattern(source, path)
    code = compile(source, path, "exec")
    try:
        movespeed = float(setdat.get("movespeed", 28) or 28)
    except (TypeError, ValueError):
        movespeed = 28.0
    recorder = Recorder(max(1.0, movespeed))
    macro = PreviewMacro(RecordingKeyboard(recorder), setdat)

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
        # Remember it even if the pattern catches the error, so a fallback branch can't fake a path.
        macro.needed.append(name)
        raise NeedsMacro(name)

    def blocked(name):
        def call(*args, **kwargs):
            macro.needed.append(name)
            raise NeedsMacro(name)
        return call

    safeBuiltins = {name: getattr(builtins, name) for name in SAFE_BUILTIN_NAMES if hasattr(builtins, name)}
    safeBuiltins["__build_class__"] = builtins.__build_class__
    for name in ("open", "exec", "eval", "input", "breakpoint"):
        safeBuiltins[name] = blocked(name)
    safeBuiltins["__import__"] = safeImport
    namespace = {"__builtins__": safeBuiltins, "__name__": "pattern", "math": SAFE_MODULES["math"],
                 "random": SAFE_MODULES["random"], "self": macro, "sleep": sleep, "time": fakeTime,
                 "fieldSetting": fieldSetting, "field": field}
    namespace.update(field_pattern_variables(fieldSetting))

    def safeGlobals():
        return {key: value for key, value in namespace.items() if not str(key).startswith("_")}

    safeBuiltins["globals"] = safeGlobals
    deadline = realTime.monotonic() + MAX_SECONDS
    timedOut = False

    def trace(frame, event, arg):
        nonlocal timedOut
        if realTime.monotonic() > deadline:
            timedOut = True
            raise PreviewTimeout()
        return trace

    previousTrace = sys.gettrace()
    sys.settrace(trace)
    try:
        # Keep pattern print() output out of the worker's JSON response on stdout.
        with contextlib.redirect_stdout(io.StringIO()):
            exec(code, namespace)
    except NeedsMacro:
        raise
    except PreviewTimeout:
        raise
    except Exception:
        if timedOut:
            raise PreviewTimeout()
        if macro.needed:
            raise NeedsMacro(macro.needed[0])
        raise
    finally:
        sys.settrace(previousTrace)
    if timedOut:
        raise PreviewTimeout()
    if macro.needed:
        raise NeedsMacro(macro.needed[0])
    return recorder.path, recorder.t


def _runPatternWorker():
    sys.stdout.write("READY\n")
    sys.stdout.flush()
    response = {}
    try:
        request = json.loads(sys.stdin.read())
        points, seconds = _runPattern(request["path"], request["fieldSetting"], request["field"], request["setdat"])
        response = {"path": [[float(x), float(y)] for x, y in points], "seconds": float(seconds)}
    except PreviewTimeout:
        response = {"error": "it took too long to run, so it may loop forever"}
    except NeedsMacro as error:
        response = {"needs": str(error)}
    except BaseException as error:
        if isinstance(error, InterruptRequested):
            raise
        response = {"error": str(error) or type(error).__name__}
    sys.stdout.write(json.dumps(response) + "\n")
    sys.stdout.flush()


def runPattern(path, fieldSetting, field, setdat):
    """The path one loop of the pattern walks, starting at (0, 0). Returns (points, seconds) or raises.

    The pattern runs in its own process so a C-level call that holds the interpreter cannot stall the preview."""
    request = {"path": path, "fieldSetting": fieldSetting, "field": field, "setdat": setdat}
    payload = json.dumps(request, default=str)
    worker = ("import sys; sys.path.insert(0, sys.argv[1]); "
              "from modules.gather_preview import _runPatternWorker; _runPatternWorker()")
    process = subprocess.Popen(
        [sys.executable, "-c", worker, SRC_ROOT],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    lines = queue.Queue()

    def readLines():
        for line in iter(process.stdout.readline, ""):
            lines.put(line)
        lines.put(None)

    threading.Thread(target=readLines, daemon=True).start()
    try:
        process.stdin.write(payload)
        process.stdin.close()
        try:
            ready = lines.get(timeout=10)
        except queue.Empty:
            raise RuntimeError("the preview runner did not start")
        if ready is None:
            process.wait(timeout=2)
            error = process.stderr.read().strip().splitlines()
            raise RuntimeError(error[-1] if error else "the preview runner did not start")
        if ready.strip() != "READY":
            process.wait(timeout=2)
            error = process.stderr.read().strip().splitlines()
            raise RuntimeError(error[-1] if error else "the preview runner did not start")
        try:
            line = lines.get(timeout=MAX_SECONDS + 0.2)
        except queue.Empty:
            raise RuntimeError("it took too long to run, so it may loop forever")
        if line is None:
            process.wait(timeout=2)
            error = process.stderr.read().strip().splitlines()
            raise RuntimeError(error[-1] if error else "the preview runner stopped")
        response = json.loads(line)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=2)
        for stream in (process.stdin, process.stdout, process.stderr):
            try:
                stream.close()
            except OSError:
                pass
    if "needs" in response:
        raise NeedsMacro(response["needs"])
    if "error" in response:
        raise RuntimeError(response["error"])
    return [(x, y) for x, y in response["path"]], response["seconds"]


def buildPreview(field, fieldSetting, setdat, patternsDir, defaultsPatternsDir=None):
    """Everything the preview draws for one gather-list entry."""
    from modules.macro.game_data import fieldFaceNorthKeys, startLocationDimensions

    field = str(field).replace("_", " ").lower()
    fieldSetting = dict(fieldSetting) if isinstance(fieldSetting, dict) else {}
    setdat = setdat if isinstance(setdat, dict) else {}
    # The Gather tab sends dropdown and text values as strings, the same as when they are saved.
    fieldSetting["width"] = coercePatternInt(fieldSetting.get("width", 1), 1)
    fieldSetting["alignment"] = coercePatternInt(fieldSetting.get("alignment", 0), 0)
    fieldSetting["repetitions"] = coercePatternInt(fieldSetting.get("repetitions", 1), 1)
    fieldSetting["turn_times"] = coercePatternInt(fieldSetting.get("turn_times", 1), 1)
    for key, default in (("distance", 1.0), ("sprinkler_offset_x", 0.0), ("sprinkler_offset_y", 0.0)):
        try:
            fieldSetting[key] = float(fieldSetting.get(key, default) or 0)
        except (TypeError, ValueError, OverflowError):
            fieldSetting[key] = 0.0 if key != "distance" else 1.0
    for key in ("invert_lr", "invert_fb", "field_drift_compensation"):
        fieldSetting[key] = coercePatternBool(fieldSetting.get(key, False))
    fieldSetting["size"] = str(fieldSetting.get("size", "m") or "m").strip().lower()
    fieldSetting["start_location"] = str(fieldSetting.get("start_location", "center") or "center").strip().lower()
    dims = startLocationDimensions.get(field)
    result = {"field": field, "map": None, "half": None, "start": [0, 0], "sprinklers": [], "path": [], "seconds": 0,
              "pattern": str(fieldSetting.get("shape", "")), "note": "", "studsPerFlower": STUDS_PER_FLOWER,
              #the gather walks back to the sprinkler after every loop
              "driftCompensation": fieldSetting["field_drift_compensation"]}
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
    distance = fieldSetting["distance"]
    up, right = startLocationMs(dims, fieldSetting["start_location"], distance)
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
    if defaultsPatternsDir is None:
        defaultsPatternsDir = os.path.join(os.path.dirname(os.path.normpath(patternsDir)), "defaults", "patterns")
    fallbackActive = False
    if not setdat.get("show_disabled_patterns", False) and not pattern_supports_field(pattern, field):
        result["note"] = f"{pattern} doesn't run in this field, so the gather uses {FALLBACK_PATTERN}."
        pattern = FALLBACK_PATTERN
        fallbackActive = True
    name = os.path.basename(pattern)
    path = os.path.join(patternsDir, name + ".py")
    if not name or name != pattern or not os.path.isfile(path):
        if pattern != FALLBACK_PATTERN:
            result["note"] = f"The pattern file {pattern}.py was not found, so the gather uses {FALLBACK_PATTERN}."
            pattern = FALLBACK_PATTERN
            name = pattern
            fallbackActive = True
            path = os.path.join(defaultsPatternsDir, name + ".py")
            if not os.path.isfile(path):
                path = os.path.join(patternsDir, name + ".py")
        elif not os.path.isfile(path):
            defaultPath = os.path.join(defaultsPatternsDir, name + ".py")
            if os.path.isfile(defaultPath):
                path = defaultPath
        if not os.path.isfile(path):
            result["note"] = f"The pattern file {name}.py was not found."
            return result
    elif fallbackActive:
        # A disabled pattern's fallback is the shipped e_lol, not a possibly edited user copy.
        fallbackPath = os.path.join(defaultsPatternsDir, name + ".py")
        if os.path.isfile(fallbackPath):
            path = fallbackPath
    result["pattern"] = pattern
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
