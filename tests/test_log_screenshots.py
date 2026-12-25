import multiprocessing
import os
import sys
import threading
import time
from pathlib import Path
from queue import Queue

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


def botLogger(botQueue):
    settings = {"discord_delivery_mode": "discord_bot", "discord_bot_token": "token", "route_default": "123"}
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


def test_the_captured_image_does_not_share_the_capture_buffer():
    import numpy as np
    frame = np.zeros((4, 4, 3), dtype=np.uint8)
    image = Image.fromarray(frame)  # how mssScreenshot wraps a stream frame
    frame[:] = 255
    assert image.getpixel((0, 0)) == (0, 0, 0)
