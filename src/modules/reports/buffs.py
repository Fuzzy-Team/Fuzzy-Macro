"""Read buff stacks and nectar levels from the screen, plus the buff lists reports track."""
import ast
import hashlib
import os
import re
from collections import OrderedDict
from threading import Lock
import cv2
import numpy as np
import time
from PIL import Image, ImageOps
from modules.logging import terminal
from modules.misc import appManager
from modules.misc.imageManipulation import adjustImage
from modules.misc.red_ai import star_running
from modules.screen.imageSearch import locateTransparentImage
from modules.screen.ocr import ocrRead
from modules.screen import ocr, virtual_display, windows_scale
from modules.screen.robloxWindow import RobloxWindowBounds
from modules.screen.screenshot import mssScreenshotNP
from modules.screen.template_loader import read_image


NATRO_BUFF_CHARACTER_TEMPLATES = {
    0: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAKCAAAAAC2kKDSAAAAAnRSTlMAAHaTzTgAAAA9SURBVHgBATIAzf8BAADzAAAA8wAAAAAAAAAA8wAAAAIAAAAAAgAAAAACAAAAAAAAAAAAAADzAAABAADzAIAxBMg7bpCUAAAAAElFTkSuQmCC",
    1: "iVBORw0KGgoAAAANSUhEUgAAAAIAAAAMCAAAAABt1zOIAAAAAnRSTlMAAHaTzTgAAAACYktHRAD/h4/MvwAAABZJREFUeAFjYPjM+JmBgeEzEwMDLgQAWo0C7U3u8hAAAAAASUVORK5CYII=",
    2: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAALCAAAAAB9zHN3AAAAAnRSTlMAAHaTzTgAAABCSURBVHgBATcAyP8BAPMAAADzAAAAAAAAAAAAAAAAAAAAAAAAAAAAAPMAAADzAAAA8wAAAPMAAAAB8wAAAAIAAAAAtc8GqohTl5oAAAAASUVORK5CYII=",
    3: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAKCAAAAAC2kKDSAAAAAnRSTlMAAHaTzTgAAAA9SURBVHgBATIAzf8BAPMAAAAAAAAAAAAAAAAAAAAAAAAAAADzAAAAAAAAAAAAAAAAAAAAAPMAAAABAPMAAFILA8/B68+8AAAAAElFTkSuQmCC",
    4: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAGCAAAAADBUmCpAAAAAnRSTlMAAHaTzTgAAAApSURBVHgBAR4A4f8AAAAA8wAAAAAAAAAA8wAAAPMAAALzAAAAAfMAAABBtgTDARckPAAAAABJRU5ErkJggg==",
    5: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAALCAAAAAB9zHN3AAAAAnRSTlMAAHaTzTgAAABCSURBVHgBATcAyP8B8wAAAAIAAAAAAPMAAAACAAAAAAHzAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHzAAAAgmID1KbRt+YAAAAASUVORK5CYII=",
    6: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAJCAAAAAAwBNJ8AAAAAnRSTlMAAHaTzTgAAAA4SURBVHgBAS0A0v8AAAAA8wAAAPMAAADzAAACAAAAAAEA8wAAAPPzAAAA8wAAAAAA8wAAAQAA8wC5oAiQ09KYngAAAABJRU5ErkJggg==",
    7: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAMCAAAAABgyUPPAAAAAnRSTlMAAHaTzTgAAABHSURBVHgBATwAw/8B8wAAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8wIAAAAAAgAAAABDdgHu70cIeQAAAABJRU5ErkJggg==",
    8: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAKCAAAAAC2kKDSAAAAAnRSTlMAAHaTzTgAAAA9SURBVHgBATIAzf8BAADzAAAA8wAAAgAAAAABAPMAAAEAAPMAAADzAAAAAAAAAADzAAAAAADzAAABAADzALv5B59oKTe0AAAAAElFTkSuQmCC",
    9: "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAKCAAAAAC2kKDSAAAAAnRSTlMAAHaTzTgAAAA9SURBVHgBATIAzf8BAADzAAAA8wAAAPMAAAAAAPMAAAEAAPMAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA87TcBbXcfy3eAAAAAElFTkSuQmCC",
}


# Uptime buff rendering config
# key → (chart_type, max_y, color_or_colors, asset_name)
# chart_type: "stackable" | "binary" | "multi"
# "multi": combined row — color_or_colors is list of (data_key, rgb)
BUFF_RENDER_CONFIG = {
    "boost":         ("multi",     10,  [("blue_boost",(77,147,193)),("red_boost",(200,90,80)),("white_boost",(220,220,220))], "boost_buff"),
    "pine_tree_boost":   ("stackable", 4, (34,  139, 34),  "pine_tree_boost_buff"),
    "bamboo_boost":      ("stackable", 4, (120, 200, 80),  "bamboo_boost_buff"),
    "blue_flower_boost": ("stackable", 4, (60,  100, 255), "blue_flower_boost_buff"),
    "haste":         ("stackable", 10,  (210, 210, 210), "haste_buff"),
    "focus":         ("stackable", 10,  (30,  191, 5),   "focus_buff"),
    "bomb_combo":    ("stackable", 10,  (160, 160, 160), "bomb_combo_buff"),
    "balloon_aura":  ("stackable", 10,  (50,  80,  200), "balloon_aura_buff"),
    "inspire":       ("stackable", 50,  (195, 191, 18),  "inspire_buff"),
    "reindeerfetch": ("stackable", 10,  (204, 44,  44),  "reindeerfetch_buff"),
    "wealth_clock":  ("stackable", 5,   (255, 215, 0),   "wealth_clock_buff"),
    "tide_blessing": ("stackable", 1.2, (91,  211, 255), "tide_blessing_buff"),
    "mondo":         ("stackable", 10,  (128, 255, 0),   "mondo_buff"),
    "blessing":      ("stackable", 100, (204, 68,  255), "blessing_buff"),
    "bloat":         ("stackable", 6,   (208, 208, 208), "bloat_buff"),
    "honey_mark":    ("stackable", 3,   (255, 209, 25),  "honey_mark_buff"),
    "pollen_mark":   ("stackable", 3,   (255, 233, 148), "pollen_mark_buff"),
    "melody":        ("binary",    1,   (200, 200, 200), "melody_buff"),
    "bear":          ("binary",    1,   (115, 71,  40),  "bear_buff"),
    "baby_love":     ("binary",    1,   (112, 181, 195), "baby_love_buff"),
    "jb_share":      ("binary",    1,   (249, 204, 255), "jb_share_buff"),
    "festive_mark":  ("binary",    1,   (200, 67,  53),  "festive_mark_buff"),
    "popstar":       ("binary",    1,   (0,   150, 255), "popstar_buff"),
    "scorching_star": ("binary",   1,   (255, 52,  0),   "scorching_star_buff"),
    "gummy_star":    ("binary",    1,   (241, 145, 255), "gummy_star_buff"),
    "guiding":       ("binary",    1,   (255, 255, 128), "guiding_buff"),
    "precision":     ("stackable", 10,  (143, 78,  180), "precision_buff"),
    "precise_mark":  ("stackable", 3,   (253, 102, 52),  "precise_mark_buff"),
    "flame_heat":    ("stackable", 2,   (248, 200, 9),   "flame_heat_buff"),
    "dark_heat":     ("stackable", 100, (219, 8,   18),  "dark_heat_buff"),
    "flame_fuel":    ("binary",    1,   (207, 32,  19),  "flame_fuel_buff"),
    "puppy_love":    ("binary",    1,   (251, 220, 135), "puppy_love_buff"),
    "festive_blessing": ("binary", 1,   (23,  181, 45),  "festive_blessing_buff"),
    "beesmas_cheer": ("binary",    1,   (23,  181, 45),  "beesmas_cheer_buff"),
}


