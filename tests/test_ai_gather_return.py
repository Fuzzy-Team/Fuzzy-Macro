import ast
import math
import os
import sys
import types

import pytest

SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import modules.misc.ai_gather_common as agc


class FakeKeyboard:
    def __init__(self, on_wait=None):
        self.events = []
        self.held = []
        self._on_wait = on_wait

    def keyDown(self, key, log=False):
        self.events.append(("down", key))
        self.held.append(key)

    def tileWait(self, tiles):
        self.events.append(("wait", tiles))
        if self._on_wait is not None:
            self._on_wait(tiles)

    def keyUp(self, key, log=False):
        self.events.append(("up", key))
        if key in self.held:
            self.held.remove(key)

    def press(self, key):
        self.events.append(("press", key))


def _segments_from_events(events):
    """Collapse keyDown/tileWait/keyUp sequences into (sorted_keys, distance)."""
    active = []
    segments = []
    for kind, value in events:
        if kind == "down":
            active.append(value)
        elif kind == "wait":
            segments.append((tuple(active), value))
        elif kind == "up" and value in active:
            active.remove(value)
    return segments


def _extract_walk_to_hive(namespace):
    """Compile and return the real walkToHive nested function from gather.py."""
    gather_path = os.path.join(SRC_DIR, "modules", "macro", "gather.py")
    with open(gather_path, "r", encoding="utf-8") as handle:
        source = handle.read()
    tree = ast.parse(source, filename=gather_path)

    walk_node = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "walkToHive":
            walk_node = node
            break
    assert walk_node is not None, "walkToHive not found in gather.py"

    wrapper = ast.Module(body=[walk_node], type_ignores=[])
    ast.fix_missing_locations(wrapper)
    code = compile(wrapper, gather_path, "exec")
    env = dict(namespace)
    exec(code, env)
    return env["walkToHive"]


class _FakeLogger:
    def __init__(self):
        self.messages = []

    def webhook(self, *args, **kwargs):
        self.messages.append((args, kwargs))


class _FakeOwner:
    def __init__(self, keyboard, events):
        self.keyboard = keyboard
        self.events = events
        self.setdat = {}
        self.logger = _FakeLogger()
        self.canDetectNight = True

    def set_task_status(self, *args, **kwargs):
        pass

    def faceDirection(self, field, direction):
        self.events.append(("faceDirection", field, direction))

    def runPath(self, path):
        self.events.append(("runPath", path))
        return False


def test_constants():
    assert agc.SPRINKLER_RETURN_MIN_TILES == 0.5
    assert agc.SPRINKLER_RETURN_MAX_TILES == 25.0


def test_shutdown_runtime_records_offset_before_zeroing():
    runtime = {"current_x": 3.5, "current_y": -2.25}
    agc.shutdown_runtime(runtime, lambda *args, **kwargs: None)
    assert runtime["gather_end_offset"] == (3.5, -2.25)
    assert runtime["current_x"] == 0.0
    assert runtime["current_y"] == 0.0


@pytest.mark.parametrize(
    "initial, expected",
    [
        ({}, (0.0, 0.0)),
        ({"current_x": None, "current_y": "bad"}, (0.0, 0.0)),
        ({"current_x": "4.25", "current_y": None}, (4.25, 0.0)),
    ],
)
def test_shutdown_runtime_handles_missing_or_malformed_coords(initial, expected):
    runtime = dict(initial)
    agc.shutdown_runtime(runtime, lambda *args, **kwargs: None)
    assert runtime["gather_end_offset"] == expected
    assert runtime["current_x"] == 0.0
    assert runtime["current_y"] == 0.0


def test_start_runtime_clears_stale_gather_end_offset():
    runtime = {"gather_end_offset": (4.0, -3.0), "stale_key": True}
    agc.start_runtime(
        runtime,
        lambda: {"current_x": 0.0, "current_y": 0.0},
        lambda *args, **kwargs: None,
        lambda: "ready",
    )
    assert "gather_end_offset" not in runtime
    assert "stale_key" not in runtime
    assert runtime["ready"] is True


def test_return_to_sprinkler_single_cardinal(capsys):
    kb = FakeKeyboard()
    runtime = {"gather_end_offset": (4.0, 0.0)}
    moved = agc.return_to_sprinkler(runtime, kb, "w", "s", "a", "d")
    assert moved is True
    assert "gather_end_offset" not in runtime
    segments = _segments_from_events(kb.events)
    assert len(segments) == 1
    assert segments[0][0] == ("a",)
    assert math.isclose(segments[0][1], 4.0)
    assert kb.held == []
    out = capsys.readouterr().out
    assert "[AI Gather] Returning (-4.0, 0.0) tiles to start spot" in out


