"""Static Bee Swarm Simulator data used by the macro."""
import json
import math
from pathlib import Path
from modules.misc import hive_colors
from modules.quest_planning import load_quest_catalog

import cv2
import numpy as np

# getNewQuest result: the giver asked to take stickers or items, and the macro said No.
# Kept here so the GUI, which imports macro_loop, does not load the OCR code.
HAND_IN_DECLINED = "hand in declined"

SPROUT_RARITIES = (
    "legendary",
    "supreme",
    "sticker",
    "gummy",
    "debug",
    "festive",
    "moon",
    "epic",
    "rare",
    "common",
)
SPROUT_REPLANT_FALLBACK_SECONDS = {
    "common": 15,
    "rare": 30,
    "moon": 45,
    "epic": 60,
    "gummy": 75,
    "festive": 75,
    "legendary": 90,
    "supreme": 120,
    "sticker": 120,
    "debug": 120,
}
STICKER_SPROUT_SPAWN_MINUTE_OF_DAY = (2 * 60) + 30
STICKER_SPROUT_INTERVAL_SECONDS = 3 * 60 * 60
STICKER_SPROUT_COLLECTION_WINDOW_SECONDS = 12 * 60

#data for collectable objectives
#[besideE text, movement key, max cooldowns]
collectData = { 
    "wealth_clock": [["use"], "w", 1*60*60], #1hr
    "honey_dispenser": [["use", "honey"], "a", 1*60*60], #1hr
    "blueberry_dispenser": [["use", "dispenser"], "a", 4*60*60], #4hr
    "strawberry_dispenser": [["use", "dispenser"], None, 4*60*60], #4hr
    "coconut_dispenser": [["use", "dispenser"], "s", 4*60*60], #4hr
    "royal_jelly_dispenser": [["claim", "royal"], "a",22*60*60], #22hr
    "treat_dispenser": [["use", "treat"], "w", 1*60*60], #1hr
    "ant_pass_dispenser": [["use", "free", "ant pass", "antpass"], "w", 2*60*60], #2hr
    # "Spend 10 Tickets to Use the Ant Pass Dispenser" — same inventory cap as free
    "buy_ant_pass": [["spend", "ticket"], "w", 0],
    "robo_pass_dispenser": [["use", "free", "robo", "pass", "passes"], None, 22*60*60], #22hr
    "glue_dispenser": [["use", "glue"], None, 22*60*60], #22hr
    "stockings": [["check", "inside", "stocking"], "a", 1*60*60], #1hr
    "wreath": [["admire", "honey"], "a", 30*60], #30mins
    "feast": [["dig", "beesmas"], "s", 1.5*60*60], #1.5hr
    "gingerbread": [["gingerbread", "inside", "check"], None, 2*60*60], #2hr
    "samovar": [["heat", "samovar", "strange"], "w", 6*60*60], #6hr
    "snow_machine": [["activ", "machine"], None, 2*60*60], #2hr
    "lid_art": [["gander", "onett", "art"], "s", 8*60*60], #8hr
    "candles": [["admire", "candle", "honey"], "w", 4*60*60], #4hr
    "gummy_beacon": [["gummy", "beacon", "siege", "satellite", "satelite", "vibes", "progress"], None, 8*60*60], #8hr
    "memory_match": [["spend", "play"], "a", 2*60*60], #2hr
    "mega_memory_match": [["spend", "play"], "w", 4*60*60], #4hr
    "extreme_memory_match": [["spend", "play"], "w", 8*60*60], #8hr
    "winter_memory_match": [["spend", "play"], "a", 4*60*60], #4hr
    "honeystorm": [["sum", "honey", "mmon", "storm"], "s", 4*60*60], #4hr
    "wind_shrine": [["inspect", "wind", "shrine"], None, 1*60*60], #1hr
}

#collects and quest givers whose path starts by going to a field: walked from the ramp when that field is
fieldTripFields = {"blue_booster": "blue flower", "red_booster": "rose", "wind_shrine": "pepper", "bucko bee": "blue flower"}

#these collects are added seperately as they need to be handled seperately instead of being iterated through by the main loop
fieldBoosterData = {
    #two halves of "booster", so one misread letter still leaves a match. Not "use": the Instant Converter says that too, and can cost a Ticket
    "blue_booster": [["boo", "ster"], "w", 45*60], #45mins
    "red_booster": [["boo", "ster"], "s", 45*60], #45mins
    "mountain_booster": [["boo", "ster"], None, 45*60], #45mins
}

