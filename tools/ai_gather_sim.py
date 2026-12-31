"""Run the Fuzzy AI Gather pattern in a pretend field, without the game, and score it.

The shipped pattern file and the shared AI gather code run unchanged. Only the outside world is replaced: the clock,
the keys, the screen and what the detection models return. Nothing is pressed, captured or downloaded.

    python tools/ai_gather_sim.py
    python tools/ai_gather_sim.py --versus idle_return_interval=4 --seeds 10

--set changes a pattern_* variable (leave out the "pattern_" part). --versus starts a second rule set from the first,
changes it, runs both on the same seeds and prints the difference. Both can be repeated.

Score: each collected token adds its value. With N tokens in the field's default preferred list, the token at place i
(0 is first) is worth N + 1 - i, any other token is worth 1, and a token on the default ignore list is worth 0.
--set and --versus do not change these values, so both rule sets are scored the same way.

The pretend world is simpler than the game. The numbers under "Assumed" at the top of this file are not measured.
"""
import argparse
import ast
import bisect
import contextlib
import heapq
import itertools
import json
import math
import multiprocessing
import os
import random
import re
import statistics
import sys
import tempfile
import threading
import time
import types
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PATTERN = "fuzzy_ai_gather"

# From the repo.
STUDS_PER_TILE = 4  # gather.py
FIELD_TILES_PER_MS = 18 / 4000  # half a field in tiles per unit of startLocationDimensions (gather.py, sprinklerSpots)
MOVESPEED = 29  # the default movespeed setting
SCREEN_WIDTH, SCREEN_HEIGHT = 1364, 732  # the viewport AI Gather's crop is defined on (ai_gather_common)
# The frame delay and the screen-to-tile mapping come from ai_gather_common (FRAME_POSE_LAG_S, compute_homography).

# Assumed.
# keyboard.tileWait lets go this early. That the player slides on exactly this far afterwards is the assumption.
WALK_HEAD_START_STUDS = 1 / 8
COLLECT_RADIUS = 0.75  # tiles between player and token to pick it up
SPAWN_PER_SECOND = 1.0  # tokens appearing in the field
TOKEN_LIFETIME = (8.0, 16.0)  # seconds a token stays, chosen evenly between these
TOKEN_MIX = {  # how often each token appears, relative to the others
    "Honey Token": 6, "Blueberry": 4, "Sunflower Seed": 3, "Pineapple": 3, "Strawberry": 2, "Treat": 2,
    "Haste": 3, "Focus": 2, "Blue Boost": 2, "White Boost": 2, "Red Boost": 1, "Token Link": 1, "Melody": 0.5,
    "Pollen Mark Token": 0.5, "Honey Mark Token": 0.5,
}
TOKEN_BOX_PIXELS = 40  # size of a token's detection box on screen
SPRINKLER_BOX_PIXELS = 70
CONFIDENCE = 0.9  # what the pretend models report for everything they see
CYCLE_SECONDS = 0.02  # time the gather loop spends between pattern cycles
STAR_RADIUS = 0.95  # tiles from the middle of its green disk that a falling star is caught
STAR_FALL_SECONDS = 2.8  # from the disk showing to the star landing
PLAYER_PIXELS = (100, 80)  # how much of the screen the character hides
EDGE_MARGIN = 0.1  # tiles from the field's edge that count as being at it


class SimulationError(Exception):
    pass


# --- the world ---


class Token:
    def __init__(self, name, x, y, born, expires):
        self.name, self.x, self.y, self.born, self.expires = name, x, y, born, expires


class Star:
    """A Star Shower star. Its disk shows from born until it lands."""

    def __init__(self, x, y, born):
        self.x, self.y, self.born, self.lands = x, y, born, born + STAR_FALL_SECONDS


def spawn_tokens(seed, seconds, half_right, half_up, mix, rate, lifetime):
    """Every token of a run, decided before it starts so that two rule sets meet the same ones."""
    rng = random.Random(f"tokens {seed}")
    names, weights = list(mix), list(mix.values())
    tokens, born = [], 0.0
    while rate > 0:
        born += rng.expovariate(rate)
        if born >= seconds:
            break
        tokens.append(Token(
            rng.choices(names, weights)[0], rng.uniform(-half_right, half_right), rng.uniform(-half_up, half_up),
            born, born + rng.uniform(*lifetime)))
    return tokens


