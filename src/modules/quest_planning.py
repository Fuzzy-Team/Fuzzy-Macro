"""Quest objective identity, gather settings, and field scheduling."""

import re
from pathlib import Path

from modules.misc.macro_profile import MacroProfileStore


QUEST_GIVERS = ("polar bear", "brown bear", "black bear", "honey bee", "bucko bee", "riley bee",
                "panda bear", "science bear", "mother bear", "onett", "spirit bear", "bee bear")
# Givers with a fixed list of quests that ends: they are switched off after the last one.
FIXED_LINE_GIVERS = ("panda bear", "science bear", "mother bear", "onett", "spirit bear", "bee bear")
# Givers only there during Beesmas: their whole line is Beesmas quests, one at a time, with no normal quest.
BEESMAS_GIVERS = ("bee bear",)
# Listed beside a giver's normal quest, so finishing one says nothing about where their line is
BEESMAS_QUESTS = (
    "onett's yard art on the lid", "panda bear's snowbear", "science bear's beesmas lights",
    "polar bear's beesmas feast", "brown bear's stockings", "black bear's honey wreath",
    "honey bee's honey wreath", "mother bear's gingerbread house", "bucko bee's snow machine",
    "riley bee's honeyday candles", "spirit bear's galentine's shrine",
    "beesmas begins", "the basics of beesmas", "our first delivery", "beesmas is a business", "sticky season",
    "snow swappers", "up on the bamboo top", "beesmas is beaming", "catching the festive feeling",
    "hero of the honeydays",
)


def empty_hand_in_switch_off(title, last_title, submitting, empty_count):
    """After a visit that brought no quest: "off" saves the giver off, "skip" leaves them for this run, None waits."""
    if submitting and title == last_title:
        return "skip" if title in BEESMAS_QUESTS else "off"  # Beesmas comes back
    if (submitting and title in BEESMAS_QUESTS and last_title not in BEESMAS_QUESTS) or empty_count >= 3:
        return "skip"
    return None
# Hive bees needed before a giver talks to you; givers above the config's bee count stay locked.
QUEST_GIVER_MIN_BEES = {"panda bear": 5, "science bear": 10, "onett": 30, "spirit bear": 35}
# Items quest rows can use: key -> (inventory name, setting that allows it, when the macro uses it).
# "gather" and "convert" uses ride along with a gather/conversion; "hub" is its own trip.
QUEST_ITEMS = {
    "jellybean": ("jelly beans", "quest_use_jelly_beans", "hub"),
    "magicbean": ("magic bean", "quest_use_magic_beans", "gather"),
    "cloudvial": ("cloud vial", "quest_use_cloud_vials", "gather"),
    "redextract": ("red extract", "quest_use_extracts", "gather"),
    "blueextract": ("blue extract", "quest_use_extracts", "gather"),
    "fielddice": ("field dice", "quest_use_field_dice", "convert"),
}
# Row kinds that need a setting before the macro will spend items or tickets on them.
QUEST_DONATE_SETTING = "quest_donate_wind_shrine"
QUEST_PAIRS_SETTING = "quest_play_memory_match"
QUEST_BLENDER_SETTING = "quest_blender_item"
# The Memory Matches that can give each Beesmas drop
LOOT_BOARDS = {
    "field dice": ("normal_", "mega_", "winter_"), "soft wax": ("winter_",),
    **dict.fromkeys(("micro-converter", "gumdrops"), ("normal_", "mega_", "extreme_", "winter_")),
}
BLUE_FIELDS = ("blue flower", "bamboo", "pine tree", "stump")
RED_FIELDS = ("mushroom", "strawberry", "rose", "pepper")
FIELDS = ("sunflower", "dandelion", "mushroom", "blue flower", "clover", "strawberry",
          "spider", "bamboo", "pineapple", "stump", "cactus", "pumpkin", "pine tree",
          "rose", "mountain top", "pepper", "coconut")
COLOR_FIELDS = {"blue": BLUE_FIELDS, "red": RED_FIELDS,
                "white": tuple(field for field in FIELDS if field != "mountain top"), "any": FIELDS}
# Where the AI patterns made for one hive color work. Mixed AI works in every field.
AI_PATTERN_FIELDS = {
    "red_ai_gather": RED_FIELDS,
    "blue_ai_gather": (*BLUE_FIELDS, "clover", "cactus", "mountain top"),
    "white_ai_gather": ("sunflower", "dandelion", "spider", "pineapple", "pumpkin", "coconut"),
}
# A petal colour on a mixed quest is a required row. Keep its name separate
# from the field so the two colours on Bucko's card can share a Bamboo gather.
PETAL_FIELDS = {"blue": "bamboo", "cyan": "bamboo", "white": "spider", "yellow": "sunflower", "black": "spider",
                "violet": "cactus", "any": None}
