"""Turn a Natro Macro settings file (settings/nm_config.ini) into a Fuzzy profile.

What has no Fuzzy counterpart keeps Fuzzy's default. Webhooks, bot tokens and server links are never read.
"""
import configparser
import math
import re

from modules.misc import settings_defaults, settingsManager


def _snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


# Natro's on/off keys and the Fuzzy profile setting each one turns on or off.
TOGGLES = {
    "ClockCheck": "wealth_clock", "NormalMemoryMatchCheck": "memory_match", "StingerCheck": "stinger_hunt", "CocoCrabCheck": "coconut_crab",
    **{f"{name}DisCheck": f"{_snake(name)}_dispenser" for name in ("Blueberry", "Strawberry", "Coconut", "Glue", "Honey", "Treat", "RoyalJelly")},
    **{f"{name}PassCheck": f"{name.lower()}_pass_dispenser" for name in ("Robo", "Ant")},
    **{f"{name}Check": _snake(name) for name in (
        "Candles", "Feast", "Honeystorm", "LidArt", "Samovar", "Stockings", "Wreath", "Gingerbread", "SnowMachine",
        "GummyBeacon", "StickerPrinter", "StickerStack", "MegaMemoryMatch", "ExtremeMemoryMatch", "WinterMemoryMatch", "MondoBuff",
        "StingerSpider", "StingerCactus", "StingerRose", "StingerMountainTop", "StingerPepper", "KingBeetle", "TunnelBear", "StumpSnail")},
    **{f"Bugrun{name}{key}": mob + setting for key, setting in (("Check", ""), ("Loot", "_loot")) for name, mob in (
        ("Ladybugs", "ladybug"), ("RhinoBeetles", "rhinobeetle"), ("Spider", "spider"), ("Mantis", "mantis"),
        ("Scorpions", "scorpion"), ("Werewolf", "werewolf"))},
    **{f"{name}QuestCheck": f"{name.lower()}_bear_quest" for name in ("Polar", "Brown", "Black")},
    **{f"{name}QuestCheck": f"{name.lower()}_bee_quest" for name in ("Honey", "Bucko", "Riley")},
}
# Natro switches with no Fuzzy counterpart, named in the notes when they were on.
MISSING = {
    "NightMemoryMatchCheck": "Night Memory Match",
    "CommandoCheck": "Commando Chick",
    "KingBeetleBabyCheck": "keeping Baby Love for King Beetle",
    "TunnelBearBabyCheck": "keeping Baby Love for Tunnel Bear",
}
# Natro's number for each field slot, Fuzzy's setting, and the range Fuzzy takes
FIELD_NUMBERS = (("PatternReps", "width", 1, 8), ("RotateTimes", "turn_times", 1, 4), ("UntilMins", "mins", 0, 9999),
                 ("UntilPack", "backpack", 0, 100), ("SprinklerDist", "distance", 1, 10))
FIELD_SWITCHES = (("PatternInvertLR", "invert_lr"), ("PatternInvertFB", "invert_fb"), ("DriftCheck", "field_drift_compensation"))


