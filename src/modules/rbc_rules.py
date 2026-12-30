"""Robo Bear Challenge decisions: what a screen says, and which quest, bee or upgrade to pick.

Nothing here reads the screen or presses keys. Text arrives as Line objects, so every rule can be tested
from typed-in text.

The challenge window has a fixed pixel layout under a green title bar. Positions in here are pixels from the
bar's top left corner at the size where the bar is TITLE_WIDTH wide.
"""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import List, NamedTuple, Optional, Tuple

TITLE_WIDTH = 526
ROUND_SECONDS = 5 * 60
MAX_TARGET_ROUND = 9  # Round 10 needs Cogmowers hunted across the map, which the macro cannot do
DRIVE_COST = 50
PASS_TICKETS = 50
DRIVES = ("red", "white", "blue")

# Where things are in the challenge window
QUEST_SPLIT_X = 264  # Quest A is left of this, Quest B right
QUEST_CARD_CENTERS = ((142, 270), (386, 270))
CARD_TOP, CARD_BOTTOM = 100, 440
BUTTON_TOP = 445
UPGRADE_COST_BOX = (315, 160)  # left edge and width of an upgrade's price
START_BUTTON = (374, 481)
REROLL_BUTTON = (147, 481)
UPGRADE_LOCK_X = 497
UPGRADE_BODY_DY = 42  # from a card's title line down to the middle of its body
UPGRADE_LOCK_DY = 24

FIELD_COLORS = {
    "sunflower": "white", "dandelion": "white", "spider": "white", "pineapple": "white", "pumpkin": "white",
    "coconut": "white",
    "mushroom": "red", "strawberry": "red", "rose": "red", "pepper": "red",
    "blue flower": "blue", "bamboo": "blue", "pine tree": "blue", "stump": "blue",
    "clover": "mixed", "cactus": "mixed", "mountain top": "mixed",
}

BEES = (
    "basic", "bomber", "brave", "bumble", "cool", "hasty", "looker", "rad", "rascal", "stubborn", "bubble", "bucko",
    "commander", "demo", "exhausted", "fire", "frosty", "honey", "rage", "riley", "shocked", "baby", "carpenter",
    "demon", "diamond", "lion", "music", "ninja", "shy", "buoyant", "fuzzy", "precise", "spicy", "tadpole", "vector",
    "bear", "cobalt", "crimson", "digital", "festive", "gummy", "photon", "puppy", "tabby", "vicious", "windy",
)

UPGRADES = (
    "botnet", "credit", "defragment", "homepage", "iterate", "overfit: blue", "overfit: red", "overfit: white",
    "sharpen", "apm", "blue screen", "crypto", "commit", "dynamo", "equalize", "expansion", "gpu", "multithread",
    "nullify", "outsource", "ram", "router", "saturate", "ssd: blue", "ssd: red", "ssd: white", "subscribe", "virus",
    "vpn", "bandwidth", "base-15", "beebay", "client-side", "demarcate", "f5", "fission", "fov", "furnace", "hdd",
    "inject", "invert", "malware", "nft", "normalize", "pop-up", "proxy", "refractor", "respec: blue", "respec: red",
    "respec: white", "rgb", "synchronize", "torrent", "trojan", "network", "white noise", "virtual pet", "bluetooth",
    "bruteforce", "codec", "corrupt", "fluid simulation", "optimize", "overclock", "pseudo-rng", "reboot",
    "stack overflow", "the cloud", "wifi",
)

# Attack bees first, since every round spawns more mobs, then the bees that make a color's pollen.
_ATTACK_BEES = ("vicious", "windy", "precise", "spicy", "tabby")
DEFAULT_BEES = {
    "red": _ATTACK_BEES + ("crimson", "cobalt", "digital", "music", "vector", "fuzzy", "gummy", "photon", "puppy",
                           "demon", "carpenter", "lion", "baby", "festive", "rage", "bear", "hasty", "riley"),
    "blue": ("buoyant", "tadpole") + _ATTACK_BEES + ("cobalt", "crimson", "digital", "music", "vector", "photon",
                                                     "gummy", "puppy", "ninja", "diamond", "fuzzy", "lion", "baby",
                                                     "festive", "bubble", "bear", "hasty", "bucko"),
    "white": _ATTACK_BEES + ("gummy", "fuzzy", "digital", "crimson", "cobalt", "vector", "music", "photon", "puppy",
                             "carpenter", "demon", "lion", "baby", "festive", "shy", "bear", "hasty", "honey"),
}


