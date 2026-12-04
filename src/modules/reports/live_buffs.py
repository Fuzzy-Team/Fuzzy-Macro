"""Live boost tracker: reads the buff bar about once a second while the user plays and keeps
what it saw as a small list of rows for the GUI. It runs on its own, so it works with the macro
running or stopped (for manual boosting).

Nothing is guessed. A reading is a detected value, an elapsed time counted from a moment the
tracker watched the buff appear, or a countdown labelled estimated. Anything else stays unknown.

For other features that need the same buff state (sound alerts, buff-triggered hotbar), read
`live_boost_tracker.snapshot()` (see BoostTracker.snapshot for the row format) or call
`LiveBuffReader.read()` for one raw reading.
"""
import threading
import time

import cv2

from modules.misc.appManager import getWindowSize
from modules.misc.sense_patterns import SCORCHING_ACTIVE, precision_in
from modules.reports.buffs import BuffDetector, UPTIME_BUFF_COLORS, UPTIME_BUFF_COLOR_VARIATIONS
from modules.screen import virtual_display
from modules.screen.imageSearch import captureRegionBGR, locateImageInScreen
from modules.screen.robloxWindow import RobloxWindowBounds
from modules.submacros.hasteCompensation import HasteCompensationRevamped

BUFF_BAND_HEIGHT = 100
ICON_THRESHOLD = 0.8
SCORCHING_THRESHOLD = 0.5
CONFIRM_READS = 2
# The Precision stack icons, highest stack first. The level is the stack the icon shows.
PRECISION_ICONS = ((10, "./images/buffs/precision_10x"), (9, "./images/buffs/precision_9x"),
                   (8, "./images/buffs/precision_8x"))
X_FLAME_ICON = "./images/buffs/x_flame"
# Where X-Flame's ready icon shows: a bar above the hotbar, in window pixels.
X_FLAME_BAR = (-260, 128, 520, 26)   # x from the window's middle, y up from its bottom, width, height

# Estimated timers, the same ones the target_sense pattern runs on. The buff icon only shows when
# the buff starts, so each is counted from the moment the tracker saw it appear.
SCORCHING_STAR_ACTIVE_SECONDS = 45
SCORCHING_STAR_COOLDOWN_SECONDS = 60   # counted from the start, so it includes the 45 s of the buff
X_FLAME_COOLDOWN_SECONDS = 20          # counted from the moment its ready icon goes away

ITEMS = {
    "precision": "Precision",
    "super_smoothie": "Super Smoothie",
    "scorching_star": "Scorching Star",
    "x_flame": "X-Flame",
    "popstar": "Popstar",
    "gummy_star": "Gummy Star",
}

# Readings that are not available, and why. The GUI lists these instead of showing a made-up value.
UNAVAILABLE = [
    {"key": "precision_remaining", "label": "Precision time left",
     "reason": "The buff can refresh without its icon changing, and reading the tile's timer has no checked reader yet. Time since it was seen is shown instead."},
    {"key": "super_smoothie_remaining", "label": "Super Smoothie time left",
     "reason": "No checked duration or timer reader. Time since it was seen is shown instead."},
    {"key": "coconut_combo", "label": "Coconut Combo",
     "reason": "There is no icon or reader for it yet."},
]


class BoostTracker:
    """The state behind the rows. update() takes one reading, snapshot() turns the state into rows.

    A reading maps each key of ITEMS to a value, or to None when it could not be read. Its value is
    falsy when the buff is not there. Precision's value is its stack (8, 9 or 10); the others are
    True. A None clears everything known about that buff, so it is never counted across a gap.
    """

    def __init__(self):
        self.present = {}   # key -> True / False / None (unknown)
        self.since = {}     # key -> when the buff was seen appearing (or its stack changing)
        self.level = {}
        self.left = {}      # key -> when the buff was seen going away
        self.pending = {}   # key -> (reads in a row that saw the buff, first of them)

    def update(self, reading, now):
        for key in ITEMS:
            value = reading.get(key)
            if value is None:
                self.forget(key)
                continue
            was = self.present.get(key)
            started = now
            if value and not was:
                # A buff only counts once it is seen on two reads in a row, so one stray match cannot start a timer.
                # The start is the first of the two reads.
                seen, started = self.pending.get(key, (0, now))
                self.pending[key] = (seen + 1, started)
                if seen + 1 < CONFIRM_READS:
                    continue
            else:
                self.pending.pop(key, None)
            if value:
                # a buff that was already up when watching began has no known start
                if was is False or (was and self.level.get(key) != value and key == "precision"):
                    self.since[key] = started
                self.left.pop(key, None)
            else:
                if was:
                    self.left[key] = now
                if key not in ("scorching_star", "x_flame"):
                    self.since.pop(key, None)
            self.present[key] = bool(value)
            self.level[key] = value

    def forget(self, key):
        for state in (self.present, self.since, self.level, self.left, self.pending):
            state.pop(key, None)
        self.present[key] = None

    def snapshot(self, now):
        """One row per buff: key, label, status, detail, elapsed, remaining, estimated.
        status is active, ready, cooldown, inactive or unknown. elapsed is seconds since the tracker
        saw the buff start (None if it was already up). remaining is only set with estimated True."""
        return [self.row(key, now) for key in ITEMS]

    def row(self, key, now):
        present = self.present.get(key)
        row = {"key": key, "label": ITEMS[key], "status": "unknown", "detail": "",
               "elapsed": None, "remaining": None, "estimated": False}
        if present is None:
            return row
        since = self.since.get(key)
        if key == "precision" and present:
            row["detail"] = f"{self.level[key]}x"
        if key == "x_flame":
            row["status"] = "ready" if present else "inactive"
            left = self.left.get(key)
            if not present and left is not None and now < left + X_FLAME_COOLDOWN_SECONDS:
                row.update(status="cooldown", remaining=left + X_FLAME_COOLDOWN_SECONDS - now, estimated=True)
            return row
        if key == "scorching_star":
            if since is not None and now < since + SCORCHING_STAR_COOLDOWN_SECONDS:
                if present and now < since + SCORCHING_STAR_ACTIVE_SECONDS:
                    row.update(status="active", remaining=since + SCORCHING_STAR_ACTIVE_SECONDS - now, estimated=True)
                else:
                    row.update(status="cooldown", remaining=since + SCORCHING_STAR_COOLDOWN_SECONDS - now, estimated=True)
                row["elapsed"] = now - since
                return row
            row["status"] = "active" if present else "inactive"
            return row
        row["status"] = "active" if present else "inactive"
        if present and since is not None:
            row["elapsed"] = now - since
        return row


