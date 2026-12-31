"""What /runtask and /gather accept, and what they hand to the running macro."""
import asyncio
import inspect
import math
import time
from queue import Queue
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from modules.controls.sleep import INTERRUPT_NONE, INTERRUPT_RUN_TASK
from modules.discord_bot import discordBot
from modules.macro.game_data import mergedCollectData
from modules.misc import settingsManager, task_requests

SETTINGS = {"gifted_vicious": False, "stick_bug_amulet": 0, "icicles_beequip": 0,
            "discord_permission_task_interrupt_ids": "1"}


@pytest.fixture(params=["slash", "prefix"])
def bot(request, tmp_path, monkeypatch):
    """The bot's commands, with the timers in a temporary folder. No connection is made."""
    settings = dict(SETTINGS)
    timings = {}
    monkeypatch.setattr(settingsManager, "readSettingsFile", lambda _path: timings)
    monkeypatch.setattr(settingsManager, "loadFields", lambda: {"pine tree": {}, "rose": {}})
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: settings)
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    bots = []
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    commands, slot, run = Queue(), SimpleNamespace(value=INTERRUPT_NONE), SimpleNamespace(value=2)
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=slot,
                          planter_command_queue=commands, command_style=request.param)

    def say(name, *args):
        send = AsyncMock()
        if request.param == "prefix":
            ctx = SimpleNamespace(author=SimpleNamespace(id=1), channel=SimpleNamespace(id=1), guild=None, bot=bots[0], message=None, send=send)
            command = bots[0].get_command(name)
            # discord.py passes the last text parameter by its name
            named = {name: arg for (name, param), arg in zip(list(inspect.signature(command.callback).parameters.items())[1:], args)
                     if param.kind == param.KEYWORD_ONLY}
            asyncio.run(command.callback(ctx, *args[:len(args) - len(named)], **named))
        else:
            response = SimpleNamespace(send_message=send, is_done=lambda: False)
            asyncio.run(bots[0].tree.get_command(name).callback(SimpleNamespace(user=SimpleNamespace(id=1), response=response), *args))
        return send.await_args.args[0]

    return SimpleNamespace(say=say, commands=commands, slot=slot, run=run, settings=settings, timings=timings)


def test_every_task_offered_is_one_the_macro_can_run():
    for task in task_requests.requestable_tasks({**SETTINGS, "beesmas_override": True}):
        kind, _, name = task.partition("_")
        assert task == "ant_challenge" or kind == "kill" or name in mergedCollectData or name == "sticker_printer"
        assert task_requests.find_task(task, {**SETTINGS, "beesmas_override": True}) == task
    assert "collect_wreath" not in task_requests.requestable_tasks({**SETTINGS, "beesmas_override": True})


@pytest.mark.parametrize("text, task", [
    ("Wealth Clock", "collect_wealth_clock"), ("collect_wealth_clock", "collect_wealth_clock"),
    ("Kill: King Beetle", "kill_king_beetle"), (" ladybug ", "kill_ladybug"), ("ant challenge", "ant_challenge"),
    ("rhino beetle", "kill_rhinobeetle"), ("Kill: Rhinobeetle", "kill_rhinobeetle"),
    ("challenge", None), ("planters", None), ("", None),
])
def test_a_task_is_found_by_its_name(text, task):
    assert task_requests.find_task(text, SETTINGS) == task


def test_a_mob_is_back_when_one_of_its_chosen_fields_is(monkeypatch):
    timings = {"ladybug_mushroom": 1000, "ladybug_strawberry": 500, "ladybug_clover": 100, "king_beetle": 1000}
    monkeypatch.setattr(settingsManager, "readSettingsFile", lambda _path: timings)
    assert task_requests.mob_back_at("kill_ladybug", SETTINGS) == 100 + 300
    assert task_requests.mob_back_at("kill_ladybug", {**SETTINGS, "ladybug_fields": ["mushroom", "strawberry"]}) == 500 + 300
    assert task_requests.mob_back_at("kill_king_beetle", {**SETTINGS, "gifted_vicious": True}) == pytest.approx(1000 + 0.85 * 86400)
    assert task_requests.mob_back_at("kill_werewolf", SETTINGS) == 3600
    assert task_requests.mob_back_at("collect_wealth_clock", SETTINGS) == 0
    timings["king_beetle"] = "soon"  # the macro takes a time it can't read as long ago
    assert task_requests.mob_back_at("kill_king_beetle", SETTINGS) == 86400


