import types

import numpy as np
import pytest
from PIL import Image

from modules.reports import buffs


@pytest.fixture
def reader(monkeypatch):
    detector = buffs.BuffDetector(types.SimpleNamespace(isRetina=False, multi=1, display_type="built-in"))
    detector.reads = []
    detector.answers = {}

    def ocrRead(img):
        value = np.asarray(img)[0, 0]
        detector.reads.append(int(value))
        text = detector.answers.get(int(value), f"x{value}")
        return [[None, (text, 1.0)]] if text else []

    monkeypatch.setattr(buffs, "ocrRead", ocrRead)
    monkeypatch.setattr(buffs.ocr, "ocrLib", "onnx")
    return detector


def mask(value):
    return Image.fromarray(np.full((10, 20), value, np.uint8))


def test_the_same_mask_is_read_once(reader):
    assert [reader._readText(mask(value)) for value in (9, 9, 10, 9)] == ["x9", "x9", "x10", "x9"]
    assert reader.reads == [9, 10]


def test_masks_with_the_same_pixels_in_another_shape_are_read_apart(reader):
    reader._readText(mask(9))
    reader._readText(mask(9).resize((10, 20)))
    assert len(reader.reads) == 2


@pytest.mark.parametrize("library, reads", [("onnx", 1), ("ocrmac", 2)])
def test_a_blank_read_from_apple_vision_is_tried_again(reader, monkeypatch, library, reads):
    monkeypatch.setattr(buffs.ocr, "ocrLib", library)
    reader.answers[9] = ""
    assert reader._readText(mask(9)) == ""
    reader.answers[9] = "x9"
    assert reader._readText(mask(9)) == ("" if library == "onnx" else "x9")
    assert len(reader.reads) == reads


def test_a_failed_read_is_not_remembered(reader, monkeypatch):
    works = buffs.ocrRead
    monkeypatch.setattr(buffs, "ocrRead", lambda img: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        reader._readText(mask(9))
    monkeypatch.setattr(buffs, "ocrRead", works)
    assert reader._readText(mask(9)) == "x9"


def test_old_reads_are_forgotten(reader):
    reader._readTextsMax = 2
    for value in (1, 2, 1, 3, 1, 2):
        reader._readText(mask(value))
    assert reader.reads == [1, 2, 3, 2]
