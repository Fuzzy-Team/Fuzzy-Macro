import queue

import pytest

import modules.logging.log as logModule
import modules.macro_loop as macro_loop
from modules.logging import app_log


@pytest.fixture
def appQueue():
    messages = queue.Queue()
    yield messages
    app_log.setQueue(None)


def test_a_message_for_the_user_skips_discord_and_the_terminal(appQueue, capsys):
    app_log.setQueue(appQueue)
    app_log.tell("Progress", "1.2B honey", "purple")
    entry = appQueue.get_nowait()
    assert (entry["title"], entry["desc"], entry["color"]) == ("Progress", "1.2B honey", logModule.colors["purple"])
    assert capsys.readouterr().out == ""


def test_the_app_gets_plain_words_while_the_terminal_keeps_the_details(appQueue, capsys):
    logger = logModule.log(appQueue, False, None, False)
    logger.webhook("Hourly Report Error", "Traceback: KeyError", "red", appLog=("Hourly report", "It could not be made."))
    logger.webhook("Gathering: Ended", "Time: 9m", "light green")
    first, second = appQueue.get_nowait(), appQueue.get_nowait()
    assert (first["title"], first["desc"]) == ("Hourly report", "It could not be made.")
    assert (second["title"], second["desc"]) == ("Gathering: Ended", "Time: 9m")
    assert "Traceback: KeyError" in capsys.readouterr().out


def test_a_temporary_macro_keeps_its_messages_to_itself(appQueue):
    """/finditem runs one inside the Discord bot's process."""
    app_log.setQueue(appQueue)
    private = queue.Queue()
    logModule.log(private, False, None, False).webhook("Searching", "Glitter", "light blue")
    app_log.tell("Discord bot", "It can't post in #reports.", "orange")
    assert private.get_nowait()["title"] == "Searching" and private.empty()
    assert appQueue.get_nowait()["title"] == "Discord bot" and appQueue.empty()


@pytest.mark.parametrize("downloaded, failures, told", [
    (["a.onnx"], {}, ["Downloaded"]),
    ([], {"a.onnx": "could not lock the model folder"}, ["Could not download any"]),
    (["a.onnx"], {"b.onnx": "404"}, ["Downloaded", "Could not download some"]),
    ([], {}, []),
])
def test_the_user_hears_which_model_downloads_failed(appQueue, monkeypatch, downloaded, failures, told):
    from modules.misc import ai_gather_common, modelManager
    app_log.setQueue(appQueue)
    monkeypatch.setattr(modelManager, "ensure_missing_models",
                        lambda names: {"downloaded": downloaded, "missing_remote": [], "failures": failures})
    ai_gather_common.check_missing_models("AI Gather", ["a.onnx", "b.onnx"])
    messages = [appQueue.get_nowait()["desc"] for _ in range(appQueue.qsize())]
    assert len(messages) == len(told) and all(desc.startswith(start) for desc, start in zip(messages, told))


def test_a_closed_app_does_not_stop_the_macro():
    class Closed:
        def put(self, _entry):
            raise EOFError

    app_log.setQueue(Closed())
    app_log.tell("Progress", "1.2B honey")
    app_log.setQueue(None)
    app_log.tell("Progress", "1.2B honey")


def test_a_repeating_message_is_shown_once_in_its_time(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(app_log.time, "monotonic", lambda: now[0])
    repeats = app_log.Repeats()
    entry = {"title": "Discord bot", "desc": "It could not start", "every": 3600}
    assert [repeats.skip(entry), repeats.skip(dict(entry))] == [False, True]
    assert not repeats.skip({"title": "Discord bot", "desc": "Connected.", "every": 3600})
    assert not repeats.skip({"title": "Converting", "desc": ""}) and not repeats.skip({"title": "Converting", "desc": ""})
    now[0] += 3600
    assert not repeats.skip(entry)


def test_the_user_is_sent_to_the_log_they_can_see(monkeypatch):
    monkeypatch.delenv("FUZZY_RUN_STATE_FILE", raising=False)
    assert app_log.detailsPlace() == "the terminal"
    monkeypatch.setenv("FUZZY_RUN_STATE_FILE", "/tmp/run_state")
    assert app_log.detailsPlace() == "the launcher's log"


@pytest.mark.parametrize("task, settings, on", [
    ("collect_blue_booster", {"blue_booster": True}, True),
    ("collect_blue_booster", {"blue_booster": False}, False),
    ("quest_polar_bear", {"polar_bear_quest": True}, True),
    ("ant_challenge", {"ant_challenge": True}, True),
    ("planters", {"planters_mode": 0}, False),
    ("planters", {"planters_mode": 2}, True),
    ("auto_field_boost", {"Auto_Field_Boost": True}, True),
    ("blender", {"blender_enable": True}, True),
    ("blender", {"blender_enable": False}, False),
    ("collect_sprouts", {"sprouts_enable": True}, True),
    ("collect_sticker_sprout", {"sticker_sprout_watch": True}, True),
])
def test_only_tasks_that_are_on_are_reported_as_held(task, settings, on):
    assert macro_loop.taskIsOn(task, settings, {}) is on


def test_session_progress_is_one_line_and_waits_for_honey(monkeypatch):
    from modules.reports import hourly
    report = hourly.HourlyReport.__new__(hourly.HourlyReport)
    monkeypatch.setattr(hourly.time, "time", lambda: 10_000.0)
    report.hourlyReportStats = {"start_honey": 0, "start_time": 2_800}
    report.sessionReportStats = {"honey_per_min": []}
    assert report.sessionProgress() == ""
    report.hourlyReportStats["start_honey"] = 10 ** 9
    report.sessionReportStats["honey_per_min"] = [10 ** 9, 2 * 10 ** 9, 0, 3 * 10 ** 9]
    assert report.sessionProgress() == "2.0B honey in 2h 0m, about 1.0B an hour"


@pytest.mark.parametrize("settings, told", [
    ({}, False),  # the defaults, with Discord never set up
    ({"discord_bot_token": "token"}, True),
    ({"route_vicious_bee": "https://discord.com/api/webhooks/1/a"}, True),
    ({"discord_delivery_mode": "discord_bot"}, True),
    ({"discord_channel_id": "123456789012345678"}, True),
    ({"webhook_link": "discord.com/api/webhooks/1/a"}, True),  # not a usable link
])
def test_only_someone_using_discord_hears_that_a_message_has_no_channel(appQueue, monkeypatch, settings, told):
    from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS
    monkeypatch.setattr(app_log, "_lastTold", {}, raising=False)
    app_log.setQueue(appQueue)
    settings = {**DEFAULT_GENERAL_SETTINGS, **settings}
    logger = logModule.log(appQueue, logModule.delivery_uses_webhook(settings), logModule.get_default_delivery_route(settings),
                           False, enableDiscordBot=logModule.delivery_uses_bot_messages(settings),
                           routeSettings=logModule.build_route_settings(settings))
    logger.webhook("Gathering: Pine Tree", "Limit: 10", "light green", route_category="gathering")
    titles = [appQueue.get_nowait()["title"] for _ in range(appQueue.qsize())]
    assert ("Discord" in titles) is told
