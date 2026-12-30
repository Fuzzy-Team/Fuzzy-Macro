from types import SimpleNamespace

import numpy as np
import pytest


def _drift_with(target_label, detections):
    module = pytest.importorskip("modules.submacros.fieldDriftCompensation", exc_type=ImportError)
    drift = module.fieldDriftCompensation.__new__(module.fieldDriftCompensation)
    drift.__dict__.update(
        _sprinkler_model_failed=False,
        _sprinkler_target_read=True,
        _sprinkler_target_label=target_label,
        _sprinkler_input_size=736,
        _sprinkler_label_map={0: "Sprinkler", 1: "Supreme"},
        _sprinkler_confidence_threshold=0.6,
        _sprinkler_model_kind="coreml",
        _sprinkler_input_name="image",
        _sprinkler_output_name="var_1445",
        _sprinkler_input_is_image=False,
    )

    class FakeSession:
        def predict(self, data):
            return {"var_1445": None}

    drift._sprinkler_session = FakeSession()
    drift._preprocess_sprinkler_image = lambda img: img
    drift._postprocess_sprinkler_output = lambda out: list(detections)
    return drift


def _image():
    return np.zeros((736, 736, 3), dtype=np.uint8)


def test_only_wrong_type_sprinkler_detected_returns_none():
    """With a target type configured, a detection of another type is not the sprinkler."""
    drift = _drift_with("Supreme", [((10, 10, 110, 110), 0, 0.9)])
    assert drift.getSprinklerInImage(_image()) is None


def test_matching_type_sprinkler_is_returned():
    drift = _drift_with("Supreme", [((10, 10, 110, 110), 0, 0.9), ((100, 100, 200, 200), 1, 0.8)])
    assert drift.getSprinklerInImage(_image()) == (150.0, 150.0)


def test_best_confidence_among_matching_type_is_returned():
    drift = _drift_with("Supreme", [((0, 0, 20, 20), 1, 0.7), ((100, 100, 200, 200), 1, 0.95), ((10, 10, 110, 110), 0, 0.99)])
    assert drift.getSprinklerInImage(_image()) == (150.0, 150.0)


def test_no_target_type_returns_best_detection_overall():
    drift = _drift_with(None, [((10, 10, 110, 110), 0, 0.9), ((100, 100, 200, 200), 1, 0.8)])
    assert drift.getSprinklerInImage(_image()) == (60.0, 60.0)


@pytest.mark.parametrize("mode", ["slow", "fast"])
@pytest.mark.parametrize("ending", ["resume", "stop"])
@pytest.mark.parametrize("lost", [False, True], ids=["in-view", "lost-for-a-moment"])
def test_a_pause_lets_go_of_the_keys_while_lining_up(monkeypatch, mode, ending, lost):
    """The slow way kept its key down for the rest of the step, and both ways went on to press new ones."""
    module = pytest.importorskip("modules.submacros.fieldDriftCompensation", exc_type=ImportError)
    from modules.controls import keyboard, sleep
    from modules.screen import virtual_display

    now, held, presses, duringPause, pauseAt = [0.0], set(), [], [], 0.05
    run = SimpleNamespace(value=2)
    monkeypatch.setattr(sleep, "_run_state", run)
    monkeypatch.setattr(keyboard, "_held", [])
    monkeypatch.setattr(keyboard, "keys", SimpleNamespace(
        keyDown=lambda key, **_: (held.add(key), presses.append(now[0])), keyUp=lambda key, **_: held.discard(key)))
    monkeypatch.setattr(virtual_display, "input_allowed", lambda *_: True)
    monkeypatch.setattr(virtual_display, "stalled", lambda: False)

    def tick(seconds):
        end = now[0] + seconds
        while now[0] < end - 1e-9:
            now[0] += min(0.01, end - now[0])
            if run.value == 2 and pauseAt <= now[0] < 1:
                run.value = 6  # paused once, partway through a step
            if run.value == 6 and now[0] > pauseAt + 0.06:
                duringPause.append(set(held))
        if run.value == 6 and now[0] > 30:
            run.value = 2 if ending == "resume" else 0

    clock = SimpleNamespace(sleep=tick, monotonic=lambda: now[0], perf_counter=lambda: now[0], time=lambda: now[0])
    for user in (module, keyboard, sleep):
        monkeypatch.setattr(user, "time", clock)

    drift = module.fieldDriftCompensation.__new__(module.fieldDriftCompensation)
    drift.robloxWindow = SimpleNamespace(mw=1000, mh=800)

    def locate():
        if lost and mode == "fast" and 0.03 < now[0] < pauseAt + 0.03:
            return None
        return (100, 400) if now[0] < 30.5 else (500, 400)

    getattr(drift, mode + "FieldDriftCompensation")((100, 400), locate)
    assert duringPause and not any(duringPause)
    assert not held and not any(pauseAt < at < 30 for at in presses)
    assert any(at > 30 for at in presses) == (ending == "resume")
    assert (now[0] >= 30.5) == (ending == "resume")  # the pause doesn't use up the time to line up