class LiveBuffReader:
    """One reading of the buff bar. Reuses the report's colour strips and the movement code's
    Super Smoothie strip; Precision, Scorching Star and X-Flame use the icons the target_sense pattern checks."""

    def __init__(self, robloxWindow: RobloxWindowBounds):
        self.window = robloxWindow
        self.detector = BuffDetector(robloxWindow)
        self.haste = HasteCompensationRevamped(robloxWindow, 0)

    def read(self):
        """A reading for BoostTracker.update, or None when Roblox is not on screen."""
        try:
            bounds = getWindowSize("roblox roblox", required=True)
        except virtual_display.DisplayError:
            return None
        if bounds is None:
            return None
        window = self.window
        window.mx, window.my, window.mw, window.mh = bounds

        band = captureRegionBGR(window.mx, window.my, window.mw, BUFF_BAND_HEIGHT)
        reading = {"precision": next((level for level, icon in PRECISION_ICONS if precision_in(band, icon)), 0)}
        reading["super_smoothie"] = self.haste.hasSuperSmoothie(self.haste.screenshotBuff())

        # same capture and search rows as the hourly report's uptime colours
        strip = cv2.cvtColor(self.detector.screenshotBuffArea(), cv2.COLOR_BGRA2BGR)
        for key in ("scorching_star", "popstar", "gummy_star"):
            color, minSize = UPTIME_BUFF_COLORS[key]
            reading[key] = bool(self.detector.detectBuffColorInImage(
                strip, color, minSize, y1=30 * window.multi, y2=50 * window.multi,
                variation=UPTIME_BUFF_COLOR_VARIATIONS[key], searchDirection=7))

        x, fromBottom, width, height = X_FLAME_BAR
        bar = captureRegionBGR(window.mx + window.mw // 2 + x, window.my + window.mh - fromBottom, width, height)
        reading["x_flame"] = bool(locateImageInScreen(X_FLAME_ICON, bar, ICON_THRESHOLD, scales=[1.0]))
        return reading


class LiveBuffTracker:
    """Runs the reader on a thread. `paused` is called every tick; while it is true nothing is read
    and every buff goes back to unknown, because the game keeps running."""

    INTERVAL = 1.0

    def __init__(self, paused=lambda: False, clock=time.time):
        self.paused = paused
        self.clock = clock
        self.tracker = BoostTracker()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._state = "idle"
        self._message = "Off"

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tracker is already on."}
            self._stop.clear()
            self.tracker = BoostTracker()
            self._set("starting", "Starting")
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        return {"ok": True, "message": "Boost tracker on."}

    def stop(self):
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2)
        self._set("idle", "Off")
        return {"ok": True, "message": "Boost tracker off."}

    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def _set(self, state, message):
        self._state, self._message = state, message

    def snapshot(self):
        now = self.clock()
        with self._lock:
            rows = self.tracker.snapshot(now) if self.running() else []
        return {"running": self.running(), "state": self._state, "message": self._message,
                "items": rows, "unavailable": UNAVAILABLE}

    def _run(self):
        try:
            reader = LiveBuffReader(RobloxWindowBounds())
            while not self._stop.is_set():
                reading, state, message = None, "running", "Tracking"
                try:
                    if self.paused():
                        state, message = "paused", "The macro is paused. Nothing is read until it resumes."
                    else:
                        reading = reader.read()
                        if reading is None:
                            state, message = "waiting", "Roblox is not on screen."
                except Exception as exc:
                    state, message = "error", f"Could not read the screen: {exc}"
                with self._lock:
                    now = self.clock()
                    self.tracker.update(reading or {}, now)
                    self._set(state, message)
                self._stop.wait(self.INTERVAL)
        except Exception as exc:
            self._set("error", f"The tracker stopped: {exc}")


live_boost_tracker = LiveBuffTracker()
