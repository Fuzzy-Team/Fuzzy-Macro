"""On Retina Macs one item pop-up can be read by the templates and by OCR. It must count once."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from modules.reports import item_monitor
from modules.screen import ocr

KEY, SOURCE = "Treat", "pinetreeforest"


@pytest.fixture
def monitor(monkeypatch):
    result = item_monitor.ItemMonitor(SimpleNamespace(isRetina=True, multi=2))
    result.now = 1_000_000.0
    monkeypatch.setattr(item_monitor.time, "time", lambda: result.now)
    return result


def _template(monitor, n):
    monitor._record_detection(KEY, n)


def _ocr(monitor, n, source=SOURCE):
    monitor._record_ocr_rows([(KEY, source, n)], now=monitor.now * 1000)


@pytest.mark.parametrize("gap, reads", [
    (1, [_template, _ocr, _template]), (1, [_ocr, _template, _ocr]), (1, [_template, _ocr, _ocr]),
    (3, [_template, _ocr]), (3, [_ocr, _template]),
])
def test_one_pop_up_counts_once(monitor, gap, reads):
    for read in reads:
        read(monitor, 5)
        monitor.now += gap
    assert monitor.collected_items == {KEY: 5}


@pytest.mark.parametrize("first, second", [(_template, _ocr), (_ocr, _template)])
def test_a_growing_pop_up_adds_only_the_growth(monitor, first, second):
    for read, n in ((first, 5), (second, 8), (first, 12), (second, 12)):
        read(monitor, n)
        monitor.now += 1
    assert monitor.collected_items == {KEY: 12}


@pytest.mark.parametrize("first, second", [(_template, _ocr), (_ocr, _template)])
def test_a_later_pop_up_counts_again(monitor, first, second):
    first(monitor, 5)
    monitor.now += 7
    second(monitor, 5)
    assert monitor.collected_items == {KEY: 10}


def test_a_slow_ocr_read_of_an_older_frame_is_not_added(monitor):
    captured = monitor.now * 1000
    monitor.now += 1
    _template(monitor, 5)
    monitor._record_ocr_rows([(KEY, SOURCE, 3)], now=captured)
    assert monitor.collected_items == {KEY: 5}


def test_another_source_beside_a_counted_pop_up_counts_in_full(monitor):
    _template(monitor, 5)
    monitor.now += 1
    monitor._record_ocr_rows([(KEY, SOURCE, 5), (KEY, "cloverfield", 20)], now=monitor.now * 1000)
    assert monitor.collected_items == {KEY: 25}


def test_every_item_has_an_icon(monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parents[1] / "src")
    missing = {key for key in item_monitor.ITEM_META if item_monitor.icon_path(key) is None}
    assert missing == set()


@pytest.mark.parametrize("platform, counted", [("darwin", {KEY: 5}), ("win32", {})])
def test_a_1x_screen_reads_items_as_text_only_on_a_mac(monkeypatch, platform, counted):
    """The templates don't match the text a Mac draws, so a virtual display counted nothing."""
    screen = Image.new("RGBA", (1920, 1080), (90, 120, 90, 255))
    draw = ImageDraw.Draw(screen)
    draw.rectangle((1571, 1033, 1904, 1053), fill=item_monitor.BANNER_RGB)
    draw.text((1620, 1037), "+5 Treats (from Pine Tree Forest)", fill="white")
    monkeypatch.setattr(item_monitor, "sys", SimpleNamespace(platform=platform), raising=False)
    monkeypatch.setattr(item_monitor, "mssScreenshotPillowRGBA",
                        lambda left, top, w, h: screen.crop((left, top, left + w, top + h)))
    monkeypatch.setattr(ocr, "ocrRead", lambda image: [(None, ("+5 Treats (from Pine Tree Forest)", 1))])
    monitor = item_monitor.ItemMonitor(SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, isRetina=False, multi=1))
    for _ in range(3):  # the same pop-up stays on screen
        monitor.detect_once()
        if monitor._ocr_job is not None:
            monitor._ocr_job["thread"].join(5)
    assert monitor.get_snapshot()["collected_items"] == counted


@pytest.mark.parametrize("text, counted", [
    ("+8,100 Honey (from Green Bloom Petal) +1 Snowflake", {"Snowflake": 1}),
    ("+3 Snowflakes +2,365 Honey (from Token Link)", {"Snowflake": 3}),
    ("+1 Snowflake +1 Blueberry (from Leaves)", {"Snowflake": 1, "Blueberry": 1}),
    ("+2 Snowflakes (from Snowbear)", {"Snowflake": 2}),
    ("+2 Snowflakes (fro", {}),
    ("+1 Blueberry", {}),
])
def test_snowflake_pop_ups_have_no_source(monkeypatch, text, counted):
    monkeypatch.setattr(ocr, "ocrRead", lambda image: [(None, (text, 1))])
    monitor = item_monitor.ItemMonitor(SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, isRetina=True, multi=2))
    banner = Image.new("RGB", (400, 40), item_monitor.BANNER_RGB)
    monitor._ocr_fallback(banner, banner)
    monitor._ocr_job["thread"].join(5)
    monitor._poll_ocr_job()
    assert monitor.get_snapshot()["collected_items"] == counted


@pytest.mark.parametrize("digits, amount", [("1", 1), ("25", 25)])
def test_windows_counts_a_snowflake_pop_up(monkeypatch, digits, amount):
    """Windows matches pictures of the item names, and had none for snowflakes."""
    monkeypatch.chdir(Path(item_monitor.__file__).parents[2])
    monkeypatch.setattr(item_monitor, "sys", SimpleNamespace(platform="win32"))
    screen = Image.new("RGBA", (item_monitor.HAYSTACK_W, item_monitor.HAYSTACK_H), (60, 140, 60, 255))
    screen.paste((*item_monitor.BANNER_RGB, 255), (0, 3, 330, 24))
    x = 100
    for name, top in [("plus", 11)] + [(f"digit_{d}", 7) for d in digits] + [("item_snowflake", 7)]:
        part = Image.open(f"images/itemmonitor/{name}.png").convert("RGBA")
        screen.alpha_composite(part, (x, top))
        x += part.width + 5
    monitor = item_monitor.ItemMonitor(SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, isRetina=False, multi=1))
    monitor._create_haystack = lambda stickers=False: screen
    monitor.detect_once()
    assert monitor.get_snapshot()["collected_items"] == {"Snowflake": amount}
