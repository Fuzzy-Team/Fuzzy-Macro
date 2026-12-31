"""Boost and Field mode's /tasklist must list the gathers the macro's own scheduler runs.

The macro decides a gather task with gather_session.gather_entries (any enabled slot for that
field), while the bot's task list used the first slot of the field and hid a task the macro ran.
"""
import asyncio
from types import SimpleNamespace

import pytest

from modules.discord_bot import discordBot
from modules.gather_session import gather_entries

NO_TASKS = "No enabled tasks found for the current configuration."
# Slot 1 is Rose (off), slot 2 is Rose again (on), slot 3 is Clover (on).
FIELD_SLOTS = {"fields": ["rose", "rose", "clover"], "fields_enabled": [False, True, True]}


def _register_bot(monkeypatch, command_style="slash"):
    """Register the real commands without opening a connection."""
    bots = []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class=None: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    status = SimpleNamespace(value="")
    discordBot.discordBot("offline", run=None, status=status, skipTask=None, command_style=command_style)
    return bots[0], status


def _reply(monkeypatch, settings, command_style="slash", current=""):
    """The embed the real /tasklist callback answers with, through slash or "fuzz!" commands."""
    bot, status = _register_bot(monkeypatch, command_style)
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: settings)
    status.value = current
    sent = []

    async def record(content=None, **kwargs):
        sent.append((content, kwargs))
        return SimpleNamespace()

    if command_style == "prefix":
        ctx = SimpleNamespace(author=SimpleNamespace(id=1), channel=SimpleNamespace(id=2), guild=None,
                              bot=bot, message=None, send=record)
        asyncio.run(bot.get_command("tasklist").callback(ctx))
    else:
        response = SimpleNamespace(send_message=record)
        asyncio.run(bot.tree.get_command("tasklist").callback(SimpleNamespace(response=response)))

    assert len(sent) == 1, sent
    content, kwargs = sent[0]
    assert kwargs.get("embed") is not None, content
    return kwargs["embed"]


def _fields(embed):
    return {field.name: field.value for field in embed.fields}


def test_boost_tasklist_lists_a_repeated_field_with_a_later_enabled_slot(monkeypatch):
    embed = _reply(monkeypatch, {
        "macro_mode": "boost",
        "task_priority_order": ["gather_rose"],
        "fields": ["rose", "rose"],
        "fields_enabled": [False, True],
    })

    assert embed.description == "⏭️ 1. Gather: Rose"
    assert _fields(embed) == {
        "Macro Mode": "Boost", "Enabled Tasks": "1", "Current": "None", "Next": "Gather: Rose",
    }


def test_boost_tasklist_lists_a_repeated_field_with_an_underscore_in_its_name(monkeypatch):
    embed = _reply(monkeypatch, {
        "macro_mode": "boost",
        "task_priority_order": ["gather_pine_tree"],
        "fields": ["pine tree", "pine tree"],
        "fields_enabled": [False, True],
    })

    assert embed.description == "⏭️ 1. Gather: Pine Tree"


def test_boost_tasklist_hides_a_repeated_field_with_no_enabled_slot(monkeypatch):
    embed = _reply(monkeypatch, {
        "macro_mode": "boost",
        "task_priority_order": ["gather_rose"],
        "fields": ["rose", "rose"],
        "fields_enabled": [False, False],
    })

    assert embed.description == NO_TASKS


def test_boost_tasklist_lists_one_entry_per_field_in_task_list_order(monkeypatch):
    embed = _reply(monkeypatch, {
        "macro_mode": "boost",
        "task_list": ["gather_clover", "gather_rose", "gather_pine_tree"],
        "fields": ["rose", "clover", "rose", "pine tree"],
        "fields_enabled": [True, True, True, True],
    })

    assert embed.description.splitlines() == [
        "⏭️ 1. Gather: Clover", "• 2. Gather: Rose", "• 3. Gather: Pine Tree",
    ]
    assert _fields(embed)["Enabled Tasks"] == "3"


