"""A sticker picked up while gathering sends one ping. Driven through the report loop with a made-up screen and text reads."""
import sys
import threading
from types import SimpleNamespace

import pytest
from PIL import Image

import modules.screen
from modules.logging import log
from modules.reports import item_monitor
from test_report_reliability import HourlyLoop

STICKER = "Tornado Sticker"


class Macro:
    def __init__(self, monkeypatch, folder, retina=True):
        self.loop = loop = HourlyLoop(monkeypatch, folder, "2026-01-01T10:05:00")
        monkeypatch.setattr(item_monitor.time, "time", lambda: loop.now)
        texts, self.release, self.sent, self.pop_up = {}, threading.Event(), [], None
        self.release.set()
        self.reads = 0

        def read(image):
            assert self.release.wait(5)
            self.reads += 1
            return [(None, (texts[image.getpixel((0, 0))[0]], 1))]

        ocr = SimpleNamespace(ocrRead=read)
        monkeypatch.setitem(sys.modules, "modules.screen.ocr", ocr)
        monkeypatch.setattr(modules.screen, "ocr", ocr, raising=False)

        host = self.host = loop.host
        host.setdat = {"item_monitor": False, "ping_sticker_pickup": True}
        host.isGathering, host.location = True, "pine tree"
        host.logger.webhook = lambda title, desc, color, ss=None, **kw: self.sent.append((desc, ss, kw["ping_category"]))
        monitor = host.itemMonitor = item_monitor.ItemMonitor(SimpleNamespace(isRetina=retina, multi=2 if retina else 1))
        monitor.item_templates = {"unused": None}
        monitor._load_templates = lambda: None
        monitor._isolate_haystack = lambda haystack: None

        def banner(haystack):
            if not self.pop_up:
                return None
            texts[len(texts)] = f"+1 {self.pop_up} (from Pine Tree Forest)"
            return Image.new("RGB", (100, 20), (len(texts) - 1, 0, 0))

        monitor._create_haystack = lambda: Image.new("RGBA", (698, 98))
        monitor._isolate_ocr_banner = banner
        loop.begin()

    def step(self, pop_up=None):
        """One second of the loop. A read started here is picked up by the next step."""
        self.pop_up = pop_up
        self.loop.now += 1
        self.host.prevSec = int(self.loop.now) % 60  # skips the buff sample, which needs a game window
        self.host.hourlyReportBackgroundOnce()
        job = self.host.itemMonitor._ocr_job
        if job and self.release.is_set():
            job["thread"].join(5)

    def finish_read(self):
        self.release.set()
        job = self.host.itemMonitor._ocr_job  # a capture that was not read has none
        if job:
            job["thread"].join(5)
        self.step()

    @property
    def counted(self):
        return (self.host.hourlyReport.itemMonitorSnapshot or {}).get("collected_items", {})


@pytest.fixture(params=[True, False], ids=["retina", "non-retina"])
def macro(monkeypatch, tmp_path, request):
    return Macro(monkeypatch, tmp_path, request.param)


def test_one_ping_while_the_pop_up_stays_on_screen(macro):
    for _ in range(20):
        macro.step(STICKER)
    assert macro.sent == [("Tornado Sticker while gathering in Pine Tree", "screen", "ping_sticker_pickup")]


def test_a_later_pick_up_pings_again(macro):
    macro.step(STICKER)
    for _ in range(20):
        macro.step()
    macro.step(STICKER)
    macro.step()
    assert len(macro.sent) == 2


@pytest.mark.parametrize("name", ["Treat", "Ticket", "Smiley Sticker", "Gingerbread Bear"])
def test_ordinary_items_send_nothing(macro, name):
    macro.step(name)
    macro.step()
    assert macro.sent == []


@pytest.mark.parametrize("name", ["Basic Red Hive Skin", "Stick Cub", "Offline Voucher"])
def test_other_sticker_book_items_ping(macro, name):
    macro.step(name)
    macro.step()
    assert len(macro.sent) == 1


def test_nothing_when_switched_off(macro):
    macro.host.setdat["ping_sticker_pickup"] = False
    macro.step(STICKER)
    macro.step()
    assert macro.sent == []


