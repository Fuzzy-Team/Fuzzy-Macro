import itertools
import math
import random

import numpy as np
import pytest

from modules.misc import ai_gather_common as agc, red_ai
from modules.misc.hive_colors import preset_ranking
from modules.misc.red_ai import Goal, RedBrain

RED_ORDER = preset_ranking("red")["preferred_tokens"].split(",")
NEAR, FAR, HIT = "Unactivated Target", "Precise Mark Target", "Activated Target"
SET = [(NEAR, 2, 0), (NEAR, 0, 3), (FAR, -3, 1)]


def brain(precision=True, now=0.0, **buffs):
    made = RedBrain(RED_ORDER, {"Focus"}, leash=8)
    made.read_buffs(now, (10, 60) if precision else None, buffs.get("star", False), buffs.get("bag_full", False))
    return made


def test_missing_precision_fills_all_three_targets():
    b, position, walked = brain(precision=False), (0, 0), []
    b.observe(SET, 0)
    for _ in range(3):
        goal = b.choose(position, 0)
        walked.append((goal.x, goal.y))
        b.arrived(goal, 0)
        position = goal.x, goal.y
    assert sorted(walked) == [(-3, 1), (0, 3), (2, 0)]


def test_safe_precision_takes_only_the_far_target():
    b = brain()
    b.observe(SET, 1)
    goal = b.choose((0, 0), 1)
    assert goal == Goal("target", "far", -3, 1)
    b.arrived(goal, 1)
    after = b.choose((-3, 1), 1)
    assert after.kind == "stay"     # off the target before it is shot
    assert min(math.hypot(after.x - x, after.y - y) for _, x, y in SET) >= red_ai.CLEAR_DISTANCE


@pytest.mark.parametrize("stacks, safe_after", [(10, 0), (5, 0.3)])
def test_a_set_with_its_first_target_hit_is_finished_in_order(stacks, safe_after):
    # the first target lands by the player, and Precision is safe from the start or is read as safe after the first hit
    line = [(NEAR, 0.3, 0.5), (NEAR, 0.6, 3.5), (FAR, 0.9, 6.5)]
    b = RedBrain(RED_ORDER, leash=8, field=(-8, -13, 8, 13))
    b.read_buffs(0, (stacks, 60), False, False)
    position, goal, hit = (0.0, 0.0), None, []
    for step in range(60):
        now = step * 0.05
        if safe_after and now >= safe_after:
            b.read_buffs(now, (8, 60), False, False)
        b.observe([(HIT if spot in hit else spot[0], *spot[1:]) for spot in line], now)
        goal = b.choose(position, now, goal)
        if goal:
            end = red_ai.steer(position, (goal.x, goal.y), b.obstacles(now, goal))
            away = math.dist(position, end)
            part = min(1, 0.35 / away) if away else 0
            position = position[0] + (end[0] - position[0]) * part, position[1] + (end[1] - position[1]) * part
            if part == 1 and end == (goal.x, goal.y):
                b.arrived(goal, now)
        hit += [spot for spot in line if spot not in hit and math.dist(position, spot[1:]) <= red_ai.TARGET_RADIUS]
    assert hit == line


def test_an_older_sets_hit_does_not_start_the_next_one():
    b = brain()
    b.observe([(HIT, 5, 5)], 1)
    now = 1 + red_ai.SET_SPREAD + 1
    b.observe([(HIT, 5, 5), *SET], now)
    assert b.choose((0, 0), now) == Goal("target", "far", -3, 1)
    assert len(b.obstacles(now)) == 2
    b.arrived(Goal("target", "far", -3, 1), now)
    assert len(b.obstacles(now)) == 2       # hitting only the far one still leaves the rest


def test_precision_is_refreshed_before_it_runs_out():
    b = brain(now=0)
    assert b.mode(1) == "marks"
    b.read_buffs(red_ai.PRECISION_HOLD + 1, (10, 29), False, False)
    assert b.mode(red_ai.PRECISION_HOLD + 1) == "fill"


def test_only_full_stacks_with_time_left_leave_the_near_targets():
    b = RedBrain(RED_ORDER, leash=8)
    for precision, mode in (((7, 60), "fill"), ((8, 60), "marks"), ((10, 31), "marks"), ((10, 29), "fill"), (None, "fill")):
        b.read_buffs(100, precision, False, False)
        assert b.mode(100) == mode, precision


def buff_bar(*icons, scale=1):
    """A buff bar strip with one icon a slot, drawn like the game's."""
    strip = np.full((45 * scale, 38 * scale * (len(icons) + 1), 3), (90, 140, 80), np.uint8)
    strip[:4 * scale] = 255     # the edge of the honey counter
    for slot, icon in enumerate(icons):
        tile = strip[5 * scale:43 * scale, 38 * scale * slot:38 * scale * (slot + 1)]

        def fill(rgb, left=0, top=0, right=38, bottom=38):
            tile[top * scale:bottom * scale, left * scale:right * scale] = rgb[::-1]
        if icon.startswith("precision"):
            fill((143, 78, 180), top=38 - round(38 * float(icon[9:])))
            fill((25, 20, 30), 4, 0, 34, 5)
            fill((25, 20, 30), 16, 0, 22, 33)
        elif icon == "dark heat":
            fill((143, 78, 180))
            fill((200, 10, 45), 6, 6, 30, 30)
        elif icon == "star":
            fill((70, 65, 80))
            fill((255, 52, 0), 6, 14, 32, 19)
            fill((255, 52, 0), 12, 10, 26, 24)
        elif icon == "leaf":
            fill((180, 85, 80))
            fill((210, 28, 22), 14, 10, 26, 24)
        elif icon == "stinger":
            fill((255, 52, 0))
            fill((190, 190, 190), 12, 0, 28, 36)
        elif icon == "flame heat":
            fill((255, 52, 0))
            fill((250, 180, 30), 9, 5, 30, 36)
        elif icon == "red":
            fill((255, 52, 0))
    return strip


@pytest.mark.parametrize("scale", (1, 2))
def test_buff_bar_icons(scale):
    lookalikes = "stinger", "flame heat", "dark heat", "red", "leaf", "empty"
    strip = buff_bar(*lookalikes, scale=scale)
    assert red_ai.find_precision(strip, scale) is None
    assert not red_ai.star_running(strip, scale)
    strip = buff_bar(*lookalikes, "star", "precision0.5", scale=scale)
    left, share = red_ai.find_precision(strip, scale)
    assert left == 7 * 38 * scale and share == pytest.approx(0.5, abs=0.03)
    assert red_ai.star_running(strip, scale)


def test_weak_targets_are_kept_but_weak_tokens_are_not():
    labels = {1: NEAR, 2: FAR, 3: HIT, 4: "Focus"}
    spot = [(x, 0, x + 40, 20) for x in range(0, 700, 100)]
    detections = [(spot[0], 1, 0.11), (spot[1], 1, 0.05), (spot[2], 2, 0.13), (spot[3], 3, 0.2), (spot[4], 4, 0.2),
                  (spot[5], 4, 0.4), (spot[6], 2, 0.48), (spot[6], 3, 0.58)]
    kept = red_ai.sure_detections(detections, labels, 0.3)
    assert sorted((box[0], class_id) for box, class_id, _ in kept) == [(0, 1), (200, 2), (500, 4), (600, 3)]


def test_full_sets_count_as_precision_without_the_icon():
    b, now = brain(precision=False), 0.0
    for _ in range(red_ai.PRECISION_FULL):
        b.observe(SET, now)
        for _, x, y in SET:
            b.arrived(Goal("target", "", x, y), now)
        now += 1
        b.observe([(HIT, x, y) for _, x, y in SET], now)
        now += 4
        b.observe([], now)
    assert b.precision_safe(now)


def test_a_target_still_shown_as_not_hit_is_walked_again():
    b = brain(precision=False)
    b.observe([SET[0]], 0)
    b.arrived(Goal("target", "near", 2, 0), 0)
    b.observe([SET[0]], 0.2)
    assert not b.open_targets()
    b.observe([SET[0]], 0.8)
    assert not b.open_targets()     # flames can make a hit target look missed for one frame
    b.observe([SET[0]], 0.9)
    assert len(b.open_targets()) == 1


def test_a_target_seen_for_one_frame_does_not_pull_the_player_off_the_set():
    b = brain(precision=False)
    b.observe(SET, 0)
    b.observe([*SET, (NEAR, -0.5, -0.5)], 0.1)
    goal = b.choose((0, 0), 0.1)
    assert (goal.x, goal.y) in [spot[1:] for spot in SET]
    b.observe([*SET, (NEAR, -0.5, -0.5)], 0.2)
    goal = b.choose((0, 0), 0.2)
    assert (goal.x, goal.y) == (-0.5, -0.5)


def test_a_target_survives_frames_that_miss_it():
    b = brain(precision=False)
    for now in (-.3, -.2, -.1, 0):
        b.observe([SET[0]], now)
    b.observe([], 1)
    assert b.choose((0, 0), 1).kind == "target"
    b.observe([], 2)
    assert b.choose((0, 0), 2) is None


def test_full_bag_stands_on_a_hit_target_but_never_during_a_star():
    b = brain(bag_full=True)
    b.observe([(HIT, 2, 0)], 1)
    assert b.choose((2, 0), 1).kind == "shot"
    b.read_buffs(1, (10, 59), True, True)
    assert b.mode(1) == "star"
    assert b.choose((2, 0), 1).kind == "stay"
    b.read_buffs(20, (10, 40), False, True)
    assert b.mode(20) == "marks"     # nothing shot the bag empty, so carry on


def test_full_bag_finishes_the_set_before_standing_on_it():
    def after_a_hit(precision, hit, other, born=1.0, now=1.2):
        b = brain(precision=precision, bag_full=True)
        b.speed = 7
        b.observe([(hit, 2, 0)], 1)
        b.arrived(Goal("target", "", 2, 0), 1)
        b.observe([(HIT, 2, 0), (other, 2, -4)], born)
        return b.choose((2, 0), now)
    assert after_a_hit(False, NEAR, NEAR) == Goal("target", "near", 2, -4)
    assert after_a_hit(False, FAR, NEAR) == Goal("target", "near", 2, -4)
    assert after_a_hit(True, NEAR, FAR) == Goal("target", "far", 2, -4)     # only a full set counts
    assert after_a_hit(True, FAR, NEAR).kind == "shot"                      # already dropped its mark
    assert after_a_hit(False, NEAR, NEAR, now=3.8).kind == "shot"           # too late to get there
    assert after_a_hit(False, NEAR, NEAR, born=3.5, now=3.6).kind == "shot"     # another set would keep it from being shot


