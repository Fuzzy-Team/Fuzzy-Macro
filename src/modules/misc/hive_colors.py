"""Which hive colours use each AI token.

A token's colours are the hives whose usual bees can make it. White hives mix
red and blue bees, so they share tokens with each. A token that isn't listed
comes from the field or a beequip and is used by every hive.
"""

HIVE_COLORS = ("red", "blue", "white")

# duped tokens need Digital Bee
DUPED_HIVES = ("red", "white")

# things the model detects that aren't ability or drop tokens
NOT_TOKENS = (
    "Bloom",  # Blooms AI collects these
    "Precise Mark Station", "Honey Mark Station", "Pollen Mark Station", "Festive Mark Station",
    "ComboCoconut", "Falling Star", "TennisBall",
)

_RED = ("red",)
_BLUE = ("blue",)
_RED_BLUE = ("red", "blue")
_RED_WHITE = ("red", "white")
_BLUE_WHITE = ("blue", "white")

# tokens the model can also see as duped copies
DUPEABLE_TOKENS = (
    "Baby Love",
    "Beamstorm",
    "Beesmas Cheer Token",
    "Black Bear Morph",
    "Blue Bomb Sync",
    "Blue Boost",
    "Blueberry",
    "Bomb",
    "Brown Bear Morph",
    "Festive Blessing Token",
    "Festive Gift Token",
    "Festive Mark Token",
    "Fetch",
    "Flame Fuel",
    "Focus",
    "Fuzz Bombs Token",
    "Glitch Token",
    "Glob",
    "Gumdrop Barrage",
    "Haste",
    "Honey Mark Token",
    "Honey Token",
    "Impale",
    "Inferno Token",
    "Inflate Balloons",
    "Inspire Token",
    "Jelly Bean",
    "Map Corruption",
    "Mark Surge Token",
    "Melody",
    "Mind Hack",
    "Mother Bear Morph",
    "Panda Bear Morph",
    "Pineapple",
    "Polar Bear Morph",
    "Pollen Haze",
    "Pollen Mark Token",
    "Pulse",
    "Puppy Love",
    "Rage Token",
    "Rain Cloud",
    "Red Bomb Sync",
    "Red Boost",
    "Science Bear Morph",
    "Scratch",
    "Snowflake",
    "Snowglobe Shake",
    "Strawberry",
    "Summon Frog Token",
    "Sunflower Seed",
    "Surprise Party",
    "Tabby Love",
    "Target Practice Token",
    "Token Link",
    "Tornado",
    "Treat",
    "Triangulate Token",
    "White Boost",
)

TOKEN_HIVES = {
    # boosts and colour bees
    "Red Boost": _RED_WHITE,
    "Blue Boost": _BLUE_WHITE,
    "Rage Token": _RED,
    "Inferno Token": _RED,
    "Flame Fuel": _RED,
    "Red Bomb Sync": _RED,
    "Blue Bomb Sync": _BLUE,
    "Pulse": _RED_BLUE,
    "Inflate Balloons": _BLUE,
    "Surprise Party": _BLUE,
    "Summon Frog Token": _RED_BLUE,
    # Precise Bee
    "Target Practice Token": _RED_WHITE,
    "Activated Target": _RED_WHITE,
    "Unactivated Target": _RED_WHITE,
    "Fully Collected Target": _RED_WHITE,
    "Precise Mark Target": _RED_WHITE,
    # Vector, Photon and Digital Bee
    "Mark Surge Token": _RED_WHITE,
    "Triangulate Token": _RED_WHITE,
    "Beamstorm": _RED_WHITE,
    "Glitch Token": _RED_WHITE,
    "Mind Hack": _RED_WHITE,
    "Map Corruption": _RED_WHITE,
    # Fuzzy, Gummy and Puppy Bee
    "Fuzz Bombs Token": _BLUE_WHITE,
    "Pollen Haze": _BLUE_WHITE,
    "Glob": _BLUE_WHITE,
    "Gumdrop Barrage": _BLUE_WHITE,
    "Fetch": _BLUE_WHITE,
    "Puppy Love": _BLUE_WHITE,
}


