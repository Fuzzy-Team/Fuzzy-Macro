"""A sticker picked up while gathering sends one ping. Driven through the report loop with a made-up screen and text reads."""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

import modules.screen
from modules.logging import log
from modules.macro import reports
from modules.reports import item_monitor
from test_report_reliability import HourlyLoop

STICKER = "Tornado Sticker"
SOURCE = "Pine Tree Forest"
SRC = Path(__file__).resolve().parents[1] / "src"


def on_windows(monkeypatch):
    """Only the item monitor sees Windows, where a non-Retina screen counts items from the templates."""
    monkeypatch.setattr(item_monitor, "sys", SimpleNamespace(platform="win32"), raising=False)


class Macro:
    def __init__(self, monkeypatch, folder, retina=True):
        self.loop = loop = HourlyLoop(monkeypatch, folder, "2026-01-01T10:05:00")
        monkeypatch.setattr(item_monitor.time, "time", lambda: loop.now)
        texts, self.release, self.sent, self.pop_up = {}, threading.Event(), [], None
        self.source, self.paused, self.stopped = SOURCE, False, False
        monkeypatch.setattr(reports, "is_paused", lambda: self.paused)
        monkeypatch.setattr(reports, "is_stopped", lambda: self.stopped)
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
        host.logger.can_send = lambda title, ping_category: True
        monitor = host.itemMonitor = item_monitor.ItemMonitor(SimpleNamespace(isRetina=retina, multi=2 if retina else 1))
        monitor.item_templates = {"unused": None}
        monitor._load_templates = lambda: None
        monitor._isolate_haystack = lambda haystack: None

        def banner(haystack):
            if not self.pop_up:
                return None
            if self.pop_up == "faded":  # still on screen, but nothing can be read
                texts[len(texts)] = ""
            elif self.pop_up.startswith("+"):  # the whole text of a stack
                texts[len(texts)] = self.pop_up
            else:
                texts[len(texts)] = f"+1 {self.pop_up} (from {self.source})"
            return Image.new("RGB", (100, 20), (len(texts) - 1, 0, 0))

        monitor._create_haystack = lambda *args: Image.new("RGBA", (698, 98))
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
def test_non_retina_windows_reads_no_text_unless_a_sticker_could_ping(monkeypatch, tmp_path, off):
    on_windows(monkeypatch)
    macro = Macro(monkeypatch, tmp_path, retina=False)
    macro.host.setdat["item_monitor"] = True
    off(macro.host)
    macro.step(STICKER)
    macro.step()
    assert macro.reads == 0


def test_non_retina_windows_item_counts_still_come_only_from_the_templates(monkeypatch, tmp_path):
    on_windows(monkeypatch)
    macro = Macro(monkeypatch, tmp_path, retina=False)
    macro.host.setdat["item_monitor"] = True
    macro.step("Treat")
    macro.step()
    assert macro.reads == 1 and macro.counted == {}


@pytest.mark.parametrize("retina", [True, False])
def test_the_capture_is_read_at_retina_size(monkeypatch, retina):
    on_windows(monkeypatch)
    scale = 2 if retina else 1
    grabbed = []

    def grab(left, top, w, h):
        grabbed.append((w, h))
        return Image.new("RGBA", (w, h))

    monkeypatch.setattr(item_monitor, "mssScreenshotPillowRGBA", grab)
    window = SimpleNamespace(isRetina=retina, multi=scale, mx=0, my=0, mw=1280, mh=720)
    monitor = item_monitor.ItemMonitor(window)
    haystack = monitor._create_haystack(True)
    assert grabbed == [(550 * scale, 199 * scale)]
    assert monitor._ocr_frame(haystack).size == (1100, 398)
    monitor._create_haystack()  # pings off: non-Retina Windows screens keep the small capture
    assert grabbed[-1] == ((698, 398) if retina else (349, 49))


