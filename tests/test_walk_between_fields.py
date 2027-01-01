import ast
import math
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules import macro_loop
from modules.macro import gather, mobs, mondo, navigation
from modules.macro.game_data import fieldFaceNorthKeys, fieldFlowerSizes, startLocationDimensions

ROOT = Path(__file__).resolve().parents[1]
WALKS = [(start, field) for start, fields in navigation.FIELD_WALKS.items() for field in fields]


class Track:
    """Stands in for the keyboard and keeps where a route ends, in tiles, with north as up."""

    def __init__(self, x=0.0, y=0.0, turned=0):
        self.x, self.y, self.turned = x, y, turned

    def multiTileWalk(self, keys, tiles):
        right = ("d" in keys) - ("a" in keys)
        up = ("w" in keys) - ("s" in keys)
        size, angle = tiles / math.hypot(right, up), -math.radians(45 * self.turned)
        self.x += size * (right * math.cos(angle) - up * math.sin(angle))
        self.y += size * (right * math.sin(angle) + up * math.cos(angle))

    def tileWalk(self, key, tiles):
        self.multiTileWalk([key], tiles)

    def press(self, key):
        self.turned += {".": 1, ",": -1}[key]


def follow(route, track):
    exec((ROOT / "paths" / f"{route}.py").read_text(), {"self": SimpleNamespace(keyboard=track), "sleep": lambda seconds: None})
    return track


def center(field):
    """Where the tested walk from the hive ends. The player faces the hive at the start, so south."""
    return follow(f"ramp_to_field/{field}", Track(turned=4))


@pytest.mark.parametrize("start, field", WALKS)
def test_each_walk_ends_at_the_center_of_the_next_field(start, field):
    begin, end = center(start), center(field)
    track = follow(f"field_to_field/{start}/{field}", Track(begin.x, begin.y))
    assert math.hypot(track.x - end.x, track.y - end.y) < 5
    assert track.turned == 0


@pytest.mark.parametrize("field", sorted({field for _, field in WALKS}))
def test_the_player_faces_the_same_way_as_after_the_walk_from_the_hive(field):
    owner = navigation.NavigationMixin()
    owner.keyboard = Track()
    owner.faceDirection(field, "from north")
    assert owner.keyboard.turned % 8 == center(field).turned % 8
    owner.faceDirection(field, "north")
    assert owner.keyboard.turned % 8 == 0
    assert field in fieldFaceNorthKeys and field in startLocationDimensions


@pytest.mark.parametrize("location, field, routes", [
    ("center pine tree", "rose", ["field_to_field/pine tree/rose"]),
    ("center pine tree", "bamboo", ["field_to_field/pine tree/strawberry", "field_to_field/strawberry/bamboo"]),
    ("center pine tree", "pine tree", []),
    ("center pine tree", "clover", None),
    ("center mushroom", "spider", None),
    ("pine tree", "rose", None),
    ("spawn", "rose", None),
    ("place mondo", "stump", None),
    ("place red booster", "strawberry", None),
])
def test_only_known_routes_are_used_from_a_fields_center(location, field, routes):
    owner = navigation.NavigationMixin()
    owner.location = location
    assert owner.fieldWalk(field) == routes
    owner.failedFieldWalks = {("pine tree", field)}
    assert owner.fieldWalk(field) is None
    owner.failedFieldWalks = {("pine tree", "strawberry")}
    assert owner.fieldWalk(field) == (None if field == "bamboo" else routes)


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
                       "isHiveHubField": False, "isSproutGather": False, "readyQuestMobs": [], "nextField": nextField, **changes})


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
    (False, {}, "rose", {"backpack": (0, 80)}),  # an unreadable backpack reads as 0
    (False, {}, "rose", {"start": None}),
    (False, {}, "rose", {"endedForFullBag": True}),
    (False, {}, "rose", {"readyQuestMobs": [("ladybug", "strawberry")]}),
    (True, {}, None, {}),
    (True, {}, "clover", {}),
    # inverted controls leave the way back to the start unknown
    (True, {}, "rose", {"pattern": "fuzzy_ai_gather", "gatherNameSpace": INVERTED}),
    (True, {}, "rose", {"pattern": "fuzzy_ai_gather", "gatherNameSpace": USUAL, "ended": (30.0, 0.0)}),
    (True, {}, "rose", {"died": True}),
])
def test_it_goes_home_when_it_should_not_or_can_not_walk_on(monkeypatch, asked, settings, following, changes):
    owner = player(monkeypatch, "pine tree", **{"walk_between_fields": True, "convert_balloon": "Never", **settings})
    owner._fuzzy_ai_gather_state = {"sprinkler_session": 1, "gather_end_offset": changes.get("ended", (0.0, 0.0))}
    owner.blueTextImageSearch = lambda name: changes.get("died", False)
    owner.killReadyQuestMobs = lambda mobs: owner.events.append("fight")
    questions = []
    end_gather(owner, lambda: questions.append(True) or following, **changes)
    assert owner.events[0] == "reset" and owner.location == "spawn"
    assert bool(questions) == asked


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


