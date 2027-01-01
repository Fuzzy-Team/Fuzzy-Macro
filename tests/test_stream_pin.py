import ast
import asyncio
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from modules.discord_bot import discordBot
from modules.logging import log, webhook, terminal
from modules.logging.stream_pin import StreamPin
from modules.reports import session_end

DEFAULT = "https://discord.com/api/webhooks/1/macro"
SYSTEM = "https://discord.com/api/webhooks/2/system"
LINK = "https://example.invalid/screen?k=private"


@pytest.mark.parametrize("route, mode, result, destination", [
    ("", "both", "sent", 11),
    (SYSTEM, "both", "sent", 22),
    ("33", "both", "sent", 33),
    ("33", "discord_bot", "sent", 33),
    ("33", "both", "no token", None),
    ("33", "both", "queue full", None),
    (SYSTEM, "both", "pin off", None),
    ("33", "both", "send failed", None),
    (SYSTEM, "both", "send failed", None),
    (SYSTEM, "both", "no id", None),
    (SYSTEM, "webhook", "sent", None),
    ("33", "both", "reports only", None),
    ("33", "both", "rotated", 33),
    ("33", "both", "pin failed", 33),
    ("33", "both", "stopped while pinning", 33),
    (SYSTEM, "both", "another message", 22),
    (SYSTEM, "both", "missing access", 22),
])
def test_only_the_delivered_stream_announcement_can_replace_a_pin(monkeypatch, route, mode, result, destination):
    settings = dict(discord_delivery_mode=mode, discord_bot_token="" if result == "no token" else "test",
                    webhook_link=DEFAULT, route_system=route, pin_stream_url=result != "pin off",
                    only_send_hourly_report=result == "reports only")
    messages, events, loops = Queue(), [], {}
    logger = log.log(Queue(), False, None, False, discordMessageQueue=messages)
    if result == "queue full":
        logger.MAX_BOT_QUEUE_BACKLOG = 0
    session_end.applySettings(logger, settings)
    pins = StreamPin()
    stream = SimpleNamespace(videoActive=False, publicURL="https://example.invalid", streamURL=LINK,
                             cfToken=object(), retryStreamURLSync=lambda: None, isCloudflaredInstalled=lambda: True)
    stream.start = lambda resolution: SimpleNamespace(token=stream.cfToken)
    scope = dict(logModule=log, logger=logger, stream=stream, pin_requests=pins, discordMessageQueue=messages,
                 STREAM_URL_WAIT_SECONDS=60, terminal=terminal,
                 Thread=lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args)),
                 time=SimpleNamespace(monotonic=lambda: 0, sleep=lambda s: None))
    app = Path(__file__).resolve().parents[1] / "src/modules/app.py"
    functions = [node for node in ast.walk(ast.parse(app.read_text(encoding="utf-8")))
                 if isinstance(node, ast.FunctionDef) and node.name in ("resetStreamPin", "startStreamIfNeeded")]
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(app), "exec"), scope)

    def deliver(channel_id, description):
        if LINK not in description:
            return 1
        if result == "send failed":
            raise TimeoutError
        events.append(("sent", channel_id, 3))
        return 3

    def execute(hook):
        channel_id = {DEFAULT: 11, SYSTEM: 22}[hook.url]
        message_id = deliver(channel_id, hook.embeds[0]["description"])
        body = {"channel_id": str(channel_id), "id": str(message_id)}
        if result == "no id" and message_id == 3:
            del body["id"]
        return SimpleNamespace(ok=True, json=lambda: body)

    async def pin():
        events.append(("pin", destination, 3))
        if result == "pin failed":
            raise PermissionError
        if result == "stopped while pinning":
            pins.reset()

    author = SimpleNamespace(id=101)
    title = "Chat" if result == "another message" else "[12:00:00] Stream Started"
    current = SimpleNamespace(id=3, author=author, pin=pin, unpin=AsyncMock(),
                              embeds=[SimpleNamespace(title=title, description=f"Stream URL: {LINK}")])
    old = SimpleNamespace(id=1, author=author, unpin=AsyncMock(side_effect=lambda: events.append("unpin")),
                          embeds=[SimpleNamespace(title="[12:00:00] Stream Started", description="Stream URL: https://old")])
    other = SimpleNamespace(id=2, author=SimpleNamespace(id=202), unpin=AsyncMock(), embeds=old.embeds)
    newer = SimpleNamespace(id=4, author=author, unpin=AsyncMock(), embeds=old.embeds)
    notice = SimpleNamespace(id=1, author=author, unpin=AsyncMock(), embeds=[SimpleNamespace(title="Rules", description="Be kind")])
    pinned = [notice, old, other, current, newer]

    warnings = []
    if result == "missing access":
        monkeypatch.setattr(terminal, "warn", warnings.append)

    def channel(bot, channel_id):
        async def send(**kwargs):
            return SimpleNamespace(id=deliver(channel_id, kwargs["embed"].description), channel=SimpleNamespace(id=channel_id))

        async def fetch(message_id):
            events.append(("fetch", channel_id, message_id))
            if result == "missing access":
                raise discordBot.discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Access")
            if result == "rotated":
                pins.reset()
            return current

        return SimpleNamespace(id=channel_id, send=send, fetch_message=fetch, pins=AsyncMock(return_value=pinned))

    def run(bot, *args, **kwargs):
        for cell in bot.on_ready.__closure__:
            loops[getattr(cell.cell_contents, "__name__", "")] = cell.cell_contents

    monkeypatch.setattr(webhook.DiscordWebhook, "execute", execute)
    monkeypatch.setattr(discordBot.commands.Bot, "get_channel", channel)
    monkeypatch.setattr(discordBot.commands.Bot, "run", run)
    discordBot.discordBot("test", None, None, None, pin_requests=pins, discord_message_queue=messages)
    assert scope["startStreamIfNeeded"](settings)
    logger.webhookQueue.wait(3)
    assert not logger.webhookQueue.queue.unfinished_tasks
    if route == "33":
        assert pins.pending() is None  # queued is not delivered

    class Idle(BaseException):
        pass

    async def once(loop):
        delays = []

        async def sleep(seconds):
            if delays:
                raise Idle
            delays.append(seconds)

        monkeypatch.setattr(discordBot, "asyncio", SimpleNamespace(sleep=sleep))
        with pytest.raises(Idle):
            await loops[loop]()

    asyncio.run(once("process_discord_messages"))
    asyncio.run(once("process_pin_requests"))
    assert messages.unfinished_tasks == 0
    if destination:
        expected = [("sent", destination, 3), ("fetch", destination, 3)]
        if result == "missing access":
            assert any("View Channel" in warning and "Read Message History" in warning for warning in warnings)
        elif result not in ("rotated", "another message"):
            # the old pin goes first: a channel at its pin limit refuses another
            expected += ["unpin", ("pin", destination, 3)]
        assert events == expected
    else:
        delivered = mode == "webhook" or result in ("no id", "pin off")
        assert events == ([("sent", 22, 3)] if delivered else [])
    for untouched in (notice, other, newer):
        untouched.unpin.assert_not_awaited()
    assert current.unpin.await_count == (result == "stopped while pinning")
    assert pins.pending() is None


def test_late_delivery_and_late_cleanup_cannot_replace_a_newer_link():
    pins = StreamPin()
    first = pins.reset()
    pins.confirm(first, 11, 2)
    old = pins.pending()
    assert old == (first, 11, 2)
    second = pins.reset()
    assert pins.pending() is None
    pins.confirm(second, "22", "3")
    pins.confirm(first, 11, 4)
    pins.finish(old)
    assert pins.pending() == (second, 22, 3)
