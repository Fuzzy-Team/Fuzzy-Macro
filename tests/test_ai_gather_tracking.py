import ast
import contextlib
import math
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.misc import ai_gather_common as agc


BLUE_FLOWER_HALF_RIGHT = 3.4
BLUE_FLOWER_HALF_FORWARD = 6.0
BLUE_FLOWER_DIMS = (
    BLUE_FLOWER_HALF_FORWARD * 4000.0 / 18.0,
    BLUE_FLOWER_HALF_RIGHT * 4000.0 / 18.0,
)
PATTERN_PATH = (
    Path(__file__).resolve().parents[1]
    / "settings"
    / "defaults"
    / "patterns"
    / "fuzzy_ai_gather.py"
)


class _Clock:
    def __init__(self, start=1000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds
        return self.now


class _FakeKeyboard:
    def __init__(self, clock=None, speed_tps=7.0, fail_on_call=None):
        self.clock = clock
        self.speed_tps = speed_tps
        self.fail_on_call = fail_on_call
        self.calls = 0
        self.held = []
        self.walked = []

    def keyDown(self, key, *_args, **_kw):
        self.held.append(key)

    def keyUp(self, key, *_args, **_kw):
        if key in self.held:
            self.held.remove(key)

    def currentSpeed(self):
        return self.speed_tps * 4

    def tileWait(self, tiles, on_progress=None):
        self.calls += 1
        if self.fail_on_call is not None and self.calls == self.fail_on_call:
            raise RuntimeError("walk interrupted")
        self.walked.append((tuple(self.held), tiles))
        if self.clock is not None and self.speed_tps > 0:
            self.clock.advance(tiles / self.speed_tps)
        return True


SLOW_READ = 0.25


def _walk_loop_keyboard(clock, speed_at, run_state, *, tick=0.01, oversleep=0.0, wait_while_paused=None,
                        is_stopped=lambda: False):
    """A keyboard that walks and pauses with the macro's real code, loaded without installing the platform event tap.
    speed_at(now) is the movespeed in studs/s. run_state() runs before every tick and returns (stopped, paused).
    Like the real one, the speed is known at once unless nothing asked for it in the last second. Then it takes a slow
    look at the screen, and the player must not be walking meanwhile."""
    keys = _FakeKeyboard()
    fresh_until = 0.0

    def current_speed():
        nonlocal fresh_until
        if clock() > fresh_until:
            assert not keys.held, "read the screen with the walk keys down"
            clock.advance(SLOW_READ)
        fresh_until = clock() + 1
        return speed_at(clock())

    path = Path(agc.__file__).parents[1] / "controls" / "keyboard.py"
    module = ast.parse(path.read_text()).body
    cls = next(n for n in module if isinstance(n, ast.ClassDef) and n.name == "keyboard")
    # a pause lets go of the held keys and a walk ends on keys the display held back, so the module's own records are used
    names = ("_pausePoint", "_refused", "_dropKeys", "_lifted", "_ownHolds", "_sendDown", "_noteKeyChange", "_Hold", "_Withheld", "_waitForTyping")
    helpers = [n for n in module if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    settle = [n for n in module if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in ("REFUSED_SETTLE_SECONDS", "MOVE_KEYS")]
    ns = dict(time=SimpleNamespace(perf_counter=clock, sleep=lambda s: clock.advance(max(s, 1e-6) + oversleep)),
              WALK_TICK=tick, check_run_state=run_state, wait_while_paused=wait_while_paused, is_stopped=is_stopped,
              begin_walk_step=lambda _amount: None, raise_if_walk_blocked=lambda: None, walk_on_hold=contextlib.nullcontext,
              is_paused=lambda: False, threading=threading, sys=SimpleNamespace(platform="test"),
              sleepModule=SimpleNamespace(walkCheck=None), _shiftPresses=0, _held=[], _heldLock=threading.RLock(), _typingThread=None,
              keys=SimpleNamespace(keyDown=keys.keyDown, keyUp=keys.keyUp), virtual_display=SimpleNamespace(
                  active=lambda: False, stalled=lambda: False, input_allowed=lambda kind: True))
    exec(compile(ast.Module(body=module[:1] + helpers + settle + [cls], type_ignores=[]), str(path), "exec"), ns)
    ns["_withheld"] = ns["_Withheld"]()
    for name in ("tileWait", "_walkDistance", "keyDown", "keyUp"):
        setattr(keys, name, vars(ns["keyboard"])[name].__get__(keys))
    keys.currentSpeed = current_speed
    return keys


def _make_sprinkler_runtime(
    monkeypatch,
    detections_fn,
    *,
    current_x=0.0,
    current_y=0.0,
    sprinkler_spots=None,
    pose_tracking=True,
):
    """Build a minimal runtime with mocked sprinkler inference and identity homography."""
    monkeypatch.setattr(agc, "_infer_sprinkler_coalesced", lambda _rt, _frame: [])
    monkeypatch.setattr(agc, "decode_detections", lambda _rt, _prefix, _out, _thr: detections_fn())
    monkeypatch.setattr(agc, "relative_distance", lambda cx, cy, _h: (float(cx), float(cy)))
    runtime = {
        "sprinkler_session": object(),
        "capture": {
            "width": agc.SPRINKLER_INPUT_WIDTH,
            "height": agc.SPRINKLER_INPUT_HEIGHT,
        },
        "homography": None,
        "current_x": float(current_x),
        "current_y": float(current_y),
        "field_dimensions": BLUE_FLOWER_DIMS,
        "field_center": (0.0, 0.0),
        "sprinkler_spots": list(sprinkler_spots) if sprinkler_spots is not None else [(0.0, 0.0)],
        "movement_count": 0,
        "scan_lock": threading.Lock(),
        "last_anchor_time": 0.0,
    }
    if pose_tracking:
        agc.enable_pose_tracking(runtime)
    return runtime


def _det(tx, ty, *, class_id=0, confidence=0.95):
    return ((tx, ty, tx, ty), class_id, confidence)


def _find(runtime, *, frame_time=None, target_label=None):
    return agc.find_sprinkler(
        runtime,
        frame=object(),
        confidence_threshold=0.6,
        max_distance=12.0,
        target_label=target_label,
        frame_time=frame_time,
    )


def _load_fuzzy_pattern(monkeypatch, **settings):
    """Execute fuzzy_ai_gather.py with runtime startup stubbed so helpers can be tested."""
    monkeypatch.setattr(agc, "start_runtime", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(agc, "start_scanners", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(agc, "refresh_sprinkler_anchor", lambda *_args, **_kwargs: False)

    fake_self = SimpleNamespace(
        keyboard=_FakeKeyboard(),
        robloxWindow=None,
    )
    ns = {
        "__name__": "test_fuzzy_ai_gather",
        "self": fake_self,
        "size": 1,
        "sizeword": "m",
        "width": 1,
        "tcfbkey": "w",
        "afcfbkey": "s",
        "tclrkey": "a",
        "afclrkey": "d",
        "pattern_ai_warmup_only": True,
        "pattern_field_drift_compensation": True,
        "pattern_use_sprinkler_model_for_drift_compensation": True,
        "pattern_field_dimensions": BLUE_FLOWER_DIMS,
        "pattern_field_center": (0.0, 0.0),
        **settings,
    }
    code = compile(PATTERN_PATH.read_text(encoding="utf-8"), str(PATTERN_PATH), "exec")
    exec(code, ns)
    return ns, fake_self



def test_in_bounds_drift_corrected_immediately(monkeypatch):
    clock = _Clock(100.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    # True player is at x=0, sprinkler is at x=0, dead reckoning drifted by +5.4.
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0)],
        current_x=5.4,
    )

    result = _find(runtime, frame_time=clock())
    assert result is not None
    assert agc.apply_sprinkler_anchor_result(
        runtime, result, max_passive_distance=10.0, frame_time=clock()
    )
    assert runtime["current_x"] == pytest.approx(0.0)
    assert runtime["current_y"] == pytest.approx(0.0)


@pytest.mark.parametrize('player_x,tx', [(2.9, 3.2), (3.6, 2.9), (7.0, 6.5)])
def test_sprinkler_outside_field_is_never_used(monkeypatch, player_x, tx):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(tx, 0)], current_x=player_x)
    for step in range(8):
        assert _find(runtime, frame_time=200.0 + step * 0.75) is None


def _sightings(runtime, count, start=200.0):
    return [_find(runtime, frame_time=start + index * 0.75) for index in range(count)]


