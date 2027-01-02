import ast
import contextlib
import math
import os
import types

import pytest

import modules.misc.ai_gather_common as agc
from modules.gather_session import ai_state_name

SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")


class FakeKeyboard:
    def __init__(self, on_wait=None):
        self.events = []
        self.held = []
        self._on_wait = on_wait

    def keyDown(self, key, log=False):
        self.events.append(("down", key))
        self.held.append(key)

    def tileWait(self, tiles, on_progress=None):
        self.events.append(("wait", tiles))
        if self._on_wait is not None:
            self._on_wait(tiles)
        return True

    def keyUp(self, key, log=False):
        self.events.append(("up", key))
        if key in self.held:
            self.held.remove(key)

    def press(self, key, delay=0.02):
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
    env = dict({"patternYawTurn": 0, **namespace}, contextlib=contextlib, WalkBlocked=WalkBlocked)
    exec(code, env)
    return env["walkToHive"]


class _FakeLogger:
    def __init__(self):
        self.messages = []

    def webhook(self, *args, **kwargs):
        self.messages.append((args, kwargs))


class WalkBlocked(Exception):
    """Stands in for the one in modules/submacros/walk_check.py."""


class _FakeOwner:
    def __init__(self, keyboard, events):
        self.keyboard = keyboard
        self.events = events
        self.setdat = {}
        self.logger = _FakeLogger()
        self.canDetectNight = True

    def set_task_status(self, *args, **kwargs):
        pass

    def newWalkCheck(self, route):
        return None

    def faceDirection(self, field, direction):
        self.events.append(("faceDirection", field, direction))

    def runPath(self, path):
        self.events.append(("runPath", path))
        return False


def test_shutdown_runtime_handles_missing_coords():
    runtime = {}
    agc.shutdown_runtime(runtime, lambda *args, **kwargs: None)
    assert runtime["gather_end_offset"] == (0.0, 0.0)
    assert runtime["current_x"] == 0.0
    assert runtime["current_y"] == 0.0


def test_shutdown_runtime_forgets_the_distance_walked():
    runtime = {"tiles_walked": 40.0, "movement_count": 5}
    agc.shutdown_runtime(runtime, lambda *args, **kwargs: None)
    assert (runtime["tiles_walked"], runtime["movement_count"]) == (0.0, 0)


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


@pytest.mark.parametrize("pattern", ["fuzzy_ai_gather", "red_ai_gather", "blooms_ai"])
def test_the_walk_home_keeps_the_offset_when_a_scanner_is_still_busy(monkeypatch, pattern):
    import threading
    from pathlib import Path

    macro = types.SimpleNamespace(logger=types.SimpleNamespace(webhook=lambda *_args, **_kwargs: None))
    ns = dict(self=macro, size=1, sizeword="m", width=1, pattern_ai_warmup_only=True,
              tcfbkey="w", afcfbkey="s", tclrkey="a", afclrkey="d")
    monkeypatch.setattr(agc, "start_runtime", lambda *_: None)
    path = Path(SRC_DIR).parent / "settings" / "defaults" / "patterns" / f"{pattern}.py"
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
    release = threading.Event()
    busy = threading.Thread(target=release.wait, args=(5,), daemon=True)
    busy.start()
    state = ns["ai"].runtime
    state.update(ready=True, current_x=4.0, current_y=3.0, scanner_thread=busy, scanner_stop_event=threading.Event())
    try:
        with monkeypatch.context() as patch:
            patch.setattr(busy, "join", lambda timeout=None: None)
            ns["onGatherEnd"]()
        assert busy.is_alive() and state["_retired"]
        # The macro reads the offset from here for the walk home
        assert getattr(macro, f"_{pattern}_state")["gather_end_offset"] == (4.0, 3.0)
    finally:
        release.set()