class World:
    """The field, the player and the tokens. x is right and y is forward, in tiles from the sprinkler."""

    def __init__(self, half_right, half_up, tokens, movespeed, radius=COLLECT_RADIUS):
        self.half_right, self.half_up = half_right, half_up
        self.speed = movespeed / STUDS_PER_TILE
        self.radius = radius
        self.waiting = sorted(tokens, key=lambda token: token.born)
        self.spawned = []
        self.alive = []
        self.collected = []
        self.now = self.x = self.y = 0.0
        self.held = set()
        self.heading = (0.0, 0.0)
        self.path = [(0.0, 0.0, 0.0)]  # (time, x, y)
        self.walked = self.still = self.at_edge = self.sprinkler_distance = self.max_sprinkler_distance = 0.0
        # The pattern may finish its last walk after this. The player still moves then, but nothing counts any more.
        self.deadline = math.inf

    def _counting(self):
        return self.now < self.deadline - 1e-9

    def press(self, key):
        self.held.add(key)

    def release(self, key):
        if key not in self.held:
            return
        self.held.discard(key)
        if not self.held:
            slide = WALK_HEAD_START_STUDS / STUDS_PER_TILE
            self._move(self.heading[0] * slide, self.heading[1] * slide, self._counting())
            self.heading = (0.0, 0.0)

    def _direction(self):
        x = ("d" in self.held) - ("a" in self.held)
        y = ("w" in self.held) - ("s" in self.held)
        length = math.hypot(x, y)
        return (x / length, y / length) if length else (0.0, 0.0)

    def advance(self, until):
        while self.now < until - 1e-12:
            counting = self._counting()
            step = min(until - self.now, 0.05)
            if counting:
                step = min(step, self.deadline - self.now)
            dx, dy = self._direction()
            if dx or dy:
                self.heading = (dx, dy)
            elif counting:
                self.still += step
            self.now += step
            while counting and self.waiting and self.waiting[0].born <= self.now:
                token = self.waiting.pop(0)
                self.spawned.append(token)
                self.alive.append(token)
            self.alive = [token for token in self.alive if token.expires > self.now]
            self._move(dx * self.speed * step, dy * self.speed * step, counting)
            self.path.append((self.now, self.x, self.y))
            if not counting:
                continue
            distance = math.hypot(self.x, self.y)
            self.sprinkler_distance += distance * step
            self.max_sprinkler_distance = max(self.max_sprinkler_distance, distance)
            if abs(self.x) >= self.half_right - EDGE_MARGIN or abs(self.y) >= self.half_up - EDGE_MARGIN:
                self.at_edge += step

    def _move(self, dx, dy, counting):
        """Move within the field and, while counting, pick up every token passed on the way."""
        start_x, start_y = self.x, self.y
        self.x = max(-self.half_right, min(self.half_right, start_x + dx))
        self.y = max(-self.half_up, min(self.half_up, start_y + dy))
        dx, dy = self.x - start_x, self.y - start_y
        length_squared = dx * dx + dy * dy
        if not counting:
            return
        self.walked += math.sqrt(length_squared)
        for token in self.alive[:]:
            along = 0.0
            if length_squared:
                along = max(0.0, min(1.0, ((token.x - start_x) * dx + (token.y - start_y) * dy) / length_squared))
            if math.hypot(token.x - start_x - along * dx, token.y - start_y - along * dy) <= self.radius:
                self.alive.remove(token)
                self.collected.append(token)

    def position_at(self, when):
        index = bisect.bisect_left(self.path, (when,))
        if index >= len(self.path):
            return self.x, self.y
        return self.path[index][1:]


# --- time and threads ---


class Clock:
    """Virtual time, moved only by sleep. The macro's threads are real, but one runs at a time, each until it sleeps,
    so a run is the same every time and takes no longer than its own work."""

    def __init__(self, on_advance, thread_class=threading.Thread):
        self.now = 0.0
        self._on_advance = on_advance
        self._thread_class = thread_class
        self._queue = []  # (wake time, order, baton)
        self._order = itertools.count()
        self._batons = {threading.get_ident(): _closed_lock()}

    def owns_current_thread(self):
        return threading.get_ident() in self._batons

    def next_wake(self):
        return self._queue[0][0] if self._queue else None

    def _advance(self, until):
        if until > self.now:
            self.now = until
            self._on_advance(until)

    def sleep(self, seconds):
        # Never less than a microsecond: a walk with a rounding error left to go would otherwise never finish.
        wake = self.now + (max(seconds, 1e-6) if seconds > 0 else 0.0)
        if not self._queue or self._queue[0][0] > wake:
            self._advance(wake)
            return
        baton = self._batons[threading.get_ident()]
        heapq.heappush(self._queue, (wake, next(self._order), baton))
        self._run_next()
        baton.acquire()

    def _run_next(self):
        wake, _order, baton = heapq.heappop(self._queue)
        self._advance(wake)
        baton.release()

    def start(self, target):
        """Queue target() to run on its own thread. Returns an object whose "done" turns True when it returns."""
        state = types.SimpleNamespace(done=False)
        baton = _closed_lock()

        def run():
            self._batons[threading.get_ident()] = baton
            baton.acquire()
            try:
                target()
            finally:
                state.done = True
                del self._batons[threading.get_ident()]
                self._run_next()

        heapq.heappush(self._queue, (self.now, next(self._order), baton))
        self._thread_class(target=run, daemon=True).start()
        return state