@pytest.mark.parametrize("player_x,tx", [(-6.5, 0.0), (5.0, 1.0)])
@pytest.mark.parametrize("pose_tracking", [True, False])
def test_lost_position_recovers_from_a_steady_sprinkler(monkeypatch, player_x, tx, pose_tracking):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(tx, 0)], current_x=player_x, pose_tracking=pose_tracking)
    seen = _sightings(runtime, 5)
    assert seen[:4] == [None] * 4
    assert seen[4][:2] == (tx, 0)
    assert agc.apply_sprinkler_anchor_result(runtime, seen[4], max_passive_distance=8.0, frame_time=203.0)
    assert runtime["current_x"] == pytest.approx(-tx)


@pytest.mark.parametrize("recalibrate", [False, True])
def test_correcting_the_position_forgets_the_lost_sightings(monkeypatch, recalibrate):
    ns, owner = _load_fuzzy_pattern(monkeypatch)
    detections = [_det(0, 0)]
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: list(detections), current_x=6.0)
    owner._fuzzy_ai_gather_state = runtime
    recovered = _sightings(runtime, 5)[-1]
    if recalibrate:
        ns["_find_sprinkler_with_retry"] = lambda *_args, **_kwargs: (recovered, 203.0)
        assert ns["_recalibrate"](runtime)
    else:
        assert agc.apply_sprinkler_anchor_result(runtime, recovered, max_passive_distance=8.0, frame_time=203.0)
    assert runtime["current_x"] == pytest.approx(0.0)

    runtime["current_x"] = 1.0  # walked a tile; a neighbour's sprinkler now lands on the old spot
    detections[:] = [_det(5, 0)]
    assert _find(runtime, frame_time=203.75) is None


def test_lost_position_streak_restarts_after_an_in_field_sprinkler_or_a_gap(monkeypatch):
    detections = [_det(0, 0)]
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: list(detections), current_x=7.0)
    assert _sightings(runtime, 4) == [None] * 4
    detections[:] = [_det(-6, 0)]  # our own, where the tracked position says it should be
    assert _find(runtime, frame_time=203.0) is not None
    detections[:] = [_det(0, 0)]
    assert _sightings(runtime, 4, start=204.0) == [None] * 4
    assert _sightings(runtime, 4, start=220.0) == [None] * 4


def test_two_outside_sprinklers_with_one_placed_are_not_trusted(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(0, 0), _det(0.5, 1)], current_x=7.0)
    assert _sightings(runtime, 8) == [None] * 8


def test_simulated_gather_recovers_a_position_six_tiles_off(monkeypatch):
    clock = _Clock()
    true = [0.0, 0.0]
    moves = {"w": (0, 1), "s": (0, -1), "d": (1, 0), "a": (-1, 0)}

    class Player(_FakeKeyboard):
        def tileWait(self, tiles, on_progress=None):
            x, y = (sum(moves[key][axis] for key in self.held) for axis in (0, 1))
            true[0] += x / math.hypot(x, y) * tiles
            true[1] += y / math.hypot(x, y) * tiles
            return super().tileWait(tiles, on_progress)

    ns, owner = _load_fuzzy_pattern(monkeypatch)
    monkeypatch.undo()  # drop the loader's stubs, keep the real anchor refresh
    monkeypatch.setattr(time, "time", clock)
    monkeypatch.setattr(time, "monotonic", clock)
    monkeypatch.setattr(time, "sleep", clock.advance)
    owner.keyboard = Player(clock=clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(-true[0], -true[1])], current_x=6.0)
    runtime.update(ready=True, last_token_time=clock(), last_idle_return_time=clock())
    owner._fuzzy_ai_gather_state = runtime
    monkeypatch.setattr(agc, "start_scanners", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(agc, "get_latest_frame", lambda *_args, **_kwargs: (object(), 1, clock()))
    ns["pattern_ai_warmup_only"] = False
    code = compile(PATTERN_PATH.read_text(encoding="utf-8"), str(PATTERN_PATH), "exec")

    while clock() < 1010.0:
        exec(code, ns)
        clock.advance(0.1)

    assert (runtime["current_x"], runtime["current_y"]) == pytest.approx(tuple(true), abs=0.3)
    assert math.hypot(*true) < 1.5


def test_sprinkler_must_match_confidence_and_label(monkeypatch):
    # A weak detection only counts right next to a known spot.
    detections = [_det(4, 0, confidence=0.4), _det(0.5, 0, class_id=1)]
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: detections)
    assert _find(runtime, frame_time=200.0, target_label="Sprinkler") is None
    detections.append(_det(1, 0))
    assert _find(runtime, frame_time=201.0, target_label="Sprinkler")[:2] == (1, 0)


def test_old_inference_cannot_reverse_a_newer_anchor(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    assert agc.apply_sprinkler_anchor_result(runtime, (-1, 0, 1, 'Sprinkler', 0.9),
                                             max_passive_distance=8, frame_time=200.5)
    assert not agc.apply_sprinkler_anchor_result(runtime, (-2, 0, 2, 'Sprinkler', 0.9),
                                                 max_passive_distance=8, frame_time=200.0)
    assert runtime['current_x'] == 1


def test_capture_finishing_after_stop_cannot_refill_mailbox(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    stop = threading.Event()
    runtime.update(ready=True, capture_stop_event=stop)

    def finish_late(_runtime):
        stop.set()
        return object()

    monkeypatch.setattr(agc, 'grab_frame', finish_late)
    agc.capture_loop(runtime, 0)
    assert agc.get_latest_frame(runtime, copy=False)[0] is None


def test_sprinkler_inference_outliving_gather_cannot_anchor_next(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(2, 0)])

    def finish_late(_runtime, _frame):
        agc.shutdown_runtime(runtime, None)
        agc.enable_pose_tracking(runtime)
        return []

    monkeypatch.setattr(agc, '_infer_sprinkler_coalesced', finish_late)
    assert _find(runtime, frame_time=201.0) is None
    assert runtime['last_sprinkler_detection'] == {}


@pytest.mark.parametrize("scan", ["sprinkler scanner", "token scanner retry"])
def test_scan_outliving_gather_cannot_move_the_next_gathers_targets(monkeypatch, scan):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(2, 0)])
    runtime.update(ready=True, sprinkler_scanner_stop_event=threading.Event())
    monkeypatch.setattr(agc, "wait_for_latest_frame", lambda *_args, **_kw: (object(), 1, 201.0))
    monkeypatch.setattr(agc, "get_latest_frame", lambda *_args, **_kw: (object(), 1, 201.0))
    apply, target = agc.apply_sprinkler_anchor_result, {"future_x": 1.0, "future_y": 0.0}

    def apply_late(*args, **kwargs):
        # The old gather ends and the next one plans a target after the scan's last stop check.
        runtime["sprinkler_scanner_stop_event"].set()
        agc.shutdown_runtime(runtime, None)
        agc.enable_pose_tracking(runtime)
        runtime["locked_target"] = target
        return apply(*args, **kwargs)

    monkeypatch.setattr(agc, "apply_sprinkler_anchor_result", apply_late)
    detection = {"confidence_threshold": 0.6, "max_distance": 12.0}
    anchor = {"field_drift_compensation": True, "use_sprinkler_model": True, "anchor_refresh_interval": 0.0,
              "max_passive_distance": 8.0}
    if scan == "sprinkler scanner":
        agc.sprinkler_scanner_loop(runtime, 0.01, detection, anchor)
    else:
        agc.refresh_sprinkler_anchor(runtime, force=True, **anchor, **detection)
    assert runtime["locked_target"] is target
    assert runtime["current_x"] == 0


def test_anchor_cannot_move_planned_token_beyond_hard_leash(monkeypatch):
    ns, owner = _load_fuzzy_pattern(monkeypatch)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    owner._fuzzy_ai_gather_state = runtime
    token = dict(name='Focus', future_x=2.5, future_y=0, score=1)
    runtime.update(latest_target=token, locked_target=token, latest_targets=[token])
    assert agc.apply_sprinkler_anchor_result(runtime, (-2, 0, 2, 'Sprinkler', 0.9),
                                             max_passive_distance=8, frame_time=200.0)
    assert runtime['locked_target']['future_x'] > ns['_token_metrics']()['hard_leash']
    assert not ns['_execute_planned_movement'](runtime)
    assert not owner.keyboard.walked


def test_multiple_sprinkler_spots_anchors_to_nearest(monkeypatch):
    clock = _Clock(900.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    spots = [(0.0, 0.0), (4.0, 0.0)]
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.2, 0.0)],
        current_x=4.1,
        sprinkler_spots=spots,
    )

    result = _find(runtime, frame_time=clock())
    assert result is not None
    assert agc.apply_sprinkler_anchor_result(
        runtime, result, max_passive_distance=10.0, frame_time=clock()
    )
    assert runtime["current_x"] == pytest.approx(3.8)
    assert runtime["current_y"] == pytest.approx(0.0)