def test_boost_tasklist_lists_only_the_task_types_boost_mode_runs(monkeypatch):
    embed = _reply(monkeypatch, {
        "macro_mode": "boost",
        "task_list": [
            "collect_wealth_clock", "kill_ladybug", "quest_science_bear", "planters", "blender",
            "collect_blue_booster", "collect_red_booster", "collect_mountain_booster",
            "auto_field_boost", "guiding_star_tap", "gather_rose",
        ],
        "fields": ["rose"],
        "fields_enabled": [True],
        "wealth_clock": True,
        "ladybug": True,
        "science_bear_quest": True,
        "planters_mode": 1,
        "blender_enable": True,
        "blue_booster": True,
        "red_booster": True,
        "mountain_booster": True,
        "Auto_Field_Boost": True,
        "guiding_star_tap": True,
    })

    assert embed.description.splitlines() == [
        "⏭️ 1. Collect: Blue Booster", "• 2. Collect: Red Booster", "• 3. Collect: Mountain Booster",
        "• 4. Auto Field Boost", "• 5. Guiding Star Tap", "• 6. Gather: Rose",
    ]


def test_boost_tasklist_matches_what_the_scheduler_gathers(monkeypatch):
    """Every gather task the macro's scheduler would run is listed, and no other gather task is."""
    settings = {
        "macro_mode": "boost",
        "task_list": ["gather_rose", "gather_clover", "gather_pine_tree", "gather_bamboo"],
        "fields": ["rose", "clover", "rose", "pine tree", "bamboo"],
        "fields_enabled": [False, False, True, True, False],
    }

    expected = [task_id for task_id in settings["task_list"]
                if gather_entries(settings, {}, task_id[7:].replace("_", " "))]
    embed = _reply(monkeypatch, settings)

    assert expected == ["gather_rose", "gather_pine_tree"]
    assert embed.description.splitlines() == ["⏭️ 1. Gather: Rose", "• 2. Gather: Pine Tree"]


def test_normal_mode_still_lists_a_repeated_field_with_a_later_enabled_slot(monkeypatch):
    embed = _reply(monkeypatch, {
        "macro_mode": "normal",
        "task_priority_order": ["gather_rose"],
        "fields": ["rose", "rose"],
        "fields_enabled": [False, True],
    })

    assert embed.description == "⏭️ 1. Gather: Rose"


def test_field_mode_lists_the_gathers_the_scheduler_selects_in_task_list_order(monkeypatch):
    """Field mode runs the task list's gathers, so a repeated field with a later slot on is one of them."""
    embed = _reply(monkeypatch, {"macro_mode": "field",
                                 "task_list": ["gather_clover", "gather_rose"], **FIELD_SLOTS})

    assert embed.description.splitlines() == ["⏭️ 1. Gather: Clover", "• 2. Gather: Rose"]


def test_field_mode_leaves_out_an_enabled_slot_that_is_not_in_the_task_list(monkeypatch):
    embed = _reply(monkeypatch, {"macro_mode": "field", "task_list": ["gather_rose"], **FIELD_SLOTS})

    assert embed.description == "⏭️ 1. Gather: Rose"


def test_field_mode_still_falls_back_to_slot_order_without_gather_tasks(monkeypatch):
    embed = _reply(monkeypatch, {"macro_mode": "field", "task_list": ["collect_wealth_clock"],
                                 "wealth_clock": True, **FIELD_SLOTS})

    assert embed.description.splitlines() == ["⏭️ 1. Gather: Rose", "• 2. Gather: Clover"]


def test_field_mode_hides_a_repeated_field_with_no_enabled_slot(monkeypatch):
    embed = _reply(monkeypatch, {
        "macro_mode": "field",
        "task_list": ["gather_rose"],
        "fields": ["rose", "rose"],
        "fields_enabled": [False, False],
    })

    assert embed.description == NO_TASKS


def test_prefix_and_slash_tasklist_show_the_same_tasks(monkeypatch):
    settings = {
        "macro_mode": "boost",
        "task_list": ["gather_rose", "gather_clover"],
        "fields": ["rose", "clover", "rose"],
        "fields_enabled": [False, True, True],
        "discord_permission_observation_ids": "1",
    }

    slash = _reply(monkeypatch, settings)
    prefix = _reply(monkeypatch, settings, command_style="prefix")

    assert slash.description == prefix.description == "⏭️ 1. Gather: Rose\n• 2. Gather: Clover"
    assert _fields(prefix) == _fields(slash)