def test_return_to_sprinkler_diagonal_and_cardinal():
    kb = FakeKeyboard()
    runtime = {"gather_end_offset": (-3.0, 5.0)}
    # Inverse is (+3.0, -5.0): diagonal 3*sqrt(2) with (s, d), then axial 2.0 with (s,)
    moved = agc.return_to_sprinkler(runtime, kb, "w", "s", "a", "d")
    assert moved is True
    segments = _segments_from_events(kb.events)
    assert len(segments) == 2
    assert set(segments[0][0]) == {"s", "d"}
    assert math.isclose(segments[0][1], 3.0 * math.sqrt(2.0))
    assert segments[1][0] == ("s",)
    assert math.isclose(segments[1][1], 2.0)
    assert kb.held == []


def test_return_to_sprinkler_inverted_keys():
    kb = FakeKeyboard()
    runtime = {"gather_end_offset": (2.0, -3.0)}
    # Inverted: tcfbkey="s", afcfbkey="w", tclrkey="d", afclrkey="a"
    # Inverse move is (-2.0, +3.0) -> fb=tcfbkey="s", lr=tclrkey="d"
    moved = agc.return_to_sprinkler(runtime, kb, "s", "w", "d", "a")
    assert moved is True
    segments = _segments_from_events(kb.events)
    assert len(segments) == 2
    assert set(segments[0][0]) == {"s", "d"}
    assert math.isclose(segments[0][1], 2.0 * math.sqrt(2.0))
    assert segments[1][0] == ("s",)
    assert math.isclose(segments[1][1], 1.0)
    assert kb.held == []


def test_return_to_sprinkler_pops_offset_so_second_call_skips():
    kb = FakeKeyboard()
    runtime = {"gather_end_offset": [3.0, 4.0]}
    assert agc.return_to_sprinkler(runtime, kb, "w", "s", "a", "d") is True
    first_len = len(kb.events)
    assert first_len > 0
    assert "gather_end_offset" not in runtime
    assert agc.return_to_sprinkler(runtime, kb, "w", "s", "a", "d") is False
    assert len(kb.events) == first_len


@pytest.mark.parametrize(
    "offset, should_walk",
    [
        ((0.0, 0.0), False),
        ((0.5, 0.0), False),
        ((0.51, 0.0), True),
        ((25.0, 0.0), True),
        ((25.01, 0.0), False),
        ((15.0, 20.0), True),  # hypot == 25.0 exact
    ],
)
def test_return_to_sprinkler_distance_guards(offset, should_walk):
    kb = FakeKeyboard()
    runtime = {"gather_end_offset": offset}
    result = agc.return_to_sprinkler(runtime, kb, "w", "s", "a", "d")
    assert result is should_walk
    assert "gather_end_offset" not in runtime
    assert bool(kb.events) is should_walk


@pytest.mark.parametrize(
    "runtime",
    [
        {},
        {"gather_end_offset": None},
        {"gather_end_offset": (float("nan"), 1.0)},
        {"gather_end_offset": (float("inf"), 0.0)},
        {"gather_end_offset": (1.0, float("-inf"))},
        {"gather_end_offset": (True, 3.0)},
        {"gather_end_offset": (3.0, False)},
        {"gather_end_offset": (1.0,)},
        {"gather_end_offset": (1.0, 2.0, 3.0)},
        {"gather_end_offset": ("1.0", 2.0)},
        {"gather_end_offset": 5.0},
        None,
        "not a dict",
    ],
)
def test_return_to_sprinkler_rejects_invalid_offsets(runtime):
    kb = FakeKeyboard()
    assert agc.return_to_sprinkler(runtime, kb, "w", "s", "a", "d") is False
    assert kb.events == []
    if isinstance(runtime, dict):
        assert "gather_end_offset" not in runtime


def test_return_to_sprinkler_releases_keys_on_interrupt():
    class StopMove(Exception):
        pass

    def abort(_tiles):
        raise StopMove()

    kb = FakeKeyboard(on_wait=abort)
    runtime = {"gather_end_offset": (3.0, 4.0)}
    with pytest.raises(StopMove):
        agc.return_to_sprinkler(runtime, kb, "w", "s", "a", "d")
    assert kb.held == []
    assert "gather_end_offset" not in runtime


