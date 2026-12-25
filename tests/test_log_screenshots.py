import json
import multiprocessing
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Queue
from unittest.mock import MagicMock

import pytest
from PIL import Image

SRC = str(Path(__file__).resolve().parents[1] / "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from modules.logging import log as logModule  # noqa: E402

WEBHOOK = "https://discord.com/api/webhooks/1/token"


class Window:
    mx, my, mw, mh, yOffset = 0, 0, 800, 600, 0


class SlowImage:
    """A frame whose PNG encode waits until it is released."""
    def __init__(self, release=None, error=None, delay=0):
        self.release, self.error, self.delay = release, error, delay

    def save(self, path, fmt):
        if self.release:
            assert self.release.wait(10)
        time.sleep(self.delay)
        if self.error:
            raise self.error
        Image.new("RGB", (4, 4), "red").save(path, fmt)


def webhookLogger():
    logger = logModule.log(Queue(), True, WEBHOOK, True, robloxWindow=Window())
    sent = []
    logger.webhookQueue.add_to_queue = sent.append
    return logger, sent


BOT_SETTINGS = {"discord_delivery_mode": "discord_bot", "discord_bot_token": "token", "route_default": "123"}


def botLogger(botQueue):
    settings = BOT_SETTINGS
    return logModule.log(Queue(), False, "", True, robloxWindow=Window(), discordMessageQueue=botQueue,
                         enableDiscordBot=True, routeSettings=logModule.build_route_settings(settings))


def finish():
    deadline = time.time() + 10
    while logModule._outbox.busy():
        assert time.time() < deadline
        time.sleep(0.01)


@pytest.mark.parametrize("route", ["webhook", "bot"])
def test_the_caller_does_not_wait_for_the_encode_and_messages_stay_in_order(monkeypatch, route):
    release = threading.Event()
    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: SlowImage(release))
    if route == "webhook":
        logger, sent = webhookLogger()
    else:
        botQueue = Queue()
        logger, sent = botLogger(botQueue), botQueue.queue

    logger.webhook("first", "", "red", "screen")
    logger.webhook("second", "", "red")
    assert not sent  # still encoding, and the text message does not overtake it
    release.set()
    finish()

    assert [data["title"] for data in sent] == ["first", "second"]
    path = sent[0]["_temporaryImage"]
    try:
        assert sent[0]["imagePath"] == path
        assert Image.open(path).getpixel((0, 0)) == (255, 0, 0)
    finally:
        os.remove(path)


def test_both_mode_keeps_order_between_the_webhook_and_the_bot(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: SlowImage(release))
    sent = []

    class BotQueue(Queue):
        def put(self, data, *args, **kwargs):
            sent.append(data)

    settings = {"discord_delivery_mode": "both", "discord_bot_token": "token", "route_default": WEBHOOK,
                "route_quests": "123"}
    logger = logModule.log(Queue(), True, WEBHOOK, True, robloxWindow=Window(), discordMessageQueue=BotQueue(),
                           routeSettings=logModule.build_route_settings(settings))
    logger.webhookQueue.add_to_queue = sent.append

    logger.webhook("first", "", "red", "screen")
    logger.webhook("second", "", "red", route_category="quests")
    assert not sent
    release.set()
    finish()

    assert [(data["title"], "url" in data) for data in sent] == [("first", True), ("second", False)]
    os.remove(sent[0]["_temporaryImage"])


def test_a_screenshot_that_cannot_be_saved_still_sends_its_message(monkeypatch, tmp_path):
    monkeypatch.setattr(logModule.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: SlowImage(error=OSError("disk full")))
    logger, sent = webhookLogger()

    logger.webhook("title", "", "red", "screen")
    finish()

    assert [(data["title"], data["imagePath"]) for data in sent] == [("title", None)]
    assert not list(tmp_path.iterdir())


def test_waiting_for_webhooks_includes_screenshots_still_encoding(monkeypatch):
    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: SlowImage(delay=0.3))
    logger, sent = webhookLogger()

    logger.webhook("title", "", "red", "screen")
    logger.webhookQueue.wait(10)

    assert len(sent) == 1
    os.remove(sent[0]["_temporaryImage"])


