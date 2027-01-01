"""/enabletask and /disabletask, and the age of a ?materials request on discord.py 1.x."""
import asyncio
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from modules.misc import settingsManager
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS, DEFAULT_PROFILE_SETTINGS
from test_discordBot import botWithoutLogin, discord_app, profile  # noqa: F401


def save(**settings):
    from modules.discord_bot import discordBot

    settingsManager.saveDictProfileSettings(settings)
    discordBot.clear_settings_cache()


def reply(app, command, task):
    return app.command(command, task).send_message.await_args.args[0]


def saved(key):
    return settingsManager.loadAllSettings()[key]


@pytest.mark.parametrize("typed, setting", [
    ("kill_ladybug", "ladybug"),
    ("Kill: Ladybug", "ladybug"),
    ("ladybug", "ladybug"),
    ("wealth clock", "wealth_clock"),
    ("black bear", "black_bear_quest"),
    ("badge_spider", "spider_badge"),
    ("sprouts", "sprouts_enable"),
    ("sticker sprout", "sticker_sprout_watch"),
    ("Blender", "blender_enable"),
    ("auto field boost", "Auto_Field_Boost"),
])
def test_a_task_is_switched_on_and_off(discord_app, typed, setting):  # noqa: F811
    save(**{setting: False})
    assert "Turned on" in reply(discord_app, "enabletask", typed)
    assert saved(setting) is True
    assert discord_app.updateGUI.value == 1
    assert "already on" in reply(discord_app, "enabletask", typed)
    assert "Turned off" in reply(discord_app, "disabletask", typed)
    assert saved(setting) is False
    assert "already off" in reply(discord_app, "disabletask", typed)


def test_every_task_switch_is_the_one_the_macro_reads(discord_app):  # noqa: F811
    from modules.macro_loop import taskIsOn

    defaults = {**DEFAULT_GENERAL_SETTINGS, **DEFAULT_PROFILE_SETTINGS}
    tasks = [task for task in defaults["task_priority_order"] if not task.startswith("gather_")]
    assert len(tasks) > 60
    for task in tasks:
        for command, on in (("disabletask", False), ("enabletask", True), ("disabletask", False)):
            reply(discord_app, command, task)
            assert bool(taskIsOn(task, settingsManager.loadAllSettings(), {})) is on, (task, command)


def test_a_task_listed_twice_in_the_order_can_still_be_switched(discord_app):  # noqa: F811
    save(task_priority_order=["kill_ladybug", "kill_ladybug"], ladybug=False)
    assert "Turned on" in reply(discord_app, "enabletask", "ladybug")


@pytest.mark.parametrize("mode, expected", [(0, 1), (2, 2)])
def test_planters_keep_the_chosen_mode(discord_app, mode, expected):  # noqa: F811
    save(planters_mode=mode)
    reply(discord_app, "enabletask", "planters")
    assert saved("planters_mode") == expected
    reply(discord_app, "disabletask", "planters")
    assert saved("planters_mode") == 0


def test_each_gather_field_has_its_own_switch(discord_app):  # noqa: F811
    save(fields=["rose", "clover", "rose"], fields_enabled=[True, False])
    assert "more than one task" in reply(discord_app, "enabletask", "Gather: Rose")
    assert saved("fields_enabled")[:2] == [True, False]
    assert "Turned on" in reply(discord_app, "enabletask", "Gather: Rose (Gather Field 3)")
    assert saved("fields_enabled")[:3] == [True, False, True]
    assert "Turned off" in reply(discord_app, "disabletask", "slot:0")
    assert saved("fields_enabled")[:3] == [False, False, True]
    assert "Turned on" in reply(discord_app, "enabletask", "gather_clover")
    assert saved("fields_enabled")[:3] == [False, True, True]


@pytest.mark.parametrize("typed, expected", [
    ("spider", ("Kill: Spider", "Badge: Spider", "Gather: Spider")),
    ("cactus field", ("no task called",)),
    ("gather_cactus", ("no task called", "gather list")),
    (" ", ("no task called",)),
])
def test_an_unclear_or_unknown_name_changes_nothing(discord_app, typed, expected):  # noqa: F811
    save(fields=["spider", "clover"], fields_enabled=[False, False])
    before = settingsManager.loadAllSettings()
    text = reply(discord_app, "enabletask", typed)
    assert all(part in text for part in expected)
    assert settingsManager.loadAllSettings() == before


def test_a_failed_save_is_reported(discord_app, monkeypatch):  # noqa: F811
    save(ladybug=False)

    def fail(*_args):
        raise OSError("disk full")
    monkeypatch.setattr(settingsManager, "saveDictProfileSettings", fail)
    assert "❌ Could not turn on Kill: Ladybug" in reply(discord_app, "enabletask", "ladybug")


def test_two_gather_switches_at_once_are_both_kept(discord_app, monkeypatch):  # noqa: F811
    save(fields=["rose", "clover"], fields_enabled=[False, False])
    write, queued = settingsManager.saveDictProfileSettings, threading.Barrier(2, timeout=10)

    def write_once_both_are_queued(*args):
        queued.wait()
        write(*args)
    monkeypatch.setattr(settingsManager, "saveDictProfileSettings", write_once_both_are_queued)

    async def both(interaction):
        switch = discord_app.tree.get_command("enabletask").callback
        await asyncio.gather(switch(interaction, "slot:0"), switch(interaction, "slot:1"))
    assert discord_app.interact(both).send_message.await_count == 2
    assert saved("fields_enabled")[:2] == [True, True]


