"""Turn a Natro Macro settings file (settings/nm_config.ini) into a Fuzzy profile.

Only what has a clear Fuzzy counterpart is carried over: the three gather fields and their
patterns, collectibles, boosters, mobs, quests, the hive slot and move speed. Everything else
keeps Fuzzy's defaults. Webhooks, bot tokens and server links are never read: the profile
import drops them anyway, so they are pasted into Fuzzy by hand.
"""
import configparser
import copy
import math

from modules.misc import settings_defaults, settingsManager

# Natro's on/off keys and the Fuzzy profile setting each one turns on or off.
TOGGLES = {
    "BlueberryDisCheck": "blueberry_dispenser",
    "StrawberryDisCheck": "strawberry_dispenser",
    "CoconutDisCheck": "coconut_dispenser",
    "GlueDisCheck": "glue_dispenser",
    "HoneyDisCheck": "honey_dispenser",
    "TreatDisCheck": "treat_dispenser",
    "RoyalJellyDisCheck": "royal_jelly_dispenser",
    "RoboPassCheck": "robo_pass_dispenser",
    "AntPassCheck": "ant_pass_dispenser",
    "ClockCheck": "wealth_clock",
    "CandlesCheck": "candles",
    "FeastCheck": "feast",
    "HoneystormCheck": "honeystorm",
    "LidArtCheck": "lid_art",
    "SamovarCheck": "samovar",
    "StockingsCheck": "stockings",
    "WreathCheck": "wreath",
    "GingerbreadCheck": "gingerbread",
    "SnowMachineCheck": "snow_machine",
    "GummyBeaconCheck": "gummy_beacon",
    "StickerPrinterCheck": "sticker_printer",
    "StickerStackCheck": "sticker_stack",
    "NormalMemoryMatchCheck": "memory_match",
    "MegaMemoryMatchCheck": "mega_memory_match",
    "ExtremeMemoryMatchCheck": "extreme_memory_match",
    "WinterMemoryMatchCheck": "winter_memory_match",
    "MondoBuffCheck": "mondo_buff",
    "StingerCheck": "stinger_hunt",
    "StingerSpiderCheck": "stinger_spider",
    "StingerCactusCheck": "stinger_cactus",
    "StingerRoseCheck": "stinger_rose",
    "StingerMountainTopCheck": "stinger_mountain_top",
    "StingerPepperCheck": "stinger_pepper",
    "CocoCrabCheck": "coconut_crab",
    "KingBeetleCheck": "king_beetle",
    "TunnelBearCheck": "tunnel_bear",
    "StumpSnailCheck": "stump_snail",
    "BugrunLadybugsCheck": "ladybug",
    "BugrunRhinoBeetlesCheck": "rhinobeetle",
    "BugrunSpiderCheck": "spider",
    "BugrunMantisCheck": "mantis",
    "BugrunScorpionsCheck": "scorpion",
    "BugrunWerewolfCheck": "werewolf",
    "BugrunLadybugsLoot": "ladybug_loot",
    "BugrunRhinoBeetlesLoot": "rhinobeetle_loot",
    "BugrunSpiderLoot": "spider_loot",
    "BugrunMantisLoot": "mantis_loot",
    "BugrunScorpionsLoot": "scorpion_loot",
    "BugrunWerewolfLoot": "werewolf_loot",
    "PolarQuestCheck": "polar_bear_quest",
    "BrownQuestCheck": "brown_bear_quest",
    "BlackQuestCheck": "black_bear_quest",
    "HoneyQuestCheck": "honey_bee_quest",
    "BuckoQuestCheck": "bucko_bee_quest",
    "RileyQuestCheck": "riley_bee_quest",
}

# Natro switches with no Fuzzy counterpart, named in the notes when they were on.
MISSING = {
    "NightMemoryMatchCheck": "Night Memory Match",
    "CommandoCheck": "Commando Chick",
    "KingBeetleBabyCheck": "keeping Baby Love for King Beetle",
    "TunnelBearBabyCheck": "keeping Baby Love for Tunnel Bear",
}
SPRINKLERS = {"basic": "basic", "silver": "silver", "golden": "golden", "diamond": "diamond", "supreme": "saturator"}
BALLOON = {"gather": "every gather", "always": "always", "never": "never", "every": "every"}
SIZES = ("xs", "s", "m", "l", "xl")

BOOSTERS = {"blue": "blue_booster", "red": "red_booster", "mountain": "mountain_booster"}
# Natro calls the middle of the far and near edges Upper and Lower
START_LOCATIONS = {"upper": "top", "lower": "bottom"}
FIELD_COUNT = 3


def _read(text):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # Natro's keys are CamelCase
    parser.read_string(text)
    values = {}
    for section in parser.sections():
        values.update(parser[section])
    return values


def _on(value):
    return str(value).strip() == "1"


