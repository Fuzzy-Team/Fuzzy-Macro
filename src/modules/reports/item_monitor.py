"""
BSS loot-toast item monitor.

Watches the bottom-right "+N Item" popup, template-matches item labels + digits,
accumulates hourly totals, and feeds Fuzzy's hourly/session reports.
"""

from __future__ import annotations

import hashlib
import re
import sys
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from modules import bitmap_matcher
from modules.misc.formatting import formatHMS, millify
from modules.reports.drawer import _loadIcon
from modules.screen import windows_scale
from modules.screen.screenshot import mssScreenshotNP, mssScreenshotPillowRGBA

# Capture size in client pixels at 1x.
HAYSTACK_W = 349
HAYSTACK_H = 49
OCR_EXTRA_H = 150  # Stacked rows above the template area (~13 rows), for text reading.
# Sticker names and sources run past the template area on the left. The longest need about 500 px.
OCR_EXTRA_W = 201
QUICK_DETECTION_WINDOW_MS = 6000
# An empty OCR read looks the same as a temporary backend failure, so retry it with a
# growing delay instead of every second while the same crop is still on screen.
OCR_RETRY_MS = 5000
OCR_MAX_RETRY_MS = 60000
# The game shows a running total per item and source while a pop-up is on screen,
# and rows stack, fade and slide up. A row missed by OCR can still be on screen:
# saved-frame misses last up to about 2.5 s, while a real pop-up gone for 3 s must
# count again. The production loop checks about once a second (one empty check is
# about 2 s between reads), so this threshold sits above the measured miss and
# below the 3 s repeat.
OCR_ABSENT_MS = 2800
# Keep cumulative series marks for a while so a rising total adds only growth;
# prune old sources and cap the dict so memory stays bounded.
OCR_SERIES_TTL_MS = 120000
OCR_SERIES_MAX = 256
# Captures kept for reading while the reader is busy.
OCR_WAITING_MAX = 3
# Padding around the banner crop keeps descenders (p, y) and closing parens intact
# when Apple Vision falls back to fast mode.
OCR_BANNER_PAD = 16
# Tolerant near-blue mask for Retina OCR banner cropping: faded banners can
# drift past the +-2 tolerance around BANNER_RGB.
OCR_BANNER_TOLERANCE = 35
OCR_BANNER_COL_GAP = 8
# Past this gap, a single higher total counts as a new pop-up instead of growth.
OCR_NEW_POPUP_MS = 15000
# Suppresses a faded single-row equal reread shortly after its prior read
# without hiding distinct same-amount popups past this window.
OCR_EQUAL_REREAD_MS = 5000
# Minimum bright-text pixel count (all RGB channels >= 160) required inside a
# near-blue OCR crop so solid blue field/UI patches do not trigger Vision OCR.
OCR_MIN_TEXT_PIXELS = 32
BANNER_CACHE_MAX = 16
BANNER_RGB = (34, 87, 168)  # 0xFF2257A8
# What to do with the loot in a capture, fixed when it is taken because OCR finishes later:
# (add it to the totals, the gathering field to announce stickers for or None).
COUNT_ONLY = (True, None)

# Detection key → display name / category / report icon slug
ITEM_META = {
    "Blueberry": {"display": "Blueberry", "category": "Material", "icon": "blueberry"},
    "SunflowerSeed": {"display": "Sunflower Seed", "category": "Material", "icon": "sunflowerseed"},
    "Strawberry": {"display": "Strawberry", "category": "Material", "icon": "strawberry"},
    "Pineapple": {"display": "Pineapple", "category": "Material", "icon": "pineapple"},
    "Treat": {"display": "Treat", "category": "Material", "icon": "treat"},
    "Ticket": {"display": "Ticket", "category": "Currency", "icon": "ticket"},
    "Moon Charm": {"display": "Moon Charm", "category": "Material", "icon": "moon_charm"},
    "Royal Jelly": {"display": "Royal Jelly", "category": "Consumable", "icon": "royal_jelly"},
    "Magic Bean": {"display": "Magic Bean", "category": "Consumable", "icon": "magic_bean"},
    "Soft Wax": {"display": "Soft Wax", "category": "Consumable", "icon": "soft_wax"},
    "Blue Extract": {"display": "Blue Extract", "category": "Consumable", "icon": "blue_extract"},
    "Red Extract": {"display": "Red Extract", "category": "Consumable", "icon": "red_extract"},
    "Enzyme": {"display": "Enzyme", "category": "Consumable", "icon": "enzyme"},
    "Oil": {"display": "Oil", "category": "Consumable", "icon": "oil"},
    "Gumdrops": {"display": "Gumdrops", "category": "Consumable", "icon": "gumdrop"},
    "Star Jelly": {"display": "Star Jelly", "category": "Consumable", "icon": "star_jelly"},
    "Loaded Dice": {"display": "Loaded Dice", "category": "Consumable", "icon": "loaded_dice"},
    "Micro-Converter": {"display": "Micro-Converter", "category": "Consumable", "icon": "micro_converter"},
    "Honeysuckle": {"display": "Honeysuckle", "category": "Material", "icon": "honeysuckle"},
    "Field Dice": {"display": "Field Dice", "category": "Consumable", "icon": "field_dice"},
    "Tropical Drink": {"display": "Tropical Drink", "category": "Consumable", "icon": "tropical_drink"},
    "Bitterberry": {"display": "Bitterberry", "category": "Material", "icon": "bitterberry"},
    "Neonberry": {"display": "Neonberry", "category": "Material", "icon": "neonberry"},
    "Super Smoothie": {"display": "Super Smoothie", "category": "Consumable", "icon": "super_smoothie"},
    "Snowflake": {"display": "Snowflake", "category": "Currency", "icon": "snowflake"},
}
# Don't probe OCR-only filenames when loading templates.
TEMPLATE_KEYS = tuple(ITEM_META)

CATEGORY_ORDER = ("Currency", "Material", "Consumable")
ASSET_DIR = Path("images/itemmonitor")