GATHER_LABELS = {
    "pollen_honey": "Make Honey", "pollen_conversion": "Complete Honey Conversion Links",
    "fieldtoken_hub": "Collect Honey Tokens in the Hub Field", "fieldtoken_sunflowerseed": "Collect Sunflower Seeds",
    "collect_gingerbread": "Collect Gingerbread Bears", "collect_sprouts": "Collect Tokens from Sprouts",
    "collect_moon-sprouts": "Collect Moon Charms", "collect_honeystorm": "Collect Tokens from Honeystorms",
    "gatherpetal_any": "Catch Bloom Petals", "nectar_satisfying": "Collect Satisfying Nectar",
    "nectar_invigorating": "Collect Invigorating Nectar", "collect_gingerbread-house": "Use the Gingerbread House",
    "fieldtoken_clover": "Collect Tokens in Clover", "fieldtoken_mushroom": "Collect Tokens in Mushroom",
    **{f"gatherpetal_{color}": f"Catch {color.title()} Bloom Petals" for color in PETAL_FIELDS if color != "any"},
}
# Rows told by these words, where the action's own name isn't in the text
ROW_WORDS = {
    "pollen_honey": {"make", "honey"}, "pollen_conversion": {"honey", "conversion", "link"},
    "fieldtoken_hub": {"honey", "token", "hub"}, "fieldtoken_sunflowerseed": {"sunflower", "seed"},
    "collect_sprouts": {"sprout", "token"}, "collect_moon-sprouts": {"moon", "charm"}, "gatherpetal_any": {"petal"},
    "nectar_satisfying": {"satisfying", "nectar"}, "nectar_invigorating": {"invigorating", "nectar"},
    "fieldtoken_clover": {"clover", "token"}, "fieldtoken_mushroom": {"mushroom", "token"},
    "collect_gingerbread-house": {"gingerbread", "house"}, "collect_stockings": {"stocking"},
    # Worded "Deliver a Present" and "Purchase 1 Item" in some years
    **{f"manual_give {count}": {"present"} for count in ("1 present", "2 presents", "5 presents")},
    **{f"manual_buy {count} from bee bear's catalog": {"catalog"} for count in ("1 item", "2 items")},
}
# Quest-only gather settings per objective: allowed values besides "auto", which keeps the field's value.
OBJECTIVE_SETTING_CHOICES = {
    "size": ("xs", "s", "m", "l", "xl"),
    "width": tuple(str(number) for number in range(1, 9)),
    "invert_lr": ("on", "off"),
    "invert_fb": ("on", "off"),
    "shift_lock": ("on", "off"),
    "field_drift_compensation": ("on", "off"),
    "turn": ("none", "left", "right"),
    "turn_times": ("1", "2", "3", "4"),
    "use_whirlwig_fallback": ("on", "off"),
    "start_location": ("center", "upper right", "right", "lower right", "bottom",
                       "lower left", "left", "upper left", "top"),
    "distance": tuple(str(number) for number in range(1, 11)),
    "goo": ("on", "off"),
    "goo_interval": ("3", "5", "10", "15", "30", "60"),
}
QUEST_DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "bss" / "quest_data.txt"


def load_quest_catalog(path=QUEST_DATA_PATH):
    """Read the shared quest catalog used by detection and the settings editor."""
    catalog = {}
    giver, title = None, None
    with open(path, encoding="utf-8") as source:
        for line in (line.strip() for line in source):
            if not line:
                continue
            if line.startswith("==") and line.endswith("=="):
                giver, title = line.strip("="), None
                catalog[giver] = {}
            elif line.startswith("-"):
                title = line.lstrip("-").strip()
                catalog[giver][title] = []
            else:
                catalog[giver][title].append(line)
    return catalog


def objective_type(action):
    return re.sub(r"^(kill|feed|use|donate)_(?:\d+|\*)_", r"\1_", action.replace(" ", "_"))


def objective_setting_prefix(objective):
    return "quest_objective_" + objective_type(objective["action"]) + "_"