def default_upgrades(color):
    """Pollen for every quest first, then the hive's own color, then Cogs and room in the bag."""
    boost = {"red": ("bruteforce",), "blue": ("bluetooth",), "white": ("fluid simulation",)}[color]
    return (("normalize", "optimize", "iterate", f"overfit: {color}") + boost
            + ("credit", "botnet", "subscribe", "ram", "beebay", "reboot", "gpu", "nft", "the cloud", "expansion",
               "hdd", "sharpen", "multithread", "overclock", "virtual pet", "torrent", "vpn", "corrupt",
               f"ssd: {color}"))


class Line(NamedTuple):
    """One line of text and its middle, in challenge window pixels."""
    text: str
    x: float
    y: float


@dataclass
class Objective:
    kind: str  # pollen, honey, convert, defeat or other
    target: str = "any"  # a color, a field, a mob, or "any"
    amount: int = 0
    complete: bool = False


@dataclass
class Quest:
    objectives: List[Objective] = field(default_factory=list)
    reward: int = 0


@dataclass
class Upgrade:
    name: str
    cost: Optional[int]  # None when it couldn't be read
    x: float
    y: float


@dataclass
class Screen:
    state: str  # quests, bees, upgrades or unknown
    round: Optional[int] = None
    cogs: Optional[int] = None
    rerolls_left: Optional[int] = None
    reroll_cost: Optional[int] = None
    quests: List[Quest] = field(default_factory=list)
    bees: List[Tuple[str, float, float]] = field(default_factory=list)
    upgrades: List[Upgrade] = field(default_factory=list)

    def key(self):
        """What is on offer, without the positions, to tell whether a click changed anything."""
        return (self.state, self.cogs, repr(self.quests), tuple(bee[0] for bee in self.bees),
                tuple((upgrade.name, upgrade.cost) for upgrade in self.upgrades))


def compact(text):
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def parse_number(text):
    digits = re.sub(r"\D", "", str(text or ""))
    return int(digits) if digits else None


def closest(text, names, cutoff=0.8):
    """The name a misread text most likely is, or None."""
    text = compact(text)
    if not text:
        return None
    best, score = None, 0
    for name in names:
        ratio = SequenceMatcher(None, text, compact(name)).ratio()
        if ratio > score:
            best, score = name, ratio
    return best if score >= cutoff else None


def parse_priority(text, names, default):
    """A comma-separated setting as known names, in order. Empty or all unknown uses the default."""
    chosen = []
    for part in re.split(r"[,\n]", str(text or "")):
        name = closest(part, names)
        if name and name not in chosen:
            chosen.append(name)
    return tuple(chosen) or tuple(default)


_FIELD_WORDS = sorted(FIELD_COLORS, key=len, reverse=True)
_MOBS = ("golden cogmower", "mega mechsquito", "mechsquito", "cogmower", "cogturret")
# Quest cards start each objective with a bullet, the round panel only with its verb
_OBJECTIVE_START = re.compile(r"(?:^|\s)[•·*]\s*|(?=\b(?:collect|convert|defeat|destroy|use|craft|make)\b)", re.IGNORECASE)