def test_only_two_frames_wait_to_be_encoded(monkeypatch):
    release = threading.Event()
    frames = iter([SlowImage(release), SlowImage(release), SlowImage()])
    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: next(frames))
    logger, sent = webhookLogger()

    for title in "abc":
        logger.webhook(title, "", "red", "screen")
    jobs = list(logModule._outbox._jobs)
    release.set()
    finish()

    assert [image is not None for _, _, image in jobs] == [True, True, False]  # the caller encoded the third
    assert [data["title"] for data in sent] == ["a", "b", "c"]
    for data in sent:
        os.remove(data["_temporaryImage"])


def _log_and_exit(botQueue):
    logModule.mssScreenshot = lambda *a, **k: SlowImage(delay=0.5)
    logger = botLogger(botQueue)
    logger.webhook("first", "", "red", "screen")
    logger.webhook("second", "", "red")


def test_a_process_that_exits_finishes_its_screenshots_first():
    context = multiprocessing.get_context("spawn")
    with context.Manager() as manager:
        botQueue = manager.Queue()
        process = context.Process(target=_log_and_exit, args=(botQueue,))
        process.start()
        process.join(30)
        assert process.exitcode == 0
        first, second = botQueue.get_nowait(), botQueue.get_nowait()
        assert (first["title"], second["title"]) == ("first", "second")
        os.remove(first["_temporaryImage"])


def _stop_on_join_error(botQueue, run):
    from modules.macro import rejoin
    rejoin.mouse = rejoin.keyboard = MagicMock()  # no real input
    logModule.mssScreenshot = lambda *a, **k: SlowImage(delay=1)
    macro = rejoin.RejoinMixin()
    macro.logger, macro.run = botLogger(botQueue), run
    macro._applyJoinError({"code": "267", "reason": "a kick", "action": "abort"}, False, "", set())


def _stop_on_display_error(botQueue, run):
    from modules import macro_loop
    from modules.controls import keyboard
    from modules.screen.virtual_display import DisplayError

    def loseDisplay(*args):
        botLogger(botQueue).webhook("earlier", "", "red", "screen")
        raise DisplayError("gone")

    keyboard.keyboard = macro_loop.mouse = MagicMock()  # no real input
    macro_loop.statistics.flush = lambda: None
    # a slow load gives the app time to log first if the macro stops too early
    macro_loop.settingsManager.loadMacroProfile = lambda: time.sleep(0.3) or {"settings": BOT_SETTINGS}
    macro_loop._run_macro = loseDisplay
    logModule.mssScreenshot = lambda *a, **k: SlowImage(delay=1)
    macro_loop.macro(None, Queue(), None, run, None, discordMessageQueue=botQueue)


@pytest.mark.parametrize("stop, reasons", [
    (_stop_on_join_error, ["Join error 267"]),
    (_stop_on_display_error, ["earlier", "Virtual Display Error"]),
])
def test_the_reason_for_an_automatic_stop_comes_before_macro_stopped(stop, reasons):
    """The app logs "Macro Stopped" from its own process as soon as it sees run.value, without waiting for this one."""
    context = multiprocessing.get_context("spawn")
    with context.Manager() as manager:
        botQueue, run = manager.Queue(), context.Value("i", 2)
        process = context.Process(target=stop, args=(botQueue, run))
        process.start()
        deadline = time.time() + 60
        while run.value != 0:
            assert process.is_alive() and time.time() < deadline
            time.sleep(0.01)
        botLogger(botQueue).webhook("Macro Stopped", "", "red")
        process.join(30)
        sent = [botQueue.get_nowait() for _ in range(botQueue.qsize())]
        assert [data["title"] for data in sent] == reasons + ["Macro Stopped"]
        os.remove(sent[0]["_temporaryImage"])