def _closed_lock():
    lock = threading.Lock()
    lock.acquire()
    return lock


def _fake_threading(clock):
    """The parts of the threading module ai_gather_common uses, waiting on the virtual clock."""

    class Thread:
        def __init__(self, target, args=(), kwargs=None, daemon=None):
            self._call = lambda: target(*args, **(kwargs or {}))
            self._state = None

        def start(self):
            self._state = clock.start(self._call)

        def is_alive(self):
            return self._state is not None and not self._state.done

        def join(self, timeout=None):
            end = math.inf if timeout is None else clock.now + timeout
            while self.is_alive() and clock.now < end:
                clock.sleep(0.01)

    class Condition:
        def __init__(self, lock=None):
            self._lock = lock or threading.Lock()

        def __enter__(self):
            return self._lock.__enter__()

        def __exit__(self, *exc):
            return self._lock.__exit__(*exc)

        def notify_all(self):
            pass

        def wait_for(self, predicate, timeout=None):
            end = math.inf if timeout is None else clock.now + timeout
            while not predicate() and clock.now < end:
                wake = clock.next_wake()
                self._lock.release()
                try:
                    clock.sleep((end if wake is None else min(end, wake)) - clock.now)
                finally:
                    self._lock.acquire()
            return predicate()

    return types.SimpleNamespace(
        Thread=Thread, Condition=Condition, Event=threading.Event, Lock=threading.Lock, RLock=threading.RLock,
        current_thread=threading.current_thread, main_thread=threading.main_thread)


class _Patches:
    """Attributes replaced for one run, put back afterwards."""

    def __init__(self):
        self._undo = []

    def set(self, target, name, value):
        self._undo.append((target, name, getattr(target, name)))
        setattr(target, name, value)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for target, name, value in reversed(self._undo):
            setattr(target, name, value)


def _patch_time(patches, clock):
    for name, start in (("time", 1_000_000.0), ("monotonic", 1000.0), ("perf_counter", 1000.0)):
        real = getattr(time, name)
        patches.set(time, name, lambda real=real, start=start: start + clock.now if clock.owns_current_thread() else real())
    real_sleep = time.sleep
    patches.set(time, "sleep", lambda seconds: clock.sleep(seconds) if clock.owns_current_thread() else real_sleep(seconds))


# --- loading the macro ---


_loaded = None