def gather_objective_types(catalog):
    """Describe each catalog gathering objective once, independent of giver."""
    types = {}
    for quests in catalog.values():
        for actions in quests.values():
            for objective in make_quest_objectives("", "", actions, ["unknown"] * len(actions)):
                if not is_gather_objective(objective):
                    continue
                action = objective["action"]
                key = objective_type(action)
                kind, _, target = action.partition("_")
                name = target.replace("_", " ").title()
                if action in GATHER_LABELS:
                    label = GATHER_LABELS[action]
                elif kind == "use":
                    label = "Use " + QUEST_ITEMS[target.partition("_")[2]][0].title()
                elif kind in ("gather", "gathergoo", "gatherpetal"):
                    label = {"gather": "Pollen", "gathergoo": "Goo", "gatherpetal": "Bloom Petals"}[kind] + " in " + name
                elif kind in ("pollen", "pollengoo"):
                    label = "Collect " + name + (" Pollen" if kind == "pollen" else " Goo")
                else:
                    name = {"redability": "Red Ability", "blueability": "Blue Ability",
                            "redboost": "Red Boost", "blueboost": "Blue Boost"}.get(target, name)
                    label = "Collect " + name + " Tokens"
                types[key] = {"value": key, "label": label, "field": objective["field"],
                              "fields": [objective["field"]] if objective["field"] else list(COLOR_FIELDS[objective["color"]])}
    return [types[key] for key in sorted(types)]


def quest_giver_order(settings):
    order = next((settings[key] for key in ("task_list", "task_queue", "task_priority_order")
                  if isinstance(settings.get(key), list)), [])
    ordered = [task[6:].replace("_", " ") for task in order if task.startswith("quest_")]
    return [giver for giver in dict.fromkeys(ordered + list(QUEST_GIVERS))
            if giver in QUEST_GIVERS and settings.get(giver.replace(" ", "_") + "_quest", False)
            and settings.get("bees", 50) >= QUEST_GIVER_MIN_BEES.get(giver, 0)]


def bee_locked_quest_givers(settings):
    """(giver, bees needed) for givers switched on that the Bees setting keeps out of quest_giver_order."""
    return [(giver, needed) for giver, needed in QUEST_GIVER_MIN_BEES.items()
            if settings.get(giver.replace(" ", "_") + "_quest", False) and settings.get("bees", 50) < needed]


def quest_title_label(title):
    return title.title().replace("'S", "'s")


def manual_objective_name(action):
    """'manual_use 10 red portal' -> 'Use 10 Red Portal'; 'use_10_fielddice' -> 'Use 10 Field Dice'"""
    if action in GATHER_LABELS:
        return GATHER_LABELS[action]
    kind, _, target = action.partition("_")
    if kind == "manual":
        return quest_title_label(target)
    if kind == "pollengoo":
        return "Collect Goo" if target == "any" else f"Collect {target.title()} Goo"
    if kind == "collect":
        return "Use the " + target.replace("-", " ").title()
    if action == "challenge_ant":
        return "Play the Ant Challenge"
    if kind == "feed":
        count, _, item = target.partition("_")
        amount = "" if count == "*" else count + " "
        name = item.title()
        if count != "1":
            name = name[:-1] + "ies" if item.endswith("berry") else name + "s"
        return f"Feed {amount}{name} to Bees"
    if kind == "loot":
        return f"Collect {target.replace('_', ' ').title()}"
    if kind == "gathergoo":
        return f"Collect Goo in {target.title()}"
    if kind == "gather":
        return f"Collect Pollen in {target.title()}"
    if kind == "pollen":
        return "Collect Pollen" if target == "any" else f"Collect {target.title()} Pollen"
    if kind == "token":
        name = {"redability": "Red Ability", "blueability": "Blue Ability",
                "redboost": "Red Boost", "blueboost": "Blue Boost"}.get(target, target.title())
        return f"Collect {name} Tokens"
    if kind == "fieldtoken" and target in ("blueberry", "strawberry"):
        return f"Collect {target[:-1].title()}ies"
    if kind == "kill":
        count, mob = target.split("_", 1) if "_" in target else ("", target)
        name = {"armyant": "Army Ant", "fireant": "Fire Ant", "flyingant": "Flying Ant", "giantant": "Giant Ant",
                "kingbeetle": "King Beetle", "rhinobeetle": "Rhino Beetle", "tunnelbear": "Tunnel Bear"}.get(mob, mob.title())
        if count != "1":
            name = {"werewolf": "Werewolves", "mantis": "Mantises"}.get(mob, name + "s")
        return f"Defeat {count} {name}" if count else f"Defeat {name}"
    if kind == "use":
        count, _, key = target.partition("_")
        if key in QUEST_ITEMS:
            return f"Use {count} {QUEST_ITEMS[key][0].title()}"
    if kind == "donate":
        count, _, item = target.partition("_")
        return f"Donate {count} {item.title()} to the Wind Shrine"
    if kind == "pairs":
        return f"Match {target} Memory Match pairs"
    if kind == "quest":
        return f"Complete a {target.replace('-', ' ').title()} quest"
    if kind == "vicious":
        return f"Defeat {target} Vicious Bees"
    if kind == "craft":
        return f"Craft {target} ingredients with the Blender"
    return action


