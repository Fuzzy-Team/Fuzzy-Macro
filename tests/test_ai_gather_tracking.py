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

    def keyDown(self, key, *_args):
        self.held.append(key)

    def keyUp(self, key, *_args):
        if key in self.held:
            self.held.remove(key)

    def tileWait(self, tiles, on_pause=None):
        self.calls += 1
        if self.fail_on_call is not None and self.calls == self.fail_on_call:
            raise RuntimeError("walk interrupted")
        self.walked.append((tuple(self.held), tiles))
        if self.clock is not None and self.speed_tps > 0:
            self.clock.advance(tiles / self.speed_tps)


def _make_sprinkler_runtime(
    monkeypatch,
    detections_fn,
    *,
    current_x=0.0,
    current_y=0.0,
    field_dimensions=BLUE_FLOWER_DIMS,
    field_center=(0.0, 0.0),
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
        "field_dimensions": field_dimensions,
        "field_center": field_center,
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


def _find(runtime, *, frame_time=None, max_distance=12.0, confidence_threshold=0.6, target_label=None):
    return agc.find_sprinkler(
        runtime,
        frame=object(),
        confidence_threshold=confidence_threshold,
        max_distance=max_distance,
        target_label=target_label,
        frame_time=frame_time,
    )


def _load_fuzzy_pattern(monkeypatch, *, pattern_overrides=None):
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
    }
    if pattern_overrides:
        ns.update(pattern_overrides)
    code = compile(PATTERN_PATH.read_text(encoding="utf-8"), str(PATTERN_PATH), "exec")
    exec(code, ns)
    return ns, fake_self



@pytest.mark.parametrize("drift", [2.0, 5.4])
def test_in_bounds_drift_corrected_immediately(monkeypatch, drift):
    clock = _Clock(100.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    # True player is at x=0, sprinkler is at x=0, dead reckoning drifted by +drift.
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0)],
        current_x=drift,
    )

    result = _find(runtime, frame_time=clock())
    assert result is not None
    assert agc.apply_sprinkler_anchor_result(
        runtime, result, max_passive_distance=10.0, frame_time=clock()
    )
    assert runtime["current_x"] == pytest.approx(0.0)
    assert runtime["current_y"] == pytest.approx(0.0)


@pytest.mark.parametrize("drift", [6.4, 8.4])
def test_oob_drift_recovers_on_fourth_distinct_sighting_spanning_window(monkeypatch, drift):
    clock = _Clock(200.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0)],
        current_x=drift,
    )

    for step in range(3):
        assert _find(runtime, frame_time=200.0 + step * 0.6) is None

    recovered = _find(runtime, frame_time=200.0 + 1.8)
    assert recovered is not None
    assert runtime.get("_oob_sprinklers") == []
    assert agc.apply_sprinkler_anchor_result(
        runtime, recovered, max_passive_distance=10.0, frame_time=201.8
    )
    assert runtime["current_x"] == pytest.approx(0.0)
    assert runtime["current_y"] == pytest.approx(0.0)


@pytest.mark.parametrize('player_x,tx', [(0.0, 6.5), (2.9, 3.2), (7.0, 6.5)])
def test_steady_neighbor_cannot_pull_player_out_of_field(monkeypatch, player_x, tx):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(tx, 0)], current_x=player_x)
    for step in range(8):
        assert _find(runtime, frame_time=200.0 + step * 0.75) is None


def test_old_inference_cannot_reverse_a_newer_anchor(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    assert agc.apply_sprinkler_anchor_result(runtime, (-1, 0, 1, 'Sprinkler', 0.9),
                                             max_passive_distance=8, frame_time=200.5)
    assert not agc.apply_sprinkler_anchor_result(runtime, (-2, 0, 2, 'Sprinkler', 0.9),
                                                 max_passive_distance=8, frame_time=200.0)
    assert runtime['current_x'] == 1


def test_shutdown_discards_last_field_frame(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    agc.publish_frame(runtime, object())
    agc.shutdown_runtime(runtime, None)
    agc.enable_pose_tracking(runtime)
    assert agc.get_latest_frame(runtime, copy=False)[0] is None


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


def test_oob_burst_within_min_span_does_not_recover(monkeypatch):
    clock = _Clock(300.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0)],
        current_x=7.0,
    )

    for i in range(10):
        assert _find(runtime, frame_time=300.0 + i * 0.1) is None