mergedCollectData = {**collectData, **fieldBoosterData}
mergedCollectData["sticker_stack"] = [["add", "sticker"], None, 0]
mergedCollectData["sticker_sprout"] = [["sticker", "sprout"], None, 3*60*60]

windShrineDonationItems = [
    "ticket", "tickets",
    "gumdrops",
    "coconut", "coconuts",
    "stinger", "stingers",
    "micro-converter", "micro-converters", "micro converter", "micro converters",
    "honeysuckle", "honeysuckles",
    "whirligig", "whirligigs",
    "field dice",
    "smooth dice",
    "loaded dice",
    "jelly beans",
    "red extract", "red extracts",
    "blue extract", "blue extracts",
    "glitter",
    "glue", "glues",
    "oil", "oils",
    "enzymes",
    "tropical drink", "tropical drinks",
    "purple potion", "purple potions",
    "marshmallow bee", "marshmallow bees",
    "magic bean", "magic beans",
    "festive bean", "festive beans",
    "cloud vial", "cloud vials",
    "night bell", "night bells",
    "box-o-frogs", "boxes-o-frogs", "box o frogs", "boxes o frogs",
    "ant pass", "ant passes",
    "treat", "treats",
    "atomic treat", "atomic treats",
    "star treat", "star treats",
    "sunflower seed", "sunflower seeds",
    "strawberry", "strawberries",
    "pineapple", "pineapples",
    "blueberry", "blueberries",
    "bitterberry", "bitterberries",
    "neonberry", "neonberries",
    "moon charm", "moon charms",
    "soft wax", "soft waxes",
    "hard wax", "hard waxes",
    "caustic wax", "caustic waxes",
    "swirled wax", "swirled waxes",
    "turpentine", "turpentines",
    "basic egg", "basic eggs", "honey bee egg",
    "silver egg", "silver eggs",
    "gold egg", "gold eggs",
    "diamond egg", "diamond eggs",
    "mythic egg", "mythic eggs",
    "star egg", "star eggs",
    "gifted silver egg", "gifted silver eggs",
    "gifted gold egg", "gifted gold eggs",
    "gifted diamond egg", "gifted diamond eggs",
    "gifted mythic egg", "gifted mythic eggs",
    "royal jelly", "royal jellies",
    "star jelly", "star jellies",
    "super smoothie", "super smoothies",
]

#werewolf is a unique one. There is only one, but it can be triggered from pine, pumpkin or cactus
regularMobQuantitiesInFields = {
    "rose": {
        "scorpion": 2
    },
    "pumpkin": {
        "werewolf": 1
    },
    "cactus": {
        "werewolf": 1
    },
    "spider": {
        "spider": 1
    },
    "clover": {
        "ladybug": 1,
        "rhinobeetle": 1
    },
    "strawberry": {
        "ladybug": 2,
    },
    "bamboo": {
        "rhinobeetle": 2
    },
    "mushroom": {
        "ladybug": 1
    },
    "blue flower": {
        "rhinobeetle": 1
    },
    "pineapple": {
        "mantis": 1,
        "rhinobeetle": 1
    },
    "pine tree": {
        "mantis": 2,
        "werewolf": 1
    },
}
regularMobTypesInFields = {k: list(v) for k, v in regularMobQuantitiesInFields.items()}

mobRespawnTimes = {
    "ladybug": 5*60, #5mins
    "rhinobeetle": 5*60, #5mins
    "spider": 30*60, #30mins
    "mantis": 20*60, #20mins
    "scorpion": 20*60, #20mins
    "werewolf": 60*60 #1hr
}
bossRespawnTimes = {"coconut_crab": 36*60*60, "king_beetle": 24*60*60,
                    "tunnel_bear": 48*60*60, "stump_snail": 96*60*60}

def mobRespawnFactor(settings):
    """The share of a mob's respawn time left after the bonuses set in Config."""
    factor = 1
    factor -= 0.15 if settings["gifted_vicious"] else 0
    factor -= settings["stick_bug_amulet"]/100
    factor -= settings["icicles_beequip"]/100
    return factor