def quest_item(objective):
    """Inventory key of a use row: 'use_10_fielddice' -> 'fielddice'."""
    return objective["action"].rpartition("_")[2] if objective["kind"] == "use" else None


def beesmas_task_key(title, action):
    """How a task turned off for a Beesmas quest is saved. A feed row's amount changes as it is done."""
    return title + "|" + re.sub(r"^feed_(\d+|\*)_", "feed_", action)


def beesmas_quest_task_keys(giver, title):
    """Saved off-task keys for every task the macro can do in a Beesmas quest."""
    actions = load_quest_catalog().get(giver, {}).get(title, ())
    return [beesmas_task_key(title, objective["action"])
            for objective in make_quest_objectives(giver, title, actions, ["unknown"] * len(actions))
            if objective["kind"] != "manual"]


def beesmas_task_off(objective, settings):
    """A task of a Beesmas quest the player turned off, to do by hand."""
    off = settings.get("quest_beesmas_off_tasks")
    return (objective.get("title") in BEESMAS_QUESTS and isinstance(off, list)
            and beesmas_task_key(objective["title"], objective["action"]) in off)


def objective_allowed(objective, settings):
    """False for rows the user keeps to themselves: manual rows, turned off Beesmas tasks and rows whose own setting is off."""
    if beesmas_task_off(objective, settings):
        return False
    kind = objective["kind"]
    if kind == "use":
        return bool(settings.get(QUEST_ITEMS[quest_item(objective)][1]))
    if kind in ("gathergoo", "pollengoo"):
        return bool(settings.get("quest_goo", True))
    if kind == "feed":
        return bool(settings.get("quest_feed_bees", True))
    if kind == "donate":
        return bool(settings.get(QUEST_DONATE_SETTING))
    if kind == "pairs":
        return bool(settings.get(QUEST_PAIRS_SETTING))
    if kind == "craft":
        return settings.get(QUEST_BLENDER_SETTING, "none") not in (None, "none")
    if kind == "quest":
        # Done by working that giver's own quests, so it needs that giver switched on.
        return bool(settings.get(objective["action"].partition("_")[2].replace("-", "_") + "_quest"))
    if kind == "vicious":
        return bool(settings.get("quest_stinger_hunt", True))
    return kind != "manual"


def loot_tasks(row, settings):
    """The enabled tasks that bring the drop or nectar a Beesmas row asks for."""
    if beesmas_task_off(row, settings):
        return []
    item = row["action"].split("_")[-1]
    planters = settings.get("planters_mode") == 2
    if row["action"].startswith("nectar_"):
        kept = range(settings.get("auto_upkeep_nectars", 5))
        return ["planters"] if planters and item in [settings.get(f"auto_priority_{i}_nectar") for i in kept] else []
    tasks = []
    if item in ("bitterberries", "field dice") and settings.get("spider") and settings.get("spider_loot", True):
        tasks.append("kill_spider")
    if item == "bitterberries" and planters and all(settings.get(name) for name in (
            "planter_bonus_loot", "auto_planter_pesticide", "auto_field_strawberry")):
        tasks.append("planters")
    if item == "micro-converter":
        tasks += ["kill_" + boss for boss in ("coconut_crab", "tunnel_bear") if settings.get(boss)]
        if settings.get("mondo_buff") and settings.get("mondo_buff_loot") and not settings.get("mondo_buff_damage"):
            tasks.append("mondo_buff")
    if item == settings.get(QUEST_BLENDER_SETTING):
        tasks.append("blender_quest_craft")
    for board in LOOT_BOARDS.get(item, ()):
        name = board.replace("normal_", "") + "memory_match"
        if settings.get(name) and not any(item in settings.get("memory_match_disabled_rewards" + end, ())
                                          for end in ("", "_" + board[:-1])):
            tasks.append("collect_" + name)
    return tasks


def collect_task(action):
    """The collect setting a row's action stands for. Gingerbread Bears and visits to their house are two rows."""
    target = action.partition("_")[2]
    return "gingerbread" if target == "gingerbread-house" else target


