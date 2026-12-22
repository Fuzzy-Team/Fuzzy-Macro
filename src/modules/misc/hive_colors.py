"""Which hive colours use each AI token.

A token's colours are the hives whose usual bees can make it. White hives mix
red and blue bees, so they share tokens with each. A token that isn't listed
comes from the field or a beequip and is used by every hive.
"""

HIVE_COLORS = ("red", "blue", "white")

# duped tokens need Digital Bee
DUPED_HIVES = ("red", "white")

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
    "Precise Mark Station": _RED_WHITE,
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


def ignored_for_hive(ignored_tokens, color):
    """Add other colours' tokens to a comma separated ignore list."""
    hidden = other_hive_tokens(color)
    if not hidden:
        return ignored_tokens
    names = [name.strip() for name in str(ignored_tokens or "").split(",") if name.strip()]
    return ",".join(names + [name for name in hidden if name not in names])
