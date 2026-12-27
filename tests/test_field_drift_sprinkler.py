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