def _make_walk_to_hive_harness(
    pattern, owner_attr=None, ns_state=None, turn="left", turn_times=2, stop_on_return=False,
    monkeypatch=None, keys="swda",
):
    call_order = []
    kb = FakeKeyboard()
    owner = _FakeOwner(kb, call_order)
    if owner_attr is not None:
        setattr(owner, f"_{pattern}_state", owner_attr)

    stopped = {"flag": False}

    def fake_return(runtime, keyboard, tcfbkey, afcfbkey, tclrkey, afclrkey, is_stopped=None):
        call_order.append(("return_to_sprinkler", runtime, keyboard, (tcfbkey, afcfbkey, tclrkey, afclrkey)))
        if stop_on_return:
            stopped["flag"] = True
        return True

    if monkeypatch is not None:
        monkeypatch.setattr(agc, "return_to_sprinkler", fake_return)

    orig_press = kb.press

    def tracked_press(key):
        call_order.append(("press", key))
        orig_press(key)

    kb.press = tracked_press

    gather_ns = dict(zip(("tcfbkey", "afcfbkey", "tclrkey", "afclrkey"), keys))
    if ns_state is not None:
        gather_ns[f"_{pattern.upper()}_STATE"] = ns_state

    env = {
        "self": owner,
        "pattern": pattern,
        "aiPatternLabels": {
            "fuzzy_ai_gather": "Fuzzy AI Gather",
            "blooms_ai": "BloomsAI",
        },
        "gatherNameSpace": gather_ns,
        "fieldSetting": {"turn": turn, "turn_times": turn_times},
        "field": "pine tree",
        "is_stopped": lambda: stopped["flag"],
        "os": os,
        "time": types.SimpleNamespace(time=lambda: 0.0, sleep=lambda _s: None),
        "paused_seconds": lambda: 0.0,
    }
    walk_fn = _extract_walk_to_hive(env)
    return walk_fn, call_order, kb


@pytest.mark.parametrize("pattern", ["fuzzy_ai_gather", "blooms_ai"])
@pytest.mark.parametrize(
    "keys, spot, turn, times, should_walk",
    [
        ("swad", (0, 0), "none", 2, False),
        ("wsda", (0, 0), "none", 2, False),
        ("wsad", (4, 0), "left", 2, False),
        ("wsad", (0, 4), "right", 1, False),
        ("wsad", (0, 0), "left", 2, True),
        ("wsad", (4, 0), "none", 2, True),
        ("wsad", (0, 4), "right", 0, True),
    ],
)
def test_walk_to_hive_after_anchor_and_tracked_move(pattern, keys, spot, turn, times, should_walk):
    spots = [(0, 0)] if spot == (0, 0) else [(0, 0), spot]
    state = {"sprinkler_session": object(), "sprinkler_spots": agc.sprinkler_spots(spots), "movement_count": 0}
    tx, ty = spot[0] - 1, spot[1] - 1
    assert agc.maybe_apply_sprinkler_anchor(
        state, (tx, ty, math.hypot(tx, ty), "Sprinkler", 0.9),
        field_drift_compensation=True, use_sprinkler_model=True, anchor_refresh_interval=0, max_passive_distance=5,
    )
    assert agc.walk_tracked(state, FakeKeyboard(), 1, 1, *keys)
    agc.shutdown_runtime(state, lambda *args, **kwargs: None)
    assert state["gather_end_offset"] == (2, 2)

    walk, calls, kb = _make_walk_to_hive_harness(pattern, owner_attr=state, keys=keys, turn=turn, turn_times=times)
    assert walk() is False
    expected = [(("s", "a"), 2 * math.sqrt(2))] if should_walk else []
    assert _segments_from_events(kb.events) == expected
    assert "gather_end_offset" not in state
    camera = {"left": ["."], "right": [","], "none": []}[turn] * times
    assert calls == [("press", key) for key in camera] + [
        ("faceDirection", "pine tree", "south"), ("runPath", "field_to_hive/pine tree"),
    ]