@pytest.mark.parametrize("task, setting", [("ladybug", "ladybug"), ("slot:0", "fields_enabled")])
def test_a_preset_change_before_the_save_leaves_the_new_preset_alone(discord_app, monkeypatch, task, setting):  # noqa: F811
    save(fields=["rose"], fields_enabled=[False], ladybug=False)
    assert settingsManager.createItem("preset", "other")[0]
    write = settingsManager.saveDictProfileSettings

    def swap_first(*args):
        monkeypatch.setattr(settingsManager, "presetName", "other")
        before.append(saved(setting))
        write(*args)
    before = []
    monkeypatch.setattr(settingsManager, "saveDictProfileSettings", swap_first)
    assert "❌ Could not turn on" in reply(discord_app, "enabletask", task)
    assert [saved(setting)] == before


def test_a_panel_shows_the_new_preset_after_a_refused_change(discord_app, monkeypatch):  # noqa: F811
    """It kept showing the old preset's switches, so the next click saved them to the new one."""
    save(polar_bear_quest=False, black_bear_quest=False)
    assert settingsManager.createItem("preset", "other")[0]
    settingsManager._getMacroProfileStore().apply_changes(settingsManager.Selection("other", "test"), "profile", {"black_bear_quest": True})
    home = discord_app.command("settings").send_message.await_args.kwargs["view"]
    quests = discord_app.choose(home, "Choose a settings category", "quests")
    # the app switched the preset, and the bot reads the new name with the settings
    monkeypatch.setattr(settingsManager, "loadCurrentProfile", lambda: setattr(settingsManager, "presetName", "other"))
    quests = discord_app.choose(quests, "Select enabled quests", "polar_bear_quest")
    select = next(item for item in quests.children if getattr(item, "placeholder", None) == "Select enabled quests")
    assert {option.value for option in select.options if option.default} == {"black_bear_quest"}


def test_suggestions_are_the_tasks_that_can_change(discord_app):  # noqa: F811
    save(fields=["rose", "rose"], fields_enabled=[True, False], ladybug=True, mantis=False)

    def suggest(command, text):
        choices = asyncio.run(discord_app.tree.get_command(command)._params["task"].autocomplete(None, text))
        assert len(choices) <= 25
        return [(choice.name, choice.value) for choice in choices]
    assert suggest("enabletask", "gather") == [("Gather: Rose (Gather Field 2)", "slot:1")]
    assert suggest("disabletask", "gather") == [("Gather: Rose (Gather Field 1)", "slot:0")]
    assert suggest("disabletask", "LADYBUG") == [("Kill: Ladybug", "kill_ladybug")]
    assert suggest("enabletask", "ladybug") == []
    assert suggest("enabletask", "mantis") == [("Kill: Mantis", "kill_mantis")]


def test_the_prefix_commands_and_their_help(profile, monkeypatch):  # noqa: F811
    save(wealth_clock=False)
    settingsManager.saveGeneralSetting("discord_permission_configuration_ids", "1")  # blank is the bot's owner only
    bot = botWithoutLogin(monkeypatch, command_style="prefix")
    sent = []

    async def send(content=None, **kwargs):
        sent.append(kwargs.get("embed") or content)
    ctx = SimpleNamespace(author=SimpleNamespace(id=1), channel=SimpleNamespace(id=2), guild=None, bot=bot, message=None, send=send)
    for name, state in (("enabletask", True), ("disabletask", False)):
        # keyword-only is how discord.py hands over the rest of the message, spaces included
        assert bot.get_command(name).clean_params["task"].kind.name == "KEYWORD_ONLY"
        asyncio.run(bot.get_command(name).callback(ctx, task="wealth clock"))
        assert saved("wealth_clock") is state
    asyncio.run(bot.get_command("help").callback(ctx))
    embed = sent[-1]
    assert "`fuzz!enabletask <task>`" in str([field.value for field in embed.fields])
    assert max(len(field.value) for field in embed.fields) <= 1024 and len(embed) <= 6000


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the timezone can't be changed on Windows")
@pytest.mark.parametrize("aware", [True, False], ids=["discord.py 2", "discord.py 1"])
def test_a_materials_request_is_not_aged_by_the_local_timezone(profile, monkeypatch, aware):  # noqa: F811
    from modules.discord_bot import discordBot

    bots, requests = [], []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    monkeypatch.setattr(discordBot, "record_material_request", lambda _settings, _webhook, created: requests.append(created))
    discordBot.discordBot("offline", run=SimpleNamespace(value=2), status=SimpleNamespace(value=""), skipTask=None,
                          updateGUI=SimpleNamespace(value=0), standby_state=SimpleNamespace(active=False))
    sent = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
    message = SimpleNamespace(content="?materials", webhook_id=5, author=SimpleNamespace(id=5, bot=True),
                              created_at=sent if aware else sent.replace(tzinfo=None), channel=SimpleNamespace(send=AsyncMock()))
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", "America/New_York")
            time.tzset()
            asyncio.run(bots[0].on_message(message))
    finally:
        time.tzset()
    assert requests == [sent.timestamp()]
