"""Read the buffs that hotbar buff triggers and buff warnings watch.

Star passives build up in the passive bar above the hotbar. The star runs once its icon leaves that
bar, so a star counts as running for a while after its icon was last seen. Super Smoothie, Precision,
Combo Buff and Gummyballer sit in the top buff bar, and Glitter shows as the field's boost tile there.

Icons are 1x crops matched pixel by pixel within a per-channel tolerance, so they only work where the
screen draws at 1x: Windows at 100% scale and non-Retina Macs. A Retina screen has no icons yet.
"""
import os
import sys
import time

import numpy as np
from PIL import Image

from modules.screen.screenshot import mssScreenshotNP

ICON_FOLDER = "./images/buff_watch"

# Passive bar icons. rows bounds the icon's top row in the passive bar; None searches all of it.
# variation is the per-channel tolerance. limit is the most stacks the passive shows.
PASSIVES = {
    "scorching_star": {"rows": (11, 16), "variation": 30, "limit": 30},
    "pop_star": {"rows": (7, 19), "variation": 30, "limit": 30},
    "gummy_star": {"rows": (10, 17), "variation": 30, "limit": 75},
    "star_shower": {"rows": (6, 19), "variation": 30, "limit": 40},
    "x_flame": {"rows": (9, 18), "variation": 30, "limit": 25},
    "gummy_morph": {"rows": (7, 14), "variation": 30, "limit": 30},
    "coconut_combo": {"rows": None, "variation": 30, "limit": 40},
}

# How long each passive's effect runs after its icon leaves the bar, in seconds
PASSIVE_RUN_SECONDS = {
    "scorching_star": 45,
    "pop_star": 45,
    "gummy_star": 45,
    "star_shower": 45,
    "x_flame": 10,
    "gummy_morph": 10,
    "coconut_combo": 10,
}

# Timed buffs in the top bar. direction is findIcon's. The icon crop is the tile's bottom row. Time left is read from how far
# up the tile its colour still reaches: column x_offset from the icon, each row matched against its
# own colour (row_colours, top row first) or against any of colours.
TIMED_BUFFS = {
    "super_smoothie": {
        "rows": (30, 50), "variation": 4, "direction": 2, "seconds": 1200, "x_offset": 26,
        "row_colours": [0xFEC650] * 13 + [
            0x8B7037, 0x625C4F, 0xD2D3C1, 0xE6E7D4, 0xD5D2C3, 0xC2BBAF, 0xA69E93, 0x696457, 0x554F43,
            0x585141, 0x585141, 0x5C5445, 0x6B6456, 0xA69E92, 0xC1B9AD, 0xC9C4B6, 0xA3A18F, 0x574E3A,
            0xCB9F42] + [0xFEC650] * 6,
    },
    "precision": {
        "rows": (0, 50), "variation": 5, "direction": 6, "seconds": 60, "x_offset": -1,
        "row_colours": [0x8F4EB4] * 5 + [
            0x8E4EB3, 0x8B4CAF, 0x6E3C8A, 0x34223F, 0x231B27, 0x251B2A, 0x3A2545, 0x784297, 0x8C4CB0,
        ] + [0x8F4EB4] * 24,
    },
    "combo_buff": {
        "rows": (40, 47), "variation": 5, "direction": 6, "seconds": 30, "x_offset": -3,
        "colours": [0x88633E, 0x854C30, 0xAE2317, 0xAE2216, 0x9D3321, 0x835535, 0x86613D],
    },
}

# On/off buffs in the top bar
TOP_BUFFS = {
    "gummy_baller": {"rows": None, "variation": 35},
}

# Field boost tiles for Glitter, by the stack count they show. variation is (no or x1 stack, x3 stack).
GLITTER_VARIANTS = (3, 1, 0)
GLITTER_VARIATION = {
    "sunflower": (45, 50), "strawberry": (45, 50), "pine_tree": (45, 50),
    "pineapple": (48, 50), "pumpkin": (48, 50), "rose": (48, 50), "mountain_top": (48, 50),
    "coconut": (48, 50), "pepper": (48, 50), "cactus": (50, 50),
}
GLITTER_DEFAULT_VARIATION = (35, 50)

TRIGGER_BUFFS = ("scorching_star", "pop_star", "gummy_star", "star_shower", "x_flame", "coconut_combo",
                 "gummy_baller", "gummy_morph")
DIGIT_VARIATION = 6


def _loadIcon(path):
    """An icon as (BGR int16 pixels, mask of the pixels that must match), or None when there is no file."""
    if not os.path.exists(path):
        return None
    img = np.asarray(Image.open(path).convert("RGBA"))
    return img[:, :, 2::-1].astype(np.int16), img[:, :, 3] > 0


