from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

from modules.macro import afb, collectibles
from modules.macro.afb import AFBMixin


def _make_booster_macro():
    macro = MagicMock(
        setdat={},
        collectCooldowns={"blue_booster": 2700},
        _fieldBoosterGlitterGeneration=0,
    )
    macro.isBesideE.return_value = "use blue field booster"
    extractor = AFBMixin()
    macro._extractAFBBoostedFields.side_effect = extractor._extractAFBBoostedFields
    return macro


@pytest.mark.parametrize(
    "reads, expected_field, expected_calls",
    [
        (["The Pine Tree Forest is now boosted!"], "pine tree", 1),
        (["", "nothing yet", "The Bamboo Field is now boosted!", "unused"], "bamboo", 3),
        # Non-explicit fallback text on read 1 must not break early; explicit boost on read 2 wins.
        (["Bamboo Field looks sunny", "The Pine Tree Forest is now boosted!", "unused"], "pine tree", 2),
        # If no explicit boost line ever appears, fallback still resolves after all 4 reads.
        (["Bamboo Field", "", "", ""], "bamboo", 4),
        (["", "unrelated text", "", ""], "", 4),
    ],
)
def test_field_booster_ocr_early_exit_and_retry(monkeypatch, reads, expected_field, expected_calls):
    events = []
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "sleep", lambda seconds: events.append(("sleep", seconds)))
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(time=lambda: 1000.0, sleep=lambda _s: None))
    monkeypatch.setattr(collectibles, "broadcast_to_field_alts", lambda *_a, **_k: None)
    monkeypatch.setattr(
        collectibles.threading,
        "Thread",
        lambda *_a, **_k: SimpleNamespace(start=lambda: None),
    )

    read_iter = iter(reads)

    def fake_read(_window):
        events.append(("ocr", None))
        return next(read_iter, "")

    monkeypatch.setattr(collectibles.ocr, "readBlueText", fake_read)

    macro = _make_booster_macro()
    result = collectibles.CollectiblesMixin.collect(macro, "blue_booster")

    assert result == expected_field
    ocr_calls = [e for e in events if e[0] == "ocr"]
    assert len(ocr_calls) == expected_calls
    # Keep the 3s sleep before the first OCR read so stale feed lines aren't misread.
    assert events[0] == ("sleep", 3)


@pytest.mark.parametrize("stop_when", ["during_sleep", "during_first_read"])
def test_field_booster_ocr_stops_cleanly_on_is_stopped(monkeypatch, stop_when):
    stopped = [False]
    ocr_calls = [0]

    def fake_sleep(_seconds):
        if stop_when == "during_sleep":
            stopped[0] = True

    def fake_read(_window):
        ocr_calls[0] += 1
        if stop_when == "during_first_read":
            stopped[0] = True
        return ""

    monkeypatch.setattr(collectibles, "is_stopped", lambda: stopped[0])
    monkeypatch.setattr(collectibles, "sleep", fake_sleep)
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(time=lambda: 1000.0, sleep=lambda _s: None))
    monkeypatch.setattr(collectibles.ocr, "readBlueText", fake_read)
    broadcasts = []
    monkeypatch.setattr(collectibles, "broadcast_to_field_alts", lambda *_a, **_k: broadcasts.append(True))

    macro = _make_booster_macro()
    result = collectibles.CollectiblesMixin.collect(macro, "blue_booster")

    assert result is None
    assert ocr_calls[0] == (0 if stop_when == "during_sleep" else 1)
    assert not broadcasts
    macro.saveTiming.assert_not_called()
    macro.hourlyReport.addHourlyStat.assert_called_once()