@pytest.mark.parametrize("retina", [True, False])
def test_a_narrow_window_is_captured_as_far_as_it_goes(monkeypatch, retina):
    on_windows(monkeypatch)
    scale = 2 if retina else 1
    monkeypatch.setattr(item_monitor, "mssScreenshotPillowRGBA", lambda left, top, w, h: Image.new("RGBA", (w, h)))
    window = SimpleNamespace(isRetina=retina, multi=scale, mx=0, my=0, mw=500 * scale, mh=260 * scale)
    haystack = item_monitor.ItemMonitor(window)._create_haystack(True)
    assert haystack.size == (500 * scale, 199 * scale)
    assert item_monitor._template_width(haystack) == 349 * scale


def test_a_thin_blue_strip_does_not_hide_the_pop_ups():
    """A wide, short strip of blue scenery beside two pop-ups won the search and nothing was read."""
    monitor = item_monitor.ItemMonitor(SimpleNamespace(isRetina=True, multi=2))
    frame = Image.new("RGBA", (698, 398), (30, 90, 40, 255))
    frame.paste((*item_monitor.BANNER_RGB, 255), (0, 330, 400, 338))
    for top in (300, 345):
        frame.paste((*item_monitor.BANNER_RGB, 255), (460, top, 690, top + 24))
        for x in range(470, 680, 20):
            frame.paste((255, 255, 255, 255), (x, top + 4, x + 4, top + 20))
    banner = monitor._isolate_ocr_banner(frame)
    assert banner is not None and banner.width == 230


@pytest.mark.parametrize("retina", [True, False])
@pytest.mark.parametrize("others", [0, 2, 9])
def test_a_long_sticker_message_keeps_its_start(retina, others):
    """A real "+1 Traffic Light Sticker (from Shocked Bee) (Sent To Sticker Inbox)" row was 365 px wide and lost its +."""
    scale = 2 if retina else 1
    monitor = item_monitor.ItemMonitor(SimpleNamespace(isRetina=retina, multi=scale))
    frame = Image.new("RGBA", (550 * scale, 199 * scale), (30, 90, 40, 255))
    for row in range(others + 1):
        left, top = 340 if row else 175, 60 + row * 12
        frame.paste((*item_monitor.BANNER_RGB, 255), (left * scale, top * scale, 540 * scale, (top + 11) * scale))
        for x in range(left + 4, 536, 4):
            frame.paste((255, 255, 255, 255), (x * scale, (top + 2) * scale, (x + 2) * scale, (top + 9) * scale))
    banner = monitor._isolate_ocr_banner(monitor._ocr_frame(frame))
    assert banner.width == pytest.approx(365 * 2, abs=4)


def test_a_source_read_differently_does_not_ping_again(macro):
    macro.step(STICKER)
    macro.source = "Pine Trce Forcst"
    for _ in range(12):
        macro.step(STICKER)
    assert len(macro.sent) == 1


@pytest.mark.parametrize("between", [None, "Treat"], ids=["empty screen", "other loot"])
def test_two_pick_ups_a_few_seconds_apart_both_ping(macro, between):
    macro.step(STICKER)
    macro.step(STICKER)
    for _ in range(3):
        macro.step(between)
    macro.step(STICKER)
    macro.step()
    assert len(macro.sent) == 2


def test_a_faded_pop_up_that_stays_on_screen_pings_once(macro):
    macro.step(STICKER)
    for _ in range(4):
        macro.step("faded")
    macro.step(STICKER)
    macro.step()
    assert len(macro.sent) == 1


def test_a_sticker_that_comes_and_goes_during_a_slow_read_still_pings(macro):
    macro.release.clear()
    macro.step(STICKER)
    macro.host.location = "clover"
    macro.step("Cub Buddy Voucher")
    macro.step()
    macro.step()
    macro.finish_read()
    macro.step()
    assert [desc for desc, *_ in macro.sent] == [
        "Tornado Sticker while gathering in Pine Tree", "Cub Buddy Voucher while gathering in Clover",
    ]


@pytest.mark.parametrize("state", ["paused", "stopped"])
def test_a_pick_up_while_paused_or_stopped_sends_nothing(macro, state):
    setattr(macro, state, True)
    macro.step(STICKER)
    macro.step()
    setattr(macro, state, False)
    macro.step()
    assert macro.sent == [] and macro.reads == 0


