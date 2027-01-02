import ast
import math
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

import flight_model as fm
from modules import macro_loop
from modules.macro import gather, mobs, mondo, navigation, planters, quests
from modules.macro.game_data import fieldFaceNorthKeys, startLocationDimensions

ROOT = Path(__file__).resolve().parents[1]
PATHS = ROOT / "paths"
FIELD_WALKS = [(start, field) for start, fields in navigation.FIELD_WALKS.items() for field in fields]
PLACE_WALKS = [(start, field) for start, fields in navigation.PLACE_WALKS.items() for field in fields]
GLIDE_ROUTES = [(start, field) for start in navigation.GLIDE_STARTS for field in navigation.GLIDES]

class Track:
    """Stands in for the keyboard and keeps where a route ends, in tiles, with north as up."""

    def __init__(self, x=0.0, y=0.0, turned=0):
        self.x, self.y, self.turned = x, y, turned
        self.tiles = 0.0

    def multiTileWalk(self, keys, tiles):
        right = ("d" in keys) - ("a" in keys)
        up = ("w" in keys) - ("s" in keys)
        size, angle = tiles / math.hypot(right, up), -math.radians(45 * self.turned)
        self.x += size * (right * math.cos(angle) - up * math.sin(angle))
        self.y += size * (right * math.sin(angle) + up * math.cos(angle))
        self.tiles += tiles

    def tileWalk(self, key, tiles):
        self.multiTileWalk([key], tiles)

    def press(self, key):
        if key != "space": # a jump does not move the track
            self.turned += {".": 1, ",": -1}[key]


def follow(route, track):
    exec((PATHS / f"{route}.py").read_text(encoding="utf-8"),
         {"self": SimpleNamespace(keyboard=track), "sleep": lambda seconds: None})
    return track


def landing(field):
    """Where the tested walk from the hive ends. The player faces the hive at the start, so south."""
    return follow(f"ramp_to_field/{field}", Track(turned=4))


# these push against something on the way to line up, so their steps add up to a place past it
LINES_UP = {("mushroom", "sunflower"), ("rose", "sunflower"), ("strawberry", "cactus")}


@pytest.mark.parametrize("start, field", FIELD_WALKS)
def test_each_field_walk_ends_in_its_field_and_matches_its_length(start, field):
    x, z = fm.center(start)
    track = follow(f"field_to_field/{start}/{field}", Track(x / 4, -z / 4))
    assert track.turned % 8 == 0
    assert track.tiles == pytest.approx(navigation.FIELD_WALKS[start][field], abs=0.1)
    if (start, field) not in LINES_UP:
        assert fm.margin(field, track.x * 4, -track.y * 4) >= 10


@pytest.mark.parametrize("start, field", FIELD_WALKS)
def test_each_field_walk_also_works_from_where_the_others_end(start, field):
    for before, middle in FIELD_WALKS:
        if middle != start or {(before, start), (start, field)} & LINES_UP:
            continue
        x, z = fm.center(before)
        track = follow(f"field_to_field/{before}/{start}", Track(x / 4, -z / 4))
        follow(f"field_to_field/{start}/{field}", track)
        assert fm.margin(field, track.x * 4, -track.y * 4) > 0, before


@pytest.mark.parametrize("first", navigation.FIELD_WALKS)
def test_walks_still_land_after_as_many_in_a_row_as_it_takes(first):
    chains = [[first]]
    for _ in range(gather.MAX_WALKS_IN_A_ROW):
        chains = [chain + [field] for chain in chains for field in navigation.FIELD_WALKS.get(chain[-1], ())
                  if (chain[-1], field) not in LINES_UP]
        for chain in chains:
            x, z = fm.center(first)
            track = Track(x / 4, -z / 4)
            for start, field in zip(chain, chain[1:]):
                follow(f"field_to_field/{start}/{field}", track)
            assert fm.margin(chain[-1], track.x * 4, -track.y * 4) > 0, chain


@pytest.mark.parametrize("start, field", PLACE_WALKS)
def test_each_place_walk_ends_in_its_field_and_matches_its_length(start, field):
    (x, z), turned = (fm.GLIDE_START, 0) if start == "mondo" else fm.PLACES[start]
    track = follow(f"place_to_field/{start}/{field}", Track(x / 4, -z / 4, turned + 4))
    assert track.turned % 8 == 0
    assert track.tiles == pytest.approx(navigation.PLACE_WALKS[start][field], abs=0.1)
    if start != "mountain booster":  # lines up against the edge first
        assert fm.margin(field, track.x * 4, -track.y * 4) >= 10


@pytest.mark.parametrize("start", ["mountain top", "mountain booster"])
def test_the_walks_to_the_glides_end_facing_south_in_the_gap(start):
    """Both line up against the boulder and the wall, and end with the same step out through the gap."""
    route, = navigation.GLIDE_STARTS[start]
    track = follow(route, Track(turned=8 if start == "mountain top" else 4))
    assert track.turned % 8 == 4
    last = [line for line in (PATHS / f"{route}.py").read_text(encoding="utf-8").splitlines() if "tileWalk" in line][-1]
    assert last == f'self.keyboard.tileWalk("{"s" if start == "mountain top" else "w"}", 3.5)'


@pytest.mark.parametrize("field", navigation.GLIDES)
@pytest.mark.parametrize("east", [-0.5, 0, 1.5])
@pytest.mark.parametrize("speed, sink", [(70, 24), (68, 25.5), (72, 22.5)])
@pytest.mark.parametrize("turnTime", [0.05, 0.2])
def test_each_glide_lands_in_its_field_facing_north(monkeypatch, field, east, speed, sink, turnTime):
    x, z = fm.GLIDE_START
    flyer = fm.Flyer(monkeypatch, field, (x + east, z), speed, sink, turnTime)
    exec((PATHS / f"place_to_field/mondo/{field}.py").read_text(encoding="utf-8"), {"self": flyer})
    assert fm.margin(field, flyer.x, flyer.z) >= 4 and flyer.height == flyer.ground
    assert flyer.turned % 8 == 4 and not flyer.held and flyer.jumps == 3