def _make_afb_host(now, dice="field dice", attempts=1):
    class Host(AFBMixin):
        AFBglitter = cAFBglitter = cAFBDice = failed = AFBLIMIT = False
        robloxWindow = SimpleNamespace(mx=0, my=0, mw=1000, mh=800)

        def __init__(self):
            self.setdat = {
                "Auto_Field_Boost": True,
                "AFB_rebuff": 15,
                "AFB_glitter": False,
                "AFB_dice": dice,
                "AFB_field": "rose",
                "AFB_slotD": 1,
                "AFB_slotG": 2,
                "AFB_attempts": attempts,
                "AFB_limit_on": False,
                "AFB_limit": 0,
                "AFB_wait": 0,
            }
            self.timings = {}
            self.keyboard = MagicMock()
            self.logger = MagicMock()
            self.pressHotbarSlot = MagicMock(return_value=True)

        def clear_task_status(self):
            return None

        def saveAFB(self, name):
            self.timings[name] = now[0]

        def hasAFBRespawned(self, name, cooldown):
            return now[0] - self.timings.get(name, 0) >= cooldown

        def blueTextImageSearch(self, _text):
            return True

    return Host()


@pytest.mark.parametrize(
    "dice, attempts, reads, expected_result, expected_calls",
    [
        ("field dice", 1, ["The Rose Field is now boosted!"], ["rose"], 1),
        ("field dice", 1, ["", "", "The Rose Field is now boosted!", "unused"], ["rose"], 3),
        # Field dice attempt 0 stops on an explicit non-target boost without burning 7 extra reads.
        ("field dice", 1, ["The Bamboo Field is now boosted!", "unused"], None, 1),
        # Fallback text on read 1 does not break early; explicit boost on read 2 overrides it.
        ("field dice", 1, ["Bamboo Field", "The Rose Field is now boosted!", "unused"], ["rose"], 2),
        # Smooth dice keeps reading when read 1 only shows a non-target field so later reads can catch target.
        ("smooth dice", 1, ["The Bamboo Field is now boosted!", "The Rose Field is now boosted!", "unused"], ["rose"], 2),
        # Smooth dice stops immediately on read 1 when target is already explicitly boosted.
        ("smooth dice", 1, ["The Rose Field is now boosted!", "unused"], ["rose"], 1),
        # Attempt 2 does not break early on a stale non-target boost from attempt 1; waits for new roll.
        (
            "field dice",
            2,
            [
                "The Bamboo Field is now boosted!",  # attempt 1 read 1 -> non-target
                "The Bamboo Field is now boosted!",  # attempt 2 read 1 -> stale non-target, must keep reading
                "The Rose Field is now boosted!",    # attempt 2 read 2 -> target found, break immediately
                "unused",
            ],
            ["rose"],
            3,
        ),
        ("field dice", 1, [""] * 8, None, 8),
    ],
)
def test_afb_run_ocr_early_exit(monkeypatch, dice, attempts, reads, expected_result, expected_calls):
    now = [1000.0]
    clock = SimpleNamespace(
        time=lambda: now[0],
        monotonic=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )
    monkeypatch.setattr(afb, "time", clock)
    monkeypatch.setattr(afb, "is_stopped", lambda: False)

    read_calls = [0]
    read_iter = iter(reads)

    def fake_read(_window):
        read_calls[0] += 1
        return next(read_iter, "")

    monkeypatch.setattr(afb.ocr, "readBlueText", fake_read)

    host = _make_afb_host(now, dice=dice, attempts=attempts)
    result = host.AFB()

    assert result == expected_result
    assert read_calls[0] == expected_calls


@pytest.mark.parametrize("stop_when", ["during_sleep", "during_first_read"])
@pytest.mark.parametrize("gather_interrupt", [False, True])
def test_afb_run_ocr_stops_on_is_stopped(monkeypatch, stop_when, gather_interrupt):
    now = [1000.0]
    stopped = [False]
    read_calls = [0]

    def fake_sleep(seconds):
        now[0] += seconds
        if stop_when == "during_sleep" and seconds == 2:
            stopped[0] = True

    clock = SimpleNamespace(
        time=lambda: now[0],
        monotonic=lambda: now[0],
        sleep=fake_sleep,
    )
    monkeypatch.setattr(afb, "time", clock)
    monkeypatch.setattr(afb, "is_stopped", lambda: stopped[0])

    def fake_read(_window):
        read_calls[0] += 1
        if stop_when == "during_first_read":
            stopped[0] = True
        return ""

    monkeypatch.setattr(afb.ocr, "readBlueText", fake_read)

    host = _make_afb_host(now)
    host.reset = MagicMock()
    result = host.AFB(gatherInterrupt=gather_interrupt)

    assert result is (True if gather_interrupt else None)
    assert read_calls[0] == (0 if stop_when == "during_sleep" else 1)
    assert not host.timings