def _stub(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    sys.modules[name] = module


def _load():
    """Import the macro's modules. The ones that would load input libraries, ask for permissions or read the screen
    are replaced, for this whole process, even when something already imported the real ones."""
    global _loaded
    if _loaded:
        return _loaded

    def nothing(*args, **kwargs):
        return None

    # A macro module that is already loaded keeps using the real modules it imported, so load them all again.
    for name in [name for name in sys.modules if name == "modules" or name.startswith("modules.")]:
        del sys.modules[name]
    for name in ("pyautogui", "pydirectinput"):
        _stub(name, PAUSE=0, keyDown=nothing, keyUp=nothing, press=nothing, typewrite=nothing)
    _stub("modules.controls.mouse")
    _stub("modules.misc.appManager", useSessionEventTap=nothing, robloxWindowGone=lambda: False,
          robloxInFront=lambda: True, robloxTakesText=lambda: True,
          getWindowSize=lambda *_: (0, 0, SCREEN_WIDTH, SCREEN_HEIGHT))
    # The real one measures the screen as it loads, and nothing here takes a screenshot.
    _stub("modules.screen.screenshot", usePillow=False, mssScreenshot=nothing)
    # The pattern imports what it needs itself and takes nothing from these names.
    _stub("modules.macro.pattern_environment")

    sys.path.insert(0, str(SRC))
    before = os.getcwd()
    os.chdir(SRC)  # game_data reads ./data files as it loads
    try:
        from modules import gather_session
        from modules.controls import keyboard
        from modules.macro import game_data, gather
        from modules.misc import modelManager, settingsManager, settings_defaults
        # The models are pretend ones, so don't load Core ML, which only macOS has.
        modelManager.import_coreml = lambda: None
        from modules.misc import ai_gather_common
    finally:
        os.chdir(before)
    _loaded = types.SimpleNamespace(
        agc=ai_gather_common, defaults=settings_defaults, game_data=game_data, gather=gather,
        gather_session=gather_session, keyboard=keyboard, settings=settingsManager,
        patterns=ROOT / "settings" / "defaults" / "patterns")
    return _loaded


# --- the screen and the detection models ---


class Screen:
    """Turns the world into frames and detections. A frame carries only its number, in the pixel that ends up first
    in the image each model is given; the pretend model looks the number up to see where the player was."""

    def __init__(self, agc, labels, world, clock, seed, miss, noise, sprinkler_label, stars=()):
        self.agc, self.world, self.clock = agc, world, clock
        self.stars = stars
        self.miss, self.noise = miss, noise
        self.rng = random.Random(f"detector {seed}")
        self.sprinkler_class = next(
            (key for key, label in agc.LABELS_SPRINKLER.items() if label == sprinkler_label), 0)
        self.class_ids = {name: key for key, name in labels.items()}
        self.crop = agc.token_crop_for_capture({"width": SCREEN_WIDTH, "height": SCREEN_HEIGHT})["rect"]
        self.inverse = agc.np.linalg.inv(agc.compute_homography(SCREEN_WIDTH, SCREEN_HEIGHT))
        # which sign of w is in front of the camera
        self.front = self.inverse[2, 2]
        self.buffers = [agc.np.zeros((SCREEN_HEIGHT, SCREEN_WIDTH, 4), dtype=agc.np.uint8) for _ in range(8)]
        self.frames = {}
        self.count = 0

    def capture(self, _runtime=None):
        self.count += 1
        frame = self.buffers[self.count % len(self.buffers)]
        stamp = self.agc.np.frombuffer(self.count.to_bytes(4, "little"), dtype=self.agc.np.uint8)
        left, top = self.crop[:2]
        shown = self.clock.now - self.agc.FRAME_POSE_LAG_S
        self.frames[self.count] = self.world.position_at(shown)
        if self.stars:
            self._draw_stars(frame, shown)
        frame[:4, :4] = stamp
        frame[top:top + 4, left:left + 4] = stamp
        self.frames.pop(self.count - len(self.buffers), None)
        return frame

    def _draw_stars(self, frame, shown):
        np = self.agc.np
        frame[:] = 0
        player_x, player_y = self.frames[self.count]
        turn = np.linspace(0, 2 * np.pi, 40, endpoint=False)
        for star in self.stars:
            if not star.born <= shown < star.lands:
                continue
            right = star.x - player_x + STAR_RADIUS * np.cos(turn)
            up = star.y - player_y + STAR_RADIUS * np.sin(turn)
            x, y, w = self.inverse.dot(np.array([right, -up, np.ones_like(turn)]))
            if (w * self.front > 0).all():
                self.agc.cv2.fillPoly(frame, [np.stack([x / w, y / w], axis=1).round().astype(np.int32)], (60, 255, 70, 255))
        x, y, w = self.inverse.dot(np.array([0, 0, 1]))
        x, y, (width, height) = int(x / w), int(y / w), PLAYER_PIXELS
        frame[y - height * 3 // 4:y + height // 4, x - width // 2:x + width // 2] = 0

    def _player_in(self, image):
        return self.frames[int.from_bytes(image[0, 0].tobytes(), "little")]

    def pixel(self, right, up):
        """Where something (right, up) tiles from the player shows on screen, or None behind the camera."""
        x, y, w = self.inverse @ (right, -up, 1.0)
        if w * self.front <= 0:
            return None
        return float(x / w), float(y / w) - 15  # relative_distance reads the point 15 pixels lower

    def _seen(self, right, up, area):
        point = self.pixel(right, up)
        if point is None:
            return None
        left, top, width, height = area
        if not (left <= point[0] < left + width and top <= point[1] < top + height):
            return None
        return point

    def token_rows(self, image):
        player_x, player_y = self._player_in(image)
        left, top, width, height = self.crop
        rows = []
        for token in self.world.alive:
            point = self._seen(token.x - player_x, token.y - player_y, self.crop)
            if point is None or (self.miss and self.rng.random() < self.miss):
                continue
            x, y = point
            if self.noise:
                x += self.rng.gauss(0, self.noise)
                y += self.rng.gauss(0, self.noise)
            x = (x - left) * self.agc.INPUT_WIDTH / width
            y = (y - top) * self.agc.INPUT_HEIGHT / height
            half = TOKEN_BOX_PIXELS / 2
            rows.append((x - half, y - half, x + half, y + half, CONFIDENCE, self.class_ids[token.name]))
        return rows

    def sprinkler_rows(self, image):
        player_x, player_y = self._player_in(image)
        point = self._seen(-player_x, -player_y, (0, 0, SCREEN_WIDTH, SCREEN_HEIGHT))
        if point is None or (self.miss and self.rng.random() < self.miss):
            return []
        x = point[0] * self.agc.SPRINKLER_INPUT_WIDTH / SCREEN_WIDTH
        y = point[1] * self.agc.SPRINKLER_INPUT_HEIGHT / SCREEN_HEIGHT
        half = SPRINKLER_BOX_PIXELS / 2
        return [(x - half, y - half, x + half, y + half, CONFIDENCE, self.sprinkler_class)]


class Model:
    """Stands where a loaded Core ML model does, and answers in the same [1, detections, 6] layout."""

    def __init__(self, np, rows):
        self.np, self.rows = np, rows

    def predict(self, inputs):
        image, = inputs.values()
        rows = self.rows(image)
        return {"out": self.np.array(rows, dtype=self.np.float32).reshape(1, -1, 6)}


# --- one run ---


class Keys:
    """Stands where pyautogui or pydirectinput does."""

    PAUSE = 0

    def __init__(self, world):
        self.world = world

    def keyDown(self, key, **_):
        if key in ("w", "a", "s", "d"):
            self.world.press(key)

    def keyUp(self, key, **_):
        self.world.release(key)

    def press(self, key, **_):
        pass

    def typewrite(self, *_):
        pass


class Owner:
    """What the pattern and aiGatherPatternVariables read from the macro."""

    def __init__(self, keyboard, setdat):
        self.keyboard = keyboard
        self.setdat = setdat
        self.robloxWindow = None
        self.gatherStartTiles = (0.0, 0.0)  # starting in the field's centre
        self.placedSprinklerSpots = [(0.0, 0.0)]


def pattern_variables():
    """The names --set and --versus accept."""
    game = _load()
    source = "".join(
        path.read_text(encoding="utf-8")
        for path in (game.patterns / f"{PATTERN}.py", SRC / "modules" / "misc" / "ai_gather_common.py"))
    names = set(re.findall(r"\bpattern_(\w+)", source))
    names.update(re.findall(r"\b(?:ai|self)\.(?:number|whole_number|flag|setting)\(\"(\w+)\"", source))
    # These would open a window or start ffmpeg, or are replaced or set by the simulator itself.
    return sorted(names - {"live_overlay", "record_video", "record_video_fps", "capture_backend", "ai_warmup_only",
                           "settings", "globals"})


def token_labels():
    """The token model's class names. They are in the shared module or, failing that, in the pattern file."""
    game = _load()
    labels = getattr(game.agc, "LABELS_TOKENS", None)
    if labels is None:
        source = (game.patterns / f"{PATTERN}.py").read_text(encoding="utf-8")
        labels = ast.literal_eval(re.search(r"^LABELS_TOKENS = (\{.*?\n\})", source, re.M | re.S).group(1))
    return labels


def _default_tokens(game, field):
    """The field's shipped preferred and ignored token names."""
    ranking = game.defaults.DEFAULT_FUZZY_AI_TOKEN_RANKINGS.get(field, game.defaults.DEFAULT_FUZZY_AI_TOKEN_RANKING)
    split = game.agc.parse_token_names
    return split(ranking["preferred_tokens"]), set(split(ranking["ignored_tokens"]))


def token_values(field):
    game = _load()
    preferred, ignored = _default_tokens(game, field)
    values = {name: len(preferred) + 1 - index for index, name in enumerate(preferred)}
    values.update({name: 0 for name in ignored})
    return values


def simulate(seed, seconds=300.0, field="pine tree", movespeed=MOVESPEED, overrides=None, mix=None,
             spawn_rate=SPAWN_PER_SECOND, lifetime=TOKEN_LIFETIME, miss=0.0, noise=0.0, tokens=None, stars=()):
    """Gather for the given virtual seconds and return the results. tokens replaces the random ones.
    stars are Star Shower stars to drop, which adds the number caught to the results."""
    # Anything the macro prints must not end up in --json output.
    with contextlib.redirect_stdout(sys.stderr):
        return _simulate(seed, seconds, field, movespeed, overrides, mix, spawn_rate, lifetime, miss, noise, tokens, stars)


def check_numbers(seconds, movespeed, spawn_rate, miss, noise, mix=None, lifetime=TOKEN_LIFETIME):
    """Raise SimulationError for a number the pretend world can't work with."""
    for name, value in (("seconds", seconds), ("movespeed", movespeed)):
        if not (math.isfinite(value) and value > 0):
            raise SimulationError(f"{name} must be a number above zero, not {value}")
    for name, value in (("spawn rate", spawn_rate), ("noise", noise)):
        if not (math.isfinite(value) and value >= 0):
            raise SimulationError(f"{name} must be zero or more, not {value}")
    if not 0 <= miss <= 1:
        raise SimulationError(f"miss must be from 0 to 1, not {miss}")
    if not (math.isfinite(lifetime[1]) and 0 < lifetime[0] <= lifetime[1]):
        raise SimulationError(f"token lifetime must be two rising numbers above zero, not {lifetime}")
    if mix is not None:
        if not all(math.isfinite(weight) and weight >= 0 for weight in mix.values()) or not sum(mix.values()) > 0:
            raise SimulationError("token weights must be zero or more, with at least one above zero")


def _simulate(seed, seconds, field, movespeed, overrides, mix, spawn_rate, lifetime, miss, noise, tokens, stars):
    check_numbers(seconds, movespeed, spawn_rate, miss, noise, mix, lifetime)
    game = _load()
    agc = game.agc
    dimensions = game.game_data.startLocationDimensions.get(field)
    if not dimensions or not all(dimensions):
        raise SimulationError(f"No field size for '{field}'")
    half_up, half_right = (value * FIELD_TILES_PER_MS for value in dimensions)
    if tokens is None:
        tokens = spawn_tokens(seed, seconds, half_right, half_up, mix or TOKEN_MIX, spawn_rate, lifetime)
    else:  # copies, so a list can be used for several runs
        tokens = [Token(t.name, t.x, t.y, t.born, t.expires) for t in tokens]
    world = World(half_right, half_up, tokens, movespeed)

    real_thread = threading.Thread
    clock = Clock(world.advance, real_thread)
    setdat = {"movespeed": movespeed, "ai_token_hive_color": "all", "sprinkler_type": "saturator",
              "use_sprinkler_model_for_drift_compensation": True}
    keyboard = game.keyboard.keyboard(movespeed, False, None)
    owner = Owner(keyboard, setdat)

    with tempfile.TemporaryDirectory() as model_dir, _Patches() as patches:
        model_dir = Path(model_dir)
        for name in ("token_detection_standard.mlmodelc", "sprinkler_detection_standard.mlmodelc"):
            (model_dir / name).touch()
        backend = Keys(world)
        patches.set(game.keyboard, "keys", backend)
        patches.set(game.keyboard, "pag", backend)
        patches.set(game.keyboard, "_held", [])
        rankings = game.defaults.DEFAULT_FUZZY_AI_TOKEN_RANKINGS
        patches.set(game.settings, "loadFuzzyAITokenRankings", lambda strict=False: rankings)

        field_setting = dict(game.defaults.DEFAULT_AI_PATTERN_PRESETS[PATTERN])
        variables = game.gather.GatherMixin.aiGatherPatternVariables(owner, field, field_setting)
        allowed = pattern_variables()
        for name, value in (overrides or {}).items():
            if name not in allowed:
                raise SimulationError(f"Unknown pattern variable '{name}'. Choose from: {', '.join(allowed)}")
            variables[f"pattern_{name}"] = value

        screen = Screen(agc, token_labels(), world, clock, seed, miss, noise, variables["pattern_target_sprinkler_label"],
                        stars)
        models = {
            "token_detection_standard.mlmodelc": Model(agc.np, screen.token_rows),
            "sprinkler_detection_standard.mlmodelc": Model(agc.np, screen.sprinkler_rows),
        }
        patches.set(agc, "MODEL_DIR", model_dir)
        patches.set(agc, "coreml_available", lambda: True)
        patches.set(agc, "require_coreml_or_raise", lambda: None)
        patches.set(agc, "load_coreml_model", lambda path, *_: (models[Path(path).name], "image", "out"))
        patches.set(agc, "delete_model_path", lambda *args, **kwargs: None)
        patches.set(agc, "check_missing_models", lambda *args, **kwargs: {})
        patches.set(agc, "build_capture", lambda viewport, backend="auto": {
            "backend": "simulated", "viewport": viewport, "width": SCREEN_WIDTH, "height": SCREEN_HEIGHT})
        patches.set(agc, "grab_frame", screen.capture)
        # The pretend model only reads the frame's number, so resizing the sprinkler image would be wasted time.
        patches.set(agc, "preprocess_coreml_image", lambda frame, *_: frame[:1, :1])
        patches.set(agc, "threading", _fake_threading(clock))
        _patch_time(patches, clock)

        runner = game.gather_session.GatherPatternRunner(
            str(ROOT), PATTERN, alert=lambda *_: None, fatal_exceptions=(Exception,))
        runner._patterns_dir = str(game.patterns)  # the shipped pattern, not the user's copy
        namespace = {
            "self": owner, "field": field, "fieldSetting": field_setting, **variables,
            **game.gather_session.field_pattern_variables(field_setting),
            **vars(sys.modules["modules.macro.pattern_environment"]),
        }
        # the module's own names, which a stubbed or real module has, must not reach the pattern
        for name in [name for name in namespace if name.startswith("__")]:
            del namespace[name]
        namespace["setPatternYaw"] = lambda _yaw: None

        namespace["pattern_ai_warmup_only"] = True
        runner.warmup(namespace)
        namespace["pattern_ai_warmup_only"] = False
        session = game.gather_session.GatherSession(runner, time.monotonic)
        session.start()
        world.deadline = clock.now + seconds
        try:
            while session.elapsed() < seconds:
                session.run_cycle(namespace, owner)
                time.sleep(CYCLE_SECONDS)
        finally:
            keyboard.releaseMovement()
            session.finish(namespace)

    results = _results(world, seconds, token_values(field))
    if stars:
        at_landing = [world.position_at(star.lands) for star in stars]
        results["stars_caught"] = sum(
            math.hypot(star.x - x, star.y - y) <= STAR_RADIUS for star, (x, y) in zip(stars, at_landing))
    return results


def _results(world, seconds, values):
    by_name = {}
    for token in world.spawned:
        entry = by_name.setdefault(token.name, {"collected": 0, "spawned": 0})
        entry["spawned"] += 1
    for token in world.collected:
        by_name[token.name]["collected"] += 1
    score = sum(values.get(token.name, 1) for token in world.collected)
    available = sum(values.get(token.name, 1) for token in world.spawned)
    elapsed = max(min(world.now, world.deadline), 1e-9)
    return {
        "score": score,
        "score_percent": 100.0 * score / available if available else 0.0,
        "collected": len(world.collected),
        "spawned": len(world.spawned),
        "collected_percent": 100.0 * len(world.collected) / len(world.spawned) if world.spawned else 0.0,
        "distance_walked": world.walked,
        "seconds_still": world.still,
        "seconds_at_edge": world.at_edge,
        "mean_sprinkler_distance": world.sprinkler_distance / elapsed,
        "max_sprinkler_distance": world.max_sprinkler_distance,
        "tokens": by_name,
    }


# --- command line ---


METRICS = (
    ("score", "Score"),
    ("score_percent", "Score % of spawned value"),
    ("collected", "Tokens collected"),
    ("collected_percent", "Tokens collected %"),
    ("distance_walked", "Distance walked (tiles)"),
    ("seconds_still", "Standing still (s)"),
    ("seconds_at_edge", "At the field's edge (s)"),
    ("mean_sprinkler_distance", "Mean sprinkler distance"),
    ("max_sprinkler_distance", "Max sprinkler distance"),
)
# Two-sided 95% points of Student's t for 1 to 30 degrees of freedom.
T_95 = (12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20, 2.18, 2.16, 2.14, 2.13, 2.12, 2.11, 2.10,
        2.09, 2.09, 2.08, 2.07, 2.07, 2.06, 2.06, 2.06, 2.05, 2.05, 2.05, 2.04)


def compare(first, second):
    """Paired difference (second - first) per metric: its mean and the 95% spread around it."""
    out = {}
    for key, _label in METRICS:
        differences = [b[key] - a[key] for a, b in zip(first, second)]
        mean = statistics.fmean(differences)
        spread = None
        if len(differences) > 1:
            t = T_95[len(differences) - 2] if len(differences) - 2 < len(T_95) else 1.96
            spread = t * statistics.stdev(differences) / math.sqrt(len(differences))
        out[key] = {
            "mean": mean,
            "spread": spread,
            "clear": spread is not None and abs(mean) > spread and abs(mean) > 1e-9,
        }
    return out


def _average(runs):
    out = {key: statistics.fmean(run[key] for run in runs) for key, _label in METRICS}
    out["spawned"] = statistics.fmean(run["spawned"] for run in runs)
    tokens = {}
    for run in runs:
        for name, counts in run["tokens"].items():
            entry = tokens.setdefault(name, {"collected": 0, "spawned": 0})
            entry["collected"] += counts["collected"]
            entry["spawned"] += counts["spawned"]
    out["tokens"] = tokens
    return out


def _finite_number(text):
    if not math.isfinite(float(text)):
        raise SimulationError(f"'{text[:20]}' is not a finite number")
    return json.loads(text)


def _parse_pairs(items, option):
    out = {}
    for item in items or []:
        name, separator, value = item.partition("=")
        if not separator:
            raise SimulationError(f"{option} takes name=value, not '{item}'")
        try:
            value = json.loads(value, parse_constant=_finite_number, parse_float=_finite_number, parse_int=_finite_number)
        except ValueError:  # plain text, such as a token name, is kept as it is
            if value.strip().lower().lstrip("+-") in ("nan", "inf", "infinity"):
                raise SimulationError(f"'{value}' is not a finite number") from None
        out[name.strip().replace("pattern_", "", 1)] = value
    return out


def _parse_mix(text, known):
    if not text:
        return None
    mix = {}
    for item in text.split(","):
        name, _, weight = item.partition("=")
        name = name.strip()
        if name not in known:
            raise SimulationError(f"Unknown token '{name}'")
        try:
            mix[name] = float(weight or 1)
        except ValueError:
            raise SimulationError(f"The weight of '{name}' is not a number: '{weight}'") from None
    return mix


def run_all(jobs, workers):
    """Run simulate() for each set of arguments, each in its own process when there is more than one worker."""
    if workers <= 1 or len(jobs) <= 1:
        return [simulate(**job) for job in jobs]
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs)), mp_context=context) as pool:
        return [future.result() for future in [pool.submit(simulate, **job) for job in jobs]]


