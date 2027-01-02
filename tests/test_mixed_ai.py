import math
import time
from types import SimpleNamespace

import numpy as np
import pytest

from modules.misc import ai_gather_common as agc
from test_ai_gather_tracking import _load_fuzzy_pattern

IDS = {name: class_id for class_id, name in agc.LABELS_TOKENS.items()}


def runtime_at(ns_runtime=None, x=0.0, y=0.0):
    runtime = ns_runtime if ns_runtime is not None else {}
    runtime.update(current_x=x, current_y=y, homography=np.eye(3), token_labels=agc.LABELS_TOKENS)
    agc.enable_pose_tracking(runtime)
    return runtime


def pattern(monkeypatch, tokens):
    ns, _owner = _load_fuzzy_pattern(
        monkeypatch, width=8, pattern_field_flowers=(33, 23), pattern_field_axis_aligned=True,
        pattern_preferred_tokens=",".join(tokens))
    return ns, runtime_at(ns["ai"].runtime)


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


def test_the_player_waits_under_a_duped_token(monkeypatch):
    ns, runtime = pattern(monkeypatch, ("Smiley", "Haste"))

    def scan(now, arrived):     # it is gone once the player has stood there for a second
        gone = arrived and now - arrived > 1.0
        token_scan(ns, runtime, *([] if gone else [("Smiley", 4, 0)]), ("Haste", -4, 0))
    assert seconds_under(ns, runtime, monkeypatch, scan) >= 1.0
    assert (runtime["current_x"], runtime["current_y"]) == pytest.approx((-4, 0))      # and then on to the next


def test_a_duped_token_that_stays_is_left_after_a_moment(monkeypatch):
    ns, runtime = pattern(monkeypatch, ("Smiley", "Haste"))
    under = seconds_under(ns, runtime, monkeypatch, lambda *_: token_scan(ns, runtime, ("Smiley", 4, 0), ("Haste", -4, 0)))
    assert 1.0 <= under < 1.6
    assert runtime["current_x"] == pytest.approx(-4)


def test_a_better_token_comes_before_waiting_under_a_duped_one(monkeypatch):
    ns, runtime = pattern(monkeypatch, ("Haste", "Smiley"))

    def scan(now, arrived):
        token_scan(ns, runtime, ("Smiley", 4, 0), *([("Haste", -4, 0)] if arrived else []))
    assert seconds_under(ns, runtime, monkeypatch, scan, seconds=1.0) < 0.3


def test_a_token_left_while_a_scan_scored_it_is_not_picked_again(monkeypatch):
    ns, runtime = pattern(monkeypatch, ("Smiley", "Haste"))

    def leave_it_now(count, candidates, key):
        runtime["stood_under"] = {"name": "Smiley", "future_x": 4.0, "future_y": 0.0, "until": time.monotonic() + 6,
                                  "shift": runtime.get("_anchor_shift", (0.0, 0.0))}
        return sorted(candidates, key=key, reverse=True)[:count]
    monkeypatch.setitem(ns, "heapq", SimpleNamespace(nlargest=leave_it_now))
    token_scan(ns, runtime, ("Smiley", 4, 0), ("Haste", -4, 0))
    assert [item["name"] for item in runtime["latest_targets"]] == ["Haste"]
    token_scan(ns, runtime, ("Smiley", 4, 0))
    assert runtime["latest_target"] is None and runtime["latest_targets"] == []


def test_only_duped_tokens_are_placed_by_their_height():
    width, height = 1920, 1080
    runtime = {"capture": {"width": width, "height": height}, "homography": agc.compute_homography(width, height)}
    real, agc_point = agc.model_point_to_capture, (lambda _runtime, x, y: (x, y))
    agc.model_point_to_capture = agc_point
    try:
        # where the gather camera shows a token floating over (4, 3)
        back, below = 3.0 + agc._CAMERA_BACK, agc._CAMERA_UP - agc.HOVER_HEIGHT
        depth = back * math.cos(agc._PITCH) + below * math.sin(agc._PITCH)
        down = below * math.cos(agc._PITCH) - back * math.sin(agc._PITCH)
        x, y = width / 2 + 4.0 / depth * agc._FOCAL * height, height / 2 + down / depth * agc._FOCAL * height
        box = (x - 5, y - 5, x + 5, y + 5)
        assert agc.box_offset(runtime, box, "Smiley") == pytest.approx((4.0, 3.0), abs=0.1)
        assert agc.box_offset(runtime, box, "Haste") == agc.box_offset(runtime, box)
        assert math.dist(agc.box_offset(runtime, box), (4.0, 3.0)) > 4
    finally:
        agc.model_point_to_capture = real