def test_standing_on_a_hit_target_after_a_practice_is_optional():
    def after_a_hit(on, now=1.0, seen=(), **buffs):
        b = RedBrain(RED_ORDER, {"Focus"}, leash=8, stand_on_hits=on)
        b.read_buffs(0, (10, 60), buffs.get("star", False), False)
        b.speed = 7
        b.observe([(HIT, 3, 0), ("Token Link", -2, 0), *seen], 0)
        return b.choose((0, 0), now)
    assert after_a_hit(False).kind == "token"
    assert after_a_hit(True) == Goal("shot", "", 3, 0)
    assert after_a_hit(True, seen=[(FAR, 0, 4)]).kind == "target"       # the rest of the practice comes first
    assert after_a_hit(True, star=True).kind == "token"                 # a star needs the Flame Heat
    assert after_a_hit(True, now=2.8).kind == "token"                   # too late to get there
    assert after_a_hit(True, seen=[(NEAR, 3, 1.05)]).kind == "target"   # that set was started, so it's finished


def test_star_stays_close():
    b = brain(star=True)
    b.observe([(NEAR, 6, 0), ("Token Link", 0, 6)], 1)
    assert b.choose((0, 0), 1) is None
    b.observe([(NEAR, 2, 0)], 1)
    assert b.choose((0, 0), 1 + red_ai.FAR_WAIT).kind == "target"


def star_brain(precision=(10, 60), since=0.0, **plan):
    """A brain with Precision read at 0 and a star that starts at since."""
    b = RedBrain(RED_ORDER, leash=8, field=(-8, -13, 8, 13), plan=red_ai.Plan(**plan))
    b.read_buffs(0, precision, False, False)
    b.read_buffs(since, (precision[0], precision[1] - since), True, False)
    return b


def hits_in_star(b, now, targets=SET, marks=()):
    """Which targets of a new set are walked to."""
    b.star_seen = now
    position, walked = (0, 0), []
    for look in (0, 0.05):
        b.observe([*targets, *marks], now + look)
    for _ in targets:
        goal = b.choose(position, now + 0.05)
        if not goal or goal.kind != "target":
            break
        assert (goal.x, goal.y) not in b.obstacles(now + 0.05, goal)
        walked.append(goal.name)
        b.arrived(goal, now + 0.05)
        position = goal.x, goal.y
    b.targets.clear()
    return walked


ALL_THREE = ["far", "near", "near"]
MARK = ("Precise Mark Station", 0, 0)


def test_a_star_takes_only_the_far_target_until_a_mark_is_up():
    b = star_brain()
    assert hits_in_star(b, 1) == ["far"]
    assert sorted(hits_in_star(b, 5, marks=[MARK])) == ALL_THREE
    assert hits_in_star(b, 12) == ["far"]        # the mark ran out


def test_a_star_with_two_marks_wanted_needs_both():
    b = star_brain(star_marks=2)
    assert hits_in_star(b, 1, marks=[MARK]) == ["far"]
    assert sorted(hits_in_star(b, 5, marks=[MARK, ("Precise Mark Station", 3, 0)])) == ALL_THREE


def test_a_star_with_no_marks_wanted_takes_all_three():
    assert sorted(hits_in_star(star_brain(star_marks=0), 1)) == ALL_THREE


def test_marks_that_are_never_seen_do_not_use_up_the_star():
    b = star_brain()
    played = [hits_in_star(b, 1 + 4 * turn) for turn in range(4)]
    assert played[:3] == [["far"]] * 3
    assert sorted(played[3]) == ALL_THREE


def test_a_far_target_that_leaves_its_mark_out_of_reach_is_not_worth_the_near_ones():
    b = star_brain()
    away = [(NEAR, 2, 0), (NEAR, 0, 3), (FAR, 0, 12)]
    assert hits_in_star(b, 1, away) == ["near", "near"]


def test_far_targets_at_the_start_of_a_star_are_counted_wherever_they_are():
    b = star_brain(star_far=2, star_marks=0)
    away = [(NEAR, 2, 0), (NEAR, 0, 3), (FAR, 0, 12)]
    assert hits_in_star(b, 1, away) == ["far"]
    assert hits_in_star(b, 5) == ["far"]
    assert sorted(hits_in_star(b, 9)) == ALL_THREE
    b.read_buffs(60, (10, 60), True, False)     # the next star starts over
    assert hits_in_star(b, 60) == ["far"]


def test_the_rest_of_a_set_is_left_after_its_far_target_was_hit_for_a_mark():
    b = star_brain(star_far=1, star_marks=0)
    b.observe(SET, 1)
    goal = b.choose((0, 0), 1)
    assert goal.name == "far"
    b.arrived(goal, 1)
    assert b._star_play(1.1) == "close"
    after = b.choose((-3, 1), 1.1)
    assert after is None or after.kind != "target"
    assert len(b.obstacles(1.1)) == 2


@pytest.mark.parametrize("refresh, first", [(True, ALL_THREE), (False, ["far"])])
def test_precision_is_refreshed_when_a_star_starts(refresh, first):
    b = star_brain(since=20, star_refresh=refresh)
    assert sorted(hits_in_star(b, 21)) == first
    b.read_buffs(24, (10, 58), True, False)
    assert hits_in_star(b, 25) == ["far"]


def test_missing_precision_comes_first_in_a_star():
    assert sorted(hits_in_star(star_brain((5, 60), star_far=3), 1)) == ALL_THREE


def test_the_settings_decide_when_precision_needs_a_set():
    def mode(precision, **plan):
        b = RedBrain(RED_ORDER, plan=red_ai.Plan(**plan))
        b.read_buffs(100, precision, False, False)
        return b.mode(100)
    assert mode((9, 60), stacks=10) == "fill"
    assert mode((10, 25), refresh_at=20) == "marks"
    assert mode((10, 19), refresh_at=20) == "fill"
    assert mode((10, 60), far_only=False) == "fill"


def test_unreadable_settings_keep_their_defaults():
    assert red_ai.make_plan(None) == red_ai.make_plan({"red_ai_precision_stacks": "", "red_ai_star_marks": None}) == red_ai.Plan()
    assert red_ai.make_plan({
        "red_ai_precision_stacks": "99", "red_ai_precision_seconds": 20, "red_ai_purple_only": False,
        "red_ai_star_refresh": False, "red_ai_star_purple": "3", "red_ai_star_marks": "2",
    }) == red_ai.Plan(10, 20, False, False, 3, 2)


def test_the_default_settings_are_the_default_plan():
    from modules.misc.settings_defaults import DEFAULT_FIELDS
    assert all(red_ai.make_plan(field) == red_ai.Plan() for field in DEFAULT_FIELDS.values())


def test_stands_in_a_precise_mark_and_stays_still_there():
    b = brain()
    b.observe([("Pollen Mark Station", 1, 0), ("Precise Mark Station", 5, 0)], 1)
    goal = b.choose((-1, 0), 1)
    assert goal.kind == "stay"
    assert math.hypot(goal.x - 5, goal.y) <= red_ai.MARK_REACH["Precise Mark Station"]
    assert b.choose((goal.x, goal.y), 1) is None


def test_only_a_precise_mark_is_worth_leaving_the_sprinkler_for():
    b = RedBrain(RED_ORDER, leash=5, field=(-12, -17, 12, 17))
    b.read_buffs(0, (10, 60), False, False)
    b.observe([("Pollen Mark Station", 0, 8)], 0)
    assert b.choose((0, 7), 0) == Goal("stay", "", 0, 0)
    b.observe([("Precise Mark Station", 0, 8)], 0)
    assert b.choose((0, 7), 0) is None


def test_tokens_in_the_mark_the_player_stands_in_are_taken():
    b = RedBrain(RED_ORDER, leash=5, field=(-12, -17, 12, 17))
    b.read_buffs(0, (10, 60), False, False)
    b.observe([("Precise Mark Station", 0, 8), ("Token Link", 1, 9), ("Token Link", 0, 12)], 0)
    assert b.choose((0, 7), 0) == Goal("token", "Token Link", 1, 9)
    assert b.choose((0, 0), 0).kind == "stay"       # not worth a walk from outside it


def test_stays_on_the_flowers_in_a_mark_by_the_edge():
    b = RedBrain(RED_ORDER, leash=5, field=(-12, -17, 12, 17))
    b.read_buffs(0, (10, 60), False, False)
    b.observe([("Precise Mark Station", -7, -14)], 0)
    assert b.choose((-9, -13), 0) == Goal("stay", "", -7, -13)      # left of the sign is past the flowers
    assert b.choose((-7.3, -14.3), 0) is None       # beside the sign, not worth a step
    assert b.choose((-5, -12), 0) is None
    middle = RedBrain(RED_ORDER, leash=5, field=(-12, -17, 12, 17))
    middle.observe([("Precise Mark Station", -3, 0)], 0)
    assert middle.choose((-5, 1), 0) is None        # flowers all around this one


@pytest.mark.parametrize("seen, start", [([], (6, 0)), ([("Precise Mark Station", 0, 8)], (0, 0))])
def test_a_walk_to_a_place_to_stand_is_finished(seen, start):
    b, position, goal = brain(), start, None
    b.observe(seen, 0)
    first = b.choose(position, 0)
    for _ in range(100):
        goal = b.choose(position, 0, goal)
        if goal is None:
            break
        assert goal == first
        away = math.dist(position, goal[2:])
        part = min(1, 0.2 / away)
        position = position[0] + (goal.x - position[0]) * part, position[1] + (goal.y - position[1]) * part
    assert math.dist(position, first[2:]) < red_ai.REACHED


@pytest.mark.parametrize("color", ("red", "white"))
def test_names_match_the_token_model(color):
    names = set(agc.LABELS_TOKENS.values())
    assert {*red_ai.TARGET_KINDS, *red_ai.MARK_REACH} <= names
    assert {name for name in ",".join(preset_ranking(color).values()).split(",")} == names