# Define the color range for reset detection (in HSL color space)
#white color respawn pad
resetLower1 = np.array([0, 102, 0])  # Lower bound of the color (H, L, S)
resetUpper1 = np.array([40, 255, 30])  # Upper bound of the color (H, L, S)
#balloon color
resetLower2 = np.array([105, 140, 210])  # Lower bound of the color (H, L, S)
resetUpper2 = np.array([120, 220, 255])  # Upper bound of the color (H, L, S)
#the yellow walls around a hive
hiveWallLower = np.array([14, 130, 0])  # Lower bound of the color (H, S, V)
hiveWallUpper = np.array([32, 255, 255])  # Upper bound of the color (H, S, V)
resetKernel = cv2.getStructuringElement(cv2.MORPH_RECT,(16,10))


#store planter's growth data
#[growth time in secs, (list of bonus fields), bonus growth from fields]
planterGrowthData = {
    "paper": [1*60*60, (), 0], #1hr
    "ticket": [2*60*60, (), 0], #2hr
    "festive": [4*60*60, (), 0], #4hr
    "sticker": [3*60*60, (), 0], #3hr
    "plastic": [2*60*60, (), 0], #2hr
    "candy": [4*60*60, ("strawberry", "pineapple", "coconut"), 0.25], #4hr
    "red clay": [6*60*60, ("sunflower", "dandelion", "mushroom", "clover", "strawberry", "pineapple", "stump", "cactus", "pumpkin", "rose", "mountain top", "pepper", "coconut"), 0.25], #6hr
    "blue clay": [6*60*60, ("sunflower", "dandelion", "blue flower", "clover", "bamboo", "pineapple", "stump", "cactus", "pumpkin", "pine tree", "mountain top", "coconut"), 0.25], #6hr
    "tacky": [8*60*60, ("sunflower", "dandelion", "mushroom", "blue flower", "clover"), 0.25], #8hr
    "pesticide": [10*60*60, ("bamboo", "spider", "strawberry"), 0.3], #10hr
    "heat-treated": [12*60*60, ("sunflower", "dandelion", "mushroom", "clover", "strawberry", "pineapple", "stump", "cactus", "pumpkin", "rose", "mountain top", "pepper", "coconut"), 0.5], #12hr
    "hydroponic": [12*60*60, ("sunflower", "dandelion", "blue flower", "clover", "bamboo", "pineapple", "stump", "cactus", "pumpkin", "pine tree", "mountain top", "coconut"), 0.5], #12hr
    "petal": [14*60*60, ("sunflower", "dandelion", "blue flower", "mushroom", "clover", "bamboo", "strawberry", "spider", "pineapple", "stump", "cactus", "pumpkin", "pine tree", "rose", "coconut", "pepper"), 0.5], #14hrs
    "planter of plenty": [16*60*60, ("pepper", "stump", "coconut", "mountain top"), 0.5] #16hr
}

#a list of all items that can be crafted by the blender in order
blenderItems = ["red extract", "blue extract", "enzymes", "oil", "glue", "tropical drink", "gumdrops", "moon charm",
    "glitter",
    "star jelly",
    "purple potion",
    "soft wax",
    "hard wax",
    "swirled wax",
    "caustic wax",
    "field dice",
    "smooth dice",
    "loaded dice",
    "super smoothie",
    "turpentine"]

# what one craft of each Blender item takes, from the wiki. Each craft makes one.
blenderRecipes = {
    "red extract": {"royal jelly": 10, "strawberry": 50},
    "blue extract": {"royal jelly": 10, "blueberry": 50},
    "enzymes": {"royal jelly": 10, "pineapple": 50},
    "oil": {"royal jelly": 10, "sunflower seed": 50},
    "glue": {"royal jelly": 10, "gumdrops": 50},
    "tropical drink": {"coconut": 10, "enzymes": 2, "oil": 2},
    "gumdrops": {"pineapple": 3, "strawberry": 3, "blueberry": 3},
    "moon charm": {"royal jelly": 1, "pineapple": 5, "gumdrops": 5},
    "glitter": {"moon charm": 25, "magic bean": 1},
    "star jelly": {"royal jelly": 100, "glitter": 3},
    "purple potion": {"neonberry": 3, "red extract": 3, "blue extract": 3, "glue": 3},
    "soft wax": {"honeysuckle": 5, "oil": 1, "enzymes": 1, "royal jelly": 10},
    "hard wax": {"soft wax": 3, "enzymes": 3, "bitterberry": 33, "royal jelly": 33},
    "swirled wax": {"hard wax": 3, "soft wax": 9, "purple potion": 6, "royal jelly": 3333},
    "caustic wax": {"hard wax": 5, "enzymes": 5, "neonberry": 25, "royal jelly": 5252},
    "field dice": {"soft wax": 1, "whirligig": 1, "red extract": 1, "blue extract": 1},
    "smooth dice": {"field dice": 3, "soft wax": 3, "whirligig": 3, "oil": 3},
    "loaded dice": {"smooth dice": 3, "hard wax": 3, "oil": 3, "glue": 1},
    "super smoothie": {"neonberry": 3, "star jelly": 3, "purple potion": 3, "tropical drink": 6},
    "turpentine": {"super smoothie": 10, "caustic wax": 10, "star jelly": 100, "honeysuckle": 1000},
}