def _template_width(image: Image.Image) -> int:
    """Width of the template area in a capture. Sticker captures extend it to the left, by as much as fits."""
    for height in (HAYSTACK_H, HAYSTACK_H + OCR_EXTRA_H):
        if image.height % height == 0:
            return min(image.width, HAYSTACK_W * (image.height // height))
    return image.width


def is_sticker(key: str) -> bool:
    """Whether an ITEM_META key goes in the sticker book. Smiley Sticker is a beequip."""
    return key != "Smiley Sticker" and key.endswith((" Sticker", " Hive Skin", " Cub", " Voucher"))


def _slug(name: str) -> str:
    return name.replace(" ", "_").replace("-", "_").lower()


def icon_path(key: str):
    """The image the reports draw for an item, or None when the repo has none."""
    meta = ITEM_META.get(key, {})
    slug = meta.get("icon", _slug(key))
    paths = [f"{folder}/{slug}.png" for folder in
             ("hourly_report/assets/items", "webapp/assets/icons", "webapp/assets/items")]
    # Sticker files are hyphenated, and cub skins end in "-skin".
    name = key.lower()
    sticker = name[:-len(" sticker")] if name.endswith(" sticker") else name
    if name.endswith(" cub"):
        sticker += " skin"
    paths.append(f"webapp/assets/stickers/{sticker.replace(' ', '-')}.png")
    # Memory Match tiles are named after the item, some in the plural.
    paths += [f"images/memorymatch/{size}/{tile}.webp"
              for size in ("winter", "extreme", "mega", "normal") for tile in (name, f"{name}s")]
    return next((path for path in paths if Path(path).exists()), None)


def _in_range_mask(arr: np.ndarray, rgb, tol: int) -> np.ndarray:
    r, g, b = rgb
    lo = (max(0, r - tol), max(0, g - tol), max(0, b - tol))
    hi = (min(255, r + tol), min(255, g + tol), min(255, b + tol))
    if arr.ndim == 3 and arr.shape[2] == 4:
        return cv2.inRange(arr, (*lo, 0), (*hi, 255))
    return cv2.inRange(arr[..., :3], lo, hi)


def _load_template(path: Path, scale: int) -> Image.Image:
    with Image.open(path) as img:
        rgba = img if img.mode == "RGBA" else img.convert("RGBA")
        if scale <= 1:
            # Image.open is lazy: load the pixels before closing the PNG file.
            rgba.load()
            return rgba
        return rgba.resize((rgba.width * scale, rgba.height * scale), Image.Resampling.NEAREST)


def _compact(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _add_items(category, names, suffix=""):
    for name in names:
        key = name + suffix
        ITEM_META[key] = {"display": key, "category": category, "icon": _slug(key.replace("'", ""))}


# OCR only: allow possible drop names, not every inventory item.
# A named source is required, except for snowflakes, but item/source pairs aren't validated.
_add_items("Currency", ("Cog", "Brick",))
_add_items("Material", (
    "Atomic Treat", "Star Treat", "Gingerbread Bear", "White Drive", "Red Drive", "Blue Drive",
    "Glitched Drive",
))
_add_items("Consumable", (
    "Glitter", "Glue", "Coconut", "Stinger", "Whirligig", "Jelly Beans", "Purple Potion",
    "Festive Bean", "Cloud Vial", "Night Bell", "Box-O-Frogs", "Smooth Dice", "Ant Pass",
    "Robo Pass", "Hard Wax", "Caustic Wax", "Swirled Wax", "Turpentine", "Invigorating Vial",
    "Pink Balloon", "Red Balloon", "White Balloon", "Black Balloon", "Ticket Planter",
    "Festive Planter", "Sticker Planter", "Silver Egg", "Gold Egg", "Diamond Egg", "Mythic Egg",
    "Star Egg", "Gifted Silver Egg", "Gifted Gold Egg", "Gifted Diamond Egg", "Gifted Mythic Egg",
    "Ticket Voucher", "Offline Voucher", "Bear Bee Voucher", "Cub Buddy Voucher",
    "x2 Bee Gather Voucher", "x2 Convert Speed Voucher",
))
_add_items("Consumable", ("Bumble", "Rascal", "Baby", "Honey", "Commander",), " Bee Egg")
_add_items("Material", (
    "Sweatband", "Bandage", "Thumbtack", "Camo Bandana", "Bottle Cap", "Kazoo", "Smiley Sticker",
    "Whistle", "Charm Bracelet", "Paperclip", "Beret", "Bang Snap", "Bead Lizard", "Pink Shades",
    "Lei", "Demon Talisman", "Camphor Lip Balm", "Autumn Sunhat", "Rose Headband", "Pink Eraser",
    "Candy Ring", "Elf Cap", "Single Mitten", "Warm Scarf", "Peppermint Antennas", "Beesmas Top",
    "Pinecone", "Icicles", "Beesmas Tree Hat", "Bubble Light", "Snow Tiara", "Snowglobe",
    "Toy Horn", "Paper Angel", "Toy Drum", "Poinsettia", "Electric Candle",
))
_add_items("Material", (
    "Basic Blue", "Basic Red", "Basic Black", "Basic Pink", "Basic White", "Basic Green",
    "Wavy Cyan", "Wavy Yellow", "Wavy Purple",
), " Hive Skin")
_add_items("Material", ("Stick",), " Cub")
_add_items("Material", (
    "Abstract Color Painting", "AFK", "Alert Icon", "Ant Field Stamp", "Aquarius Star Sign",
    "Aries Star Sign", "Auryn", "Bamboo Field Stamp", "Banana Painting", "Barcode",
    "Baseball Swing", "Bear Bee Offer", "Black Diamond", "Black Star", "Black Truffle Mushroom",
    "Blob Bumble Bee", "Blowing Leaf", "Blue And Green Marble", "Blue Beesmas Light",
    "Blue Flower Field Stamp", "Blue Square", "Blue Triangle Critter", "Bomber Bee Bear",
    "Bubble Wand", "Built Ship", "Cactus Field Stamp", "Cancer Star Sign", "Capricorn Star Sign",
    "Chanterelle Mushroom", "Chef Hat Polar Bear", "Clippers", "Clover Field Stamp",
    "Coconut Field Stamp", "Coiled Snake", "Colorful Buttons", "Comforting Nectar Icon",
    "Cool Backpack", "Cop And Robber", "Cordate Leaf", "Critter In A Stocking", "Cunate Leaf",
    "Cyan Decorative Border", "Cyan Hilted Sword", "Cyan Star", "Dandelion Field Stamp",
    "Dapper From Above", "Dark Flame", "Dark Scythe", "Desperate Booth", "Diamond Cluster",
    "Diamond Diamond Bee", "Diamond Trim", "Doodle S", "Drooping Stubborn Bee", "Eighth Note",
    "Electro-Magnet", "Elliptic Leaf", "Evil Pig", "Fly Agaric Mushroom", "Flying Bee Bear",
    "Flying Brave Bee", "Flying Festive Bee", "Flying Magenta Critter", "Flying Ninja Bee",
    "Flying Photon Bee", "Flying Rad Bee", "Fork And Knife", "Forward Facing Aphid",
    "Forward Facing Spider", "Fuzz Bomb", "Gemini Star Sign", "Giraffe", "Glowing Smile",
    "Golden Rake", "Green Beesmas Light", "Green Check Mark", "Green Circle", "Green Plus Sign",
    "Green SELL", "Grey Diamond Logo", "Grey Raining Cloud", "Grey Shape Companion", "Gummyballer",
    "Happy Fish", "Hastate Leaf", "Honey Bee Bear", "Honey Dipper", "Hourglass", "Hub Field Stamp",
    "Interrobang Block", "Invigorating Nectar Icon", "Ionic Column Base", "Ionic Column Middle",
    "Ionic Column Top", "Jack-O-Lantern", "Lanceolate Leaf", "Launching Rocket", "Left Facing Ant",
    "Left Gold Swirl Fleuron", "Leo Star Sign", "Libra Star Sign", "Lightning", "Little Scorpion",
    "Lyrate Leaf", "Magnet", "Menacing Mantis", "Moai", "Morel Mushroom", "Motivating Nectar Icon",
    "Mountain Top Field Stamp", "Mushroom Field Stamp", "Oblique Leaf", "Oiler Mushroom",
    "Orange Green Tri Deco", "Orange Step Array", "Orange Swirled Marble", "Orphan Dog",
    "Pale Heart", "Palm Tree", "Panicked Science Bear", "Party Robo Bear", "Peace Sign Hand",
    "Pearl Girl", "Pepper Patch Stamp", "Petal Wand", "Pine Tree Forest Stamp",
    "Pineapple Patch Stamp", "Pink Chair", "Pink Cupcake", "Pisces Star Sign", "Pizza Delivery Man",
    "Porcelain Dipper", "Porcini Mushroom", "Precise Eye", "Prehistoric Boar", "Prehistoric Hand",
    "Prism Painting", "Prismatic Mushroom", "Pulsar", "Pumpkin Patch Stamp", "Purple Fleuron",
    "Purple Pointed Critter", "Rake", "Red Beesmas Light", "Red Doodle Person", "Red Palm Hand",
    "Red Wailing Cry", "Red X", "Refreshing Nectar Icon", "Reniform Leaf", "Rhomboid Leaf",
    "Rhubarb", "Right Facing Stump Snail", "Right Gold Swirl Fleuron", "Robot Head",
    "Rose Field Stamp", "Round Basic Bee", "Round Green Critter", "Round Rascal Bee",
    "Royal Symbol", "Rubber Duck", "Sagittarius Star Sign", "Satisfying Nectar Icon", "Saturn",
    "Scissors", "Scooper", "Scorpio Star Sign", "Scythe", "Shiitake Mushroom", "Shining Halo",
    "Shining Star", "Shocked Hive Slot", "Shrugging Heart", "Simple Cloud", "Simple Mountain",
    "Simple Skyscraper", "Simple Sun", "Sitting Green Shirt Bear", "Sitting Mother Bear",
    "Small Blue Chick", "Small Shield", "Spark Staff", "Spatulate Leaf", "Spider Field Stamp",
    "Spore Covered Puffshroom", "Squashed Head Bear", "Standing Bean Bug", "Standing Beekeeper",
    "Standing Caterpillar", "Strawberry Field Stamp", "Stretched Head Bear", "Stump Field Stamp",
    "Sunflower Field Stamp", "Super-Scooper", "TNT", "Tabby From Behind", "Tabby Scratch",
    "Tadpole", "Taunting Doodle Person", "Taurus Star Sign", "Theatrical Intruder",
    "Thumbs Up Hand", "Tide Popper", "Tiny House", "Tornado", "Tough Potato", "Traffic Light",
    "Triple Exclamation", "Uplooking Bear", "Vacuum", "Virgo Star Sign", "Walking Stick Nymph",
    "Waving Townsperson", "Waxing Crescent Moon", "White Button Mushroom", "White Flag", "Window",
    "Wishbone", "Yellow Beesmas Light", "Yellow Coffee Mug", "Yellow Hi", "Yellow Left Arrow",
    "Yellow Right Arrow", "Yellow Sticky Hand", "Yellow Swirled Marble", "Yellow Umbrella",
    "Yellow Walking Wiggly Person", "Young Elf",
), " Sticker")

ITEM_BY_NAME = {_compact(meta["display"]): key for key, meta in ITEM_META.items()}
ITEM_BY_NAME.update({
    "boxesofrogs": "Box-O-Frogs",
    "boxesoffrogs": "Box-O-Frogs",
    "boxoffrogs": "Box-O-Frogs",
    "warmscarves": "Warm Scarf",
    "2xbeegathervoucher": "x2 Bee Gather Voucher",
    "2xconvertspeedvoucher": "x2 Convert Speed Voucher",
    "yellowwigglywalkingpersonsticker": "Yellow Walking Wiggly Person Sticker",
    "leftgoldswirledfleuronsticker": "Left Gold Swirl Fleuron Sticker",
    "rightgoldswirledfleuronsticker": "Right Gold Swirl Fleuron Sticker",
    "stickcubskin": "Stick Cub",
    "redfallingbeesmaslightsticker": "Red Beesmas Light Sticker",
    "bluefallingbeesmaslightsticker": "Blue Beesmas Light Sticker",
    "greenfallingbeesmaslightsticker": "Green Beesmas Light Sticker",
    "yellowfallingbeesmaslightsticker": "Yellow Beesmas Light Sticker",
})

# Snowflake pop-ups end after the name. A bracket after it is a source that TOAST_RE reads, or a half-read one.
SNOWFLAKE_RE = re.compile(r"\+\s*(\d[\d,]*)\s*(Snowflakes?)\b(?!\s*[\(\|I])", re.IGNORECASE)

# Require a space before numeric-leading labels so a digit cannot be taken from the amount.
TOAST_RE = re.compile(
    r"\+\s*(\d[\d,]*)\s*((?:[A-Za-z]|(?<=\s)2x)[A-Za-z0-9 \-]{0,47}?)"
    r"\s*[\(\|I]\s*from\s+((?:[A-Za-z]|\d{1,4}[- ]?[A-Za-z])[A-Za-z0-9 '’./\-]{0,63}?)\s*\)",
    re.IGNORECASE,
)


def _source_close(a: str, b: str) -> bool:
    """True when two compacted source names match within one OCR edit."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if min(la, lb) < 5 or abs(la - lb) > 1:
        return False
    if la == lb:
        return sum(x != y for x, y in zip(a, b)) <= 1
    short, long = (a, b) if la < lb else (b, a)
    i = 0
    for ch in long:
        if i < len(short) and ch == short[i]:
            i += 1
    return i == len(short)


def _item_key(name: str):
    """ITEM_META key for a toast name. The live toast pluralizes: "Sunflower Seeds", "Blueberries", "Soft Waxes"."""
    compact = _compact(name)
    singulars = [compact]
    if compact.endswith("ies"):
        singulars.append(compact[:-3] + "y")
    if compact.endswith(("xes", "sses")):
        singulars.append(compact[:-2])
    if compact.endswith("s"):
        singulars.append(compact[:-1])
    if not compact.endswith("s"):
        singulars.append(compact + "s")
    if compact.endswith("y"):
        singulars.append(compact[:-1] + "ies")
    if compact.endswith("x"):
        singulars.append(compact + "es")
    if compact.endswith("die"):
        singulars.append(compact[:-3] + "dice")
    return next((ITEM_BY_NAME[s] for s in singulars if s in ITEM_BY_NAME), None)


def _same_source(a: str, b: str) -> bool:
    """Looser than _source_close, for sticker pings: a few misread letters must not ping one pick-up twice."""
    return SequenceMatcher(None, a, b).ratio() >= 0.75


class ItemMonitor:
    def __init__(self, robloxWindow):
        self.robloxWindow = robloxWindow
        self.collected_items = {}
        self.session_collected_items = {}
        self.item_timeline = {}  # clock minute -> total amount this hour
        self._hourly_reset_at = None
        self.session_item_timeline = {}  # elapsed session minute -> total amount this session
        self.last_detection_time = {}
        self.last_detected_value = {}
        self.start_time = time.time()
        self.query_total = 0
        self.total_items_detected = 0
        self._new_stickers = []  # (name, amount, field) read since the last take_stickers()
        self._sticker_toasts = []  # (key, source, amount, capture ms) of sticker pop-ups still on screen
        self._blank_times = deque(maxlen=32)  # capture ms at which the screen had no pop-up
        self._extra_banner = None  # (digest, rows, retry ms) of the last read beside a template match
        self._templates_loaded_for = None
        self.item_templates = {}
        self.digit_templates = {}
        self.plus_template = None
        # (digest, rows, poll ms, capture ms) or (digest, None, next retry ms, delay ms)
        self._last_ocr_banner = None
        self._ocr_series = {}  # (key, source) -> (high total, visible amounts tuple, last seen ms, missed rows)
        self._template_seen = {}  # key -> (ms, amount) of a pop-up the templates counted and OCR hasn't read yet
        self._ocr_job = None
        self._ocr_blank = False
        self._ocr_unavailable = False
        self._banner_cache = OrderedDict()

    def _scale(self) -> int:
        if getattr(self.robloxWindow, "isRetina", False) or windows_scale.current() > 1:
            return 2
        return max(1, int(round(getattr(self.robloxWindow, "multi", 1) or 1)))

    def _reads_items(self) -> bool:
        """Whether items are counted by text reading. The templates only match text drawn by Windows at 1x."""
        return sys.platform == "darwin" or self._scale() == 2

    def _load_templates(self):
        scale = self._scale()
        if self._templates_loaded_for == scale and self.item_templates:
            return

        items = {}
        for key in TEMPLATE_KEYS:
            path = ASSET_DIR / f"item_{_slug(key)}.png"
            if path.exists():
                items[key] = _load_template(path, scale)

        digits = {}
        for n in range(10):
            path = ASSET_DIR / f"digit_{n}.png"
            if path.exists():
                digits[n] = _load_template(path, scale)

        plus_path = ASSET_DIR / "plus.png"
        self.plus_template = _load_template(plus_path, scale) if plus_path.exists() else None
        self.item_templates = items
        self.digit_templates = digits
        self._templates_loaded_for = scale
        self._banner_cache.clear()

    def reset_hourly(self):
        self._hourly_reset_at = time.time()
        self.collected_items = {}
        self.item_timeline = {}
        # The detection cache spans the hourly rollover: a loot toast can still
        # be on screen when the hour changes, and clearing it would count that
        # same toast again from scratch.

    def get_snapshot(self, session=False):
        # The hourly report snapshots before detect_once. Never wait here: a
        # read still in flight at reset counts in the next hour and the session.
        self._poll_ocr_job()
        collected = self.session_collected_items if session else self.collected_items
        timeline = self.session_item_timeline if session else self.item_timeline
        return {
            "collected_items": dict(collected),
            "session_collected_items": dict(self.session_collected_items),
            "item_timeline": dict(timeline),
            "session_item_timeline": dict(self.session_item_timeline),
            "total_items_detected": self.total_items_detected,
            "query_total": self.query_total,
            "start_time": self.start_time,
        }

    def load_snapshot(self, data):
        if not data:
            return
        self.collected_items = dict(data.get("collected_items") or {})
        self.session_collected_items = dict(
            data.get("session_collected_items")
            or data.get("collected_items")
            or {}
        )
        self.item_timeline = {int(k): int(v) for k, v in (data.get("item_timeline") or {}).items()}
        # Older snapshots predate the session timeline; leave it empty and let the
        # final report fall back to the hourly timeline.
        self.session_item_timeline = {
            int(k): int(v) for k, v in (data.get("session_item_timeline") or {}).items()
        }
        self.total_items_detected = int(data.get("total_items_detected") or 0)
        self.query_total = int(data.get("query_total") or 0)
        if data.get("start_time"):
            self.start_time = float(data["start_time"])

    def _create_haystack(self, stickers=False):
        # Scaled Windows and Retina both use logical bounds but supply 2x pixels for OCR.
        scaled_windows = windows_scale.current() > 1
        coord_scale = 1 if sys.platform == "darwin" or scaled_windows else self._scale()
        w = HAYSTACK_W * coord_scale
        h = HAYSTACK_H * coord_scale
        rw = getattr(self.robloxWindow, "mw", 0) or 0
        rh = getattr(self.robloxWindow, "mh", 0) or 0
        if rw < w or rh < h:
            return None
        if (self._reads_items() or stickers) and rh >= (HAYSTACK_H + OCR_EXTRA_H) * coord_scale:
            h += OCR_EXTRA_H * coord_scale
        if stickers:
            w = min(int(rw), w + OCR_EXTRA_W * coord_scale)
        left = int(self.robloxWindow.mx + rw - w)
        top = int(self.robloxWindow.my + rh - h)
        try:
            if scaled_windows:
                pixels = mssScreenshotNP(left, top, w, h, zoom=2)
                return Image.fromarray(cv2.cvtColor(pixels, cv2.COLOR_BGRA2RGB)).convert("RGBA")
            shot = mssScreenshotPillowRGBA(left, top, w, h)
            return shot if shot.mode == "RGBA" else shot.convert("RGBA")
        except Exception:
            return None

    def _isolate_haystack(self, haystack: Image.Image) -> Image.Image:
        """Crop to the blue toast banner. None when there is no banner on screen."""
        mask = _in_range_mask(np.asarray(haystack, dtype=np.uint8), BANNER_RGB, 2)
        x, y, bw, bh = cv2.boundingRect(mask)
        if bw < 9 or bh < 5:
            return None
        return haystack.crop((x, y, x + bw, y + bh))

    @staticmethod
    def _has_near_blue_pixels(haystack: Image.Image) -> bool:
        """Fast 1x pre-check before upscaling for OCR: skip LANCZOS resize on blank ticks."""
        arr = np.asarray(haystack, dtype=np.uint8)
        if arr.ndim < 3 or arr.shape[0] < 2 or arr.shape[1] < 2:
            return False
        near = _in_range_mask(arr, BANNER_RGB, OCR_BANNER_TOLERANCE + 5)
        return cv2.countNonZero(near) >= 8

    def _ocr_frame(self, haystack: Image.Image) -> Image.Image:
        """The capture at Retina size, which the text reading crop and clean-up are tuned for."""
        if self._scale() == 2:
            return haystack
        return haystack.resize((haystack.width * 2, haystack.height * 2), Image.Resampling.LANCZOS)

    def _isolate_ocr_banner(self, haystack: Image.Image):
        """OCR crop using tolerant near-blue bounds across all stacked rows.

        Uses OCR_BANNER_TOLERANCE so faded banners are still cropped, and spans
        from the first to last wide near-blue row so gaps between stacked bars
        do not drop earlier rows.
        """
        arr = np.asarray(haystack, dtype=np.uint8)
        h, w = arr.shape[:2]
        if h < 1 or w < 1:
            return None
        # Short pop-ups must still count in a wider capture.
        min_width = max(8, _template_width(haystack) // 4)
        near = _in_range_mask(arr, BANNER_RGB, OCR_BANNER_TOLERANCE)
        rows = np.flatnonzero(near.sum(axis=1, dtype=np.int32) >= min_width * 255)
        if len(rows) == 0:
            return None
        min_row, max_row = int(rows[0]), int(rows[-1])
        if max_row - min_row < 3:
            return None
        band = near[min_row:max_row + 1]
        blue = band.sum(axis=0, dtype=np.int32) // 255
        cols = np.flatnonzero(blue >= max(8, len(rows) // 4))
        if len(cols) == 0:
            return None
        runs = np.split(cols, np.flatnonzero(np.diff(cols) > OCR_BANNER_COL_GAP) + 1)
        best = max(runs, key=lambda run: run[-1] - run[0])
        # Shorter bars stacked with a long one must not cut off its ends, so
        # extend to the columns that only part of one bar covers.
        cols = np.flatnonzero(blue >= 8)
        for run in np.split(cols, np.flatnonzero(np.diff(cols) > OCR_BANNER_COL_GAP) + 1):
            if run[0] <= best[0] <= run[-1]:
                best = run
                break
        best_start, best_end = int(best[0]), int(best[-1])
        if best_end - best_start + 1 < min_width:
            return None
        crop = arr[min_row:max_row + 1, best_start:best_end + 1]
        text_mask = _in_range_mask(crop, (255, 255, 255), 95)
        if cv2.countNonZero(text_mask) < OCR_MIN_TEXT_PIXELS:
            return None
        return haystack.crop((best_start, min_row, best_end + 1, max_row + 1))

    @staticmethod
    def _prepare_ocr_image(image: Image.Image) -> Image.Image:
        """Clear non-banner rows and pad with banner blue so fast OCR keeps descenders."""
        rgb_img = image if image.mode == "RGB" else image.convert("RGB")
        arr = np.asarray(rgb_img, dtype=np.uint8)
        is_blue = _in_range_mask(arr, BANNER_RGB, 45)
        is_bar = is_blue.sum(axis=1, dtype=np.int32) >= max(8, arr.shape[1] // 4) * 255
        if not is_bar.any():
            return rgb_img
        cleaned = arr.copy()
        cleaned[~is_bar] = BANNER_RGB
        # Vision can merge two sliding lines just six pixels apart. Look for
        # sustained text, ignoring sparse descenders, and insert blue before
        # the lower line without discarding any rows (even a clipped top line).
        text = cv2.inRange(cleaned, (160, 160, 160), (255, 255, 255)).sum(axis=1, dtype=np.int32) >= 10 * 255
        bands = np.flatnonzero(np.diff(text, prepend=False, append=False)).reshape(-1, 2)
        cuts = [
            start for (prev_start, prev_end), (start, end) in zip(bands, bands[1:])
            if prev_end - prev_start >= 16 and end - start >= 16 and 3 <= start - prev_end <= 8
        ]
        if cuts:
            cleaned = np.insert(cleaned, np.repeat(cuts, OCR_BANNER_PAD), BANNER_RGB, axis=0)
        h, w = cleaned.shape[:2]
        padded = np.empty((h + OCR_BANNER_PAD * 2, w + OCR_BANNER_PAD * 2, 3), dtype=np.uint8)
        padded[:, :] = BANNER_RGB
        padded[OCR_BANNER_PAD:OCR_BANNER_PAD + h, OCR_BANNER_PAD:OCR_BANNER_PAD + w] = cleaned
        return Image.fromarray(padded)

    def _isolate_digits(self, haystack: Image.Image, item_hit):
        if self.plus_template is None:
            return None
        plus_hit = bitmap_matcher.find_bitmap_cython(haystack, self.plus_template, variance=6)
        if not plus_hit or not item_hit:
            return None
        plus_w = self.plus_template.size[0]
        digit_x = plus_hit[0] + plus_w
        digit_w = item_hit[0] - digit_x
        if digit_w <= 0 or digit_x < 0 or digit_x >= haystack.size[0]:
            return None
        return haystack.crop((digit_x, 0, digit_x + digit_w, haystack.size[1]))

    def _detect_digits(self, digits_img: Image.Image) -> int:
        """Read toast quantity via digit templates; special-case 1 vs 4 and 3 vs 8."""
        found = {}
        scale = self._scale()

        def search_digit(n: int):
            needle = self.digit_templates.get(n)
            if needle is None:
                return
            hits = bitmap_matcher.find_all_bitmap_cython(digits_img, needle, variance=1, max_matches=8) or []
            for x, _y in hits:
                if n == 1 and found.get(x - 5 * scale) == 4:
                    continue
                # The 3 mask also matches the bundled 8 at the same x.
                if n == 3 and (found.get(x) == 8 or found.get(x - scale) == 8):
                    continue
                found[x] = n

        for n in (0, 2, 4, 5, 6, 7, 8, 9):
            search_digit(n)
        for n in (1, 3):
            search_digit(n)

        if not found:
            return 0
        return int("".join(str(found[x]) for x in sorted(found)))

    def _prune_ocr_series(self, now):
        """Drop old OCR row state so the source dict stays bounded."""
        stale = [k for k, v in self._ocr_series.items() if now - v[2] >= OCR_SERIES_TTL_MS]
        for k in stale:
            del self._ocr_series[k]
        if len(self._ocr_series) > OCR_SERIES_MAX:
            # Only evict rows already idle past the absent threshold: an active row must
            # stay in the dict, or its next cached read would look like a new pop-up.
            idle = [
                (k, v) for k, v in self._ocr_series.items()
                if now - v[2] >= OCR_ABSENT_MS
            ]
            idle.sort(key=lambda item: item[1][2])
            for k, _v in idle[:len(self._ocr_series) - OCR_SERIES_MAX]:
                del self._ocr_series[k]

    @staticmethod
    def _ocr_amount_growth(high, prev, amounts):
        """Compare visible row amounts with the previous check of one source.

        Returns (amount to add, accepted, new high). ``amounts`` and ``prev`` are
        sorted tuples of the visible amounts, so position and sliding do not matter.
        Extra visible rows (including stacked same-name same-amount rows) count in
        full. A single row whose total grows counts only the increase, so a running
        pop-up counts its final value once. A lower single row is ignored and
        keeps the mark so an OCR misread cannot count twice.
        """
        if amounts == prev:
            return 0, True, high
        prev_left = list(prev)
        curr_left = []
        for n in amounts:
            if n in prev_left:
                prev_left.remove(n)
            else:
                curr_left.append(n)
        if not curr_left:
            return 0, True, high
        if len(curr_left) == 1 and len(prev_left) > 1:
            n = curr_left[0]
            if n > high:
                return n - high, True, n
            return 0, False, high
        extra_new = max(0, len(amounts) - len(prev))
        pair_count = max(0, min(len(prev_left), len(curr_left) - extra_new))
        amount = 0
        accepted = True
        new_high = high
        for i in range(pair_count):
            old = prev_left[i]
            new = curr_left[i]
            if new > old:
                amount += new - old
                new_high = max(new_high, new)
            elif new < old:
                accepted = False
        for n in curr_left[pair_count:]:
            amount += n
            new_high = max(new_high, n)
        if amount == 0 and not accepted:
            return 0, False, high
        return amount, True, new_high

    def _record_ocr_series(self, key, source, amounts, now, continuous=False):
        """Count one (item, source) stream from the rows visible in this check."""
        amounts = tuple(sorted(amounts))
        series = self._ocr_series.get((key, source))
        if series is None:
            high, prev, last_seen, missed = 0, (), None, ()
        else:
            high, prev, last_seen, missed = series
        if last_seen is None or now - last_seen >= OCR_SERIES_TTL_MS:
            amount = sum(amounts)
            high = max(amounts)
            prev = amounts
            last_seen = now
            missed = ()
        elif (now - last_seen >= OCR_ABSENT_MS and not continuous) or now - last_seen >= OCR_NEW_POPUP_MS:
            # Reset past OCR_ABSENT_MS (or OCR_NEW_POPUP_MS even during a retry).
            # Within OCR_NEW_POPUP_MS, a single higher total is growth only.
            # Within OCR_EQUAL_REREAD_MS, a single equal total is treated as a
            # faded reread; skip refreshing last_seen so repeats cannot lock out.
            gap_ms = now - last_seen
            keep_last_seen = False
            if len(amounts) == 1 and amounts[0] > high and gap_ms < OCR_NEW_POPUP_MS:
                amount = amounts[0] - high
                high = amounts[0]
            elif len(amounts) == 1 and amounts[0] == high and gap_ms < OCR_EQUAL_REREAD_MS:
                amount = 0
                keep_last_seen = True
            else:
                amount = sum(amounts)
                high = max(amounts)
            prev = amounts
            if not keep_last_seen:
                last_seen = now
            missed = ()
        else:
            missed = tuple(item for item in missed if now - item[1] < OCR_ABSENT_MS)
            known = tuple(sorted(prev + tuple(n for n, _since in missed)))
            left = list(known)
            added = []
            shared = False
            for n in amounts:
                if n in left:
                    left.remove(n)
                    shared = True
                else:
                    added.append(n)
            if shared and left and added:
                # A partial miss beside a new row: count the new row in full and
                # keep the missing row in grace instead of pairing them as growth.
                amount = sum(added)
                high = max(high, max(added))
                accepted = True
            else:
                amount, accepted, high = self._ocr_amount_growth(high, known, amounts)
            if accepted:
                new_missed = ()
                if left and (amount == 0 or (shared and added)):
                    pending = list(missed)
                    kept = []
                    for n in left:
                        since = now
                        for i, (m, t) in enumerate(pending):
                            if m == n:
                                since = t
                                del pending[i]
                                break
                        kept.append((n, since))
                    new_missed = tuple(sorted(kept))
                prev = amounts
                last_seen = now
                missed = new_missed
        self._ocr_series[(key, source)] = (high, prev, last_seen, missed)
        if amount <= 0:
            return None
        self._record(key, amount, captured=now / 1000)
        return key, amount

    def _canonical_ocr_source(self, key, source, now, extra=()):
        """Reuse an active close source key (or same-frame batch key) so one OCR drop does not split a stream."""
        if (key, source) in self._ocr_series or source in extra:
            return source
        best_source = None
        best_seen = -1
        for (seen_key, seen_source), series in self._ocr_series.items():
            if seen_key != key or now - series[2] >= OCR_SERIES_TTL_MS:
                continue
            if _source_close(seen_source, source) and series[2] > best_seen:
                best_source = seen_source
                best_seen = series[2]
        if best_source is not None:
            return best_source
        for cand in extra:
            if _source_close(cand, source):
                return cand
        return source

    def _note_stickers(self, rows, captured, field):
        """Queue pings for stickers in a text read. Separate from counting: a pop-up pings once
        for as long as it stays on screen, however its source is read."""
        live = [
            toast for toast in self._sticker_toasts
            if captured - toast[3] < OCR_NEW_POPUP_MS
            and not any(toast[3] < blank <= captured for blank in self._blank_times)
        ]
        seen = []
        for key, source, n in sorted((row for row in rows if is_sticker(row[0])), key=lambda row: -row[2]):
            toast = next((t for t in live if t[0] == key and _same_source(t[1], source)), None)
            high = 0
            if toast is not None:
                live.remove(toast)
                high = toast[2]
            if field and n > high:
                self._new_stickers.append((ITEM_META[key]["display"], n - high, field))
            seen.append((key, source, max(n, high), captured))
        # A read that shows other rows but not this one, some time later, means it has gone.
        self._sticker_toasts = seen + [t for t in live if not rows or captured - t[3] < OCR_ABSENT_MS]

    def _record_ocr_rows(self, rows, continuous=False, now=None, wanted=COUNT_ONLY):
        if not wanted[0]:
            return None
        if now is None:
            now = time.time() * 1000
        self._prune_ocr_series(now)
        by_source = {}
        batch_sources = {}
        for key, source, n in rows:
            extra = batch_sources.setdefault(key, [])
            canonical = self._canonical_ocr_source(key, source, now, extra)
            if canonical not in extra:
                extra.append(canonical)
            by_source.setdefault((key, canonical), []).append(n)
        self._continue_template_series(by_source, now)
        recorded = None
        for (key, source), amounts in by_source.items():
            result = self._record_ocr_series(key, source, amounts, now, continuous)
            if recorded is None and result is not None:
                recorded = result
        return recorded

    def _continue_template_series(self, by_source, now):
        """OCR can read a pop-up the templates already counted. Continue its series from their
        amount, so only growth is added."""
        for key in {key for key, _source in by_source}:
            at, n = self._template_seen.get(key, (0, 0))
            if not n or abs(now - at) >= QUICK_DETECTION_WINDOW_MS:
                continue
            # A pop-up's total only grows: a later read shows at least n, an earlier one at most n.
            close = [
                (abs(amount - n), source)
                for (row_key, source), amounts in by_source.items() if row_key == key
                for amount in amounts if (amount >= n if now >= at else amount <= n)
            ]
            if not close:
                continue
            source = min(close)[1]
            high, prev, seen, missed = self._ocr_series.get((key, source), (0, (), None, ()))
            if seen is None or at - seen >= OCR_ABSENT_MS:
                prev, missed = (), ()
            if n not in prev:
                grown = [amount for amount in prev if amount < n][-1:]
                prev = tuple(sorted([amount for amount in prev if amount not in grown] + [n]))
            self._ocr_series[(key, source)] = (max(high, n), prev, at, missed)
            del self._template_seen[key]

    def _ocr_shown(self, key, n, now):
        """The amount OCR already counted for a pop-up that now shows n, or 0."""
        return max((
            amount
            for (row_key, _source), (_high, prev, seen, _missed) in self._ocr_series.items()
            if row_key == key and abs(now - seen) < QUICK_DETECTION_WINDOW_MS
            for amount in prev if amount <= n
        ), default=0)

    def _poll_ocr_job(self):
        job = self._ocr_job
        if job is None or job["thread"].is_alive():
            return None
        self._ocr_job = None
        digest = job["digest"]
        rows = job["rows"]
        self._note_stickers(rows or (), job["captured"], job["wanted"][1])
        # A Windows scale correction during the read must not switch which items the templates own.
        counted = rows or ()
        if job["extra"] or not job["reads_items"]:
            counted = tuple(row for row in counted if is_sticker(row[0]))
        result = None
        if job.get("ended"):
            # Finish against the old totals, then retire them without caching this pre-gap result.
            result = self._record_ocr_rows(counted, continuous=True, now=job["captured"], wanted=job["wanted"])
            self._end_ocr_series()
        elif job["extra"]:
            self._extra_banner = (digest, rows or (), job["captured"] + OCR_RETRY_MS)
            if counted:
                result = self._record_ocr_rows(counted, now=job["captured"], wanted=job["wanted"])
        elif rows:
            previous = self._last_ocr_banner
            # Any empty read on a visible banner is retry continuation, even when
            # the crop digest changed (fade/shift): skip the absent branch so the
            # still-visible rows are not counted again.
            retry = previous is not None and not previous[1]
            self._last_ocr_banner = (digest, rows, time.time() * 1000, job["captured"])
            result = self._record_ocr_rows(counted, retry, now=job["captured"], wanted=job["wanted"])
        else:
            # A worker exception, unlike an import failure, can be transient.
            self._schedule_ocr_retry(digest)
        self._read_waiting_banners(job)
        return result

    def _end_ocr_series(self):
        self._ocr_series.clear()
        self._template_seen.clear()
        self._last_ocr_banner = None

    def _read_waiting_banners(self, job):
        """Read the captures that arrived while this job was busy, oldest first."""
        waiting = job.get("waiting")
        while waiting:
            banner, ended = waiting.popleft()
            self._ocr_fallback(None, *banner)
            if self._ocr_job is not None:
                self._ocr_job["waiting"] = waiting
                self._ocr_job["ended"] = ended
                return
            if ended:
                self._end_ocr_series()

    def _wait_for_reader(self, banner):
        """Queue a capture behind the busy job. ``banner`` is the arguments for _ocr_fallback."""
        job = self._ocr_job
        waiting = job.setdefault("waiting", deque())
        image, _now, wanted, extra, reads_items = banner
        # With no ping to catch, only the first crop after a gap is worth keeping.
        if not wanted[1] and (waiting or not job.get("ended")):
            return
        if waiting and not waiting[-1][1]:
            last_image, _, last_wanted, last_extra, last_reads_items = waiting[-1][0]
            same_mode = (last_wanted, last_extra, last_reads_items) == (wanted, extra, reads_items)
            # A still pop-up must not push out others, and a full list gives up its newest.
            if (same_mode and last_image.tobytes() == image.tobytes()) \
                    or len(waiting) >= OCR_WAITING_MAX:
                waiting.pop()
        if len(waiting) < OCR_WAITING_MAX:
            waiting.append([banner, False])

    def _schedule_ocr_retry(self, digest):
        delay = OCR_RETRY_MS
        previous = self._last_ocr_banner
        if previous is not None and previous[0] == digest and not previous[1]:
            delay = min(previous[3] * 2, OCR_MAX_RETRY_MS)
        self._last_ocr_banner = (digest, None, time.time() * 1000 + delay, delay)

    def _ocr_fallback(self, haystack: Image.Image, image=None, captured=None, wanted=COUNT_ONLY, extra=False,
                      reads_items=None):
        """OCR a banner the templates missed, or with extra, the rows beside one they matched.
        Returns immediately; a worker reads it. Windows at 100% reads only for the sticker ping.
        """
        if reads_items is None:
            reads_items = self._reads_items()
        if not (wanted[1] or (reads_items and wanted[0])) or self._ocr_unavailable:
            return None
        if image is None:
            image = self._isolate_ocr_banner(haystack)
        if image is None:
            return None
        now = time.time() * 1000 if captured is None else captured
        if self._ocr_job is not None:
            # A sticker can show and go during a slow read.
            self._wait_for_reader((image, now, wanted, extra, reads_items))
            return None
        digest = (reads_items, hash(image.tobytes()))
        if extra:
            last = self._extra_banner
            if last is not None and last[0] == digest and (last[1] or now < last[2]):
                self._note_stickers(last[1], now, wanted[1])
                stickers = tuple(row for row in last[1] if is_sticker(row[0]))
                if stickers:
                    self._record_ocr_rows(stickers, now=now, wanted=wanted)
                return None
        cached = None if extra else self._last_ocr_banner
        if cached is not None and cached[0] == digest:
            if cached[1]:
                self._note_stickers(cached[1], now, wanted[1])
                _, rows, polled, seen = cached
                counted = rows if reads_items else tuple(row for row in rows if is_sticker(row[0]))
                if polled > seen and now - polled < OCR_ABSENT_MS:
                    # Identical pixels just after a slow poll confirm continuity,
                    # not a new drop. Refresh only the visible series, even if
                    # the poll took longer than the series TTL.
                    for key, source, _ in counted:
                        stream = (key, self._canonical_ocr_source(key, source, seen))
                        if stream not in self._ocr_series:
                            continue  # not counted on this screen
                        high, prev, _, missed = self._ocr_series[stream]
                        self._ocr_series[stream] = (high, prev, now, missed)
                else:
                    self._record_ocr_rows(counted, now=now, wanted=wanted)
                self._last_ocr_banner = (digest, rows, now, now)
                return None
            if now < cached[2]:
                return None
        try:
            import modules.screen.ocr as ocr
        except Exception:
            self._ocr_unavailable = True
            return None
        job = {"digest": digest, "rows": None, "unavailable": False, "captured": now, "wanted": wanted,
               "extra": extra, "reads_items": reads_items}

        def run():
            try:
                result = ocr.ocrRead(self._prepare_ocr_image(image))
                text = " ".join(t for _box, (t, _conf) in result)
                rows = []
                toasts = TOAST_RE.findall(text)
                toasts += [(amount, name, "no source") for amount, name in SNOWFLAKE_RE.findall(text)]
                for amount, name, source in toasts:
                    key = _item_key(name)
                    source = _compact(source)
                    if key is not None and source:
                        n = int(amount.replace(",", ""))
                        if n > 0:
                            rows.append((key, source, n))
                job["rows"] = tuple(rows)
            except Exception:
                job["unavailable"] = True

        job["thread"] = threading.Thread(target=run, name="ItemMonitorOCR", daemon=True)
        self._ocr_job = job
        try:
            job["thread"].start()
        except Exception:
            self._ocr_job = None
            self._schedule_ocr_retry(digest)
        return None

    def _record_detection(self, key, n, wanted=COUNT_ONLY):
        """Dedup a toast still on screen, then record what it adds. Returns (key, amount)."""
        if n <= 0 or not wanted[0]:
            # Nothing to record, so leave the dedup state alone: resetting last_detected_value
            # to 0 here would let the next +4 read of the same toast count four more.
            return None
        now = time.time() * 1000
        shown = self._ocr_shown(key, n, now)
        last_t = self.last_detection_time.get(key)
        if last_t is not None and (now - last_t) < QUICK_DETECTION_WINDOW_MS:
            shown = max(shown, self.last_detected_value.get(key, 0))
        amount = max(0, n - shown)

        self.last_detection_time[key] = now
        self.last_detected_value[key] = n
        self._template_seen[key] = (now, n)

        if amount <= 0:
            return None

        self._record(key, amount)
        return key, amount

    def _record(self, key, amount, captured=None):
        self.collected_items[key] = self.collected_items.get(key, 0) + amount
        self.session_collected_items[key] = self.session_collected_items.get(key, 0) + amount
        if captured is None:
            minute_slot = datetime.now().minute
        elif self._hourly_reset_at is not None and captured < self._hourly_reset_at:
            # Only the hourly chart moves a late OCR result to the reset minute.
            minute_slot = datetime.fromtimestamp(self._hourly_reset_at).minute
        else:
            minute_slot = datetime.fromtimestamp(captured).minute
        self.item_timeline[minute_slot] = self.item_timeline.get(minute_slot, 0) + amount
        recorded_at = time.time() if captured is None else captured
        elapsed_slot = max(0, int((recorded_at - self.start_time) // 60))
        self.session_item_timeline[elapsed_slot] = self.session_item_timeline.get(elapsed_slot, 0) + amount
        self.total_items_detected += 1

    def take_stickers(self):
        """Stickers to announce that were read since the last call, each pick-up once."""
        stickers, self._new_stickers = self._new_stickers, []
        return stickers

    def detect_once(self, wanted=COUNT_ONLY):
        """One detection pass. Safe to call ~every second from the hourly background loop.

        wanted can be a function, which is then asked at the moment of the screen capture.
        """
        self._load_templates()
        # _record_ocr_rows prunes at capture time. Pruning here could expire
        # the preceding frame before a delayed worker has compared against it.
        completed = self._poll_ocr_job()
        if callable(wanted):
            wanted = wanted()
        reads_items = self._reads_items()
        haystack = self._create_haystack(bool(wanted[1]))
        self.query_total += bool(wanted[0])
        reading = bool(wanted[1]) or (reads_items and bool(wanted[0]))
        previous_blank = self._ocr_blank
        self._ocr_blank = False
        if haystack is None or not self.item_templates:
            self._last_ocr_banner = None
            return completed

        template_area = haystack
        # MSS may return points or backing pixels. Only trim an extended
        # capture, never a legacy frame of the original height.
        width = _template_width(haystack)
        pixels = width // HAYSTACK_W
        tall = pixels and haystack.height == (HAYSTACK_H + OCR_EXTRA_H) * pixels
        if tall or width != haystack.width:
            template_area = haystack.crop((haystack.width - width, OCR_EXTRA_H * pixels if tall else 0,
                                           haystack.width, haystack.height))
        banner = self._isolate_haystack(template_area)
        if banner is None:
            if reading:
                if (
                    self._scale() == 2
                    or "_isolate_ocr_banner" in self.__dict__
                    or self._has_near_blue_pixels(haystack)
                ):
                    haystack = self._ocr_frame(haystack)
                    ocr_banner = self._isolate_ocr_banner(haystack)
                else:
                    ocr_banner = None
                if ocr_banner is not None:
                    self._ocr_fallback(haystack, ocr_banner, wanted=wanted, reads_items=reads_items)
                    return completed
                self._last_ocr_banner = None
                # Only two successive captures with neither kind of banner
                # end a series early. Empty OCR reads are not evidence.
                self._ocr_blank = True
                if previous_blank:
                    self._blank_times.append(time.time() * 1000)
                    if self._ocr_job is None:
                        self._ocr_series.clear()
                        self._template_seen.clear()
                    elif self._ocr_job.get("waiting"):
                        self._ocr_job["waiting"][-1][1] = True  # the gap follows the newest capture
                    else:
                        self._ocr_job["ended"] = True
            return completed

        scale = self._scale()
        cache_key = (
            scale,
            banner.size,
            banner.mode,
            hashlib.blake2b(banner.tobytes(), digest_size=16).digest(),
        )
        # Only the bitmap search is reusable. Counting and OCR depend on timing
        # and the full capture, including rows outside the template crop.
        cached = self._banner_cache.get(cache_key)
        if cached is not None:
            self._banner_cache.move_to_end(cache_key)
        else:
            cached = (None, 0)
            for key, needle in self.item_templates.items():
                hit = bitmap_matcher.find_bitmap_cython(banner, needle, variance=0)
                if hit:
                    digits = self._isolate_digits(banner, hit)
                    if digits is not None:
                        cached = (key, self._detect_digits(digits))
                    break
            self._banner_cache[cache_key] = cached
            if len(self._banner_cache) > BANNER_CACHE_MAX:
                self._banner_cache.popitem(last=False)

        matched_key, n = cached
        if matched_key and n > 0:
            # The template path owns this toast; drop the OCR digest.
            self._last_ocr_banner = None
            result = self._record_detection(matched_key, n, wanted)
            if wanted[1]:
                # A sticker can be stacked above the matched item.
                self._ocr_fallback(self._ocr_frame(haystack), wanted=wanted, reads_items=reads_items, extra=True)
            return result

        if not reading:
            return None
        self._ocr_fallback(self._ocr_frame(haystack), wanted=wanted, reads_items=reads_items)
        return completed

    @staticmethod
    def sorted_items(collected_items, exclude=("Honey",)):
        grouped = {cat: [] for cat in CATEGORY_ORDER}
        for key, qty in (collected_items or {}).items():
            if key in exclude:
                continue
            meta = ITEM_META.get(key, {"display": key, "category": "Material", "icon": _slug(key)})
            cat = meta.get("category", "Material")
            grouped[cat].append({
                "key": key,
                "name": meta.get("display", key),
                "qty": int(qty),
                "icon": meta.get("icon", _slug(key)),
                "category": cat,
            })
        result = []
        for cat in CATEGORY_ORDER:
            items = sorted(grouped[cat], key=lambda x: x["qty"], reverse=True)
            result.extend(items)
        return result

    @staticmethod
    def top_items(collected_items, limit=3, exclude=("Honey", "Treat")):
        items = [
            {
                "key": k,
                "name": ITEM_META.get(k, {}).get("display", k),
                "qty": int(v),
                "icon": ITEM_META.get(k, {}).get("icon", _slug(k)),
            }
            for k, v in (collected_items or {}).items()
            if k not in exclude
        ]
        items.sort(key=lambda x: x["qty"], reverse=True)
        return items[:limit]


def _qty_text(qty) -> str:
    """Whole item counts read as 10, not 10.00. Thousands keep the short form, such as 1.50K."""
    return str(int(qty)) if abs(qty) < 1000 else millify(qty, "compact")


def generate_item_report(snapshot, setdat=None, report_type="hourly", output_path="itemReport.png"):
    """
    Draw a standalone Item Monitor report and save to disk.
    Returns (output_path, embed_fields) or (None, None) if there is nothing to show.
    """
    setdat = setdat or {}
    collected = (snapshot or {}).get("collected_items") or {}
    if not collected:
        return None, None

    from modules.reports.theme import resolveReportTheme

    gui_theme = setdat.get("gui_theme", "Brown")
    theme = resolveReportTheme(gui_theme, setdat)
    time_format = setdat.get("hourly_report_time_format", 24)

    drawer = ItemReportDrawer(time_format=time_format, theme=theme)
    canvas = drawer.draw(snapshot, report_type=report_type)
    canvas.convert("RGB").save(output_path)

    fields = []
    items = ItemMonitor.sorted_items(collected)[:len(ITEM_META)]
    for item in items[:15]:
        qty = _qty_text(item["qty"])
        fields.append(f"+{qty} {item['name']}")
    if len(items) > 15:
        fields.append(f"and {len(items) - 15} more (see image)")
    embed_fields = [{"name": "Items Gained", "value": "\n".join(fields), "inline": False}] if fields else None
    return output_path, embed_fields


class ItemReportDrawer:
    """Standalone Item Monitor report image."""

    CARD_COLUMNS = 12
    CARD_LIMIT = 2 * CARD_COLUMNS  # Leave room for the timeline.

    def __init__(self, time_format=24, theme="brown"):
        from modules.reports.drawer import HourlyReportDrawer
        # Reuse theme/palette construction from the hourly drawer
        base = HourlyReportDrawer(time_format=time_format, theme=theme)
        self.backgroundColor = base.baseBackgroundColor
        self.panelColor = base.panelColor
        self.panelOutline = base.panelOutline
        self.bodyColor = base.bodyColor
        self.subtleColor = base.subtleColor
        self.graphBgColor = base.graphBgColor
        self.graphGridColor = base.graphGridColor
        self.itemCardColor = base.itemCardColor
        self.itemCardTopColor = base.itemCardTopColor
        self.time_format = time_format
        self._base = base

    def getFont(self, weight, fontSize):
        return self._base.getFont(weight, fontSize)

    def _fitText(self, text, maxWidth, weight="semibold", size=40, minSize=18):
        size = int(size)
        while size > minSize:
            font = self.getFont(weight, size)
            bbox = self.draw.textbbox((0, 0), str(text), font=font)
            if bbox[2] - bbox[0] <= maxWidth:
                return font
            size -= 2
        return self.getFont(weight, minSize)

    def _drawPanel(self, box, title=None, titleSize=48):
        x, y, w, h = box
        self.draw.rounded_rectangle(
            (x, y, x + w, y + h), radius=20,
            fill=self.panelColor, outline=self.panelOutline, width=5,
        )
        if title:
            font = self.getFont("bold", titleSize)
            bbox = self.draw.textbbox((0, 0), title, font=font)
            self.draw.text(
                (x + (w - (bbox[2] - bbox[0])) / 2, y + 10),
                title, font=font, fill=self.bodyColor,
            )

    def draw(self, snapshot, report_type="hourly"):
        from modules.misc.settingsManager import getMacroVersion

        collected = (snapshot or {}).get("collected_items") or {}
        timeline = (snapshot or {}).get("item_timeline") or {}
        self.start_time = (snapshot or {}).get("start_time")
        self._base.hourStart = (snapshot or {}).get("hour_start")
        timeline_is_session = (snapshot or {}).get("timeline_is_session")
        session_duration = (snapshot or {}).get("session_duration")
        sorted_items = ItemMonitor.sorted_items(collected)[:len(ITEM_META)]
        top = ItemMonitor.top_items(collected, limit=3)

        W, H = 4000, 1100
        overflow = sorted_items[self.CARD_LIMIT:]
        cols, row_h = 6, 36
        rows = (len(overflow) + cols - 1) // cols
        extra = 130 + rows * row_h if rows else 0
        self.canvas = Image.new("RGBA", (W, H + extra), (*self.backgroundColor, 255))
        self.draw = ImageDraw.Draw(self.canvas)

        if overflow:
            self._drawPanel((50, H, W - 100, extra - 50), "More Items", titleSize=36)
            col_w = (W - 160) // cols
            for i, item in enumerate(overflow):
                row, col = divmod(i, cols)
                text = f"+{_qty_text(item['qty'])}  {item['name']}"
                font = self._fitText(text, col_w - 30, size=24)
                self.draw.text((80 + col * col_w, H + 60 + row * row_h), text, font=font, fill=self.bodyColor)

        items_region = (50, 50, 2900, 1000)
        this_hour_region = (3000, 50, 950, 500)
        info_region = (3000, 600, 950, 450)

        self._drawPanel(items_region, "Items Gained")
        self._drawPanel(this_hour_region, "This Hour" if report_type == "hourly" else "This Session")
        self._drawPanel(info_region, "ItemMonitor")

        self._drawItemCards(items_region, sorted_items)
        self._drawTimeline(items_region, timeline, timeline_is_session, session_duration)
        self._drawTopThree(this_hour_region, top)

        # Info panel
        ix, iy, iw, ih = info_region
        if session_duration is not None:
            uptime = max(0.0, float(session_duration))
        else:
            uptime = max(0, time.time() - float((snapshot or {}).get("start_time") or time.time()))
        uptime_str = formatHMS(uptime)
        qps = 0.0
        if uptime > 0:
            qps = float((snapshot or {}).get("query_total") or 0) / uptime
        total_detected = int((snapshot or {}).get("total_items_detected") or 0)

        lines = [
            f"Total Items Detected: {total_detected}",
            f"Queries Per Sec: {qps:.2f}",
            f"Uptime: {uptime_str}",
        ]
        font = self.getFont("semibold", 36)
        y = iy + 80
        for line in lines:
            bbox = self.draw.textbbox((0, 0), line, font=font)
            self.draw.text((ix + (iw - (bbox[2] - bbox[0])) / 2, y), line, font=font, fill=self.subtleColor)
            y += 52

        # Footer branding
        footer_font = self.getFont("semibold", 32)
        version_text = f"Fuzzy Macro v{getMacroVersion()}"
        bbox = self.draw.textbbox((0, 0), version_text, font=footer_font)
        self.draw.text(
            (ix + (iw - (bbox[2] - bbox[0])) / 2, iy + ih - 60),
            version_text, font=footer_font, fill=(180, 123, 209),
        )
        return self.canvas

    @staticmethod
    def _itemIcon(key, size):
        path = icon_path(key)
        return _loadIcon(path, (size, size), Image.Resampling.LANCZOS) if path else None

    def _drawCardName(self, name, x, y, width, has_icon, top=False):
        weight, size, minimum = ("bold", 30, 16) if top else ("semibold", 28, 14)
        font = self._fitText(name, width - 20, weight, size, minimum)
        box = self.draw.textbbox((0, 0), name, font=font)
        offset = 160 if top else 12
        if box[2] - box[0] > width - 20 and " " in name:
            # Balance two lines, using the empty icon area when available.
            split = min((i for i, ch in enumerate(name) if ch == " "), key=lambda i: abs(2 * i - len(name)))
            name = name[:split] + "\n" + name[split + 1:]
            font = self._fitText(name, width - 20, weight, 14 if has_icon else 24, 12)
            box = self.draw.textbbox((0, 0), name, font=font, align="center")
            if not has_icon:
                offset = ((210 if top else 160) - box[3]) / 2
        self.draw.text(
            (x + (width - (box[2] - box[0])) / 2, y + offset), name,
            font=font, fill=self.bodyColor if top else self.subtleColor, align="center",
        )

    def _drawItemCards(self, region, sorted_items):
        x, y, w, h = region
        card_w, card_h = 200, 220
        pad = 30
        start_x = x + pad
        start_y = y + 80

        for i, item in enumerate(sorted_items[:self.CARD_LIMIT]):
            row, col = divmod(i, self.CARD_COLUMNS)
            cx = start_x + col * (card_w + pad)
            cy = start_y + row * (card_h + pad)
            self.draw.rounded_rectangle(
                (cx, cy, cx + card_w, cy + card_h),
                radius=15, fill=self.itemCardColor, outline=self.panelOutline, width=3,
            )

            icon_size = 100
            icon = self._itemIcon(item["key"], icon_size)
            if icon is not None:
                self.canvas.paste(icon, (cx + (card_w - icon_size) // 2, cy + 50), icon)

            self._drawCardName(item["name"], cx, cy, card_w, icon is not None)

            qty_text = f"+{_qty_text(item['qty'])}"
            qty_font = self.getFont("bold", 36)
            qty_bbox = self.draw.textbbox((0, 0), qty_text, font=qty_font)
            self.draw.text(
                (cx + (card_w - (qty_bbox[2] - qty_bbox[0])) / 2, cy + 160),
                qty_text, font=qty_font, fill=(54, 203, 54),
            )

    def _drawTimeline(self, region, timeline, timeline_is_session=None, session_duration=None):
        x, y, w, h = region
        graph = (x + 100, y + h - 210, w - 200, 120)
        gx, gy, gw, gh = graph

        # Opaque background — ImageDraw alpha would leave holes in the PNG.
        self.draw.rounded_rectangle(
            (gx - 20, gy - 10, gx + gw + 20, gy + gh + 10),
            radius=12, fill=self.graphBgColor, outline=self.graphGridColor, width=2,
        )
        for i in range(7):
            px = gx + gw * i / 6
            self.draw.line((px, gy, px, gy + gh), fill=self.graphGridColor, width=2)
        self.draw.line((gx, gy + gh / 2, gx + gw, gy + gh / 2), fill=self.graphGridColor, width=2)

        timeline = timeline or {}
        if timeline_is_session:
            # Session timelines are keyed by elapsed minutes, so the graph spans
            # the recorded session length instead of the 60 minutes of the current hour.
            max_minute = max(map(int, timeline), default=0)
            elapsed_minute = max(0, int(float(session_duration or 0) // 60))
            span = max(60, max_minute + 1, elapsed_minute)
            # Round up to a whole 6-minute label step so the X-axis labels are clean.
            span = ((span + 5) // 6) * 6
            values = [0] * span
            for key, count in timeline.items():
                if 0 <= int(key) < span:
                    values[int(key)] += int(count or 0)
            labels = [formatHMS(span * 60 * i / 6) for i in range(7)]
        else:
            # Hourly reports sent in the first minute cover the hour that just ended; later ones say which hour.
            labels = self._base._timeLabels()
            values = [int(timeline.get(m, timeline.get(str(m), 0)) or 0) for m in range(60)]
            span = 60

        label_font = self.getFont("bold", 24)
        for i, label in enumerate(labels):
            bbox = self.draw.textbbox((0, 0), label, font=label_font)
            self.draw.text(
                (gx + gw * i / 6 - (bbox[2] - bbox[0]) / 2, gy + gh + 18),
                label, font=label_font, fill=self.bodyColor,
            )

        max_val = max(values) if values else 0
        # Y labels
        y_font = self.getFont("bold", 22)
        for label, ratio in ((str(max_val or 0), 0), (str((max_val or 0) // 2), 0.5), ("0", 1)):
            bbox = self.draw.textbbox((0, 0), label, font=y_font)
            self.draw.text(
                (gx - 20 - (bbox[2] - bbox[0]), gy + gh * ratio - 12),
                label, font=y_font, fill=self.bodyColor,
            )

        if max_val <= 0:
            return

        bar_w = gw / span
        pad = min(2.0, bar_w / 4)
        for minute, count in enumerate(values):
            if count <= 0:
                continue
            bar_h = gh * count / max_val
            bx = gx + bar_w * minute + pad
            by = gy + gh - bar_h
            right = max(bx + 1, bx + bar_w - pad * 2)
            self.draw.rectangle((bx, by, right, gy + gh), fill=(0, 255, 0))
            self.draw.rectangle((bx, by, right, gy + gh), outline=(0, 170, 0), width=1)

    def _drawTopThree(self, region, top_items):
        x, y, w, h = region
        if not top_items:
            empty_font = self.getFont("semibold", 36)
            text = "No items yet"
            bbox = self.draw.textbbox((0, 0), text, font=empty_font)
            self.draw.text(
                (x + (w - (bbox[2] - bbox[0])) / 2, y + h / 2),
                text, font=empty_font, fill=self.subtleColor,
            )
            return

        colors = [(255, 215, 0), (192, 192, 192), (205, 127, 50)]
        card_w, card_h = 280, 360
        spacing = 20
        total_w = card_w * min(3, len(top_items)) + spacing * (min(3, len(top_items)) - 1)
        start_x = x + (w - total_w) / 2
        start_y = y + 80

        for rank, item in enumerate(top_items[:3]):
            cx = start_x + rank * (card_w + spacing)
            cy = start_y
            self.draw.rounded_rectangle(
                (cx, cy, cx + card_w, cy + card_h),
                radius=15, fill=self.itemCardTopColor, outline=colors[rank], width=4,
            )

            icon_size = 100
            icon = self._itemIcon(item["key"], icon_size)
            if icon is not None:
                self.canvas.paste(icon, (int(cx + (card_w - icon_size) / 2), int(cy + 40)), icon)

            self._drawCardName(item["name"], cx, cy, card_w, icon is not None, top=True)

            qty_text = f"+{_qty_text(item['qty'])}"
            qty_font = self.getFont("bold", 36)
            qty_bbox = self.draw.textbbox((0, 0), qty_text, font=qty_font)
            self.draw.text(
                (cx + (card_w - (qty_bbox[2] - qty_bbox[0])) / 2, cy + 210),
                qty_text, font=qty_font, fill=(0, 255, 0),
            )

            rank_text = f"#{rank + 1}"
            rank_font = self.getFont("bold", 56)
            rank_bbox = self.draw.textbbox((0, 0), rank_text, font=rank_font)
            self.draw.text(
                (cx + (card_w - (rank_bbox[2] - rank_bbox[0])) / 2, cy + 270),
                rank_text, font=rank_font, fill=colors[rank],
            )