def test_red_and_white_ai_use_their_own_order_whatever_the_hive_color_setting_is(monkeypatch):
    from types import SimpleNamespace
    from modules.macro.gather import GatherMixin
    from modules.misc import settingsManager
    monkeypatch.setattr(settingsManager, "loadFuzzyAITokenRankings", lambda: {})
    macro = SimpleNamespace(setdat={"ai_token_hive_color": "blue"})

    def lists(shape):
        found = GatherMixin.aiGatherPatternVariables(macro, "rose", {"shape": shape})
        return found["pattern_preferred_tokens"], found["pattern_ignored_tokens"].split(",")
    preferred, ignored = lists("red_ai_gather")
    assert preferred.split(",") == RED_ORDER and "Inflate Balloons" in ignored and "Rage Token" not in ignored
    assert lists("white_ai_gather")[0] == preset_ranking("white")["preferred_tokens"]
    preferred, ignored = lists("fuzzy_ai_gather")
    assert preferred == preset_ranking("blue")["preferred_tokens"] and "Rage Token" in ignored
    # Blue AI starts on the blue order, until another color is picked for it
    macro.setdat = {"ai_token_hive_color": "red"}
    assert lists("blue_ai_gather")[0] == preset_ranking("blue")["preferred_tokens"]
    macro.setdat["blue_ai_token_hive_color"] = "white"
    assert lists("blue_ai_gather")[0] == preset_ranking("white")["preferred_tokens"]


def test_tokens():
    b = brain()
    b.observe([("Focus", 1, 0), ("Red Boost", 5, 0), ("Token Link", 0, 6)], 1)
    assert b.choose((0, 0), 1).name == "Token Link"     # Focus is ignored, and Red Boost only beats standing still
    b.arrived(Goal("token", "Token Link", 0, 6), 1)
    b.observe([("Token Link", 0, 6)], 1.2)               # still in a frame taken before it was picked up
    assert b.choose((0, 0), 1.2).name == "Red Boost"
    b.observe([("Token Link", 0, 6)], 1.6)
    assert b.choose((0, 0), 1.6) is None


def test_a_low_token_far_off_does_not_beat_a_mark():
    b = brain()
    b.observe([("Precise Mark Station", 0, 5), ("Red Boost", 5, 0)], 0)
    assert b.choose((0, 0), 0).kind == "stay"
    assert b.choose((0, 4), 0) is None
    b = brain()
    b.observe([("Red Boost", 5, 0), ("Honey Token", 0, 5)], 0)
    assert b.choose((0, 0), 0).name == "Red Boost"      # one that isn't on the list is still left
    b.observe([("Red Boost", 5, 0), (FAR, 0, 5)], 0.1)
    assert b.choose((1, 0), 0.1, b.choose((0, 0), 0)).kind == "target"


def test_token_on_a_target_left_for_red_boost_is_skipped():
    b = brain()
    b.observe([(NEAR, 2, 0), ("Token Link", 2.2, 0)], 1)
    assert b.choose((0, 0), 1) is None


def test_nothing_past_the_leash():
    b = brain(precision=False)
    b.observe([(NEAR, 9, 0), ("Token Link", 0, 9)], 1)
    assert b.choose((0, 0), 1) is None


def test_targets_are_followed_across_the_field_but_tokens_are_not():
    b = RedBrain(RED_ORDER, leash=5, field=(-8, -13, 8, 13))
    b.observe([(NEAR, 0, 12), (NEAR, 9, 0), ("Token Link", 0, 9)], 0)
    assert b.choose((0, 0), 0) == Goal("target", "near", 0, 12)
    b.arrived(Goal("target", "near", 0, 12), 0)
    assert b.choose((0, 9), 0).kind == "stay"       # past the edge, and a token past the leash


def test_a_star_is_left_for_the_far_side_of_the_field_only_to_build_precision():
    b = RedBrain(RED_ORDER, leash=5, field=(-8, -13, 8, 13))
    b.read_buffs(0, (10, 60), True, False)
    b.observe([(NEAR, 0, 9), ("Precise Mark Station", 0, 10)], 0)
    assert b.choose((0, 0), 0) is None
    b.read_buffs(0, (3, 60), True, False)
    assert b.choose((0, 0), 0) == Goal("target", "near", 0, 9)


def test_a_frame_from_before_a_hit_or_pickup_does_not_undo_it():
    b = brain(precision=False)
    b.observe([SET[0], ("Token Link", 3, 3)], 0)
    b.arrived(Goal("target", "near", 2, 0), 2)
    b.arrived(Goal("token", "Token Link", 3, 3), 3)
    b.observe([SET[0], ("Token Link", 3, 3)], 1)    # read late, on a slow computer
    assert not b.open_targets() and not b.tokens
    b.observe([SET[0], ("Token Link", 3, 3)], 4.5)  # still there well after, so both were missed
    b.observe([SET[0], ("Token Link", 3, 3)], 4.6)
    assert b.open_targets() and b.tokens


def test_only_targets_the_player_has_been_at_can_be_hit():
    # Rose, a tester's recording: a green flash covered a whole set, and the violet one was read as fully collected
    b = brain(precision=False)
    path = [(0.0, -6, 0), (1.0, 0, 3), (2.0, 0, 0)]
    was_near = red_ai.came_near(path, 0.5, (0, 0))
    assert was_near(0, 3.5) and was_near(1.5, 0) and not was_near(-3, 6)
    assert was_near(-6, 0) and not red_ai.came_near(path, 1.5, (0, 0))(-6, 0)
    near, far = (NEAR, 6, 4), (FAR, 6, -4)
    b.observe([near, far, (NEAR, 0, 3)], 1.9, was_near=was_near)
    b.observe([(HIT, 6, 4), (HIT, 6, -4), (HIT, 0, 3), (HIT, 5, -5)], 2, was_near=was_near)
    assert sorted((t["x"], t["y"]) for t in b.open_targets()) == [(6, -4), (6, 4)]
    assert len(b.targets) == 3          # nothing was made up at (5, -5)

    b = brain(precision=False)
    b.observe([("Fully Collected Target", 4, -5)], 2, was_near=was_near)
    assert b.choose((0, 0), 2) == Goal("target", "far", 4, -5)
    b = brain(precision=False)
    b.observe([("Fully Collected Target", 0, 3)], 2, was_near=was_near)
    assert not b.open_targets()


def test_a_target_off_camera_is_remembered():
    b = brain(precision=False)
    b.observe([SET[0], SET[1]], 0)
    for now in (1, 2, 3):
        b.observe([], now, lambda x, y: x == 0)     # only the second one's spot is on camera
    assert [(t["x"], t["y"]) for t in b.open_targets()] == [(2, 0)]
    b.observe([], red_ai.TARGET_LIFE + 1, lambda x, y: False)
    b.observe([], red_ai.TARGET_LIFE + 3, lambda x, y: False)
    assert not b.targets


def test_a_set_with_a_target_left_is_not_precision():
    b = brain(precision=False)
    b.observe(SET, 0)
    for _, x, y in SET[:2]:
        b.arrived(Goal("target", "", x, y), 0)
    b.observe([(HIT, *SET[0][1:]), (HIT, *SET[1][1:]), SET[2]], 1)
    b.observe([], 3)
    b.observe([(HIT, 5, 5)], 4)     # one of the next set
    b.observe([(HIT, 5, 5)], 5)
    assert b.stacks == 0


def test_field_bounds():
    assert agc.field_bounds([31, 20], [0, -11.25], 2) == pytest.approx((-11.77, -28.39, 11.77, 5.89), abs=0.01)
    assert agc.field_bounds([0, 0], [0, 0], 2) is None
    assert agc.field_bounds(None, [0, 0], 2) is None
    assert agc.field_bounds([31, 20], None, 2) is None


def test_targets_on_the_edge_of_the_field_are_followed():
    from modules.macro.game_data import fieldFlowerSizes, startLocationDimensions
    # where a tester's recording in Rose showed them, started a third of the way to the upper left
    b = RedBrain(RED_ORDER, leash=5, field=agc.field_bounds(fieldFlowerSizes["rose"], [2.03, -3.38], 2))
    b.observe([(FAR, 11.9, 11.3)], 0)
    assert b.choose((7, 7), 0)[:2] == ("target", "far")
    # no start position is past the last flowers
    for field, (length, width) in fieldFlowerSizes.items():
        up, right = (value * 18 / 4000 for value in startLocationDimensions[field])
        left, bottom, edge_right, edge_top = agc.field_bounds((length, width), (0, 0), 0)
        assert 1 < edge_top - up < 9 and 1 < edge_right - right < 9, field


def test_steering_never_touches_an_avoidable_target():
    rng = random.Random(4)
    spot = lambda: (rng.uniform(-6, 6), rng.uniform(-6, 6))
    for _ in range(500):
        start, end = spot(), spot()
        obstacles = [spot() for _ in range(rng.randint(1, 3))]
        obstacles = [o for i, o in enumerate(obstacles)
                     if min(red_ai.distance(o, start), red_ai.distance(o, end)) > 1.6
                     and all(red_ai.distance(o, other) > 3.2 for other in obstacles[:i])]
        here = start
        for _ in range(8):
            step = red_ai.steer(here, end, obstacles)
            assert red_ai.path_clear(here, step, obstacles)
            here = step
            if here == end:
                break
        assert here == end


def test_position_at_a_frames_time():
    path = [(10.0, 0.0, 0.0), (10.1, 1.0, 0.0), (10.2, 1.0, 2.0)]
    assert red_ai.position_at(path, 10.05, (9, 9)) == pytest.approx((0.5, 0))
    assert red_ai.position_at(path, 10.15, (9, 9)) == pytest.approx((1, 1))
    assert red_ai.position_at(path, 10.3, (9, 9)) == (9, 9)
    assert red_ai.position_at(path, 9.0, (9, 9)) == (0, 0)
    assert red_ai.position_at([], 9.0, (9, 9)) == (9, 9)


@pytest.mark.parametrize("real", [0.0, 0.08, 0.2])
def test_the_delay_of_a_frame_is_learned_from_the_walking(real):
    """Walk right, away and back past one token, with every frame showing where the player was a moment before."""
    delay, path = red_ai.FrameDelay(), [(0.0, 0.0, 0.0)]
    for step in range(1, 200):
        side, spot = divmod(step % 40, 10)
        x, y = ((spot, 0), (10, spot), (10 - spot, 10), (0, 10 - spot))[side]
        path.append((step * 0.1, x, y))
        x, y = red_ai.position_at(path, step * 0.1 - real, (x, y))
        # the target is a different one every time, and there are two of the other token
        delay.learn(path, step * 0.1, [("Haste", 5 - x, 5 - y), ("Focus", 1, 1), ("Focus", 3, step % 3),
                                       ("Unactivated Target", step % 5, 2)])
    assert delay.seconds == pytest.approx(real, abs=0.021)


