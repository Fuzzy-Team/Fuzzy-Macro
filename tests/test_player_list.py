import asyncio
import os
import queue
import sys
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
    """A Roblox whose menu is only the state Esc flips."""
    state = {"open": False, "presses": 0}

    def press(kind="key", allowed=None):
        if allowed and not allowed():
            return False
        state["open"] = not state["open"]
        state["presses"] += 1
        return True

    monkeypatch.setattr(appManager, "isAppOpen", lambda app: True)
    monkeypatch.setattr(player_list, "_focusRoblox", lambda: True)
    monkeypatch.setattr(player_list, "_inFront", lambda: True)
    monkeypatch.setattr(player_list, "_windowVisible", lambda: True)
    monkeypatch.setattr(player_list, "_pressEsc", press)
    monkeypatch.setattr(screenshot, "screenshotRobloxWindow", lambda: SHOWN if state["open"] else HIDDEN)
    monkeypatch.setattr(player_list, "_menuOpen", lambda image: image is SHOWN)
    monkeypatch.setattr(player_list, "_showsPlayers", lambda image: image is SHOWN)
    return state


def test_the_menu_is_opened_for_the_picture_and_closed_again(game):
    assert player_list.capturePlayerList() == ("Player list", [SHOWN])
    assert game["open"] is False and game["presses"] == 2


@pytest.mark.parametrize("players, images", [(True, [SHOWN]), (False, [])])
def test_a_menu_that_was_already_open_is_left_alone(game, monkeypatch, players, images):
    game["open"] = True
    monkeypatch.setattr(player_list, "_menuOpen", lambda image: True)
    monkeypatch.setattr(player_list, "_showsPlayers", lambda image: players)
    message, sent = player_list.capturePlayerList()
    assert sent == images and message and game["open"] and game["presses"] == 0


def test_an_esc_that_was_swallowed_does_not_leave_the_menu_open(game, monkeypatch):
    press, calls = player_list._pressEsc, []

    def swallowFirst(kind="key", allowed=None):
        calls.append(kind)
        return True if len(calls) == 1 else press(kind, allowed)

    monkeypatch.setattr(player_list, "_pressEsc", swallowFirst)
    message, images = player_list.capturePlayerList()
    assert game["open"] is False and calls == ["key", "cleanup", "cleanup"]
    assert images == [HIDDEN] and message.startswith("Could not confirm")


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
    press = player_list._pressEsc

    def blocked(kind="key", allowed=None):
        if kind == "cleanup":
            if failure:
                raise failure
            return False
        return press(kind, allowed)

    monkeypatch.setattr(player_list, "_pressEsc", blocked)
    message, images = player_list.capturePlayerList()
    assert images == [SHOWN] and "menu closed" in message


@pytest.mark.parametrize("front, presses", [
    ([False], 0), ([True, False], 0),  # before and during the first capture
    ([True, True, False, True, True], 2), ([True, True, True, False, True, True], 2),  # before and during the second
])
def test_a_picture_taken_without_roblox_in_front_is_never_sent(game, monkeypatch, front, presses):
    answers = iter(front)
    monkeypatch.setattr(player_list, "_inFront", lambda: next(answers))
    message, images = player_list.capturePlayerList()
    assert images == [] and "sent" in message
    assert game["presses"] == presses and game["open"] is False


@pytest.mark.parametrize("visible, presses", [
    ([False], 0), ([True, False], 0), ([True, True, False], 0),
    ([True, True, True, False, True, True], 2), ([True, True, True, True, False, True, True], 2),
])
def test_the_desktop_is_never_sent_when_the_window_is_hidden(game, monkeypatch, visible, presses):
    answers = iter(visible)
    monkeypatch.setattr(player_list, "_windowVisible", lambda: next(answers))
    message, images = player_list.capturePlayerList()
    assert images == [] and "sent" in message
    assert game["presses"] == presses and game["open"] is False


def test_a_missing_window_is_not_mistaken_for_a_fullscreen_one(monkeypatch):
    from modules.screen import virtual_display

    windows = []
    quartz = SimpleNamespace(
        CGWindowListCopyWindowInfo=lambda *_: windows, kCGWindowListExcludeDesktopElements=1,
        kCGWindowListOptionOnScreenOnly=2, kCGNullWindowID=0, kCGWindowOwnerName="owner", kCGWindowName="name")
    monkeypatch.setitem(sys.modules, "Quartz", quartz)
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    assert appManager.robloxWindowVisibleMac() is False
    windows.append({"owner": "Roblox", "name": "Roblox", "kCGWindowBounds": {"X": 1, "Y": 2, "Width": 800, "Height": 600}})
    assert appManager.robloxWindowVisibleMac() is True

    monkeypatch.setattr(appManager, "_robloxWindows", lambda: [7])
    monkeypatch.setattr(appManager, "_clientBounds", lambda _hwnd: (0, 0, 0, 0))  # minimised
    assert appManager.robloxWindowVisibleWin() is False