def test_mid_walk_anchor_corrects_drift_and_shifts_targets_without_mutating(monkeypatch):
    clock = _Clock(1100.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    kb = _FakeKeyboard(clock=clock, speed_tps=7.0)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], current_x=1.5, current_y=0.0)

    t0 = clock()
    assert agc.walk_tracked(runtime, kb, 4.0, 0.0, "w", "s", "a", "d")
    assert runtime["current_x"] == pytest.approx(5.5)

    orig_latest = {"name": "Blue Boost", "future_x": 6.0, "future_y": 1.0}
    orig_locked = {"name": "Focus", "future_x": 5.0, "future_y": 2.0}
    orig_lineup = [
        {"name": "Blue Boost", "future_x": 6.0, "future_y": 1.0},
        {"name": "Bomb", "future_x": True, "future_y": 2.0},
    ]
    runtime["latest_target"] = orig_latest
    runtime["locked_target"] = orig_locked
    runtime["latest_targets"] = orig_lineup

    mid_frame_time = t0 + (2.0 / 7.0) + agc.FRAME_POSE_LAG_S
    # True midpoint is x=2.0, so sprinkler at origin is seen at tx=-2.0.
    result = (-2.0, 0.0, 2.0, "Sprinkler", 0.95, (0, 0, 0, 0))
    assert agc.apply_sprinkler_anchor_result(
        runtime, result, max_passive_distance=8.0, frame_time=mid_frame_time
    )

    assert runtime["current_x"] == pytest.approx(4.0, abs=1e-6)
    assert runtime["latest_target"]["future_x"] == pytest.approx(4.5, abs=1e-6)
    assert runtime["locked_target"]["future_x"] == pytest.approx(3.5, abs=1e-6)
    assert runtime["latest_targets"][0]["future_x"] == pytest.approx(4.5, abs=1e-6)
    assert runtime["latest_targets"][1]["future_x"] is True

    # Previous dicts must not have been mutated in place.
    assert orig_latest["future_x"] == pytest.approx(6.0)
    assert orig_locked["future_x"] == pytest.approx(5.0)
    assert orig_lineup[0]["future_x"] == pytest.approx(6.0)


SPEEDS = {
    "haste starts": lambda walked: 29.0 if walked < 0.1 else 58.0,
    "haste ends": lambda walked: 58.0 if walked < 0.1 else 29.0,
}


def _walk_and_look(monkeypatch, runtime, speed, walk, looks, on_look):
    """Walk with the real loop at speed(seconds walked). Each look is (seen_at, used_at): seconds into the walk when a
    frame was rendered and when its result arrived. on_look gets the time the frame was captured and how far along the
    walk the player was, from 0 to 1. Returns those pairs."""
    clock = _Clock(1500.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    start, studs = clock() + SLOW_READ, math.hypot(*walk) * 4 - 1 / 8
    pending, looked = list(looks), []
    times, walked = [start], [0.0]

    def run_state():
        walked.append(walked[-1] + speed(times[-1] - start) * (clock() - times[-1]) / studs)
        times.append(clock())
        while pending and clock() >= start + pending[0][1]:
            seen = start + pending.pop(0)[0]
            looked.append((seen + agc.FRAME_POSE_LAG_S, agc.np.interp(seen, times, walked)))
            on_look(*looked[-1])
        return False, False

    keys = _walk_loop_keyboard(clock, lambda now: speed(now - start), run_state, oversleep=0.002)
    assert agc.walk_tracked(runtime, keys, *walk, "w", "s", "a", "d")
    assert looked and not pending
    # The last tick oversleeps, which is not a longer walk.
    assert max(math.hypot(x, y) for _, x, y in runtime["_walk_history"].knots) == pytest.approx(math.hypot(*walk))
    return looked


@pytest.mark.parametrize("speed", SPEEDS.values(), ids=SPEEDS)
def test_mid_walk_correction_moves_by_the_real_drift_only(monkeypatch, speed):
    """The player really is `offset` tiles further along the walk than the tracker thinks."""
    offset, ux, uy = 1.0, 0, -1
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    runtime["latest_target"] = {"future_x": 3.0, "future_y": 1.0}

    def anchor(frame_time, share):
        at = offset + 4 * share
        assert agc.apply_sprinkler_anchor_result(
            runtime, (-at * ux, -at * uy, at, "Sprinkler", 0.95), max_passive_distance=12.0, frame_time=frame_time)

    looked = _walk_and_look(monkeypatch, runtime, speed, (4 * ux, 4 * uy), [(0.05, 0.15), (0.12, 0.22)], anchor)

    def along(distance):
        return pytest.approx((ux * distance, uy * distance), abs=1e-6)

    assert (runtime["current_x"], runtime["current_y"]) == along(4 + offset)
    for frame_time, share in looked:
        assert agc.pose_at(runtime, frame_time) == along(4 * share + offset)
    target = runtime["latest_target"]
    assert (target["future_x"] - 3, target["future_y"] - 1) == along(offset)
    assert runtime.get("_anchor_shift", (0.0, 0.0)) == along(offset)


@pytest.mark.parametrize("speed", SPEEDS.values(), ids=SPEEDS)
def test_token_scored_mid_walk_is_placed_where_it_is(monkeypatch, speed):
    ux, uy = 0, -1
    ns, _ = _load_fuzzy_pattern(monkeypatch)
    monkeypatch.setattr(agc, "relative_distance", lambda cx, cy, _h: (float(cx), float(cy)))
    monkeypatch.setattr(agc, "model_point_to_capture", lambda _rt, x, y: (x, y))
    runtime = {"current_x": 0.0, "current_y": 0.0, "movement_count": 0, "homography": None,
               "token_labels": {7: "Blue Boost"}}
    agc.enable_pose_tracking(runtime)

    def score(frame_time, share):
        tx, ty = 2 * ux - 4 * share * ux, 2 * uy - 4 * share * uy
        runtime["token_frame_time"] = frame_time
        assert ns["_find_best_token"](runtime, [((tx, ty, tx, ty), 7, 0.9)])

    _walk_and_look(monkeypatch, runtime, speed, (4 * ux, 4 * uy), [(0.05, 0.15)], score)
    placed = runtime["latest_targets"][0]
    assert (placed["future_x"], placed["future_y"]) == pytest.approx((2 * ux, 2 * uy), abs=1e-6)


def test_waiting_for_the_lock_is_not_counted_as_walking(monkeypatch):
    clock = _Clock(1800.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    history = agc._WalkHistory()
    history.begin_segment(4.0, 0.0)
    clock.advance(0.1)

    class Busy:
        def __enter__(self):
            clock.advance(0.5)

        def __exit__(self, *_args):
            pass

    history.lock = Busy()
    history.progress(0.5)
    assert history.knots[-1] == pytest.approx((1800.1, 2.0, 0.0))


def test_a_long_walk_keeps_only_recent_points(monkeypatch):
    clock = _Clock(1900.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    history = agc._WalkHistory()
    history.begin_segment(3.0, 0.0)
    for tick in range(1, 3001):
        clock.advance(0.01)
        history.progress(tick / 3000)
    assert len(history.knots) < 1010
    assert history.sample(1925.0) == pytest.approx((2.5, 0.0))


def test_correction_for_the_first_leg_can_arrive_during_the_second(monkeypatch):
    # (6, 2) is a diagonal of 2*sqrt(2) tiles then 4 tiles right; the result arrives during the second.
    first = 2 * math.sqrt(2) / 14.0
    clock = _Clock(1600.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    start = clock()
    seen = []

    class Keyboard(_FakeKeyboard):
        def tileWait(self, tiles, on_progress=None):
            if seen:
                clock.advance(0.05)
                assert agc.apply_sprinkler_anchor_result(
                    runtime, (-2.0, -1.0, math.hypot(2, 1), "Sprinkler", 0.95),
                    max_passive_distance=12.0, frame_time=start + first / 2 + agc.FRAME_POSE_LAG_S)
                clock.advance(tiles / 14.0 - 0.05)
            else:
                seen.append(True)
                clock.advance(tiles / 14.0)
            return True

    assert agc.walk_tracked(runtime, Keyboard(clock=clock), 6.0, 2.0, "w", "s", "a", "d")
    # Seen at (2, 1) when the path said (1, 1): one tile of real drift.
    assert (runtime["current_x"], runtime["current_y"]) == pytest.approx((7.0, 2.0))


def test_diagonal_plus_cardinal_two_segment_interpolation(monkeypatch):
    clock = _Clock(1200.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    kb = _FakeKeyboard(clock=clock, speed_tps=7.0)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], current_x=0.0, current_y=0.0)

    t0 = clock()
    # Diagonal segment moves (2, 2) over sqrt(2)*2/7 s; cardinal moves (2, 0) over 2/7 s.
    diag_dt = (math.sqrt(2.0) * 2.0) / 7.0
    card_dt = 2.0 / 7.0
    assert agc.walk_tracked(runtime, kb, 4.0, 2.0, "w", "s", "a", "d")
    assert runtime["current_x"] == pytest.approx(4.0)
    assert runtime["current_y"] == pytest.approx(2.0)

    mid_seg1 = t0 + (diag_dt * 0.5) + agc.FRAME_POSE_LAG_S
    mid_seg2 = t0 + diag_dt + (card_dt * 0.5) + agc.FRAME_POSE_LAG_S

    x1, y1 = agc.pose_at(runtime, mid_seg1)
    assert x1 == pytest.approx(1.0, abs=1e-6)
    assert y1 == pytest.approx(1.0, abs=1e-6)

    x2, y2 = agc.pose_at(runtime, mid_seg2)
    assert x2 == pytest.approx(3.0, abs=1e-6)
    assert y2 == pytest.approx(2.0, abs=1e-6)


@pytest.mark.parametrize("stop", ["running", "paused", None])
@pytest.mark.parametrize("track_pose", [True, False])
def test_tracked_two_leg_walk_respects_stop(monkeypatch, stop, track_pose):
    clock = _Clock()
    state = 1
    presses = []
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], pose_tracking=track_pose)

    def is_stopped():
        return state == 0

    def run_state():
        nonlocal state
        if stop and state == 1 and clock() - start >= 0.065:
            state = 6 if stop == "paused" else 0
        return state == 0, state == 6

    def stop_while_paused():
        nonlocal state
        assert not kb.held
        clock.advance(0.2)
        state = 0
        return True

    monkeypatch.setattr(agc, "is_stopped", is_stopped)
    kb = _walk_loop_keyboard(clock, lambda _: 28, run_state, is_stopped=is_stopped,
                             wait_while_paused=stop_while_paused)
    kb.currentSpeed()
    start = clock()
    key_down = kb.keyDown

    def press(key, *args, **kwargs):
        presses.append((state, key))
        key_down(key, *args, **kwargs)

    kb.keyDown = press
    result = agc.walk_tracked(runtime, kb, 3.0, 2.0, *"wsad")
    assert not kb.held and not runtime["movement_active"]
    if stop:
        assert presses == [(1, "w"), (1, "d")]
        assert result is False
        # Seven 10 ms ticks at 28 studs/s against the diagonal's distance budget.
        component = 2 * (0.07 * 28) / (2 * math.sqrt(2) * 4 - 0.125)
        assert (runtime["current_x"], runtime["current_y"]) == pytest.approx((component, component))
        assert runtime["movement_count"] == 0
    else:
        assert presses == [(1, "w"), (1, "d"), (1, "d")]
        assert result is True
        assert (runtime["current_x"], runtime["current_y"]) == (3.0, 2.0)
        assert runtime["movement_count"] == 1


def test_walk_tracked_exception_cancels_uncommitted_walk(monkeypatch):
    clock = _Clock(1300.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    kb = _FakeKeyboard(clock=clock, speed_tps=7.0, fail_on_call=2)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], current_x=1.0, current_y=2.0)

    t0 = clock()
    with pytest.raises(RuntimeError, match="walk interrupted"):
        agc.walk_tracked(runtime, kb, 4.0, 2.0, "w", "s", "a", "d")

    assert runtime["movement_active"] is False
    assert runtime["current_x"] == pytest.approx(1.0)
    assert runtime["current_y"] == pytest.approx(2.0)
    assert runtime["movement_count"] == 0
    assert agc.pose_at(runtime, t0 + 0.1 + agc.FRAME_POSE_LAG_S) == pytest.approx((1.0, 2.0))