def parse_objective(text):
    """One objective such as "Collect 20,000 White Pollen.", from a quest card or the tracker."""
    low = " ".join(str(text).lower().split())
    word = compact(low)
    # The biggest number is the amount: a letter can be read as a 1, and progress is never above it
    amount = max((parse_number(number) for number in re.findall(r"\d[\d,.]*", low)), default=0)
    result = Objective("other", amount=amount, complete="complete" in word)
    if "convert" in word or "athive" in word:
        result.kind = "convert"
        return result
    if "honey" in word:
        result.kind = "honey"
        return result
    for mob in _MOBS:
        if compact(mob) in word.replace("coqmower", "cogmower"):
            result.kind, result.target = "defeat", mob
            return result
    if not any(read in word for read in ("pollen", "polien", "poilen", "polten")):
        return result
    result.kind = "pollen"
    for name in _FIELD_WORDS:
        if compact(name) in word:
            result.target = name
            return result
    for text in low.split():
        color = closest(text, ("red", "blue", "white"), 0.75)  # one wrong letter, such as "dlue"
        if color:
            result.target = color
            break
    return result


def parse_objectives(lines):
    """Objectives from text lines in reading order. A wrapped objective continues on the next line."""
    text = " ".join(line.text for line in sorted(lines, key=lambda line: line.y))
    # Every objective but Convert at Hive has an amount, so anything else is a stray read
    parts = [parse_objective(part) for part in _OBJECTIVE_START.split(text) if part.strip()]
    return [part for part in parts if part.amount or part.kind != "other"]


def _parse_quests(lines):
    cards = []
    for right in (False, True):
        card = [line for line in lines if CARD_TOP < line.y < CARD_BOTTOM and (line.x >= QUEST_SPLIT_X) == right]
        body = [line for line in card if "reward" not in line.text.lower()
                and not re.match(r"\s*quest\b", line.text, re.IGNORECASE)]
        reward = next((parse_number(line.text) for line in card if "reward" in line.text.lower()), None)
        # The colon can be read as a third digit
        cards.append(Quest(parse_objectives(body), (reward or 0) % 100))
    return cards


def bee_name(text):
    """The bee a picker line names, or None."""
    words = re.sub(r"[^a-z ]", " ", str(text).lower())
    # Cut at "bee" so a level or mutation after the name cannot hide it
    before, found, _ = words.partition("bee")
    name = before.replace("gifted", " ").split()
    if not name or not (found or len(words.split()) == 1):
        return None
    return closest(name[-1], BEES)


def upgrade_cost(lines):
    """The price in the text at the right of an upgrade's title line, or None."""
    found = re.search(r"(\d+)\s*cogs|cost\W*(\d+)", " ".join(line.text for line in sorted(lines, key=lambda line: line.x)),
                      re.IGNORECASE)
    return int(found.group(1) or found.group(2)) if found else None


def _parse_upgrades(lines):
    cards = []
    for line in sorted(lines, key=lambda line: line.y):
        if "cost" not in line.text.lower() or not CARD_TOP < line.y < CARD_BOTTOM:
            continue
        # Some text readers return the title and the cost as one line, others word by word
        row = sorted((other for other in lines if abs(other.y - line.y) < 14), key=lambda other: other.x)
        title = " ".join(other.text for other in row)
        name = closest(re.split(r"\]|lvl|lv1|\bmax\b|\bcost\b", title, flags=re.IGNORECASE)[0], UPGRADES)
        if name:
            cards.append(Upgrade(name, upgrade_cost(row), QUEST_SPLIT_X - 20, line.y))
    return cards


def parse_screen(lines):
    """What the challenge window shows, from its text."""
    screen = Screen("unknown")
    everything = compact(" ".join(line.text for line in lines))
    for line in lines:
        text = line.text
        found = re.search(r"round\W*(\d+)", text, re.IGNORECASE)
        if found and line.y < 60:
            screen.round = int(found.group(1))
        found = re.match(r"\s*c[o0]gs\W*(\d[\d,]*)", text, re.IGNORECASE)
        if found and line.y > BUTTON_TOP:
            screen.cogs = parse_number(found.group(1))
        if "reroll" in text.lower() and line.y > BUTTON_TOP:
            number = re.search(r"\d+", text)
            if number and "cost" in text.lower():
                screen.reroll_cost = int(number.group())
            elif number:
                screen.rerolls_left = int(number.group())
    inside = [line for line in lines if -5 < line.x < TITLE_WIDTH + 5]
    if "startround" in everything or "purchaseupgrades" in everything:
        screen.state, screen.upgrades = "upgrades", _parse_upgrades(inside)
    elif "questa" in everything or "questb" in everything or "chooseaquest" in everything:
        screen.state, screen.quests = "quests", _parse_quests(inside)
    else:
        bees = [(bee_name(line.text), line.x, line.y) for line in inside if CARD_TOP - 40 < line.y < CARD_BOTTOM]
        screen.bees = [bee for bee in bees if bee[0]]
        if screen.bees:
            screen.state = "bees"
    return screen