# The usual most stacks of each recorded uptime series, without hive combos.
UPTIME_BUFF_MAX_VALUES = {
    dataKey: maxY
    for key, (chartType, maxY, colorInfo, _) in BUFF_RENDER_CONFIG.items()
    for dataKey in ([k for k, _ in colorInfo] if chartType == "multi" else [key])
}


# Stacks that hive combos can add on top of the usual cap, with every combo for that buff active at once.
# Colour boosts share Limit Breakers (+1) and Bet It All On Boosts (+3).
HIVE_COMBO_EXTRA_STACKS = {
    "red_boost": 6,    # + The Radicals (+1), Red Faction (+1)
    "blue_boost": 5,   # + The Non-Chalanters (+1)
    "white_boost": 4,
    "focus": 3,        # Locked In (+1), Fleeting Focus (+2)
    "haste": 2,        # The Sprinters
    "bomb_combo": 1,   # Detonation Team
    "pine_tree_boost": 1, "bamboo_boost": 1, "blue_flower_boost": 1,  # Fertile Fields
    "honey_mark": 2, "pollen_mark": 2,  # Fleeting Marks
}


def capUptimeStacks(key, value):
    """The stacks to record for a reading. More than hive combos allow is a misread, so it counts as the usual cap."""
    cap = UPTIME_BUFF_MAX_VALUES.get(key)
    if cap is None or value <= cap + HIVE_COMBO_EXTRA_STACKS.get(key, 0):
        return value
    return cap


def uptimeChartMax(key, seriesList):
    """Top of a buff's chart: its usual cap, or the highest recorded stack when a hive combo raised it."""
    return max([BUFF_RENDER_CONFIG[key][1], *(value or 0 for series in seriesList for value in series or [])])


# Names shown on report cards
BUFF_LABELS = {
    "boost": "Boost", "pine_tree_boost": "Pine Tree Boost", "bamboo_boost": "Bamboo Boost",
    "blue_flower_boost": "Blue Flower Boost", "haste": "Haste", "focus": "Focus", "bomb_combo": "Bomb Combo",
    "balloon_aura": "Balloon Aura", "inspire": "Inspire", "reindeerfetch": "Reindeer Fetch",
    "honey_mark": "Honey Mark", "pollen_mark": "Pollen Mark", "festive_mark": "Festive Mark", "popstar": "Pop Star",
    "scorching_star": "Scorching Star", "gummy_star": "Gummy Star", "melody": "Melody", "bear": "Bear Morph",
    "baby_love": "Baby Love", "jb_share": "Jelly Bean Share", "guiding": "Guiding Star", "mondo": "Mondo Chick",
    "blessing": "Balloon Blessing", "bloat": "Bloat", "tide_blessing": "Tide Blessing", "wealth_clock": "Wealth Clock",
    "precision": "Precision", "precise_mark": "Precise Mark", "flame_heat": "Flame Heat", "dark_heat": "Dark Heat",
    "flame_fuel": "Flame Fuel",
    "puppy_love": "Puppy Love", "festive_blessing": "Festive Blessing", "beesmas_cheer": "Beesmas Cheer",
    "science_enhancement": "Science Enhancement",
}


# Uptime rows for the per-field boost tiles on the buff bar. Each is found by its field icon (the row's asset)
# and charts the stack count shown on that tile.
FIELD_BOOST_BUFFS = ("pine_tree_boost", "bamboo_boost", "blue_flower_boost")


# Asset names for hourly snapshot buffs (point-in-time, shown in sidebar grid)
HOURLY_BUFF_ASSETS = {
    "tabby_love":    "tabby_love_buff",
    "polar_power":   "polar_power_buff",
    "wealth_clock":  "wealth_clock_buff",
    "blessing":      "blessing_buff",
    "bloat":         "bloat_buff",
    "tide_blessing": "tide_blessing_buff",
    "mondo":         "mondo_buff",
    "science_enhancement": "science_enhancement_buff",
}


HOURLY_BUFF_OCR_MAX_VALUES = {
    "tabby_love": 1000,
    "wealth_clock": 5,
    "blessing": 100,
    "bloat": 6,
    "tide_blessing": 1.2,
    "mondo": 10,
    "science_enhancement": 35,
}


# Uptime rows found by their buff bar icon instead of a colour.
ICON_UPTIME_BUFFS = ("mondo", "wealth_clock")


# Grayscale matching ignores contrast, so at 1x a faded copy of the Tabby icon and dark blobs on a bright
# background score as high as the real tile. These two have 1x icons that are matched in colour instead.
COLOUR_MATCHED_BUFFS = ("tabby_love", "blessing")


# Buff tiles are 38px wide at 1x and sit side by side from the left edge of the buff bar.
BUFF_TILE_WIDTH = 38

# Buffs with a low cap, whose counts are read by matching the digits. The text reader takes a 9 for a 6, a 2 for
# a 7 and often finds nothing at all, which counts as one stack.
DIGIT_MATCHED_BUFFS = ("focus", "bomb_combo", "balloon_aura")

# Buffs found by the colour along the bottom of their tile, which is the last part to drain: key -> RGB.
# Bomb Combo's dark colour is also in Melody's note and in the scenery, so only the bottom of a tile counts.
TILE_FILL_COLORS = {
    "bomb_combo": 0x272727,
    "puppy_love": 0xfbdc87,
    "festive_blessing": 0x17b52d,
    "beesmas_cheer": 0x17b52d,
    "science_enhancement": 0xf4a90d,
    # the purple of the images/buffs/precision_*.png crops
    "precision": 0x8f4eb4,
}

# Stacks shown with a decimal point. Their crops are left wide: a narrower strip can make the reader
# lose the point (x1.32 read as 21, then repaired to 2.1).
DECIMAL_STACK_BUFFS = ("bloat", "tide_blessing")


# Ordered main/important buffs first, situational ones last (shown top-to-bottom in the grid)
MAX_UPTIME_BUFF_OPTIONS = 16


DEFAULT_UPTIME_BUFFS = [
    "boost", "haste", "focus", "bomb_combo", "balloon_aura",
    "inspire", "reindeerfetch", "honey_mark", "pollen_mark",
    "festive_mark", "popstar", "melody", "bear", "baby_love",
    "jb_share", "guiding", "mondo", "blessing", "bloat",
    "tide_blessing", "wealth_clock",
]


def normalizeUptimeBuffSelection(rawBuffs, fallback=None):
    fallback = fallback if fallback is not None else DEFAULT_UPTIME_BUFFS
    if rawBuffs is None or rawBuffs == "":
        rawBuffs = fallback
    if isinstance(rawBuffs, str):
        rawBuffs = rawBuffs.strip()
        if not rawBuffs:
            rawBuffs = fallback
        else:
            rawBuffs = [b.strip() for b in rawBuffs.split(",") if b.strip()]
    normalized = []
    seen = set()
    for buff in rawBuffs or []:
        key = str(buff).strip().lower().replace(" ", "_")
        if key in BUFF_RENDER_CONFIG and key not in seen:
            normalized.append(key)
            seen.add(key)
    return normalized or list(fallback)


def expandUptimeBuffDataKeys(buffList):
    return [dataKey for key in normalizeUptimeBuffSelection(buffList) for dataKey in
            ([name for name, _ in BUFF_RENDER_CONFIG[key][2]] if BUFF_RENDER_CONFIG[key][0] == "multi" else [key])]


DEFAULT_HOURLY_BUFFS = [
    "tabby_love", "polar_power", "wealth_clock", "blessing", "bloat",
]


MAX_HOURLY_BUFF_OPTIONS = 5