@pytest.mark.parametrize("pattern", ["fuzzy_ai_gather", "blooms_ai"])
@pytest.mark.parametrize("worker", ["sprinkler", "token_retry", "capture"])
def test_late_scan_cannot_change_next_gather_offset(monkeypatch, pattern, worker):
    import threading
    from pathlib import Path

    monkeypatch.setattr(agc, "start_runtime", lambda *_: None)
    ns = dict(self=types.SimpleNamespace(), size=1, sizeword="m", width=1, pattern_ai_warmup_only=True,
              tcfbkey="w", afcfbkey="s", tclrkey="a", afclrkey="d",
              pattern_field_drift_compensation=True, pattern_use_sprinkler_model_for_drift_compensation=True)
    path = Path(SRC_DIR).parent / "settings" / "defaults" / "patterns" / f"{pattern}.py"
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
    ai = ns["ai"]
    state = ai.runtime
    state.update(ready=True, current_x=4, current_y=1, sprinkler_session=object(), homography=None,
                 capture={"width": agc.SPRINKLER_INPUT_WIDTH, "height": agc.SPRINKLER_INPUT_HEIGHT})
    started, release = threading.Event(), threading.Event()

    def delayed(*_):
        started.set()
        release.wait(timeout=5)
        return object()

    monkeypatch.setattr(agc, "_infer_sprinkler_coalesced", delayed)
    monkeypatch.setattr(agc, "decode_detections", lambda *_: [((2, 1, 2, 1), 0, 0.95)])
    monkeypatch.setattr(agc, "relative_distance", lambda x, y, _: (x, y))
    monkeypatch.setattr(agc, "model_point_to_capture", lambda _, x, y: (x, y))
    anchor = ai.anchor_kwargs()
    agc.publish_frame(state, object())
    if worker == "capture":
        monkeypatch.setattr(agc, "grab_frame", delayed)
        agc.ensure_capture_thread(state)
        thread = state["capture_thread"]
    elif worker == "sprinkler":
        agc.ensure_sprinkler_scanner_thread(state, 0.01, ai.sprinkler_kwargs(), anchor,
                                            apply_fn=ns.get("_apply_bloom_sprinkler_result"))
        thread = state["sprinkler_scanner_thread"]
    else:
        def retry(rt):
            # Four more tiles from x=4 puts the target beyond both patterns' hard leashes.
            agc.best_target_with_anchor_retry(rt, [((4, 0, 4, 0), 0, 0.95)], ns["_find_best_token"], anchor)

        agc.ensure_scanner_thread(state, retry, 0.01)
        thread = state["scanner_thread"]

    def next_gather():
        rt = ai.runtime
        if not rt.get("ready"):
            rt.update(ready=True, current_x=0, current_y=0, movement_count=0)
        assert agc.walk_tracked(rt, FakeKeyboard(), 1, 0, *"wsad")
        return rt

    try:
        assert started.wait(timeout=2)
        # The worker stays blocked until release, so skip the second onGatherEnd would wait for it.
        with monkeypatch.context() as patch:
            patch.setattr(thread, "join", lambda timeout=None: None)
            ns["onGatherEnd"]()
        assert thread.is_alive()
        assert state.pop("gather_end_offset") == (4, 1)
        if worker != "sprinkler":
            current = next_gather()
    finally:
        release.set()
        thread.join(timeout=2)
    assert not thread.is_alive()
    if worker == "sprinkler":
        current = next_gather()
    if worker == "capture":
        assert agc.get_latest_frame(current, copy=False)[0] is None
    ns["onGatherEnd"]()
    assert current["gather_end_offset"] == (1, 0)
    assert current is getattr(ns["self"], f"_{pattern}_state") is ns[f"_{pattern.upper()}_STATE"]


def test_shutdown_reuses_models_without_replaying_old_sprinkler_frame():
    owner = types.SimpleNamespace()
    state = agc.get_runtime_state(owner, "_state", "_STATE", {})
    state.update(ready=True, sprinkler_session=object())
    agc.publish_frame(state, object())
    agc.shutdown_runtime(state, None)
    assert agc.get_runtime_state(owner, "_state", "_STATE", {}) is state
    assert state["ready"]
    assert agc.get_latest_frame(state, copy=False)[0] is None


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


