"""Notices when a walked route is stuck on something, so the macro can reset instead of finishing it in the wrong place.

The camera follows the player, so all the scenery moves on the screen during a walk. While the player walks against a wall
some of it stays in the same place, even with bees and effects in front of the rest.
Routes also press into walls on purpose to line up, so how long each step of a route normally stands still is learned
from walks that arrived. Only a step that stands still for much longer than that counts as stuck.
"""
import json
import threading
import time

import cv2
import numpy as np

from modules.controls import keyboard as keyboardModule
from modules.controls import sleep as sleepModule
from modules.controls.sleep import is_paused, paused_seconds
from modules.misc import settingsManager
from modules.misc.macro_profile import readFile, replaceFile
from modules.screen import screenshot, virtual_display

FILENAME = "walk_check.json"
VERSION = 4
MOVE_KEYS = frozenset("wasd")
POLL_SECONDS = 0.25
#two looks further apart than this don't count as standing still, nobody saw what happened in between
MAX_GAP_SECONDS = 1.0
#a look that takes longer than this is slow, and this many slow ones in a row end the check for this walk
SLOW_SECONDS = 0.2
MAX_SLOW_LOOKS = 5
#size of the view that is compared, about the same as the middle of the window without scaling
VIEW_SIZE = (480, 333)
#the player stands still when at least this share of the corners in the view is still in the same place at the next look.
#Walking leaves 0-4% there, and standing still leaves far more, even with effects over half of the view
STILL_SHARE = 0.08
MAX_CORNERS = 200
#a view with fewer corners, such as a plain wall close to the camera, can't tell
MIN_CORNERS = 20
#a corner is in the same place when the patch around it looks this much alike (1 is the same)
PATCH = (9, 9)
SAME_PATCH = 0.8
#moving for this long means the player got past, so the standing time starts over. A jump is shorter
MOVING_SECONDS = 2.0
#walks that have to arrive before a step can be called stuck, and how many are remembered
MIN_WALKS = 2
KEPT_WALKS = 5
#a step may stand still for its longest learned time + EXTRA_SECONDS
EXTRA_SECONDS = 3.0
#after this many stops in a row the route runs to its end, so a wrong stop can't repeat forever
MAX_STOPS = 2
#looks that may fail in a row before the check gives up on this walk
MAX_FAILED_LOOKS = 5


_warnedSlow = False


def _warnSlow():
    global _warnedSlow
    if not _warnedSlow:
        _warnedSlow = True
        print("The blocked walk check needs fast screen capture, so walks are not checked while captures are slow")


_EMPTY_CORNERS = np.empty((0, 2), dtype=int)


def _findCorners(image):
    corners = cv2.goodFeaturesToTrack(image, MAX_CORNERS, 0.02, 8, blockSize=5)
    if corners is None or len(corners) < MIN_CORNERS:
        return _EMPTY_CORNERS
    return corners[:, 0].astype(int)


def _sameScenery(last, view, corners=None):
    """Whether part of the scenery is still in the same place on the screen."""
    if corners is None:
        corners = _findCorners(last)
    else:
        corners = np.asarray(corners)
        if corners.ndim == 3:
            corners = corners[:, 0]
        corners = corners.astype(int, copy=False)
    if len(corners) < MIN_CORNERS:
        return False
    if last.ndim != 2 or view.ndim != 2 or last.shape != view.shape:
        raise ValueError(f"Expected matching 2D grayscale frames, got {last.shape} and {view.shape}")
    #how alike the patches around each point are, whatever their brightness (normalized cross-correlation)
    kw, kh = PATCH
    rx, ry = kw // 2, kh // 2
    padA = cv2.copyMakeBorder(last, ry, ry, rx, rx, cv2.BORDER_REFLECT_101)
    padB = cv2.copyMakeBorder(view, ry, ry, rx, rx, cv2.BORDER_REFLECT_101)
    h, w = last.shape[:2]
    sA0, sA1 = padA.strides
    sB0, sB1 = padB.strides
    winA = np.lib.stride_tricks.as_strided(padA, shape=(h, w, kh, kw), strides=(sA0, sA1, sA0, sA1), writeable=False)
    winB = np.lib.stride_tricks.as_strided(padB, shape=(h, w, kh, kw), strides=(sB0, sB1, sB0, sB1), writeable=False)
    x, y = corners.T
    pa = winA[y, x].reshape(len(x), -1).astype(np.float32)
    pb = winB[y, x].reshape(len(x), -1).astype(np.float32)
    meanA = pa.mean(axis=1, keepdims=True)
    meanB = pb.mean(axis=1, keepdims=True)
    da = pa - meanA
    db = pb - meanB
    together = (da * db).mean(axis=1)
    spread = (da * da).mean(axis=1) * (db * db).mean(axis=1)
    alike = together / np.sqrt(np.maximum(spread, 1e-3))
    return float((alike > SAME_PATCH).mean()) >= STILL_SHARE


