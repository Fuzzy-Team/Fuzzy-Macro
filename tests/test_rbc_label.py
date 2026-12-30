import importlib.util
from pathlib import Path

import numpy as np

spec = importlib.util.spec_from_file_location("rbc_label", Path(__file__).parents[1] / "tools" / "rbc_label.py")
label = importlib.util.module_from_spec(spec)
spec.loader.exec_module(label)


def test_boxes_come_back_in_picture_fractions_without_duplicates():
    image = np.zeros((500, 1000, 3), np.uint8)
    _, scale, left, top = label.letterbox(image, 640)
    # Two boxes on the same spot and one too unsure, as centre x, centre y, width, height, score
    output = np.array([[320, 320, 64, 32, 0.9], [321, 320, 64, 32, 0.8], [100, 200, 10, 10, 0.1]], np.float32).T
    boxes = label.decode(output, {0: "Cogmower"}, scale, left, top, 1000, 500, 0.25)
    assert len(boxes) == 1 and boxes[0][0] == "cogmower"
    np.testing.assert_allclose(boxes[0][1:], (0.5, 0.5, 0.1, 0.1), atol=1e-6)


def test_only_checked_pictures_are_used(tmp_path):
    folder, out = tmp_path / "pictures", tmp_path / "set"
    (folder / "labels").mkdir(parents=True)
    for name in ("a", "b"):
        (folder / f"{name}.jpg").write_bytes(b"x")
    (folder / "labels" / "a.txt").write_text("")
    label.build([folder], out)
    assert len(list((out / "images").rglob("*.jpg"))) == 1
    assert "0: cogmower" in (out / "data.yaml").read_text()
