"""The report must not wait or draw more than it needs to."""
import types

import numpy as np
import pytest
from PIL import Image

from modules.reports import buffs, hourly, item_monitor

STACKED = ["top", True, True]


@pytest.fixture
def detector(monkeypatch):
    """A detector whose buff counts come from `counts[buff][screenshot number]`, with every wait and screenshot logged."""
    made = buffs.BuffDetector(types.SimpleNamespace(isRetina=False, multi=1, display_type="retina"))
    made.log, made.counts, made.taken = [], {}, 0

    def screenshot():
        made.log.append("shot")
        made.taken += 1
        return np.full((45, 400, 4), made.taken - 1, np.uint8)

    monkeypatch.setattr(made, "screenshotBuffArea", screenshot)
    monkeypatch.setattr(buffs, "time", types.SimpleNamespace(sleep=lambda seconds: made.log.append(seconds)))
    monkeypatch.setattr(buffs, "adjustImage", lambda *args: np.zeros((23, 34, 3), np.uint8))
    monkeypatch.setattr(buffs, "locateTransparentImage", lambda *args, **kwargs: (0.9, (38, 6)))
    monkeypatch.setattr(made, "getBuffQuantityFromImgOcrRobust",
                        lambda img, transform, buff=None: made.counts[buff][int(img[0, 0, 0])])
    return made


def test_buffs_reading_one_share_the_retry_wait(detector):
    detector.counts = {name: ["1", "1", "1"] for name in ("focus", "haste", "melody", "bloat", "wealth_clock")}
    assert detector.getBuffsWithImage({name: STACKED for name in detector.counts}) == ["1"] * 5
    assert detector.log == ["shot", 1, "shot", 1, "shot"]


def test_every_buff_still_gets_its_own_retries(detector):
    detector.counts = {"focus": ["1", "4", "9"], "haste": ["1", "1", "7"], "melody": ["5", "8", "8"], "bloat": ["1", "3", "8"]}
    assert detector.getBuffsWithImage({name: STACKED for name in detector.counts}) == ["4", "7", "5", "3"]
    assert detector.log == ["shot", 1, "shot", 1, "shot"]


def test_a_buff_whose_count_cannot_be_cropped_is_looked_at_again(detector, monkeypatch):
    detector.counts = {"focus": ["9", "9", "6"]}
    monkeypatch.setattr(detector, "_tileCropRight", lambda screen, cropX, *args: cropX + (38 if screen[0, 0, 0] == 2 else 0))
    assert detector.getBuffsWithImage({"focus": STACKED}) == ["6"]
    assert detector.log == ["shot", 1, "shot", 1, "shot"]


def test_no_wait_when_no_buff_reads_one(detector):
    detector.counts = {"focus": ["3"], "haste": ["10"]}
    assert detector.getBuffsWithImage({name: STACKED for name in detector.counts}) == ["3", "10"]
    assert detector.log == ["shot"]


def test_a_given_screenshot_is_never_retried(detector):
    detector.counts = {"focus": ["1"], "haste": ["1"]}
    assert detector.getBuffsWithImage({name: STACKED for name in detector.counts}, screen=np.zeros((45, 400, 4), np.uint8)) == ["1", "1"]
    assert detector.log == []


def test_report_is_saved_as_drawn(tmp_path):
    canvas = Image.fromarray(np.random.default_rng(2).integers(0, 255, (50, 70, 4), np.uint8))
    hourly.saveReportCanvas(canvas, tmp_path / "report.png")
    with Image.open(tmp_path / "report.png") as saved:
        assert saved.mode == "RGB" and saved.tobytes() == canvas.convert("RGB").tobytes()


def test_item_report_is_saved_as_drawn(tmp_path, monkeypatch):
    drawn = Image.new("RGBA", (70, 50), (10, 20, 30, 255))
    monkeypatch.setattr(item_monitor.ItemReportDrawer, "draw", lambda *args, **kwargs: drawn)
    path, _ = item_monitor.generate_item_report({"collected_items": {"Honey": 5}}, output_path=str(tmp_path / "items.png"))
    with Image.open(path) as saved:
        assert saved.mode == "RGB" and saved.tobytes() == drawn.convert("RGB").tobytes()