def test_walk_tracked_zero_distance_is_noop(monkeypatch):
    clock = _Clock(1400.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    kb = _FakeKeyboard(clock=clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], current_x=0.5, current_y=-0.5)

    assert not agc.walk_tracked(runtime, kb, 0.0, 0.0, "w", "s", "a", "d")
    assert runtime["movement_count"] == 0
    assert runtime["_walk_history"].knots == []
    assert runtime["current_x"] == pytest.approx(0.5)
    assert runtime["current_y"] == pytest.approx(-0.5)


def test_blooms_ai_compatibility_when_pose_tracking_disabled(monkeypatch):
    clock = _Clock(1500.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch, lambda: [], current_x=3.0, current_y=1.0, pose_tracking=False
    )
    runtime["movement_active"] = True

    assert not agc.sprinkler_anchor_should_run(
        runtime,
        field_drift_compensation=True,
        use_sprinkler_model=True,
        anchor_refresh_interval=0.5,
    )

    # With pose tracking enabled, anchoring is permitted during movement.
    agc.enable_pose_tracking(runtime)
    assert agc.sprinkler_anchor_should_run(
        runtime,
        field_drift_compensation=True,
        use_sprinkler_model=True,
        anchor_refresh_interval=0.5,
    )

    # Legacy apply without frame_time sets current directly from spot - (tx, ty).
    legacy_runtime = _make_sprinkler_runtime(
        monkeypatch, lambda: [], current_x=5.0, current_y=0.0, pose_tracking=False
    )
    assert agc.apply_sprinkler_anchor_result(
        legacy_runtime, (-1.0, 0.5, math.hypot(-1.0, 0.5), "Sprinkler", 0.9, (0, 0, 0, 0)),
        max_passive_distance=8.0,
    )
    assert legacy_runtime["current_x"] == pytest.approx(1.0)
    assert legacy_runtime["current_y"] == pytest.approx(-0.5)