def objective_score(objective, hive_color):
    """How well a hive does an objective, 0 to 100."""
    if objective.kind == "convert":
        return 5
    if objective.kind == "other":
        return 20
    if objective.kind == "honey":
        return 50
    if objective.kind == "defeat":
        return 60  # these come to the player in any field
    if objective.target == "any":
        return 100
    color = FIELD_COLORS.get(objective.target)
    if color is None:
        if objective.target == hive_color:
            return 95
        return 65 if "white" in (objective.target, hive_color) else 40
    if color == hive_color:
        return 80
    return 60 if color in ("white", "mixed") else 45


def quest_score(quest, hive_color):
    """A quest is as good as its worst objective, and each extra field costs a walk."""
    if not quest.objectives:
        return 0
    scores = [objective_score(objective, hive_color) for objective in quest.objectives]
    return min(scores) - 5 * (len(scores) - 1)


def needs_convert(quest):
    return any(objective.kind == "convert" for objective in quest.objectives)


def choose_quest(quests, hive_color, rerolls_left):
    """("pick", index), or ("reroll", None) when both quests need Convert at Hive and a reroll is left."""
    if rerolls_left and len(quests) == 2 and all(needs_convert(quest) for quest in quests):
        return "reroll", None
    # The bigger reward decides between equals
    scores = [(quest_score(quest, hive_color), quest.reward) for quest in quests]
    return "pick", scores.index(max(scores))


def choose_bee(bees, priority):
    """The offered bee that is highest in the priority list, or the first one offered."""
    return min(bees, key=lambda bee: priority.index(bee[0]) if bee[0] in priority else len(priority))


def choose_upgrade(upgrades, priority, cogs, keep_cogs=0, tried=(), locked=(), can_lock=True):
    """("buy", upgrade), ("lock", upgrade) or (None, None) once nothing useful is left on this screen."""
    wanted = sorted((upgrade for upgrade in upgrades
                     if upgrade.cost is not None and upgrade.name in priority and upgrade.name not in tried),
                    key=lambda upgrade: priority.index(upgrade.name))
    for upgrade in wanted:
        if upgrade.cost <= cogs - keep_cogs:
            return "buy", upgrade
    # The padlock is a toggle, so a second click would unlock. One lock leaves the other cards free to change.
    if can_lock and wanted and not any(upgrade.name in locked for upgrade in upgrades):
        return "lock", wanted[0]
    return None, None


def field_for(objective, color_fields, hive_color):
    """The field to gather in for an objective."""
    if objective.target in FIELD_COLORS:
        return objective.target
    return color_fields.get(objective.target) or color_fields[hive_color]


def next_objective(objectives, color_fields, hive_color):
    """(objective, field) to work on next, or None when everything is complete. Field objectives go first: their
    pollen counts toward the color and any-pollen ones too."""
    left = [objective for objective in objectives if not objective.complete]
    if not left:
        return None
    order = {"pollen": 1, "honey": 2, "convert": 3, "defeat": 4, "other": 5}

    def rank(objective):
        if objective.target in FIELD_COLORS:
            return 0
        return order[objective.kind] + (0.5 if objective.target == "any" else 0)

    best = min(left, key=rank)
    return best, field_for(best, color_fields, hive_color)


FAILED_WORDS = ("challengefailed", "roundfailed", "youfailed", "outoftime", "timerexpired")
REWARD_WORDS = ("challengerewards", "claimreward", "collectreward", "cogamulet", "challengeended")
RETURN_WORDS = ("returntorobo", "talktorobo", "backtorobo")