@pytest.mark.parametrize("loaded", [False, True])
def test_inverted_return_uses_session_not_last_anchor(loaded):
    # Recalibration can reset the position without recording last_anchor, which also survives shutdown.
    state = {"sprinkler_session": object() if loaded else None, "current_x": 0, "current_y": 0, "movement_count": 0}
    if not loaded:
        state["last_anchor"] = {"x": 1, "y": 1}
    assert agc.walk_tracked(state, FakeKeyboard(), 2, 2, *"swda")
    agc.shutdown_runtime(state, lambda *args, **kwargs: None)
    walk, calls, kb = _make_walk_to_hive_harness("fuzzy_ai_gather", ns_state=state, keys="swda")
    assert walk() is False
    expected = [] if loaded else [(("w", "d"), 2 * math.sqrt(2))]
    assert _segments_from_events(kb.events) == expected
    assert "gather_end_offset" not in state
    assert calls[-1] == ("runPath", "field_to_hive/pine tree")


@pytest.mark.parametrize("pattern", ["fuzzy_ai_gather", "blooms_ai"])
def test_walk_to_hive_returns_before_camera_turn(pattern, monkeypatch):
    state = {"gather_end_offset": (2.0, 3.0)}
    walk_fn, call_order, kb = _make_walk_to_hive_harness(
        pattern=pattern,
        owner_attr=state,
        turn="left",
        turn_times=2,
        monkeypatch=monkeypatch,
    )
    assert walk_fn() is False
    assert call_order[0] == ("return_to_sprinkler", state, kb, ("s", "w", "d", "a"))
    assert call_order[1] == ("press", ".")
    assert call_order[2] == ("press", ".")
    assert call_order[3] == ("faceDirection", "pine tree", "south")
    assert call_order[4] == ("runPath", "field_to_hive/pine tree")


@pytest.mark.parametrize("pattern", ["fuzzy_ai_gather", "blooms_ai"])
def test_walk_to_hive_respects_stop_after_return(pattern, monkeypatch):
    state = {"gather_end_offset": (2.0, 3.0)}
    walk_fn, call_order, kb = _make_walk_to_hive_harness(
        pattern=pattern,
        owner_attr=state,
        turn="right",
        turn_times=2,
        stop_on_return=True,
        monkeypatch=monkeypatch,
    )
    assert walk_fn() is False
    assert call_order == [("return_to_sprinkler", state, kb, ("s", "w", "d", "a"))]


def test_walk_to_hive_skips_return_for_fallback_pattern(monkeypatch):
    stale_state = {"gather_end_offset": (5.0, 5.0)}
    walk_fn, call_order, _kb = _make_walk_to_hive_harness(
        pattern="e_lol",
        owner_attr=stale_state,
        turn="left",
        turn_times=1,
        monkeypatch=monkeypatch,
    )
    assert walk_fn() is False
    assert all(entry[0] != "return_to_sprinkler" for entry in call_order)
    assert call_order[0] == ("press", ".")


@pytest.mark.parametrize("pattern", ["fuzzy_ai_gather", "blooms_ai"])
def test_walk_to_hive_falls_back_to_namespace_state(pattern, monkeypatch):
    ns_state = {"gather_end_offset": (1.5, -2.0)}
    walk_fn, call_order, kb = _make_walk_to_hive_harness(
        pattern=pattern,
        owner_attr="not-a-dict",
        ns_state=ns_state,
        turn="left",
        turn_times=1,
        monkeypatch=monkeypatch,
    )
    assert walk_fn() is False
    assert call_order[0] == ("return_to_sprinkler", ns_state, kb, ("s", "w", "d", "a"))
    assert call_order[1] == ("press", ".")


def test_return_to_sprinkler_stops_between_diagonal_and_axial_segments():
    stopped = {"flag": False}

    def stop_on_first_wait(_tiles):
        stopped["flag"] = True

    kb = FakeKeyboard(on_wait=stop_on_first_wait)
    runtime = {"gather_end_offset": (-3.0, 5.0)}
    moved = agc.return_to_sprinkler(
        runtime,
        kb,
        "w",
        "s",
        "a",
        "d",
        is_stopped=lambda: stopped["flag"],
    )
    assert moved is True
    segments = _segments_from_events(kb.events)
    assert len(segments) == 1
    assert set(segments[0][0]) == {"s", "d"}
    assert kb.held == []


@pytest.mark.parametrize("pattern", ["fuzzy_ai_gather", "blooms_ai"])
def test_walk_to_hive_skips_return_when_disabled(pattern, monkeypatch):
    state = {"gather_end_offset": (4.0, 2.0)}
    walk_fn, call_order, _kb = _make_walk_to_hive_harness(
        pattern=pattern,
        owner_attr=state,
        turn="left",
        turn_times=1,
        monkeypatch=monkeypatch,
    )
    assert walk_fn(returnToSprinkler=False) is False
    assert all(entry[0] != "return_to_sprinkler" for entry in call_order)
    assert call_order[0] == ("press", ".")