def findIcon(frame, icon, variation, rows=None, direction=1):
    """Where icon sits in frame, as (x, y) of its top left, or None.

    Every opaque icon pixel must be within variation of the frame on each channel. rows bounds the
    icon's top row. direction picks which match comes first: 1 the top row then left, 2 the bottom row
    then left, 6 the left column then bottom."""
    pixels, mask = icon
    h, w = mask.shape
    frameH, frameW = frame.shape[:2]
    top, bottom = (0, frameH - h) if rows is None else (max(0, rows[0]), min(frameH - h, rows[1]))
    if bottom < top or frameW < w:
        return None
    area = frame[top:bottom + h, :, :3].astype(np.int16)
    ok = np.ones((bottom - top + 1, frameW - w + 1), dtype=bool)
    for dy, dx in zip(*np.nonzero(mask)):
        diff = np.abs(area[dy:dy + ok.shape[0], dx:dx + ok.shape[1]] - pixels[dy, dx])
        ok &= (diff <= variation).all(axis=2)
        if not ok.any():
            return None
    ys, xs = np.nonzero(ok)
    if direction == 2:
        i = np.lexsort((xs, -ys))[0]
    elif direction == 6:
        i = np.lexsort((-ys, xs))[0]
    else:
        i = 0
    return int(xs[i]), int(ys[i] + top)


def colourMatches(pixel, colour, tolerance):
    b, g, r = (int(c) for c in pixel[:3])
    return (abs(r - (colour >> 16 & 255)) <= tolerance and abs(g - (colour >> 8 & 255)) <= tolerance
            and abs(b - (colour & 255)) <= tolerance)


def fillPercent(frame, icon, buff):
    """How much of a timed buff is left, 0 to 100, from its tile in the top bar."""
    x, y = icon
    spec = TIMED_BUFFS[buff]
    column = x + spec["x_offset"]
    if not 0 <= column < frame.shape[1]:
        return 0.0
    if "row_colours" in spec:
        colours = spec["row_colours"]
        tileTop = y - (len(colours) - 1)
        height = len(colours) - 1
        matches = lambda row: 0 <= tileTop + row < frame.shape[0] and colourMatches(frame[tileTop + row, column], colours[row], 1)
        row = len(colours) - 1
        lowest = y
        while row >= max(0, -tileTop):
            if matches(row):
                lowest, row = tileTop + row, row - 1
            elif row > 0 and matches(row - 1):
                # one odd row in a column of matching ones is a stray pixel
                lowest, row = tileTop + row - 1, row - 2
            else:
                break
    else:
        colours = spec["colours"]
        height = 37
        tileTop = max(0, y - height)
        matches = lambda yy: any(colourMatches(frame[yy, column], c, 0) for c in colours)
        lowest, yy = y, y
        while yy >= tileTop:
            if matches(yy):
                lowest, yy = yy, yy - 1
            elif yy > tileTop and matches(yy - 1):
                lowest, yy = yy - 1, yy - 2
            else:
                break
    return min(100.0, (y - lowest) / height * 100)