@pytest.mark.parametrize("field", sorted({field for _, field in FIELD_WALKS + PLACE_WALKS + GLIDE_ROUTES}))
def test_the_player_faces_the_same_way_as_after_the_walk_from_the_hive(field):
    owner = navigation.NavigationMixin()
    owner.keyboard = Track()
    owner.faceDirection(field, "from north")
    if (PATHS / "ramp_to_field" / f"{field}.py").is_file():
        assert owner.keyboard.turned % 8 == landing(field).turned % 8
    owner.faceDirection(field, "north")
    assert owner.keyboard.turned % 8 == 0
    assert field in fieldFaceNorthKeys and field in startLocationDimensions


@pytest.mark.parametrize("location, field, speed, routes", [
    ("center pine tree", "rose", 28, ["field_to_field/pine tree/rose"]),
    ("center pine tree", "pine tree", 28, []),
    ("center pine tree", "clover", 28, None),
    ("center pine tree", "bamboo", 28, None),  # no two-walk chains
    ("center rose", "pumpkin", 31, None),
    ("center bamboo", "strawberry", 27, None),  # 105 tiles take just over 15s at movespeed 27
    ("center bamboo", "strawberry", 29, ["field_to_field/bamboo/strawberry"]),
    ("center mountain top", "spider", 28, ["field_to_field/mountain top/glide start", "place_to_field/mondo/spider"]),
    ("center mountain top", "pine tree", 28, None),
    ("center mountain top", "mountain top", 28, []),
    ("center mountain top", "stump", 28, None),
    ("place mondo", "clover", 28, ["place_to_field/mondo/clover"]),
    ("place mondo", "pineapple", 28, None),
    ("place mondo", "mountain top", 28, ["place_to_field/mondo/mountain top"]),
    ("place mondo", "stump", 28, None),
    ("place mountain booster", "spider", 28, ["place_to_field/mountain booster/glide start", "place_to_field/mondo/spider"]),
    ("place mountain booster", "mountain top", 28, ["place_to_field/mountain booster/mountain top"]),
    ("place blueberry dispenser", "blue flower", 28, ["place_to_field/blueberry dispenser/blue flower"]),
    ("place blueberry dispenser", "blue flower", 8, ["to_cannon/blueberry dispenser", "cannon_to_field/blue flower"]),
    ("place blueberry dispenser", "rose", 28, ["to_cannon/blueberry dispenser", "cannon_to_field/rose"]),
    ("place blueberry dispenser", "mushroom", 28, None),  # walked to from the hive, not flown to
    ("place mother bear", "sunflower", 28, ["place_to_field/mother bear/sunflower"]),
    ("place black bear", "dandelion", 28, ["place_to_field/black bear/dandelion"]),
    ("place panda bear", "blue flower", 28, ["place_to_field/panda bear/blue flower"]),
    ("place red booster", "strawberry", 28, None),
    ("pine tree", "rose", 28, None),
    ("spawn", "rose", 28, None),
])
def test_only_known_and_fast_enough_routes_are_used(location, field, speed, routes):
    owner = navigation.NavigationMixin()
    owner.setdat = {"movespeed": speed}
    owner.location = location
    assert owner.fieldWalk(field) == routes
    if routes:
        owner.failedFieldWalks = {(owner.awayForWalk(), field)}
        assert owner.fieldWalk(field) is None


@pytest.mark.parametrize("found, events", [
    (True, ["to_cannon/blueberry dispenser", "cannon_to_field/rose", "sprinkler"]),
    (False, ["to_cannon/blueberry dispenser", "reset", "cannon", "fly", "sprinkler"]),
])
def test_a_missed_portal_prompt_resets_and_takes_the_usual_way(monkeypatch, found, events):
    owner = player(monkeypatch, "place blueberry dispenser")
    owner.runPath = lambda name: owner.events.append(name) or (found if name.startswith("to_cannon/") else None)
    start_gather(owner, "rose", [True])
    assert owner.events == events
    assert owner.keyboard.turned == 0  # the cannon lands facing the default way


def gather_body():
    tree = ast.parse(Path(gather.__file__).read_text(encoding="utf-8"))
    return next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "gather").body


def run(statements, namespace):
    exec("def run():\n" + "\n".join(textwrap.indent(ast.unparse(node), "    ") for node in statements), namespace)
    namespace["run"]()


def player(monkeypatch, location, **settings):
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    monkeypatch.setattr(navigation, "is_stopped", lambda: False)
    monkeypatch.setattr(gather, "time", SimpleNamespace(sleep=lambda seconds: None, time=lambda: 1000.0))
    class Owner(gather.GatherMixin, navigation.NavigationMixin):
        pass
    owner = Owner()
    owner.events = events = []
    owner.location, owner.setdat = location, {"movespeed": 28, **settings}
    owner.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    owner.keyboard = Track()
    owner.lastConvertTime = 0
    owner.isBalloonEveryDue = lambda: False
    owner.set_task_status = owner.clear_task_status = lambda *args, **kwargs: None
    owner.runPath = events.append
    owner.waitForBees = lambda: None
    owner.blueTextImageSearch = lambda name: False
    owner.isMakeHoneyPrompt = lambda: False
    def reset(**kwargs):
        events.append("reset")
        owner.location = "spawn"
        return True
    owner.reset = reset
    return owner


def end_gather(owner, nextField, turn="left", start=(3.0, -2.0), backpack=(40, 40), **changes):
    """Everything gather() does once its loop ended in Pine Tree with room left in the backpack."""
    body = gather_body()
    first = next(i for i, node in enumerate(body) if isinstance(node, ast.FunctionDef) and node.name == "walkToHive")
    owner.gatherStartTiles = start
    owner.serverGeneration = owner.conversions = 0
    readings = iter(backpack)
    owner.getBackpack = lambda: next(readings, 40)
    run(body[first:], {**vars(gather), "self": owner, "field": "pine tree", "normalized_field": "pine tree", "returnType": "reset",
                       "fieldSetting": {"turn": turn, "turn_times": 2}, "pattern": "e_lol", "aiPatternLabels": {"fuzzy_ai_gather"},
                       "patternYawTurn": 1, "honeyWreathPending": False, "endedForBalloon": False, "endedForFullBag": False,
                       "isHiveHubField": False, "isSproutGather": False, "readyQuestMobs": [], "nextField": nextField, "pausedAtArrival": gather.paused_seconds(), **changes})


