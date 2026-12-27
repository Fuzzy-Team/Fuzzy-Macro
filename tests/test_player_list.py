import asyncio
import os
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

    def press(kind="key"):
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


def test_no_key_is_pressed_once_the_macro_has_moved_on(game):
    message, images = player_list.capturePlayerList(lambda: False)
    assert images == [] and "again" in message and game["presses"] == 0


@pytest.mark.parametrize("failure", [False, OSError("display gone")])
def test_a_list_that_cannot_be_put_back_is_reported(game, monkeypatch, failure):
    press = player_list._pressTab

    def blocked(kind="key"):
        if kind == "cleanup":
            if failure:
                raise failure
            return False
        return press()

    monkeypatch.setattr(player_list, "_pressTab", blocked)
    message, images = player_list.capturePlayerList()
    assert images == [SHOWN] and "could not be put back" in message


def test_each_waiting_channel_is_taken_once():
    requests = queue.Queue()
    for channel in (11, 22, 11):
        requests.put(channel)
    assert player_list.takeRequests(requests) == [11, 22]
    assert player_list.takeRequests(requests) == []


@pytest.mark.parametrize("state, word", [(3, "stopped"), (6, "paused")])
def test_a_request_the_macro_never_took_is_answered(state, word):
    from modules.discord_bot import discordBot

    requests, channel = queue.Queue(), AsyncMock()
    bot = SimpleNamespace(get_channel=lambda channel_id: channel, fetch_channel=AsyncMock())
    requests.put(11)
    asyncio.run(discordBot.answer_unserved_player_requests(bot, requests, 2))
    assert not requests.empty() and not channel.send.await_count
    asyncio.run(discordBot.answer_unserved_player_requests(bot, requests, state))
    assert requests.empty() and word in channel.send.await_args.args[0]


def test_a_reply_goes_to_the_asking_channel_without_any_notification_route(tmp_path):
    from modules.logging import log

    messages = queue.Queue()
    picture = tmp_path / "playerList1.png"
    picture.write_bytes(b"png")
    logger = log.log(queue.Queue(), False, None, False, hourlyReportOnly=True, discordMessageQueue=messages)
    logger.replyToChannel(11, "Player list", "bright green", imagePath=str(picture))
    sent = messages.get_nowait()
    assert sent["channel_id"] == "11" and sent["desc"] == "Player list"
    assert sent["_temporaryImage"] != str(picture)
    with open(sent["imagePath"], "rb") as handle:
        assert handle.read() == b"png"
    os.remove(sent["imagePath"])


@pytest.fixture
def players_command(monkeypatch):
    """Run the real /players command in the given macro state and return (replies, queued channels)."""
    from modules.discord_bot import discordBot

    bots = []
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))

    def reply(state, during=None):
        run, requests = SimpleNamespace(value=state), queue.Queue()
        # during: the state the macro moves to while the command is checking for Roblox
        if during is not None:
            monkeypatch.setattr(appManager, "isAppOpen", lambda app: setattr(run, "value", during) or True)
        discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None,
                              player_list_queue=requests)
        response, followup = AsyncMock(), AsyncMock()
        asyncio.run(bots[-1].tree.get_command("players").callback(SimpleNamespace(response=response, followup=followup, channel_id=11)))
        sent = [(call.args[0], len(call.kwargs.get("files", []))) for call in
                response.send_message.await_args_list + followup.send.await_args_list]
        return sent, list(requests.queue)

    return reply


def test_a_running_macro_queues_the_request_and_nothing_is_pressed(game, players_command):
    sent, queued = players_command(2)
    assert queued == [11] and "between" in sent[0][0]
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


@pytest.mark.parametrize("before, during, queued, text", [
    (2, 3, [], "Macro is stopped"), (3, 2, [11], "between"), (2, 4, [], "reconnecting"), (6, 2, [11], "between"),
])
def test_the_state_is_read_again_after_waiting(game, players_command, before, during, queued, text):
    sent, requests = players_command(before, during)
    assert requests == queued and text in sent[0][0]