@pytest.mark.parametrize("display, again", [(False, "to get it now"), (True, "once the macro is running")])
def test_the_unserved_reply_says_when_the_command_will_work(monkeypatch, display, again):
    from modules.discord_bot import discordBot
    from modules.screen import virtual_display

    monkeypatch.setattr(virtual_display, "active", lambda: display)
    requests, channel = queue.Queue(), AsyncMock()
    requests.put(11)
    bot = SimpleNamespace(get_channel=lambda _id: channel)
    asyncio.run(discordBot.answer_unserved_player_requests(bot, requests, 6))
    assert again in channel.send.await_args.args[0]


def test_a_picture_that_could_not_be_copied_is_not_sent_by_its_shared_name(tmp_path, monkeypatch):
    from modules.logging import log

    picture = tmp_path / "playerList1.png"
    picture.write_bytes(b"png")
    monkeypatch.setattr(log.tempfile, "tempdir", str(tmp_path))

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(log.shutil, "copyfile", fail)
    messages = queue.Queue()
    log.log(queue.Queue(), False, None, False, discordMessageQueue=messages).replyToChannel(
        11, "Player list", "bright green", imagePath=str(picture))
    sent = messages.get_nowait()
    assert sent["imagePath"] is None and "again" in sent["desc"]
    assert list(tmp_path.iterdir()) == [picture]


def test_a_resume_while_roblox_is_being_focused_stops_the_first_press(monkeypatch):
    """The real _pressEsc and pagPress, with only the key backend replaced."""
    from modules.controls import keyboard

    paused, sent = [True], []
    monkeypatch.setattr(appManager, "isAppOpen", lambda app: True)
    monkeypatch.setattr(player_list, "_inFront", lambda: True)
    monkeypatch.setattr(player_list, "_windowVisible", lambda: True)
    monkeypatch.setattr(screenshot, "screenshotRobloxWindow", lambda: calls.append("capture") or HIDDEN)
    calls = []
    monkeypatch.setattr(keyboard, "keys", SimpleNamespace(
        press=lambda *a, **k: sent.append("press"), keyDown=lambda *a, **k: sent.append("down"), keyUp=lambda *a, **k: None))

    def focus():
        if calls:  # the macro resumes while the first press is focusing Roblox
            paused[0] = False
        return True

    monkeypatch.setattr(player_list, "_focusRoblox", focus)
    message, images = player_list.capturePlayerList(lambda: paused[0])
    assert images == [] and "again" in message and sent == []


@pytest.mark.parametrize("state, word", [(3, "stopped"), (6, "paused")])
def test_the_virtual_display_is_only_read_by_the_running_macro(game, players_command, monkeypatch, state, word):
    from modules.screen import virtual_display

    monkeypatch.setattr(virtual_display, "active", lambda: True)
    sent, queued = players_command(state)
    assert word in sent[0][0] and "virtual display" in sent[0][0] and sent[0][1] == 0
    assert queued == [] and game["presses"] == 0
    assert players_command(2)[1] == [11]


@pytest.mark.parametrize("broken", ["copy", "queue"])
def test_a_reply_that_cannot_be_sent_neither_raises_nor_leaves_a_copy(tmp_path, monkeypatch, broken):
    from modules.logging import log

    picture = tmp_path / "playerList1.png"
    picture.write_bytes(b"png")
    monkeypatch.setattr(log.tempfile, "tempdir", str(tmp_path))
    messages = queue.Queue()
    logger = log.log(queue.Queue(), False, None, False, discordMessageQueue=messages)

    def fail(*args, **kwargs):
        raise OSError("no room")

    if broken == "copy":
        monkeypatch.setattr(log.tempfile, "mkstemp", fail)
    else:
        monkeypatch.setattr(messages, "put", fail)
    logger.replyToChannel(11, "Player list", "bright green", imagePath=str(picture))
    assert list(tmp_path.iterdir()) == [picture]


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

    def reply(state, during=None, remote=None):
        run, requests = SimpleNamespace(value=state), queue.Queue()
        # during: the state the macro moves to while the command is checking for Roblox
        if during is not None:
            monkeypatch.setattr(appManager, "isAppOpen", lambda app: setattr(run, "value", during) or True)
        discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None,
                              player_list_queue=requests, remote_state=remote)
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


def test_the_menu_is_not_opened_while_a_tool_is_running(game, players_command):
    sent, queued = players_command(3, None, SimpleNamespace(toolRunning=True))
    assert "tool is running" in sent[0][0] and sent[0][1] == 0 and queued == []
    assert game["presses"] == 0


def test_a_tool_started_just_before_the_key_stops_it(game, players_command, monkeypatch):
    remote = SimpleNamespace(toolRunning=False)
    monkeypatch.setattr(player_list, "_focusRoblox", lambda: setattr(remote, "toolRunning", True) or True)
    sent, _ = players_command(3, None, remote)
    assert "again" in sent[0][0] and sent[0][1] == 0 and game["presses"] == 0
    remote.toolRunning = False
    monkeypatch.setattr(player_list, "_focusRoblox", lambda: True)
    assert players_command(3, None, remote)[0] == [("Macro is stopped. Player list", 1)]