def test_a_gather_with_room_left_ends_at_the_center_for_the_walk(monkeypatch):
    owner = player(monkeypatch, "pine tree", walk_between_fields=True)
    owner.keyboard = Track(3.0, -2.0, turned=-1)  # turned left twice by the field, right once by the pattern
    end_gather(owner, lambda: "rose")
    assert owner.location == "center pine tree" and owner.events == []
    assert (round(owner.keyboard.x, 6), round(owner.keyboard.y, 6), owner.keyboard.turned) == (0, 0, 0)


USUAL = {"tcfbkey": "w", "afcfbkey": "s", "tclrkey": "a", "afclrkey": "d"}
INVERTED = {"tcfbkey": "s", "afcfbkey": "w", "tclrkey": "a", "afclrkey": "d"}


@pytest.mark.parametrize("asked, settings, following, changes", [
    (False, {"walk_between_fields": False}, "rose", {}),
    (False, {"convert_balloon": "Every Gather"}, "rose", {}),
    (False, {}, "rose", {"backpack": (80, 80)}),
    (False, {}, "rose", {"backpack": (0, 80)}),  # the higher of the two reads counts
    (False, {"convert_max_backpack": 35}, "rose", {"backpack": (40, 40)}),
    (False, {"convert_max_backpack": 80, "convert_max_minutes": 10}, "rose", {"backpack": (40, 40)}),
    (False, {}, "rose", {"start": None}),
    (False, {}, "rose", {"endedForFullBag": True}),
    (False, {}, "rose", {"readyQuestMobs": [("ladybug", "strawberry")]}),
    (True, {}, None, {}),
    (True, {}, "clover", {}),
    # inverted controls leave the way back to the start unknown
    (True, {}, "rose", {"pattern": "fuzzy_ai_gather", "gatherNameSpace": INVERTED}),
    (True, {}, "rose", {"pattern": "fuzzy_ai_gather", "gatherNameSpace": USUAL, "ended": (30.0, 0.0)}),
    (True, {}, "rose", {"died": True}),
    (True, {}, "rose", {"atHive": True}),  # died, and the message is gone again
    (True, {}, "rose", {"pausedAtArrival": -5}),  # paused during the gather or the quest read
    (False, {}, "rose", {"walksInARow": 3}),
])
def test_it_goes_home_when_it_should_not_or_can_not_walk_on(monkeypatch, asked, settings, following, changes):
    owner = player(monkeypatch, "pine tree", **{"walk_between_fields": True, "convert_balloon": "Never", **settings})
    owner._fuzzy_ai_gather_state = {"sprinkler_session": 1, "gather_end_offset": changes.get("ended", (0.0, 0.0))}
    owner.blueTextImageSearch = lambda name: changes.get("died", False)
    owner.isMakeHoneyPrompt = lambda: changes.get("atHive", False)
    owner.walksInARow = changes.get("walksInARow", 0)
    owner.killReadyQuestMobs = lambda mobs: owner.events.append("fight")
    questions = []
    end_gather(owner, lambda: questions.append(True) or following, **changes)
    assert owner.events[0] == "reset" and owner.location == "spawn"
    assert bool(questions) == asked


def test_a_nearly_empty_backpack_walks_on(monkeypatch):
    owner = player(monkeypatch, "pine tree", walk_between_fields=True, convert_balloon="Never")
    end_gather(owner, lambda: "rose", backpack=(0, 0))  # under about 5% reads as 0
    assert owner.location == "center pine tree"


def test_it_stays_when_conversion_rules_are_not_due(monkeypatch):
    owner = player(monkeypatch, "pine tree", walk_between_fields=True, convert_max_backpack=80, convert_max_minutes=10)
    owner.lastConvertTime = 950.0  # 50 seconds ago (< 10 mins)
    end_gather(owner, lambda: "rose", backpack=(40, 40))
    assert owner.location == "center pine tree" and owner.events == []


def start_gather(owner, field, lands):
    """gather()'s trip to a field. lands says for each try whether the sprinkler was placed in the field."""
    body = gather_body()
    first = next(i for i, node in enumerate(body) if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "fieldWalk")
    last = next(i for i, node in enumerate(body) if isinstance(node, ast.If) and ast.unparse(node.test) == "skipTravel")
    tries = iter(lands)
    owner.placeSprinkler = lambda *args: owner.events.append("sprinkler") or next(tries)
    owner.travelToField = lambda *args, **kwargs: owner.events.append("cannon") or True
    owner.goToField = lambda *args, **kwargs: owner.events.append("fly") or True
    owner.sleepMSMove = lambda *args: None
    run(body[first:last + 1], {**vars(gather), "self": owner, "field": field, "normalized_field": field, "skipTravel": False,
                               "isHiveHubField": False, "isSproutGather": False, "fieldSetting": {"start_location": "center", "distance": 1}})


def test_the_next_gather_walks_from_the_last_field(monkeypatch):
    owner = player(monkeypatch, "center pine tree")
    start_gather(owner, "rose", [True])
    assert owner.events == ["field_to_field/pine tree/rose", "sprinkler"]
    assert owner.location == "rose" and owner.keyboard.turned == -2
    assert not owner.failedFieldWalks


def test_a_repeated_gather_in_the_same_field_faces_the_landing_direction(monkeypatch):
    owner = player(monkeypatch, "center rose")
    start_gather(owner, "rose", [True])
    assert owner.events == ["sprinkler"]
    # Rose's north-facing keys are [".", "."], so "from north" turns back to default landing facing (-2)
    assert owner.location == "rose" and owner.keyboard.turned == -2


