"""The buttons /panel posts in Discord."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from modules.controls.sleep import INTERRUPT_NONE, INTERRUPT_SKIP
from modules.discord_bot import discordBot, legacyCommands

CONTROL, INTERRUPTS, OBSERVE = ("discord_permission_macro_control_ids", "discord_permission_task_interrupt_ids", "discord_permission_observation_ids")


@pytest.fixture
def bot(monkeypatch):
    """The bot with a stopped macro. No connection is made."""
    if legacyCommands.IS_LEGACY:
        pytest.skip("discord.py 1.x has no buttons")
    settings, bots = {CONTROL: "1", INTERRUPTS: "1", OBSERVE: "1"}, []
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: settings)
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    run, slot = SimpleNamespace(value=3), SimpleNamespace(value=INTERRUPT_NONE)
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value="gather_pine_tree"), skipTask=slot,
                          standby_command_queue=SimpleNamespace(put=lambda _command: None))

    async def post():
        send = AsyncMock()
        await bots[0].tree.get_command("panel").callback(SimpleNamespace(user=SimpleNamespace(id=1), response=SimpleNamespace(send_message=send)))
        return send.await_args.kwargs

    def press(label, user_id=1):
        async def pressed():
            view = (await post())["view"]
            interaction = SimpleNamespace(user=SimpleNamespace(id=user_id), edit_original_response=AsyncMock(), response=SimpleNamespace(
                edit_message=AsyncMock(), send_message=AsyncMock(), defer=AsyncMock(), is_done=lambda: False))
            await next(button for button in view.children if button.label == label).callback(interaction)
            return interaction
        return asyncio.run(pressed())

    return SimpleNamespace(client=bots[0], post=lambda: asyncio.run(post()), press=press, run=run, slot=slot, settings=settings)


def test_the_panel_shows_the_status_and_keeps_working_after_a_restart(bot):
    posted = bot.post()
    assert [field.name for field in posted["embed"].fields][:2] == ["State", "Current Task"]
    assert posted["view"].is_persistent()

    # Discord sends these back for a panel posted by an older version too, so they can't change
    assert [button.custom_id for button in posted["view"].children] == [
        "fuzzy_panel_" + action for action in ("start", "pause", "resume", "stop", "skip", "rejoin", "screenshot", "refresh")]

    async def ready():
        async def sync():
            assert bot.client.persistent_views  # a press must not wait for this
            return []
        bot.client.tree.sync = sync
        bot.client.change_presence = AsyncMock()
        await bot.client.on_ready()
        return [view.is_persistent() for view in bot.client.persistent_views]
    assert asyncio.run(ready()) == [True]


@pytest.mark.parametrize("label, before, after, said", [
    ("Pause", 2, 6, "Macro Paused"), ("Pause", 3, 3, "Macro is not running"), ("Resume", 6, 2, "Macro Resumed"),
    ("Stop", 2, 0, "Stopping Macro"), ("Stop", 3, 3, "Macro is already stopped"), ("Rejoin", 2, 4, "Macro is rejoining"),
    ("Start", 2, 2, "Macro is not fully stopped yet"), ("Refresh", 2, 2, "Updated"), ("Skip task", 3, 3, "Macro is not running"),
])
def test_a_button_does_what_its_command_does_and_updates_the_panel(bot, label, before, after, said):
    bot.run.value = before
    response = bot.press(label).response
    assert bot.run.value == after and bot.slot.value == INTERRUPT_NONE
    edited = response.edit_message.await_args.kwargs
    assert edited["embed"].description.startswith(said) and edited["attachments"] == []
    response.send_message.assert_not_awaited()


def test_skip_task_asks_the_macro_to_skip(bot):
    bot.run.value = 2
    bot.press("Skip task")
    assert bot.slot.value == INTERRUPT_SKIP


def test_start_keeps_the_panel_and_reports_the_outcome(bot, monkeypatch):
    async def app_starts_it(_delay):
        bot.run.value = 2
    monkeypatch.setattr(asyncio, "sleep", app_starts_it)
    pressed = bot.press("Start")
    assert pressed.response.edit_message.await_args.kwargs["embed"].description.startswith("Starting Macro")
    assert pressed.edit_original_response.await_args.kwargs["attachments"] == []
    embed = pressed.edit_original_response.await_args.kwargs["embed"]
    assert embed.description.startswith("The macro is running.") and embed.fields[0].value == "✅ Running"


@pytest.mark.parametrize("fails", [False, True])
def test_a_screenshot_shows_inside_the_panel(bot, monkeypatch, fails):
    from PIL import Image
    from modules.screen import screenshot

    def capture():
        if fails:
            raise OSError("no screen")
        return Image.new("RGB", (4, 4))
    monkeypatch.setattr(screenshot, "screenshotRobloxWindow", capture)
    pressed = bot.press("Screenshot")
    pressed.response.defer.assert_awaited_once()
    edited = pressed.edit_original_response.await_args.kwargs
    if fails:
        assert "no screen" in edited["embed"].description and edited["attachments"] == []
    else:
        assert edited["embed"].image.url == "attachment://screenshot.jpg" and edited["attachments"][0].filename == "screenshot.jpg"


def test_the_screenshot_command_answers_before_it_captures(bot, monkeypatch):
    from PIL import Image
    from modules.screen import screenshot

    interaction = SimpleNamespace(user=SimpleNamespace(id=1), response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))

    def capture():
        interaction.response.defer.assert_awaited_once()  # Discord waits 3 seconds for the first answer
        return Image.new("RGB", (4, 4))
    monkeypatch.setattr(screenshot, "screenshotRobloxWindow", capture)
    asyncio.run(bot.client.tree.get_command("screenshot").callback(interaction))
    assert interaction.followup.send.await_args.kwargs["file"].filename == "screenshot.jpg"


@pytest.mark.parametrize("label, setting", [
    ("Start", CONTROL), ("Pause", CONTROL), ("Resume", CONTROL), ("Stop", CONTROL), ("Rejoin", CONTROL),
    ("Skip task", INTERRUPTS), ("Screenshot", OBSERVE), ("Refresh", OBSERVE),
])
def test_each_button_needs_its_commands_permission(bot, label, setting):
    bot.settings[setting] = "2"
    bot.run.value = 2
    refused = bot.press(label)
    assert "do not have permission" in refused.response.send_message.await_args.args[0]
    refused.response.edit_message.assert_not_awaited()
    assert bot.run.value == 2 and bot.slot.value == INTERRUPT_NONE


def test_prefix_mode_names_the_commands_to_use_instead_of_buttons(monkeypatch):
    """The only mode discord.py 1.x has, so this must run there too."""
    bots, sent = [], []
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: {CONTROL: "1"})
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))

    async def send(content=None, *, embed=None, file=None, files=None):  # discord.py 1.x takes no view
        sent.append((content, embed))

    async def type_both():
        discordBot.discordBot("offline", run=SimpleNamespace(value=3), status=SimpleNamespace(value=""), skipTask=None, command_style="prefix")
        context = SimpleNamespace(author=SimpleNamespace(id=1), channel=SimpleNamespace(id=2), guild=None, bot=bots[0], message=None, send=send)
        for name in ("panel", "help"):
            await bots[0].get_command(name).callback(context)
    asyncio.run(type_both())

    (said, status), (_, help_embed) = sent
    assert "buttons can't be used" in said and status.title == "📊 Macro Status"
    for name in ("start", "pause", "resume", "stop", "skip", "rejoin", "screenshot"):
        assert f"`fuzz!{name}`" in said and bots[0].get_command(name)
    assert "`fuzz!panel` - Its buttons need slash commands" in help_embed.fields[0].value
    assert all(len(field.value) <= 1024 for field in help_embed.fields)