def normalizeHourlyBuffSelection(rawBuffs, fallback=None):
    fallback = fallback if fallback is not None else DEFAULT_HOURLY_BUFFS
    if rawBuffs is None or rawBuffs == "":
        rawBuffs = fallback
    if isinstance(rawBuffs, str):
        rawBuffs = rawBuffs.strip()
        if not rawBuffs:
            rawBuffs = fallback
        else:
            try:
                parsed = ast.literal_eval(rawBuffs)
                rawBuffs = parsed if isinstance(parsed, (list, tuple)) else rawBuffs
            except (ValueError, SyntaxError):
                pass
            if isinstance(rawBuffs, str):
                rawBuffs = [b.strip() for b in rawBuffs.split(",") if b.strip()]
    normalized = []
    seen = set()
    for buff in rawBuffs or []:
        key = str(buff).strip().lower().replace(" ", "_")
        if key in HOURLY_BUFF_ASSETS and key not in seen:
            normalized.append(key)
            seen.add(key)
        if len(normalized) >= MAX_HOURLY_BUFF_OPTIONS:
            break
    return normalized or list(fallback)


# Pixel-colour detection for buffs on the buff bar: key -> [colour (ARGB), minimum blob size].
UPTIME_BUFF_COLORS = {
    "baby_love":    [0xff8de4f3, (5, 1)],
    # wider than the digits on other buffs, which are nearly the same white
    "haste":        [0xfff0f0f0, (20, 1)],
    "melody":       [0xff242424, (3, 2)],
    "focus":        [0xff22ff06, (5, 1)],
    "bomb_combo":   [0xff272727, (5, 1)],
    "balloon_aura": [0xfffafd38, (5, 1)],
    "boost":        [0xff90ff8e, (5, 1)],
    "blue_boost":   [0xff56a4e4, (4, 2)],
    "red_boost":    [0xffe46156, (4, 2)],
    "inspire":      [0xfff4ef14, (5, 1)],
    "reindeerfetch":[0xffcc2c2c, (5, 1)],
    "wealth_clock": [0xffe2ac35, (5, 1)],
    "tide_blessing":[0xff91c2fd, (5, 1)],
    "mondo":        [0xff80ff00, (5, 1)],
    "blessing":     [0xffc8ca3c, (5, 1)],
    "bloat":        [0xff4880cc, (4, 1)],
    "honey_mark":   [0xffffd119, (5, 1)],
    "pollen_mark":  [0xffffe994, (5, 1)],
    "jb_share":     [0xfff9ccff, (5, 1)],
    "festive_mark": [0xffc84335, (5, 1)],
    "popstar":      [0xff0096ff, (5, 1)],
    "scorching_star": [0xffff3400, (5, 1)],
    "gummy_star":   [0xfff191ff, (5, 1)],
    "guiding":      [0xffffff80, (5, 1)],
    **{key: [0xff000000 | TILE_FILL_COLORS[key], (5, 1)] for key in ("puppy_love", "festive_blessing", "beesmas_cheer")},
}


# The in-game buff icons are sampled from a very small strip, and their
# edge pixels vary with display scale, bloom, and background overlap.
UPTIME_BUFF_COLOR_VARIATIONS = {
    "baby_love": 8,
    "haste": 8,
    "melody": 5,
    "focus": 6,
    "bomb_combo": 5,
    "balloon_aura": 8,
    "boost": 8,
    "blue_boost": 8,
    "red_boost": 8,
    "inspire": 8,
    "reindeerfetch": 8,
    "wealth_clock": 10,
    "tide_blessing": 10,
    "mondo": 10,
    "blessing": 10,
    "bloat": 10,
    "honey_mark": 8,
    "pollen_mark": 8,
    "jb_share": 8,
    "festive_mark": 8,
    "popstar": 8,
    "scorching_star": 30,
    "gummy_star": 30,
    "guiding": 8,
}


# Uptime rows found by their whole tile, because their colours alone aren't unique (Dark Heat and Precision are the
# same purple): key -> (background, picture on it, how much of the tile the picture covers at least).
TILE_UPTIME_BUFFS = {
    "precision":    (0x8f4eb4, 0x201a24, 0.1),
    "dark_heat":    (0x8f4eb4, 0xdb0812, 0.1),
    "flame_heat":   (0xe81a06, 0xf8c809, 0.1),
    "flame_fuel":   (0xb72a18, 0x241614, 0.1),
    "precise_mark": (0xe7e7e7, 0xfd6634, 0.08),
}


# Buffs a hotbar slot can wait for before it is used. Each is read by its colour on the buff bar.
HOTBAR_BUFF_CONDITIONS = ("scorching_star", "gummy_star", "popstar")


def normalizeHotbarBuffConditions(raw):
    """The known conditions in a saved list, in HOTBAR_BUFF_CONDITIONS order. Anything else means none."""
    selected = raw if isinstance(raw, (list, tuple)) else []
    return [key for key in HOTBAR_BUFF_CONDITIONS if key in selected]


_blessingMaskCache = {}


def _loadBlessingMask():
    maskPath = os.path.abspath("./images/buffs/blessingmask-windows.png")
    cached = _blessingMaskCache.get(maskPath)
    if cached is not None:
        return cached
    mask = read_image(maskPath, cv2.IMREAD_COLOR)
    if mask is None:
        return None
    balloon, surround, notch = (mask[:, :, channel] > 127 for channel in range(3))
    entry = (
        balloon,
        surround,
        notch,
        balloon.astype(np.float32),
        surround.astype(np.float32),
        float(balloon.sum()),
        float(surround.sum()),
    )
    _blessingMaskCache[maskPath] = entry
    return entry