@pytest.mark.parametrize(
    "offset, should_walk",
    [
        ((0.5, 0.0), False),
        ((0.51, 0.0), True),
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
        {"gather_end_offset": (float("nan"), 1.0)},
    ],
)
def test_return_to_sprinkler_rejects_invalid_offsets(runtime):
    kb = FakeKeyboard()
    assert agc.return_to_sprinkler(runtime, kb, "w", "s", "a", "d") is False
    assert kb.events == []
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
        setattr(owner, ai_state_name(pattern), owner_attr)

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
        gather_ns[ai_state_name(pattern).upper()] = ns_state

    env = {
        "self": owner,
        "pattern": pattern,
        "aiPatternLabels": {
            "fuzzy_ai_gather": "Fuzzy AI Gather",
            "blooms_ai": "BloomsAI",
            "red_ai_gather": "Red AI",
            "blue_ai_gather": "Blue AI",
            "white_ai_gather": "White AI",
        },
        "ai_state_name": ai_state_name,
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
def test_walk_to_hive_after_anchor_and_tracked_move(keys, spot, turn, times, should_walk):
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

    walk, calls, kb = _make_walk_to_hive_harness("fuzzy_ai_gather", owner_attr=state, keys=keys, turn=turn, turn_times=times)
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


def test_walk_to_hive_returns_before_camera_turn(monkeypatch):
    state = {"gather_end_offset": (2.0, 3.0)}
    walk_fn, call_order, kb = _make_walk_to_hive_harness(
        pattern="fuzzy_ai_gather",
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


def test_a_walk_home_that_does_not_convert_still_notes_the_hive(monkeypatch):
    """Otherwise earlier missed resets would stay counted and could cause a needless rejoin."""
    walk_fn, _, _ = _make_walk_to_hive_harness(pattern="e_lol", turn="none", monkeypatch=monkeypatch)
    owner, seen = walk_fn.__globals__["self"], []
    owner.isBesideEImage = lambda name: True
    owner.noteHiveSeen = lambda: seen.append(True)
    owner.runPath = lambda path: None
    owner.checkPauseAndWait = lambda: False
    assert walk_fn(convertAtHive=False) is True
    assert seen == [True]


def test_walk_to_hive_respects_stop_after_return(monkeypatch):
    state = {"gather_end_offset": (2.0, 3.0)}
    walk_fn, call_order, kb = _make_walk_to_hive_harness(
        pattern="fuzzy_ai_gather",
        owner_attr=state,
        turn="right",
        turn_times=2,
        stop_on_return=True,
        monkeypatch=monkeypatch,
    )
    assert walk_fn() is False
    assert call_order == [("return_to_sprinkler", state, kb, ("s", "w", "d", "a"))]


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


@pytest.mark.parametrize("turn, times", [("left", 2), ("right", 3), ("none", 2)])
@pytest.mark.parametrize("target", [2, 0, -3, None])
def test_the_walk_home_undoes_the_patterns_own_turn(turn, times, target):
    """Target Sense turns the camera to its own angle, and only the field's turn was undone, so the walk went the wrong way."""
    yaw, atWalk = [0], []
    host = _FakeOwner(FakeKeyboard(), [])
    host.keyboard.press = lambda key: yaw.__setitem__(0, yaw[0] + {".": 1, ",": -1}[key])
    host.runPath = lambda path: atWalk.append(yaw[0] % 8) or False

    # gather()'s own steps: the field's turn, the function patterns turn with, and the walk home.
    path = os.path.join(SRC_DIR, "modules", "macro", "gather.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    gather = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "gather")
    first = next(i for i, n in enumerate(gather.body) if isinstance(n, ast.If) and "'turn'" in ast.dump(n.test))
    last = next(i for i, n in enumerate(gather.body) if isinstance(n, ast.FunctionDef) and n.name == "setPatternYaw")
    walk = next(n for n in gather.body if isinstance(n, ast.FunctionDef) and n.name == "walkToHive")
    # a pattern asks on every pass, and only the first counts
    turns = "" if target is None else f"setPatternYaw({target})\nsetPatternYaw(5)\n"
    gather.body = gather.body[first:last + 1] + [walk] + ast.parse(turns + "walkToHive()").body
    gather.args = ast.parse("def f(self): pass").body[0].args
    env = dict(fieldSetting={"turn": turn, "turn_times": times}, pattern="target_sense", aiPatternLabels=set(),
               gatherNameSpace={}, field="pepper", is_stopped=lambda: False, os=os,
               contextlib=contextlib, WalkBlocked=WalkBlocked)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[gather], type_ignores=[])), path, "exec"), env)
    env["gather"](host)
    assert atWalk == [0]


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
        "ai_state_name": ai_state_name,
    })
    assert "gather_end_offset" not in owner._blooms_ai_state
    assert owner._blooms_ai_state["ready"] is True
    assert "gather_end_offset" not in ns_state


