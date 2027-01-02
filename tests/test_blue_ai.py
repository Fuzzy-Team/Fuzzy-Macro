import json
import math
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.misc import ai_gather_common as agc, balloons, bubbles
from modules.reports.buffs import BuffDetector
from modules.screen import overlay
from test_ai_gather_tracking import _load_fuzzy_pattern

EMPTY, FILLED, FULL, GRASS = (31, 109, 14), (134, 255, 65), (32, 23, 232), (70, 150, 50)
IDS = {name: class_id for class_id, name in agc.LABELS_TOKENS.items()}


def pixel(right, forward, up, width, height):
    """Where the gather camera shows a point, and how far off it is."""
    back, below = forward + balloons._CAMERA_BACK, balloons._CAMERA_UP - up
    depth = back * math.cos(balloons._PITCH) + below * math.sin(balloons._PITCH)
    down = below * math.cos(balloons._PITCH) - back * math.sin(balloons._PITCH)
    focal = balloons._FOCAL * height
    return width / 2 + right / depth * focal, height / 2 + down / depth * focal, depth


def picture(spots, width=1920, height=1080, up=5.5, text=True, filled=0.1):
    frame = np.full((height, width, 4), (*GRASS, 255), np.uint8)
    for right, forward in sorted(spots, key=lambda spot: -spot[1]):
        x, y, depth = pixel(right, forward, up, width, height)
        w = balloons._BAR_TILES * balloons._FOCAL * height / depth
        left, top, bar_right, bottom = (round(v) for v in (x - w / 2, y - w / 9, x + w / 2, y + w / 9))
        cv2.rectangle(frame, (left, top), (bar_right - 1, bottom - 1), (*EMPTY, 255), -1)
        color = [round(a + (b - a) * filled ** 2) for a, b in zip(FILLED, FULL)]
        cv2.rectangle(frame, (left, top), (round(left + w * filled), bottom - 1), (*color, 255), -1)
        if text:
            cv2.rectangle(frame, (round(x - w / 4), round(y - w / 30)), (round(x + w / 4), round(y + w / 30)), (255,) * 4, -1)
    return frame


@pytest.mark.parametrize("right, forward", [(0, 0), (4, 3), (-5, 5), (3, -4)])
def test_the_camera_agrees_with_the_token_positions(right, forward):
    x, y, _ = pixel(right, forward, 0, 1920, 1080)
    # relative_distance looks 15 pixels lower, where a token stands
    assert agc.relative_distance(x, y - 15, agc.compute_homography(1920, 1080)) == pytest.approx((right, forward), abs=0.5)


@pytest.mark.parametrize("size", [(1364, 732), (1920, 1080), (2560, 1440)])
def test_balloons_are_found_where_they_are(size):
    spots = [(-6, 6), (0, 1), (5, -3), (4, 9)]
    found = sorted(balloons.find_balloons({}, picture(spots, *size)))
    assert len(found) == len(spots)
    for (x, y), spot in zip(found, sorted(spots)):
        assert math.dist((x, y), spot) < 1.2


@pytest.mark.parametrize("filled", [0.02, 0.3, 0.45, 0.6, 0.75, 0.9])
@pytest.mark.parametrize("size", [(1364, 732), (1920, 1080)])
def test_balloons_are_found_however_full_they_are(size, filled):
    found = sorted(balloons.find_balloons({}, picture([(-4, 5), (3, 0)], *size, filled=filled)))
    assert len(found) == 2
    assert math.dist(found[0], (-4, 5)) < 1.2 and math.dist(found[1], (3, 0)) < 1.2


@pytest.mark.parametrize("options", [{"up": 0.0}, {"text": False}])
def test_things_of_the_same_color_are_not_balloons(options):
    assert balloons.find_balloons({}, picture([(0, 1), (3, 4)], **options)) == []


def test_the_best_spot_is_under_the_most_balloons_and_inside_the_limits():
    spots = [(-8, 0), (4, 0), (10, 0)]
    assert balloons.best_spot(spots, 0, 0, lambda x, y: True) == (7, 0)
    assert balloons.best_spot(spots, 0, 0, lambda x, y: x < 5) == (1, 0)      # the nearest of equals
    assert balloons.best_spot(spots, 0, 0, lambda x, y: False) is None
    assert balloons.next_step([], 0, 0, 0, lambda x, y: True) is None