class WalkBlocked(Exception):
    """The player stood still for too long while walking."""

    def __init__(self, seconds):
        self.seconds = seconds
        super().__init__(f"No movement for {seconds:.1f}s while walking")


def _path():
    return settingsManager.getUserDataPath(FILENAME)


def _load():
    """The learned routes. A damaged file counts as nothing learned. Raises when the file can't be opened."""
    try:
        content = readFile(_path())
    except FileNotFoundError:
        return {}
    try:
        data = json.loads(content.decode("utf-8"))
        if data["version"] != VERSION:
            return {}
        return {route: {"stops": int(saved["stops"]),
                        "steps": {step: [float(s) for s in times] for step, times in saved["steps"].items()}}
                for route, saved in data["routes"].items()}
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
        self._viewCorners = None
        self._step = None
        self._holds = 0  #waits with the keys up that are still going, see walk_on_hold()
        self._breaks = self._countBreaks()
        self._lookedAt = None
        self._still = 0.0  #time stood still since the held keys last changed or the player last got past something
        self._moving = 0.0  #time moved since the player last stood still
        self._stoodAt = None  #(view, time, corners) where the player last stood still, see look()
        self._stuckFor = None
        self._longest = {}  #step -> longest time it stood still on this walk
        try:
            routes = _load()
        except OSError as error:
            print(f"Could not open {FILENAME}, so this walk is not checked: {error}")
            routes = None
        self._canLearn = routes is not None
        saved = (routes or {}).get(route, {"stops": 0, "steps": {}})
        self._learned = saved["steps"]
        self._mayStop = saved["stops"] < MAX_STOPS

    def __enter__(self):
        self._owner = threading.get_ident()
        if not self._canLearn:
            return self
        #without fast capture one look takes too long to tell when the player stopped
        if screenshot.usePillow:
            _warnSlow()
        else:
            sleepModule.walkCheck = self
            threading.Thread(target=self._loop, daemon=True).start()
        return self

    def __exit__(self, kind, error, trace):
        self.cancel()
        if kind is WalkBlocked:
            _change(self.route, lambda saved: saved.update(stops=saved["stops"] + 1))

    def cancel(self):
        self._ended.set()
        if sleepModule.walkCheck is self:
            sleepModule.walkCheck = None

    def arrived(self):
        """The route ended where it should, so what it did is normal."""
        def edit(saved):
            saved["stops"] = 0
            for step, seconds in self._longest.items():
                saved["steps"][step] = (saved["steps"].get(step, []) + [round(seconds, 2)])[-KEPT_WALKS:]
        if self._canLearn and self._longest:
            _change(self.route, edit)

    #called by the keyboard and by sleep() on the walking thread

    def keysChanged(self, key):
        """A key went down or up, so the player now walks another way, or stops. The next wait names the new step."""
        if key in MOVE_KEYS and threading.get_ident() == self._owner:
            with self._lock:
                self._step = None
                self._restart()

    def hold(self):
        with self._lock:
            self._holds += 1
            self._restart()

    def release(self):
        with self._lock:
            self._holds -= 1
            self._view = None
            self._viewCorners = None
            self._restart()

    def _restart(self):
        self._lookedAt = self._stuckFor = None
        self._still = self._moving = 0.0
        self._stoodAt = None

    @staticmethod
    def _countBreaks():
        """Changes with every pause and Fuzzy Display stall. The walk lets go of its keys during both."""
        return paused_seconds(), virtual_display.stall_count()

    def begin(self, amount):
        """A new wait starts. The same keys held for the same distance or time are the same step. Time already spent
        standing still carries over while the keys stay the same, because a route can hold a key through several waits."""
        if threading.get_ident() != self._owner:
            return
        held = "".join(sorted(MOVE_KEYS.intersection(keyboardModule._held)))
        with self._lock:
            self._step = f"{held}:{amount:.1f}" if held else None
            if held: #a step can be over before the next look, so what carries over is learned here
                self._longest[self._step] = max(self._longest.get(self._step, 0.0), self._still)

    def check(self):
        stuckFor = self._stuckFor #the watching thread may clear it in between
        if stuckFor is not None and threading.get_ident() == self._owner:
            self.cancel() #once, so the cleanup on the way out can still sleep
            raise WalkBlocked(stuckFor)

    #the watching thread

    def _loop(self):
        failed = slow = 0
        while not self._ended.wait(POLL_SECONDS):
            try:
                started = time.monotonic()
                self.look(started)
                if self._ended.is_set():
                    return
                failed = 0
                slow = slow + 1 if time.monotonic() - started > SLOW_SECONDS else 0
                if slow >= MAX_SLOW_LOOKS:
                    self._giveUp()
                    _warnSlow()
                    return
            except Exception as error:
                if self._ended.is_set():
                    return
                with self._lock:
                    self._view = None
                    self._viewCorners = None
                    self._restart()
                failed += 1
                if failed >= MAX_FAILED_LOOKS:
                    self._giveUp()
                    print(f"Stopped checking for a blocked walk: {error}")
                    return

    def _giveUp(self):
        #only part of the walk was seen, so its times would be too short to learn from
        self._canLearn = False
        self.cancel()
        with self._lock:
            self._restart()

    def look(self, now):
        if self._holds or is_paused():
            with self._lock:
                self._view = None
                self._viewCorners = None
                self._restart()
            return
        view = self._look()
        breaks = self._countBreaks()
        with self._lock:
            last, lastCorners = self._view, self._viewCorners
            self._view, self._viewCorners = view, None
            if self._holds or breaks != self._breaks:
                self._breaks = breaks
                self._restart()
                return
            #between steps no movement key is held
            if self._step is None or last is None or not MOVE_KEYS.intersection(keyboardModule._held):
                self._restart()
                return
            before, self._lookedAt = self._lookedAt, now
            standing = False
            if before is None or now - before > MAX_GAP_SECONDS or np.array_equal(view, last):
                #something always moves in the game, so the exact same view is a frozen or minimised window
                self._stoodAt = None
            else:
                #A jump moves the whole view. When the view from before it comes back, the player jumped on the spot, so
                #the jump counts as standing still too
                since = None
                if self._stoodAt:
                    stoodView, stoodTime, stoodCorners = self._stoodAt
                    if stoodCorners is None:
                        stoodCorners = _findCorners(stoodView)
                        self._stoodAt = (stoodView, stoodTime, stoodCorners)
                    if _sameScenery(stoodView, view, corners=stoodCorners):
                        since = stoodTime
                if since is None and not (self._stoodAt and self._stoodAt[0] is last):
                    if lastCorners is None:
                        lastCorners = _findCorners(last)
                    if _sameScenery(last, view, corners=lastCorners):
                        since = before
                standing = since is not None
                #added up, because one odd look in between doesn't mean the player got past
                if standing:
                    self._still += now - since
                    self._moving = 0.0
                    reused = self._stoodAt[2] if self._stoodAt and self._stoodAt[0] is view else None
                    self._viewCorners = reused
                    self._stoodAt = (view, now, reused)
                else:
                    self._moving += now - before
                    if self._moving >= MOVING_SECONDS:
                        self._still = 0.0
                        self._stoodAt = None
            self._longest[self._step] = max(self._longest[self._step], self._still)
            learned = self._learned.get(self._step, [])
            #only while the player stands still, because time from the step before can carry over into one that moves
            if standing and self._mayStop and len(learned) >= MIN_WALKS and self._still > max(learned) + EXTRA_SECONDS:
                self._stuckFor = self._still

    def _grab(self):
        """The middle of the Roblox window, in grey."""
        w = self.window
        image = screenshot.mssScreenshotNP(w.mx + w.mw * 0.25, w.my + w.mh * 0.2, w.mw * 0.5, w.mh * 0.6)
        gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        return cv2.resize(gray, VIEW_SIZE, interpolation=cv2.INTER_AREA)