def test_the_delay_is_not_learned_while_standing_still():
    delay = red_ai.FrameDelay()
    for step in range(100):
        delay.learn([(0.0, 0.0, 0.0), (0.1, 0.0, 0.0)], step * 0.1, [("Haste", 5 + 0.1 * (step % 3), 5)])
    assert delay.seconds == red_ai.FrameDelay.START


ORANGE, VIOLET, GREEN = (0x6B, 0xCD, 0xFF), (0xFF, 0x66, 0xCD), (0x01, 0xFF, 0x01)
CROP = (186, 128, 992, 480)


def _to_frame(points, size=(1364, 732)):
    import cv2
    return cv2.perspectiveTransform(np.array([points], np.float32), np.linalg.inv(agc.compute_homography(*size)))[0]


def _ring(frame, spot, colour, gaps=True, inner=0.8):
    """A target as the game draws it: a ring on the ground in four parts. spot is in tiles, y towards the camera."""
    import cv2
    size = frame.shape[1], frame.shape[0]
    for start in range(0, 360, 90):
        angles = np.radians(np.linspace(start, start + (70 if gaps else 90), 20))
        edge = [(spot[0] + r * math.cos(a), spot[1] + r * math.sin(a))
                for r, turn in ((1.1, angles), (inner, angles[::-1])) for a in turn]
        cv2.fillPoly(frame, [_to_frame(edge, size).astype(np.int32)], (*colour, 255))


def _beam(frame, start, end, colour):
    import cv2
    a, b = _to_frame([start, end], (frame.shape[1], frame.shape[0])).astype(int).tolist()
    cv2.line(frame, tuple(a), tuple(b), (*colour, 255), 5)


def _found(frame, crop=CROP):
    homography = agc.compute_homography(frame.shape[1], frame.shape[0])
    import cv2
    return sorted((class_id, *(round(float(v)) for v in cv2.perspectiveTransform(
        np.array([[((x1 + x2) / 2, (y1 + y2) / 2)]], np.float32), homography)[0][0]))
        for class_id, (x1, y1, x2, y2) in red_ai.find_target_rings(frame, crop, homography))


@pytest.mark.parametrize("size", [(1364, 732), (1710, 1112), (2560, 1080)])
def test_target_rings_are_found_by_colour(size):
    frame = np.full((size[1], size[0], 4), 90, np.uint8)
    for spot, colour in (((-4, 0), ORANGE), ((3, -6), VIOLET), ((4, 2), GREEN)):
        _ring(frame, spot, colour)
    _beam(frame, (-9, -9), (-4, 0), ORANGE)     # the bee's beam ends in the middle of its target
    left, top, width, height = agc.token_crop_for_capture({"width": size[0], "height": size[1]})["rect"]
    assert _found(frame, (left, top, width, height)) == [(0, 4, 2), (105, 3, -6), (128, -4, 0)]


@pytest.mark.parametrize("broken", [False, True])
def test_beams_and_filled_circles_are_not_targets(broken):
    frame = np.full((732, 1364, 4), 90, np.uint8)
    for start, end, colour in (((-8, -9), (6, 4), VIOLET), ((-7, -9), (6, 2), ORANGE), ((-4, -9), (8, 1), ORANGE)):
        _beam(frame, start, end, colour)
    if broken:      # by flames and bees in front of them
        frame[::30] = frame[1::30] = frame[2::30] = 90
        frame[:, ::40] = frame[:, 1::40] = 90
    _ring(frame, (-3, 3), GREEN, gaps=False, inner=0.0)
    assert _found(frame) == []


def test_two_targets_close_together_are_both_found():
    frame = np.full((732, 1364, 4), 90, np.uint8)
    _ring(frame, (0, 0), ORANGE)
    _ring(frame, (2, 0), ORANGE)
    assert _found(frame) == [(128, 0, 0), (128, 2, 0)]


def test_colour_replaces_the_models_guess():
    labels = {128: NEAR, 105: FAR, 79: "Fully Collected Target", 114: "Smiley"}
    detections = [((0, 0, 50, 30), 128, 0.9), ((200, 0, 240, 40), 79, 0.4), ((200, 0, 240, 40), 114, 0.8)]
    ring = ((2, 1, 48, 30), 105, 1.0)
    assert red_ai.merge_rings(detections, [ring], labels) == [detections[2], ring]


def test_find_target_rings_handles_empty_or_out_of_bounds_crop():
    frame = np.full((100, 120, 4), 90, np.uint8)
    assert red_ai.find_target_rings(frame, (200, 0, 50, 50), np.eye(3)) == []
    assert red_ai.find_target_rings(frame, (0, 0, 0, 50), np.eye(3)) == []
    assert red_ai.find_target_rings(np.empty((0, 0, 4), np.uint8), (0, 0, 10, 10), np.eye(3)) == []


def test_token_within_clear_distance_of_near_target_is_skipped():
    b = brain()
    b.observe([(NEAR, 2, 0), ("Token Link", 2.95, 0)], 1)
    assert b.choose((0, 0), 1) is None


def test_hit_target_preserves_zero_walked_timestamp():
    b = brain(precision=False)
    b.observe([(HIT, 1, 0)], 0.0)
    b.observe([(HIT, 1, 0)], 0.4)
    assert b.targets[0]["walked"] == 0.0


def triangle_brain(*seen, **options):
    b = RedBrain(preset_ranking("white")["preferred_tokens"].split(","), leash=8, triangles=True, **options)
    b.read_buffs(0, (10, 60), False, False)
    b.observe([("Triangulate Token", -3, 0), *seen], 0)
    b.arrived(Goal("token", "Triangulate Token", -3, 0), 0)
    return b


def test_a_triangle_is_stretched_over_the_mark_and_held_open():
    b = triangle_brain(("Honey Mark Station", 2, 0), ("Token Link", -2, 0), ("Token Link", 3, 1))
    goal = b.choose((-3, 0), 0)
    assert goal.kind == "stretch" and red_ai._point_to_segment((2, 0), (-3, 0), (goal.x, goal.y)) < 0.1
    b.arrived(goal, 0.4)
    kept = b.choose((goal.x, goal.y), 0.4)
    assert (kept.x, kept.y) == (3, 1)               # not the token back at the start
    b.arrived(kept, 0.5)
    assert b.choose((3, 1), 0.5) is None
    b.choose((3, 1), red_ai.TRIANGLE_SECONDS)
    assert b.triangle is None


def test_targets_come_before_a_triangle_and_red_ai_opens_none():
    assert triangle_brain((FAR, 1, 1)).choose((-3, 0), 0).kind == "target"
    b = brain()
    b.arrived(Goal("token", "Triangulate Token", -3, 0), 0)
    assert b.triangle is None


def test_a_triangle_needs_a_mark_and_never_ends_on_a_near_target():
    assert triangle_brain().triangle is None
    assert triangle_brain(("Honey Mark Station", 0, 7)).triangle is None      # too far from the start to leave it for
    for mark in ((0, 0), (-3, 0), (2, 3), (0, 5)):
        b = triangle_brain((NEAR, 2, 0), ("Honey Mark Station", *mark))
        end = b.triangle["end"]
        assert red_ai.distance(end, (2, 0)) >= red_ai.CLEAR_DISTANCE
        assert red_ai.distance(end, mark) <= red_ai.MARK_REACH["Honey Mark Station"]


@pytest.mark.parametrize("first", [0, 1])
def test_a_target_overlapping_a_hit_one_is_still_walked_to(first):
    b = brain(precision=False)
    left, right = (3, 0), (3.8, 0)
    for look in range(12):
        seen = [(HIT, *left), (NEAR, *right)]
        b.observe(seen[first:] + seen[:first], look * 0.1)
    assert len(b.targets) == 2
    goal = b.choose((0, 0), 1.2)
    assert (goal.x, goal.y) == right


def test_one_target_found_twice_on_the_same_spot_stays_one():
    b = brain(precision=False)
    for look in range(5):
        b.observe([(NEAR, 3, 0), (FAR, 3.3, 0)], look * 0.1)
    assert len(b.targets) == 1


def test_a_target_that_will_be_gone_first_is_left():
    b = brain(precision=False)
    b.speed = 8.0
    old, new = (5, 0), (0, -6)
    b.observe([(NEAR, *old)], 0)
    for now in (1, 2):
        b.observe([(NEAR, *old), (NEAR, *new)], now)
    goal = b.choose((0, 0), 2.2)
    assert (goal.x, goal.y) == old
    goal = b.choose((0, 0), 2.5)        # half a second left for five tiles
    assert (goal.x, goal.y) == new


@pytest.mark.parametrize("width", [1130, 1364, 1900])
def test_tile_distances_do_not_depend_on_the_window_width(width):
    # Roblox shows more or less at the sides, so the same pixels from the middle are the same tiles away.
    def place(window_width, dx, y):
        return agc.relative_distance(window_width / 2 + dx, y, agc.compute_homography(window_width, 732))

    for dx, y in ((-250, 520), (0, 400), (133, 300)):
        assert place(width, dx, y) == pytest.approx(place(1364, dx, y), abs=0.1)
    left, right = place(width, -200, 450)[0], place(width, 200, 450)[0]
    assert left == pytest.approx(-right, abs=0.3)


def _sprinkler_runtime(monkeypatch, spot, clock):
    """A Rose gather whose frames show one sprinkler, spot tiles from the player."""
    width, height = 1364, 732
    (x, y), = _to_frame([(spot[0], -spot[1])])
    x, y = x * agc.SPRINKLER_INPUT_WIDTH / width, y * agc.SPRINKLER_INPUT_HEIGHT / height
    supreme = next(class_id for class_id, name in agc.LABELS_SPRINKLER.items() if name == "Supreme")
    runtime = {
        "capture": {"width": width, "height": height}, "homography": agc.compute_homography(width, height),
        "sprinkler_session": object(), "field_dimensions": (2500, 1500), "field_center": (0.0, 0.0),
        "current_x": 0.0, "current_y": 0.0, "shown": [((x - 5, y - 5, x + 5, y + 5), supreme, 0.9)],
    }
    monkeypatch.setattr(agc, "_infer_sprinkler_coalesced", lambda runtime, frame: None)
    monkeypatch.setattr(agc, "decode_detections", lambda runtime, *_: runtime["shown"])
    monkeypatch.setattr(agc.time, "monotonic", lambda: clock[0])
    return runtime


