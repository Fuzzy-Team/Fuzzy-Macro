"""The Boost Tracker tool: reads the buff bar about once a second and times the boosts on it.

It only looks at the screen, so it runs whether the macro is running or not. The readers and icons are the
ones the reports and speed compensation already use. It never reads text with OCR, so it stays cheap next
to the macro: a stack count the digit reader can't settle is left out instead.
"""
import base64
import sys
import threading
import time

import cv2
from PIL import Image

from modules import bitmap_matcher
from modules.logging import terminal
from modules.misc import appManager
from modules.reports.buffs import (BUFF_TILE_WIDTH, TILE_FILL_COLORS, UPTIME_BUFF_COLOR_VARIATIONS,
                                   UPTIME_BUFF_COLORS, BuffDetector)
from modules.screen import virtual_display
from modules.screen.robloxWindow import RobloxWindowBounds
from modules.screen.screenData import getScreenData
from modules.submacros.hasteCompensation import HasteCompensationRevamped

# (key, name, shows a stack count), in the order the window lists them
TRACKED_BUFFS = (
    ("precision", "Precision", True),
    ("super_smoothie", "Super Smoothie", False),
    ("scorching_star", "Scorching Star", False),
    ("popstar", "Pop Star", False),
    ("gummy_star", "Gummy Star", False),
    ("focus", "Focus", True),
    ("bomb_combo", "Bomb Combo", True),
    ("balloon_aura", "Balloon Aura", True),
)

# Relative to src/. Precision has no icon picture, so its own tile from the buff bar is shown.
ICON_FILES = {
    "super_smoothie": "webapp/assets/icons/super_smoothie.png",
    **{key: f"hourly_report/assets/{key}_buff.png"
       for key in ("scorching_star", "popstar", "gummy_star", "focus", "bomb_combo", "balloon_aura")},
}

READ_SECONDS = 1.0
MISSES_TO_END = 2  # one missed read doesn't end a buff
HOLD_SECONDS = 10  # after the bar has been unreadable this long, the old times can't be trusted


class Unreadable(Exception):
    """The buff bar can't be read right now; the message says why."""


def dataUrl(png):
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def iconData():
    icons = {}
    for key, path in ICON_FILES.items():
        with open(path, "rb") as f:
            icons[key] = dataUrl(f.read())
    return icons