# The panel at the right edge during a challenge: a green title, then the round and its time, the objectives and Cogs
PANEL_WIDTH = 215
PANEL_HEIGHT = 190


def seconds_left(lines):
    """The round's time from "TIME:4:57", or None."""
    text = "".join(line.text for line in lines).replace(" ", "")
    found = re.search(r"T[I1l]ME\D{0,2}(\d)\D(\d\d)", text, re.IGNORECASE)
    return int(found.group(1)) * 60 + int(found.group(2)) if found else None


def panel_cogs(lines):
    for line in lines:
        found = re.search(r"c[o0]gs\W*(\d[\d,]*)", line.text, re.IGNORECASE)
        if found:
            return parse_number(found.group(1))
    return None


def parse_round(lines):
    """(status, objectives) from the round panel: active, complete, failed, rewards or unknown."""
    text = compact(" ".join(line.text for line in sorted(lines, key=lambda line: line.y)))
    skip = re.compile(r"\b(r[o0]und|t[i1l]me|c[o0]gs|quit|robo)\b", re.IGNORECASE)
    objectives = parse_objectives([line for line in lines if not skip.search(line.text)])
    if any(word in text for word in FAILED_WORDS):
        return "failed", objectives
    if any(word in text for word in REWARD_WORDS):
        return "rewards", objectives
    if any(word in text for word in RETURN_WORDS) or (objectives and all(item.complete for item in objectives)):
        return "complete", objectives
    return ("active" if objectives else "unknown"), objectives


def find_line(lines, *words):
    """The first line that has every word, ignoring case and spaces."""
    return next((line for line in lines if all(word in compact(line.text) for word in words)), None)


def dialogue_step(lines):
    """What to do with Robo Bear's dialogue: ("start", line), ("no pass", cancel line), ("continue", None) or
    (None, None). Without a pass he only offers an explanation and Cancel."""
    cancel, explain = find_line(lines, "cancel"), find_line(lines, "explain")
    if cancel or explain:
        for line in lines:
            text = compact(line.text)
            if line not in (cancel, explain) and any(word in text for word in ("start", "begin", "play", "userobopass")):
                return "start", line
    if cancel and explain:
        return "no pass", cancel
    if "clicktocontinue" in compact(" ".join(line.text for line in lines)):
        return "continue", None
    return None, None


def is_paid_pass_prompt(text):
    """Whether the dispenser in front of the player takes 50 tickets for a Robo Pass."""
    text = compact(text)
    return "ticket" in text and "robo" in text and str(PASS_TICKETS) in text and "free" not in text


def purchase_refused(text):
    text = compact(text)
    return any(word in text for word in ("notenough", "insufficient", "cantafford", "cannotafford", "capacity", "soldout",
                                         "unavailable"))


@dataclass
class RunRecord:
    """What one challenge did, for the summary."""
    started: float = 0
    rounds: int = 0
    bees: List[str] = field(default_factory=list)
    upgrades: List[str] = field(default_factory=list)
    locked: set = field(default_factory=set)
    cogs: Optional[int] = None
    drives_bought: int = 0
    drives_used: int = 0
    bee_rerolls: int = 0
    result: str = "Stopped"
    failed: bool = False

    def summary(self, now, target):
        minutes, seconds = divmod(int(max(0, now - self.started)), 60)
        rows = [f"Result: {self.result}", f"Rounds: {self.rounds}/{target}", f"Time: {minutes}m {seconds:02d}s"]
        if self.cogs is not None:
            rows.append(f"Cogs at the last check: {self.cogs}")
        if self.bees:
            rows.append("Bees: " + ", ".join(name.title() for name in self.bees))
        if self.upgrades:
            rows.append("Upgrades: " + ", ".join(name.title() for name in self.upgrades))
        if self.drives_bought or self.drives_used:
            rows.append(f"Drives: {self.drives_bought} bought, {self.drives_used} used")
        return "\n".join(rows)