def _stop_on_join_error_with_a_webhook(url, run):
    from modules.macro import rejoin
    rejoin.mouse = rejoin.keyboard = MagicMock()  # no real input
    logModule.mssScreenshot = lambda *a, **k: SlowImage()
    logModule.log._resolve_delivery = lambda *a, **k: (url, "default", "webhook")
    macro = rejoin.RejoinMixin()
    macro.logger, macro.run = logModule.log(Queue(), True, url, True, robloxWindow=Window()), run
    macro._applyJoinError({"code": "267", "reason": "a kick", "action": "abort"}, False, "", set())


def test_the_reason_for_an_automatic_stop_is_sent_before_the_process_exits():
    """Webhooks are sent from a daemon thread, which dies with the process."""
    context = multiprocessing.get_context("spawn")
    run, sent = context.Value("i", 2), []

    class Discord(BaseHTTPRequestHandler):
        def do_POST(self):
            time.sleep(0.5)  # a slow upload
            body = self.rfile.read(int(self.headers["Content-Length"]))
            sent.append((b"Join error 267" in body, b"PNG" in body, run.value))
            reply = json.dumps({"id": "1", "channel_id": "1"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Discord)
    server.handle_error = lambda *args: None  # the sender may be gone
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        process = context.Process(target=_stop_on_join_error_with_a_webhook, args=(url, run))
        process.start()
        process.join(60)
        assert process.exitcode == 0 and run.value == 0
    finally:
        server.shutdown()
        server.server_close()
    assert sent == [(True, True, 2)]  # it arrived with its picture, before the stop


@pytest.fixture
def lostDisplay(monkeypatch):
    """macro_loop with a lost display, its fake input, and a run value that is still on."""
    from modules import macro_loop
    from modules.controls import keyboard
    from modules.screen.virtual_display import DisplayError
    controls = MagicMock()
    monkeypatch.setattr(keyboard, "keyboard", controls.keyboard)
    monkeypatch.setattr(macro_loop, "mouse", controls.mouse)
    monkeypatch.setattr(macro_loop.statistics, "flush", lambda: None)
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: {"settings": BOT_SETTINGS})
    monkeypatch.setattr(macro_loop, "_run_macro", MagicMock(side_effect=DisplayError("gone")))
    return macro_loop, controls, MagicMock(value=2)


def test_a_lost_display_releases_input_while_a_screenshot_is_still_being_saved(monkeypatch, lostDisplay):
    macro_loop, controls, run = lostDisplay
    release, released = threading.Event(), threading.Event()
    controls.mouse.mouseUp.side_effect = released.set
    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: SlowImage(release))
    botQueue = Queue()
    botLogger(botQueue).webhook("earlier", "", "red", "screen")
    thread = threading.Thread(target=macro_loop.macro, args=(None, Queue(), None, run, None),
                              kwargs={"discordMessageQueue": botQueue})
    thread.start()
    try:
        assert released.wait(3)
        controls.keyboard.releaseMovement.assert_called_once()
        assert botQueue.empty() and run.value == 2  # still saving, so not stopped yet
    finally:
        release.set()
        thread.join(10)
    assert run.value == 0
    assert [data["title"] for data in botQueue.queue] == ["earlier", "Virtual Display Error"]
    os.remove(botQueue.queue[0]["_temporaryImage"])


def test_a_lost_display_stops_the_macro_even_if_the_error_cannot_be_logged(monkeypatch, lostDisplay):
    macro_loop, _, run = lostDisplay
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", MagicMock(side_effect=OSError("unreadable")))
    with pytest.raises(OSError):
        macro_loop.macro(None, Queue(), None, run, None)
    assert run.value == 0


class Run:
    """Records which messages had been sent when the macro stopped itself."""
    def __init__(self, sent):
        self.__dict__.update(sent=sent, sentAtStop=None)

    def __setattr__(self, name, value):
        self.__dict__["sentAtStop"] = list(self.sent)


