import asyncio
from types import SimpleNamespace
from typing import Optional

import pytest

from modules.discord_bot import legacyCommands


@pytest.mark.parametrize("reply", ["view", "modal", "text"])
@pytest.mark.parametrize("legacy", [False, True])
def test_prefix_replies_explain_unavailable_controls(monkeypatch, reply, legacy):
    sent = []

    async def send(content, **kwargs):
        sent.append(content)

    monkeypatch.setattr(legacyCommands, "IS_LEGACY", legacy)
    response = legacyCommands.InteractionResponse(SimpleNamespace(send=send))
    if reply == "modal":
        asyncio.run(response.send_modal(object()))
    elif reply == "view":
        asyncio.run(response.send_message("Settings", view=object()))
    else:
        asyncio.run(response.send_message("Settings"))

    assert response.is_done()
    (text,) = sent
    if reply == "text":
        assert text == "Settings"
    else:
        assert "aren't available in Prefix mode" in text
        assert "macOS" not in text
        assert "GUI" in text and "`fuzz!help`" in text
        if reply == "view":
            assert text.startswith("Settings\n")


@pytest.fixture
def say(monkeypatch):
    """Send text through discord.py's own argument parser to two commands shaped like the bot's."""
    commands = pytest.importorskip("discord.ext.commands")
    if legacyCommands.IS_LEGACY:
        pytest.skip("discord.py 1.x")
    monkeypatch.setattr(commands.Bot, "tree", property(lambda bot: None))
    bot = commands.Bot(command_prefix=legacyCommands.PREFIX, intents=legacyCommands.discord.Intents.none())
    bot._connection.user = SimpleNamespace(id=9)
    ran = []

    async def backupserver(interaction, slot: Optional[int] = None, link: Optional[str] = None):
        ran.append((slot, link))
    backupserver.legacy_choices = {"slot": [legacyCommands.Choice(name=str(n), value=n) for n in (1, 2, 3)]}

    async def swapfield(interaction, current: str, new: str):
        ran.append((current, new))

    async def field(interaction, field: str, enabled: str):
        ran.append((field, enabled))

    async def skip(interaction):
        ran.append("skipped")

    tree = legacyCommands.LegacyCommandTree(bot)
    for command in (backupserver, swapfield, field, skip):
        tree.command(name=command.__name__)(command)

    def send(text):
        ran.clear()
        replies = []

        async def reply(content=None, **kwargs):
            replies.append(content)

        async def go():
            message = SimpleNamespace(content=legacyCommands.PREFIX + text, author=SimpleNamespace(id=1, bot=False),
                                      channel=SimpleNamespace(id=2), guild=None, attachments=[], _state=bot._connection)
            context = await bot.get_context(message)
            context.send = reply
            await context.command._parse_arguments(context)
            await context.command.callback(*context.args, **context.kwargs)
        asyncio.run(go())
        return ran[0] if ran else replies
    return send


@pytest.mark.parametrize("text, answer", [
    ("backupserver", (None, None)),
    ("backupserver 2", (2, None)),
    ("backupserver 2 https://example.com/a b", (2, "https://example.com/a b")),
    ("backupserver 9", ["❌ `slot` must be one of: `1`, `2`, `3`"]),
    ("swapfield rose blue flower", ("rose", "blue flower")),
    ("skip", "skipped"), ("field rose true", ("rose", "true")), ("field pine tree false", ("pine tree", "false")), ('field "pine tree" on ', ("pine tree", "on")),
])
def test_a_prefix_command_reads_its_arguments(say, text, answer):
    assert say(text) == answer


def test_a_missing_argument_is_a_usage_error(say):
    from discord.ext import commands

    with pytest.raises(commands.MissingRequiredArgument):
        say("swapfield rose")