def blocked_beesmas_row(objective, settings, field_settings):
    """A Beesmas row that would use up something the player hasn't turned on, so it is left to them.

    settings: the saved profile, not one a quest has already switched tasks on in.
    """
    if objective["title"] not in BEESMAS_QUESTS:
        return False
    if beesmas_task_off(objective, settings):
        return True
    if objective["kind"] in ("gathergoo", "pollengoo"):
        choice = str(settings.get(objective_setting_prefix(objective) + "goo", "auto"))
        if choice != "auto":
            return choice != "on"
        return not (field_settings.get(objective["field"]) or {}).get("goo")
    if objective["kind"] == "gatherpetal":
        return settings.get("ignore_petal_quests", False)
    if objective["kind"] == "collect":
        target = collect_task(objective["action"])
        if target in ("sprouts", "moon-sprouts"):
            return not settings.get("sprouts_enable") or (target == "moon-sprouts" and not settings.get("moon_sprouts_enable"))
        if target == "honeystorm":
            return not (settings.get("honeystorm") and settings.get("honeystorm_collect_tokens"))
        return not settings.get(target)
    mob = kill_objective_mob(objective["action"]) if objective["kind"] == "kill" else ""
    return "ant" in mob and mob != "mantis" and not settings.get("ant_challenge")


def _beesmas_task_need(objective, settings, field_settings):
    """What has to be turned on before the macro does this task, or None when nothing does."""
    kind = objective["kind"]
    target = collect_task(objective["action"])
    if not objective_allowed(objective, settings):
        item = {"gathergoo": "Goo", "pollengoo": "Goo", "feed": "Feed Bees", "donate": "Wind Shrine Donations",
                "pairs": "Memory Match", "vicious": "Vicious Bees", "craft": "Blender Crafts"}.get(kind)
        if kind == "use":
            item = QUEST_ITEMS[quest_item(objective)][0].title()
        return f"Needs {item} on in Quest Items" if item else None
    if kind == "vicious" and not any(settings.get("stinger_" + field) for field in
                                     ("pepper", "mountain_top", "rose", "cactus", "spider")):
        return "Needs a Stinger Hunt field on"
    if kind == "loot":
        return None if loot_tasks(objective, settings) else "Needs a task or Memory Match that drops it"
    if kind == "nectar":
        return None if loot_tasks(objective, settings) else "Needs automatic planters that keep this nectar"
    if not blocked_beesmas_row(objective, settings, field_settings):
        return None
    if kind in ("gathergoo", "pollengoo"):
        field = objective["field"]
        if settings.get(objective_setting_prefix(objective) + "goo") == "off":
            return "Needs Use Goo set to On for this objective in Objectives"
        return f"Needs goo on for the {field.title()} field" if field else "Needs goo on in this objective's settings"
    if kind == "gatherpetal":
        return "Ignore Petal Quests is on"
    if kind == "kill":
        return "Needs Ant Challenge on"
    if target == "honeystorm":
        return "Needs Honeystorm and its token collection on"
    name = {"sprouts": "Sprouts", "moon-sprouts": "Sprouts and Moon Sprouts"}.get(target, target.replace("_", " ").title())
    return f"Needs {name} on"


def beesmas_quest_tasks(settings, field_settings):
    """Every Beesmas quest and its tasks, for choosing the ones the macro does."""
    catalog = load_quest_catalog()
    off = settings.get("quest_beesmas_off_tasks")
    off = off if isinstance(off, list) else []
    everything = {**settings, "quest_beesmas_off_tasks": []}
    quests = []
    for giver in QUEST_GIVERS:
        for title, actions in catalog.get(giver, {}).items():
            if title not in BEESMAS_QUESTS:
                continue
            tasks = []
            for objective in make_quest_objectives(giver, title, actions, ["unknown"] * len(actions)):
                key = beesmas_task_key(title, objective["action"])
                manual = objective["kind"] == "manual"
                tasks.append({"key": key, "label": manual_objective_name(objective["action"]),
                              "manual": manual, "on": key not in off,
                              "need": None if manual else _beesmas_task_need(objective, everything, field_settings)})
            quests.append({"giver": giver.title(), "title": quest_title_label(title), "tasks": tasks})
    return quests