def _look(runtime, recover_outside=True):
    return agc.find_sprinkler(runtime, frame=np.zeros((1, 1, 3), np.uint8), confidence_threshold=0.6,
                              max_distance=10.0, target_label="Supreme", recover_outside=recover_outside)


def test_only_a_pattern_that_asks_for_it_follows_a_sprinkler_outside_the_field(monkeypatch):
    clock = [100.0]
    runtime = _sprinkler_runtime(monkeypatch, (-10.0, 0.0), clock)
    for _ in range(10):
        assert _look(runtime, recover_outside=False) is None
        clock[0] += 2


def test_a_lost_position_is_corrected_from_the_sprinkler(monkeypatch):
    # the player stands 10 tiles right of the sprinkler, but the walks back were counted without moving it
    clock = [100.0]
    runtime = _sprinkler_runtime(monkeypatch, (-10.0, 0.0), clock)
    assert _look(runtime) is None
    clock[0] += 2
    assert _look(runtime) is None
    clock[0] += 4
    result = _look(runtime)
    assert agc.apply_sprinkler_anchor_result(runtime, result, max_passive_distance=10.0)
    assert (runtime["current_x"], runtime["current_y"]) == pytest.approx((-result[0], -result[1]))
    assert runtime["current_x"] > 9.25
    assert _look(runtime) and runtime["outside_sprinkler"] is None


def test_a_sprinkler_outside_the_field_is_ignored_while_the_own_one_is_seen(monkeypatch):
    clock = [100.0]
    runtime = _sprinkler_runtime(monkeypatch, (-10.0, 0.0), clock)
    outside = runtime["shown"]
    inside = _sprinkler_runtime(monkeypatch, (3.0, 0.0), clock)["shown"]
    for _ in range(10):
        runtime["shown"] = outside
        assert _look(runtime) is None
        clock[0] += 2
        runtime["shown"] = inside
        assert _look(runtime)
        clock[0] += 2


@pytest.mark.parametrize("color", ["red", "white"])
def test_the_pattern_scans_and_walks_without_failing(monkeypatch, color):
    """Run the pattern file itself, with only the screen, the model and the keyboard replaced."""
    import os
    import time
    from types import SimpleNamespace

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "settings", "defaults", "patterns", "red_ai_gather.py")
    with open(path, encoding="utf-8") as pattern_file:
        code = compile(pattern_file.read(), path, "exec")
    target = next(class_id for class_id, name in agc.LABELS_TOKENS.items() if name == NEAR)
    held, scans = [], []

    def start_runtime(runtime, *_args):
        runtime.update(ready=True, error="", current_x=0.0, current_y=0.0, movement_count=0, token_crop=CROP,
                       last_idle_return_time=time.time(), homography=agc.compute_homography(1364, 732),
                       token_labels=agc.LABELS_TOKENS, token_model_kind="test")

    def scan_token_frame(runtime, *_args):
        scans.append(1)
        runtime["token_frame_time"] = time.monotonic()
        return np.zeros((732, 1364, 3), np.uint8), [((400, 200, 440, 240), target, 0.9)], (0, 0, 0, 0)

    monkeypatch.setattr(agc, "start_runtime", start_runtime)
    monkeypatch.setattr(agc, "scan_token_frame", scan_token_frame)
    monkeypatch.setattr(agc, "start_scanners", lambda runtime, scan_fn, *_args, **_kwargs: scan_fn(runtime))
    monkeypatch.setattr(agc, "shutdown_runtime", lambda *_args, **_kwargs: None)
    pauses = iter([False, True] * 3)
    macro = SimpleNamespace(
        keyboard=SimpleNamespace(currentSpeed=lambda: 28, keyDown=lambda key, _pause: held.append(key),
                                 keyUp=lambda _key, _pause: None, tileWait=lambda _tiles, until: not until(),
                                 multiWalk=lambda *_args: pytest.fail("the pattern failed and used its fallback")),
        buffDetector=SimpleNamespace(screenshotBuffArea=lambda: np.zeros((45, 800, 4), np.uint8), _stripScale=lambda _strip: 1),
        robloxWindow=SimpleNamespace(multi=1), getBackpack=lambda: 0, checkPauseAndWait=lambda: next(pauses))
    delays = []
    for _gather in range(2):
        variables = {"self": macro, "math": math, "size": 1, "sizeword": "m", "width": 3,
                     "tcfbkey": "w", "afcfbkey": "s", "tclrkey": "a", "afclrkey": "d", "pattern_hive_color": color,
                     "pattern_stand_on_targets": True}
        exec(code, variables)
        runtime = macro._red_ai_gather_state
        assert (runtime["ready"], runtime["error"]) == (True, "")
        assert runtime["red_brain"].stand_on_hits == (color == "red")     # a white hive has no Flame Heat
        delays.append(runtime["red_delay"])
        variables["onGatherEnd"]()
    assert held and len(scans) == 2
    assert delays[0] is delays[1]      # what it learned is kept for the next gather


def _run(pace, real, read=31.9, start=0.0, blocked=False):
    """Walk right for a second and a half, going by a movespeed of read, while the player really goes at real."""
    things = [("Honey", 4.0, 2.0), ("Honey", 9.0, -3.0), ("Focus", 12.0, 1.0), (NEAR, 15.0, 4.0)]
    for tick in range(150):
        pace.step(start + tick / 100, read / 400, 0.0, read)
        if tick % 12 == 11:
            x = 0 if blocked else (tick + 1) * real / 400
            pace.learn(start + tick / 100, [(name, tx - x, ty) for name, tx, ty in things])


def test_the_real_pace_is_learned_when_haste_is_misread():
    pace = red_ai.WalkPace()
    _run(pace, 58)          # ten stacks of haste, read as one
    assert pace.scale(31.9) == pytest.approx(58 / 31.9, abs=0.06)
    assert pace.scale(58) == 1      # a reading that is right is left alone
    _run(pace, 58, read=58, start=5.0)
    assert pace.scale(58) == 1
    for start in range(10, 40, 5):      # the stacks run out
        _run(pace, 31.9, start=start)
    assert pace.scale(31.9) == pytest.approx(1, abs=0.06)


def test_a_buff_that_is_never_read_counts_at_a_new_movespeed_too():
    """With Super Smoothie missed, the player goes 1.25 times as far at every haste count."""
    pace = red_ai.WalkPace()
    _run(pace, 58 * 1.25, read=58)
    assert pace.scale(52.2) == 1        # so far it could be a misread haste count
    _run(pace, 66 * 1.25, read=66, start=5.0)
    assert pace.scale(52.2) == pytest.approx(1.25, abs=0.06)
    for start in range(10, 40, 5):      # it runs out
        for read in (52.2, 58, 66):
            _run(pace, read, read=read, start=start + read / 100)
    assert pace.scale(63.8) == pytest.approx(1, abs=0.06)


def test_a_wall_does_not_change_the_pace():
    pace = red_ai.WalkPace()
    _run(pace, 58, blocked=True)
    assert pace.scale(31.9) == 1


def test_a_walk_is_as_long_as_the_real_pace_needs(pattern, monkeypatch):
    from types import SimpleNamespace
    clock, asked, learned = [100.0], [], []
    monkeypatch.setattr("time.perf_counter", lambda: clock[0])

    def tile_wait(tiles, until):
        """Like the keyboard's: holds the keys for this many tiles at the movespeed read."""
        asked.append(tiles)
        for _ in range(round(tiles * 4 / 32 * 100)):
            clock[0] += 0.01
            if until():
                return False
            if learned:
                runtime["red_pace"].scales[32] = learned.pop()
        return True

    keyboard = SimpleNamespace(currentSpeed=lambda: 32, keyDown=lambda *_args: None, keyUp=lambda *_args: None, tileWait=tile_wait)
    pattern.variables["self"].keyboard = keyboard
    pattern.variables["is_stopped"] = lambda: False
    runtime = pattern.runtime
    runtime["red_pace"].scales[32] = 2.0
    assert pattern.variables["_walk"](runtime, (8.0, 0.0), lambda: False)
    assert asked == [3.0] and runtime["current_x"] == pytest.approx(8.0)
    # learned on the way: the rest is planned again instead of running past
    runtime["red_pace"].scales.clear()
    learned.append(1.8)
    assert not pattern.variables["_walk"](runtime, (16.0, 0.0), lambda: False)
    assert runtime["current_x"] < 9


def test_a_big_correction_needs_two_looks_that_agree():
    def confirm(*looks):
        left = iter(looks)
        return red_ai.confirmed_shift(lambda: next(left), lambda: None)

    assert confirm((1.0, 1.0)) == (1.0, 1.0)
    assert confirm(None) is None
    # something else taken for the sprinkler in one frame, and the real one in the next
    assert confirm((6.0, -4.0), None, None, None) is None
    assert confirm((6.0, -4.0), (0.2, 0.1), None, (0.1, 0.1)) is None
    # the player really is somewhere else
    assert confirm((6.0, -4.0), None, (6.3, -4.2)) == (6.3, -4.2)


PRACTICE = "Target Practice Token"
ROSE = agc.field_bounds((31, 20), (0, 0), 2)
ROSE_TOKENS = agc.token_area((31, 20), (0, 0))


def field_brain(precision, leash=6, ignored=(), star=False):
    made = RedBrain(RED_ORDER, ignored, leash, ROSE, token_area=ROSE_TOKENS)
    made.read_buffs(0, (10, 60) if precision else None, star, False)
    return made


def test_a_far_target_practice_token_is_fetched_only_while_precision_is_needed():
    seen = [("Token Link", 1, 1), (PRACTICE, -7, 12)]
    red = field_brain(False)
    red.observe(seen, 0)
    assert red.choose((0, 0), 0) == Goal("token", PRACTICE, -7, 12)
    for other in (field_brain(True), field_brain(False, ignored={PRACTICE})):
        other.observe(seen, 0)
        assert other.choose((0, 0), 0) == Goal("token", "Token Link", 1, 1)
    past_the_edge = field_brain(False)
    past_the_edge.observe([(PRACTICE, 14.5, 0)], 0)
    assert past_the_edge.choose((0, 0), 0) is None or past_the_edge.choose((0, 0), 0).kind != "token"