def test_a_walk_that_misses_resets_and_is_not_tried_again(monkeypatch):
    owner = player(monkeypatch, "center pine tree")
    start_gather(owner, "rose", [False, True])
    assert owner.events == ["field_to_field/pine tree/rose", "sprinkler", "reset", "cannon", "fly", "sprinkler"]
    owner.location = "center pine tree"
    assert owner.fieldWalk("rose") is None and owner.fieldWalk("cactus")


@pytest.mark.parametrize("sign", ["blueTextImageSearch", "isMakeHoneyPrompt"])
def test_a_walk_the_player_died_on_is_tried_again_next_time(monkeypatch, sign):
    owner = player(monkeypatch, "center pine tree")
    owner.runPath = lambda name: owner.events.append(name) or setattr(owner, sign, lambda *image: True)
    start_gather(owner, "rose", [False, True])
    assert "reset" in owner.events and not owner.failedFieldWalks


def test_walks_in_a_row_are_counted_from_the_last_trip_from_the_hive(monkeypatch):
    owner = player(monkeypatch, "center pine tree")
    for field, walks in (("rose", 1), ("sunflower", 2)):
        start_gather(owner, field, [True])
        assert owner.walksInARow == walks
        owner.location = f"center {field}"
    owner.location = "spawn"
    start_gather(owner, "rose", [True])
    assert owner.walksInARow == 0


@pytest.mark.parametrize("paused, died", [(5, False), (0, True)])
def test_a_player_who_died_or_was_paused_after_staying_starts_from_the_hive(monkeypatch, paused, died):
    owner = player(monkeypatch, "pine tree")
    monkeypatch.setattr(navigation, "paused_seconds", lambda: 3)
    owner.stayAt("center pine tree")
    monkeypatch.setattr(navigation, "paused_seconds", lambda: 3 + paused)
    owner.blueTextImageSearch = lambda name: died
    start_gather(owner, "rose", [True])
    assert owner.events == ["reset", "cannon", "fly", "sprinkler"] and not owner.failedFieldWalks


def test_a_field_without_a_route_starts_from_the_hive_again(monkeypatch):
    owner = player(monkeypatch, "center pine tree")
    start_gather(owner, "clover", [True])
    assert owner.events == ["reset", "cannon", "fly", "sprinkler"]


def quest_gathers(monkeypatch, *, finishes=False, before_gather=False, again=False):
    """Run the real quest gathering for a Pine Tree and a Rose row, asking for the next field after each gather."""
    tree = ast.parse(Path(macro_loop.__file__).read_text(encoding="utf-8"))
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "runQuestGathers")
    rows = [{"id": ("bucko bee", index), "giver": "bucko bee", "row": index, "field": field, "action": f"gather_{field}", "status": "incomplete"}
            for index, field in enumerate(("pine tree", "rose"))]
    events = []
    def choose(objectives, settings, fields, current=None):
        return {"objective": objectives[0], "field": objectives[0]["field"], "settings": {"shape": "e_lol"},
                "objectives": objectives[:1]} if objectives else None
    def do_gather(*args):
        following = args[6]()
        events.append((args[0], following))
        if again:  # a Reset on the way home gathers once more, and that one ends without asking
            macro.gatherCalledAt = len(events) + 1
    def read(giver, **kwargs):
        events.append("read")
        if finishes:
            for row in rows:
                row["status"] = "complete"
        return []
    macro = SimpleNamespace(setdat={"quest_progress_watch": True}, fieldSettings={}, questFieldSettings=dict, questObservations={"bucko bee": rows},
                            deferredQuestObjectives=set(), questGatherOutcome=None, questMenuOpen=False, gatherCalledAt=0, gather=do_gather, findQuest=read,
                            captureQuestScreenshots=lambda keepOpen=False: [], logger=SimpleNamespace(webhook=lambda *args, **kwargs: None))
    def done():
        return ["bucko bee"] if all(row["status"] == "complete" for row in rows) else []
    namespace = {"macro": macro, "run": SimpleNamespace(value=2), "passEnded": lambda: False, "choose_quest_gather": choose, "allowed_fields": lambda row, *args: [row["field"]],
                 "gatherObjectives": lambda: [row for row in rows if row["status"] != "complete"], "questGathersSkipped": lambda: False,
                 "questGivers": lambda: ["bucko bee"], "canVisitQuestGiver": lambda giver: False, "completedQuestGivers": done,
                 "questCache": {}, "freshQuestReads": set(), "runBeforeGather": lambda: None, "handleQuest": None,
                 "switchOnQuestTasks": lambda giver, tasks: None, "rememberQuestTasks": lambda giver, tasks: None, "get_task_list_order": lambda settings: ["blender"],
                 "tripBeforeNextGather": lambda: before_gather, "time": SimpleNamespace(time=lambda: len(events)),
                 "runTask": lambda func, args=(), **kwargs: ([], []) if func is None else func(*args)}
    source = "def outer():\n    questScanScreens = questScanOcrCache = taskCompleted = None\n"
    exec(source + textwrap.indent(ast.unparse(function), "    ") + "\n    return runQuestGathers()\n", namespace)
    assert namespace["outer"]() == (["pine tree"] if finishes else ["pine tree", "rose"])
    return events


def test_quests_name_the_next_field_after_reading_their_progress_once(monkeypatch):
    assert quest_gathers(monkeypatch) == ["read", ("pine tree", "rose"), "read", ("rose", None)]


def test_a_finished_quest_is_handed_in_from_the_hive(monkeypatch):
    assert quest_gathers(monkeypatch, finishes=True) == ["read", ("pine tree", None)]


def test_a_gather_repeated_after_a_reset_is_followed_by_another_read(monkeypatch):
    assert quest_gathers(monkeypatch, again=True) == ["read", ("pine tree", "rose"), "read", "read", ("rose", None), "read"]


def test_a_task_that_runs_before_each_gather_starts_from_the_hive(monkeypatch):
    assert quest_gathers(monkeypatch, before_gather=True) == [("pine tree", None), "read", ("rose", None), "read"]