class BoostReader:
    def __init__(self, robloxWindow):
        self.robloxWindow = robloxWindow
        self.detector = BuffDetector(robloxWindow)
        self.haste = HasteCompensationRevamped(robloxWindow, 0)

    def current(self):
        """False once the screen scale has changed, as the templates and digits are sized for the old one."""
        return getScreenData()["display_type"] == self.robloxWindow.display_type

    def capture(self):
        """The buff bar as a BGR image."""
        # setRobloxWindowBounds isn't used: it can move or place the window, which belongs to the macro
        if virtual_display.active():
            x, y, width, height = (0, 0) + virtual_display.size()
            titleBar = 0
        else:
            if not appManager.isAppFocused("Roblox"):
                raise Unreadable("Roblox isn't open in front. Click into Roblox.")
            x, y, width, height = appManager.getWindowSize("roblox roblox")
            titleBar = appManager.robloxTitleBarHeight()
        window = self.robloxWindow
        window.mx, window.my, window.mw, window.mh = x, y + titleBar, width, height - titleBar
        return cv2.cvtColor(self.detector.screenshotBuffArea(), cv2.COLOR_BGRA2BGR)

    def read(self, screen):
        """{key: (stacks or None, tile image or None)} for the tracked buffs on this buff bar."""
        scale = self.robloxWindow.multi
        if self.detector._stripScale(screen) != scale:
            raise Unreadable("Roblox is on a screen with a different scale from the main one.")
        barWidth = self.detector.buffBarWidth(screen)
        if not barWidth:
            raise Unreadable("No buffs found along the top of Roblox. Something may be covering them.")
        screen = screen.copy()
        screen[:, barWidth:] = 0  # the hive and field behind have the same colours as some buffs

        found = {}
        for key, _, stacked in TRACKED_BUFFS:
            if key == "super_smoothie":
                if self._hasSmoothie(screen):
                    found[key] = (None, None)
                continue
            rect = self._find(screen, key)
            if not rect:
                continue
            width = BUFF_TILE_WIDTH * scale
            left = int(rect[0] + rect[2] // 2) // width * width
            stacks = self.haste.readStackCount(screen, left) if stacked else None
            tile = None if key in ICON_FILES else screen[-41 * scale:-3 * scale, left:left + width].copy()
            found[key] = (stacks, tile)
        return found

    def _find(self, screen, key):
        if key in TILE_FILL_COLORS:
            return self.detector.findFillTile(screen, key)
        scale = self.robloxWindow.multi
        color, minSize = UPTIME_BUFF_COLORS[key]
        rect = self.detector.detectBuffColorInImage(
            screen, color, minSize, y1=30 * scale, y2=50 * scale,
            variation=UPTIME_BUFF_COLOR_VARIATIONS[key], searchDirection=7)
        if not rect and key == "popstar":
            rect = self.detector.findDrainedPopStar(screen)
        if rect and key == "balloon_aura" and self.detector.balloonAuraShare(screen, rect[0] + rect[2] // 2) < 0.04:
            return None
        return rect

    def _hasSmoothie(self, screen):
        image = Image.fromarray(cv2.cvtColor(screen, cv2.COLOR_BGR2RGBA))
        variance = 20 if self.robloxWindow.isRetina else 4
        return bool(bitmap_matcher.find_bitmap_cython(image, self.haste.smoothieBitmap, variance=variance))


class BoostTimes:
    """How long each buff has been up, from the reads of the bar."""

    def __init__(self):
        self.active = {}
        self._lastRead = None

    def update(self, found, now):
        """found is BoostReader.read's result, or None when the bar couldn't be read."""
        if self._lastRead is not None and now - self._lastRead > HOLD_SECONDS:
            self.active.clear()
        if found is None:
            return
        self._lastRead = now
        for key, (stacks, tile) in found.items():
            buff = self.active.setdefault(key, {"since": now, "stacks": None, "tile": None})
            buff["misses"] = 0
            if stacks is not None:
                buff["stacks"] = stacks
            if tile is not None:
                buff["tile"] = tile
        for key in [key for key in self.active if key not in found]:
            self.active[key]["misses"] += 1
            if self.active[key]["misses"] >= MISSES_TO_END:
                del self.active[key]

    def listed(self, now):
        buffs = []
        for key, name, stacked in TRACKED_BUFFS:
            buff = self.active.get(key)
            if not buff:
                continue
            entry = {"key": key, "name": name, "stacked": stacked, "stacks": buff["stacks"],
                     "seconds": int(now - buff["since"])}
            if buff["tile"] is not None:
                ok, png = cv2.imencode(".png", buff["tile"])
                if ok:
                    entry["icon"] = dataUrl(png.tobytes())
            buffs.append(entry)
        return buffs


class BoostTracker:
    def __init__(self, makeReader=None, clock=time.monotonic):
        self._makeReader = makeReader or (lambda: BoostReader(RobloxWindowBounds()))
        self._clock = clock
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self._reset()

    def _reset(self):
        self._times = BoostTimes()
        self._state, self._reason = "off", ""

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive() and not self._stop.is_set():
                return {"ok": True, "message": "The Boost Tracker is already running."}
            self._reset()
            self._state = "starting"
            self._stop = threading.Event()  # a worker still finishing keeps its own, which stays set
            self._thread = threading.Thread(target=self._run, args=(self._stop,), daemon=True)
            self._thread.start()
        return {"ok": True, "message": "Boost Tracker started."}

    def stop(self):
        with self._lock:
            self._stop.set()
            thread = self._thread
            self._reset()
        if thread and thread.is_alive():
            thread.join(timeout=2)
        return {"ok": True, "message": "Boost Tracker stopped."}

    def status(self):
        with self._lock:
            readable = self._state == "reading"
            return {
                "running": self._state != "off",
                "state": self._state,
                "reason": self._reason,
                "buffs": self._times.listed(self._clock()) if readable else [],
            }

    def readOnce(self, reader, stop):
        found, reason = None, ""
        try:
            found = reader.read(reader.capture())
        except Unreadable as error:
            reason = str(error)
        except Exception as error:
            terminal.warn(f"Boost Tracker could not read the buff bar: {error!r}")
            reason = "The screen couldn't be captured. Check the app's Screen Recording permission." \
                if sys.platform == "darwin" else "The screen couldn't be captured."
        with self._lock:
            if stop.is_set():
                return
            self._times.update(found, self._clock())
            self._state, self._reason = ("unreadable" if found is None else "reading"), reason

    def _run(self, stop):
        reader = None
        while not stop.is_set():
            started = time.monotonic()
            try:
                if reader is None or not reader.current():
                    reader = self._makeReader()
            except Exception as error:
                terminal.warn(f"Boost Tracker could not start: {error!r}")
                with self._lock:
                    if not stop.is_set():
                        stop.set()
                        self._state, self._reason = "off", f"The buff reader couldn't start: {error}"
                return
            self.readOnce(reader, stop)
            stop.wait(max(0.1, READ_SECONDS - (time.monotonic() - started)))