@pytest.mark.parametrize("retina", [True, False])
def test_nothing_is_read_when_a_ping_could_not_be_sent(monkeypatch, tmp_path, retina):
    macro = Macro(monkeypatch, tmp_path, retina)
    macro.host.logger.can_send = lambda title, ping_category: False
    macro.step(STICKER)
    macro.step()
    assert macro.reads == 0 and macro.sent == []


@pytest.mark.parametrize("settings, can_send", [
    ({}, False),
    ({"enableWebhook": True, "webhookURL": "https://discord.com/api/webhooks/1/token"}, True),
    ({"enableWebhook": True, "webhookURL": "https://discord.com/api/webhooks/1/token", "hourlyReportOnly": True}, False),
])
def test_can_send(settings, can_send):
    logger = log.log.__new__(log.log)
    vars(logger).update(enableWebhook=False, enableDiscordBot=False, webhookURL="", routeSettings={},
                        hourlyReportOnly=False, discordMessageQueue=None)
    vars(logger).update(settings)
    assert logger.can_send("Sticker Picked Up", "ping_sticker_pickup") is can_send


@pytest.mark.parametrize("fails", ["screenshot", "send"])
def test_a_failed_send_does_not_lose_the_other_stickers(macro, fails):
    send = macro.host.logger.webhook

    def webhook(title, desc, color, ss=None, **kw):
        if desc.startswith("Tornado") and (ss or fails == "send"):
            raise OSError("no capture")
        send(title, desc, color, ss, **kw)

    macro.host.logger.webhook = webhook
    macro.host.itemMonitor._new_stickers = [(STICKER, 1, "clover"), ("Stick Cub", 1, "clover")]
    macro.step()
    sent = [(desc.split(" while")[0], ss) for desc, ss, _ in macro.sent]
    assert sent == ([(STICKER, None)] if fails == "screenshot" else []) + [("Stick Cub", "screen")]