def test_fast_drift_comp_breaks_immediately_when_aligned_without_extra_locator(monkeypatch):
    module = pytest.importorskip("modules.submacros.fieldDriftCompensation", exc_type=ImportError)

    now = [0.0]
    sleeps = []
    clock = SimpleNamespace(
        monotonic=lambda: now[0],
        sleep=lambda seconds: (sleeps.append(seconds), now.__setitem__(0, now[0] + seconds)),
    )
    monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(module, "is_paused", lambda: False)
    monkeypatch.setattr(module, "is_stopped", lambda: False)
    monkeypatch.setattr(module, "wait_while_paused", lambda: False)

    fake_kb = MagicMock()
    monkeypatch.setattr(module, "keyboard", fake_kb)

    drift = module.fieldDriftCompensation.__new__(module.fieldDriftCompensation)
    drift.robloxWindow = SimpleNamespace(mw=1000, mh=800)

    # First locator call returns aligned coordinates; any subsequent call returns None
    # (as if standing on top of the sprinkler) and must NEVER be invoked.
    responses = iter([(500, 400), None, None, None])
    locator_calls = [0]

    def locator():
        locator_calls[0] += 1
        return next(responses, None)

    drift.fastFieldDriftCompensation((100, 100), locator)

    assert locator_calls[0] == 1
    assert len(sleeps) == 1
    assert fake_kb.keyUp.call_count == 2


def test_fast_drift_comp_recovery_keydown_passes_pause_false(monkeypatch):
    module = pytest.importorskip("modules.submacros.fieldDriftCompensation", exc_type=ImportError)

    now = [0.0]
    clock = SimpleNamespace(
        monotonic=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )
    monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(module, "is_paused", lambda: False)
    monkeypatch.setattr(module, "is_stopped", lambda: False)
    monkeypatch.setattr(module, "wait_while_paused", lambda: False)
    monkeypatch.setattr(module, "_pausePoint", lambda: 0.0)

    fake_kb = MagicMock()
    monkeypatch.setattr(module, "keyboard", fake_kb)

    drift = module.fieldDriftCompensation.__new__(module.fieldDriftCompensation)
    drift.robloxWindow = SimpleNamespace(mw=1000, mh=800)

    # Sequence: lost (None) -> recovered still off-center -> aligned.
    responses = iter([None, (200, 200), (500, 400)])
    drift.fastFieldDriftCompensation((100, 100), lambda: next(responses))

    # Initial keyDowns: ("a", False), ("w", False).
    # Recovery keyDowns must also pass False so pag.PAUSE is not incurred.
    assert fake_kb.keyDown.call_args_list == [
        (("a", False), {}),
        (("w", False), {}),
        (("a", False), {}),
        (("w", False), {}),
    ]