def runtime_at(ns_runtime=None, x=0.0, y=0.0):
    runtime = ns_runtime if ns_runtime is not None else {}
    runtime.update(current_x=x, current_y=y, homography=np.eye(3), token_labels=agc.LABELS_TOKENS)
    agc.enable_pose_tracking(runtime)
    return runtime


def test_a_balloon_is_remembered_briefly_and_moves_with_position_corrections(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(balloons, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    seen = [[(2.0, 1.0)]]
    monkeypatch.setattr(balloons, "find_balloons", lambda _runtime, _frame: seen[0])
    runtime = runtime_at(x=3.0)
    balloons.look(runtime, None)
    assert balloons.known(runtime) == [(5.0, 1.0)]
    runtime["_anchor_shift"] = (1.0, 0.0)
    runtime["current_x"] = 4.0
    assert balloons.known(runtime) == [(6.0, 1.0)]
    clock[0] += 1
    seen[0] = [(2.5, 1.0)]                              # the same one, drifted
    balloons.look(runtime, None)
    assert balloons.known(runtime) == [(6.5, 1.0)]
    seen[0] = []
    clock[0] += 1
    balloons.look(runtime, None)
    assert balloons.known(runtime) == [(6.5, 1.0)]      # covered for a moment
    clock[0] += balloons.KEEP_SECONDS
    assert balloons.known(runtime) == []


def test_the_next_gather_forgets_the_balloons(monkeypatch):
    monkeypatch.setattr(balloons, "find_balloons", lambda _runtime, _frame: [(2.0, 1.0)])
    runtime = runtime_at()
    balloons.look(runtime, None)
    agc.shutdown_runtime(runtime, lambda *_a, **_k: None)
    agc.enable_pose_tracking(runtime)
    assert balloons.known(runtime) == []


def pattern(monkeypatch, over, blue=True, tokens=("Blue Boost", "Haste"), bloat=3):
    ns, owner = _load_fuzzy_pattern(
        monkeypatch, width=8, pattern_field_flowers=(33, 23), pattern_field_axis_aligned=True,
        pattern_preferred_tokens=",".join(tokens), pattern_gather_under_balloons=blue, pattern_bubble_bloat=bloat)
    runtime = runtime_at(owner._fuzzy_ai_gather_state if hasattr(owner, "_fuzzy_ai_gather_state") else {})
    runtime["balloons"] = {"history": runtime["_walk_history"], "looked": time.monotonic(), "shift": (0.0, 0.0), "keep": 3.0,
                           "spots": [(*spot, time.monotonic()) for spot in over]}
    return ns, runtime


def choose(ns, runtime, *tokens):
    boxes = {IDS[name]: spot for name, spot in tokens}
    ns["agc"].box_offset, original = (lambda _runtime, box, _name: box[:2]), ns["agc"].box_offset
    try:
        return ns["_find_best_token"](runtime, [((*spot, *spot), class_id, 0.9) for class_id, spot in boxes.items()])["name"]
    finally:
        ns["agc"].box_offset = original


def test_blue_ai_takes_tokens_by_the_balloons_first_and_mixed_ai_does_not(monkeypatch):
    away, by = ("Blue Boost", (-5.0, 0.0)), ("Haste", (4.0, 0.0))
    for blue, name in ((True, "Haste"), (False, "Blue Boost")):
        assert choose(*pattern(monkeypatch, [(6.0, 0.0)], blue=blue), away, by) == name
    assert choose(*pattern(monkeypatch, []), away, by) == "Blue Boost"      # no balloons: its usual order


def test_without_tokens_blue_ai_circles_under_the_balloons(monkeypatch):
    ns, runtime = pattern(monkeypatch, [(6.0, 4.0), (7.0, 5.0)])
    walked = []

    def walk(_runtime, tx, ty, **_kw):
        walked.append(math.hypot(tx, ty))
        runtime["current_x"] += tx
        runtime["current_y"] += ty
        return True

    ns["_execute_movement"] = walk
    away = []
    for _ in range(20):
        runtime["last_no_target_sweep_time"] = 0.0
        assert ns["_execute_active_sweep"](runtime)
        away.append(math.dist((runtime["current_x"], runtime["current_y"]), (6.5, 4.5)))
    assert max(walked) <= ns["BALLOON_WALK_STEP"] + 1e-6
    assert max(away[5:]) < balloons.SHADE_RADIUS and min(walked[5:]) > 1.0


def test_mixed_ai_ignores_the_balloons_without_tokens(monkeypatch):
    ns, runtime = pattern(monkeypatch, [(6.0, 4.0)], blue=False)
    moves = []
    ns["_execute_movement"] = lambda _runtime, tx, ty, **_kw: moves.append(math.hypot(tx, ty)) or True
    ns["_execute_active_sweep"](runtime)
    assert moves[0] < 0.5


def test_only_blue_ai_is_told_to_stay_under_balloons(monkeypatch):
    from modules.macro.gather import GatherMixin
    from modules.misc import settingsManager
    monkeypatch.setattr(settingsManager, "loadFuzzyAITokenRankings", lambda: {})
    macro = SimpleNamespace(setdat={})
    told = {shape: GatherMixin.aiGatherPatternVariables(macro, "bamboo", {"shape": shape})["pattern_gather_under_balloons"]
            for shape in ("blue_ai_gather", "fuzzy_ai_gather", "red_ai_gather", "white_ai_gather")}
    assert [shape for shape, value in told.items() if value] == ["blue_ai_gather"]


def bubble_model(*spots, width=1920, height=1080):
    """A runtime whose model finds bubbles at (right, forward, gold), in the layout of the real model's output."""
    output = np.zeros((1, 6, 5040), np.float32)
    for index, (right, forward, gold) in enumerate(spots):
        x, y, depth = pixel(right, forward, 1.8, width, height)
        size = 3.6 / depth * balloons._FOCAL * height
        output[0, :4, index] = x * 640 / width, y * 384 / height, size * 640 / width, size * 384 / height
        output[0, 4 + gold, index] = 0.8
    net = SimpleNamespace(setInput=lambda _image: None, forward=lambda: output)
    return {"bubble_session": net, "bubble_model_kind": "opencv_onnx", "bubble_output": None}


def test_the_overlay_shows_balloons_and_bubbles(monkeypatch, tmp_path):
    size = 1920, 1080
    runtime = runtime_at({**bubble_model((1, 1, True), (4, -3, False)), "scanner_stop_event": threading.Event(),
                          "capture": {"backend": "mss", "monitor": {"left": 0, "top": 0}, "width": size[0], "height": size[1]}})
    frame = picture([(-4, 5)], *size)
    balloons.look(runtime, frame)
    bubbles.look(runtime, frame)
    monkeypatch.setattr(overlay, "STREAM_FILE", str(tmp_path / "stream_boxes.json"))
    monkeypatch.setattr(overlay, "on_stream", True)
    monkeypatch.setattr(agc, "is_stopped", lambda: False)
    monkeypatch.setattr(agc, "is_paused", lambda: False)

    def shown():
        agc.publish_live_overlay(runtime, False, [], None, {}, set())
        with open(overlay.STREAM_FILE) as handle:
            return json.load(handle)["boxes"]
    boxes = {text: (kind, (left + right) / 2, (top + bottom) / 2) for left, top, right, bottom, text, kind in shown()}
    for text, kind, spot in (("Balloon", "balloon", (-4, 5, 5.5)), ("Gold Bubble", "bubble", (1, 1, 1.8)), ("Bubble", "bubble", (4, -3, 1.8))):
        assert boxes.pop(text) == (kind, *(pytest.approx(edge, abs=3) for edge in pixel(*spot, *size)[:2]))
    assert not boxes
    assert len(agc.recording_overlay_base(runtime, None, "", False, False)["other_boxes"]) == 3
    monkeypatch.setattr(overlay, "HOLD", -1)            # not looked for anymore
    assert shown() == []


@pytest.mark.parametrize("size", [(1364, 732), (1920, 1080), (2560, 1440)])
def test_bubbles_are_found_where_they_are(size):
    spots = [(-6, 6, False), (1, 1, True), (4, -3, False)]
    found = sorted(bubbles.find_bubbles(bubble_model(*spots, width=size[0], height=size[1]), np.zeros((size[1], size[0], 4), np.uint8)))
    assert [gold for _x, _y, gold in found] == [False, True, False]
    for spot, (x, y, _gold) in zip(spots, found):
        assert math.dist(spot[:2], (x, y)) < 0.1


def walk_cycles(ns, runtime, steps):
    runtime.update(movement_count=0, last_idle_return_time=time.time())
    ns["ai"].refresh_anchor = lambda _runtime: None
    places = []

    def walk(_runtime, tx, ty, **_kw):
        runtime["current_x"] += tx
        runtime["current_y"] += ty
        places.append((runtime["current_x"], runtime["current_y"]))
        return True

    ns["_execute_movement"] = walk
    for _ in range(steps):
        runtime["last_no_target_sweep_time"] = 0.0
        ns["_gather_cycle"](runtime)
    return places


def put_bubbles(runtime, *spots):
    now = time.monotonic()
    runtime["bubbles"] = {**runtime["balloons"], "spots": [(x, y, now, gold) for x, y, gold in spots]}


def start_star(runtime, bloat=1.5):
    runtime.update(star_history=runtime["_walk_history"],
                   pop_star={"started": 0.0, "seen": 0.0, "steps": 0, "reached": 0, "bloat": [bloat]})


def test_blue_ai_pops_the_bubbles_by_the_balloons_gold_ones_first(monkeypatch):
    ns, runtime = pattern(monkeypatch, [(3.0, 0.0)])
    put_bubbles(runtime, (1.0, 0.0, False), (2.0, 3.0, True), (-9.0, 0.0, True), (3.0, 60.0, True))
    start_star(runtime)
    places = walk_cycles(ns, runtime, 3)
    # the gold one, then the blue one. Not the one away from the balloons, nor the one outside the field
    assert places[0] == pytest.approx((2.0, 3.0)) and places[1] == pytest.approx((1.0, 0.0))
    # each only once, although the last look still has them, and then it circles again: a full step toward the circle
    assert places[2] == pytest.approx((1.0 + ns["BALLOON_WALK_STEP"], 0.0))
    assert (runtime["pop_star"]["steps"], runtime["pop_star"]["reached"]) == (2, 2)


def test_without_a_pop_star_blue_ai_stays_under_the_balloons(monkeypatch):
    ns, runtime = pattern(monkeypatch, [(3.0, 0.0)])
    without_bubbles = walk_cycles(ns, runtime, 4)
    ns, runtime = pattern(monkeypatch, [(3.0, 0.0)])
    put_bubbles(runtime, (1.0, 0.0, False), (2.0, 3.0, True))
    assert walk_cycles(ns, runtime, 4) == without_bubbles


def star_frame(star):
    """A gather frame with a real buff bar, on which the Pop Star is active or not."""
    name = "buff-bar-retina" if star else "buff-bar-puppy-retina"
    bar = cv2.resize(cv2.imread(str(Path(__file__).parent / f"{name}.png")), None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    frame = np.zeros((1080, 1920, 4), np.uint8)
    frame[54:54 + bar.shape[0], :bar.shape[1], :3] = bar[:, :1920]
    return frame


def star_macro(bar="buff-bar-retina"):
    window = SimpleNamespace(multi=2, isRetina=True, yOffset=21, display_type="retina")
    detector = BuffDetector(window)
    # the screenshot is in full resolution, unlike the gather frames
    detector.screenshotBuffArea = lambda: cv2.cvtColor(
        cv2.imread(str(Path(__file__).parent / f"{bar}.png")), cv2.COLOR_BGR2BGRA)
    return SimpleNamespace(robloxWindow=window, buffDetector=detector)


def test_a_pop_star_is_followed_on_the_buff_bar(monkeypatch):
    clock, logs, reads = [100.0], [], []
    monkeypatch.setattr(bubbles, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    runtime, macro = runtime_at(), star_macro()
    find = macro.buffDetector.findDrainedPopStar
    macro.buffDetector.findDrainedPopStar = lambda strip: reads.append(1) or find(strip)

    def look(star, seconds):
        clock[0] += seconds
        return bubbles.watch_pop_star(runtime, star_frame(star), macro, lambda message, **_: logs.append(message))

    assert not look(False, 0)
    assert not look(True, 0.5) and len(reads) == 1      # not read again yet
    assert look(True, 0.5) and len(reads) == 2
    assert look(False, 2) and look(True, 2)             # one unreadable icon doesn't end it
    bubbles.count_walk(runtime, False)
    bubbles.count_walk(runtime, True)
    assert not look(False, bubbles.STAR_GRACE + 1)
    assert logs == ["Pop Star started", "Pop Star ended after 4s: 2 walks to bubbles, 1 of them reached one"]
    # a star doesn't carry over into the next gather
    assert look(True, 1)
    runtime["_walk_history"] = None
    agc.enable_pose_tracking(runtime)
    assert not bubbles.pop_star_active(runtime)
    assert not look(False, 0)
    assert not bubbles.watch_pop_star({}, star_frame(False), macro, print)     # a scan before the gather tracks its position


def test_a_buff_bar_that_cannot_be_read_means_no_pop_star():
    runtime = runtime_at()
    assert not bubbles.watch_pop_star(runtime, star_frame(True), SimpleNamespace(), lambda *_a, **_k: None)


# the Pop Star bar has x5.94
@pytest.mark.parametrize("blue, star, keep, model_runs", [
    (True, True, 6, 1), (True, True, 5, 0), (True, True, 0, 0), (True, False, 6, 0), (False, True, 6, 0)])
def test_the_bubble_model_only_runs_when_blue_ai_wants_bubbles(monkeypatch, blue, star, keep, model_runs):
    ns, runtime = pattern(monkeypatch, [], blue=blue, bloat=keep)
    macro, looks = star_macro(), []
    vars(ns["self"]).update(vars(macro))
    monkeypatch.setattr(bubbles, "look", lambda *_: looks.append(1))
    for look in ns["_look_beside"](runtime, star_frame(star)):
        look.result()
    assert len(looks) == model_runs


def test_tokens_balloons_and_bubbles_are_looked_for_at_the_same_time_on_every_frame(monkeypatch):
    ns, runtime = pattern(monkeypatch, [], bloat=6)
    start_star(runtime)
    monkeypatch.setattr(bubbles, "watch_pop_star", lambda *_: True)
    monkeypatch.setattr(bubbles, "watch_bloat", lambda *_: None)
    together, looked = threading.Barrier(3, timeout=10), []

    def look(kind):
        def run(_runtime, frame):
            together.wait()   # fails unless all three run at once
            looked.append((kind, int(frame[0, 0, 0])))
            return []
        return run
    frames = iter(np.full((4, 4, 4), value, np.uint8) for value in (1, 2))
    monkeypatch.setattr(agc, "next_scan_frame", lambda *_: next(frames))
    monkeypatch.setattr(agc, "preprocess_token_frame", lambda _runtime, frame: frame)
    monkeypatch.setattr(agc, "run_model", lambda runtime, _prefix, image: look("token")(runtime, image))
    monkeypatch.setattr(agc, "decode_detections", lambda *_: [])
    monkeypatch.setattr(balloons, "find_balloons", look("balloon"))
    monkeypatch.setattr(bubbles, "find_bubbles", look("bubble"))
    runtime.update(token_crop=(0, 0, 4, 4), bubble_session=object())
    for value in (1, 2):
        ns["_scan_tokens_once"](runtime)
        assert sorted(looked) == [(kind, value) for kind in ("balloon", "bubble", "token")]
        looked.clear()


def test_a_slow_look_is_not_repeated_on_every_frame(monkeypatch):
    clock, looks = [100.0], []
    monkeypatch.setattr(balloons, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    def find(_runtime, _frame):
        looks.append(1)
        clock[0] += seconds
        return []
    monkeypatch.setattr(balloons, "find_balloons", find)
    for seconds, expected in ((0.01, 3), (0.2, 1)):
        runtime = runtime_at()
        looks.clear()
        for _ in range(3):
            balloons.look(runtime, None)
            clock[0] += 0.05
        assert len(looks) == expected


def test_a_failed_look_beside_the_token_model_is_reported(monkeypatch):
    monkeypatch.setattr(agc, "next_scan_frame", lambda *_: np.zeros((4, 4, 4), np.uint8))
    monkeypatch.setattr(agc, "preprocess_token_frame", lambda _runtime, frame: frame)
    monkeypatch.setattr(agc, "run_model", lambda *_: None)
    monkeypatch.setattr(agc, "decode_detections", lambda *_: [])
    with pytest.raises(ZeroDivisionError):
        agc.scan_token_frame({"token_crop": (0, 0, 4, 4)}, 0.08, 0.5, lambda _frame: [agc.run_beside(lambda: 1 / 0)])


def test_a_popped_bubble_follows_position_corrections(monkeypatch):
    ns, runtime = pattern(monkeypatch, [])
    put_bubbles(runtime, (2.0, 0.0, False))
    assert bubbles.next_bubble(runtime, [], 0, 0, lambda *_: True, 4.0) == (2.0, 0.0)   # no balloons: any bubble
    bubbles.pop(runtime, 2.0, 0.0)
    runtime["_anchor_shift"] = (5.0, 0.0)
    assert balloons.known(runtime, "bubbles") == [(7.0, 0.0, False)]
    assert bubbles.next_bubble(runtime, [], 0, 0, lambda *_: True, 4.0) is None


def test_mixed_ai_ignores_bubbles(monkeypatch):
    ns, runtime = pattern(monkeypatch, [(3.0, 0.0)], blue=False)
    put_bubbles(runtime, (3.0, 0.0, True))
    start_star(runtime)
    assert math.hypot(*walk_cycles(ns, runtime, 1)[0]) < 0.5
    monkeypatch.setattr(bubbles, "load_model", lambda _tag: pytest.fail("loaded the bubble model"))
    ns["_load_bubble_model"]({})
    pattern(monkeypatch, [], bloat=0)[0]["_load_bubble_model"]({})


def test_blue_ai_works_without_the_bubble_model(monkeypatch, tmp_path):
    from modules.misc import modelManager
    monkeypatch.setattr(agc, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(modelManager, "ensure_missing_models", lambda names: {"failures": {name: "offline" for name in names}})
    ns, runtime = pattern(monkeypatch, [(3.0, 0.0)])
    ns["_load_bubble_model"](runtime)
    assert runtime["bubble_session"] is None
    bubbles.look(runtime, np.zeros((1080, 1920, 4), np.uint8))
    assert walk_cycles(ns, runtime, 1)[0] != (0.0, 0.0)


def test_a_bubble_model_that_fails_is_not_run_again(monkeypatch):
    runtime = runtime_at({**bubble_model(), "bubble_session": SimpleNamespace(setInput=lambda _image: 1 / 0)})
    bubbles.look(runtime, np.zeros((1080, 1920, 4), np.uint8))
    assert runtime["bubble_session"] is None


def test_bubbles_in_reach_come_before_a_gold_one_farther_away(monkeypatch):
    ns, runtime = pattern(monkeypatch, [(3.0, 0.0)])
    put_bubbles(runtime, (-1.0, 0.0, False), (8.0, 0.0, True), (0.0, 7.0, False))
    start_star(runtime)
    places = walk_cycles(ns, runtime, 4)
    assert places[0] == pytest.approx((-1.0, 0.0))
    # then it keeps going to the gold one until it is there
    assert places[1:] == [pytest.approx(spot) for spot in ((3.0, 0.0), (7.0, 0.0), (8.0, 0.0))]


@pytest.mark.parametrize("size", [(1364, 732), (1920, 1080), (2560, 1440)])
def test_a_gold_balloon_is_not_a_gold_bubble(size):
    frame = picture([(0, 1)], *size)
    x, y, depth = pixel(0, 1, 5.5, *size)
    balloon = 2.6 / depth * balloons._FOCAL * size[1]
    for gold, offset, count in ((1, 0, 0), (0, 0, 1), (1, balloon, 1)):   # a blue find, or a bar beside it, changes nothing
        model = bubble_model()
        output = model["bubble_session"].forward()
        output[0, :4, 0] = (x + offset) * 640 / size[0], y * 384 / size[1], balloon * 640 / size[0], balloon * 384 / size[1]
        output[0, 4 + gold, 0] = 0.8
        assert len(bubbles.find_bubbles(model, frame)) == count


@pytest.mark.parametrize("bloat, first", [(2.99, (2.0, 3.0)), (3.0, (-4.0, 0.0)), (None, (-4.0, 0.0))])
def test_bubbles_come_before_tokens_until_there_is_enough_bloat(monkeypatch, bloat, first):
    ns, runtime = pattern(monkeypatch, [(3.0, 0.0)])
    put_bubbles(runtime, (2.0, 3.0, True))
    start_star(runtime, bloat)
    if bloat is None:                                  # it couldn't be read yet
        runtime["pop_star"]["bloat"] = []
    now = time.time()
    token = {"name": "Haste", "confidence": 0.9, "score": 1.0, "priority_rank": 1, "future_x": -4.0, "future_y": 0.0,
             "abs_x": -4.0, "abs_y": 0.0, "current_x": 0.0, "current_y": 0.0, "class_id": IDS["Haste"], "timestamp": now}
    runtime.update(latest_target=token, latest_targets=[token], last_token_time=now)
    monkeypatch.setitem(ns, "_execute_planned_movement",
                        lambda _runtime: ns["_execute_movement"](_runtime, token["future_x"], token["future_y"]))
    assert walk_cycles(ns, runtime, 1)[0] == pytest.approx(first)


@pytest.mark.skipif(sys.platform != "darwin", reason="reads text with Apple Vision")
@pytest.mark.parametrize("bar, bloat", [("buff-bar-retina", 5.94), ("buff-bar-puppy-retina", 1.57)])
def test_bloat_is_read_from_the_buff_bar(bar, bloat):
    runtime = runtime_at()
    start_star(runtime)
    runtime["pop_star"]["bloat"] = []
    assert not bubbles.wanted(runtime, 6)
    bubbles.watch_bloat(runtime, star_macro(bar), print)
    assert runtime["pop_star"]["bloat"] == [bloat]
    assert bubbles.wanted(runtime, 6) and not bubbles.wanted(runtime, 1.5)


def test_bloat_is_read_rarely_and_a_misread_does_not_lower_it(monkeypatch):
    clock, reads, logs = [100.0], ["2.5", "1", "2.6"], []
    monkeypatch.setattr(bubbles, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    runtime = runtime_at()
    start_star(runtime)
    star = runtime["pop_star"]
    star["bloat"] = []
    macro = SimpleNamespace(buffDetector=SimpleNamespace(
        screenshotBuffArea=lambda: None, getBuffsWithImage=lambda _buffs, screen: [reads.pop(0)]))
    for count in (1, 2, 3):
        bubbles.watch_bloat(runtime, macro, None)
        bubbles.watch_bloat(runtime, macro, None)
        assert len(star["bloat"]) == count
        clock[0] += bubbles.BLOAT_CHECK_INTERVAL
    assert star["bloat"] == [2.5, 2.5, 2.6]
    bubbles.watch_bloat(runtime, SimpleNamespace(), lambda message, **_: logs.append(message))
    assert len(logs) == 1 and star["bloat"][-1] == 2.6     # it goes by the last number
    bubbles.end_pop_star(runtime, logs.append)
    assert logs[-1].endswith("Bubble Bloat x2.5 to x2.6")


def test_the_field_setting_reaches_the_pattern(monkeypatch):
    from modules.macro.gather import GatherMixin
    from modules.misc import settingsManager
    monkeypatch.setattr(settingsManager, "loadFuzzyAITokenRankings", lambda: {})
    macro = SimpleNamespace(setdat={})
    for saved, keep in (({}, 3), ({"blue_ai_bubble_bloat": 0}, 0)):
        variables = GatherMixin.aiGatherPatternVariables(macro, "bamboo", {"shape": "blue_ai_gather", **saved})
        assert variables["pattern_bubble_bloat"] == keep


def token_scan(ns, runtime, *tokens):
    """One scan that finds these tokens, given as (name, right, forward) from the start."""
    original = ns["agc"].box_offset
    ns["agc"].box_offset = lambda _runtime, box, _name: (box[0] - runtime["current_x"], box[1] - runtime["current_y"])
    try:
        found = [((x, y, x, y), IDS[name], 0.9) for name, x, y in tokens]
        runtime["latest_detections"] = found
        best = ns["_find_best_token"](runtime, found)
        runtime["latest_target"] = dict(best) if best else None
    finally:
        ns["agc"].box_offset = original


def seconds_under(ns, runtime, monkeypatch, scan, seconds=4.0):
    """Runs the gather, with a scan each cycle, and returns how long the player was within reach of a token 4 tiles away."""
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "time", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda length: clock.__setitem__(0, clock[0] + length))
    runtime.update(last_token_time=clock[0], last_no_target_sweep_time=clock[0] + 99)
    under, arrived = 0.0, None
    while clock[0] < 1000 + seconds:
        scan(clock[0], arrived)
        before = clock[0]
        walk_cycles(ns, runtime, 1)
        near = math.hypot(runtime["current_x"] - 4, runtime["current_y"]) < agc.HOVER_REACH
        arrived = arrived or (before if near else None)
        under += clock[0] - before if near else 0
        if clock[0] == before:
            clock[0] += 0.05
    return under


@pytest.mark.parametrize("blue", (True, False))
def test_mixed_and_blue_ai_wait_under_a_duped_token(monkeypatch, blue):
    ns, runtime = pattern(monkeypatch, [], blue=blue, tokens=("Smiley", "Haste"), bloat=0)

    def scan(now, arrived):     # it is gone once the player has stood there for a second
        gone = arrived and now - arrived > 1.0
        token_scan(ns, runtime, *([] if gone else [("Smiley", 4, 0)]), ("Haste", -4, 0))
    assert seconds_under(ns, runtime, monkeypatch, scan) >= 1.0
    assert (runtime["current_x"], runtime["current_y"]) == pytest.approx((-4, 0))      # and then on to the next


def test_a_duped_token_that_stays_is_left_after_a_moment(monkeypatch):
    ns, runtime = pattern(monkeypatch, [], tokens=("Smiley", "Haste"), bloat=0)
    under = seconds_under(ns, runtime, monkeypatch, lambda *_: token_scan(ns, runtime, ("Smiley", 4, 0), ("Haste", -4, 0)))
    assert 1.0 <= under < 1.6
    assert runtime["current_x"] == pytest.approx(-4)


def test_a_better_token_comes_before_waiting_under_a_duped_one(monkeypatch):
    ns, runtime = pattern(monkeypatch, [], tokens=("Haste", "Smiley"), bloat=0)

    def scan(now, arrived):
        token_scan(ns, runtime, ("Smiley", 4, 0), *([("Haste", -4, 0)] if arrived else []))
    assert seconds_under(ns, runtime, monkeypatch, scan, seconds=1.0) < 0.3


def test_only_duped_tokens_are_placed_by_their_height():
    width, height = 1920, 1080
    runtime = {"capture": {"width": width, "height": height}, "homography": agc.compute_homography(width, height)}
    real, agc_point = agc.model_point_to_capture, (lambda _runtime, x, y: (x, y))
    agc.model_point_to_capture = agc_point
    try:
        x, y, _depth = pixel(4.0, 3.0, agc.HOVER_HEIGHT, width, height)
        box = (x - 5, y - 5, x + 5, y + 5)
        assert agc.box_offset(runtime, box, "Smiley") == pytest.approx((4.0, 3.0), abs=0.1)
        assert agc.box_offset(runtime, box, "Haste") == agc.box_offset(runtime, box)
        assert math.dist(agc.box_offset(runtime, box), (4.0, 3.0)) > 4
    finally:
        agc.model_point_to_capture = real