def test_a_target_practice_token_by_the_edge_is_fetched_without_leaving_the_flowers():
    # far tokens look further away than they are, so one on the last flowers seems to be past them
    red = field_brain(False)
    red.observe([(PRACTICE, 12.4, 5)], 0)
    goal = red.choose((0, 0), 0)
    assert goal.kind == "token" and goal.y == 5 and 8.5 < goal.x < 9.77
    red.arrived(goal, 1)
    red.observe([(PRACTICE, 12.4, 5)], 3)       # not picked up: something else comes first now
    goal = red.choose((8, 5), 3)
    assert goal is None or goal.kind != "token"


def test_a_target_close_by_is_not_left_for_the_one_being_walked_to():
    red = field_brain(False)
    red.speed = 7.0
    red.observe([("Unactivated Target", 6, -6)], 0)
    current = red.choose((0, 0), 0)
    red.observe([("Unactivated Target", 6, -6), ("Precise Mark Target", -2, -3)], 0.4)
    red.observe([("Unactivated Target", 6, -6), ("Precise Mark Target", -2, -3)], 0.5)
    assert red.choose((0, -1), 0.5, current) == Goal("target", "far", -2, -3)


def test_the_route_reaches_as_many_targets_as_it_can():
    red = field_brain(False)
    red.speed = 8.0
    red.observe([("Unactivated Target", 0, 9)], 0)
    red.observe([("Unactivated Target", 0, 9), ("Unactivated Target", 0, -4)], 1.4)
    red.observe([("Unactivated Target", 0, 9), ("Unactivated Target", 0, -4)], 1.5)
    # the close one is still there after the far one, but not the other way round
    assert red.choose((0, 0), 1.5)[2:] == (0, 9)


def test_the_player_waits_for_the_rest_of_a_set_instead_of_turning_around():
    def after_a_hit(now, precision=None, kind=NEAR, at=(2, 0), others=()):
        b = field_brain(precision)
        for look in range(5):
            b.observe([(kind, *at), *others, ("Haste Token", 0, 0)], look * 0.1)
        b.arrived(Goal("target", "far" if kind == FAR else "near", *at), 0.4)
        while look * 0.1 < now:
            look += 1
            b.observe([(HIT, *at), ("Haste Token", 0, 0)], look * 0.1)
        return b, b.choose(at, now)

    b, goal = after_a_hit(0.8)
    assert goal is None
    b.observe([(HIT, 2, 0), (NEAR, 5, 0)], 0.9)
    assert b.choose((2, 0), 0.9).kind == "target"
    assert after_a_hit(1.3)[1].kind == "token"      # it isn't coming
    assert after_a_hit(0.8, at=(7, 0))[1] is not None     # from the edge the next one can be too far
    # all three were seen, or only the far one was wanted
    b, _ = after_a_hit(0.5, others=[(NEAR, 4, 3), (FAR, 0, 3)])
    b.arrived(Goal("target", "near", 4, 3), 0.6)
    b.arrived(Goal("target", "far", 0, 3), 0.7)
    assert b.choose((0, 3), 0.8).kind == "token"
    assert after_a_hit(0.8, precision=(10, 60), kind=FAR)[1].kind == "token"


def test_targets_come_before_the_next_target_practice_token():
    red = field_brain(False)
    red.observe([(PRACTICE, 1, 0), *SET], 0)
    assert red.choose((0, 0), 0).kind == "target"


def test_a_target_practice_token_off_the_screen_is_remembered():
    red = field_brain(False)
    red.observe([(PRACTICE, -7, 12), ("Token Link", -6, 12)], 0)
    for now in (1, 2, 3):
        red.observe([], now, lambda _x, y: y < 5)
    assert red.choose((0, 0), 3) == Goal("token", PRACTICE, -7, 12)
    red.observe([], 3.5, lambda *_spot: True)       # looked there, and it is gone
    red.observe([], 4.5, lambda *_spot: True)
    assert not red.tokens


def test_the_middle_is_where_a_new_set_is_waited_for():
    red = field_brain(False)
    red.observe([(PRACTICE, -7, 12), ("Token Link", -6, 11)], 0)
    red.arrived(Goal("token", PRACTICE, -7, 12), 0)
    assert red.choose((-7, 12), 0.1) == Goal("stay", "", 0, 0)
    red.observe(SET, 0.5)
    assert red.choose((-5, 8), 0.5).kind == "target"
    # no targets showed up, so the wait ends
    late = field_brain(False)
    late.arrived(Goal("token", PRACTICE, -7, 12), 0)
    late.observe([("Token Link", -2, 5)], red_ai.PRACTICE_WAIT + 0.1)
    assert late.choose((-7, 12), red_ai.PRACTICE_WAIT + 0.1).kind == "token"
    # with Precision safe there is nothing to wait for
    safe = field_brain(True)
    safe.arrived(Goal("token", PRACTICE, -7, 12), 0)
    assert safe.practice_until < 0


def test_a_wide_gather_does_not_leave_marks_or_a_star_for_the_far_side():
    red = field_brain(True, leash=17)
    red.observe([("Token Link", 0, 12)], 0)
    assert red.choose((0, 0), 0).kind == "token"
    in_mark = field_brain(True, leash=17)
    for now in (0, 0.1, 0.2):
        in_mark.observe([("Precise Mark Station", 0, 0), ("Token Link", 0, 12)], now)
    goal = in_mark.choose((0, 0), 0.2)
    assert goal is None or goal.kind != "token"
    in_star = field_brain(True, leash=17, star=True)
    for now in (0, 0.1, 0.2):
        in_star.observe([("Precise Mark Station", 0, 12)], now)
    goal = in_star.choose((0, 0), 0.2)
    assert goal is None or goal.kind != "mark"


def test_the_sprinkler_is_searched_for_once_it_should_have_been_seen():
    watch = red_ai.SprinklerWatch()
    assert not any(watch.looked(now, False, True) for now in range(20))      # none was placed
    assert not watch.looked(20, True, True)
    assert not watch.due(21, False) and watch.due(21, True) and watch.due(24, False)
    # effects can hide it for four seconds
    assert not watch.looked(24, False, True)
    assert not watch.looked(28, False, True)
    assert [watch.looked(now, False, True) for now in (29, 31, 33, 35)] == [True, True, True, False]
    assert not watch.looked(40, True, True)
    # it isn't in view from there, so not seeing it says nothing
    assert not any(watch.looked(now, False, False) for now in range(41, 60))


def test_searching_comes_after_targets_and_before_tokens():
    red = brain()
    red.observe([("Token Link", 1, 1)], 0.0)
    red.search_back((2, 3))
    goal = red.choose((2, 3), 0.1)
    assert goal == Goal("search", "", 2, 3 - red_ai.SEARCH_STEP)
    red.arrived(goal, 1.0)
    assert red.choose((2, -1), 1.0).kind == "token"
    filling = brain(precision=False)
    filling.observe(SET, 0.0)
    filling.search_back((0, 0))
    assert filling.choose((0, 0), 0.1).kind == "target"


@pytest.mark.parametrize("triangles", [False, True])
@pytest.mark.parametrize("flowers, center, start", [
    ((21, 27), (0, 0), (0, 0)),         # Pepper, from its middle
    ((21, 27), (0, 6), (0, 0)),         # a gather started near its camera side
    ((21, 27), (0, 0), (0, -8.5)),      # already next to the edge
    ((21, 27), (0, 0), (13, -12)),      # tracked past a corner
])
def test_searching_never_leaves_the_flowers(flowers, center, start, triangles):
    area = agc.token_area(flowers, center)
    made = RedBrain(RED_ORDER, (), 17, agc.field_bounds(flowers, center, 2), token_area=area, triangles=triangles)
    made.read_buffs(0, (10, 60), False, False)
    at = start
    for step in range(red_ai.SEARCH_STEPS):
        made.search_back(at)
        if made.search is None:
            break
        goal = made.choose(at, step)
        assert goal == Goal("search", "", *made.search)
        assert goal.y < at[1] and agc.in_area(area, goal.x, goal.y)
        at = goal.x, goal.y
        made.arrived(goal, step)
    made.search_back((at[0], min(at[1], area[1])))
    assert made.search is None          # at the edge there is nowhere left to go


def test_searching_keeps_to_the_leash_where_the_fields_edges_are_unknown():
    red = brain()                       # a leash of 8 tiles
    red.search_back((0, -6))
    assert red.search == (0, -8)
    for spot in ((0, -8), (0, -11), (9, 0)):
        red.search_back(spot)
        assert red.search is None


def test_a_correction_moves_everything_placed_from_the_old_position():
    red = brain()
    red.observe([(NEAR, 2, 0), ("Token Link", 1, 1), ("Precise Mark", 3, 3)], 0.0)
    red.taken.append(("Focus", 4, 4, 0.0))
    red.shift(1.5, -2)
    assert [(item["x"], item["y"]) for item in red.targets + red.tokens + red.marks] == [(3.5, -2), (2.5, -1), (4.5, 1)]
    assert red.taken[0][1:3] == (5.5, 2)
    red.triangle = {"start": (0, 0), "mark": (3, 3), "end": (4, 4), "until": 3.0, "reached": False}
    red.shift(1, 1)
    assert [red.triangle[corner] for corner in ("start", "mark", "end")] == [(1, 1), (4, 4), (5, 5)]


@pytest.fixture
def pattern(monkeypatch):
    """The pattern file's own functions, on a gather with the sprinkler at the start."""
    import os
    import time
    from collections import deque
    from types import SimpleNamespace

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "settings", "defaults", "patterns", "red_ai_gather.py")
    with open(path, encoding="utf-8") as pattern_file:
        code = compile(pattern_file.read(), path, "exec")
    variables = {"self": SimpleNamespace(), "math": math, "size": 1, "sizeword": "m", "width": 3, "tcfbkey": "w",
                 "afcfbkey": "s", "tclrkey": "a", "afclrkey": "d", "pattern_ai_warmup_only": True}
    monkeypatch.setattr(agc, "start_runtime", lambda runtime, *_args: runtime.update(ready=True, error=""))
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    exec(code, variables)
    runtime = variables["self"]._red_ai_gather_state
    now = time.monotonic()
    runtime.update(current_x=2.0, current_y=0.0, movement_count=10, last_idle_return_time=0.0, token_crop=CROP,
                   homography=agc.compute_homography(1364, 732), red_brain=brain(), red_goal=Goal("token", "Focus", 3, 1),
                   red_path=deque([(now - 60, 2.0, 0.0)]), red_delay=SimpleNamespace(seconds=0.0),
                   red_pace=red_ai.WalkPace(),
                   red_sprinkler=red_ai.SprinklerWatch())
    looks, frame_ids = [], itertools.count(1)
    monkeypatch.setattr(agc, "get_latest_frame",
                        lambda _runtime, copy: (np.zeros((1, 1, 3), np.uint8), next(frame_ids), time.monotonic()))

    def find_sprinkler(_runtime, _frame, **_settings):
        spot = looks.pop(0) if looks else None
        if not spot:
            return None
        # its foot is on the spot, and its middle further up the screen
        (x, foot), = _to_frame([(spot[0], -spot[1])])
        tx, ty = agc.relative_distance(x, foot - 40, runtime["homography"])
        return tx, ty, math.hypot(tx, ty), "Supreme", spot[2], (x - 20, foot - 80, x + 20, foot)

    monkeypatch.setattr(agc, "find_sprinkler", find_sprinkler)
    return SimpleNamespace(run=lambda: variables["_recalibrate"](runtime), variables=variables, scan=lambda: variables["_scan_once"](runtime),
                           runtime=runtime, looks=looks)


