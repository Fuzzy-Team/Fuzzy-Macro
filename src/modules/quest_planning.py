"""Quest objective identity, gather settings, and field scheduling."""

import re
from pathlib import Path

from modules.misc.macro_profile import MacroProfileStore


QUEST_GIVERS = ("polar bear", "brown bear", "black bear", "honey bee", "bucko bee", "riley bee",
                "panda bear", "science bear", "mother bear", "onett", "spirit bear")
# Givers with a fixed list of quests that ends: they are switched off after the last one.
FIXED_LINE_GIVERS = ("panda bear", "science bear", "mother bear", "onett", "spirit bear")
# These three can also be read as a single quest outside the event.
BEESMAS_LINE_QUESTS = ("onett's yard art on the lid", "panda bear's snowbear", "science bear's beesmas lights")
BEESMAS_QUESTS = BEESMAS_LINE_QUESTS + (
    "polar bear's beesmas feast", "brown bear's stockings", "black bear's honey wreath",
    "honey bee's honey wreath", "mother bear's gingerbread house", "bucko bee's snow machine",
    "riley bee's honeyday candles", "spirit bear's galentine's shrine",
)


def empty_hand_in_switch_off(title, last_title, submitting, empty_count):
    """After a visit that brought no quest: "off" saves the giver off, "skip" leaves them for this run, None waits."""
    if submitting and title == last_title:
        return "off"
    if (submitting and title in BEESMAS_QUESTS) or empty_count >= 3:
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
QUEST_VICIOUS_SETTING = "quest_hunt_vicious"
QUEST_BLENDER_SETTING = "quest_blender_item"
LOOT_BOARDS = {
    "field dice": ("normal", "mega", "winter"),
    "micro-converter": ("normal", "mega", "extreme", "winter"),
    "gumdrops": ("normal", "mega", "extreme", "winter"),
    "soft wax": ("winter",),
}
BLUE_FIELDS = ("blue flower", "bamboo", "pine tree", "stump")
RED_FIELDS = ("mushroom", "strawberry", "rose", "pepper")
FIELDS = ("sunflower", "dandelion", "mushroom", "blue flower", "clover", "strawberry",
          "spider", "bamboo", "pineapple", "stump", "cactus", "pumpkin", "pine tree",
          "rose", "mountain top", "pepper", "coconut")
COLOR_FIELDS = {"blue": BLUE_FIELDS, "red": RED_FIELDS,
                "white": tuple(field for field in FIELDS if field != "mountain top"), "any": FIELDS}