def blenderQueue(settings):
    """(item, amount, rounds) for each Blender slot with something left to craft. The amount of a Max slot,
    which only the game knows, is "max", and the rounds of a Max or endlessly repeating slot are "max" or
    "endless"."""
    queue = []
    for slot in range(1, settings.get("blender_slots", 0) + 1):
        item = settings.get(f"blender_item_{slot}", "none")
        endless = settings.get(f"blender_repeat_inf_{slot}", False)
        repeat = settings.get(f"blender_repeat_{slot}", 0)
        if item not in blenderRecipes or not (endless or repeat > 0):
            continue
        useMax = settings.get(f"blender_quantity_max_{slot}", False)
        amount = "max" if useMax else settings.get(f"blender_quantity_{slot}", 1)
        queue.append((item, amount, "endless" if endless else "max" if useMax else repeat))
    return queue


def blenderMaterials(queue):
    """The materials to have before crafting a blenderQueue. Slots take turns, as in the macro, and what an
    earlier craft makes goes towards a later one. A Max or endless slot is counted once, and a Max amount
    as one item."""
    jobs = [(item, 1 if amount == "max" else amount, rounds if isinstance(rounds, int) else 1)
            for item, amount, rounds in queue]
    made, needed = {}, {}
    for turn in range(max((rounds for _, _, rounds in jobs), default=0)):
        for item, amount, rounds in jobs:
            if turn >= rounds:
                continue
            for ingredient, each in blenderRecipes[item].items():
                used = min(made.get(ingredient, 0), each * amount)
                made[ingredient] = made.get(ingredient, 0) - used
                if each * amount > used:
                    needed[ingredient] = needed.get(ingredient, 0) + each * amount - used
            made[item] = made.get(item, 0) + amount
    return needed


MAIN_GAME_PLACE_ID = "1537690962"
HIVE_HUB_PLACE_ID = "15579077077"
# Rejoin/loading screen detection: at least REJOIN_COLOR_PERCENT of the Roblox window must be
# within REJOIN_COLOR_TOLERANCE of one sample color.
REJOIN_COLOR_PERCENT = 0.7754
REJOIN_COLOR_TOLERANCE = 40
# The join loading screen is a solid blue. A join is confirmed once at least
# LOADING_SCREEN_PERCENT of the window was this colour and then stopped being.
LOADING_SCREEN_COLOR = (34, 87, 168)
LOADING_SCREEN_PERCENT = 0.5
LOADING_SCREEN_TOLERANCE = 12


# Everything a sprout drops, rarest first, from the wiki.
_SPROUT_DROPS = (
    "Star Egg", "Gifted Diamond Egg", "Diamond Egg", "Gifted Silver Egg", "Gold Egg", "Silver Egg", "Sticker Planter",
    "Sticker", "Swirled Wax", "Caustic Wax", "Hard Wax", "Soft Wax", "Atomic Treat", "Star Jelly", "Moon Charm",
    "Neonberry", "Bitterberry", "Festive Blessing Token", "Beesmas Cheer Token", "Gingerbread Bear", "Tropical Drink",
    "Glitter", "Glue", "Enzymes", "Oil", "Red Extract", "Blue Extract", "Ticket", "Royal Jelly", "Gumdrops", "Snowflake",
    "Coconut", "Jelly Bean", "Sunflower Seed", "Pineapple", "Blueberry", "Strawberry", "Treat",
)
# the drop a field's sprouts spawn several times more of than others do
SPROUT_FIELD_DROPS = {
    "sunflower": "Sunflower Seed",
    "pineapple": "Pineapple",
    "strawberry": "Strawberry",
    "blue flower": "Blueberry",
    "bamboo": "Blueberry",
    "pine tree": "Blueberry",
    "stump": "Blueberry",
    "mushroom": "Strawberry",
    "rose": "Strawberry",
    "pepper": "Strawberry",
}