def test_one_false_sprinkler_does_not_move_the_player(pattern):
    pattern.looks[:] = [(3.0, 5.0, 0.9)]
    path = pattern.runtime["red_path"]
    pattern.run()
    assert (pattern.runtime["current_x"], pattern.runtime["current_y"]) == (2.0, 0.0)
    assert pattern.runtime["red_path"] is path


def test_a_confirmed_sprinkler_corrects_the_player_and_the_plan(pattern):
    pattern.looks[:] = [(-6.0, 5.0, 0.9), (-6.1, 5.0, 0.8)]
    path = pattern.runtime["red_path"]
    pattern.run()
    runtime = pattern.runtime
    assert (runtime["current_x"], runtime["current_y"]) == pytest.approx((6.1, -5.0))
    assert runtime["red_goal"][2:] == pytest.approx((7.1, -4.0))
    # a scan that started before this must be able to tell
    assert runtime["red_path"] is not path and runtime["red_path"][0][1:] == pytest.approx((6.1, -5.0))
    assert runtime["movement_count"] == 0


@pytest.mark.parametrize("age, frame_id", [(20.0, None), (0.0, 7)], ids=["expired", "the-same-one-twice"])
def test_an_old_or_repeated_picture_does_not_move_the_player(pattern, monkeypatch, age, frame_id):
    import time
    ids = itertools.count(1)
    monkeypatch.setattr(agc, "get_latest_frame", lambda _runtime, copy: (
        np.zeros((1, 1, 3), np.uint8), frame_id or next(ids), time.monotonic() - age))
    runtime = pattern.runtime
    runtime["red_sprinkler"].looked(0, True, True)
    for _ in range(8):
        runtime["last_idle_return_time"] = 0.0
        if runtime["red_sprinkler"].missing_since is not None:
            runtime["red_sprinkler"].missing_since -= 1.5
        pattern.looks[:] = [(-6.0, 5.0, 0.9)] * 4
        pattern.run()
    assert (runtime["current_x"], runtime["current_y"]) == (2.0, 0.0)
    if age:     # a stalled capture doesn't make the sprinkler missing
        assert runtime["red_brain"].search is None


def _ring_pictures(pattern, monkeypatch, spot):
    """Scans get a picture of one target, taken whenever the test says."""
    frame = np.full((732, 1364, 4), 90, np.uint8)
    _ring(frame, spot, VIOLET)
    taken = [0.0]

    def scan_token_frame(runtime, *_args):
        runtime["token_frame_time"] = taken[0]
        return frame, [], (0, 0, 0, 0)
    monkeypatch.setattr(agc, "scan_token_frame", scan_token_frame)
    pattern.runtime.update(token_labels=agc.LABELS_TOKENS, red_delay=red_ai.FrameDelay())
    return taken


def test_the_same_picture_is_not_a_second_sighting(pattern, monkeypatch):
    import time
    taken = _ring_pictures(pattern, monkeypatch, (3.0, 2.0))
    brain = pattern.runtime["red_brain"]
    taken[0] = time.monotonic()
    pattern.scan()
    pattern.scan()
    assert [t["sightings"] for t in brain.targets] == [1]
    taken[0] += 0.04      # the next one counts
    pattern.scan()
    assert [t["sightings"] for t in brain.targets] == [2]


def test_a_stalled_capture_stops_the_walking(pattern, monkeypatch):
    import time
    taken = _ring_pictures(pattern, monkeypatch, (3.0, 2.0))
    brain = pattern.runtime["red_brain"]
    brain.observe([("Token Link", 1, 1), ("Precise Mark Station", 3, 3)], time.monotonic())
    brain.search_back((0, 0))
    version = brain.version
    taken[0] = time.monotonic() - 20
    pattern.scan()
    assert (brain.targets, brain.tokens, brain.marks, brain.search) == ([], [], [], None)
    assert brain.version > version      # so a walk under way is planned again


def test_a_correction_allows_for_the_age_of_the_picture(pattern):
    import time
    now = time.monotonic()
    runtime = pattern.runtime
    runtime["red_delay"].seconds = 0.5
    runtime["red_path"].extend([(now - 0.4, 2.0, 0.0), (now - 0.1, 4.0, 0.0)])
    runtime["current_x"] = 4.0
    pattern.looks[:] = [(-2.0, 0.0, 0.9)]      # where the sprinkler was before the last walk
    pattern.run()
    assert runtime["current_x"] == pytest.approx(4.0)


def test_a_covered_sprinkler_is_not_searched_for(pattern):
    runtime = pattern.runtime
    for weak in (True, False):
        for _ in range(8):
            runtime["last_idle_return_time"] = 0.0
            if runtime["red_sprinkler"].missing_since is not None:
                runtime["red_sprinkler"].missing_since -= 1.5
            pattern.looks[:] = [(-2.0, 0.0, 0.4)] if weak else []
            pattern.run()
        assert (runtime["red_brain"].search is None) == weak
    assert (runtime["current_x"], runtime["current_y"]) == (2.0, 0.0)


@pytest.mark.parametrize("spot", [(-1.0, 7.6), (12.5, 4.0)])
def test_a_target_outside_the_area_the_model_sees_is_found(pattern, monkeypatch, spot):
    import time
    frame = np.full((732, 1364, 4), 90, np.uint8)
    _ring(frame, spot, VIOLET)
    x, y = _to_frame([spot])[0]
    left, top, width, height = CROP
    assert x > left + width or y > top + height
    monkeypatch.setattr(agc, "scan_token_frame", lambda *_args: (frame, [], (0, 0, 0, 0)))
    runtime = pattern.runtime
    runtime.update(token_labels=agc.LABELS_TOKENS, token_frame_time=time.monotonic(), red_delay=red_ai.FrameDelay())
    pattern.scan()
    target, = runtime["red_brain"].targets
    assert target["kind"] == "far"
    assert (target["x"] - 2.0, target["y"]) == pytest.approx((spot[0], -spot[1]), abs=0.5)


def test_a_target_seen_mid_walk_is_placed_where_the_player_was(pattern, monkeypatch):
    """The capture stamps the frame and the walk stamps the path. They have to use the same clock."""
    import time
    spot = (3.0, 2.0)
    frame = np.full((732, 1364, 4), 90, np.uint8)
    _ring(frame, spot, VIOLET)
    runtime = pattern.runtime
    runtime.update(ready=True, token_labels=agc.LABELS_TOKENS, red_delay=red_ai.FrameDelay())
    runtime["red_delay"].seconds = 0.0
    agc.init_frame_mailbox(runtime)
    agc.publish_frame(runtime, frame)
    monkeypatch.setattr(agc, "preprocess_token_frame", lambda _runtime, image: image)
    monkeypatch.setattr(agc, "run_model", lambda *_args: None)
    monkeypatch.setattr(agc, "decode_detections", lambda *_args: [])
    taken = runtime["latest_frame_time"]
    # the frame was taken at x = 2, and the player has walked on to x = 8 since
    runtime["red_path"].extend([(taken - 0.5, 2.0, 0.0), (taken, 2.0, 0.0), (taken + 0.5, 8.0, 0.0)])
    runtime["current_x"] = 8.0
    pattern.scan()
    target, = runtime["red_brain"].targets
    assert (target["x"] - 2.0, target["y"]) == pytest.approx((spot[0], -spot[1]), abs=0.5)
    assert target["born"] <= time.monotonic()


def test_the_player_walks_back_to_the_start_after_a_gather(pattern):
    from types import SimpleNamespace
    runtime = pattern.runtime
    runtime.update(current_x=3.0, current_y=-5.0)
    pattern.variables["onGatherEnd"]()
    pressed, walks = [], []
    keyboard = SimpleNamespace(keyDown=lambda key, _pause: pressed.append(key), keyUp=lambda _key, _pause: None,
                               tileWait=lambda tiles, **_options: walks.append(tiles))
    # 3 tiles right and 5 back from the start, so left and forward
    assert agc.return_to_sprinkler(runtime, keyboard, "w", "s", "a", "d")
    assert pressed == ["w", "a", "w"]
    assert walks == pytest.approx([3 * math.sqrt(2), 2.0])
    assert runtime["red_brain"] is None and (runtime["current_x"], runtime["current_y"]) == (0.0, 0.0)


def test_the_position_is_measured_from_the_foot_of_the_sprinkler(pattern):
    runtime = pattern.runtime
    pattern.looks[:] = [(-2.5, -1.0, 0.9)]
    pattern.run()
    assert (runtime["current_x"], runtime["current_y"]) == pytest.approx((2.5, 1.0), abs=0.05)


def test_the_player_does_not_stop_for_a_look_while_a_target_waits(pattern, monkeypatch):
    checks, clock = [], [100.0]
    monkeypatch.setattr("time.monotonic", lambda: clock[0])
    pattern.variables["_read_buffs"] = lambda _runtime: checks.append(clock[0])
    pattern.variables["_recalibrate"] = lambda _runtime: None
    runtime = pattern.runtime
    runtime.update(red_brain=brain(precision=False, now=100), red_checked_at=-math.inf)

    def check_up(seen=()):
        runtime["red_brain"].observe(seen, clock[0])
        pattern.variables["_check_up"](runtime)
        return len(checks)
    assert check_up([(NEAR, 4, 0)]) == 1     # never done yet
    clock[0] = 101
    assert check_up([(NEAR, 4, 0)]) == 1
    clock[0] = 104.5
    assert check_up([(NEAR, 0, 5)]) == 2     # sets follow each other, and the buffs can't wait forever
    clock[0] = 109
    assert check_up() == 3
    clock[0] = 110
    assert check_up() == 4


