"""Until others are listed, only the bot's owner can use its commands."""
import asyncio
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from modules.discord_bot import discordBot
from modules.discord_bot.discordBot import DISCORD_COMMAND_PERMISSION_CATEGORIES

SENSITIVE = [key for key in DISCORD_COMMAND_PERMISSION_CATEGORIES if key != "public_info"]


def innerBotFunctions(bot):
    """The functions and classes discordBot() defines, found through the closures its on_ready keeps."""
    found, seen, cells = {}, set(), list(bot.on_ready.__closure__ or [])
    while cells:
        cell = cells.pop()
        try:
            value = cell.cell_contents
        except ValueError:
            continue
        if id(value) in seen:
            continue
        seen.add(id(value))
        if inspect.isfunction(value) or inspect.isclass(value):
            found[value.__name__] = value
            methods = vars(value).values() if inspect.isclass(value) else (value,)
            cells.extend(cell for method in methods if inspect.isfunction(method) for cell in (method.__closure__ or []))
    return found


@pytest.fixture
def bot(monkeypatch):
    settings, bots = {}, []
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: settings)
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda started, token: bots.append(started))
    discordBot.discordBot("offline", run=SimpleNamespace(value=3), status=SimpleNamespace(value=""), skipTask=None)
    inner = innerBotFunctions(bots[0])
    return SimpleNamespace(client=bots[0], settings=settings, can=inner["_user_can_use_permission_category"],
                           load_owners=inner["load_bot_owners"])


def interaction(user_id):
    return SimpleNamespace(user=SimpleNamespace(id=user_id))


@pytest.mark.parametrize("category", SENSITIVE)
def test_a_blank_sensitive_category_denies_everyone_but_the_owner(bot, category):
    bot.settings[DISCORD_COMMAND_PERMISSION_CATEGORIES[category]["setting"]] = ""
    assert bot.can(interaction(1), category) is False
    bot.client.application_info = AsyncMock(return_value=SimpleNamespace(team=None, owner=SimpleNamespace(id=1)))
    asyncio.run(bot.load_owners())
    assert bot.can(interaction(1), category) is True
    assert bot.can(interaction(2), category) is False


def test_a_team_bot_belongs_to_its_members(bot):
    members = [SimpleNamespace(id=3), SimpleNamespace(id=4)]
    bot.client.application_info = AsyncMock(return_value=SimpleNamespace(
        team=SimpleNamespace(members=members), owner=SimpleNamespace(id=99)))
    asyncio.run(bot.load_owners())
    assert [bot.can(interaction(user), "macro_control") for user in (3, 4, 99)] == [True, True, False]


def test_listed_users_still_work_when_the_owner_lookup_fails(bot):
    bot.client.application_info = AsyncMock(side_effect=OSError("offline"))
    asyncio.run(bot.load_owners())
    bot.settings["discord_permission_macro_control_ids"] = "2"
    assert bot.can(interaction(2), "macro_control") is True
    assert bot.can(interaction(1), "macro_control") is False


def test_a_blank_public_info_category_still_allows_help_and_ping(bot):
    bot.settings["discord_permission_public_info_ids"] = ""
    assert bot.can(interaction(1), "public_info") is True


def test_a_listed_user_is_allowed_and_anyone_else_is_denied(bot):
    bot.settings["discord_permission_macro_control_ids"] = "2"
    assert bot.can(interaction(2), "macro_control") is True
    assert bot.can(interaction(1), "macro_control") is False


def test_a_listed_public_info_user_is_required_once_the_box_is_filled(bot):
    bot.settings["discord_permission_public_info_ids"] = "2"
    assert bot.can(interaction(2), "public_info") is True
    assert bot.can(interaction(1), "public_info") is False


def test_an_unknown_category_is_denied(bot):
    assert bot.can(interaction(1), "not_a_category") is False


def _prefix_bot(monkeypatch, settings):
    bots = []
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: settings)
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda started, token: bots.append(started))
    discordBot.discordBot("offline", run=SimpleNamespace(value=3), status=SimpleNamespace(value=""), skipTask=None,
                          command_style="prefix")
    return bots[0]


def _type(bot, name, user_id=1):
    sent = []

    async def send(content=None, **kwargs):
        sent.append(content)

    ctx = SimpleNamespace(author=SimpleNamespace(id=user_id, send=AsyncMock()), channel=SimpleNamespace(id=2),
                          guild=None, bot=bot, message=None, send=send)
    asyncio.run(bot.get_command(name).callback(ctx))
    if sent:
        return sent[0]
    if ctx.author.send.await_count:
        return ctx.author.send.await_args.args[0]
    return None


def test_prefix_start_is_denied_when_macro_control_is_blank(monkeypatch):
    refused = _type(_prefix_bot(monkeypatch, {}), "start")
    assert refused and "do not have permission" in refused


def test_prefix_help_still_works_when_public_info_is_blank(monkeypatch):
    reply = _type(_prefix_bot(monkeypatch, {}), "help")
    assert reply is None or "do not have permission" not in str(reply)


def test_a_stop_alert_button_is_denied_when_macro_control_is_blank(monkeypatch):
    if discordBot.legacyCommands.IS_LEGACY:
        pytest.skip("discord.py 1.x has no buttons")
    bots = []
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: {"discord_permission_macro_control_ids": ""})
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda started, token: bots.append(started))
    discordBot.discordBot("offline", run=SimpleNamespace(value=3), status=SimpleNamespace(value=""), skipTask=None)
    view = innerBotFunctions(bots[0])["StopAlertView"]()
    pressed = SimpleNamespace(user=SimpleNamespace(id=1), response=SimpleNamespace(
        send_message=AsyncMock(), edit_message=AsyncMock(), is_done=lambda: False))
    asyncio.run(view.children[0].callback(pressed))
    pressed.response.send_message.assert_awaited_once()
    assert "do not have permission" in pressed.response.send_message.await_args.args[0]
    pressed.response.edit_message.assert_not_awaited()