def test_each_entry_of_a_gather_task_is_told_the_entries_still_to_run():
    tree = ast.parse(Path(macro_loop.__file__).read_text(encoding="utf-8"))
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "gatherEntriesInTurn")
    entries = [(0, "rose", "first"), (1, "rose", "second")]
    asked, named, over = [], [], []
    def next_field(taskIds, key, rest, number, finished):
        named.append((taskIds, key, [settings for _, settings in rest], number))
        return "following"
    namespace = {"macro": SimpleNamespace(setdat={}, fieldSettings={}, gather="gather"), "run": SimpleNamespace(value=2),
                 "passEnded": lambda: bool(over), "get_task_list_order": lambda settings: ["gather_rose"], "gatheredEntries": [],
                 "waiting_entries": lambda settings, gathered: {0, 1} - {number for number, _ in gathered},
                 "numbered_gather_entries": lambda *args, **kwargs: entries, "entry_identity": lambda settings, number: number,
                 "is_field_alt": lambda settings: False, "executedTasks": set(), "nextListField": next_field,
                 "runTask": None}
    exec(ast.unparse(function), namespace)
    listed = (lambda: ["gather_rose", "gather_cactus"], "gather_rose")
    namespace["runTask"] = lambda func, args, **kwargs: asked.append(args[6]())
    assert namespace["gatherEntriesInTurn"]("rose", "gather_rose", listed)
    assert asked == ["following", "following"]
    assert named == [(["gather_rose", "gather_cactus"], "gather_rose", ["first", "second"], 0),
                     (["gather_rose", "gather_cactus"], "gather_rose", ["second"], 0)]

    # nothing is named without a gather list, for a task no longer in it, or once the mode or profile changed
    for listed, ended in ((None, False), ((lambda: [], "gather_rose"), False), ((lambda: ["gather_rose"], "gather_rose"), True)):
        namespace["gatheredEntries"].clear()
        asked.clear()
        over.clear()
        def end(func, args, **kwargs):
            if ended:
                over.append(True)
            asked.append(args[6]())
        namespace["runTask"] = end
        namespace["gatherEntriesInTurn"]("rose", "gather_rose", listed)
        assert asked and not any(asked)


@pytest.mark.parametrize("change, expected", [
    ({}, "rose"),
    ({"held": {"gather_rose"}}, "spider"),
    ({"quests": {"rose"}}, "spider"),
    ({"due": True}, None),
    ({"due": True, "mode": "field"}, "rose"),
    ({"trip": True}, None),
    ({"trip": True, "mode": "field"}, None),
    ({"firefly": "clover"}, None),
    ({"finished": {"gather_rose"}}, "spider"),
    ({"between": "ant_challenge"}, None),
    ({"between": "badge_clover"}, None),
    ({"between": "collect_sticker_sprout", "sticker_sprout": True}, None),
    ({"between": "collect_sticker_sprout", "sticker_sprout": False}, "rose"),
    ({"between": "quest_black_bear", "can_visit": True}, None),
    ({"between": "ant_challenge", "held": {"ant_challenge"}}, "rose"),
    ({"between": "planters", "planter_place": True}, None),
    ({"between": "planters", "planter_place": False}, "rose"),
])
def test_the_gather_list_names_its_next_field(change, expected):
    tree = ast.parse(Path(macro_loop.__file__).read_text(encoding="utf-8"))
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "nextListField")
    setdat = {"macro_mode": change.get("mode", "normal"), "fields": ["pine tree", "clover", "rose", "spider"], "fields_enabled": [True, False, True, True]}
    if change.get("between"):
        setdat.update({change["between"]: True, "badge_clover": True})
    namespace = {
        **vars(macro_loop),
        "macro": SimpleNamespace(
            setdat=setdat, fieldSettings={},
            fireflyField=lambda field: change.get("firefly"),
            stickerSproutReady=lambda: change.get("sticker_sprout", False),
        ),
        "is_field_alt": lambda settings: False,
        "cooldownTaskReady": lambda: change.get("due", False),
        "ruleBlocked": lambda task: task in change.get("held", ()),
        "leftToQuests": lambda field: field in change.get("quests", ()),
        "tripBeforeNextGather": lambda: change.get("trip", False),
        "taskIsOn": lambda task, *args: bool(setdat.get(task)),
        "questGiverSkipped": lambda giver: False,
        "quest_giver_order": lambda settings: ["black bear"],
        "canVisitQuestGiver": lambda giver: change.get("can_visit", False),
        "planterPlacementReady": lambda: change.get("planter_place", False),
    }
    exec(ast.unparse(function), namespace)
    order = ["gather_pine_tree", change.get("between", "collect_wreath"), "gather_clover", "gather_rose", "gather_spider"]
    named, finished = namespace["nextListField"], change.get("finished", ())
    assert named(order, order[0], [("pine tree", {})], 0, finished) == expected
    assert named(order, order[-1], [("spider", {})], 0, finished) is None
    assert named(order, order[0], [("pine tree", {}), ("pine tree", {})], 0, finished) == (None if change.get("trip") else "pine tree")


@pytest.mark.parametrize("due", [None, "viciousAttackAnnounced", "stingerHuntDue", "stumpTapDue", "hasScheduledRejoinArrived", "mondo", "dice", "task"])
def test_a_trip_that_follows_the_gather_is_noticed(due):
    tree = ast.parse(Path(macro_loop.__file__).read_text(encoding="utf-8"))
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "tripBeforeNextGather")
    macro = SimpleNamespace(setdat={"mondo_buff": True, "Auto_Field_Boost": True}, mondoHopped=False, questTaskWatchers={}, AFBLIMIT=False,
                            hasMondoRespawned=lambda: due == "mondo", AFBDiceReady=lambda: due == "dice", AFBGlitterReady=lambda: False,
                            **{name: (lambda name=name: due == name) for name in ("stingerHuntDue", "stumpTapDue", "hasScheduledRejoinArrived")})
    namespace = {"macro": macro, "modeRuns": lambda task: True, "beforeGatherDue": lambda: due == "task",
                 "viciousAttackAnnounced": lambda: due == "viciousAttackAnnounced"}
    exec(ast.unparse(function), namespace)
    assert namespace["tripBeforeNextGather"]() is (due is not None)