def test_a_target_that_shows_up_cuts_the_look_at_the_sprinkler_short(pattern):
    import time
    runtime = pattern.runtime
    runtime["red_brain"] = brain(precision=False, now=time.monotonic())
    find = agc.find_sprinkler

    def target_shows_up(*args, **settings):
        runtime["red_brain"].observe([(NEAR, 4, 0)], time.monotonic())
        return find(*args, **settings)
    agc.find_sprinkler = target_shows_up    # the fixture's monkeypatch puts the real one back
    different = [(-6.0, 5.0, 0.9), (3.0, 3.0, 0.9), (0.0, 7.0, 0.9), (-7.0, -2.0, 0.9)]
    pattern.looks[:] = different
    pattern.run()
    assert len(pattern.looks) == 2          # one look and one to confirm it
    assert (runtime["current_x"], runtime["current_y"]) == (2.0, 0.0)
    # a correction two looks agree on still happens
    runtime["last_idle_return_time"] = 0.0
    pattern.looks[:] = [(-6.0, 5.0, 0.9), (-6.1, 5.0, 0.8)]
    pattern.run()
    assert runtime["current_x"] == pytest.approx(6.1)


def test_a_target_that_shows_up_during_the_buff_check_comes_before_the_sprinkler(pattern):
    import time
    runtime = pattern.runtime
    runtime["red_brain"] = brain(precision=False, now=time.monotonic())
    pattern.looks[:] = [(-2.0, 0.0, 0.9)] * 2
    runtime["last_idle_return_time"] = time.time() - 2
    runtime["red_brain"].observe([(NEAR, 4, 0)], time.monotonic())
    pattern.run()
    assert len(pattern.looks) == 2
    runtime["last_idle_return_time"] = time.time() - 5      # too long ago to trust the position
    pattern.run()
    assert len(pattern.looks) == 1


def test_the_precision_number_is_not_read_while_a_target_waits(pattern, monkeypatch):
    import time
    from types import SimpleNamespace
    runtime, reads = pattern.runtime, []
    runtime["red_brain"] = brain(precision=False, now=time.monotonic())
    owner = pattern.variables["self"]
    owner.robloxWindow = SimpleNamespace(multi=2)
    owner.buffDetector = SimpleNamespace(getBuffQuantityFromDetectedRect=lambda *_args, **_kwargs: reads.append(1) or "5",
                                         _stripScale=lambda _strip: 2)
    monkeypatch.setattr(red_ai, "find_precision", lambda *_args: (0, 0.5))
    runtime["red_brain"].observe([(NEAR, 4, 0)], time.monotonic())
    assert pattern.variables["_read_precision"](runtime, None) == (0, 30.0) and not reads
    runtime["red_brain"].targets.clear()
    assert pattern.variables["_read_precision"](runtime, None) == (5, 30.0) and reads


def test_something_that_looks_like_a_target_for_a_moment_is_not_followed():
    red = brain(precision=False)
    red.observe([(NEAR, 4, 2)], 0.0)
    assert red.choose((0, 0), 0.0).kind == "target"     # no time is lost on a real one
    red.observe([], 0.07)
    assert red.choose((0, 0), 0.07) is None
    red.observe([(NEAR, 4, 2)], 0.14)                   # a second look, and it is one after all
    assert red.choose((0, 0), 0.14).kind == "target"
    red.observe([], 0.21)
    assert red.choose((0, 0), 0.21).kind == "target"
    red.observe([], 0.28)
    assert red.choose((0, 0), 0.28) is None


def test_a_target_seen_often_is_kept_while_flames_cover_it():
    red = brain(precision=False)
    for look in range(4):
        red.observe([(NEAR, 4, 2)], look * 0.07)
    for look in range(4, 15):
        red.observe([], look * 0.07)
        assert red.choose((0, 0), look * 0.07).kind == "target"


def test_a_target_the_camera_moved_off_is_not_taken_for_a_mistake():
    red = brain(precision=False)
    red.observe([(NEAR, 4, 2)], 0.0)
    for look in range(1, 10):
        red.observe([], look * 0.1, in_view=lambda _x, _y: False)
    assert red.choose((0, 0), 0.9).kind == "target"
    # outside what the model sees, but where rings are searched
    red.observe([], 1.0, in_view=lambda _x, _y: False, in_frame=lambda _x, _y: True)
    assert red.choose((0, 0), 1.0) is None


def test_a_wobbling_target_does_not_turn_the_walk_around():
    b = brain(precision=False)
    ahead, turns, goal = [], 0, None
    for step in range(20):
        now = step * .07
        b.observe([(FAR, 6, .45 * (-1) ** step), ("Token Link", -3, .3 * (-1) ** step)], now)
        new = b.choose((0, 0), now, goal)
        turns += goal is not None and not red_ai.same_goal(goal, new)
        goal = new
        ahead.append(goal.y)
    assert goal.kind == "target" and turns <= 1
    assert max(map(abs, ahead[4:])) < .3
    assert abs(b.tokens[0]["y"]) < .2


def test_a_spot_follows_the_tracked_position_when_that_drifts():
    b = brain(precision=False)
    for step in range(20):
        b.observe([(FAR, 6 + step * .04, 0)], step * .07)
    assert abs(b.targets[0]["x"] - 6.76) < .15


@pytest.mark.parametrize("scale, display", [(1, 1), (2, 2), (1, 2), (2, 1)])
def test_precision_stacks_are_read_with_the_real_buff_reader(pattern, monkeypatch, scale, display):
    """The reader is given what it needs. A stand-in for it once hid that it wasn't, and Red AI crashed at its first Precision."""
    import time
    from types import SimpleNamespace
    from modules.reports.buffs import BuffDetector
    # the game can be on a screen with another scale than the main one
    window = SimpleNamespace(isRetina=display == 2, multi=display, display_type="retina")
    detector = BuffDetector(window)
    crops = []
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda image, *_args, **_kwargs: crops.append(image) or "6")
    pattern.runtime["red_brain"] = brain(precision=False, now=time.monotonic())
    pattern.variables["self"].robloxWindow = window
    pattern.variables["self"].buffDetector = detector
    strip = buff_bar("stinger", "precision0.5", "dark heat", scale=scale)
    stacks, left = pattern.variables["_read_precision"](pattern.runtime, strip)
    assert stacks == 6 and left == pytest.approx(30, abs=2)
    tile = strip[-crops[0].shape[0]:, 38 * scale:76 * scale]
    np.testing.assert_array_equal(crops[0][:, :38 * scale], tile)


def test_a_sprinkler_too_far_off_to_find_is_not_missing(pattern):
    runtime = pattern.runtime
    runtime["red_sprinkler"].looked(0, True, True)
    runtime.update(current_x=0.0, current_y=-9.5)       # it is straight up the screen, in view
    for _ in range(8):
        runtime["last_idle_return_time"] = 0.0
        if runtime["red_sprinkler"].missing_since is not None:
            runtime["red_sprinkler"].missing_since -= 1.5
        pattern.run()
    assert runtime["red_brain"].search is None


@pytest.mark.parametrize("name", ["Smiley", "Duped Focus"])
@pytest.mark.parametrize("spot", [(0.0, 0.0), (4.0, 3.0), (-5.0, -2.0)])
def test_a_duped_token_is_placed_under_where_it_floats(pattern, name, spot):
    runtime = pattern.runtime
    width, height = 1364, 732
    runtime["capture"] = {"width": width, "height": height}
    # what the camera shows of a point that high above the spot
    focal, pitch = 0.714 * height, math.radians(33.57)
    ahead, drop = spot[1] + 12.55, 9.30 - red_ai.HOVER_HEIGHT
    depth = ahead * math.cos(pitch) + drop * math.sin(pitch)
    x = width / 2 + focal * spot[0] / depth
    y = height / 2 + focal * (drop * math.cos(pitch) - ahead * math.sin(pitch)) / depth
    box = agc.capture_box_to_model(runtime, (x - 10, y - 10, x + 10, y + 10))
    assert pattern.variables["_ground_offset"](runtime, name, box) == pytest.approx(spot, abs=0.1)
    # read as a token by the ground, it is somewhere else entirely
    assert math.dist(pattern.variables["_ground_offset"](runtime, "Focus", box), spot) > 4


def test_a_duped_token_is_stood_under_until_it_counts():
    b, token = brain(), ("Smiley", 2, 0)
    b.observe([token], 0)
    goal = b.choose((0, 0), 0)
    assert goal == Goal("token", "Smiley", 2, 0)
    b.arrived(goal, 0)
    for step in range(1, 13):
        b.observe([token], step * 0.1)
        assert b.choose((2, 0), step * 0.1) is None
    # one that is still there after that isn't tried over and over
    b.observe([token], 1.4)
    b.choose((2, 0), 1.4)
    b.observe([token], 1.5)
    after = b.choose((2, 0), 1.5)
    assert after is None or after.kind != "token"


def test_a_target_comes_before_standing_under_a_duped_token():
    b = brain(precision=False)
    b.observe([("Smiley", 2, 0)], 0)
    b.arrived(b.choose((0, 0), 0), 0)
    b.observe([("Smiley", 2, 0), (NEAR, 4, 2)], 0.1)
    assert b.choose((2, 0), 0.1).kind == "target"


def test_the_player_leaves_once_a_duped_token_is_gone():
    b = brain()
    b.observe([("Smiley", 2, 0), ("Token Link", 4, 0)], 0)
    b.arrived(Goal("token", "Smiley", 2, 0), 0)
    assert b.choose((2, 0), 0.1) is None
    b.observe([("Token Link", 4, 0)], 1.1)
    assert b.choose((2, 0), 1.1) == Goal("token", "Token Link", 4, 0)


def test_a_duped_triangulate_opens_its_triangle_after_the_stand():
    b = brain()
    b.triangles = True
    seen = [("Duped Triangulate Token", -3, 0), ("Precise Mark Station", 0, 0)]
    b.observe(seen, 0)
    b.arrived(Goal("token", "Duped Triangulate Token", -3, 0), 0)
    assert b.choose((-3, 0), 0.1) is None and b.triangle is None
    b.observe(seen, 1.35)
    assert b.choose((-3, 0), 1.35).kind == "stretch"