def _windowsScaleIs100():
    """False on Windows when the window in front, which is Roblox when it is read, is not at 100% scale,
    where the 1x icons would not match. A scale that can't be read counts as not 100%."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        user32 = ctypes.windll.user32
        window = user32.GetForegroundWindow()
        return (user32.GetDpiForWindow(window) if window else user32.GetDpiForSystem()) == 96
    except Exception:
        return False


class BuffWatch:
    """Reads the watched buffs from the Roblox window and keeps the state triggers and warnings use."""

    def __init__(self, robloxWindow):
        self.robloxWindow = robloxWindow
        folder = lambda kind, name: f"{ICON_FOLDER}/{kind}/{name}-{robloxWindow.display_type}.png"
        self.passiveIcons = {k: _loadIcon(folder("passives", k)) for k in PASSIVES}
        self.topIcons = {k: _loadIcon(folder("top", k)) for k in list(TIMED_BUFFS) + list(TOP_BUFFS)}
        self.digits = {d: _loadIcon(folder("digits", d)) for d in range(10)}
        self._folder = folder
        self._glitterIcons = {}
        # when each passive's icon was last seen, and the stacks it showed
        self.passiveSeen = {}
        self.passiveStacks = {}
        # recent fill readings for each timed buff, to steady its time left
        self._fills = {}

    def supports(self, buff):
        if not _windowsScaleIs100():
            return False
        if buff == "glitter":
            return os.path.exists(self._folder("field_boosts", "pine_tree_0"))
        if buff in PASSIVES:
            return self.passiveIcons[buff] is not None
        return self.topIcons.get(buff) is not None

    def captureTop(self):
        w = self.robloxWindow
        return mssScreenshotNP(w.mx, w.my + w.yOffset + 30, w.mw, 50)

    def capturePassives(self):
        w = self.robloxWindow
        return mssScreenshotNP(w.mx + w.mw // 2 - 257, w.my + w.mh - 142, 517, 36)

    def _readPassiveStacks(self, frame, iconX):
        """The stack count printed on a passive, or 0 when none is read."""
        slot = iconX // 40
        area = frame[20:35, slot * 40 + 8:slot * 40 + 39]
        found = []
        # wide digits first, so a 1 inside another digit's stroke is not read as well
        for digit, icon in sorted(self.digits.items(), key=lambda kv: -(kv[1][1].sum() if kv[1] else 0)):
            if icon is None:
                continue
            h, w = icon[1].shape
            x = 0
            while x <= area.shape[1] - w:
                hit = findIcon(area[:, x:], icon, DIGIT_VARIATION, direction=6)
                if not hit:
                    break
                hx = x + hit[0]
                if not any(hx < fx + fw and fx < hx + w for fx, fw, _ in found):
                    found.append((hx, w, digit))
                x = hx + 1
        if not found:
            return 0
        return int("".join(str(d) for _, _, d in sorted(found)))

    def readPassives(self, buffs, now=None, frame=None):
        """Update what the passive bar shows for buffs. Returns {buff: stacks or None when not shown}."""
        now = time.monotonic() if now is None else now
        buffs = [b for b in buffs if b in PASSIVES and self.passiveIcons.get(b) is not None]
        if not buffs:
            return {}
        if frame is None:
            frame = self.capturePassives()
        shown = {}
        for buff in buffs:
            spec = PASSIVES[buff]
            hit = findIcon(frame, self.passiveIcons[buff], spec["variation"], spec["rows"])
            if not hit:
                shown[buff] = None
                continue
            stacks = self._readPassiveStacks(frame, hit[0])
            limit = spec["limit"]
            if stacks > limit:
                # a stray mark read as an extra digit
                stacks = stacks // 10 if 0 < stacks // 10 <= limit else limit
            self.passiveSeen[buff] = now
            self.passiveStacks[buff] = stacks
            shown[buff] = stacks
        return shown

    def passiveRunning(self, buff, shown, now=None):
        """A passive is running once its icon has left the bar, for its run time after it was last seen."""
        now = time.monotonic() if now is None else now
        if shown is not None:
            return False
        seen = self.passiveSeen.get(buff)
        return seen is not None and now - seen <= PASSIVE_RUN_SECONDS[buff]

    def readTop(self, buffs, frame=None):
        """{buff: seconds left (timed buffs), True (on/off buffs) or None when not shown}."""
        buffs = [b for b in buffs if self.topIcons.get(b) is not None]
        if not buffs:
            return {}
        if frame is None:
            frame = self.captureTop()
        out = {}
        for buff in buffs:
            if buff in TIMED_BUFFS:
                spec = TIMED_BUFFS[buff]
                hit = findIcon(frame, self.topIcons[buff], spec["variation"], spec["rows"], spec["direction"])
                if not hit:
                    self._fills.pop(buff, None)
                    out[buff] = None
                    continue
                out[buff] = self._steadyFill(buff, fillPercent(frame, hit, buff)) / 100 * spec["seconds"]
            else:
                spec = TOP_BUFFS[buff]
                out[buff] = True if findIcon(frame, self.topIcons[buff], spec["variation"], spec["rows"], 6) else None
        return out

    def _steadyFill(self, buff, percent):
        """The mean of the largest group of recent readings that agree within 5%, so one bad read is ignored."""
        readings = self._fills.setdefault(buff, [])
        if percent <= 2 and readings and readings[-1] > 10:
            # a sudden empty column is a missed read. A buff that has counted down to the end reads low gradually.
            percent = readings[-1]
        readings.append(percent)
        del readings[:-6]
        best = max(([r for r in readings if abs(r - x) <= 5] for x in readings), key=len)
        return sum(best) / len(best)

    def glitterShown(self, field, frame=None):
        """Whether field shows a field boost tile in the top bar."""
        field = str(field).strip().lower().replace(" ", "_")
        if frame is None:
            frame = self.captureTop()
        variation = GLITTER_VARIATION.get(field, GLITTER_DEFAULT_VARIATION)
        for variant in GLITTER_VARIANTS:
            key = f"{field}_{variant}"
            if key not in self._glitterIcons:
                self._glitterIcons[key] = _loadIcon(self._folder("field_boosts", key))
            icon = self._glitterIcons[key]
            if icon is not None and findIcon(frame, icon, variation[1] if variant == 3 else variation[0]):
                return True
        return False