def _print_run(title, average):
    print(title)
    for key, label in METRICS:
        print(f"  {label:<26}{average[key]:>9.1f}")
    print("  Collected by token, all seeds:")
    for name, counts in sorted(average["tokens"].items(), key=lambda item: -item[1]["spawned"]):
        percent = 100.0 * counts["collected"] / counts["spawned"]
        print(f"    {name:<24}{counts['collected']:>5} of {counts['spawned']:<5}{percent:>5.1f}%")


def _print_comparison(first, second, differences):
    print(f"  {'':<26}{'first':>9}{'second':>9}   second - first (95% spread)")
    for key, label in METRICS:
        item = differences[key]
        spread = "?" if item["spread"] is None else f"{item['spread']:.1f}"
        verdict = "" if item["clear"] else "  no clear difference"
        print(f"  {label:<26}{first[key]:>9.1f}{second[key]:>9.1f}   {item['mean']:+8.1f} ± {spread:<7}{verdict}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--field", default="pine tree", help="field name (default: %(default)s)")
    parser.add_argument("--seconds", type=float, default=300, help="gather length in game seconds (default: %(default)s)")
    parser.add_argument("--seeds", type=int, default=5, help="how many token layouts to average (default: %(default)s)")
    parser.add_argument("--movespeed", type=float, default=MOVESPEED, help="default: %(default)s")
    parser.add_argument("--set", action="append", metavar="NAME=VALUE", dest="overrides", help="change a pattern variable")
    parser.add_argument("--versus", action="append", metavar="NAME=VALUE", help="compare with a second rule set")
    parser.add_argument("--mix", metavar="TOKEN=WEIGHT,...", help="which tokens spawn, and how often")
    parser.add_argument("--spawn-rate", type=float, default=SPAWN_PER_SECOND, help="tokens per second (default: %(default)s)")
    parser.add_argument("--miss", type=float, default=0.0, help="chance a detection is missed, 0 to 1 (default: 0)")
    parser.add_argument("--noise", type=float, default=0.0, help="position noise in screen pixels (default: 0)")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1), help="processes (default: %(default)s)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    if args.seeds < 1 or args.jobs < 1:
        parser.error("--seeds and --jobs must be above zero")

    started = time.perf_counter()
    try:
        game = _load()
        overrides = _parse_pairs(args.overrides, "--set")
        rule_sets = [overrides]
        if args.versus:
            rule_sets.append({**overrides, **_parse_pairs(args.versus, "--versus")})
        allowed = pattern_variables()
        for name in (name for rules in rule_sets for name in rules):
            if name not in allowed:
                raise SimulationError(f"Unknown pattern variable '{name}'. Choose from: {', '.join(allowed)}")
        field = args.field.replace("_", " ").lower()
        if not all(game.game_data.startLocationDimensions.get(field) or [0]):
            raise SimulationError(f"No field size for '{field}'")
        shared = {
            "seconds": args.seconds, "field": field, "movespeed": args.movespeed, "spawn_rate": args.spawn_rate,
            "miss": args.miss, "noise": args.noise, "mix": _parse_mix(args.mix, set(token_labels().values())),
        }
        check_numbers(args.seconds, args.movespeed, args.spawn_rate, args.miss, args.noise, shared["mix"])
        jobs = [{**shared, "seed": seed, "overrides": rules} for rules in rule_sets for seed in range(args.seeds)]
        results = run_all(jobs, args.jobs)
    except SimulationError as error:
        parser.error(str(error))

    groups = [results[index * args.seeds:(index + 1) * args.seeds] for index in range(len(rule_sets))]
    differences = compare(*groups) if len(groups) == 2 else None
    if args.json:
        print(json.dumps({
            "field": field, "seconds": args.seconds, "seeds": args.seeds, "movespeed": args.movespeed,
            "rule_sets": [{"overrides": rules, "runs": runs} for rules, runs in zip(rule_sets, groups)],
            "difference": differences,
        }, indent=2))
        return
    print(f"{field}, {args.seconds:g} s, {args.seeds} seeds, movespeed {args.movespeed:g}")
    averages = [_average(runs) for runs in groups]
    if differences:
        print(f"first:  {rule_sets[0] or 'default rules'}\nsecond: {rule_sets[1]}")
        _print_comparison(averages[0], averages[1], differences)
    else:
        _print_run(f"rules: {rule_sets[0] or 'default'} (per run, mean over seeds)", averages[0])
    print(f"took {time.perf_counter() - started:.1f} s", file=sys.stderr)


if __name__ == "__main__":
    main()
