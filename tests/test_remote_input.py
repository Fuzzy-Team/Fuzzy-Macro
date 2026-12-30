"""Discord commands that press keys or click in Roblox from the bot process."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from modules.controls import sleep
from modules.discord_bot import discordBot
from modules.macro import inventory
from modules.misc import appManager
from modules.screen import virtual_display
from modules.submacros import player_list


@pytest.fixture
def bot(monkeypatch):
    """The bot with a stopped macro and what it was asked to press. No connection is made."""
    bots, pressed = [], []
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    run, remote = SimpleNamespace(value=3), SimpleNamespace(toolRunning=False)
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None, remote_state=remote)

    def press_slot(_settings, slot, _press):
        pressed.append(slot)
        return True
    monkeypatch.setattr(discordBot.hotbar_limit, "press", press_slot)
    monkeypatch.setattr(discordBot, "_set_shift_lock_mode", lambda mode: pressed.append(mode) or "done")
    monkeypatch.setattr(discordBot.settingsManager, "loadUserLiteral", lambda _name: {})
    monkeypatch.setattr(discordBot.settingsManager, "saveUserLiteral", lambda *_args: pressed.append("saved"))
    monkeypatch.setattr(discordBot.time, "sleep", lambda _seconds: None)

    def reply(name, *args):
        response, followup = AsyncMock(), AsyncMock()
        response.is_done = lambda: True
        asyncio.run(bots[0].tree.get_command(name).callback(SimpleNamespace(response=response, followup=followup), *args))
        return (response.send_message.await_args_list + followup.send.await_args_list)[-1].args[0]
    return SimpleNamespace(reply=reply, pressed=pressed, run=run, remote=remote)


@pytest.mark.parametrize("command", [("usehotbar", 3), ("shiftlock", "toggle")], ids=["hotbar", "shift lock"])
@pytest.mark.parametrize("is_open, in_front, said", [
    (False, False, "isn't open"), (True, False, "to the front"), (True, True, None),
], ids=["closed", "behind", "in front"])
@pytest.mark.parametrize("display", [False, True], ids=["", "virtual display"])
def test_a_key_is_only_pressed_when_it_reaches_roblox(bot, monkeypatch, command, is_open, in_front, said, display):
    """The key went to whatever app was in front, and the reply said it worked. Only the macro's own process can
    count on the virtual display for that."""
    monkeypatch.setattr(appManager, "isAppOpen", lambda _app: is_open)
    monkeypatch.setattr(player_list, "_robloxHasFocus", lambda: in_front)
    monkeypatch.setattr(appManager, "openApp", lambda _app: None)
    monkeypatch.setattr(virtual_display, "active", lambda: display)
    reply = bot.reply(*command)
    if said:
        assert said in reply and "❌" in reply and bot.pressed == []
    else:
        assert "❌" not in reply and bot.pressed


@pytest.mark.parametrize("mode", ["toggle", "on"])
def test_shift_is_not_pressed_when_roblox_lost_the_front_during_the_check(monkeypatch, mode):
    from modules.controls.keyboard import keyboard
    front, pressed = [True], []
    monkeypatch.setattr(appManager, "isAppOpen", lambda _app: True)
    monkeypatch.setattr(appManager, "openApp", lambda _app: None)
    monkeypatch.setattr(player_list, "_robloxHasFocus", lambda: front[0])
    monkeypatch.setattr(discordBot, "_detect_shift_lock_state_with_retries", lambda: front.__setitem__(0, False))
    monkeypatch.setattr(discordBot.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(keyboard, "pagPress", lambda *args, **_kwargs: pressed.append(args))
    assert "to the front" in discordBot._set_shift_lock_mode(mode) and pressed == []


def test_a_shift_that_was_pressed_is_not_denied(monkeypatch):
    from modules.controls.keyboard import keyboard
    pressed = []
    monkeypatch.setattr(discordBot, "_keys_would_miss_roblox", lambda: "so no key was pressed" if pressed else None)
    monkeypatch.setattr(discordBot, "_detect_shift_lock_state_with_retries", lambda: None)
    monkeypatch.setattr(discordBot.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(keyboard, "pagPress", lambda *args, **_kwargs: pressed.append(args))
    assert "Pressed Shift once" in discordBot._set_shift_lock_mode("on") and len(pressed) == 1


def test_finditem_waits_for_the_macro_while_the_virtual_display_is_on(bot, monkeypatch):
    monkeypatch.setattr(virtual_display, "active", lambda: True)
    monkeypatch.setattr(inventory, "findItemWithoutMacro", lambda *_args: pytest.fail("searched"))
    bot.run.value = 6
    assert "virtual display" in bot.reply("finditem", "Cog")


def test_finditem_does_not_share_the_mouse_with_a_tool(bot, monkeypatch):
    searched = []
    monkeypatch.setattr(inventory, "findItemWithoutMacro", lambda *args: searched.append(args) or ("Not found", None))
    bot.remote.toolRunning = True
    assert "tool is running" in bot.reply("finditem", "Cog") and not searched
    bot.remote.toolRunning = False
    assert "Not found" in bot.reply("finditem", "Cog")
    allowed = searched[0][2]
    assert allowed()
    bot.remote.toolRunning = True
    assert not allowed()
    bot.remote.toolRunning, bot.run.value = False, 1
    assert not allowed()


@pytest.mark.parametrize("roblox_open", [True, False])
def test_a_search_ends_when_the_macro_starts(monkeypatch, roblox_open):
    from modules.macro import core

    running, seen = [True], []

    class Host:
        def __init__(self, *_args, **_kwargs):
            pass

        def setRobloxWindowInfo(self):
            pass

        def rejoin(self, *_args, **_kwargs):
            running[0] = False
            return not sleep.is_stopped()

        def findItemReport(self, _query):
            seen.append(self.checkPauseAndWait())
            running[0] = False
            seen.append(self.checkPauseAndWait())
            return "Could not find it", None

    monkeypatch.setattr(core, "macro", Host)
    monkeypatch.setattr(appManager, "isAppOpen", lambda _app: roblox_open)
    monkeypatch.setattr(appManager, "openApp", lambda _app: None)
    monkeypatch.setattr(inventory.raw_time, "sleep", lambda _seconds: None)
    message, image = inventory.findItemWithoutMacro("Cog", None, lambda: running[0])
    assert "search ended" in message and image is None
    assert seen == ([False, True] if roblox_open else [])
    assert sleep._run_state is None  # the bot's other commands don't look stopped afterwards