@pytest.mark.parametrize("stop", ["vic hop model", "startup rejoin", "background display", "loop display"])
def test_automatic_stops_wait_for_messages_to_be_sent(monkeypatch, stop):
    from modules import macro_loop
    from modules.macro import core, vicious
    from modules.screen.virtual_display import DisplayError

    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: SlowImage(delay=0.3))
    monkeypatch.setattr(core, "mouse", MagicMock())
    monkeypatch.setattr(core, "is_stopped", lambda: False)
    sent = []
    monkeypatch.setattr(logModule.logWebhook, "webhook", lambda **data: time.sleep(0.2) or sent.append(data["title"]))
    logger = logModule.log(Queue(), True, WEBHOOK, True, robloxWindow=Window())
    logger.webhook("earlier", "", "red", "screen")
    run = Run(sent)
    macro = MagicMock(logger=logger, run=run, questVicHopped=False)
    macro.setdat = {"always_rejoin": True}
    macro.checkPauseAndWait.return_value = False

    if stop == "vic hop model":
        macro._loadViciousModel.side_effect = RuntimeError("missing")
        vicious.ViciousMixin.viciousHop(macro)
    elif stop == "startup rejoin":
        macro.rejoin.return_value = False
        assert core.macro.start(macro) is False
    elif stop == "background display":
        macro.backgroundOnce.side_effect = DisplayError("gone")
        core.macro.background(macro)
    else:
        from modules.controls import keyboard
        monkeypatch.setattr(keyboard, "keyboard", MagicMock())
        monkeypatch.setattr(macro_loop, "mouse", MagicMock())
        monkeypatch.setattr(macro_loop.statistics, "flush", lambda: None)
        monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: {"settings": {}})
        monkeypatch.setattr(macro_loop, "_run_macro", MagicMock(side_effect=DisplayError("gone")))
        macro_loop.macro(None, Queue(), None, run, None)

    reason = {"vic hop model": ["Vic Hop"], "background display": ["Virtual Display Error"]}.get(stop, [])
    assert run.sentAtStop == ["earlier"] + reason


def test_waiting_before_a_stop_gives_up_when_discord_does_not_answer(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(logModule.logWebhook, "webhook", lambda **data: release.wait(10))
    loggers = [logModule.log(Queue(), True, WEBHOOK, False, robloxWindow=Window()) for _ in range(3)]
    for logger in loggers:
        logger.webhook("title", "", "red")
    start = time.monotonic()
    logModule.finishMessages(1)
    try:
        assert 0.9 < time.monotonic() - start < 2  # one limit for all of them; one each would take 3
    finally:
        release.set()
        for logger in loggers:
            logger.webhookQueue.wait(10)


def test_waiting_before_a_stop_gives_up_at_the_timeout(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: SlowImage(release))
    logger, sent = webhookLogger()
    logger.webhook("title", "", "red", "screen")
    logModule.finishMessages(0.05)
    assert not sent
    release.set()
    finish()
    os.remove(sent[0]["_temporaryImage"])


@pytest.mark.parametrize("backlog, expected", [(499, ["first"]), (500, [])])
def test_messages_behind_a_screenshot_do_not_overfill_the_bot_queue(monkeypatch, tmp_path, backlog, expected):
    monkeypatch.setattr(logModule.tempfile, "tempdir", str(tmp_path))
    release = threading.Event()
    monkeypatch.setattr(logModule, "mssScreenshot", lambda *a, **k: SlowImage(release))
    botQueue = Queue()
    logger = botLogger(botQueue)
    logger.webhook("first", "", "red", "screen")
    logger.webhook("second", "", "red")
    for _ in range(backlog):
        botQueue.put(None)  # filled while the screenshot was being saved
    release.set()
    finish()

    assert botQueue.qsize() == 500
    assert [data["title"] for data in botQueue.queue if data] == expected
    assert len(list(tmp_path.iterdir())) == len(expected)  # a skipped message leaves no picture behind


def test_the_captured_image_does_not_share_the_capture_buffer():
    import numpy as np
    frame = np.zeros((4, 4, 3), dtype=np.uint8)
    image = Image.fromarray(frame)  # how mssScreenshot wraps a stream frame
    frame[:] = 255
    assert image.getpixel((0, 0)) == (0, 0, 0)
