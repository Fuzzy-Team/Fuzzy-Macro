from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
import types

import cv2
import numpy as np
from PIL import Image
import pytest

from modules.screen import onnx_ocr


class Options:
    enable_cpu_mem_arena = True


class ConfigurableOptions(Options):
    def __init__(self):
        self.entries = {}

    def add_session_config_entry(self, key, value):
        self.entries[key] = value


@pytest.mark.parametrize("optionsType", [ConfigurableOptions, Options])
def test_text_sessions_release_memory_and_do_not_spin(monkeypatch, optionsType):
    created, used = [], []

    class Session:
        def __init__(self, path, options, providers):
            created.append(options)
            self.model = Path(path).name

        def get_inputs(self):
            return [types.SimpleNamespace(name="x")]

    fake = types.SimpleNamespace(SessionOptions=optionsType, InferenceSession=Session)
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    monkeypatch.setattr(onnx_ocr.modelManager, "ensure_missing_models", lambda names: {"failures": {}})
    monkeypatch.setattr(onnx_ocr, "_sessions", None)
    monkeypatch.setattr(onnx_ocr, "_inputNames", None)

    def run(session, tensor, name):
        used.append(session.model)
        return np.zeros((1, 16, 16, 2) if len(used) == 1 else (1, 1, len(onnx_ocr.CHARACTERS) + 1), dtype=np.float32)

    monkeypatch.setattr(onnx_ocr, "_run", run)
    onnx_ocr._detect(np.zeros((32, 32, 3), dtype=np.uint8))
    onnx_ocr._recognize(np.zeros((64, 64), dtype=np.uint8), 64)

    assert used == ["text_detection.onnx", "text_recognition.onnx"]
    assert len(created) == 2
    for options in created:
        assert options.enable_cpu_mem_arena is False
        if optionsType is ConfigurableOptions:
            assert options.entries == {"session.intra_op.allow_spinning": "0"}


@pytest.mark.parametrize("macVersion, usesOnnx", [("10.15.8", True), ("10.16", False), ("13.7", False), ("", True)])
def test_a_leftover_ocrmac_only_counts_where_apple_vision_is_used(monkeypatch, macVersion, usesOnnx):
    """On macOS 10.15 it hid the ONNX reader, and the macro crashed importing easyocr."""
    monkeypatch.setattr("importlib.util.find_spec", lambda name: name in ("ocrmac", "onnxruntime") or None)
    monkeypatch.setattr(onnx_ocr.modelManager.platform, "mac_ver", lambda: (macVersion, ("", "", ""), ""))
    assert onnx_ocr.modelManager.onnx_text_reading() is usesOnnx


@pytest.fixture
def offlineScreen(monkeypatch):
    from modules import controls, screen, submacros

    def unexpected(*args):
        pytest.fail("unexpected native call or retry")

    def stub(package, name, module):
        monkeypatch.setitem(sys.modules, f"{package.__name__}.{name}", module)
        monkeypatch.setattr(package, name, module, raising=False)

    def load(path):
        source = Path(onnx_ocr.__file__).resolve().parents[1] / path
        spec = spec_from_file_location(source.stem + "_fixture", source)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    monkeypatch.chdir(Path(onnx_ocr.__file__).resolve().parents[2])
    stub(submacros, "backpack", types.SimpleNamespace(bpc=unexpected))
    stub(controls, "mouse", types.SimpleNamespace())
    stub(screen, "imageSearch", types.SimpleNamespace(
        captureRegionBGR=unexpected, locateImageInScreen=unexpected,
        locateImageOnScreen=unexpected, locateTransparentImage=unexpected, locateTransparentImageOnScreen=unexpected))
    stub(screen, "screenshot", types.SimpleNamespace(
        mw=1920, mh=1080, mssScreenshot=unexpected, mssScreenshotNP=unexpected))
    ocr = load("screen/ocr.py")
    stub(screen, "ocr", ocr)
    ocr._engineLoaded, ocr.ocrLib, ocr._ocrDispatch = True, "onnx", ocr.ocrOnnx
    mixin = load("macro/screen.py")
    mixin.time = types.SimpleNamespace(sleep=unexpected)
    return ocr, mixin