@pytest.mark.parametrize("input_is_image", [False, True], ids=["onnx", "coreml"])
def test_get_sprinkler_location_skips_fullres_bgra2bgr_and_matches_bgr(monkeypatch, input_is_image):
    module = pytest.importorskip("modules.submacros.fieldDriftCompensation", exc_type=ImportError)
    from modules.misc import ort_backend

    rng = np.random.default_rng(42)
    bgra = rng.integers(0, 256, size=(900, 1200, 4), dtype=np.uint8)
    bgra[:, :, 3] = 255
    bgr = bgra[:, :, :3].copy()

    cvt_calls = []
    real_cvtColor = cv2.cvtColor

    def spy_cvtColor(src, code, *args, **kwargs):
        cvt_calls.append((src.shape, code))
        return real_cvtColor(src, code, *args, **kwargs)

    monkeypatch.setattr(module.cv2, "cvtColor", spy_cvtColor)
    monkeypatch.setattr(ort_backend, "wait_turn", lambda _session: None)
    monkeypatch.setattr(module, "mssScreenshotNP", lambda *_args: bgra)

    captured_tensors = []

    class FakeSession:
        def setInput(self, tensor):
            captured_tensors.append(tensor)

        def forward(self):
            return None

        def predict(self, feed):
            captured_tensors.append(feed["image"])
            return {"var_1445": None}

    drift = module.fieldDriftCompensation.__new__(module.fieldDriftCompensation)
    drift.__dict__.update(
        robloxWindow=SimpleNamespace(mx=0, my=0, mw=1200, mh=1000, isRetina=False),
        _sprinkler_model_failed=False,
        _sprinkler_target_read=True,
        _sprinkler_target_label="Supreme",
        _sprinkler_input_size=736,
        _sprinkler_label_map={0: "Sprinkler", 1: "Supreme"},
        _sprinkler_confidence_threshold=0.6,
        _sprinkler_model_kind="coreml" if input_is_image else "opencv_onnx",
        _sprinkler_input_name="image",
        _sprinkler_output_name="var_1445",
        _sprinkler_input_is_image=input_is_image,
        _sprinkler_session=FakeSession(),
    )
    drift._postprocess_sprinkler_output = lambda _out: [((100.0, 200.0, 300.0, 400.0), 1, 0.95)]

    bgra_loc = drift.getSprinklerLocation()

    # No full-resolution BGRA2BGR conversion happened before getSprinklerInImage().
    assert not any(code == cv2.COLOR_BGRA2BGR for _, code in cvt_calls)
    assert not any(shape[:2] == (900, 1200) for shape, _ in cvt_calls)

    # Compare directly against a 3-channel BGR capture: coordinates must match identically,
    # and the preprocessed model tensor must have identical shape, dtype, and channel values
    # (within OpenCV's 3ch vs 4ch SIMD/vImage resize rounding).
    monkeypatch.setattr(module, "mssScreenshotNP", lambda *_args: bgr)
    bgr_loc = drift.getSprinklerLocation()

    expected_loc = (200.0 * (1200.0 / 736.0), 300.0 * (900.0 / 736.0) + 100.0)
    assert bgra_loc == expected_loc
    assert bgra_loc == bgr_loc
    assert len(captured_tensors) == 2
    assert captured_tensors[0].shape == captured_tensors[1].shape
    assert captured_tensors[0].dtype == captured_tensors[1].dtype
    scale = 1.0 if input_is_image else 1.0 / 255.0
    diff = np.abs(captured_tensors[0].astype(np.float32) - captured_tensors[1].astype(np.float32))
    assert float(diff.mean()) < 1.0 * scale
    assert float(diff.max()) <= 5.0 * scale


def test_get_sprinkler_handles_none_screenshot_without_disabling_model(monkeypatch):
    module = pytest.importorskip("modules.submacros.fieldDriftCompensation", exc_type=ImportError)
    from modules.misc import ort_backend

    monkeypatch.setattr(ort_backend, "wait_turn", lambda _session: None)
    monkeypatch.setattr(module, "mssScreenshotNP", lambda *_args: None)

    drift = module.fieldDriftCompensation.__new__(module.fieldDriftCompensation)
    drift.__dict__.update(
        robloxWindow=SimpleNamespace(mx=0, my=0, mw=1200, mh=1000, isRetina=False),
        _sprinkler_model_failed=False,
        _sprinkler_session=object(),
        _sprinkler_warning_shown=False,
    )

    assert drift.getSprinklerInImage(None) is None
    assert drift.getSprinklerLocation() is None
    assert drift._sprinkler_model_failed is False