@pytest.mark.parametrize("pattern, used, slot, outcome", [
    ("blooms_ai", False, 0, "no_prompt"),
    ("blooms_ai", True, 0, "no_prompt"),
    ("blooms_ai", True, 5, "no_prompt"),  # an empty slot was pressed, which can't be told from a used one
    ("blooms_ai", False, 0, "inactive"),
    ("blooms_ai", False, 0, "finished"),
    ("e_lol", False, 0, "no_prompt"),
])
def test_whirligig_return(monkeypatch, pattern, used, slot, outcome):
    from itertools import count
    from unittest.mock import Mock
    from modules.macro import hive, vicious
    from modules.misc.settings_defaults import hotbar_slot_for

    class Host(_FakeOwner, hive.HiveMixin, vicious.ViciousMixin):
        serverGeneration = conversions = 0

    host = Host(FakeKeyboard(), [])
    host._blooms_ai_state = {"gather_end_offset": (3.0, 0.0)}
    host.setdat = {"inactive_honey_reset": True, "disable_tool_at_hive": True, "Auto_Field_Boost": False,
                   "convert_balloon": "every_gather", "convert_wait": 0, "stinger_hunt": False, f"hotbar{slot}_item": "whirligig"}
    host.enableNightDetection = False
    host.vicFields = []
    host.pendingQuestObjectives = lambda kind: []
    host.hourlyReport = Mock()
    host.useItem = Mock(return_value=used)
    host.isBesideEImage = Mock(return_value=outcome != "no_prompt")
    host.isBesideE = lambda *args, **kwargs: True
    host.getTextBesideE = lambda: "pollen" if outcome == "finished" else "stop making honey"
    host.getHoney = lambda: 100
    host.getBackpack = lambda: 90
    host.isActiveHoney = lambda: False
    host.isInactiveHoneyResetPaused = host.checkPauseAndWait = host.liveGatherReportEnabled = lambda: False
    host.useQuestItems = host.saveTiming = host.useInventoryTimers = host.clear_task_status = lambda *args: None
    host.convertSecsToMinsAndSecs = str
    host.reset = Mock(return_value=True)
    clock = types.SimpleNamespace(time=count(step=2).__next__, sleep=lambda seconds: None)
    monkeypatch.setattr(hive, "time", clock)
    monkeypatch.setattr(agc, "start_runtime", lambda *args: pytest.fail("unexpected AI startup"))

    # Start just after stopGather(), with the saved offset and the real conversion and walk logic.
    path = os.path.join(SRC_DIR, "modules", "macro", "gather.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    gather = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "gather")
    start = next(i for i, n in enumerate(gather.body) if isinstance(n, ast.FunctionDef) and n.name == "walkToHive")
    gather.body = gather.body[start:]
    env = dict(time=clock, os=os, contextlib=contextlib, WalkBlocked=WalkBlocked, is_stopped=lambda: False, pattern=pattern, aiPatternLabels={"blooms_ai"}, ai_state_name=ai_state_name,
               patternYawTurn=0, returnType="whirligig", hotbar_slot_for=hotbar_slot_for, fieldSetting={"turn": "none"}, honeyWreathPending=False, isHiveHubField=False, endedForFullBag=False, readyQuestMobs=[],
               gatherNameSpace=dict(tcfbkey="w", afcfbkey="s", tclrkey="a", afclrkey="d"))
    exec(compile(ast.Module(body=[gather], type_ignores=[]), path, "exec"), env)
    env["gather"](host, "pine tree")

    host.useItem.assert_called_once_with("whirligig")
    host.isBesideEImage.assert_called_once_with("makehoney")
    if outcome == "inactive":
        assert any("Inactive Honey Reset (Beta)" in args for args, _ in host.logger.messages)
    retrace = outcome == "no_prompt" and (not used or slot) and pattern == "blooms_ai"
    assert _segments_from_events(host.keyboard.events) == ([(('a',), 3.0)] if retrace else [])
    if outcome == "no_prompt":
        host.reset.assert_not_called()
        assert host.events == [("faceDirection", "pine tree", "south"), ("runPath", "field_to_hive/pine tree")]
    else:
        host.reset.assert_called_once_with(convert=False)
        assert host.events == []


@pytest.mark.parametrize("setting", ["every_gather", "never", "auto"])
@pytest.mark.parametrize("returnType, wreath", [("reset", False), ("rejoin", False), ("walk", True)])
def test_every_gather_converts_the_balloon_on_each_way_home(returnType, wreath, setting):
    from unittest.mock import Mock

    host = _FakeOwner(FakeKeyboard(), [])
    host.setdat = {"convert_balloon": setting}
    host.serverGeneration = host.conversions = host.lastConvertTime = 0
    host.getBackpack = lambda: 100
    host.collect = host.reset = host.rejoin = Mock(return_value=True)

    # Run everything after walkToHive, as gather() does once it has stopped.
    path = os.path.join(SRC_DIR, "modules", "macro", "gather.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    gather = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "gather")
    start = next(i for i, n in enumerate(gather.body) if isinstance(n, ast.FunctionDef) and n.name == "walkToHive")
    gather.body = gather.body[start + 1:]
    env = dict(walkToHive=lambda **kwargs: True, honeyWreathPending=wreath, readyQuestMobs=[], returnType=returnType,
               is_stopped=lambda: False, convert_due=lambda *args: True, time=types.SimpleNamespace(time=lambda: 0),
               endedForBalloon=False, endedForFullBag=False, isHiveHubField=False,
               isSproutGather=False, fieldSetting={}, MAIN_GAME_PLACE_ID="1")
    exec(compile(ast.Module(body=[gather], type_ignores=[]), path, "exec"), env)
    host.isBalloonEveryDue = lambda: False
    env["gather"](host, "pine tree")

    assert host.reset.call_args.kwargs["forced_convert_balloon"] is (setting == "every_gather")


def test_wreath_claim_keeps_the_full_backpack():
    from unittest.mock import Mock
    from modules.macro import navigation

    class Host(_FakeOwner, navigation.NavigationMixin):
        serverGeneration = conversions = 0

    host = Host(FakeKeyboard(), [])
    host.location = "pine tree"
    host.cannon = Mock(return_value=True)
    host.noteTaskRun = lambda task: None
    host.reset = lambda convert=False, **kwargs: host.events.append(("reset", convert))
    host.collect = lambda name: (host.travelViaCannon(name), host.events.append(("collect", name)))

    # Run everything after walkToHive, which has reached the hive with the bag still full.
    path = os.path.join(SRC_DIR, "modules", "macro", "gather.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    gather = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "gather")
    start = next(i for i, n in enumerate(gather.body) if isinstance(n, ast.FunctionDef) and n.name == "walkToHive")
    gather.body = gather.body[start + 1:]
    env = dict(walkToHive=lambda **kwargs: True, honeyWreathPending=True, readyQuestMobs=[], returnType="walk",
               is_stopped=lambda: False, convert_due=lambda *args: True, time=types.SimpleNamespace(),
               balloonSetting="", endedForBalloon=False, endedForFullBag=False, isHiveHubField=False,
               isSproutGather=False)
    exec(compile(ast.Module(body=[gather], type_ignores=[]), path, "exec"), env)
    host.isBalloonEveryDue = lambda: False
    env["gather"](host, "pine tree")

    # No reset before the claim; the one after it converts
    assert host.events == [("collect", "wreath"), ("reset", True)]


def test_a_pause_does_not_count_toward_the_full_bag_wait():
    from modules.gather_session import HeldCondition

    path = os.path.join(SRC_DIR, "modules", "macro", "gather.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    helper = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "isBagAtLimit")
    timeout = next(n for n in ast.walk(tree) if isinstance(n, ast.If) and ast.unparse(n.test).startswith("fullBag.seconds > 0"))
    timeout = ast.FunctionDef("timedOut", ast.arguments([], [], None, [], [], None, []), [ast.Return(timeout.test)], [])
    owner = _FakeOwner(FakeKeyboard(), [])
    owner.getBackpack = lambda: 100
    clock = types.SimpleNamespace(now=1000, gathered=60)
    env = dict(self=owner, fieldSetting={"backpack": 95}, bagAtLimit=HeldCondition(10), fullBag=HeldCondition(10),
               getGatherTime=lambda: clock.gathered,
               time=types.SimpleNamespace(monotonic=lambda: clock.now, time=lambda: clock.now))
    module = ast.fix_missing_locations(ast.Module(body=[helper, timeout], type_ignores=[]))
    exec(compile(module, path, "exec"), env)
    assert not env["isBagAtLimit"]() and not env["timedOut"]()
    clock.now += 600  # paused right after the bag first read full
    assert not env["isBagAtLimit"]() and not env["timedOut"]()
    clock.now, clock.gathered = clock.now + 10, clock.gathered + 10
    assert env["isBagAtLimit"]() and env["timedOut"]()


@pytest.mark.parametrize("elapsed, backpack, ready, wait, ends, claims", [
    (601, 50, True, 0, False, False),   # time is up, but the bag still has a while to fill
    (601, 95, True, 0, True, True),
    (601, 95, True, 5, False, False),   # one full reading is not enough with Full Bag Wait
    (1201, 50, True, 0, True, True),    # the bag never filled
    (601, 50, False, 0, True, False),
])
def test_wreath_wait_ends(elapsed, backpack, ready, wait, ends, claims):
    from modules.gather_session import HeldCondition

    # Run the gather loop's own time limit branch.
    path = os.path.join(SRC_DIR, "modules", "macro", "gather.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    branch = next(n for n in ast.walk(tree) if isinstance(n, ast.If)
                  and all(name in ast.unparse(n.test) for name in ("infiniteGather", "getGatherTime() > maxGatherTime")))
    helper = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "isBagAtLimit")
    owner = _FakeOwner(FakeKeyboard(), [])
    owner.getBackpack = lambda: backpack
    env = dict(self=owner, infiniteGather=False, stopWhen=None, maxGatherTime=600, getGatherTime=lambda: elapsed,
               honeyWreathReturnEnabled=True, isHoneyWreathReady=lambda: ready, fieldSetting={"backpack": 95},
               gatherTime="", returnType="walk", honeyWreathPending=False, honeyWreathWaitLogged=False,
               keepGathering=True, bagAtLimit=HeldCondition(wait), time=types.SimpleNamespace(monotonic=lambda: 0))
    branch.orelse = []
    exec(compile(ast.Module(body=[helper, branch], type_ignores=[]), path, "exec"), env)
    assert env["keepGathering"] is not ends
    assert env["honeyWreathPending"] is claims


class _TimedKeyboard:
    """The real keyboard at 28 studs per second (7 tiles) on a fake clock. Counts the tiles the keys were held for."""

    def __init__(self, monkeypatch, overshoot):
        import modules.controls.keyboard as controls

        from modules.controls import sleep

        self.now, self.keys, self.tiles = 0.0, set(), 0.0
        self.run = types.SimpleNamespace(value=2)
        self.presses = []
        monkeypatch.setattr(sleep, "_run_state", self.run)
        monkeypatch.setattr(controls, "time", types.SimpleNamespace(perf_counter=lambda: self.now, sleep=self._sleep))
        monkeypatch.setattr(controls, "keys", self)
        monkeypatch.setattr(controls, "_held", [])
        monkeypatch.setattr(controls.virtual_display, "active", lambda: False)
        self.kb = controls.keyboard(28, False, None)
        self.overshoot = overshoot

    def keyDown(self, key, _pause):
        self.presses.append(key)
        self.keys.add(key)

    def keyUp(self, key, _pause):
        self.keys.discard(key)

    def _sleep(self, seconds):
        seconds = max(seconds, 0.0) + self.overshoot
        self.now += seconds
        self.tiles += seconds * 7 if self.keys else 0

    def patrol(self, tx, ty, should_stop=None):
        return agc.interruptible_movement(self.kb, tx, ty, "w", "s", "a", "d", should_stop=should_stop)


@pytest.mark.parametrize("overshoot", [0.0005, 0.015])
@pytest.mark.parametrize("tiles", [1.35, 5.0])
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


@pytest.mark.parametrize("reason", ["stop", "paused_stop", "bloom"])
def test_patrol_interruption_skips_axial_leg(monkeypatch, reason):
    import modules.controls.keyboard as controls
    from modules.controls import sleep

    timed = _TimedKeyboard(monkeypatch, 0.0005)

    def tick(seconds):
        timed._sleep(seconds)
        if reason != "bloom":
            timed.run.value = 6 if reason == "paused_stop" else 0

    def stop_during_pause(seconds):
        assert not timed.keys
        timed.run.value = 0

    monkeypatch.setattr(controls.time, "sleep", tick)
    monkeypatch.setattr(sleep, "_pauses", [])
    monkeypatch.setattr(sleep, "_pausedTotal", 0.0)
    monkeypatch.setattr(sleep, "_pausedSince", None)
    monkeypatch.setattr(sleep, "time", types.SimpleNamespace(monotonic=lambda: timed.now, sleep=stop_during_pause))
    x, y, interrupted = timed.patrol(2, -1, should_stop=lambda: reason == "bloom" and timed.now > 0)
    component = (timed.tiles + 1 / 32) / math.sqrt(2)
    assert interrupted and 0 < component < 1
    assert (x, y) == pytest.approx((component, -component))
    assert timed.presses == ["s", "d"]
    assert not timed.keys and not controls._held


def test_patrol_stopped_before_first_key(monkeypatch):
    timed = _TimedKeyboard(monkeypatch, 0.0005)
    timed.run.value = 0
    assert timed.patrol(5, 0) == (0, 0, True)
    assert not timed.presses


def test_patrol_stop_on_release_ends_movement(monkeypatch):
    timed = _TimedKeyboard(monkeypatch, 0.0005)
    release = timed.kb.keyUp

    def stop_on_release(key, pause):
        release(key, pause)
        if not timed.keys:
            timed.run.value = 0

    timed.kb.keyUp = stop_on_release
    x, y, interrupted = timed.patrol(1, 1)
    assert interrupted and x == pytest.approx(y) and x >= 1
    assert timed.presses == ["w", "d"]
    assert not timed.keys