class BuffDetector():
    def __init__(self, robloxWindow: RobloxWindowBounds):

        self.robloxWindow = robloxWindow

        self.buffSize = 76 if self.robloxWindow.isRetina else 39

        self.nectars = {
            "comforting": [[np.array([0, 150, 63]), np.array([20, 155, 70])], (-2,0)],
            "invigorating": [[np.array([0, 128, 95]), np.array([180, 132, 101])], (-2,4)],
            "motivating": [[np.array([160, 150, 63]), np.array([170, 155, 70])], (-2,-2)],
            "refreshing": [[np.array([50, 144, 70]), np.array([70, 151, 75])], (-2,2)],
            "satisfying": [[np.array([130, 163, 36]), np.array([140, 168, 40])], (-2,0)]
        }
        self._preprocessedTileCache = OrderedDict()
        self._preprocessedTileCacheMax = 128
        self._tileCacheLock = Lock()
        # Text already read from an image, by the image's hash. The same few stack counts keep coming back.
        self._readTexts = OrderedDict()
        self._readTextsMax = 512
        self._digitReader = None

    def _tileCacheKey(self, kind, bgrImg, *params):
        return (kind, params, bgrImg.shape, bgrImg.dtype.str, bgrImg.tobytes())

    def _getCachedTile(self, key):
        with self._tileCacheLock:
            cached = self._preprocessedTileCache.get(key)
            if cached is not None:
                self._preprocessedTileCache.move_to_end(key)
            return cached

    def _putCachedTile(self, key, value):
        with self._tileCacheLock:
            self._preprocessedTileCache[key] = value
            self._preprocessedTileCache.move_to_end(key)
            if len(self._preprocessedTileCache) > self._preprocessedTileCacheMax:
                self._preprocessedTileCache.popitem(last=False)

    def _readText(self, img, blankReads=None):
        """The text in a mask. An identical mask is not read twice, because reading is the slow part.

        Apple Vision also returns no text when it fails, which must not stick to the image, so its
        blank reads are only remembered in blankReads, which lasts for one tile."""
        key = (img.size, img.mode, hashlib.sha1(img.tobytes()).digest())
        if blankReads is not None and key in blankReads:
            return ""
        with self._tileCacheLock:
            text = self._readTexts.get(key)
            if text is not None:
                self._readTexts.move_to_end(key)
                return text
        text = "".join(line[1][0] for line in ocrRead(img))
        if text or ocr.ocrLib != "ocrmac":
            with self._tileCacheLock:
                self._readTexts[key] = text
                if len(self._readTexts) > self._readTextsMax:
                    self._readTexts.popitem(last=False)
        elif blankReads is not None:
            blankReads.add(key)
        return text

    def _readDigits(self, screen, tileLeft):
        """A DIGIT_MATCHED_BUFFS count, or None to leave it to the text reader."""
        if self._digitReader is None:
            # imported here because it imports from this module
            from modules.submacros.hasteCompensation import HasteCompensationRevamped
            self._digitReader = HasteCompensationRevamped(self.robloxWindow, 0)
        return self._digitReader.readStackCount(screen, tileLeft)

    def _scaledStack(self, screen, iconX, buff):
        if buff not in ("tabby_love", "polar_power", "blessing", "bloat", "inspire") or windows_scale.current() == 1:
            return None
        from modules.submacros.hasteCompensation import scaledDigits
        left = int(iconX) // BUFF_TILE_WIDTH * BUFF_TILE_WIDTH
        # Long counts use a smaller font. Enlarge before thresholding to keep narrow ones
        # intact, then fit each digit to its own outline instead of assuming a fixed height.
        tile = screen[24:44, left:left+43, :3]
        if not tile.size:
            return None
        gray = cv2.resize(tile.min(axis=2), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        _, _, stats, _ = cv2.connectedComponentsWithStats((gray >= 150).astype(np.uint8))
        digits = []
        for x, y, w, h, area in stats[1:]:
            if not (19 <= h <= 40 and 4 <= w <= 30 and 38 <= y+h <= 54 and area >= 35 and x >= 6 and x+w <= 124):
                continue
            if w < 0.39 * h:
                value = 1
            else:
                part = gray[y:y+h, x:x+w]
                scores = [cv2.matchTemplate(part, cv2.resize(mask, (w, h)), cv2.TM_CCOEFF_NORMED).item()
                          for mask in scaledDigits()]
                if max(scores) < 0.5:  # including the leading x
                    continue
                value = int(np.argmax(scores))
            digits.append((x, x+w, str(value)))
        digits.sort()
        if not digits or digits[-1][1] < 96:
            return None
        text = ''.join(digit for _, _, digit in digits)
        if buff == "bloat":
            if len(text) not in (2, 3):
                return None
            text = text[0] + "." + text[1:]
        elif len(text) < 2 or text.startswith("0"):
            return None
        if 1 < float(text) <= HOURLY_BUFF_OCR_MAX_VALUES.get(buff, 50 if buff == "inspire" else 9999):
            return text
        return None

    def _readEnlargedCount(self, tile):
        """The "x1000" style count read from the tile's bottom half at twice the size, or "0" without one."""
        bottom = cv2.resize(tile[tile.shape[0] // 2:], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        count = re.search(r"[xX×](\d+)$", self._readText(Image.fromarray(bottom)).strip())
        return count[1] if count else "0"

    def screenshotBuffArea(self):
        return mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my+self.robloxWindow.yOffset+33, self.robloxWindow.mw, 45)

    def findBuffTile(self, screen, key):
        """(left edge, share of the tile still filled) of a TILE_UPTIME_BUFFS tile in the buff strip, or None.

        The background drains from the top, so it is looked for in the tile's last rows, which the
        stack count doesn't reach."""
        def near(image, colour, variation):
            bgr = np.array([colour >> shift & 0xFF for shift in (0, 8, 16)])
            return (np.abs(image[:, :, :3].astype(int) - bgr) <= variation).all(axis=2)

        background, picture, share = TILE_UPTIME_BUFFS[key]
        scale = self._stripScale(screen)
        size = BUFF_TILE_WIDTH * scale
        height = screen.shape[0]
        filled = near(screen[height - 6 * scale:], background, 10).any(axis=0)
        left = 0
        while left <= len(filled) - size:
            if not filled[left]:
                left += 1
            elif filled[left:left + size].mean() < 0.75:  # not a tile, so go on after this piece
                left += int(filled[left:].argmin()) or size
            else:
                tile = screen[max(0, height - 2 * scale - size):, left:left + size]
                if near(tile, picture, 40).mean() >= share:
                    rows = near(tile[:, scale:4 * scale], background, 10).mean(axis=1) > 0.5
                    return left, min(1.0, float(rows.sum()) / size)
                left += size
        return None

    def readBuffTile(self, screen, key):
        """What a TILE_UPTIME_BUFFS buff shows right now, 0 when it isn't there."""
        found = self.findBuffTile(screen, key)
        if not found:
            return 0
        left, filled = found
        if key == "flame_heat":  # filled from x1 to x2, like the number on it
            return round(1 + filled, 2)
        if BUFF_RENDER_CONFIG[key][0] == "binary":
            return 1
        scale = self._stripScale(screen)
        size = BUFF_TILE_WIDTH * scale
        try:
            count = float(self.getBuffQuantityFromDetectedRect(screen, (left, 0, size, size), xOffset=0, buff=key)) or 1
        except ValueError:
            return 1
        # At standard scale the dark flame can merge with the count. Keep only the white lettering.
        if key == "dark_heat" and count == 1 and scale == 1:
            bottom = screen[26:44, left:left + size, :3]
            mask = (bottom.min(axis=2) < 200).astype(np.uint8) * 255
            mask = cv2.resize(mask, None, fx=4, fy=4)
            text = self._readText(Image.fromarray(np.pad(mask, 12, constant_values=255)))
            match = re.fullmatch(r"[xX×](\d+)", text.strip())
            if match and 1 < int(match[1]) <= BUFF_RENDER_CONFIG[key][1]:
                return int(match[1])
        return count

    def findBuffColour(self, screen, key, barWidth=None):
        """Where a buff's colour is on the lower part of the buff bar, or an empty list."""
        scale = self._stripScale(screen)
        color, size = UPTIME_BUFF_COLORS[key]
        if key == "scorching_star":
            # A long stack count covers most of the star's lower half
            if star_running(screen, scale):
                return (0, 0, 0, 0)
            # Flame Heat's red is within the star's range
            flameHeat = self.findBuffTile(screen, "flame_heat")
            if flameHeat:
                screen = screen.copy()
                screen[:, flameHeat[0]:flameHeat[0] + BUFF_TILE_WIDTH * scale] = 0
        res = self.detectBuffColorInImage(screen, color, size, y1=30*scale, y2=50*scale,
                                          variation=UPTIME_BUFF_COLOR_VARIATIONS.get(key, 0), searchDirection=7)
        if not res and key == "popstar":
            return self.findDrainedPopStar(screen, barWidth=barWidth) or []
        if not res and key == "blessing":
            # The drained yellow is darker. Confirm the blue balloon above it.
            candidate = self.detectBuffColorInImage(screen, 0xb6bd2a, (12, 2), y1=30*scale, variation=6)
            if candidate and self.detectBuffColorInImage(screen, 0x3052e3, (4, 3), candidate[0], 0,
                                                         candidate[0]+BUFF_TILE_WIDTH*scale, 30*scale, variation=8):
                return candidate
        if not res and key == "blessing" and self.robloxWindow.display_type == "built-in":
            # The tile is see-through, so scenery can shift both colours; the icon's shape stays the same.
            iconX = self.findBlessingIcon(screen)
            if iconX is not None:
                return (iconX, 0, BUFF_TILE_WIDTH, screen.shape[0])
        return res

    def buffConditionsMet(self, conditions):
        """True only when every condition's buff is on the buff bar right now. Roblox not in front
        or a capture that fails counts as not met, so an unreadable bar never lets a slot be used."""
        if not virtual_display.active() and not appManager.isAppFocused("Roblox"):
            return False
        try:
            screen = cv2.cvtColor(self.screenshotBuffArea(), cv2.COLOR_BGRA2BGR)
            return all(self.findBuffColour(screen, key) for key in conditions)
        except Exception as error:
            terminal.warn(f"Could not read the buff bar: {error}")
            return False

    @staticmethod
    def _stripScale(screen):
        """Pixels per point in a 45-point buff strip. The game can be on a display with a different scale from the main one."""
        return max(1, screen.shape[0] // 45)

    def buffBarWidth(self, screen):
        """Width of the row of buff tiles at the left of the strip. Everything after it is scenery.

        Each tile ends in a straight edge a few pixels above the bottom of the strip. One tile without that edge
        is allowed, because a tile that just changed is briefly drawn larger or smaller. Two in a row are allowed
        when two more tiles follow them, side by side, since scenery can have one edge in the right place.
        At the end of the row a tile without that edge still has a straight right side."""
        scale = self._stripScale(screen)
        width = BUFF_TILE_WIDTH * scale
        rows = screen[-7 * scale:, :, :3].astype(int)
        edges = np.abs(rows[2:] - rows[:-2]).sum(axis=2) > 18
        lefts = range(0, screen.shape[1] - width + 1, width)

        def hasBottom(left):
            return left in lefts and edges[:, left + scale:left + width - scale].mean(axis=1).max() >= 0.85

        def hasSide(x):
            sides = screen[12 * scale:32 * scale, x - 6 * scale:x + 6 * scale, :3].astype(int)
            return (np.abs(np.diff(sides, axis=1)).sum(axis=2) > 18).mean(axis=0).max() >= 0.9

        def followed(left):
            sides = screen[12 * scale:32 * scale, left + width - 1:left + width + 1, :3].astype(int)
            return hasBottom(left + width) and (np.abs(np.diff(sides, axis=1)).sum(axis=2) > 18).mean() >= 0.9

        end = missed = 0
        for left in lefts:
            if hasBottom(left) and (missed < 2 or followed(left) or (hasSide(left - width) and hasSide(left) and hasSide(left + width))):
                end, missed = left + width, 0
            else:
                missed += 1
                if missed > 2:
                    break
        if end:
            sides = screen[12 * scale:32 * scale, end + width // 4:end + width + 12 * scale, :3].astype(int)
            isSide = (np.abs(np.diff(sides, axis=1)).sum(axis=2) > 18).mean(axis=0) >= 0.9
            if isSide.any():
                end += width // 4 + int(np.flatnonzero(isSide)[-1]) + 1
        return end

    def findDrainedPopStar(self, screen, barWidth=None):
        # The blue fill drains away, leaving the teal star and pale bubbles.
        scale = self._stripScale(screen)
        width = BUFF_TILE_WIDTH * scale
        if barWidth is None:
            barWidth = self.buffBarWidth(screen)
        for left in range(0, barWidth, width):
            tile = screen[:36 * scale, left:left + width, :3]
            star = cv2.inRange(tile, (212, 199, 134), (228, 215, 150))
            bubbles = cv2.inRange(tile, (233, 226, 193), (249, 242, 209))
            if cv2.countNonZero(star) >= 50 * scale**2 and cv2.countNonZero(bubbles) >= 8 * scale**2:
                return (left, 0, width, width)
        return None

    def findFillTile(self, screen, key, barWidth=None):
        """The tile of a TILE_FILL_COLORS buff as (x, y, w, h), or None."""
        scale = self._stripScale(screen)
        width = BUFF_TILE_WIDTH * scale
        height = screen.shape[0]
        colour = np.array([TILE_FILL_COLORS[key] >> shift & 0xFF for shift in (0, 8, 16)])
        if barWidth is None:
            barWidth = self.buffBarWidth(screen)
        for left in range(0, barWidth, width):
            tile = screen[max(0, height - 41 * scale):height - 3 * scale, left:left + width, :3]
            if key == "bomb_combo":
                # An animated tile can shift right and carry its bottom below the strip.
                top = screen[3 * scale:7 * scale, left:left + width + 6 * scale, :3]
                dark = cv2.inRange(top, (31, 31, 31), (47, 47, 47))
                if (dark > 0).sum(axis=1).max() >= 32 * scale:
                    offset = int(np.flatnonzero(dark.any(axis=0))[0])
                    if 0 < offset <= 6 * scale:
                        return (left + offset, height - 41 * scale, width, width)
            bottom = tile[-2 * scale:, 2 * scale:-2 * scale].astype(int)
            if (np.abs(bottom - colour).max(axis=2) <= 8).mean(axis=1).max() < 0.25:
                continue
            if key in ("festive_blessing", "beesmas_cheer"):
                # Both are the same green. Only the polar bear on Festive Blessing is mostly white.
                hsv = cv2.cvtColor(tile[:22 * scale], cv2.COLOR_BGR2HSV)
                isBear = ((hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 130)).mean() > 0.2
                if isBear != (key == "festive_blessing"):
                    continue
            return (left, height - 41 * scale, width, 38 * scale)
        return None

    def getFillTileStacks(self, screen, key, barWidth=None):
        """Stack count on a TILE_FILL_COLORS buff's tile, or "0" when it is not on the bar."""
        screen = self._ensureBgrBuffScreen(screen)
        tile = self.findFillTile(screen, key, barWidth=barWidth)
        return self.getBuffQuantityFromDetectedRect(screen, tile, xOffset=0, buff=key) if tile else "0"

    def _tileCropRight(self, screen, cropX, iconX, buff=None):
        """Column where the stack-count crop of the tile holding iconX ends.

        The crop from the icon is wider than what is left of the tile, and the next tile's edge or
        icon then reads as extra digits (Blessing x29 read as 62). It is cut at the tile's edge only
        where that edge shows in the image: a tile whose stack just changed is briefly drawn larger,
        with its number running past the usual edge."""
        scale = self._stripScale(screen)
        width = BUFF_TILE_WIDTH * scale
        right = cropX + (39 if scale == 1 else width) + 5
        edge = (int(iconX) // width + 1) * width
        if buff not in DECIMAL_STACK_BUFFS and edge < min(right, screen.shape[1]):
            sides = screen[-41 * scale:-3 * scale, edge - 1:edge + 1, :3].astype(int)
            if (np.abs(sides[:, 1] - sides[:, 0]).sum(axis=1) > 18).mean() >= 0.9:
                return edge
        return right

    def getBuffQuantityFromImg(self, bgrImg, transform, crop=True, _blankReads=None):
        #tile is ~76px on Retina, ~39px at 1x (self.buffSize)
        cacheKey = self._tileCacheKey("std", bgrImg, bool(transform), bool(crop))
        mask = self._getCachedTile(cacheKey)
        if mask is None:
            lower = np.array([0, 102, 0])
            upper = np.array([100, 255, 31])
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))

            mask = cv2.cvtColor(bgrImg, cv2.COLOR_BGR2HLS)
            if crop:
                h, w, *_ = mask.shape
                mask = mask[int(h * 0.58):, :]
            if transform:
                #extract only the text (white color)
                mask = cv2.inRange(mask, lower, upper)
                mask = cv2.erode(mask, kernel)
            mask = Image.fromarray(mask)
            if transform:
                mask = ImageOps.invert(mask)

            mask = mask.resize((mask.width * 3, mask.height * 3), Image.LANCZOS)
            self._putCachedTile(cacheKey, mask)

        ocrText = self._readText(mask, _blankReads).replace(":", ".")
        buffCount = ''.join([x for x in ocrText if x.isdigit() or x == "."])

        # Keep the first two numbers around the dots, so "5.3.7" reads as 5.3
        buffCount = ".".join([part for part in buffCount.split(".") if part][:2])

        return buffCount if buffCount else '1'
    
    def getBuffQuantityFromImgTight(self, bgrImg, show=False):
        #more aggressive thresholding and masking
        #get only text (rgb [243, 243, 243])
        mask = cv2.inRange(bgrImg, np.array([242, 242, 242]), np.array([245, 245, 245]))
        #dilate to make the text thicker
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
        mask = cv2.dilate(mask, kernel)
        img = Image.fromarray(mask)
        img = img.resize((img.width * 3, img.height * 3), Image.LANCZOS)
        if show:
            img.show()
        ocrText = self._readText(img)
        hasteVal = ''.join([x for x in ocrText if x.isdigit()])
        return hasteVal if hasteVal else '1'

    def getBuffQuantityFromImgTightDecimal(self, bgrImg, crop=True, show=False, _blankReads=None, scale=None):
        scale = scale or self.robloxWindow.multi
        cacheKey = self._tileCacheKey("tight_dec", bgrImg, bool(crop), scale)
        mask = self._getCachedTile(cacheKey)
        if mask is None:
            # A crop that was not cut at the tile's edge runs a few pixels into the next tile, whose
            # bright edge reads as a stray digit (x523 read as x5231).
            img = bgrImg[:, :BUFF_TILE_WIDTH * scale]
            if crop:
                h, *_ = img.shape
                img = img[int(h * 0.50):, :]
            # The stack text is white, so its darkest channel stays high while the tile colour does not.
            # Upscale that grayscale first and threshold afterwards: at 1x the digits are only a couple of
            # pixels wide, and thresholding before the upscale breaks the thin strokes (x1000 read as x100).
            # Keep the threshold loose enough to include the anti-aliased edges of the tiny decimal point,
            # and do NOT dilate: a kernel large enough to thicken the digits also swallows the "." so a
            # value like x2.93 (bloat) would read as "293" and depend on a fragile repair guess.
            gray = Image.fromarray(img.min(axis=2)).resize((img.shape[1] * 4, img.shape[0] * 4), Image.LANCZOS)
            # Black text on a white background OCRs more reliably.
            mask = np.where(np.array(gray) >= 160, 0, 255).astype(np.uint8)
            # Bright specks outside the text (the icon's highlight, the next tile's edge at the strip's side)
            # stretch the crop, and the reader then returns nothing (x1.11 read as x1). Keep only the ink that
            # sits on the text's baseline and does not touch the strip's top or sides.
            ink = (mask == 0).astype(np.uint8)
            count, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
            left, top, width, height = (stats[:, i] for i in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
            inside = [i for i in range(1, count) if left[i] > 0 and top[i] > 0 and left[i] + width[i] < mask.shape[1]]
            if inside:
                tallest = max(inside, key=lambda i: height[i])
                baseline = top[tallest] + height[tallest]
                keep = [i for i in inside if abs(top[i] + height[i] - baseline) <= 0.2 * height[tallest]]
                mask = np.where(np.isin(labels, keep), 0, 255).astype(np.uint8)
            # The text sits at the right of a mostly blank strip, and a one-digit stack (x5) is then often not
            # read at all, so cut the strip down to the text and pad it evenly. The reader is erratic about how
            # much padding it wants (x5 needs a little, x1.11 sometimes a lot), so retry with more when it finds nothing.
            ys, xs = np.where(mask == 0)
            if len(xs):
                mask = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            self._putCachedTile(cacheKey, mask)
        for padding in (10, 30):
            img = Image.fromarray(np.pad(mask, padding, constant_values=255))
            if show:
                img.show()
            ocrText = self._readText(img, _blankReads).replace(":", ".").replace(",", ".")
            parts = [part for part in ''.join([x for x in ocrText if x.isdigit() or x == "."]).split(".") if part]
            if not parts:
                continue
            buffCount = f"{parts[0]}.{parts[1]}" if len(parts) > 1 else parts[0]
            if float(buffCount) > 0:
                return buffCount
        return "1"

    def getBuffQuantityFromImgOcrRobust(self, bgrImg, transform, buff=None, scale=None):
        maxValue = HOURLY_BUFF_OCR_MAX_VALUES.get(buff)
        blankReads = set()
        readers = (
            lambda: self.getBuffQuantityFromImg(bgrImg, transform, _blankReads=blankReads),
            lambda: self.getBuffQuantityFromImg(bgrImg, transform, crop=False, _blankReads=blankReads),
            lambda: self.getBuffQuantityFromImgTightDecimal(bgrImg, _blankReads=blankReads, scale=scale),
            lambda: self.getBuffQuantityFromImgTightDecimal(bgrImg, crop=False, _blankReads=blankReads, scale=scale),
        )
        best = "1"
        bestValue = 1.0
        for readCandidate in readers:
            candidate = readCandidate()
            try:
                value = float(candidate)
            except (TypeError, ValueError):
                continue
            if maxValue is not None and value > maxValue and "." not in str(candidate):
                repaired = f"{str(candidate)[0]}.{str(candidate)[1:]}"
                try:
                    repairedValue = float(repaired)
                    if 0 < repairedValue <= maxValue:
                        candidate = repaired
                        value = repairedValue
                except ValueError:
                    pass
            if maxValue is not None and value > maxValue:
                continue
            if value > bestValue:
                best = candidate
                bestValue = value
                if maxValue is not None and bestValue == maxValue:
                    break
        return best

    def _ensureBgrBuffScreen(self, screen):
        if screen is None:
            return screen
        if len(screen.shape) == 3 and screen.shape[2] == 4:
            return cv2.cvtColor(screen, cv2.COLOR_BGRA2BGR)
        return screen

    def getBuffQuantityFromDetectedRect(self, screen, buffRect, transform=True, xOffset=None, buff=None):
        """OCR a full buff tile from a detected icon/color rectangle."""
        bgrScreen = self._ensureBgrBuffScreen(screen)
        if bgrScreen is None or not buffRect:
            return "0"

        scaled = self._scaledStack(bgrScreen, buffRect[0] + buffRect[2] // 2, buff)
        if scaled:
            return scaled
        if buff == "inspire" and windows_scale.current() > 1:
            count = self._readDigits(bgrScreen, int(buffRect[0] + buffRect[2] // 2) // BUFF_TILE_WIDTH * BUFF_TILE_WIDTH)
            if count:
                return str(count)

        height, width = bgrScreen.shape[:2]
        scale = self._stripScale(bgrScreen)
        size = 39 if scale == 1 else BUFF_TILE_WIDTH * scale    # self.buffSize for the strip's own scale
        x = int(buffRect[0])
        if xOffset is None:
            xOffset = -16 * scale
        # The colour can start at the tile's own edge, and the number to its left would then be read
        iconX = x + buffRect[2] // 2
        tileLeft = iconX // (BUFF_TILE_WIDTH * scale) * BUFF_TILE_WIDTH * scale
        # the digit shapes are for the main display's scale
        if buff in DIGIT_MATCHED_BUFFS and scale == self.robloxWindow.multi:
            count = self._readDigits(bgrScreen, tileLeft)
            if count:
                return str(count)
        cropX = int(np.clip(max(x + xOffset, tileLeft), 0, max(0, width - size - 5)))
        # Tiles sit on the bottom row of the strip, so the stack count is drawn in its last rows
        cropY = max(0, height - size - 2)
        right = self._tileCropRight(bgrScreen, cropX, iconX, buff)
        tile = bgrScreen[cropY:cropY+size+2, cropX:right]
        if tile.size == 0:
            return "0"
        return self.getBuffQuantityFromImgOcrRobust(tile, transform, buff=buff, scale=scale)

    def getBuffQuantityFromColorOcr(self, screen, hexColor, minSize, variation=8, xOffset=None, transform=True, buff=None):
        bgrScreen = self._ensureBgrBuffScreen(screen)
        if bgrScreen is None:
            return "0"
        scale = self._stripScale(bgrScreen)
        res = self.detectBuffColorInImage(
            bgrScreen,
            hexColor,
            minSize,
            y1=6*scale,
            y2=44*scale,
            variation=variation,
            searchDirection=7,
        )
        if not res:
            return "0"
        return self.getBuffQuantityFromDetectedRect(bgrScreen, res, transform=transform, xOffset=xOffset, buff=buff)

    def getTideBlessingOcr(self, screen):
        """Detect Tide Blessing by color, then OCR the visible stack text."""
        return self.getBuffQuantityFromColorOcr(screen, 0x91c2fd, (8, 1), variation=8, buff="tide_blessing")

    def findBlessingIcon(self, screen):
        """Left edge of the Blessing icon in a standard-size buff strip, or None.

        The unfilled part of the icon is see-through, so the scenery behind it changed the image match so
        much that plain icons were missed, while scenery and the Blue Boost icon passed. What stays put
        is a bright blue balloon with no blue around it, the gold plus over its lower right and a white
        stack count."""
        cached = _loadBlessingMask()
        if cached is None:
            return None
        _balloon, surround, notch, balloonF32, surroundF32, balloonSum, surroundSum = cached
        # the icons sit on the bottom row of the strip
        tiles = cv2.cvtColor(self._ensureBgrBuffScreen(screen)[-41:-3], cv2.COLOR_BGR2HSV)
        hue, saturation, value = tiles[:, :, 0], tiles[:, :, 1], tiles[:, :, 2]
        blue = (hue >= 100) & (hue <= 135) & (saturation >= 110) & (value >= 120)
        yellow = (hue >= 18) & (hue <= 40) & (saturation >= 60)
        # Shrinking blends the edges of the white stack digits with their dark outline.
        white = (saturation <= 40) & (value >= (190 if windows_scale.current() > 1 else 215))
        blueF32 = blue.astype(np.float32)
        onBalloon = cv2.matchTemplate(blueF32, balloonF32, cv2.TM_CCORR)[0] / balloonSum
        aroundIt = cv2.matchTemplate(blueF32, surroundF32, cv2.TM_CCORR)[0] / surroundSum
        # saved frames: Blessing covers at least 0.94 of the balloon, with at most 0.07 blue around it
        fit = np.where((onBalloon >= 0.94) & (aroundIt <= 0.12), onBalloon - aroundIt, 0)
        for x in np.argsort(-fit):
            if not fit[x]:
                return None
            columns = slice(x, x + 38)
            # the Blue Boost balloon and the blue feather have no plus there: at least 0.8 blue, Blessing up to 0.13
            if blue[:, columns][notch].mean() > 0.5:
                continue
            if white[24:36, x + 4:x + 36].mean() < 0.14:  # no stack count
                continue
            yellowValues = value[:, columns][surround & yellow[:, columns]]
            if yellowValues.size > 5 and np.percentile(yellowValues, 90) > 240:  # Blue Boost is much brighter
                continue
            return int(x)
        return None

    def balloonAuraShare(self, screen, x):
        """How much of the tile holding x is Balloon Aura's yellow. The yellow hive only shows through parts of a tile."""
        width = BUFF_TILE_WIDTH * self._stripScale(screen)
        left = int(x) // width * width
        return self._isBalloonAuraYellow(screen[:, left:left + width]).mean()

    def _isBalloonAuraYellow(self, screen):
        yellow = np.array([UPTIME_BUFF_COLORS["balloon_aura"][0] >> shift & 0xFF for shift in (0, 8, 16)])
        return (np.abs(screen[:, :, :3].astype(int) - yellow) <= UPTIME_BUFF_COLOR_VARIATIONS["balloon_aura"]).all(axis=2)

    def _withoutBalloonAura(self, screen):
        """The strip with Balloon Aura's tile blanked. It is a blue balloon too, so the Blessing image matched it.
        Only its background is this yellow."""
        isYellow = self._isBalloonAuraYellow(screen)
        screen = screen.copy()
        width = BUFF_TILE_WIDTH * self._stripScale(screen)
        for left in range(0, screen.shape[1], width):
            if isYellow[:, left:left + width].mean() > 0.2:
                screen[:, left:left + width] = 0
        return screen

    def getBuffsWithImage(self, buffs, save=False, screen = None, threshold=0.7):
        buffQuantity = []
        buffs = buffs.items()

        ownScreen = screen is None
        if ownScreen:
            screen = self.screenshotBuffArea()
        # The buffs share the retry screenshots, so several that read 1 wait together instead of in turn.
        screens = [screen]

        for buff,v in buffs:
            templatePosition, transform, stackable = v
            if buff in TILE_FILL_COLORS:
                buffQuantity.append(self.getFillTileStacks(screen, buff))
                continue

            try:
                buffTemplate = adjustImage("./images/buffs", buff, self.robloxWindow.display_type)
            except FileNotFoundError:
                if buff == "tide_blessing":
                    buffQuantity.append(self.getTideBlessingOcr(screen))
                else:
                    buffQuantity.append("0")
                continue
            finalBuffValues = []
            colourMatch = buff in COLOUR_MATCHED_BUFFS and self.robloxWindow.display_type == "built-in"

            for attempt in range(3):
                if attempt == len(screens):
                    time.sleep(1)
                    screens.append(self.screenshotBuffArea())
                screen = screens[attempt]
                if buff == "blessing" and colourMatch:
                    iconX = self.findBlessingIcon(screen)
                    res = None if iconX is None else (1.0, (iconX, 0))
                else:
                    searched = self._withoutBalloonAura(screen) if buff == "blessing" else screen
                    res = locateTransparentImage(buffTemplate, searched, threshold, colour=colourMatch)

                if not res: 
                    finalBuffValues.append(0)
                    break

                rx, ry = res[1]
                h,w = buffTemplate.shape[:-1]
                if templatePosition == "bottom": 
                    ry-=self.buffSize-h
                elif templatePosition == "middle":
                    rx = max(0, rx-(self.buffSize-w)/2+8)
                    ry -= 30

                cropX = int(rx)
                cropY = int(ry)

                imgHeight, imgWidth, *_ = screen.shape
                cropX = np.clip(cropX, 0, imgWidth - self.buffSize - 5)
                cropY = np.clip(cropY, 0, imgHeight - self.buffSize - 2)
                if colourMatch:
                    # Tiles sit on the bottom row of the strip, and the swaying Blessing balloon can pull the match above it
                    cropY = imgHeight - self.buffSize - 2
                
                right = self._tileCropRight(screen, cropX, res[1][0] + w // 2, buff)
                tileRaw = screen[cropY:cropY+self.buffSize+2, cropX:right]

                #buff is not stackable, no need to extract text
                if not stackable:
                    finalBuffValues.append(1)
                    if save:
                        cv2.imwrite(f"{buff}-{time.time()}.png", self._ensureBgrBuffScreen(tileRaw))
                    break

                if tileRaw.size == 0:
                    terminal.warn(f"Empty image for buff '{buff}' at ({cropX}, {cropY})")
                    finalBuffValues.append(1)
                    if not ownScreen:
                        break
                    continue

                # The screen is BGRA, so this OCR input has red and blue swapped. Its colour masks were
                # tuned on it, so it is left as is and only the saved image is converted correctly.
                fullBuffImgBGR = cv2.cvtColor(tileRaw, cv2.COLOR_RGBA2BGR)

                if save:
                    cv2.imwrite(f"{buff}-{time.time()}.png", self._ensureBgrBuffScreen(tileRaw))

                buffVal = self._scaledStack(screen, res[1][0] + w // 2, buff)
                if not buffVal:
                    buffVal = self.getBuffQuantityFromImgOcrRobust(fullBuffImgBGR, transform, buff=buff)
                # Apple Vision often misses Tabby Love's small "x1000" or reads only part of it. The Windows
                # reader takes its digits for letters at any size, so it isn't asked again.
                maxValue = HOURLY_BUFF_OCR_MAX_VALUES.get(buff)
                if buff == "tabby_love" and float(buffVal) < maxValue and ocr.ocrLib == "ocrmac":
                    enlarged = self._readEnlargedCount(fullBuffImgBGR)
                    if float(buffVal) < float(enlarged) <= maxValue:
                        buffVal = enlarged
                finalBuffValues.append(buffVal)
                if buffVal != "1" or not ownScreen:
                    break
            
            buffQuantity.append(max(["0", *finalBuffValues], key=float))

        return buffQuantity

    def detectBuffColorInImage(self, screen, hex, minSize, x1=0, y1=0, x2=None, y2=None, variation=0, show=False, searchDirection=1, instances=1):
        
        r = (hex >> 16) & 0xFF
        g = (hex >> 8) & 0xFF
        b = hex & 0xFF
        bgr = [b,g,r]
        lower = np.array([max(0, x-variation) for x in bgr])
        upper = np.array([min(255, x+variation) for x in bgr])

        if x2 is None:
            x2 = screen.shape[1]
        if y2 is None:
            y2 = screen.shape[0]
        
        cropped = screen[int(y1):int(y2), max(int(x1),0):int(x2)]

        if cropped is None or cropped.size == 0:
            terminal.warn(f"Nothing to read: {(x1, y1, x2, y2)} is outside the {screen.shape[1]}x{screen.shape[0]} image")
            return []

        mask = cv2.inRange(cropped, lower, upper)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        scale = self._stripScale(screen)
        coords = []
        for cnt in contours:
            rect = cv2.boundingRect(cnt)
            x, y, w, h = rect

            #filter area to avoid noise
            if w > minSize[0]*scale and h > minSize[1]*scale:
                coords.append((x + x1, y + y1, w, h))  # Offset by crop origin

        def sort_key(rect):
            x, y, w, h = rect
            center_x = x + w // 2
            center_y = y + h // 2

            if searchDirection == 1:  # top → left → right → bottom
                return (center_y, center_x)
            elif searchDirection == 2:  # bottom → left → right → top
                return (-center_y, center_x)
            elif searchDirection == 3:  # bottom → right → left → top
                return (-center_y, -center_x)
            elif searchDirection == 4:  # top → right → left → bottom
                return (center_y, -center_x)
            elif searchDirection == 5:  # left → top → bottom → right
                return (center_x, center_y)
            elif searchDirection == 6:  # left → bottom → top → right
                return (center_x, -center_y)
            elif searchDirection == 7:  # right → bottom → top → left
                return (-center_x, -center_y)
            elif searchDirection == 8:  # right → top → bottom → left
                return (-center_x, center_y)
            else:  # fallback to default (top → left)
                return (center_y, center_x)

        # Sort and return only the first match
        if coords:
            coords.sort(key=sort_key)
            out = []
            preview = screen.copy() if show else None
            for i in range(min(len(coords), instances)):
                x, y, w, h = coords[i]
                out.append(coords[i])
                if show:
                    cv2.rectangle(preview, (x, y), (x + w, y + h), (0, 255, 0), 2)

            if show:
                cv2.imshow("Detected Buff", preview)
                cv2.waitKey(0)
                cv2.destroyAllWindows()
            if instances == 1:
                return out[0]
            else:
                return out

        return []

        
    #screen: a screenshotBuffArea() image to reuse, so getNectars can read every nectar from one capture
    def getNectar(self, nectar, screen=None):
        vals = self.nectars[nectar]
        col, offsetCoords = vals
        offsetX, offsetY = offsetCoords

        if screen is None:
            screen = self.screenshotBuffArea()
        buffTemplate = adjustImage("./images/buffs", nectar, self.robloxWindow.display_type)
        res = locateTransparentImage(buffTemplate, screen, 0.5) #get the best match first. At high nectar levels, it becomes hard to detect the nectar icon
        if not res: 
            return 0
        rx, ry = res[1]
        screenH, screenW, *_ = screen.shape
        cropX = max(0, int(rx+offsetX*self.robloxWindow.multi))
        cropY = max(0, int(ry+offsetY*self.robloxWindow.multi))
        cropX2 = min(screenW, cropX+40*self.robloxWindow.multi)
        cropY2 = min(screenH, cropY+40*self.robloxWindow.multi)
        fullBuffImg = screen[cropY:cropY2, cropX:cropX2]
        h,w, *_ = fullBuffImg.shape
        if h <= 0 or w <= 0:
            return 0
        fullBuffImg = cv2.cvtColor(fullBuffImg, cv2.COLOR_RGBA2BGR)
        mask = cv2.cvtColor(fullBuffImg, cv2.COLOR_BGR2HLS)
        mask = cv2.inRange(mask, col[0], col[1])
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    
        if not contours:
            # Avoid treating a matched icon with no colored fill as low nectar.
            return 0
        # text can cut the fill into pieces, so start from the largest piece and
        # grow the span only across fragments that overlap it horizontally
        mainContour = max(contours, key=cv2.contourArea)
        mainX, top, mainW, mainH = cv2.boundingRect(mainContour)
        bottom = top + mainH
        left = mainX
        right = mainX + mainW
        minWidth = max(4, w // 5)
        minHeight = max(2, h // 20)
        minArea = max(6, (w * h) // 120)
        maxGap = max(8, (h * 3) // 10)
        fragments = []
        for contour in contours:
            rx, ry, rw, rh = cv2.boundingRect(contour)
            if rw < minWidth or rh < minHeight:
                continue
            if cv2.contourArea(contour) < minArea:
                continue
            fragments.append((rx, ry, rw, rh))
        expanded = True
        while expanded:
            expanded = False
            for rx, ry, rw, rh in fragments:
                if ry >= top and ry + rh <= bottom:
                    continue
                overlap = min(right, rx + rw) - max(left, rx)
                if overlap < minWidth:
                    continue
                if ry <= bottom + maxGap and ry + rh >= top - maxGap:
                    top = min(top, ry)
                    bottom = max(bottom, ry + rh)
                    expanded = True
        buffH = bottom - top
        # A short fill lies under the icon, so it crosses the tile. A tint leaves only a few blended
        # pixels of the fill's edge in range, which is not a low nectar.
        if buffH < h * 0.15 and mainW < w // 2:
            return 0
        quantity = max(min(100, (buffH/h*100)), 1)
        return quantity


    def getNectars(self):
        # one missed icon would show an active nectar as 0%, so look again for the ones not found
        nectarQuantity = dict.fromkeys(self.nectars, 0)
        failure, anyRead = None, False
        for attempt in range(3):
            if attempt:
                time.sleep(0.5)
            try:
                screen = self.screenshotBuffArea()
            except Exception as error:
                failure = error
                continue
            for nectar in [name for name, quantity in nectarQuantity.items() if not quantity]:
                try:
                    nectarQuantity[nectar] = self.getNectar(nectar, screen)
                    anyRead = True
                except Exception as error:
                    failure = error
            if all(nectarQuantity.values()):
                break
        # one failure keeps the nectars that were read; with none read, callers must know it failed
        if failure and not anyRead:
            raise failure
        return list(nectarQuantity.values())