def _loot_order(drops):
    """The drops the token model can see. Everything drops honey, and Token Link only links ability tokens, so they end it."""
    seen = hive_colors.SINGLE_TOKENS + hive_colors.DUPEABLE_TOKENS
    return [name for name in drops if name in seen] + ["Honey Token", "Token Link"]


def sprout_token_priority(field):
    """What a sprout's loot is collected in, rarest first, until the profile has its own list."""
    own = SPROUT_FIELD_DROPS.get(field)
    drops = [name for name in _SPROUT_DROPS if name != own]
    return _loot_order(drops + [own] if own else drops)


# the AI also detects targets and mark stations, which aren't drops
MOB_LOOT_IGNORED_TOKENS = ("Activated Target,Unactivated Target,Fully Collected Target,Precise Mark Target,"
                           "Honey Mark Station,Pollen Mark Station,Precise Mark Station,Festive Mark Station")


# Everything each regular mob drops, rarest first, from the wiki.
_MOB_DROPS = {
    "ladybug": (
        "Pink Balloon", "Rascal Bee Egg", "Neonberry", "Ant Pass", "Elf Cap", "Gingerbread Bear", "Robo Pass", "Magic Bean",
        "Red Extract", "Field Dice", "Honeysuckle", "Bitterberry", "Ticket", "Royal Jelly", "Gumdrops", "Strawberry", "Treat",
    ),
    "rhinobeetle": (
        "Bumble Bee Egg", "Neonberry", "Bubble Light", "Robo Pass", "Whirligig", "Magic Bean", "Micro-Converter",
        "Blue Extract", "Ticket", "Royal Jelly", "Single Mitten", "Snowflake", "Gumdrops", "Blueberry", "Treat",
    ),
    "scorpion": (
        "Gifted Silver Egg", "Little Scorpion Sticker", "Gold Egg", "Red Balloon", "Warm Scarf", "Gingerbread Bear",
        "Robo Pass", "Glitter", "Enzymes", "Red Extract", "Ticket", "Stinger", "Field Dice", "Bitterberry", "Royal Jelly",
        "Gumdrops", "Pineapple", "Strawberry", "Treat",
    ),
    "mantis": (
        "Pink Balloon", "Gifted Gold Egg", "Diamond Egg", "Silver Egg", "Menacing Mantis Sticker", "Beesmas Top",
        "Moon Charm", "Robo Pass", "Smooth Dice", "Neonberry", "Whirligig", "Glitter", "Oil", "Micro-Converter", "Ticket",
        "Royal Jelly", "Snowflake", "Gumdrops", "Pineapple", "Blueberry", "Treat",
    ),
    "spider": (
        "Black Balloon", "Diamond Egg", "Gold Egg", "Snow Tiara", "Forward Facing Spider Sticker", "White Balloon",
        "Star Jelly", "Stinger", "Bubble Light", "Robo Pass", "Field Dice", "Bitterberry", "Ticket", "Royal Jelly",
        "Magic Bean", "Glue", "Enzymes", "Snowflake", "Gumdrops", "Pineapple", "Treat",
    ),
    "werewolf": (
        "Gifted Silver Egg", "Diamond Egg", "Night Bell", "Star Jelly", "Loaded Dice", "Pinecone", "Robo Pass",
        "Gingerbread Bear", "Micro-Converter", "Royal Jelly", "Ticket", "Glue", "Oil", "Gumdrops", "Sunflower Seed",
        "Pineapple", "Treat",
    ),
}
# what a mob's loot is collected in, first to last, until it has its own list
MOB_LOOT_TOKEN_PRIORITY = {mob: _loot_order(drops) for mob, drops in _MOB_DROPS.items()}
# every token the model can report, so a default list can turn the rest off
LOOT_ALL_TOKENS = (hive_colors.SINGLE_TOKENS + hive_colors.DUPEABLE_TOKENS
                   + tuple(f"Duped {name}" for name in hive_colors.DUPEABLE_TOKENS))

#a list of keys to press to face north after running the cannon_to_field path

fieldFaceNorthKeys = {
    "sunflower": ["."]*2,
    "dandelion": [","]*2,
    "mushroom": None,
    "blue flower": [","]*2,
    "clover": ["."]*4,
    "strawberry": ["."]*2,
    "spider": None,
    "bamboo": [","]*2,
    "pineapple": None,
    "stump": [","]*2,
    "cactus": ["."]*4,
    "pumpkin": None,
    "pine tree": None,
    "rose": ["."]*2,
    "mountain top": ["."]*4,
    "pepper": ["."]*2,
    "coconut": ["."]*4,
    "hive hub": None
}