def test_oob_duplicate_frame_time_counts_as_one_sighting(monkeypatch):
    clock = _Clock(400.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0)],
        current_x=7.0,
    )

    # First distinct frame at t=400.0.
    assert _find(runtime, frame_time=400.0) is None
    # Repeated scans of the same frame_time t=401.6 must not accumulate 4 sightings.
    for _ in range(5):
        assert _find(runtime, frame_time=401.6) is None

    # Only 2 distinct timestamps exist (400.0 and 401.6), so 402.0 is only the 3rd.
    assert _find(runtime, frame_time=402.0) is None
    # 4th distinct timestamp spanning >=1.5s recovers.
    assert _find(runtime, frame_time=402.5) is not None


def test_oob_two_detections_in_same_scan_count_as_one_timestamp(monkeypatch):
    clock = _Clock(500.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0), _det(0.3, 0.2)],
        current_x=7.0,
    )

    # Three scans with 2 detections each = 6 entries, but only 3 distinct timestamps.
    assert _find(runtime, frame_time=500.0) is None
    assert _find(runtime, frame_time=500.8) is None
    assert _find(runtime, frame_time=501.6) is None
    assert _find(runtime, frame_time=502.4) is not None


def test_oob_moving_detections_do_not_recover(monkeypatch):
    clock = _Clock(600.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    positions = [(0.0, 0.0), (2.0, 0.0), (4.0, 0.0), (6.0, 0.0), (8.0, 0.0)]
    idx = {"i": 0}
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(*positions[idx["i"]])],
        current_x=7.0,
    )

    for i in range(len(positions)):
        idx["i"] = i
        assert _find(runtime, frame_time=600.0 + i * 0.6) is None


def test_oob_old_sightings_expire_outside_window(monkeypatch):
    clock = _Clock(700.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0)],
        current_x=7.0,
    )

    assert _find(runtime, frame_time=700.0) is None
    assert _find(runtime, frame_time=701.0) is None
    assert _find(runtime, frame_time=702.0) is None
    # Jump beyond OOB_SPRINKLER_WINDOW_S (6.0s) so the earliest sighting expires.
    assert _find(runtime, frame_time=706.5) is None
    assert _find(runtime, frame_time=707.2) is None
    # 702.0, 706.5, 707.2, 707.9 are all inside 6.0s and span >=1.5s.
    assert _find(runtime, frame_time=707.9) is not None


def test_oob_buffer_cleared_on_in_bounds_detection(monkeypatch):
    clock = _Clock(800.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    det_x = {"x": 7.0}
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0)],
        current_x=0.0,
    )

    for step in range(3):
        runtime["current_x"] = det_x["x"]
        assert _find(runtime, frame_time=800.0 + step * 0.6) is None
    assert len(runtime["_oob_sprinklers"]) == 3

    # In-bounds detection clears buffer.
    runtime["current_x"] = 0.0
    assert _find(runtime, frame_time=801.8) is not None
    assert runtime["_oob_sprinklers"] == []

    # Returning out-of-bounds must start accumulating from zero again.
    runtime["current_x"] = 7.0
    assert _find(runtime, frame_time=802.2) is None
    assert len(runtime["_oob_sprinklers"]) == 1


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


def test_oob_respects_confidence_and_target_label(monkeypatch):
    clock = _Clock(950.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch,
        lambda: [_det(0.0, 0.0, class_id=0, confidence=0.4), _det(0.0, 0.0, class_id=1, confidence=0.95)],
        current_x=7.0,
    )

    for step in range(5):
        assert _find(
            runtime,
            frame_time=950.0 + step * 0.6,
            confidence_threshold=0.6,
            target_label="Sprinkler",
        ) is None
    assert runtime.get("_oob_sprinklers", []) == []