# tokens with no duped copy
SINGLE_TOKENS = (
    "Activated Target",
    "Bloom",
    "Coconut",
    "ComboCoconut",
    "Falling Star",
    "Festive Mark Station",
    "Fully Collected Target",
    "Honey Mark Station",
    "Pollen Mark Station",
    "Precise Mark Station",
    "Precise Mark Target",
    "Smiley",
    "TennisBall",
    "Unactivated Target",
)

_BEAR_MORPHS = tuple(f"{bear} Bear Morph" for bear in ("Black", "Brown", "Mother", "Panda", "Polar", "Science"))
_MARKS = ("Honey Mark Token", "Pollen Mark Token", "Festive Mark Token")
_LOOT = ("Blueberry", "Coconut", "Jelly Bean", "Pineapple", "Snowflake", "Strawberry", "Sunflower Seed", "Treat")

# starting order for each hive colour, chased first to last; anything else starts off
HIVE_PRESETS = {
    "red": (
        "Token Link", "Unactivated Target", "Target Practice Token",
        "Baby Love", "Melody", *_BEAR_MORPHS, "Inspire Token", "Haste",
        "Red Bomb Sync", "Pulse", "Inferno Token", "Flame Fuel", "Focus", "Triangulate Token", "Mark Surge Token", "Rage Token",
        "Bomb", "Festive Gift Token", *_MARKS, "Red Boost",
    ),
    "blue": (
        "Token Link",
        "Blue Boost", "Inflate Balloons", *_BEAR_MORPHS, "Summon Frog Token", "Tabby Love", "Surprise Party",
        "Melody", "Inspire Token", "Haste", "Baby Love",
        "Bomb", "Blue Bomb Sync", "Festive Gift Token",
        *_MARKS, "Fuzz Bombs Token", *_LOOT,
    ),
    "white": (
        "Token Link",
        "Unactivated Target", "Target Practice Token", *_BEAR_MORPHS,
        "Focus", "Melody", "Triangulate Token", "Inspire Token", "Haste", "Baby Love", "Tabby Love",
        "Mark Surge Token", "Gumdrop Barrage", "Scratch", "Bomb",
        *_MARKS, "Fuzz Bombs Token", "Festive Gift Token",
    ),
}


def preset_ranking(color):
    preferred = HIVE_PRESETS[color]
    every = SINGLE_TOKENS + DUPEABLE_TOKENS + tuple(f"Duped {name}" for name in DUPEABLE_TOKENS)
    return {
        "preferred_tokens": ",".join(preferred),
        "ignored_tokens": ",".join(name for name in every if name not in preferred),
    }


def hives_for_token(name):
    if name.startswith("Duped "):
        return DUPED_HIVES
    return TOKEN_HIVES.get(name, HIVE_COLORS)


def other_hive_tokens(color):
    """Token labels, including duped copies, that a hive of this colour doesn't use."""
    if color not in HIVE_COLORS:
        return []
    names = [name for name, hives in TOKEN_HIVES.items() if color not in hives]
    if color not in DUPED_HIVES:
        return names + [f"Duped {name}" for name in DUPEABLE_TOKENS]
    return names


def ignored_for_hive(ignored_tokens, color, keep_tokens=()):
    """Add non-tokens and other colours' tokens to a comma separated ignore list.
    Tokens in keep_tokens bypass the hive-colour filter (for explicit overrides like Honey Storm),
    while NOT_TOKENS always remain ignored."""
    keep = {name.strip() for name in keep_tokens if str(name).strip()}
    hidden = list(NOT_TOKENS) + [name for name in other_hive_tokens(color) if name not in keep]
    names = [name.strip() for name in str(ignored_tokens or "").split(",") if name.strip() and name.strip() not in keep]
    return ",".join(names + [name for name in hidden if name not in names])