#the field dimensions taken from natro
#[length, width]
startLocationDimensions = {
    "sunflower": [1250, 2000],
    "dandelion": [2500, 1000],
    "mushroom": [1250, 1750],
    "blue flower": [2750, 750],
    "clover": [2000, 1500],
    "strawberry": [1500, 2000],
    "spider": [2000, 2000],
    "bamboo": [3000, 1250],
    "pineapple": [1750, 3000],
    "stump": [1500, 1500],
    "cactus": [1500, 2500],
    "pumpkin": [1500, 2500],
    "pine tree": [2500, 1700],
    "rose": [2500, 1500],
    "mountain top": [2250, 1500],
    "pepper": [1500, 2250],
    "coconut": [1500, 2250],
    "hive hub": [0, 0]
}

#field sizes in flowers, one flower is 3.908 studs
#[length, width], the same way round as startLocationDimensions
#stump is round, so this is a square that fits inside it
fieldFlowerSizes = {
    "sunflower": [20, 33],
    "dandelion": [36, 18],
    "mushroom": [23, 32],
    "blue flower": [43, 17],
    "clover": [29, 26],
    "strawberry": [22, 26],
    "spider": [28, 26],
    "bamboo": [39, 18],
    "pineapple": [23, 33],
    "stump": [20, 20],
    "cactus": [18, 33],
    "pumpkin": [17, 33],
    "pine tree": [31, 23],
    "rose": [31, 20],
    "mountain top": [28, 24],
    "pepper": [21, 27],
    "coconut": [21, 30],
}

def turnedFieldSize(size, yaw):
    """A fieldFlowerSizes entry as the camera sees it after yaw 45 degree turns.
    None on a diagonal, where no side of the field lines up with the walking directions."""
    if size is None or yaw % 2:
        return None
    return size[::-1] if yaw % 4 else size

def turnedSpots(spots, yaw):
    """(right, up) tile offsets as the camera sees them after yaw 45 degree turns to the right."""
    angle = math.radians(45 * yaw)
    cos, sin = math.cos(angle), math.sin(angle)
    return [(x * cos - y * sin, x * sin + y * cos) for x, y in spots]

hiveHubStartLocationOffsets = {
    "center": [],
    "right": [("d", 2)],
    "left": [("a", 2)],
    "top": [("w", 2)],
    "bottom": [("s", 2)],
    "upper right": [("w", 2), ("d", 2)],
    "lower right": [("s", 2), ("d", 2)],
    "upper left": [("a", 2), ("w", 2)],
    "lower left": [("a", 2), ("s", 2)],
}

#for the ocr
#sometimes, it reads the bss font as crillic characters, so it'll need to be converted back to latin
#This isn't an actual translation, the characters are mapped visually
cyrillicToLatin = {
    'А': 'A', 
    'В': 'B', 
    'Е': 'E', 
    'К': 'K', 
    'М': 'M', 
    'Н': 'H',
    'О': 'O', 
    'Р': 'P', 
    'С': 'C', 
    'Т': 'T', 
    'У': 'Y', 
    'Х': 'X',
    'а': 'a', 
    'в': 'B', 
    'е': 'e', 
    'к': 'k', 
    'м': 'm', 
    'н': 'h',
    'о': 'o', 
    'р': 'p', 
    'с': 'c', 
    'т': 't', 
    'у': 'y', 
    'х': 'x'
}

quest_data = load_quest_catalog()

#planter-related info
nectarNames=["comforting", "refreshing", "satisfying", "motivating", "invigorating"]
nectarFields = {
  "comforting": ["dandelion", "bamboo", "pine tree"],
  "refreshing": ["coconut", "strawberry", "blue flower"],
  "satisfying": ["pineapple", "sunflower", "pumpkin"],
  "motivating": ["stump", "spider", "mushroom", "rose"],
  "invigorating": ["pepper", "mountain top", "clover", "cactus"]
}
allPlanters = ["paper", "ticket", "festive", "sticker", "plastic", "candy", "red_clay", "blue_clay", "tacky", "pesticide", "heat-treated", "hydroponic", "petal", "planter_of_plenty"]
#every sticker, hive skin, cub skin and voucher by group, for the Sticker Stack keep list
with open("./data/bss/stickers.json", "r") as f:
    stickerNames = json.load(f)