def test_gather_clears_stale_offset_before_loop():
    gather_path = os.path.join(SRC_DIR, "modules", "macro", "gather.py")
    with open(gather_path, "r", encoding="utf-8") as handle:
        source = handle.read()
    tree = ast.parse(source, filename=gather_path)
    target_if = None
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
            src = ast.get_source_segment(source, node) or ""
            if 'stale_state.pop("gather_end_offset", None)' in src:
                target_if = node
                break
    assert target_if is not None, "pre-loop stale gather_end_offset clear not found in gather.py"
    code = compile(ast.Module(body=[target_if], type_ignores=[]), gather_path, "exec")
    owner = types.SimpleNamespace(_blooms_ai_state={"gather_end_offset": (6.0, -4.0), "ready": True})
    ns_state = {"gather_end_offset": (3.0, 2.0)}
    exec(code, {
        "self": owner,
        "pattern": "blooms_ai",
        "aiPatternLabels": {"fuzzy_ai_gather": "Fuzzy AI Gather", "blooms_ai": "BloomsAI"},
        "gatherNameSpace": {"_BLOOMS_AI_STATE": ns_state},
    })
    assert "gather_end_offset" not in owner._blooms_ai_state
    assert owner._blooms_ai_state["ready"] is True
    assert "gather_end_offset" not in ns_state
    assert "whirligigUsed = self.useItemInInventory(\"whirligig\")" in source
    assert "walkToHive(returnToSprinkler=not whirligigUsed)" in source


class _TimedKeyboard:
    """The real keyboard at 28 studs per second (7 tiles) on a fake clock. Counts the tiles the keys were held for."""

    def __init__(self, monkeypatch, overshoot):
        import modules.controls.keyboard as controls

        self.now, self.keys, self.tiles, self.stopped = 0.0, set(), 0.0, False
        monkeypatch.setattr(controls, "time", types.SimpleNamespace(perf_counter=lambda: self.now, sleep=self._sleep))
        monkeypatch.setattr(controls, "check_run_state", lambda: (self.stopped, False))
        self.kb = controls.keyboard(28, False, None)
        self.kb.keyDown = lambda key, *_: self.keys.add(key)
        self.kb.keyUp = lambda key, *_: self.keys.discard(key)
        self.overshoot = overshoot

    def _sleep(self, seconds):
        seconds = max(seconds, 0.0) + self.overshoot
        self.now += seconds
        self.tiles += seconds * 7 if self.keys else 0

    def patrol(self, tx, ty, should_stop=None):
        return agc.interruptible_movement(self.kb, tx, ty, "w", "s", "a", "d", should_stop=should_stop)


@pytest.mark.parametrize("overshoot", [0.0005, 0.0015, 0.015])
@pytest.mark.parametrize("tiles", [1.2, 1.35, 5.0])
def test_patrol_records_the_distance_it_really_walked(monkeypatch, overshoot, tiles):
    timed = _TimedKeyboard(monkeypatch, overshoot)
    x, y, interrupted = timed.patrol(tiles, 0)
    # The keys are held 1/32 tile less than recorded, the head start tileWait allows for.
    assert (x, y, interrupted) == pytest.approx((timed.tiles + 1 / 32, 0, False))
    # At most one late sleep over the distance asked for, not one per chunk.
    assert tiles <= x + 1e-9 and x < tiles + 0.001 + overshoot * 7
    assert not timed.keys


def test_patrol_cut_short_records_only_what_it_walked(monkeypatch):
    timed = _TimedKeyboard(monkeypatch, 0.0005)
    x, y, interrupted = timed.patrol(0, -5, should_stop=lambda: timed.now > 0.3)
    assert interrupted and x == 0 and y == pytest.approx(-timed.tiles, abs=0.04) and -2.3 < y < -2
    assert not timed.keys

    timed = _TimedKeyboard(monkeypatch, 0.0005)

    def stop_midway():
        timed.stopped = timed.now > 0.3
        return False

    x, _, interrupted = timed.patrol(5, 0, should_stop=stop_midway)
    assert not interrupted and x == pytest.approx(timed.tiles, abs=0.04) and x < 2.3

    # Already stopped: nothing left over from an earlier, finished walk may be reported.
    timed.kb.walkLeft = 0
    assert timed.patrol(5, 0)[0] == pytest.approx(0, abs=0.04)