def test_next_scan_frame_records_token_frame_time(monkeypatch):
    clock = _Clock(1600.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    agc.init_frame_mailbox(runtime)
    monkeypatch.setattr(agc, "wait_for_latest_frame", lambda *_a, **_kw: ("frame", 7, 1599.75))

    frame = agc.next_scan_frame(runtime, 0.08)
    assert frame == "frame"
    assert runtime["token_last_frame_id"] == 7
    assert runtime["token_frame_time"] == pytest.approx(1599.75)

    monkeypatch.setattr(agc, "wait_for_latest_frame", lambda *_a, **_kw: (None, 7, 0.0))
    monkeypatch.setattr(agc, "grab_frame", lambda _rt: "direct")
    clock.advance(0.5)
    assert agc.next_scan_frame(runtime, 0.08) == "direct"
    assert runtime["token_frame_time"] == pytest.approx(clock())


def test_shutdown_runtime_resets_tracking_fields():
    runtime = {
        "current_x": 3.0,
        "current_y": -2.0,
        "_walk_history": agc._WalkHistory(),
        "_anchor_shift": (1.5, -0.5),
        "pose_tracking_enabled": True,
        "token_frame_time": 456.7,
        "scan_lock": threading.Lock(),
    }

    agc.shutdown_runtime(runtime, lambda *_args, **_kwargs: None)
    assert runtime["current_x"] == 0.0
    assert runtime["current_y"] == 0.0
    assert runtime["_walk_history"] is None
    assert runtime["_anchor_shift"] == (0.0, 0.0)
    assert runtime["pose_tracking_enabled"] is False
    assert runtime["token_frame_time"] == 0.0


def test_pause_freezes_live_anchor_and_finished_segment(monkeypatch):
    clock = _Clock(1000)
    monkeypatch.setattr(time, 'monotonic', clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    paused = False

    def wait_for_resume():
        nonlocal paused
        paused = True
        clock.advance(2)
        clock.advance(1.5)
        assert not keys.held
        assert agc.apply_sprinkler_anchor_result(runtime, (-1, 0, 1, 'Sprinkler', 0.9),
                                                 max_passive_distance=8, frame_time=clock())
        return False

    # One tick is a tile, less the share of the keyboard's 1/8 stud head start.
    keys = _walk_loop_keyboard(clock, lambda _now: 28, lambda: (False, not paused and bool(keys.held) and clock() > 1000 + SLOW_READ),
                               tick=1 / 7, wait_while_paused=wait_for_resume)
    assert agc.walk_tracked(runtime, keys, 4, 0, 'w', 's', 'a', 'd')
    assert paused and not keys.held
    assert runtime['current_x'] == pytest.approx(4, abs=0.01)
    assert agc.pose_at(runtime, 1003) == pytest.approx((1, 0))
    assert agc.walk_displacement_since(runtime, 1003) == pytest.approx((3, 0), abs=0.01)


def test_stop_during_the_speed_read_after_a_pause_leaves_the_keys_up(monkeypatch):
    clock = _Clock(1000)
    monkeypatch.setattr(time, 'monotonic', clock)
    presses, resumed_at = [], []

    def wait_for_resume():
        clock.advance(2)
        resumed_at.append(clock())
        return False

    def stopped():  # Stop arrives while the screen is read
        return bool(resumed_at) and clock() > resumed_at[0]

    keys = _walk_loop_keyboard(clock, lambda _now: 28, lambda: (stopped(), clock() > 1000.1 + SLOW_READ),
                               wait_while_paused=wait_for_resume, is_stopped=stopped)
    press = keys.keyDown
    keys.keyDown = lambda key, *args, **kw: (presses.append(key), press(key, *args, **kw))
    keys.currentSpeed()
    agc.tile_walk(keys, 'w', 4)
    assert resumed_at and presses == ['w'] and not keys.held


def test_capture_expires_during_inference_without_direct_grab(monkeypatch):
    ns, _ = _load_fuzzy_pattern(monkeypatch)
    ns['ai'].record_video = True
    clock = _Clock()
    monkeypatch.setattr(time, 'monotonic', clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    runtime.update(ready=True, capture_thread=threading.current_thread(), token_crop=(0, 0, 1, 1),
                   latest_target={'name': 'Focus'}, latest_targets=[], scanner_stop_event=threading.Event())
    agc.publish_frame(runtime, object())
    clock.advance(0.98)
    grabs = []

    def failed_grab(rt):
        grabs.append(rt)
        raise OSError('capture stalled')

    monkeypatch.setattr(agc, 'grab_frame', failed_grab)
    monkeypatch.setattr(agc, 'ensure_video_writer', lambda *a, **kw: None)
    monkeypatch.setattr(agc, 'crop_rect', lambda frame, rect: frame)
    monkeypatch.setattr(agc, 'preprocess_token_frame', lambda rt, frame: frame)
    monkeypatch.setattr(agc, 'run_model', lambda *a: clock.advance(0.05))
    monkeypatch.setattr(agc, 'decode_detections', lambda *a: [])
    assert ns['_scan_tokens_once'](runtime) == ([], None)
    assert runtime['ready'] and runtime['latest_target'] is None
    assert not agc.prepare_recording(runtime, object(), 'fuzzy', True, 12, None)
    fresh = object()
    agc.publish_frame(runtime, fresh)
    assert agc.next_scan_frame(runtime, 0) is fresh
    assert not grabs


def test_recording_worker_waits_through_capture_outage(monkeypatch):
    stop = threading.Event()
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    runtime.update(capture_thread=threading.current_thread(), recording_stop_event=stop)
    grabs = []

    attempts = []

    def miss(*a, **kw):
        if attempts:
            stop.set()
        attempts.append(1)
        return None, 1, 0

    monkeypatch.setattr(agc, 'wait_for_latest_frame', miss)
    monkeypatch.setattr(agc, 'grab_frame', lambda rt: grabs.append(rt))
    agc.recording_thread(runtime)
    assert not grabs


def test_blooms_refreshes_synchronously_after_a_walk(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], pose_tracking=False)
    runtime.update(scanner_thread=threading.current_thread(), movement_requires_fresh_scan=True,
                   latest_scan_time=0.0)
    monkeypatch.setattr(agc, 'ensure_capture_thread', lambda *a, **kw: None)
    monkeypatch.setattr(agc, 'wait_for_capture_ready', lambda *a, **kw: True)
    monkeypatch.setattr(agc, 'ensure_sprinkler_scanner_thread', lambda *a, **kw: None)

    def refresh(rt):
        rt.update(movement_requires_fresh_scan=False, latest_scan_time=100)

    agc.start_scanners(runtime, refresh, 0.01, {}, {}, None)
    assert not runtime['movement_requires_fresh_scan'] and runtime['latest_scan_time'] == 100


def test_recorder_stopped_before_capture_released(monkeypatch):
    stop = threading.Event()
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    runtime.update(recording_stop_event=stop, capture_thread=threading.current_thread(),
                   video_writer=SimpleNamespace(release=lambda: None))
    grabs = []
    stopped = []
    original_stop = agc.stop_capture_thread

    def observe(rt):
        stopped.append(stop.is_set())
        original_stop(rt)

    def finish(*a, **kw):
        agc.shutdown_runtime(runtime, None)
        return None, 0, 0

    monkeypatch.setattr(agc, 'stop_capture_thread', observe)
    monkeypatch.setattr(agc, 'wait_for_latest_frame', finish)
    monkeypatch.setattr(agc, 'grab_frame', lambda rt: grabs.append(rt))
    agc.recording_thread(runtime)
    assert not grabs and stopped == [True]


def test_stalled_capture_cannot_publish_positive_detections(monkeypatch):
    ns, _ = _load_fuzzy_pattern(monkeypatch)
    clock = _Clock()
    monkeypatch.setattr(time, 'monotonic', clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(0.5, 0, class_id=7)])
    runtime.update(capture_thread=threading.current_thread(), token_crop=(0, 0, 1, 1),
                   token_labels={7: 'Blue Boost'}, locked_target={'name': 'Focus'})
    monkeypatch.setattr(agc, 'crop_rect', lambda frame, rect: frame)
    monkeypatch.setattr(agc, 'preprocess_token_frame', lambda rt, frame: frame)
    monkeypatch.setattr(agc, 'model_point_to_capture', lambda rt, x, y: (x, y))
    monkeypatch.setattr(agc, 'run_model', lambda *a: clock.advance(0.05))
    agc.publish_frame(runtime, object())
    clock.advance(0.98)
    assert ns['_scan_tokens_once'](runtime) == ([], None)
    assert not runtime['latest_targets'] and runtime['locked_target'] is None
    agc.publish_frame(runtime, object())
    assert ns['_scan_tokens_once'](runtime)[1]['name'] == 'Blue Boost'


def test_stalled_capture_cannot_publish_sprinkler_correction(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(time, 'monotonic', clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(0.5, 0)])
    runtime.update(capture_thread=threading.current_thread())
    monkeypatch.setattr(agc, '_infer_sprinkler_coalesced', lambda *a: clock.advance(0.05))
    agc.publish_frame(runtime, object())
    clock.advance(0.98)
    assert agc.find_sprinkler(runtime, confidence_threshold=0.6, max_distance=10) is None
    agc.publish_frame(runtime, object())
    assert agc.find_sprinkler(runtime, confidence_threshold=0.6, max_distance=10) is not None


def test_delayed_first_capture_cannot_start_two_token_scans(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    runtime.update(ready=True, capture_thread=threading.current_thread())
    monkeypatch.setattr(agc, 'ensure_capture_thread', lambda *a, **kw: None)
    monkeypatch.setattr(agc, 'wait_for_capture_ready', lambda *a, **kw: None)
    monkeypatch.setattr(agc, 'ensure_sprinkler_scanner_thread', lambda *a, **kw: None)
    scanning = threading.Event()
    release = threading.Event()
    calls = []

    def scan(rt):
        frame = agc.next_scan_frame(rt, 0)
        if frame is not None:
            calls.append(threading.current_thread())
            scanning.set()
            release.wait(timeout=3)

    def cycle():
        agc.start_scanners(runtime, scan, 0.01, {}, {}, None)

    cycle()
    try:
        agc.publish_frame(runtime, object())
        assert scanning.wait(timeout=2)
        cycle()
        assert calls == [runtime['scanner_thread']]
    finally:
        runtime['scanner_stop_event'].set()
        release.set()
        agc.stop_scanner_thread(runtime)


def test_threaded_capture_outage_waits_for_fresh_frame(monkeypatch):
    ns, _ = _load_fuzzy_pattern(monkeypatch)
    clock = _Clock()
    monkeypatch.setattr(time, 'monotonic', clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    runtime.update(ready=True, capture_thread=threading.current_thread(), latest_target={'name': 'Focus'},
                   locked_target={'name': 'Focus'}, latest_targets=[{'name': 'Focus'}])
    agc.publish_frame(runtime, object())
    clock.advance(2)

    def failed_grab(_rt):
        raise OSError('display unavailable')

    monkeypatch.setattr(agc, 'grab_frame', failed_grab)
    assert ns['_scan_tokens_once'](runtime) == ([], None)
    assert runtime['ready'] and not runtime['latest_target'] and not runtime['locked_target']
    assert not runtime['latest_targets']
    assert agc.find_sprinkler(runtime, confidence_threshold=0.6, max_distance=10) is None
    fresh = object()
    agc.publish_frame(runtime, fresh)
    assert agc.next_scan_frame(runtime, 0) is fresh


def test_outage_discards_stale_token_and_sprinkler_frames(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(time, 'monotonic', clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    agc.publish_frame(runtime, object())
    clock.advance(12)
    fresh = object()
    monkeypatch.setattr(agc, 'grab_frame', lambda rt: fresh)
    assert agc.next_scan_frame(runtime, 0) is fresh
    assert agc.get_latest_frame(runtime, copy=False)[0] is None
    assert agc.find_sprinkler(runtime, confidence_threshold=0.6, max_distance=10,
                               return_frame_time=True)[1] == clock()


def test_recalibration_does_not_walk_to_superseded_anchor(monkeypatch):
    ns, owner = _load_fuzzy_pattern(monkeypatch)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    owner._fuzzy_ai_gather_state = runtime
    assert agc.apply_sprinkler_anchor_result(runtime, (-1, 0, 1, 'Sprinkler', 0.9),
                                             max_passive_distance=8, frame_time=12)
    ns['_find_sprinkler_with_retry'] = lambda _rt: ((2, 0, 2, 'Sprinkler', 0.9), 11)
    assert not ns['_recalibrate'](runtime)
    assert not owner.keyboard.walked
    assert runtime['current_x'] == 1


def test_recalibration_shift_applies_to_inflight_scores(monkeypatch):
    ns, owner = _load_fuzzy_pattern(monkeypatch)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], current_x=3)
    owner._fuzzy_ai_gather_state = runtime
    ns['_find_sprinkler_with_retry'] = lambda _rt: ((-1, 0, 1, 'Sprinkler', 0.9), 11)
    assert ns['_recalibrate'](runtime)
    assert runtime['_anchor_shift'] == pytest.approx((-2, 0))
    assert runtime['current_x'] == 0
    assert not runtime['latest_targets']


def test_fuzzy_recalibrate_retries_at_once_and_subtracts_walk(monkeypatch):
    clock = _Clock(1800.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    ns, fake_self = _load_fuzzy_pattern(monkeypatch)
    fake_self.keyboard = _FakeKeyboard(clock=clock, speed_tps=7.0)
    monkeypatch.setattr(ns["time"], "time", clock)

    calls = {"find": 0, "moves": []}
    runtime = {
        "current_x": 2.0,
        "current_y": 0.0,
        "movement_count": 5,
        "sprinkler_spots": [(0.0, 0.0)],
        "scan_lock": threading.Lock(),
    }
    agc.enable_pose_tracking(runtime)

    def fake_find_retry(_rt):
        calls["find"] += 1
        return None, 0.0

    ns["_find_sprinkler_with_retry"] = fake_find_retry
    ns["_execute_movement"] = lambda _rt, tx, ty: calls["moves"].append((tx, ty)) or True

    assert not ns["_recalibrate"](runtime)
    assert calls["find"] == 1
    # A miss must not let the next cycle walk on without looking again: drift would build up.
    assert not ns["_recalibrate"](runtime)
    assert calls["find"] == 2

    # A hit subtracts the displacement walked since the returned frame_time.
    t0 = clock()
    assert agc.walk_tracked(runtime, fake_self.keyboard, 1.0, 0.0, "w", "s", "a", "d")
    captured_frame_time = t0 + agc.FRAME_POSE_LAG_S

    def fake_find_hit(_rt):
        calls["find"] += 1
        hit = (-2.0, 0.0, 2.0, "Sprinkler", 0.95, (0, 0, 0, 0))
        return hit, captured_frame_time

    ns["_find_sprinkler_with_retry"] = fake_find_hit
    assert ns["_recalibrate"](runtime)
    assert calls["find"] == 3
    assert len(calls["moves"]) == 1
    assert calls["moves"][0][0] == pytest.approx(-3.0, abs=1e-6)
    assert calls["moves"][0][1] == pytest.approx(0.0, abs=1e-6)
    assert runtime["current_x"] == pytest.approx(0.0)
    assert runtime["current_y"] == pytest.approx(0.0)
    assert runtime["movement_count"] == 0


def test_find_sprinkler_returns_the_frame_time_it_was_given(monkeypatch):
    clock = _Clock(1900.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(0.5, 0.0)], current_x=0.0, current_y=0.0)
    result, frame_time = agc.find_sprinkler(
        runtime,
        frame=object(),
        confidence_threshold=0.6,
        max_distance=12.0,
        frame_time=1899.25,
        return_frame_time=True,
    )
    assert result is not None
    assert frame_time == pytest.approx(1899.25)


def test_apply_anchor_reads_the_pose_under_the_scan_lock(monkeypatch):
    class _RecordingLock:
        def __init__(self):
            self.held = False
            self.inner = threading.Lock()
            self.entries = 0

        def __enter__(self):
            self.inner.acquire()
            self.held = True
            self.entries += 1
            return self

        def __exit__(self, *args):
            self.held = False
            self.inner.release()

    lock = _RecordingLock()
    runtime = {
        "current_x": 4.0,
        "current_y": 0.0,
        "sprinkler_spots": [(0.0, 0.0)],
        "scan_lock": lock,
    }
    agc.enable_pose_tracking(runtime)
    orig_pose_at = agc.pose_at
    seen_held = []

    def checked_pose_at(rt, frame_time=None):
        seen_held.append(lock.held)
        return orig_pose_at(rt, frame_time)

    monkeypatch.setattr(agc, "pose_at", checked_pose_at)
    assert agc.apply_sprinkler_anchor_result(
        runtime,
        (-2.5, 0.0, 2.5, "Sprinkler", 0.9, (0, 0, 0, 0)),
        max_passive_distance=8.0,
        frame_time=1000.0,
    )
    assert lock.entries == 1
    assert seen_held and all(seen_held)


@pytest.mark.parametrize("drift_compensation", [True, False])
def test_every_width_walks_further_in_every_field(drift_compensation):
    from modules.macro.game_data import fieldFlowerSizes, startLocationDimensions
    for field, flowers in fieldFlowerSizes.items():
        area = agc.token_area(flowers, (0, 0))
        reach = [agc.leash_metrics(width, 1, drift_compensation, startLocationDimensions[field], 2.0, area)["hard_leash"]
                 for width in range(1, 9)]
        assert all(near < far for near, far in zip(reach, reach[1:])), field
        assert reach[-1] == pytest.approx(math.hypot(area[2], area[3])), field
        # a sprout can be wider than that, and the field doesn't get bigger
        assert agc.leash_metrics(10, 1, True, startLocationDimensions[field], 2.0, area)["hard_leash"] == reach[-1]


def test_the_leash_is_the_same_as_before_without_the_field():
    for width in (1, 5, 8):
        metrics = agc.leash_metrics(width, 1, False, BLUE_FLOWER_DIMS, 2.0)
        assert metrics["max_leash"] == metrics["view"] == pytest.approx(4.35 + 0.45 * (width - 1))
        assert metrics["hard_leash"] == pytest.approx(metrics["max_leash"] + 2.0)
        assert not metrics["field_bounded"]
    assert agc.token_area(None, (0, 0)) is None and agc.token_area((31, 20), None) is None


def test_the_token_area_stops_short_of_the_edge_and_has_the_start_in_it():
    left, bottom, right, top = agc.field_bounds((31, 20), (0, -11.25), 0)
    assert agc.token_area((31, 20), (0, -11.25)) == pytest.approx((left + 1.5, bottom + 1.5, right - 1.5, top - 1.5))
    assert agc.in_area(agc.token_area((31, 20), (0, -30)), 0, 0)


def _best_token(monkeypatch, spot, **settings):
    ns, _ = _load_fuzzy_pattern(monkeypatch, pattern_field_flowers=(31, 20), **settings)
    monkeypatch.setattr(agc, "relative_distance", lambda cx, cy, _h: (float(cx), float(cy)))
    monkeypatch.setattr(agc, "model_point_to_capture", lambda _rt, x, y: (x, y))
    runtime = {"current_x": spot[0] - 2.0, "current_y": spot[1], "movement_count": 0, "homography": None,
               "token_labels": {7: "Blue Boost"}}
    agc.enable_pose_tracking(runtime)
    return ns["_find_best_token"](runtime, [((2.0, 0.0, 2.0, 0.0), 7, 0.9)])


def test_a_wide_gather_takes_tokens_up_to_the_edge_and_none_past_it(monkeypatch):
    # the last flowers are 9.8 tiles to the right and 15.1 to the top
    inside, past_the_side = (8.0, 12.0), (9.5, 0.0)
    known = {"width": 8, "pattern_field_axis_aligned": True}
    assert _best_token(monkeypatch, inside, **known)
    assert not _best_token(monkeypatch, past_the_side, **known)
    assert not _best_token(monkeypatch, inside, **{**known, "width": 1})
    # with a turned camera the field's sides are unknown, so it stays close
    assert not _best_token(monkeypatch, inside, width=8, pattern_field_axis_aligned=False)


def test_long_walks_bring_the_next_look_at_the_sprinkler_forward(monkeypatch):
    ns, owner = _load_fuzzy_pattern(monkeypatch)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    runtime["last_token_time"] = time.time()
    for _ in range(2):
        assert not ns["_should_recalibrate"](runtime)
        assert agc.walk_tracked(runtime, owner.keyboard, 12.0, 5.0, "w", "s", "a", "d")
        assert agc.walk_tracked(runtime, owner.keyboard, -12.0, -5.0, "w", "s", "a", "d")
    assert runtime["movement_count"] < ns["MOVEMENTS_BEFORE_RECALIBRATION"]
    assert ns["_should_recalibrate"](runtime)


def test_the_player_walks_back_to_a_sprinkler_too_far_off_to_find(monkeypatch):
    ns, owner = _load_fuzzy_pattern(monkeypatch)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], current_x=9.0)
    runtime.update(movement_count=10, tiles_walked=50.0)
    owner._fuzzy_ai_gather_state = runtime
    # it had drifted by a tile, which shows once the sprinkler is in view
    looks = [(None, 0.0), ((1.0, 0.0, 1.0, "Sprinkler", 0.9), 11)]
    ns["_find_sprinkler_with_retry"] = lambda *_a, **_kw: looks.pop(0)
    moves = []

    def walk(_runtime, tx, ty, **_kw):
        moves.append((tx, ty))
        runtime["current_x"] += tx
        runtime["current_y"] += ty
        return True

    ns["_execute_movement"] = walk
    assert ns["_recalibrate"](runtime)
    assert moves[0] == (-9.0, 0.0)
    assert not looks
    assert runtime["movement_count"] == 0 and runtime["tiles_walked"] == 0.0


def _load_blooms_pattern(monkeypatch, keyboard=None, **settings):
    monkeypatch.setattr(agc, "start_runtime", lambda *_args, **_kwargs: None)
    ns = dict(self=SimpleNamespace(keyboard=keyboard or _FakeKeyboard()), size=1, sizeword="m", width=1,
              tcfbkey="w", afcfbkey="s", tclrkey="a", afclrkey="d", pattern_ai_warmup_only=True,
              pattern_field_drift_compensation=True, pattern_field_dimensions=[2500, 1000], **settings)
    path = PATTERN_PATH.with_name("blooms_ai.py")
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
    return ns


def test_every_gather_field_has_a_size_the_same_way_round():
    from modules.macro.game_data import fieldFlowerSizes, startLocationDimensions

    assert set(fieldFlowerSizes) == set(startLocationDimensions) - {"hive hub"}
    for field, (length, width) in fieldFlowerSizes.items():
        forward, right = startLocationDimensions[field]
        assert (length - width) * (forward - right) >= 0, field


@pytest.mark.parametrize("field_size,x,y,reached", [
    ([36, 18], 8.0, 0.0, True),
    ([36, 18], 0.0, 17.0, True),
    ([36, 18], 11.0, 0.0, False),
    (None, 3.0, 0.0, True),
    (None, 8.0, 0.0, False),
])
def test_blooms_reaches_the_real_field_edges(monkeypatch, field_size, x, y, reached):
    ns = _load_blooms_pattern(monkeypatch, pattern_field_size=field_size)
    assert (ns["_leash_distance"](x, y) <= ns["_token_metrics"]()["hard_leash"]) == reached


def _sweep_corners(ns, bloom):
    runtime = dict(current_x=bloom[0], current_y=bloom[1], petal_orbit_center=bloom,
                   petal_orbit_deadline=time.time() + 0.01)
    corners = []

    def walk(_runtime, tx, ty):
        runtime["current_x"] += tx
        runtime["current_y"] += ty
        corners.append((runtime["current_x"], runtime["current_y"]))
        return True

    ns.update(_execute_movement=walk, _finish_petal_orbit=lambda _runtime: None)
    ns["_execute_petal_orbit"](runtime)
    assert len(corners) >= 6
    return corners


@pytest.mark.parametrize("yaw", [0, 2, 4, -2])
@pytest.mark.parametrize("along,across", [(19.0, 0.0), (-19.0, 0.0), (0.0, 6.0)])
def test_blooms_petal_sweep_stays_on_a_long_field(monkeypatch, yaw, along, across):
    from modules.macro.game_data import fieldFlowerSizes, turnedFieldSize

    ns = _load_blooms_pattern(monkeypatch, pattern_field_size=turnedFieldSize(fieldFlowerSizes["blue flower"], yaw))
    turned = yaw % 4 == 2
    corners = _sweep_corners(ns, (along, across) if turned else (across, along))
    # The field is 42 by 16.6 tiles, and the character can land 1.5 tiles off the start spot.
    for x, y in corners:
        long_side, short_side = (x, y) if turned else (y, x)
        assert abs(long_side) + 1.5 <= 21.01 and abs(short_side) + 1.5 <= 8.31


def test_a_diagonal_camera_leaves_the_field_size_unknown():
    from modules.macro.game_data import turnedFieldSize

    assert turnedFieldSize([43, 17], 1) is turnedFieldSize([43, 17], -3) is turnedFieldSize(None, 2) is None


@pytest.mark.parametrize("turn,times,seen", [
    ("none", 4, (3.0, 10.0)), ("right", 2, (-10.0, 3.0)), ("left", 2, (10.0, -3.0)), ("right", 4, (-3.0, -10.0)),
    ("left", 1, (13 / math.sqrt(2), 7 / math.sqrt(2))),
])
def test_sprinkler_spots_turn_with_the_camera(monkeypatch, turn, times, seen):
    """The recovery walk after losing the sprinkler went the way it was before the camera turned, off the field."""
    from modules.macro import gather
    from test_hotbar import _gatherHost

    host = _gatherHost(monkeypatch, [])
    host.fieldSettings["pine tree"].update(turn=turn, turn_times=times)
    host.aiGatherPatternVariables.return_value = {"pattern_sprinkler_spots": [(3.0, 10.0)]}
    spots = []

    def run_cycle(_session, namespace, *_args, **_kwargs):
        spots.extend(namespace["pattern_sprinkler_spots"])
        return "e_lol"

    monkeypatch.setattr(gather.GatherSession, "run_cycle", run_cycle)
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True}, stopWhen=lambda: bool(spots))
    assert spots[0] == pytest.approx(seen)


