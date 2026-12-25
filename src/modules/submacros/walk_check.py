"""Notices when a walked route is stuck on something, so the macro can reset instead of finishing it in the wrong place.

The middle of the screen barely changes while the player walks against a wall. Routes also press into walls on
purpose to line up, so how long each step of a route normally stands still is learned from walks that arrived.
Only a step that stands still for much longer than that counts as stuck.
"""
import json
import threading
import time

import cv2
import numpy as np

from modules.controls import keyboard as keyboardModule
from modules.controls.sleep import is_paused
from modules.misc import settingsManager
from modules.misc.macro_profile import readFile, replaceFile
from modules.screen import screenshot

FILENAME = "walk_check.json"
VERSION = 1
MOVE_KEYS = frozenset("wasd")
POLL_SECONDS = 0.25
#mean grey level change between two looks (0-255). Below this the view counts as standing still
STILL_CHANGE = 2.0
#walks that have to arrive before a step can be called stuck, and how many are remembered
MIN_WALKS = 2
KEPT_WALKS = 5
#a step may stand still for its longest learned time * SLACK + EXTRA_SECONDS
SLACK = 1.5
EXTRA_SECONDS = 2.5
#after this many stops in a row the route runs to its end, so a wrong stop can't repeat forever
MAX_STOPS = 2


class WalkBlocked(Exception):
    """The player stood still for too long while walking."""

    def __init__(self, seconds):
        self.seconds = seconds
        super().__init__(f"No movement for {seconds:.1f}s while walking")


def _path():
    return settingsManager.getUserDataPath(FILENAME)


def _load():
    """The learned routes. Anything unreadable counts as nothing learned."""
    try:
        data = json.loads(readFile(_path()).decode("utf-8"))
        if data["version"] != VERSION:
            return {}
        return {route: {"stops": int(saved["stops"]),
                        "steps": {step: [float(s) for s in times] for step, times in saved["steps"].items()}}
                for route, saved in data["routes"].items()}
    except FileNotFoundError:
        return {}
    except Exception as error:
        print(f"Could not read {FILENAME}, learning the routes again: {error}")
        return {}


def _change(route, edit):
    """Apply edit(saved route) and write the file. A failure only loses what this walk taught."""
    try:
        routes = _load()
        edit(routes.setdefault(route, {"stops": 0, "steps": {}}))
        with open(_path() + ".tmp", "w", encoding="utf-8") as file:
            json.dump({"version": VERSION, "routes": routes}, file)
        replaceFile(_path() + ".tmp", _path())
    except Exception as error:
        print(f"Could not save {FILENAME}: {error}")


class WalkCheck:
    """Watches one route: with WalkCheck(route, window): runPath(...), then arrived() once the place is confirmed.
    WalkBlocked is raised out of the walk on the thread that opened it."""

    def __init__(self, route, window, look=None):
        self.route = route
        self.window = window
        self._look = look or self._grab
        self._lock = threading.Lock()
        self._ended = threading.Event()
        self._view = None
        self._step = None
        self._stillSince = None
        self._stuckFor = None
        self._longest = {}  #step -> longest time it stood still on this walk
        saved = _load().get(route, {"stops": 0, "steps": {}})
        self._learned = saved["steps"]
        self._mayStop = saved["stops"] < MAX_STOPS

    def __enter__(self):
        self._owner = threading.get_ident()
        #without fast capture one look takes too long to tell when the player stopped
        if not screenshot.usePillow:
            keyboardModule.walkCheck = self
            threading.Thread(target=self._loop, daemon=True).start()
        return self

    def __exit__(self, kind, error, trace):
        self.cancel()
        if kind is WalkBlocked:
            _change(self.route, lambda saved: saved.update(stops=saved["stops"] + 1))

    def cancel(self):
        self._ended.set()
        if keyboardModule.walkCheck is self:
            keyboardModule.walkCheck = None

    def arrived(self):
        """The route ended where it should, so what it did is normal."""
        def edit(saved):
            saved["stops"] = 0
            for step, seconds in self._longest.items():
                saved["steps"][step] = (saved["steps"].get(step, []) + [round(seconds, 2)])[-KEPT_WALKS:]
        if self._longest:
            _change(self.route, edit)

    #called by the keyboard on the walking thread

    def begin(self, amount):
        """A new hold starts. The same keys held for the same distance or time are the same step."""
        if threading.get_ident() != self._owner:
            return
        held = "".join(sorted(MOVE_KEYS.intersection(keyboardModule._held)))
        with self._lock:
            self._step = f"{held}:{amount:.1f}" if held else None
            self._stillSince = None
            if held:
                self._longest.setdefault(self._step, 0.0)

    def check(self):
        if self._stuckFor is not None and threading.get_ident() == self._owner:
            raise WalkBlocked(self._stuckFor)

    #the watching thread

    def _loop(self):
        while not self._ended.wait(POLL_SECONDS):
            try:
                self.look(time.monotonic())
            except Exception as error:
                print(f"Stopped checking for a blocked walk: {error}")
                return

    def look(self, now):
        if is_paused():
            with self._lock:
                self._view = self._stillSince = None
            return
        view = self._look()
        with self._lock:
            last, self._view = self._view, view
            #between steps no movement key is held
            if self._step is None or last is None or not MOVE_KEYS.intersection(keyboardModule._held):
                self._stillSince = None
                return
            if float(np.mean(cv2.absdiff(view, last))) >= STILL_CHANGE:
                self._stillSince = None
                return
            if self._stillSince is None:
                self._stillSince = now
            still = now - self._stillSince
            self._longest[self._step] = max(self._longest[self._step], still)
            learned = self._learned.get(self._step, [])
            if self._mayStop and len(learned) >= MIN_WALKS and still > max(learned) * SLACK + EXTRA_SECONDS:
                self._stuckFor = still

    def _grab(self):
        """The middle of the Roblox window, small and grey, so bees and particles hardly count."""
        w = self.window
        image = screenshot.mssScreenshotNP(w.mx + w.mw * 0.25, w.my + w.mh * 0.2, w.mw * 0.5, w.mh * 0.6)
        return cv2.cvtColor(cv2.resize(image, (64, 36), interpolation=cv2.INTER_AREA), cv2.COLOR_BGRA2GRAY)