def make_quest_objectives(giver, title, actions, statuses, remaining=None):
    """remaining: what the quest log still asks for per row (None where it couldn't be read)."""
    objectives = []
    identity_title = tuple(actions) if giver == "brown bear" else title
    for row, (action, status) in enumerate(zip(actions, statuses)):
        kind, _, target = action.partition("_")
        field = target.replace("_", " ") if kind in ("gather", "gathergoo", "gatherpetal") else None
        color = "any"
        if kind == "gatherpetal" and target in PETAL_FIELDS:
            field = PETAL_FIELDS[target]
        elif kind in ("pollen", "pollengoo") and target in COLOR_FIELDS:
            color = target
        elif kind == "fieldtoken":
            field = {"sunflowerseed": "sunflower", "hub": "hive hub", "clover": "clover", "mushroom": "mushroom"}.get(target)
            color = {"blueberry": "blue", "strawberry": "red"}.get(target, "any")
        elif kind == "token" and target != "honey":
            color = {"blueability": "blue", "blueboost": "blue", "bomb": "blue",
                     "redability": "red", "redboost": "red", "rage": "red"}.get(target, "any")
        objectives.append({"id": (giver, identity_title, row), "giver": giver, "title": title,
                           "row": row, "action": action, "kind": kind, "field": field,
                           "color": color, "status": status,
                           "remaining": remaining[row] if remaining else None})
    return objectives


def kill_objective_mob(action):
    """The mob a kill objective asks for ("kill_10_ladybug" -> "ladybug"), or None."""
    kind, _, target = action.partition("_")
    if kind != "kill":
        return None
    count, _, mob = target.partition("_")
    return mob if count.isdigit() and mob else target


def quest_uses_ant_challenge(action, settings):
    return action == "challenge_ant" or (
        action == "token_rage" and settings.get("quest_objective_token_rage_field", "auto") == "auto")


def is_gather_objective(objective, settings=None):
    if objective["kind"] == "use":
        # Items used during a gather or conversion need that trip made; the hub trip stands alone.
        return (QUEST_ITEMS[quest_item(objective)][2] != "hub"
                and (settings is None or objective_allowed(objective, settings)))
    return (objective["kind"] in ("gather", "gathergoo", "gatherpetal", "pollen", "pollengoo", "token", "fieldtoken")
            and (settings is None or (objective_allowed(objective, settings)
                                      and not quest_uses_ant_challenge(objective["action"], settings))))


def objective_matches_text(action, text):
    """Identify a row by its requirement when some rows are missing."""
    def singular(word):
        if word in ("werewolves", "mantises", "waxes"):
            return {"werewolves": "werewolf", "mantises": "mantis", "waxes": "wax"}[word]
        word = re.sub(r"ies$", "y", word)
        return word[:-1] if word.endswith("s") and word != "mantis" else word

    tokens = [singular(word) for word in re.findall(r"[a-z]+", text.lower())]
    words = set(tokens)
    kind, _, target = action.partition("_")
    if action in ROW_WORDS:
        return ROW_WORDS[action] <= words
    if kind == "loot":
        return {"collect", *map(singular, re.findall(r"[a-z]+", target))} <= words
    if kind in ("gather", "gathergoo", "gatherpetal"):
        field_words = {singular(word) for word in target.replace("_", " ").split()}
        required = {"gathergoo": "goo", "gatherpetal": "petal"}.get(kind, "pollen")
        return field_words.issubset(words) and required in words
    if kind in ("pollen", "pollengoo"):
        required = "goo" if kind == "pollengoo" else "pollen"
        if target == "any":
            # Any-colour pollen names no colour or field; otherwise every gather row would match it.
            return required in words and not words.intersection(("white", "blue", "red", "field", "from"))
        # "Red Pollen from the Cactus Field" belongs to the field row, not the any-field colour row.
        return (target in words and required in words
                and (kind == "pollengoo" or "from" not in words or "from %s flowers" % target in text.lower()))
    if kind == "token":
        if target == "honey":
            return {"honey", "token"} <= words and "hub" not in words
        names = {"blueboost": ("blue", "boost"), "redboost": ("red", "boost"),
                 "blueability": ("blue", "ability"), "redability": ("red", "ability")}
        return set(names.get(target, (target,))).issubset(words)
    if kind == "kill":
        target = re.sub(r"^\d+_", "", target)
        name = "".join(singular(word) for word in re.findall(r"[a-z]+", target))
        # "Army Ants" is its own mob, not the plain ant.
        nouns = {tokens[index] for index in range(len(tokens))
                 if not (tokens[index] == "ant" and index and tokens[index - 1] in ("army", "fire", "flying", "giant"))}
        nouns |= {"".join(pair) for pair in zip(tokens, tokens[1:])}
        return name in nouns and bool(words.intersection(("defeat", "kill", "slay", "destroy")))
    if kind == "feed":
        item = target.split("_", 1)[-1]
        return {singular(word) for word in item.replace("_", " ").split()}.issubset(words) and bool(words.intersection(("feed", "give")))
    if action == "collect_gingerbread" and "house" in words:
        return False  # the bears, not a visit to the house that gives them
    if kind == "collect":
        if target == "field-booster":
            # Any booster: the row names no colour, unlike the red and blue booster rows.
            return {"field", "booster"}.issubset(words) and not words.intersection(("red", "blue", "mountain"))
        return set(re.findall(r"[a-z]+", target)).issubset(words)
    if kind == "fieldtoken":
        # A berry row names no gather resource; the strawberry pollen row names the field too.
        return (target in words and bool(words.intersection(("collect", "obtain", "token")))
                and not words.intersection(("pollen", "goo", "petal")))
    if kind in ("use", "donate"):
        item = QUEST_ITEMS[target.rpartition("_")[2]][0] if kind == "use" else target.partition("_")[2]
        verbs = ("use", "share") if kind == "use" else ("donate",)
        return {singular(word) for word in item.split()}.issubset(words) and bool(words.intersection(verbs))
    if kind == "pairs":
        return "pair" in words
    if kind == "quest":
        return set(target.split("-")).issubset(words) and "quest" in words
    if kind == "vicious":
        return bool(re.search(r"\bvicious\b", text.lower())) and bool(words.intersection(("defeat", "kill", "slay", "destroy")))
    if kind == "craft":
        return "blender" in words
    if kind == "challenge":
        return {"ant", "challenge"}.issubset(words)
    if kind == "manual":
        # Rows only the user can do are matched by their wording, so they get a status on scrolled screens too.
        numbers = set(re.findall(r"\d+", text.replace(",", "")))
        if words & {"a", "an"}:
            numbers.add("1")  # cards write one as "a"
        return {singular(word) for word in re.findall(r"[a-z]+", target)}.issubset(words) \
            and set(re.findall(r"\d+", target.replace(",", ""))).issubset(numbers)
    return False


