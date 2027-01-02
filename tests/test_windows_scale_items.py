from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from modules.reports import item_monitor
from modules.screen import ocr, screenshot, windows_scale


def windows_monitor(monkeypatch, scale, grab):
    win = SimpleNamespace(platform="win32")
    monkeypatch.setattr(item_monitor, "sys", win)
    monkeypatch.setattr(windows_scale, "sys", win)
    monkeypatch.setattr(windows_scale, "_view", (scale, 100, 50))
    monkeypatch.setattr(screenshot.screen_stream, "grab", grab)
    monkeypatch.setattr(screenshot, "heartbeat", lambda: None)
    window = SimpleNamespace(mx=100, my=50, mw=960, mh=540, isRetina=False, multi=1)
    return item_monitor.ItemMonitor(window)


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 1.75, 2, 2.25])
@pytest.mark.parametrize("stickers", [False, True])
def test_bottom_right_capture_and_ocr_size(monkeypatch, scale, stickers):
    grabbed = []

    def grab(x, y, w, h):
        grabbed.append((x, y, w, h))
        return np.full((h, w, 4), (30, 60, 90, 0), np.uint8)

    monitor = windows_monitor(monkeypatch, scale, grab)
    image = monitor._create_haystack(stickers)
    width = 550 if stickers else 349
    height = 199 if stickers or scale > 1 else 49
    assert grabbed == [windows_scale.toScreenArea(1060 - width, 590 - height, width, height)]
    pixels = 2 if scale > 1 else 1
    assert image.size == (width * pixels, height * pixels)
    assert image.getpixel((0, 0))[:3] == (90, 60, 30)
    assert monitor._ocr_frame(image).size == (width * 2, height * 2)


def grab_banner(x, y, w, h):
    frame = np.zeros((h, w, 4), np.uint8)
    frame[:, :, 3] = 255
    frame[30:70, 10:-10, :3] = item_monitor.BANNER_RGB[::-1]
    frame[40:60, 30:60, :3] = 255
    return frame


@pytest.mark.parametrize("waiting", [False, True])
@pytest.mark.parametrize("scale, after, field", [(1.5, 1, None), (1.5, 1, "clover"), (1, 1.5, "clover")])
def test_ocr_counts_by_capture_scale(monkeypatch, waiting, scale, after, field):
    monitor = windows_monitor(monkeypatch, scale, grab_banner)
    text = "+5 Treats (from Sprout)"
    if field:
        text += " +1 Simple Sun Sticker (from Clover Field)"
    release = Event()
    results = iter(["", text] if waiting else [text])

    def read(image):
        release.wait(5)
        return [(None, (next(results), 1))]

    monkeypatch.setattr(ocr, "ocrRead", read)
    if waiting:
        # Only a gap lets a count-only capture queue behind a busy reader.
        monitor.detect_once((False, "pine"))
        with monkeypatch.context() as blank:
            blank.setattr(screenshot.screen_stream, "grab", lambda x, y, w, h: np.zeros((h, w, 4), np.uint8))
            for _ in range(2):
                monitor.detect_once((False, "pine"))
        assert monitor._ocr_job["ended"]
    monitor.detect_once((True, field))
    monkeypatch.setattr(windows_scale, "_view", (after, 100, 50))
    release.set()
    if waiting:
        monitor._ocr_job["thread"].join(5)
        monitor.get_snapshot()
    assert monitor._ocr_job is not None
    monitor._ocr_job["thread"].join(5)
    expected = {"Treat": 5} if scale > 1 else {}
    if field:
        expected["Simple Sun Sticker"] = 1
    assert monitor.get_snapshot()["collected_items"] == expected
    assert monitor.take_stickers() == ([("Simple Sun Sticker", 1, field)] if field else [])


@pytest.mark.parametrize("count, field", [(True, None), (True, "clover"), (False, "clover")])
def test_scaled_windows_reads_items_and_announces_stickers_once(monkeypatch, count, field):
    monitor = windows_monitor(monkeypatch, 1.25, grab_banner)
    text = "+5 Treats (from Sprout)"
    if field:
        text += " +1 Simple Sun Sticker (from Clover Field)"
    monkeypatch.setattr(ocr, "ocrRead", lambda image: [(None, (text, 1))])
    for _ in range(3):
        monitor.detect_once((count, field))
        if monitor._ocr_job:
            monitor._ocr_job["thread"].join(5)
    expected = {"Treat": 5}
    if field:
        expected["Simple Sun Sticker"] = 1
    assert monitor.get_snapshot()["collected_items"] == (expected if count else {})
    assert monitor.take_stickers() == ([("Simple Sun Sticker", 1, field)] if field else [])