def test_a_stop_during_a_glide_lets_go_of_the_key(monkeypatch):
    flyer = fm.Flyer(monkeypatch, "sunflower")
    monkeypatch.setattr(navigation, "is_stopped", lambda: flyer.now > 2.0)
    flyer.glide(("s", 33), ("sw", 303))
    assert not flyer.held and flyer.jumps == 2


def test_a_gather_still_runs_when_the_reset_from_a_place_converts_nothing(monkeypatch):
    owner = player(monkeypatch, "place mondo")
    converted = []
    owner.reset = lambda convert: converted.append(convert)
    start_gather(owner, "stump", [True])
    assert owner.events == ["cannon", "fly", "sprinkler"] and converted == [True]


def test_a_glide_that_was_paused_is_tried_again_next_time(monkeypatch):
    owner = player(monkeypatch, "place mondo")
    paused = iter(range(10))
    monkeypatch.setattr(gather, "paused_seconds", lambda: next(paused))
    start_gather(owner, "spider", [False, True])
    assert "reset" in owner.events and not owner.failedFieldWalks


@pytest.mark.parametrize("location, field, lands, events", [
    ("place mondo", "spider", [True], ["place_to_field/mondo/spider", "sprinkler"]),
    ("place mondo", "clover", [True], ["place_to_field/mondo/clover", "sprinkler"]),
    ("place mondo", "mountain top", [True], ["place_to_field/mondo/mountain top", "sprinkler"]),
    ("center mountain top", "spider", [True], ["field_to_field/mountain top/glide start", "place_to_field/mondo/spider", "sprinkler"]),
    ("place mountain booster", "spider", [True], ["place_to_field/mountain booster/glide start", "place_to_field/mondo/spider", "sprinkler"]),
    ("place mondo", "spider", [False, True], ["place_to_field/mondo/spider", "sprinkler", "reset", "cannon", "fly", "sprinkler"]),
    ("place mondo", "stump", [True], ["reset", "cannon", "fly", "sprinkler"]),
])
def test_a_gather_after_mountain_places_glides_or_walks_when_it_can(monkeypatch, location, field, lands, events):
    owner = player(monkeypatch, location)
    start_gather(owner, field, lands)
    assert owner.events == events
    expected_failed = {(location.split(" ", 1)[1], field)} if not lands[0] else frozenset()
    assert owner.failedFieldWalks == expected_failed


@pytest.mark.parametrize("giver, walk_on, can_walk, stays", [
    ("mother bear", True, True, True),
    ("mother bear", True, "paused", False),  # paused during the talk
    ("black bear", True, True, True),
    ("panda bear", True, True, True),
    ("mother bear", False, True, False),
    ("mother bear", True, False, False),
    ("polar bear", True, True, False),
])
def test_quest_givers_with_routes_stay_after_talking_when_walk_on_is_allowed(monkeypatch, giver, walk_on, can_walk, stays):
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "time", SimpleNamespace(time=lambda: 1000.0))
    events, seconds = [], iter(range(9))
    monkeypatch.setattr(quests, "paused_seconds", lambda: next(seconds) if can_walk == "paused" else 0)
    class Host(quests.QuestMixin, navigation.NavigationMixin):
        location = "quest"
        setdat = {"walk_between_fields": walk_on}
        questCards = {}
        questSetAside = {}
        keyboard = SimpleNamespace(press=lambda *args: None)
        goToQuestGiver = lambda self, g, reason: True
        handInDeclined = lambda self, g: False
        clickdialog = lambda self: True
        onlyBeesmasQuests = lambda self, g: False
        beesmasOn = lambda self: False
        getTiming = lambda self, key: 0
        findQuest = lambda self, g, **kwargs: ["gather_sunflower"]
        canWalkOn = lambda self: can_walk
        reset = lambda self, **kwargs: events.append("reset")
    host = Host()
    assert host._visitQuestGiver(giver, False) == ["gather_sunflower"]
    if stays:
        assert host.location == f"place {giver}" and events == []
    else:
        assert events == ["reset"]


@pytest.mark.parametrize("settings, backpack, due, allowed", [
    ({"walk_between_fields": True}, (0, 40), False, True),
    ({}, (0, 40), False, False),
    ({"walk_between_fields": True}, (0, 80), False, False),
    ({"walk_between_fields": True}, (0, 40), True, False),
    ({"walk_between_fields": True, "convert_balloon": "Every Gather"}, (0, 40), False, False),
    ({"walk_between_fields": True, "convert_max_backpack": 35}, (0, 40), False, False),
    ({"walk_between_fields": True, "convert_max_backpack": "bad"}, (0, 40), False, True),
])
def test_when_the_player_may_stay_where_a_task_ended(monkeypatch, settings, backpack, due, allowed):
    owner = player(monkeypatch, "place mondo", **settings)
    readings = iter(backpack)
    owner.getBackpack, owner.isBalloonEveryDue = lambda: next(readings), lambda: due
    assert owner.canWalkOn() is allowed


THROUGH_THE_GAP = [("w", 15), ("s", 1), ("d", 8), ("w", 3.5)]


@pytest.mark.parametrize("paused", [False, True])
@pytest.mark.parametrize("died", [False, True])
@pytest.mark.parametrize("left, sprinkler, fought, walks", [
    (0, (10, 20), True, [("a", 6), *THROUGH_THE_GAP]),
    (16.1, (10, 20), True, [("d", 10.1), *THROUGH_THE_GAP]),
    (None, (10, 20), True, None),
    (0, None, True, None),
    (None, None, False, [("a", 6), *THROUGH_THE_GAP]),
])
def test_the_glides_start_from_the_same_spot(monkeypatch, left, sprinkler, fought, walks, died, paused):
    seconds = iter(range(9))
    monkeypatch.setattr(mondo, "paused_seconds", lambda: next(seconds) if paused else 0)
    monkeypatch.setattr(mondo, "is_stopped", lambda: False)
    class Host(mondo.MondoMixin, navigation.NavigationMixin):
        location = "spawn"
        mondoSprinklerLeft = left
        mondoSprinkler = lambda self: sprinkler
        mondoGoTo = lambda self, x, y: went.append((x, y))
        blueTextImageSearch = lambda self, name: died
    walked, went, host = [], [], Host()
    host.keyboard = SimpleNamespace(tileWalk=lambda key, tiles: walked.append((key, round(tiles, 3))))
    stays = walks is not None and not died and not paused
    assert host.waitWhereGlidesStart(fought) is stays
    assert walked == (walks or []) and host.location == ("place mondo" if stays else "spawn")
    assert went == ([sprinkler] if fought and walks else [])