@pytest.mark.parametrize("extra", [0, 201])
@pytest.mark.parametrize("retina", [True, False])
def test_a_sticker_stacked_above_a_template_match_pings(monkeypatch, tmp_path, retina, extra):
    """Real template matching on a drawn "+1 Treat" pop-up, with a sticker row above it."""
    macro = Macro(monkeypatch, tmp_path, retina)
    monkeypatch.chdir(SRC)
    monitor, scale = macro.host.itemMonitor, 2 if retina else 1
    del monitor._load_templates, monitor._isolate_haystack, monitor._isolate_ocr_banner
    monitor.item_templates = {}
    macro.host.setdat["item_monitor"] = True

    frame = Image.new("RGBA", (349 * scale, 199 * scale), (30, 90, 40, 255))
    blue = (*item_monitor.BANNER_RGB, 255)
    frame.paste(blue, (20 * scale, 130 * scale, 340 * scale, 145 * scale))  # the sticker's row
    for x in range(30, 300, 4):
        frame.paste((255, 255, 255, 255), (x * scale, 133 * scale, (x + 2) * scale, 142 * scale))
    frame.paste(blue, (150 * scale, 165 * scale, 320 * scale, 185 * scale))
    x = 160 * scale
    for name, gap in (("plus", 1), ("digit_1", 4), ("item_treat", 0)):
        template = item_monitor._load_template(SRC / "images" / "itemmonitor" / f"{name}.png", scale)
        frame.alpha_composite(template, (x, 168 * scale))
        x += template.width + gap * scale
    wide = Image.new("RGBA", (frame.width + extra * scale, frame.height), (30, 90, 40, 255))
    wide.paste(frame, (extra * scale, 0))
    # A pop-up left of the template area is not for the templates.
    wide.paste(blue, (0, 165 * scale, extra * scale // 2, 185 * scale))
    monitor._create_haystack = lambda *args: wide

    reads = []
    both = f"+1 {STICKER} (from Pine Tree Forest) +1 Treat (from Pine Tree Forest)"
    modules.screen.ocr.ocrRead = lambda image: reads.append(image) or [(None, (both, 1))]
    for _ in range(12):
        macro.step()
    assert len(reads) == 1
    assert [desc for desc, *_ in macro.sent] == ["Tornado Sticker while gathering in Pine Tree"]
    assert macro.counted == {"Treat": 1, STICKER: 1}


def test_a_read_finished_after_the_screen_clears_counts_only_stickers_beside_a_match(monkeypatch, tmp_path):
    macro = Macro(monkeypatch, tmp_path)
    macro.host.setdat["item_monitor"] = True
    monitor = macro.host.itemMonitor
    stack = " ".join(f"+1 {name} (from {SOURCE})" for name in ("Treat", "Glitter", STICKER))
    monitor._isolate_haystack = lambda haystack: Image.new("RGB", (10, 10)) if macro.pop_up else None
    monitor._isolate_digits = lambda banner, hit: banner
    monitor._detect_digits = lambda digits: 1
    monitor.item_templates = {"Treat": Image.new("RGB", (1, 1))}
    monkeypatch.setattr(item_monitor.bitmap_matcher, "find_bitmap_cython", lambda *args, **kwargs: (0, 0))
    macro.release.clear()
    macro.step(stack)
    macro.step()
    macro.step()
    macro.finish_read()
    macro.step()
    assert macro.counted == {"Treat": 1, STICKER: 1}


@pytest.mark.parametrize("by_template", [True, False])
def test_an_item_seen_with_item_monitor_off_does_not_hide_the_next_one(monkeypatch, tmp_path, by_template):
    macro = Macro(monkeypatch, tmp_path)
    monitor = macro.host.itemMonitor
    if by_template:
        monitor._isolate_haystack = lambda haystack: Image.new("RGB", (10, 10)) if macro.pop_up else None
        monitor._isolate_digits = lambda banner, hit: banner
        monitor._detect_digits = lambda digits: 1
        monitor.item_templates = {"Treat": Image.new("RGB", (1, 1))}
        monkeypatch.setattr(item_monitor.bitmap_matcher, "find_bitmap_cython", lambda *args, **kwargs: (0, 0))
    macro.step("Treat")
    macro.step()  # one empty capture, too few to end a series
    macro.host.setdat["item_monitor"] = True
    macro.step("Treat")
    macro.step()
    assert macro.counted == {"Treat": 1}


def test_a_later_pop_up_does_not_push_a_waiting_voucher_out(macro):
    macro.release.clear()
    macro.step(STICKER)
    macro.step("Cub Buddy Voucher")
    for _ in range(3):
        macro.step("Treat")
    macro.finish_read()
    for _ in range(4):
        macro.step()
    assert [desc.split(" while")[0] for desc, *_ in macro.sent] == [STICKER, "Cub Buddy Voucher"]


def test_the_waiting_list_stays_small_when_every_capture_differs(macro):
    macro.release.clear()
    macro.step(STICKER)
    macro.step("Cub Buddy Voucher")
    for amount in range(1, 9):
        macro.step(f"+{amount} Treat (from {SOURCE})")
    assert len(macro.host.itemMonitor._ocr_job["waiting"]) == item_monitor.OCR_WAITING_MAX
    macro.finish_read()
    for _ in range(5):
        macro.step()
    assert [desc.split(" while")[0] for desc, *_ in macro.sent] == [STICKER, "Cub Buddy Voucher"]


def test_a_gap_behind_a_slow_read_does_not_count_the_waiting_pop_up_twice(monkeypatch, tmp_path):
    macro = Macro(monkeypatch, tmp_path)
    macro.host.setdat["item_monitor"] = True
    macro.release.clear()
    macro.step("Treat")
    macro.step("Treat")  # the same pop-up, waiting behind its own read
    macro.step()
    macro.step()
    macro.finish_read()
    macro.step()
    macro.step()
    assert macro.counted == {"Treat": 1}


def test_the_ping_is_off_by_default_and_reaches_the_user():
    from modules.macro.game_data import PING_SETTING_KEYS
    from modules.misc import settings_defaults

    assert "ping_sticker_pickup" in PING_SETTING_KEYS
    assert "'ping_sticker_pickup': False" in open(settings_defaults.__file__, encoding="utf-8").read()
    logger = log.log.__new__(log.log)
    logger.discordUserID, logger.pingSettings = "123", {"ping_sticker_pickup": True}
    assert logger._ping_user_id("sticker_events", "ping_sticker_pickup") == "123"
    assert log.normalize_route_category("ping_sticker_pickup") == "sticker_events"