def _bloom(ns, runtime, x, y, **extra):
    here = (runtime["current_x"], runtime["current_y"])
    return dict(name=ns["BLOOM_LABEL"], tx=x - here[0], ty=y - here[1], future_x=x, future_y=y,
                seen_at=time.time(), confidence=0.9, score=1.0, pose=here, **extra)


@pytest.mark.parametrize("bloom_y,started", [(18.0, False), (8.0, True)])
def test_blooms_only_works_a_lost_bloom_it_got_close_to(monkeypatch, bloom_y, started):
    ns = _load_blooms_pattern(monkeypatch, pattern_field_size=[43, 17])
    runtime = ns["ai"].runtime
    runtime.update(current_x=0.0, current_y=6.0, movement_requires_fresh_scan=False, bloom_mode="patrol",
                   latest_target=None, ready=True, runtime_version=ns["RUNTIME_VERSION"],
                   bloom_model_selection=ns["BLOOM_MODEL_SELECTION"])
    target = _bloom(ns, runtime, 0.0, bloom_y, last_seen=time.time() - 5, locked_at=time.time() - 5)
    agc.set_locked_target(runtime, target)
    for name in ("start_scanners", "refresh_sprinkler_anchor"):
        monkeypatch.setattr(agc, name, lambda *_args, **_kwargs: None)
    path = PATTERN_PATH.with_name("blooms_ai.py")
    ns["pattern_ai_warmup_only"] = False
    ns["self"].readBlueText = lambda: ""
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
    ns["_stop_petal_feed"](runtime)
    assert not runtime.get("error")
    assert agc.locked_target(runtime) is None
    assert (runtime["bloom_mode"] == "work") == started