def test_a_walk_that_misses_resets_and_is_not_tried_again(monkeypatch):
    owner = player(monkeypatch, "center pine tree")
    start_gather(owner, "rose", [False, True])
    assert owner.events == ["field_to_field/pine tree/rose", "sprinkler", "reset", "cannon", "fly", "sprinkler"]
    owner.location = "center pine tree"
    assert owner.fieldWalk("rose") is None and owner.fieldWalk("strawberry")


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
    namespace = {"macro": macro, "run": SimpleNamespace(value=2), "choose_quest_gather": choose, "allowed_fields": lambda row, *args: [row["field"]],
                 "gatherObjectives": lambda: [row for row in rows if row["status"] != "complete"], "questGathersSkipped": lambda: False,
                 "questGivers": lambda: ["bucko bee"], "canVisitQuestGiver": lambda giver: False, "completedQuestGivers": done,
                 "questCache": {}, "freshQuestReads": set(), "runBeforeGather": lambda: None, "handleQuest": None,
                 "rememberQuestTasks": lambda tasks: None, "get_task_list_order": lambda settings: ["blender"],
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
    ({"between": "ant_challenge", "held": {"ant_challenge"}}, "rose"),
])
def test_the_gather_list_names_its_next_field(change, expected):
    tree = ast.parse(Path(macro_loop.__file__).read_text(encoding="utf-8"))
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "nextListField")
    setdat = {"macro_mode": change.get("mode", "normal"), "fields": ["pine tree", "clover", "rose", "spider"], "fields_enabled": [True, False, True, True]}
    if change.get("between"):
        setdat.update({change["between"]: True, "badge_clover": True})
    namespace = {**vars(macro_loop), "macro": SimpleNamespace(setdat=setdat, fieldSettings={}, fireflyField=lambda field: change.get("firefly")),
                 "is_field_alt": lambda settings: False, "cooldownTaskReady": lambda: change.get("due", False),
                 "ruleBlocked": lambda task: task in change.get("held", ()), "leftToQuests": lambda field: field in change.get("quests", ()),
                 "tripBeforeNextGather": lambda: change.get("trip", False), "taskIsOn": lambda task, *args: bool(setdat.get(task))}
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
    namespace = {"macro": macro, "modeRuns": lambda task: True, "get_task_list_order": lambda settings: ["blender"],
                 "waitsForGather": lambda task: due == "task", "viciousAttackAnnounced": lambda: due == "viciousAttackAnnounced"}
    exec(ast.unparse(function), namespace)
    assert namespace["tripBeforeNextGather"]() is (due is not None)


# The middle of each field as studs on the map (east, south). Checked against the walks from the hive below
MAP = {"pine tree": (-318, -150), "pumpkin": (-194, -182), "cactus": (-194, -107), "rose": (-322, 124), "strawberry": (-169, -3),
       "spider": (-57, -5), "bamboo": (93, -25), "mushroom": (-94, 116), "blue flower": (113, 101), "clover": (174, 189),
       "sunflower": (-208, 185), "dandelion": (-30, 225), "pineapple": (262, -201)}
STARTS = {"mondo": ((55, -133), 4), "red booster": ((-332, 244), 4), "treat dispenser": ((194, -123), 0)}


def inside(field, x, z):
    """Whether this spot is in the field with 12 studs to spare. Length is the way the player faces after landing."""
    length, width = (size * 3.908 - 24 for size in fieldFlowerSizes[field])
    sideways = len(fieldFaceNorthKeys[field] or []) == 2
    eastWest, northSouth = (length, width) if sideways else (width, length)
    return abs(x - MAP[field][0]) < eastWest / 2 and abs(z - MAP[field][1]) < northSouth / 2


@pytest.mark.parametrize("field", sorted(MAP))
def test_the_map_agrees_with_the_walks_from_the_hive(field):
    end = center(field)
    assert math.hypot(4 * end.x - 203 - MAP[field][0], 333 - 4 * end.y - MAP[field][1]) < 50