def ai_pattern_for_field(pattern, field, any_field=False):
    """The pattern itself, or Mixed AI for a color's AI pattern in a field it isn't made for. any_field: the setting
    that lets every pattern run in every field."""
    return pattern if any_field or field in AI_PATTERN_FIELDS.get(pattern, (field,)) else "fuzzy_ai_gather"


def allowed_fields(objective, settings, field_settings):
    if objective["field"]:
        return [objective["field"]] if objective["field"] in field_settings else []
    fields = [field for field in COLOR_FIELDS.get(objective["color"], ()) if field in field_settings]
    key = objective_setting_prefix(objective) + "field"
    preferred = settings.get(key, "auto")
    return [preferred] if preferred in fields else fields


def quest_gather_settings(objective, field, settings, field_settings):
    resolved = dict(field_settings[field])
    if objective["title"] in BEESMAS_QUESTS:
        token = {"token_honey": "Honey Token", "fieldtoken_hub": "Honey Token", "token_treat": "Treat",
                 "fieldtoken_sunflowerseed": "Sunflower Seed", "token_snowflake": "Snowflake",
                 "token_inspire": "Inspire Token", "fieldtoken_blueberry": "Blueberry",
                 "fieldtoken_strawberry": "Strawberry"}.get(objective["action"])
        if token:
            resolved["fuzzy_ai_allow_tokens"] = [token, "Duped " + token]
    if objective["kind"] in ("gathergoo", "pollengoo"):
        resolved["goo"] = True
        resolved["goo_interval"] = 3
    if objective["kind"] == "gatherpetal":
        # BloomsAI needs its own pattern settings. The field's turn and drift
        # compensation belong to its normal pattern; a turned camera or disabled
        # drift compensation breaks BloomsAI's homography and sprinkler anchor.
        preset = (resolved.get("pattern_presets") or {}).get("blooms_ai") or {}
        resolved.update({key: value for key, value in preset.items()
                         if key not in ("mins", "backpack", "return")})
        resolved["shape"] = "blooms_ai"
        if settings.get("petal_quest_gather_mins", 0):
            resolved["mins"] = settings["petal_quest_gather_mins"]
        if settings.get("petal_quest_gather_return", "no override") != "no override":
            resolved["return"] = settings["petal_quest_gather_return"]
    prefix = objective_setting_prefix(objective)
    for setting, key in (("mins", "mins"), ("return", "return"), ("pattern", "shape"), ("backpack", "backpack")):
        value = settings.get(prefix + setting, 0 if setting == "mins" else "auto")
        if value not in (None, "auto", "no override", 0, ""):
            if key in ("mins", "backpack"):
                resolved[key] = float(value)
            else:
                resolved[key] = MacroProfileStore.PATTERN_RENAMES.get(value, value) if isinstance(value, str) else value
    for setting in OBJECTIVE_SETTING_CHOICES:
        value = str(settings.get(prefix + setting, "auto"))
        if value in ("on", "off"):
            resolved[setting] = value == "on"
        elif value != "auto":
            resolved[setting] = int(value) if value.isdigit() else value
    resolved["infinite_gather"] = False
    resolved["plant_sprout"] = False
    resolved["shape"] = ai_pattern_for_field(resolved["shape"], field, settings.get("show_disabled_patterns", False))
    if resolved["shape"] in ("fuzzy_ai_gather", "blue_ai_gather", "red_ai_gather", "white_ai_gather", "blooms_ai"):
        resolved["start_location"] = "center"
        resolved["shift_lock"] = False
    return resolved