def _number(value, default, low=None, high=None):
    """The number in `value`, kept between low and high, or default when it isn't a usable one."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    if low is not None:
        number = max(number, low)
    if high is not None:
        number = min(number, high)
    return int(number) if float(number).is_integer() else number


def looks_like_natro(text):
    return "[Gather]" in text and "FieldName1" in text


def convert(text):
    """Returns (import_data, notes): a profile in the shape importProfileContent takes, and what could not be carried over."""
    natro = _read(text)
    settings = copy.deepcopy(settings_defaults.DEFAULT_PROFILE_SETTINGS)
    general = copy.deepcopy(settings_defaults.DEFAULT_GENERAL_SETTINGS)
    fields = copy.deepcopy(settings_defaults.DEFAULT_FIELDS)
    notes = []

    for key, setting in TOGGLES.items():
        if key in natro and setting in settings:
            settings[setting] = _on(natro[key])
    if natro.get("AntPassAction", "").lower() == "challenge" and _on(natro.get("AntPassCheck")):
        settings["ant_challenge"] = True
    stackItem = natro.get("StickerStackItem", "").lower()
    items = [item for item in ("sticker", "ticket") if item in stackItem]
    if items:
        settings["sticker_stack_item"] = "/".join(items)
    egg = natro.get("StickerPrinterEgg", "").strip().lower()
    if egg:
        settings["sticker_printer_egg"] = egg
    for slot in range(1, 4):
        booster = BOOSTERS.get(natro.get(f"FieldBooster{slot}", "").strip().lower())
        if booster:
            settings[booster] = True
    balloon = BALLOON.get(natro.get("ConvertBalloon", "").strip().lower())
    if balloon:
        settings["convert_balloon"] = balloon
    settings["convert_balloon_every"] = int(_number(natro.get("ConvertMins"), settings["convert_balloon_every"], 1, 999))
    sprinkler = SPRINKLERS.get(natro.get("SprinklerType", "").strip().lower())
    if sprinkler:
        general["sprinkler_type"] = sprinkler
    notes.extend(name for key, name in MISSING.items() if _on(natro.get(key)))
    if _on(natro.get("StingerCheck")) and _on(natro.get("StingerCloverCheck")):
        notes.append("Stinger Hunt in Clover")
    if _on(natro.get("ShrineCheck")) and any(natro.get(f"ShrineItem{n}", "None").strip().lower() not in ("", "none") for n in (1, 2)):
        notes.append("Wind Shrine donations: choose the item in Fuzzy")
    if any(key.endswith("MatchIgnore") and str(value).strip() not in ("", "0") for key, value in natro.items()):
        notes.append("Memory Match items to ignore")

    # Natro has its Blender on by default with nothing to craft, which Fuzzy warns about on every start
    if _on(natro.get("BlenderCheck")) and any(natro.get(f"BlenderItem{n}", "None").strip().lower() not in ("", "none") for n in range(1, 4)):
        notes.append("Blender: choose its items in Fuzzy, then turn it on")

    slot = _number(natro.get("HiveSlot"), None)
    if slot in range(1, 7):
        general["hive_number"] = general["preferred_hive_slot"] = slot
    speed = _number(natro.get("MoveSpeedNum"), None)
    if speed and speed > 0:
        general["movespeed"] = speed

    patterns = {name.lower(): name for name in settingsManager.getAvailablePatterns()}
    names = list(settings["fields"])
    enabled = [False] * len(names)
    slotSettings = {}
    for number in range(1, FIELD_COUNT + 1):
        name = natro.get(f"FieldName{number}", "None").strip().lower()
        if not name or name == "none":
            continue
        if name not in fields:
            notes.append(f"Field {number}: Fuzzy has no field called '{name}'")
            continue
        entry = copy.deepcopy(settings_defaults.DEFAULT_FIELDS[name])
        pattern = natro.get(f"FieldPattern{number}", "").strip().lower()
        if pattern in patterns:
            entry["shape"] = patterns[pattern]
        elif pattern:
            notes.append(f"Field {number}: pattern '{natro[f'FieldPattern{number}']}' isn't in Fuzzy, kept '{entry['shape']}'")
        size = natro.get(f"FieldPatternSize{number}", "").strip().lower()
        if size in SIZES:
            entry["size"] = size
        # Natro goes up to 9
        entry["width"] = int(_number(natro.get(f"FieldPatternReps{number}"), entry["width"], 1, 8))
        if f"FieldPatternShift{number}" in natro:
            entry["shift_lock"] = _on(natro[f"FieldPatternShift{number}"])
        entry["invert_lr"] = _on(natro.get(f"FieldPatternInvertLR{number}"))
        entry["invert_fb"] = _on(natro.get(f"FieldPatternInvertFB{number}"))
        entry["turn"] = natro.get(f"FieldRotateDirection{number}", "none").strip().lower() or "none"
        entry["turn_times"] = int(_number(natro.get(f"FieldRotateTimes{number}"), entry["turn_times"], 1, 4))
        entry["mins"] = _number(natro.get(f"FieldUntilMins{number}"), entry["mins"], 0, 9999)
        entry["backpack"] = int(_number(natro.get(f"FieldUntilPack{number}"), entry["backpack"], 0, 100))
        entry["return"] = natro.get(f"FieldReturnType{number}", entry["return"]).strip().lower() or entry["return"]
        location = natro.get(f"FieldSprinklerLoc{number}", entry["start_location"]).strip().lower()
        entry["start_location"] = START_LOCATIONS.get(location, location)
        entry["distance"] = int(_number(natro.get(f"FieldSprinklerDist{number}"), entry["distance"], 1, 10))
        entry["field_drift_compensation"] = _on(natro.get(f"FieldDriftCheck{number}"))
        index = number - 1
        # the same field can be in two slots with different settings; the field's own settings come from the first
        if not any(enabled[i] and names[i] == name for i in range(index)):
            fields[name] = entry
        slotSettings[index] = entry
        names[index] = name
        enabled[index] = True
    settings["fields"], settings["fields_enabled"] = names, enabled
    # each gather slot keeps its own copy of its field's settings
    settings["fields_settings"] = [copy.deepcopy(slotSettings.get(index, fields[name])) for index, name in enumerate(names)]
    if not any(enabled):
        notes.append("No gather field was set in Natro")
    return {"profile_name": "natro", "settings": settings, "fields": fields, "generalsettings": general}, notes