with open("./data/bss/auto_planter_ranking.json", "r") as f:
    autoPlanterRankings = json.load(f)


def planterFullGrowSeconds(planter, field, glitter=False):
    '''
    Seconds for a planter to grow fully in a field. The per-field rankings scale colour bonuses by
    how much of the field is that colour, so they are used when they list the pair.
    '''
    planter = str(planter).lower().replace("_", " ")
    if planter == "heat treated":
        planter = "heat-treated"
    field = str(field).lower().replace("_", " ")
    for ranking in autoPlanterRankings.get(field, []):
        if ranking["name"] == planter:
            growBonus = ranking["grow_bonus"]
            baseSeconds = ranking["grow_time"] * growBonus * 3600
            break
    else:
        baseSeconds, bonusFields, fieldBonus = planterGrowthData[planter]
        growBonus = 1 + (fieldBonus if field in bonusFields else 0)
    if glitter:
        growBonus += 0.25
    return baseSeconds / growBonus


def planterNectarPercent(planter, field, seconds):
    '''Nectar percent from harvesting a planter left growing this long, as the auto planters estimate it'''
    fullSeconds = planterFullGrowSeconds(planter, field)
    seconds = max(0.0, min(seconds, fullSeconds))
    name = str(planter).lower().replace("_", " ")
    if name == "heat treated":
        name = "heat-treated"
    for ranking in autoPlanterRankings.get(str(field).lower().replace("_", " "), []):
        if ranking["name"] == name:
            bonus = ranking["nectar_bonus"] * ranking["grow_bonus"]
            break
    else:
        baseSeconds = planterGrowthData[name][0]
        bonus = baseSeconds / fullSeconds
    return min(100.0, round(seconds * bonus / 864, 1))


# Quest completer name mappings
questCompleterFieldNames = {
    # Common field name variations
    "strawberry": "strawberry",
    "strawberries": "strawberry",
    "blue_flower": "blue flower",
    "blue flower": "blue flower",
    "blueflower": "blue flower",
    "pine_tree": "pine tree",
    "pine tree": "pine tree",
    "pinetree": "pine tree",
    "sunflower": "sunflower",
    "sunflowers": "sunflower",
    "mushroom": "mushroom",
    "mushrooms": "mushroom",
    "rose": "rose",
    "roses": "rose",
    "clover": "clover",
    "clovers": "clover",
    "bamboo": "bamboo",
    "cactus": "cactus",
    "cactuses": "cactus",
    "pumpkin": "pumpkin",
    "pumpkins": "pumpkin",
    "pineapple": "pineapple",
    "pineapples": "pineapple",
    "coconut": "coconut",
    "coconuts": "coconut",
    "dandelion": "dandelion",
    "dandelions": "dandelion",
    "spider": "spider",
    "spiders": "spider",
    "stump": "stump",
    "stumps": "stump",
    "pepper": "pepper",
    "peppers": "pepper",
    "mountain_top": "mountain top",
    "mountain top": "mountain top",
    "mountaintop": "mountain top"
}

questCompleterMobNames = {
    # Common mob name variations
    "scorpion": "scorpion",
    "scorpions": "scorpion",
    "mantis": "mantis",
    "mantises": "mantis",
    "spider": "spider",
    "spiders": "spider",
    "ladybug": "ladybug",
    "ladybugs": "ladybug",
    "rhinobeetle": "rhinobeetle",
    "rhino_beetle": "rhinobeetle",
    "rhino beetle": "rhinobeetle",
    "rhinobeetles": "rhinobeetle",
    "ant": "ant",
    "ants": "ant",
    "giant_ant": "ant",
    "giant ant": "ant",
    "giant_ants": "ant",
    "giant ants": "ant",
    "army_ant": "ant",
    "army ant": "ant",
    "armyant": "ant",
    "army_ants": "ant",
    "army ants": "ant",
    "fire_ant": "ant",
    "fire ant": "ant",
    "fireant": "ant",
    "fire_ants": "ant",
    "fire ants": "ant",
    "werewolf": "werewolf",
    "werewolves": "werewolf",
    "wolf": "werewolf",
    "wolves": "werewolf",
    "king_beetle": "king_beetle",
    "king beetle": "king_beetle",
    "tunnel_bear": "tunnel_bear",
    "tunnel bear": "tunnel_bear",
    "coconut_crab": "coconut_crab",
    "coconut crab": "coconut_crab",
    "coconut_crabs": "coconut_crab",
    "coconut crabs": "coconut_crab",
    "coconutcrab": "coconut_crab",
    "coconutcrabs": "coconut_crab",
    "mechsquito": "mechsquito",
    "mechsquitos": "mechsquito"
}