@pytest.mark.parametrize("may_stay, settings, result, stays", [
    (True, {"mondo_buff_loot": False, "paused": True}, None, False),
    (True, {}, "defeated", True),
    (False, {}, "defeated", False),
    (True, {}, "lost", False),
    (True, {"mondo_buff_damage": True}, "time", True),
    (True, {"mondo_buff_damage": True}, "died", False),
    (True, {"mondo_buff_damage": True}, "lost", False),
    (True, {"mondo_buff_loot": False}, None, True),
    (True, {"mondo_buff_loot": False, "mondo_collect_token": True}, None, False),
    (True, {"mondo_buff_loot": False}, "died", False),
    (True, {"mondo_buff_loot": False, "walk_between_fields": False}, None, False),
    (True, {"no_room": True}, "defeated", False),
])
def test_mondo_ends_on_mountain_top_only_when_its_place_is_known(monkeypatch, may_stay, settings, result, stays):
    nothing = lambda *args, **kwargs: None
    clock = iter(range(0, 100000, 20))
    seconds = iter(range(10))
    monkeypatch.setattr(mobs, "paused_seconds", lambda: next(seconds) if settings.get("paused") else 0)
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs, "sleep", nothing)
    monkeypatch.setattr(mobs, "time", SimpleNamespace(sleep=nothing, time=lambda: 0, perf_counter=lambda: next(clock)))
    events = []
    class Host(mobs.MobMixin):
        location, atMondo, died, mondoSeen, mondoHopped = "mountain top", False, False, True, False
        setdat = {"mondo_buff_damage": False, "mondo_buff_loot": True, "mondo_collect_token": False, "mondo_buff_wait": 1, "mondo_loot_times": 1, "walk_between_fields": True, **settings}
        keyboard = SimpleNamespace(press=nothing, walk=nothing)
        logger = SimpleNamespace(webhook=nothing)
        hourlyReport = SimpleNamespace(addHourlyStat=nothing)
        set_task_status = clear_task_status = saveTiming = enableShiftLock = disableShiftLock = releaseShiftLock = nothing
        travelViaCannon = lambda self, *args: True
        isMondoPrepWindow = isMondoHopOn = lambda self: False
        mondoFight = lambda self, *args: result
        blueTextImageSearch = lambda self, name: result == "died"
        canWalkOn = lambda self: not settings.get("no_room")
        waitWhereGlidesStart = lambda self, fought: events.append(("stay", fought)) or True
        reset = lambda self, **kwargs: events.append("reset")
    assert Host().collectMondoBuff(mayStay=may_stay) is True
    assert events == [("stay", "mondo_buff_loot" not in settings) if stays else "reset"]


@pytest.mark.parametrize("placed, left", [([True], 0), ([False, True], 2.3 * 7), ([False, False], None), ([None], None)])
def test_mondo_remembers_where_its_sprinkler_is(monkeypatch, placed, left):
    monkeypatch.setattr(mondo, "is_stopped", lambda: False)
    moves = []
    monkeypatch.setattr(mondo, "mouse", SimpleNamespace(moveTo=lambda *args: moves.append(args), mouseDown=lambda: None, mouseUp=lambda: None))
    class Host(mondo.MondoMixin):
        setdat, _shiftLockSent = {"walk_between_fields": True}, False
        robloxWindow = SimpleNamespace(mx=0, my=0)
        keyboard = SimpleNamespace(walk=lambda *args: None)
        placeSprinkler = lambda self: next(results)
        checkPauseAndWait = lambda self: True
    for shiftLock in (False, True):
        results, host, moves[:] = iter(placed), Host(), []
        host._shiftLockSent = shiftLock
        host.mondoFight()
        assert host.mondoSprinklerLeft == left
        assert bool(moves) is not shiftLock  # it would turn the camera, and the glides need it to face south


def test_no_glide_after_a_pause_in_the_mondo_fight(monkeypatch):
    monkeypatch.setattr(mondo, "is_stopped", lambda: False)
    paused, moves = iter([0, 5, 5, 5]), []
    monkeypatch.setattr(mondo, "paused_seconds", lambda: next(paused))
    monkeypatch.setattr(mondo, "mouse", SimpleNamespace(moveTo=lambda *args: moves.append("move"), mouseDown=lambda *args: moves.append("down"), mouseUp=lambda: None))
    class Host(mondo.MondoMixin):
        setdat, _shiftLockSent = {"walk_between_fields": True}, True
        robloxWindow = SimpleNamespace(mx=0, my=0)
        placeSprinkler = lambda self: True
        checkPauseAndWait = lambda self: False
        blueTextScreen = lambda self: None
        blueTextImageSearch = lambda self, name, screen=None: name == "died"
    host = Host()
    assert host.mondoFight() == "died" and host.mondoSprinklerLeft is None
    assert moves == ["down", "move", "down"]  # the pointer can be anywhere after a pause


def test_every_walk_and_glide_file_on_disk_matches_navigation_tables():
    disk_field = {
        (path.parent.name, path.stem)
        for path in (PATHS / "field_to_field").glob("*/*.py")
        if path.stem != "glide start"
    }
    disk_place = {
        (path.parent.name, path.stem)
        for path in (PATHS / "place_to_field").glob("*/*.py")
        if path.stem != "glide start" and not (path.parent.name == "mondo" and path.stem in navigation.GLIDES)
    }
    disk_glides = {
        path.stem
        for path in (PATHS / "place_to_field" / "mondo").glob("*.py")
        if path.stem in navigation.GLIDES
    }
    assert disk_field == set(FIELD_WALKS)
    assert disk_place == set(PLACE_WALKS)
    assert disk_glides == set(navigation.GLIDES)