def test_mid_walk_anchor_does_not_overwrite_current_position(monkeypatch):
    clock = _Clock(1000.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    kb = _FakeKeyboard(clock=clock, speed_tps=7.0)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], current_x=0.0, current_y=0.0)

    t0 = clock()
    assert agc.walk_tracked(runtime, kb, 4.0, 0.0, "w", "s", "a", "d")
    assert runtime["current_x"] == pytest.approx(4.0)

    # Frame captured halfway through the 4-tile walk (rendered at t0 + 2/7).
    mid_frame_time = t0 + (2.0 / 7.0) + agc.FRAME_POSE_LAG_S
    assert agc.pose_at(runtime, mid_frame_time)[0] == pytest.approx(2.0, abs=1e-6)

    # Sprinkler at world origin was seen at tx=-2.0 from the midpoint.
    result = (-2.0, 0.0, 2.0, "Sprinkler", 0.95, (0, 0, 0, 0))
    assert agc.apply_sprinkler_anchor_result(
        runtime, result, max_passive_distance=8.0, frame_time=mid_frame_time
    )
    assert runtime["current_x"] == pytest.approx(4.0, abs=1e-6)
    assert runtime["current_y"] == pytest.approx(0.0, abs=1e-6)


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
        "_oob_sprinklers": [(1.0, 2.0, 3.0)],
        "_recalibrate_failed_at": 123.4,
        "_anchor_shift": (1.5, -0.5),
        "pose_tracking_enabled": True,
        "token_frame_time": 456.7,
        "scan_lock": threading.Lock(),
    }

    agc.shutdown_runtime(runtime, lambda *_args, **_kwargs: None)
    assert runtime["current_x"] == 0.0
    assert runtime["current_y"] == 0.0
    assert runtime["_walk_history"] is None
    assert runtime["_oob_sprinklers"] == []
    assert runtime["_recalibrate_failed_at"] == 0.0
    assert runtime["_anchor_shift"] == (0.0, 0.0)
    assert runtime["pose_tracking_enabled"] is False
    assert runtime["token_frame_time"] == 0.0


def test_fuzzy_find_best_token_uses_pose_at_token_frame_time(monkeypatch):
    clock = _Clock(1700.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    ns, fake_self = _load_fuzzy_pattern(monkeypatch)
    fake_self.keyboard = _FakeKeyboard(clock=clock, speed_tps=7.0)
    monkeypatch.setattr(ns["time"], "time", clock)
    monkeypatch.setattr(agc, "relative_distance", lambda cx, cy, _h: (float(cx), float(cy)))
    monkeypatch.setattr(agc, "model_point_to_capture", lambda _rt, x, y: (x, y))

    runtime = {
        "current_x": 0.0,
        "current_y": 0.0,
        "movement_count": 0,
        "homography": None,
        "token_labels": {7: "Blue Boost"},
        "token_frame_time": 0.0,
    }
    agc.enable_pose_tracking(runtime)
    t0 = clock()
    assert agc.walk_tracked(runtime, fake_self.keyboard, 4.0, 0.0, "w", "s", "a", "d")
    runtime["token_frame_time"] = t0 + (2.0 / 7.0) + agc.FRAME_POSE_LAG_S

    target = ns["_find_best_token"](runtime, [((0.5, 0.0, 0.5, 0.0), 7, 0.9)])
    assert target is not None
    # Midpoint x=2.0 + token tx=0.5 -> future_x=2.5 (inside hard_leash=2.72;
    # using post-walk x=4.0 would place it at 4.5 and reject it).
    assert target["future_x"] == pytest.approx(2.5, abs=1e-6)
    assert target["future_y"] == pytest.approx(0.0, abs=1e-6)


def test_pause_freezes_live_anchor_and_finished_segment(monkeypatch):
    import ast

    clock = _Clock(1000)
    monkeypatch.setattr(time, 'monotonic', clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    keys = _FakeKeyboard()
    keys.currentSpeed = lambda: 28
    paused = False

    def wait_for_resume():
        nonlocal paused
        paused = True
        clock.advance(2)
        clock.advance(1.5)  # Fullscreen restoration runs with the keys still released.
        assert agc.apply_sprinkler_anchor_result(runtime, (-1, 0, 1, 'Sprinkler', 0.9),
                                                 max_passive_distance=8, frame_time=clock())
        return 3.5

    # Exercise the actual keyboard loop without installing the platform event tap.
    path = Path(agc.__file__).parents[1] / 'controls' / 'keyboard.py'
    cls = next(n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef) and n.name == 'keyboard')
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ('tileWait', '_walkDistance')]
    ns = dict(time=SimpleNamespace(perf_counter=clock, sleep=lambda s: clock.advance(max(s, 1e-6))), WALK_TICK=1 / 7,
              check_run_state=lambda: (False, not paused and clock() > 1000), _pausePoint=wait_for_resume)
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(path), 'exec'), ns)
    for method in methods:
        setattr(keys, method.name, ns[method.name].__get__(keys))

    assert agc.walk_tracked(runtime, keys, 4, 0, 'w', 's', 'a', 'd')
    assert paused and not keys.held
    assert runtime['current_x'] == pytest.approx(4)
    assert agc.pose_at(runtime, 1003) == pytest.approx((1, 0), abs=0.02)
    assert agc.walk_displacement_since(runtime, 1003) == pytest.approx((3, 0), abs=0.02)