def test_runtask_queues_the_task_and_interrupts(bot):
    assert "Running Collect: Wealth Clock" in bot.say("runtask", "wealth clock")
    assert bot.commands.get_nowait() == {"action": "task", "task": "collect_wealth_clock"}
    assert bot.slot.value == INTERRUPT_RUN_TASK


def test_gather_takes_any_field_and_an_optional_time(bot):
    assert "Gathering in Pine Tree for 30 minutes" in bot.say("gather", "pine_tree", "30")
    assert bot.commands.get_nowait() == {"action": "gather", "field": "pine tree", "minutes": 30}
    assert bot.slot.value == INTERRUPT_RUN_TASK
    assert "Gathering in Rose. " in bot.say("gather", "Rose")
    assert bot.commands.get_nowait() == {"action": "gather", "field": "rose", "minutes": None}
    assert "until you skip it" in bot.say("gather", "rose", "Infinite")
    assert bot.commands.get_nowait() == {"action": "gather", "field": "rose", "minutes": math.inf}
    # how "fuzz!gather pine tree ..." is split
    for rest, minutes in (("tree", None), ("tree 30", 30), ("tree infinite", math.inf)):
        bot.say("gather", "pine", rest)
        assert bot.commands.get_nowait() == {"action": "gather", "field": "pine tree", "minutes": minutes}


@pytest.mark.parametrize("command, reply", [
    (("runtask", "planters"), "can't be run on request"), (("runtask", "ladybug"), "not back yet"),
    (("gather", "moon"), "not found"), (("gather", "rose", "0"), "from 1 to 180"), (("gather", "rose", "181"), "from 1 to 180"),
    (("gather", "rose", "-5"), "from 1 to 180"), (("gather", "rose", "soon"), "from 1 to 180"),
])
def test_a_refused_request_leaves_the_current_task_alone(bot, command, reply):
    bot.timings.update({f"ladybug_{field}": time.time() for field in ("strawberry", "mushroom", "clover")})
    assert reply in bot.say(*command)
    assert bot.commands.empty() and bot.slot.value == INTERRUPT_NONE


@pytest.mark.parametrize("state", [0, 1, 3, 4, 6])
def test_requests_need_a_running_macro(bot, state):
    bot.run.value = state
    for command in (("runtask", "wealth clock"), ("gather", "rose")):
        assert "Macro is not running" in bot.say(*command)
    assert bot.commands.empty() and bot.slot.value == INTERRUPT_NONE


def test_discord_gets_at_most_25_suggestions(monkeypatch, bot):
    bot.settings["beesmas_override"] = True
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda app, token: bots.append(app))
    bots = []
    discordBot.discordBot("offline", run=bot.run, status=SimpleNamespace(value=""), skipTask=None)
    suggest = bots[0].tree.get_command("runtask")._params["task"].autocomplete
    assert len(asyncio.run(suggest(None, ""))) == 25
    assert [choice.value for choice in asyncio.run(suggest(None, "Rhino Beetle"))] == ["kill_rhinobeetle"]


@pytest.mark.parametrize("mode, reply", [("alt", "Alt mode"), ("night", "hops servers")])
def test_requests_are_refused_in_modes_that_only_do_one_thing(bot, mode, reply):
    bot.settings["macro_mode"] = mode
    assert reply in bot.say("runtask", "wealth clock")
    assert bot.commands.empty() and bot.slot.value == INTERRUPT_NONE