# A petal colour on a mixed quest is a required row. Keep its name separate
# from the field so the two colours on Bucko's card can share a Bamboo gather.
PETAL_FIELDS = {"blue": "bamboo", "cyan": "bamboo", "white": "spider", "yellow": "sunflower", "any": None}
GATHER_LABELS = {
    "pollen_honey": "Make Honey", "pollen_conversion": "Complete Honey Conversion Links",
    "fieldtoken_hub": "Collect Honey Tokens in the Hub Field", "fieldtoken_sunflowerseed": "Collect Sunflower Seeds",
    "collect_gingerbread": "Collect Gingerbread Bears", "collect_sprouts": "Collect Tokens from Sprouts",
    "collect_moon-sprouts": "Collect Moon Charms", "collect_honeystorm": "Collect Tokens from Honeystorms",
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
                kind, _, target = objective["action"].partition("_")
                name = target.replace("_", " ").title()
                if action in GATHER_LABELS:
                    label = GATHER_LABELS[action]
                elif kind == "gatherpetal" and target in PETAL_FIELDS:
                    label = "Catch Bloom Petals" if target == "any" else f"Catch {name} Bloom Petals"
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


def manual_objective_name(action):
    """'manual_use 10 red portal' -> 'Use 10 Red Portal'; 'use_10_fielddice' -> 'Use 10 Field Dice'"""
    if action in GATHER_LABELS:
        return GATHER_LABELS[action]
    kind, _, target = action.partition("_")
    if kind == "loot":
        count, item = target.split("_", 1)
        return f"Collect {count} {item.title()}"
    if kind == "nectar":
        return f"Collect {target.title()} Nectar"
    if kind == "gatherpetal":
        return "Catch Bloom Petals" if target == "any" else f"Catch {target.title()} Bloom Petals"
    if kind == "gathergoo":
        return f"Collect Goo in {target.title()}"
    if kind == "kill" and target.endswith("_fireant"):
        return "Defeat Fire Ants"
    if kind == "use":
        count, _, key = target.partition("_")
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
    return target.title()


def quest_item(objective):
    """Inventory key of a use row: 'use_10_fielddice' -> 'fielddice'."""
    return objective["action"].rpartition("_")[2] if objective["kind"] == "use" else None


def objective_allowed(objective, settings):
    """False for rows the user keeps to themselves: manual rows, and item/ticket rows whose setting is off."""
    kind = objective["kind"]
    if kind == "use":
        return bool(settings.get(QUEST_ITEMS[quest_item(objective)][1]))
    if kind == "donate":
        return bool(settings.get(QUEST_DONATE_SETTING))
    if kind == "pairs":
        return bool(settings.get(QUEST_PAIRS_SETTING))
    if kind == "vicious":
        return bool(settings.get(QUEST_VICIOUS_SETTING))
    if kind == "craft":
        return settings.get(QUEST_BLENDER_SETTING, "none") not in (None, "none")
    if kind == "quest":
        # Done by working that giver's own quests, so it needs that giver switched on.
        return bool(settings.get(objective["action"].partition("_")[2].replace("-", "_") + "_quest"))
    return kind != "manual"


def loot_tasks(row, settings):
    """Enabled sources of a Beesmas drop. Never use an item to satisfy a collection row."""
    if row["status"] != "incomplete":
        return []
    _, count, item = row["action"].split("_", 2)
    tasks = []
    if item in ("bitterberries", "field dice") and settings.get("spider") and settings.get("spider_loot", True):
        tasks.append("kill_spider")
    if item == "micro-converter":
        tasks.extend("kill_" + boss for boss in ("coconut_crab", "tunnel_bear") if settings.get(boss))
        if settings.get("mondo_buff") and settings.get("mondo_buff_loot"):
            tasks.append("mondo_buff")
    if item in ("field dice", "gumdrops", "soft wax") and settings.get(QUEST_BLENDER_SETTING) == item:
        if 0 < (row["remaining"] or 0) <= int(count):
            tasks.append("blender")
    for board in LOOT_BOARDS.get(item, ()):
        name = "memory_match" if board == "normal" else board + "_memory_match"
        if (settings.get(name) and item not in settings.get("memory_match_disabled_rewards", [])
                and item not in settings.get("memory_match_disabled_rewards_" + board, [])):
            tasks.append("collect_" + name)
    return tasks


def blocked_beesmas_row(objective, settings, field_settings):
    """A Beesmas row that would use up something the player hasn't turned on, so it is left to them.

    settings: the saved profile, not one a quest has already switched tasks on in.
    """
    if objective["title"] not in BEESMAS_QUESTS:
        return False
    if objective["kind"] in ("gathergoo", "pollengoo"):
        choice = str(settings.get(objective_setting_prefix(objective) + "goo", "auto"))
        if choice != "auto":
            return choice != "on"
        return not (field_settings.get(objective["field"]) or {}).get("goo")
    if objective["kind"] == "gatherpetal":
        return settings.get("ignore_petal_quests", False)
    if objective["kind"] == "collect":
        target = objective["action"].partition("_")[2]
        if target in ("sprouts", "moon-sprouts"):
            return not settings.get("sprouts_enable") or (target == "moon-sprouts" and not settings.get("moon_sprouts_enable"))
        if target == "honeystorm":
            return not (settings.get("honeystorm") and settings.get("honeystorm_collect_tokens"))
        return not settings.get(target)
    mob = kill_objective_mob(objective["action"]) if objective["kind"] == "kill" else ""
    return "ant" in mob and mob != "mantis" and not settings.get("ant_challenge")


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
            field = {"sunflowerseed": "sunflower", "hub": "hive hub"}.get(target)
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
            and (settings is None or not quest_uses_ant_challenge(objective["action"], settings)))


def objective_matches_text(action, text):
    """Identify a row by its requirement when some rows are missing."""
    def singular(word):
        if word == "waxes":
            return "wax"
        if word in ("werewolves", "mantises"):
            return {"werewolves": "werewolf", "mantises": "mantis"}[word]
        word = re.sub(r"ies$", "y", word)
        return word[:-1] if word.endswith("s") and word != "mantis" else word

    tokens = [singular(word) for word in re.findall(r"[a-z]+", text.lower())]
    words = set(tokens)
    kind, _, target = action.partition("_")
    if kind == "loot":
        item = target.partition("_")[2]
        return "collect" in words and {singular(w) for w in re.findall(r"[a-z]+", item)} <= words
    if kind == "nectar":
        return {target, "nectar"} <= words
    if kind == "gatherpetal" and target in PETAL_FIELDS:
        return "petal" in words and (target == "any" or target in words)
    if action == "pollen_honey":
        return {"make", "honey"} <= words
    if action == "pollen_conversion":
        return {"honey", "conversion", "link"} <= words
    if action == "fieldtoken_sunflowerseed":
        return {"sunflower", "seed"} <= words
    if action == "fieldtoken_hub":
        return {"honey", "token", "hub"} <= words
    if action == "collect_moon-sprouts":
        return {"moon", "charm"} <= words
    if action == "collect_sprouts":
        return {"sprout", "token"} <= words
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
        return target in words and required in words and (kind == "pollengoo" or "from" not in words)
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
        return {singular(word) for word in re.findall(r"[a-z]+", target)}.issubset(words) \
            and set(re.findall(r"\d+", target.replace(",", ""))).issubset(numbers)
    return False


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
    if resolved["shape"] in ("fuzzy_ai_gather", "blooms_ai"):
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