@pytest.mark.parametrize('record', [False, True])
def test_capture_expires_during_inference_without_direct_grab(monkeypatch, record):
    ns, _ = _load_fuzzy_pattern(monkeypatch)
    ns['RECORD_VIDEO'] = record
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
    ns['_preprocess_token_frame'] = lambda frame, *a, **kw: frame
    monkeypatch.setattr(agc, 'run_model', lambda *a: clock.advance(0.05))
    monkeypatch.setattr(agc, 'decode_detections', lambda *a: [])
    assert ns['_scan_tokens_once'](runtime) == ([], None)
    assert runtime['ready'] and runtime['latest_target'] is None
    assert not agc.prepare_recording(runtime, object(), 'fuzzy', record, 12, None)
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
    ns['_preprocess_token_frame'] = lambda frame, *a, **kw: frame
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


def test_late_observation_preserves_newer_recovery_evidence(monkeypatch):
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(1, 0)], current_x=8)
    for t in (10, 10.5, 11, 9):
        assert _find(runtime, frame_time=t) is None
    assert _find(runtime, frame_time=11.5) is not None


def test_recalibration_does_not_walk_to_superseded_anchor(monkeypatch):
    ns, owner = _load_fuzzy_pattern(monkeypatch)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [])
    owner._fuzzy_ai_gather_state = runtime
    assert agc.apply_sprinkler_anchor_result(runtime, (-1, 0, 1, 'Sprinkler', 0.9),
                                             max_passive_distance=8, frame_time=12)
    ns['_find_sprinkler_with_retry'] = lambda *a, **kw: ((2, 0, 2, 'Sprinkler', 0.9), 11)
    assert not ns['_recalibrate'](runtime)
    assert not owner.keyboard.walked
    assert runtime['current_x'] == 1


def test_recalibration_shift_applies_to_inflight_scores(monkeypatch):
    ns, owner = _load_fuzzy_pattern(monkeypatch)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [], current_x=3)
    owner._fuzzy_ai_gather_state = runtime
    ns['_find_sprinkler_with_retry'] = lambda *a, **kw: ((-1, 0, 1, 'Sprinkler', 0.9), 11)
    assert ns['_recalibrate'](runtime)
    assert runtime['_anchor_shift'] == pytest.approx((-2, 0))
    assert runtime['current_x'] == 0
    assert not runtime['latest_targets']


def test_fuzzy_recalibrate_backoff_and_walk_displacement(monkeypatch):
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

    def fake_find_retry(_rt, return_frame_time=False):
        calls["find"] += 1
        return (None, 0.0) if return_frame_time else None

    ns["_find_sprinkler_with_retry"] = fake_find_retry
    ns["_execute_movement"] = lambda tx, ty: calls["moves"].append((tx, ty)) or True

    assert not ns["_recalibrate"](runtime)
    assert calls["find"] == 1
    assert runtime["_recalibrate_failed_at"] == pytest.approx(1800.0)

    # Inside backoff window: returns False without scanning again.
    clock.advance(agc.RECALIBRATE_RETRY_BACKOFF_S - 0.5)
    assert not ns["_recalibrate"](runtime)
    assert calls["find"] == 1

    # Past backoff window: succeeds and subtracts displacement walked since returned frame_time.
    clock.advance(0.6)
    t0 = clock()
    assert agc.walk_tracked(runtime, fake_self.keyboard, 1.0, 0.0, "w", "s", "a", "d")
    captured_frame_time = t0 + agc.FRAME_POSE_LAG_S

    def fake_find_hit(_rt, return_frame_time=False):
        calls["find"] += 1
        hit = (-2.0, 0.0, 2.0, "Sprinkler", 0.95, (0, 0, 0, 0))
        return (hit, captured_frame_time) if return_frame_time else hit

    ns["_find_sprinkler_with_retry"] = fake_find_hit
    assert ns["_recalibrate"](runtime)
    assert calls["find"] == 2
    assert runtime["_recalibrate_failed_at"] == 0.0
    assert len(calls["moves"]) == 1
    assert calls["moves"][0][0] == pytest.approx(-3.0, abs=1e-6)
    assert calls["moves"][0][1] == pytest.approx(0.0, abs=1e-6)
    assert runtime["current_x"] == pytest.approx(0.0)
    assert runtime["current_y"] == pytest.approx(0.0)
    assert runtime["movement_count"] == 0