def preferred_quest_field(objective, settings, field_settings, required=()):
    fields = allowed_fields(objective, settings, field_settings)
    enabled = [field for field, active in zip(settings.get("fields", []), settings.get("fields_enabled", [])) if active]
    return _preferred_field(objective, fields, enabled, required)


def _preferred_field(objective, fields, enabled, required):
    default = "rose" if objective["color"] == "red" else "pine tree"
    return next((field for field in list(required) + enabled + [default] + fields if field in fields), None)


def quest_gather_defaults(action, settings, field_settings):
    """Preview each Auto choice using the same field and setting rules as gathering."""
    objective = make_quest_objectives("", "", [action], ["unknown"])[0]
    prefix = objective_setting_prefix(objective)
    field = preferred_quest_field(objective, settings, field_settings)
    defaults = {"field": preferred_quest_field(objective, {**settings, prefix + "field": "auto"}, field_settings)}
    if action == "token_rage":
        defaults["field"] = "ant challenge"
    properties = {"pattern": "shape", "mins": "mins", "backpack": "backpack", "return": "return",
                  **{key: key for key in OBJECTIVE_SETTING_CHOICES}}
    for property_name, key in properties.items():
        inherited = {**settings, prefix + property_name: "auto"}
        defaults[property_name] = quest_gather_settings(objective, field, inherited, field_settings)[key]
    return defaults


def choose_quest_gather(objectives, settings, field_settings, current_field=None):
    """Return one gather and the objectives that can share its settings."""
    order = quest_giver_order(settings)
    order_index = {giver: index for index, giver in enumerate(order)}
    pending = sorted(
        (obj for obj in objectives if is_gather_objective(obj, settings) and obj["status"] != "complete" and obj["giver"] in order_index),
        key=lambda obj: (order_index[obj["giver"]], obj["row"]),
    )
    if not pending:
        return None
    allowed = [(obj, allowed_fields(obj, settings, field_settings)) for obj in pending]
    required = [fields[0] for _, fields in allowed if len(fields) == 1]
    enabled = [field for field, active in zip(settings.get("fields", []), settings.get("fields_enabled", [])) if active]
    if settings.get("quest_scheduling") != "optimize quest completion":
        # In priority order the first eligible row always has a preferred field.
        for pos, (objective, fields) in enumerate(allowed):
            if not fields:
                continue
            field = _preferred_field(objective, fields, enabled, required)
            resolved = quest_gather_settings(objective, field, settings, field_settings)
            shared = [obj for idx, (obj, choices) in enumerate(allowed)
                      if field in choices and (idx == pos or quest_gather_settings(obj, field, settings, field_settings) == resolved)]
            return {"objective": objective, "field": field, "settings": resolved,
                    "objectives": shared, "preferred": True}
        return None

    groups = {}
    candidates = []
    for objective, fields in allowed:
        preferred = _preferred_field(objective, fields, enabled, required)
        for field in fields:
            resolved = quest_gather_settings(objective, field, settings, field_settings)
            # Presets can contain dicts. Compare settings directly, and keep every
            # row, including distinct objectives with the same id or action.
            field_groups = groups.setdefault(field, [])
            for other, shared in field_groups:
                if other == resolved:
                    break
            else:
                shared = []
                field_groups.append((resolved, shared))
            shared.append(objective)
            candidates.append({"objective": objective, "field": field, "settings": resolved,
                               "objectives": shared, "preferred": field == preferred})
    if not candidates:
        return None
    return min(candidates, key=lambda item: (item["field"] != current_field, -len(item["objectives"]),
               order_index[item["objective"]["giver"]], item["objective"]["row"], not item["preferred"]))


def quest_check_due(settings, elapsed):
    return settings.get("quest_progress_check_mode", "interval") == "every iteration" or elapsed >= max(1, float(settings.get("quest_progress_check_seconds", 10)))