@pytest.mark.parametrize("seconds,rests,expected", [
    (0.05, {"sprinkler": 3}, 0), (0.2, {"sprinkler": 3}, 0.6), (2.0, {"sprinkler": 3}, 1.0), (0.5, {"bloom": 1}, 0), (0.5, None, 0)])
def test_only_a_slow_scan_is_followed_by_a_rest(monkeypatch, seconds, rests, expected):
    clock = [100.0]
    monkeypatch.setattr(agc.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(agc, "_run_model", lambda *_: clock.__setitem__(0, clock[0] + seconds) or "output")
    runtime = {} if rests is None else {"scan_rests": rests}
    assert agc.rest_left(runtime, "sprinkler") == 0
    assert agc.run_model(runtime, "sprinkler", None) == "output"
    assert agc.rest_left(runtime, "sprinkler") == pytest.approx(expected)
    clock[0] += 5
    assert agc.rest_left(runtime, "sprinkler") == 0


def test_a_second_thread_waits_for_a_slow_scan_that_is_still_running(monkeypatch):
    clock, waits = [100.0], []
    runtime = {"scan_rests": {"sprinkler": 3}}
    monkeypatch.setattr(agc.time, "monotonic", lambda: clock[0])

    def scan(*_):
        waits.append(agc.rest_left(runtime, "sprinkler"))
        clock[0] += 1.5

    monkeypatch.setattr(agc, "_run_model", scan)
    for _ in range(2):
        agc.run_model(runtime, "sprinkler", None)
        clock[0] += 1
    assert waits == [0, 2.5]


@pytest.mark.parametrize("seconds, frame_age", [(0.6, 0), (1.6, 0), (2.2, 0), (0.6, 0.4), (1.6, 0.4), (2.2, 0.4)])
def test_a_wrong_position_is_still_corrected_when_sprinkler_scans_are_slow(monkeypatch, seconds, frame_age):
    clock = [200.0]
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(0, 0)], current_x=6.0)
    runtime["scan_rests"] = {"sprinkler": 3}
    monkeypatch.setattr(agc.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(agc, "_run_model", lambda *_: clock.__setitem__(0, clock[0] + seconds))
    monkeypatch.setattr(agc, "_infer_sprinkler_coalesced", lambda rt, frame: agc.run_model(rt, "sprinkler", frame))
    found = []
    for _ in range(7):
        clock[0] += agc.rest_left(runtime, "sprinkler")
        found.append(_find(runtime, frame_time=clock[0] - frame_age))
    assert any(found)
    clock[0] += 3  # and it rests again once the sprinkler is out of sight
    agc.run_model(runtime, "sprinkler", None)
    assert agc.rest_left(runtime, "sprinkler") == 1.0


def test_the_scan_after_a_walk_never_shares_the_model_with_the_scanner_thread(monkeypatch):
    # OpenCV's nets can't be used by two threads at once.
    running, overlaps, scanned_by = [], [], set()

    class Net:
        def setInput(self, _image):
            running.append(1)
            overlaps.append(len(running) > 1)

        def forward(self):
            time.sleep(0.01)
            running.pop()

    runtime = {"ready": True, "bloom_model_kind": "opencv_onnx", "bloom_session": Net()}
    monkeypatch.setattr(agc, "ensure_capture_thread", lambda *a, **kw: None)
    monkeypatch.setattr(agc, "wait_for_capture_ready", lambda *a, **kw: True)

    def scan(rt):
        scanned_by.add(threading.current_thread())
        agc.run_model(rt, "bloom", None)

    try:
        for _ in range(30):
            runtime["latest_scan_time"] = 0.0
            agc.start_scanners(runtime, scan, 0.0, {}, {}, None)
    finally:
        agc.stop_scanner_thread(runtime)
    assert len(scanned_by) == 2 and not any(overlaps)


def test_the_scan_loops_wait_out_the_rest():
    waits = []
    stop = SimpleNamespace(is_set=lambda: bool(waits), wait=waits.append)
    soon = time.monotonic() + 5
    agc.scanner_loop({"ready": True, "scanner_stop_event": stop, "bloom_rest_until": soon}, lambda _rt: None, 0.08)
    assert waits.pop() == pytest.approx(5, abs=0.5)
    # No session here, so a scan would fail instead of waiting.
    agc.sprinkler_scanner_loop({"ready": True, "sprinkler_scanner_stop_event": stop, "sprinkler_rest_until": soon},
                               0.05, {}, {}, apply_fn=lambda *_: None)
    assert waits.pop() == pytest.approx(5, abs=0.5)


@pytest.mark.parametrize("shown, seconds, scans", [(True, 0.02, 1), (True, 0.2, 0), (False, 0.02, 0)])
def test_the_sprinkler_keeps_up_while_its_box_is_shown_and_the_model_is_quick(monkeypatch, shown, seconds, scans):
    checks, found = iter([False, False, True]), []   # it stops after the position could have been corrected
    runtime = {"ready": True, "sprinkler_session": object(), "last_anchor_time": time.time(), "boxes_shown": shown,
               "sprinkler_scan_seconds": seconds, "current_x": 3.0,
               "sprinkler_scanner_stop_event": SimpleNamespace(is_set=lambda: next(checks, True), wait=lambda _s: None)}
    monkeypatch.setattr(agc, "wait_for_latest_frame", lambda *_a, **_k: ("frame", 1, 1.0))
    monkeypatch.setattr(agc, "find_sprinkler", lambda *_a, **_k: found.append(1) or (1.0, 0.0, 1.0, "Sprinkler", 0.9))
    agc.sprinkler_scanner_loop(runtime, 0.01, {}, {"field_drift_compensation": True, "use_sprinkler_model": True,
                                                   "anchor_refresh_interval": 60.0, "max_passive_distance": 8.0})
    assert len(found) == scans and runtime["current_x"] == 3.0   # the position is still corrected as rarely as before


def test_blooms_does_not_look_for_the_sprinkler_during_its_rest(monkeypatch):
    ns = _load_blooms_pattern(monkeypatch)
    monkeypatch.setitem(ns, "_bloom_sprinkler_anchor_should_run", lambda _rt: True)
    monkeypatch.setattr(agc, "refresh_sprinkler_anchor", lambda *_args, **_kwargs: True)
    assert ns["_refresh_bloom_sprinkler_anchor"]({}) is True
    assert ns["_refresh_bloom_sprinkler_anchor"]({"sprinkler_rest_until": time.monotonic() + 5}) is False


def test_blooms_keeps_its_bloom_when_the_position_is_corrected(monkeypatch):
    ns = _load_blooms_pattern(monkeypatch)
    runtime = dict(current_x=1.0, current_y=1.0, latest_bloom_candidates=[])
    ns["_start_bloom_work"](runtime, _bloom(ns, runtime, 1.0, 1.2))
    runtime["current_y"] = 3.0  # a correction, not a walk
    runtime["latest_bloom_candidates"] = [_bloom(ns, runtime, 1.0, 3.2)]
    assert ns["_active_bloom_detection"](runtime)["future_y"] == pytest.approx(3.2)
    # A second correction before the next scan moves both.
    runtime["current_y"] = 1.0
    assert ns["_active_bloom_detection"](runtime)["future_y"] == pytest.approx(1.2)
    # So does one that lands just before the sweep.
    runtime["current_x"] = 3.0
    assert ns["_start_petal_orbit"](runtime)
    assert runtime["petal_orbit_center"] == pytest.approx((3.0, 1.2))


@pytest.mark.parametrize("keys", [["w"], ["w", "d"]])
@pytest.mark.parametrize("speed,before,after,release", [(40.0, 0.01, 0.01, 0.01), (60.0, 0.0, 0.02, 0.02)])
def test_blooms_walks_count_the_time_spent_sending_keys(monkeypatch, keys, speed, before, after, release):
    """On macOS pressing a key also releases fn first. On Windows each event is followed by a pause."""
    clock = _Clock(100.0)
    down, held = {}, {}

    class SlowKeys:
        def currentSpeed(self):
            return speed

        def keyDown(self, key, pause=True):
            clock.advance(before)
            down[key] = clock()
            clock.advance(after)

        def keyUp(self, key, pause=True):
            held[key] = clock() - down[key]
            clock.advance(release)

        def tileWait(self, tiles, until=None, *, on_progress=None):
            clock.advance(tiles * 4 / speed)
            return True

    ns = _load_blooms_pattern(monkeypatch, SlowKeys())
    monkeypatch.setattr(time, "perf_counter", clock)
    walker = ns["walk_keys"]
    agc.tile_multi_walk(walker, keys, 3.0)  # learns how long a key takes
    held.clear()
    agc.tile_multi_walk(walker, keys, 3.0)
    assert set(held) == set(keys)
    for key in keys:
        assert held[key] * speed / 4 == pytest.approx(3.0, abs=0.11), key


@pytest.mark.parametrize("walk", [agc.tile_multi_walk, agc.interruptible_tile_walk])
def test_blooms_releases_every_key_when_the_first_release_fails(monkeypatch, walk):
    class FlakyKeyboard(_FakeKeyboard):
        walkLeft = 0
        failed = False

        def keyUp(self, key, *args, **kwargs):
            if not self.failed:
                self.failed = True
                raise OSError("key event failed")
            super().keyUp(key, *args, **kwargs)

        def tileWait(self, tiles, until=None, *, on_progress=None):
            return super().tileWait(tiles, on_progress)

    keyboard = FlakyKeyboard()
    walk(_load_blooms_pattern(monkeypatch, keyboard)["walk_keys"], ["w", "d"], 1.0)
    assert keyboard.failed and keyboard.held == []