questCompleterCollectNames = {
    # Common collectible name variations
    "blue_booster": "blue_booster",
    "blue booster": "blue_booster",
    "red_booster": "red_booster",
    "red booster": "red_booster",
    "mountain_booster": "mountain_booster",
    "mountain booster": "mountain_booster",
    "sticker_printer": "sticker_printer",
    "sticker printer": "sticker_printer",
    "sticker_stack": "sticker_stack",
    "sticker stack": "sticker_stack",
    "blueberry_dispenser": "blueberry_dispenser",
    "blueberry dispenser": "blueberry_dispenser",
    "strawberry_dispenser": "strawberry_dispenser",
    "strawberry dispenser": "strawberry_dispenser",
    "coconut_dispenser": "coconut_dispenser",
    "coconut dispenser": "coconut_dispenser",
    "royal_jelly_dispenser": "royal_jelly_dispenser",
    "royal jelly dispenser": "royal_jelly_dispenser",
    "treat_dispenser": "treat_dispenser",
    "treat dispenser": "treat_dispenser",
    "ant_pass_dispenser": "ant_pass_dispenser",
    "ant pass dispenser": "ant_pass_dispenser",
    "buy_ant_pass": "buy_ant_pass",
    "buy ant pass": "buy_ant_pass",
    "glue_dispenser": "glue_dispenser",
    "glue dispenser": "glue_dispenser",
    "wealth_clock": "wealth_clock",
    "wealth clock": "wealth_clock",
    "stockings": "stockings",
    "wreath": "wreath",
    "feast": "feast",
    "samovar": "samovar",
    "snow_machine": "snow_machine",
    "snow machine": "snow_machine",
    "lid_art": "lid_art",
    "lid art": "lid_art",
    "candles": "candles",
    "memory_match": "memory_match",
    "memory match": "memory_match",
    "mega_memory_match": "mega_memory_match",
    "mega memory match": "mega_memory_match",
    "extreme_memory_match": "extreme_memory_match",
    "extreme memory match": "extreme_memory_match",
    "winter_memory_match": "winter_memory_match",
    "winter memory match": "winter_memory_match",
    "honeystorm": "honeystorm",
    "honey_storm": "honeystorm",
    "honey storm": "honeystorm",
    "honey_dispenser": "honey_dispenser",
    "honey dispenser": "honey_dispenser",
    "robo_pass_dispenser": "robo_pass_dispenser",
    "robo pass dispenser": "robo_pass_dispenser",
    "robo pass": "robo_pass_dispenser",
    "gummy_beacon": "gummy_beacon",
    "gummy beacon": "gummy_beacon",
    "gingerbread": "gingerbread",
    "gingerbread house": "gingerbread",
    "wind_shrine": "wind_shrine",
    "wind shrine": "wind_shrine"
} 

PING_SETTING_KEYS = [
    "ping_critical_errors",
    "ping_disconnects",
    "ping_character_deaths",
    "ping_vicious_bee",
    "ping_mondo_buff",
    "ping_ant_challenge",
    "ping_sticker_events",
    "ping_sticker_pickup",
    "ping_mob_events",
    "ping_conversion_events",
    "ping_emergency_balloon",
    "ping_hourly_reports",
    "ping_guiding_star",
    "ping_unusual_sprouts",
    "ping_windy_bee",
    "ping_gummyball",
    "ping_night",
    "ping_macro_status",
    "ping_gathering",
    "ping_live_gather_report",
    "ping_final_reports",
    "ping_planters",
    "ping_collectibles",
    "ping_quests",
    "ping_badges",
    "ping_boosts",
    "ping_crafting",
    "ping_stream",
]

def readBeesmasFile():
    """Whether beesmas.txt at the repo root, which ships with each release, says Beesmas is running."""
    try:
        return (Path(__file__).parents[3] / "beesmas.txt").read_text(encoding="utf-8").strip().lower() == "true"
    except OSError:
        return False


BEESMAS_ON = readBeesmasFile()

# Collect tasks that only exist in the game while Beesmas is on. Out of season every trip to them fails.
BEESMAS_COLLECTS = frozenset({"stockings", "wreath", "feast", "gingerbread", "samovar", "snow_machine",
                              "lid_art", "candles", "gummy_beacon", "winter_memory_match"})