@pytest.mark.parametrize("before", [
    lambda host: host.setdat.update(ping_sticker_pickup=False),
    lambda host: setattr(host, "isGathering", False),
])
def test_a_slow_read_does_not_ping_for_a_capture_that_should_not(macro, before):
    before(macro.host)
    macro.host.setdat["item_monitor"] = True
    macro.release.clear()
    macro.step(STICKER)
    macro.host.setdat["ping_sticker_pickup"] = True
    macro.host.isGathering = True
    macro.finish_read()
    assert macro.sent == []


@pytest.mark.parametrize("gathering", [True, False])
def test_a_slow_read_names_the_field_of_the_capture(macro, gathering):
    macro.release.clear()
    macro.step(STICKER)
    macro.host.location, macro.host.isGathering = "clover", gathering
    for _ in range(8):
        macro.step()
    macro.finish_read()
    assert [desc for desc, *_ in macro.sent] == ["Tornado Sticker while gathering in Pine Tree"]


def test_loot_seen_with_item_monitor_off_is_never_counted(macro):
    macro.step("Treat")
    macro.step(STICKER)
    macro.step()
    assert macro.host.hourlyReport.itemMonitorSnapshot is None
    macro.host.setdat["item_monitor"] = True
    macro.step()
    snapshot = macro.host.hourlyReport.itemMonitorSnapshot
    assert macro.counted == {} and snapshot["session_collected_items"] == {}
    assert not snapshot["item_timeline"] and not snapshot["session_item_timeline"]
    assert snapshot["total_items_detected"] == 0 and snapshot["query_total"] == 1


@pytest.mark.parametrize("was_on, counted", [(False, {}), (True, {"Treat": 1})])
def test_a_slow_read_is_counted_by_the_item_monitor_setting_at_capture(monkeypatch, tmp_path, was_on, counted):
    macro = Macro(monkeypatch, tmp_path)
    macro.host.setdat["item_monitor"] = was_on
    macro.release.clear()
    macro.step("Treat")
    macro.host.setdat["item_monitor"] = True
    macro.finish_read()
    assert macro.counted == counted


@pytest.mark.parametrize("off", [
    lambda host: host.setdat.update(ping_sticker_pickup=False),
    lambda host: setattr(host, "isGathering", False),
])
def test_non_retina_reads_no_text_unless_a_sticker_could_ping(monkeypatch, tmp_path, off):
    macro = Macro(monkeypatch, tmp_path, retina=False)
    macro.host.setdat["item_monitor"] = True
    off(macro.host)
    macro.step(STICKER)
    macro.step()
    assert macro.reads == 0


def test_non_retina_item_counts_still_come_only_from_the_templates(monkeypatch, tmp_path):
    macro = Macro(monkeypatch, tmp_path, retina=False)
    macro.host.setdat["item_monitor"] = True
    macro.step("Treat")
    macro.step()
    assert macro.reads == 1 and macro.counted == {}


@pytest.mark.parametrize("retina", [True, False])
def test_the_capture_is_read_at_retina_size(monkeypatch, retina):
    scale = 2 if retina else 1
    grabbed = []

    def grab(left, top, w, h):
        grabbed.append((w, h))
        return Image.new("RGBA", (w, h))

    monkeypatch.setattr(item_monitor, "mssScreenshotPillowRGBA", grab)
    window = SimpleNamespace(isRetina=retina, multi=scale, mx=0, my=0, mw=1280, mh=720)
    monitor = item_monitor.ItemMonitor(window)
    haystack = monitor._create_haystack()
    assert grabbed == [(349 * scale, 199 * scale)]
    assert monitor._ocr_frame(haystack).size == (698, 398)


def test_the_ping_is_off_by_default_and_reaches_the_user():
    from modules.macro.game_data import PING_SETTING_KEYS
    from modules.misc import settings_defaults

    assert "ping_sticker_pickup" in PING_SETTING_KEYS
    assert "'ping_sticker_pickup': False" in open(settings_defaults.__file__, encoding="utf-8").read()
    logger = log.log.__new__(log.log)
    logger.discordUserID, logger.pingSettings = "123", {"ping_sticker_pickup": True}
    assert logger._ping_user_id("sticker_events", "ping_sticker_pickup") == "123"
    assert log.normalize_route_category("ping_sticker_pickup") == "sticker_events"