@pytest.mark.parametrize("reader", ["getTextBesideE", "_readYesBox"])
def test_rgb_producers_feed_the_same_onnx_recognizer_tensor_as_rgba(monkeypatch, offlineScreen, reader):
    ocr, screen = offlineScreen
    with Image.open(Path(__file__).with_name("message-locked-feast.png")) as fixture:
        rgba = fixture.convert("RGBA")
    rgb = rgba.convert("RGB")
    bgra = cv2.cvtColor(np.asarray(rgba), cv2.COLOR_RGBA2BGRA)
    monkeypatch.setattr(screen, "mssScreenshot", lambda *rect: rgb)
    monkeypatch.setattr(screen, "mssScreenshotNP", lambda *rect: bgra)
    detectors, tensors = [], []

    def detect(color):
        detectors.append(color.copy())
        return [np.array([0, 0, 119, 0, 119, 49, 0, 49])]

    def recognize(_session, tensor, _name):
        tensors.append(tensor.copy())
        logits = np.full((1, 1, len(onnx_ocr.CHARACTERS) + 1), -10.0, dtype=np.float32)
        logits[0, 0, 1] = 10  # return one non-blank character without loading a model
        return logits

    monkeypatch.setattr(onnx_ocr, "_detect", detect)
    monkeypatch.setattr(onnx_ocr, "_run", recognize)
    monkeypatch.setattr(onnx_ocr, "_sessions", (object(), object()))
    monkeypatch.setattr(onnx_ocr, "_inputNames", ("detector", "recognizer"))
    macro = screen.ScreenMixin()
    macro.robloxWindow = types.SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, yOffset=0)

    assert getattr(macro, reader)() == "0"
    assert ocr.ocrRead(rgba)[0][1][0] == "0"
    rgbDetector, rgbaDetector = detectors
    np.testing.assert_array_equal(rgbDetector, np.asarray(rgb))
    np.testing.assert_array_equal(rgbaDetector, bgra[:, :, :3])
    rgbTensor, rgbaTensor = tensors
    assert rgbTensor.shape == (1, 1, 64, 192)
    np.testing.assert_array_equal(rgbTensor, rgbaTensor)


def test_an_explicit_bgr_pillow_crop_keeps_its_legacy_onnx_pixels(monkeypatch, offlineScreen):
    ocr, _ = offlineScreen
    bgr = np.array([[[255, 0, 0], [0, 0, 255]]], dtype=np.uint8)
    seen = []

    def readText(img):
        seen.append(onnx_ocr._toColorAndGrey(img))
        return []

    monkeypatch.setattr(onnx_ocr, "readText", readText)
    assert ocr.ocrRead(Image.fromarray(bgr), bgr=True) == []
    (detector, grey), = seen
    np.testing.assert_array_equal(detector, bgr)
    np.testing.assert_array_equal(grey, [[29, 76]])


@pytest.mark.parametrize("backend", ["ocrmac", "easyocr"])
def test_explicit_bgr_keeps_the_original_pillow_object_for_other_backends(offlineScreen, backend):
    ocr, _ = offlineScreen
    ocr.ocrLib = backend
    seen = []
    ocr._ocrDispatch = lambda image: seen.append(image) or []
    crop = Image.new("RGB", (2, 2), (64, 128, 192))
    assert ocr.ocrRead(crop, bgr=True) == []
    assert seen[0] is crop


def test_legacy_array_and_greyscale_keep_their_onnx_pixels():
    bgr = np.array([[[255, 0, 0], [0, 0, 255]]], dtype=np.uint8)
    detector, grey = onnx_ocr._toColorAndGrey(bgr)
    np.testing.assert_array_equal(detector, bgr)
    np.testing.assert_array_equal(grey, [[29, 76]])
    rgba = np.array([[[255, 0, 0, 0], [0, 0, 255, 128]]], dtype=np.uint8)
    detector, grey = onnx_ocr._toColorAndGrey(rgba)
    np.testing.assert_array_equal(detector, [[[0, 0, 255], [255, 0, 0]]])
    np.testing.assert_array_equal(grey, [[76, 29]])
    pixels = np.array([[0, 31], [128, 255]], dtype=np.uint8)
    for image in (Image.fromarray(pixels), pixels, pixels[:, :, None]):
        detector, grey = onnx_ocr._toColorAndGrey(image)
        np.testing.assert_array_equal(detector, np.repeat(pixels[:, :, None], 3, axis=2))
        np.testing.assert_array_equal(grey, pixels)


def test_descender_tilted_word_stays_in_horizontal_line():
    # Words with descenders ("Clay", "Jelly", "Honey") tilt their detector box slightly (~0.22 slope).
    red = np.array([10, 20, 50, 20, 50, 44, 10, 44], dtype=np.int32)
    clay = np.array([56, 20, 100, 30, 100, 54, 56, 44], dtype=np.int32)
    planter = np.array([106, 20, 180, 20, 180, 44, 106, 44], dtype=np.int32)

    merged, free = onnx_ocr._groupLines([red, clay, planter])

    assert free == []
    assert len(merged) == 1
    assert merged[0][0] <= 10 and merged[0][1] >= 180