def _number(value, default, low, high):
    """The number in `value`, kept between low and high, or default when it isn't a usable one."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    number = min(max(number, low), high)
    return int(number) if number == int(number) else number


def convert(text):
    """Returns (import_data, notes): a profile in the shape importProfileContent takes, and what could not be carried over."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # Natro's keys are CamelCase
    parser.read_string(text)
    natro = {key: value.strip() for section in parser.sections() for key, value in parser[section].items()}
    settings = dict(settings_defaults.DEFAULT_PROFILE_SETTINGS)
    general = dict(settings_defaults.DEFAULT_GENERAL_SETTINGS)
    fields = dict(settings_defaults.DEFAULT_FIELDS)

    def on(key):
        return natro.get(key) == "1"

    def word(key, default="none"):
        return natro.get(key, "").lower() or default

    settings.update({setting: on(key) for key, setting in TOGGLES.items() if key in natro})
    if word("AntPassAction") == "challenge" and on("AntPassCheck"):
        settings["ant_challenge"] = True
    settings["sticker_stack_item"] = "/".join(
        item for item in ("sticker", "ticket") if item in word("StickerStackItem")) or settings["sticker_stack_item"]
    settings["sticker_printer_egg"] = word("StickerPrinterEgg", settings["sticker_printer_egg"])
    for number in (1, 2, 3):
        booster = word(f"FieldBooster{number}")
        if booster in ("blue", "red", "mountain"):
            settings[f"{booster}_booster"] = True
    balloon = word("ConvertBalloon")
    if balloon in ("gather", "always", "never", "every"):
        settings["convert_balloon"] = "every gather" if balloon == "gather" else balloon
    settings["convert_balloon_every"] = int(_number(natro.get("ConvertMins"), settings["convert_balloon_every"], 1, 999))
    sprinkler = word("SprinklerType")
    if sprinkler in ("basic", "silver", "golden", "diamond", "supreme"):
        general["sprinkler_type"] = "saturator" if sprinkler == "supreme" else sprinkler
    slot = _number(natro.get("HiveSlot"), 0, 0, 7)
    if slot in range(1, 7):
        general["hive_number"] = general["preferred_hive_slot"] = slot
    general["movespeed"] = _number(natro.get("MoveSpeedNum"), 0, 0, math.inf) or general["movespeed"]

    general["bees"] = int(_number(natro.get("HiveBees"), general["bees"], 0, 50))
    settings["walk_to_fields"] = word("MoveMethod") == "walk"

    notes = [name for key, name in MISSING.items() if on(key)]
    if settings["mondo_buff"]:
        mondo_action = word("MondoAction", "buff")
        if mondo_action == "buff":
            settings["mondo_buff_loot"] = False
            settings["mondo_buff_wait"] = _number(natro.get("MondoSecs"), 120, 0, 999) / 60
        elif mondo_action != "kill" or word("MondoLootDirection") == "ignore":
            # Fuzzy's fight-until-defeat mode always loots.
            settings["mondo_buff"] = settings["mondo_buff_loot"] = False
            notes.append("Mondo Buff: Fuzzy has no equivalent for the selected action and loot settings; task left off")
    if on("StingerCheck") and on("StingerCloverCheck"):
        notes.append("Stinger Hunt in Clover")
    if on("ShrineCheck") and any(word(f"ShrineItem{number}") != "none" for number in (1, 2)):
        notes.append("Wind Shrine donations: choose the item in Fuzzy")
    if any(key.endswith("MatchIgnore") and value not in ("", "0") for key, value in natro.items()):
        notes.append("Memory Match items to ignore")
    # Natro buys a pass when it needs one and has none, while Fuzzy keeps buying, so this isn't turned on for the user
    if on("AntPassBuyCheck"):
        notes.append("Buying Ant Passes with tickets: Buy Ant Pass in Fuzzy does this, but keeps buying until you have 10")
    if word("PlanterMode", "0") != "0":
        notes.append("Planters: set them up in Fuzzy")
    # Natro has its Blender on by default with nothing to craft, which Fuzzy warns about on every start
    if on("BlenderCheck") and any(word(f"BlenderItem{number}") != "none" for number in (1, 2, 3)):
        notes.append("Blender: choose its items in Fuzzy, then turn it on")

    patterns = {name.lower(): name for name in settingsManager.getAvailablePatterns()}
    names = list(settings["fields"])
    slots = {}  # Fuzzy's settings for each Natro slot, which can hold the same field twice
    for number in (1, 2, 3):
        name = word(f"FieldName{number}")
        if name == "none":
            continue
        if name not in fields:
            notes.append(f"Field {number}: Fuzzy has no field called '{name}'")
            continue
        entry = dict(settings_defaults.DEFAULT_FIELDS[name])
        pattern = word(f"FieldPattern{number}", "")
        if pattern in patterns:
            entry["shape"] = patterns[pattern]
        elif pattern:
            notes.append(f"Field {number}: pattern '{natro[f'FieldPattern{number}']}' isn't in Fuzzy, kept '{entry['shape']}'")
        if word(f"FieldPatternSize{number}") in ("xs", "s", "m", "l", "xl"):
            entry["size"] = word(f"FieldPatternSize{number}")
        for key, setting, low, high in FIELD_NUMBERS:
            entry[setting] = int(_number(natro.get(f"Field{key}{number}"), entry[setting], low, high))
        for key, setting in FIELD_SWITCHES:
            entry[setting] = on(f"Field{key}{number}")
        if f"FieldPatternShift{number}" in natro:
            entry["shift_lock"] = on(f"FieldPatternShift{number}")
        entry["turn"] = word(f"FieldRotateDirection{number}")
        entry["return"] = word(f"FieldReturnType{number}", entry["return"])
        # Natro calls the middle of the far and near edges Upper and Lower
        location = word(f"FieldSprinklerLoc{number}", entry["start_location"])
        entry["start_location"] = {"upper": "top", "lower": "bottom"}.get(location, location)
        if name not in [names[index] for index in slots]:
            fields[name] = entry  # the field's own settings come from its first slot
        names[number - 1] = name
        slots[number - 1] = entry
    settings["fields"] = names
    settings["fields_enabled"] = [index in slots for index in range(len(names))]
    settings["fields_settings"] = [slots.get(index, fields[name]) for index, name in enumerate(names)]
    if not slots:
        notes.append("No gather field was set in Natro")
    return {"profile_name": "natro", "settings": settings, "fields": fields, "generalsettings": general}, notes