class Pilot(Track, navigation.NavigationMixin):
    """A Track that can also fly, with the clock that glide() goes by."""

    def __init__(self, x, z, turned, monkeypatch):
        super().__init__(x / 4, -z / 4, turned)
        self.keyboard, self.held, self.jumps, self.now = self, set(), 0, 0.0
        monkeypatch.setattr(navigation, "is_stopped", lambda: False)
        monkeypatch.setattr(navigation, "sleep", self.wait)
        monkeypatch.setattr(navigation, "time", SimpleNamespace(time=lambda: self.now))

    def wait(self, seconds):
        self.now += max(0, seconds)
        if self.jumps in (1, 2) and "w" in self.held:
            self.multiTileWalk(["w"], max(1e-9, seconds) * (68 if self.jumps == 2 else 28) / 4)

    def keyDown(self, key, pause=True):
        self.held.add(key)

    def keyUp(self, key, pause=True):
        self.held.discard(key)

    def press(self, key):
        self.wait(0.12)
        super().press(key)

    def slowPress(self, key):
        self.wait(0.08)
        self.jumps += key == "space"


@pytest.mark.parametrize("start, field", [(start, field) for start, fields in navigation.PLACE_WALKS.items() for field in fields])
def test_each_walk_from_a_place_ends_in_its_field_facing_north(start, field, monkeypatch):
    (x, z), turned = STARTS[start]
    pilot = Pilot(x, z, turned, monkeypatch)
    exec((ROOT / "paths" / "place_to_field" / start / f"{field}.py").read_text(), {"self": pilot})
    assert inside(field, pilot.x * 4, -pilot.y * 4), (pilot.x * 4 - MAP[field][0], -pilot.y * 4 - MAP[field][1])
    assert pilot.turned % 8 == 0 and not pilot.held
    assert pilot.jumps == (3 if start == "mondo" else 0)


def test_a_stop_during_a_glide_lets_go_of_the_key(monkeypatch):
    pilot = Pilot(55, -133, 4, monkeypatch)
    monkeypatch.setattr(navigation, "is_stopped", lambda: pilot.now > 2)
    pilot.glide(("sw", 34), ("w", 308), ("nw", 58))
    assert not pilot.held and pilot.jumps == 2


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
    start_gather(owner, "pine tree", [False, True])
    assert "reset" in owner.events and not owner.failedFieldWalks


@pytest.mark.parametrize("field, lands, events", [
    ("pine tree", [True], ["place_to_field/mondo/pine tree", "sprinkler"]),
    ("pine tree", [False, True], ["place_to_field/mondo/pine tree", "sprinkler", "reset", "cannon", "fly", "sprinkler"]),
    ("stump", [True], ["reset", "cannon", "fly", "sprinkler"]),
])
def test_a_gather_after_mondo_glides_when_it_can(monkeypatch, field, lands, events):
    owner = player(monkeypatch, "place mondo")
    start_gather(owner, field, lands)
    assert owner.events == events
    assert owner.failedFieldWalks == ({("mondo", field)} if not lands[0] else frozenset())


@pytest.mark.parametrize("settings, backpack, due, allowed", [
    ({"walk_between_fields": True}, (0, 40), False, True),
    ({}, (0, 40), False, False),
    ({"walk_between_fields": True}, (0, 80), False, False),
    ({"walk_between_fields": True}, (0, 40), True, False),
    ({"walk_between_fields": True, "convert_balloon": "Every Gather"}, (0, 40), False, False),
])
def test_when_the_player_may_stay_where_a_task_ended(monkeypatch, settings, backpack, due, allowed):
    owner = player(monkeypatch, "place mondo", **settings)
    readings = iter(backpack)
    owner.getBackpack, owner.isBalloonEveryDue = lambda: next(readings), lambda: due
    assert owner.canWalkOn() is allowed


@pytest.mark.parametrize("died", [False, True])
@pytest.mark.parametrize("left, sprinkler, fought, walks", [
    (0, (10, 20), True, [("a", 12.5), ("w", 5)]),
    (16.1, (10, 20), True, [("d", 3.6), ("w", 5)]),
    (None, (10, 20), True, None),
    (0, None, True, None),
    (None, None, False, [("a", 12.5), ("w", 5)]),
])
def test_the_glides_start_from_the_same_spot(monkeypatch, left, sprinkler, fought, walks, died):
    monkeypatch.setattr(mondo, "is_stopped", lambda: False)
    class Host(mondo.MondoMixin):
        location = "spawn"
        mondoSprinklerLeft = left
        mondoSprinkler = lambda self: sprinkler
        mondoGoTo = lambda self, x, y: went.append((x, y))
        blueTextImageSearch = lambda self, name: died
    walked, went, host = [], [], Host()
    host.keyboard = SimpleNamespace(tileWalk=lambda key, tiles: walked.append((key, round(tiles, 3))))
    stays = walks is not None and not died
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
    monkeypatch.setattr(mondo, "mouse", SimpleNamespace(moveTo=lambda *args: moves.append("move"), mouseDown=lambda: moves.append("down"), mouseUp=lambda: None))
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