def test_stop_after_closing_glider_does_not_turn_camera(monkeypatch):
    owner = navigation.NavigationMixin()
    turns = []
    stopped = [False]
    monkeypatch.setattr(navigation, "is_stopped", lambda: stopped[0])
    monkeypatch.setattr(navigation, "sleep", lambda seconds: stopped.__setitem__(0, True) if seconds == 1.5 else None)
    owner.keyboard = SimpleNamespace(
        keyDown=lambda *args: None,
        keyUp=lambda *args: None,
        slowPress=lambda key: None,
        press=lambda key: turns.append(key),
    )
    owner.glide(("s", 10))
    assert turns == []


class Walled(Track):
    """Keeps to one field, as the planter walks push into its corner."""

    def __init__(self, field):
        west, east, north, south, _ = fm.FIELDS[field]
        self.edges = west, east + (20 if field == "blue flower" else 0), north, south  # its wall is past the edge
        x, z = fm.center(field)
        super().__init__(x / 4, -z / 4)

    def multiTileWalk(self, keys, tiles):
        super().multiTileWalk(keys, tiles)
        west, east, north, south = self.edges
        self.x = min(max(self.x, west / 4), east / 4)
        self.y = min(max(self.y, -south / 4), -north / 4)

    def walk(self, key, seconds, applyHaste=True):
        self.multiTileWalk([key], seconds * 7)

    def multiWalk(self, keys, seconds, applyHaste=True):
        self.multiTileWalk(keys, seconds * 7)


def planter_spot(field):
    track = Walled(field)
    path = PATHS / "planters" / f"{field}.py"
    if path.is_file():
        names = {"self": SimpleNamespace(keyboard=track)}
        exec(path.read_text(encoding="utf-8"), names)
        if names.get("finalKey"):
            track.walk(*names["finalKey"])
    return track.x, track.y


PLANTER_WALKS = [(start, field) for start, field in FIELD_WALKS if not {start, field} & navigation.NO_PLANTER_WALKS]


@pytest.mark.parametrize("start, field", PLANTER_WALKS)
def test_each_walk_from_a_planter_goes_over_the_center_and_ends_in_the_next_field(start, field):
    track = Track(*planter_spot(start))
    if start in navigation.PLANTER_TO_CENTER:
        follow(f"planter_to_center/{start}", track)
        assert track.tiles == pytest.approx(navigation.PLANTER_TO_CENTER[start], abs=0.1)
    x, z = fm.center(start)
    assert math.hypot(track.x - x / 4, track.y + z / 4) < 2
    follow(f"field_to_field/{start}/{field}", track)
    assert track.turned % 8 == 0
    if (start, field) not in LINES_UP:
        assert fm.margin(field, track.x * 4, -track.y * 4) > 0


def test_every_field_with_a_planter_path_and_a_walk_has_a_way_back_to_its_center():
    starts = {start for start, _ in PLANTER_WALKS if (PATHS / "planters" / f"{start}.py").is_file()}
    assert starts == set(navigation.PLANTER_TO_CENTER) == {path.stem for path in (PATHS / "planter_to_center").glob("*.py")}


@pytest.mark.parametrize("start, field, settings, route", [
    ("rose", "sunflower", {}, "field_to_field/rose/sunflower"),
    ("clover", "dandelion", {}, "field_to_field/clover/dandelion"),  # its planter is placed at the center
    ("rose", "sunflower", {"walk_between_fields": False}, None),
    ("rose", "clover", {}, None),
    ("rose", "rose", {}, None),
    ("pine tree", "rose", {}, None),  # too far with the way back to the center
    ("pine tree", "rose", {"movespeed": 36}, "field_to_field/pine tree/rose"),
    ("strawberry", "cactus", {}, None),
    ("cactus", "strawberry", {}, None),
])
def test_which_planters_are_walked_to(start, field, settings, route):
    owner = navigation.NavigationMixin()
    owner.setdat = {"movespeed": 28, "walk_between_fields": True, **settings}
    owner.location = "spawn"
    assert owner.directPath(field) is None
    assert owner.directPath(field, start) == route
    owner.location = f"planter {start}"
    assert owner.directPath(field) == route
    owner.failedFieldWalks = {(f"planter {start}", field)}
    assert owner.directPath(field) is None


@pytest.mark.parametrize("moved, pausedOnTheWay, events", [
    (False, False, ["planter_to_center/rose", "field_to_field/rose/sunflower"]),
    (True, False, ["travel", "fly"]),
    (False, True, ["planter_to_center/rose", "field_to_field/rose/sunflower", "travel", "fly"]),
])
def test_the_next_planter_is_walked_to_unless_the_player_was_moved(monkeypatch, tmp_path, moved, pausedOnTheWay, events):
    monkeypatch.chdir(tmp_path)  # no path to the planter spot
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    monkeypatch.setattr(navigation, "is_stopped", lambda: False)
    paused = [0]
    monkeypatch.setattr(navigation, "paused_seconds", lambda: paused[0])
    done = []

    class Host(planters.PlanterMixin, navigation.NavigationMixin):
        setdat = {"movespeed": 28, "walk_between_fields": True}
        logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)

        def diedAwayFromHive(self):
            return moved

        def runPath(self, name, fileMustExist=True):
            done.append(name)
            paused[0] += pausedOnTheWay

        def travelToField(self, field, context):
            return done.append("travel") or True

        def goToField(self, field, facing):
            return done.append("fly") or True

    owner = Host()
    owner.stayAt("planter rose")
    assert owner.goToPlanter("paper", "sunflower", "place")
    assert done == events
    assert owner.location == "planter sunflower"
    assert owner.planterWalkedFrom == (None if "fly" in events else "planter rose")