def test_find_sprinkler_return_frame_time_avoids_shared_slot(monkeypatch):
    clock = _Clock(1900.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(monkeypatch, lambda: [_det(0.5, 0.0)], current_x=0.0, current_y=0.0)
    res1, ft1 = agc.find_sprinkler(
        runtime,
        frame=object(),
        confidence_threshold=0.6,
        max_distance=12.0,
        frame_time=1899.25,
        return_frame_time=True,
    )
    res2, ft2 = agc.find_sprinkler(
        runtime,
        frame=object(),
        confidence_threshold=0.6,
        max_distance=12.0,
        frame_time=1899.75,
        return_frame_time=True,
    )
    assert res1 is not None and res2 is not None
    assert ft1 == pytest.approx(1899.25)
    assert ft2 == pytest.approx(1899.75)
    assert "sprinkler_frame_time" not in runtime


def test_oob_recovery_disabled_without_pose_tracking(monkeypatch):
    clock = _Clock(2000.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch, lambda: [_det(1.0, 0.0)], current_x=6.4, current_y=0.0, pose_tracking=False
    )
    for _ in range(6):
        assert _find(runtime, frame_time=clock()) is None
        clock.advance(0.6)
    assert runtime.get("_oob_sprinklers", []) == []


def test_oob_duplicate_frame_time_does_not_evict_earlier_sightings(monkeypatch):
    clock = _Clock(2100.0)
    monkeypatch.setattr(agc.time, "monotonic", clock)
    runtime = _make_sprinkler_runtime(
        monkeypatch, lambda: [_det(1.0, 0.0)], current_x=6.4, current_y=0.0, pose_tracking=True
    )
    t_first = clock()
    assert _find(runtime, frame_time=t_first) is None
    for _ in range(150):
        assert _find(runtime, frame_time=t_first) is None
    assert len(runtime["_oob_sprinklers"]) == 1
    clock.advance(0.6)
    assert _find(runtime, frame_time=clock()) is None
    clock.advance(0.6)
    assert _find(runtime, frame_time=clock()) is None
    clock.advance(0.6)
    assert _find(runtime, frame_time=clock()) is not None


def test_apply_anchor_updates_pose_and_targets_under_scan_lock(monkeypatch):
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
        "latest_target": {"name": "Blue Boost", "future_x": 2.0, "future_y": 0.0},
        "locked_target": {"name": "Focus", "future_x": 2.0, "future_y": 0.0},
        "latest_targets": [{"name": "Blue Boost", "future_x": 2.0, "future_y": 0.0}],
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
    assert runtime["current_x"] == pytest.approx(2.5)
    assert runtime["_anchor_shift"] == pytest.approx((-1.5, 0.0))
    assert runtime["latest_targets"][0]["future_x"] == pytest.approx(0.5)


def test_concurrent_walk_pose_and_anchor_no_deadlock():
    runtime = {
        "current_x": 0.0,
        "current_y": 0.0,
        "movement_count": 0,
        "sprinkler_spots": [(0.0, 0.0)],
        "scan_lock": threading.Lock(),
        "latest_target": {"name": "Blue Boost", "future_x": 1.0, "future_y": 0.5},
        "locked_target": {"name": "Focus", "future_x": 0.5, "future_y": 1.0},
        "latest_targets": [{"name": "Blue Boost", "future_x": 1.0, "future_y": 0.5}],
    }
    agc.enable_pose_tracking(runtime)
    barrier = threading.Barrier(3, timeout=3)
    errors = []

    class PausedKeyboard(_FakeKeyboard):
        def tileWait(self, tiles, on_pause=None):
            barrier.wait()
            barrier.wait()

    def walker():
        kb = PausedKeyboard()
        for _ in range(40):
            agc.walk_tracked(runtime, kb, 0.5, 0.0, "w", "s", "a", "d")

    def reader():
        for _ in range(40):
            barrier.wait()
            agc.pose_at(runtime, time.monotonic())
            agc.walk_displacement_since(runtime, time.monotonic() - 0.05)
            barrier.wait()

    def anchor():
        for _ in range(40):
            barrier.wait()
            agc.apply_sprinkler_anchor_result(
                runtime,
                (-0.5, -0.25, math.hypot(0.5, 0.25), "Sprinkler", 0.9, (0, 0, 0, 0)),
                max_passive_distance=8.0,
                frame_time=time.monotonic(),
            )
            barrier.wait()

    orig_excepthook = threading.excepthook
    threading.excepthook = lambda args: errors.append(args.exc_value)
    try:
        threads = [
            threading.Thread(target=walker),
            threading.Thread(target=reader),
            threading.Thread(target=anchor),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)
            assert not t.is_alive(), "concurrent pose tracking deadlocked"
    finally:
        threading.excepthook = orig_excepthook
    assert errors == []
