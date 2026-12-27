import asyncio
import queue
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from modules.misc import appManager
from modules.screen import screenshot
from modules.submacros import player_list

HIDDEN = Image.new("RGB", (100, 100), "black")
SHOWN = Image.new("RGB", (100, 100), "white")


@pytest.fixture
def game(monkeypatch):
    """A Roblox whose player list is only the state Tab flips."""
    state = {"open": False, "presses": 0}

    def press():
        state["open"] = not state["open"]
        state["presses"] += 1
        return True

    monkeypatch.setattr(appManager, "isAppOpen", lambda app: True)
    monkeypatch.setattr(player_list, "_focusRoblox", lambda: True)
    monkeypatch.setattr(player_list, "_pressTab", press)
    monkeypatch.setattr(screenshot, "screenshotRobloxWindow", lambda: SHOWN if state["open"] else HIDDEN)
    monkeypatch.setattr(player_list, "_textAmount", lambda image: 40 if image is SHOWN else 0)
    return state


@pytest.mark.parametrize("wasOpen", [False, True])
def test_the_picture_has_the_list_and_the_list_ends_as_it_was(game, wasOpen):
    game["open"] = wasOpen
    assert player_list.capturePlayerList() == ("Player list", [SHOWN])
    assert game["open"] is wasOpen and game["presses"] == 2


def test_both_pictures_are_sent_when_the_text_does_not_tell_them_apart(game, monkeypatch):
    monkeypatch.setattr(player_list, "_textAmount", lambda image: 3)
    message, images = player_list.capturePlayerList()
    assert images == [HIDDEN, SHOWN] and "both" in message


def test_the_list_is_put_back_when_the_second_capture_fails(game, monkeypatch):
    captures = iter([HIDDEN])
    monkeypatch.setattr(screenshot, "screenshotRobloxWindow", lambda: next(captures))
    with pytest.raises(StopIteration):
        player_list.capturePlayerList()
    assert game["open"] is False


@pytest.mark.parametrize("isOpen, focused", [(False, True), (True, False)])
def test_no_key_is_pressed_without_roblox_in_front(game, monkeypatch, isOpen, focused):
    monkeypatch.setattr(appManager, "isAppOpen", lambda app: isOpen)
    monkeypatch.setattr(player_list, "_focusRoblox", lambda: focused)
    message, images = player_list.capturePlayerList()
    assert images == [] and message and game["presses"] == 0


def test_taking_players_requests_leaves_other_commands_queued():
    commands = queue.Queue()
    for action in ("collect", "players", "finditem", "players"):
        commands.put({"action": action})
    assert player_list.takeRequests(commands) is True
    assert [commands.get()["action"] for _ in range(commands.qsize())] == ["collect", "finditem"]
    assert player_list.takeRequests(commands) is False


@pytest.fixture
def players_command(monkeypatch):
    """Run the real /players command in the given macro state and return (replies, queued commands)."""
    from modules.discord_bot import discordBot

    bots = []
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))

    def reply(state):
        run, commands = SimpleNamespace(value=state), queue.Queue()
        discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None,
                              planter_command_queue=commands)
        response, followup = AsyncMock(), AsyncMock()
        asyncio.run(bots[-1].tree.get_command("players").callback(SimpleNamespace(response=response, followup=followup)))
        sent = [(call.args[0], len(call.kwargs.get("files", []))) for call in
                response.send_message.await_args_list + followup.send.await_args_list]
        return sent, list(commands.queue)

    return reply


def test_a_running_macro_queues_the_request_and_nothing_is_pressed(game, players_command):
    sent, queued = players_command(2)
    assert queued == [{"action": "players"}] and "between" in sent[0][0]
    assert game["presses"] == 0


@pytest.mark.parametrize("state, word", [(3, "stopped"), (6, "paused")])
def test_a_stopped_or_paused_macro_answers_with_the_picture(game, players_command, state, word):
    sent, queued = players_command(state)
    assert sent == [(f"Macro is {word}. Player list", 1)] and queued == []


@pytest.mark.parametrize("state", [2, 3, 6])
def test_a_closed_roblox_gets_a_clear_answer_and_nothing_is_queued(game, players_command, monkeypatch, state):
    monkeypatch.setattr(appManager, "isAppOpen", lambda app: False)
    sent, queued = players_command(state)
    assert "isn't open" in sent[0][0] and queued == [] and game["presses"] == 0
