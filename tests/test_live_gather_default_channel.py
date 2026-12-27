import json
import queue

import pytest
from PIL import Image

import modules.logging.log as logModule
from modules.logging.log import build_route_settings, get_default_delivery_route, get_delivery_mode
from modules.reports import live_gather
from modules.reports.live_gather import LiveGatherReport, LiveQuestProgressReport, LiveBadgeProgressReport


WEBHOOK = "https://discord.com/api/webhooks/100000000000000001/category-webhook"
SAVED_WEBHOOK = "https://discord.com/api/webhooks/100000000000000002/saved-webhook"
CATEGORY_CHANNEL = "100000000000000003"
DEFAULT_CHANNEL = "100000000000000005"
BOT_TOKEN = "bot-token"


class FakeWindow:
    mx, my, mw, yOffset = 0, 0, 1000, 40


class FakeResponse:
    status_code = 200
    text = ""

    def json(self):
        return {"id": "900000000000000001"}


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    """Every request the report makes is recorded here; nothing leaves the machine."""
    calls = []

    def record(kind):
        def send(url, data=None, files=None, headers=None, timeout=None):
            calls.append({"kind": kind, "url": url, "data": data, "files": files, "headers": headers})
            return FakeResponse()
        return send

    monkeypatch.setattr(live_gather.requests, "post", record("post"))
    monkeypatch.setattr(live_gather.requests, "patch", record("patch"))
    monkeypatch.setattr(live_gather, "mssScreenshot", lambda *args, **kwargs: Image.new("RGBA", (650, 100), (10, 20, 30, 255)))
    return calls


def both_mode_settings(**extra):
    settings = {
        "discord_delivery_mode": "both",
        "enable_webhook": True,
        "discord_bot": True,
        "discord_bot_token": BOT_TOKEN,
        "discord_channel_id": DEFAULT_CHANNEL,
        "webhook_link": "",
    }
    settings.update(extra)
    return settings


def live_report(settings, route_category="gathering", cls=LiveGatherReport, **extra):
    """The argument order modules/macro/reports.py uses for every live report."""
    return cls(
        get_default_delivery_route(settings),
        FakeWindow(),
        15,
        24,
        build_route_settings(settings),
        settings.get("discord_bot_token", ""),
        None,
        get_delivery_mode(settings),
        route_category,
        **extra,
    )


def payload_of(call):
    return json.loads(call["data"]["payload_json"])


@pytest.mark.parametrize("cls, route_category, capture_kwarg", [
    pytest.param(LiveGatherReport, "gathering", {}, id="live-gather"),
    pytest.param(LiveGatherReport, "conversion_events", {}, id="converting"),
    pytest.param(LiveQuestProgressReport, "quests", {"capture_quest_screen": lambda: Image.new("RGBA", (300, 200))}, id="quest-progress"),
    pytest.param(LiveBadgeProgressReport, "badges", {"capture_badge_screen": lambda: Image.new("RGBA", (300, 200))}, id="badge-progress"),
])
def test_both_mode_without_a_webhook_uses_the_saved_channel(cls, route_category, capture_kwarg):
    settings = both_mode_settings()
    assert get_default_delivery_route(settings) == ""
    report = live_report(settings, route_category, cls, **capture_kwarg)
    assert (report.route, report.route_category, report.route_kind) == (DEFAULT_CHANNEL, "default", "bot")
    assert report.channel_id == DEFAULT_CHANNEL
    assert report.webhook_url == ""


def test_both_mode_default_channel_is_the_one_the_logger_uses():
    settings = both_mode_settings()
    logger = logModule.log(
        None,
        logModule.delivery_uses_webhook(settings),
        logModule.get_default_delivery_route(settings),
        False,
        enableDiscordBot=logModule.delivery_uses_bot_messages(settings),
        discordMessageQueue=queue.Queue(),
        routeSettings=build_route_settings(settings),
    )
    route, category, kind = logger._resolve_delivery("Gathering: Pine Tree", "Limit: 10m", None, "gathering")
    report = live_report(settings)
    assert (report.route, report.route_category, report.route_kind) == (route, category, kind)


def test_both_mode_category_channel_still_wins():
    report = live_report(both_mode_settings(route_gathering=CATEGORY_CHANNEL))
    assert (report.route, report.route_category, report.route_kind) == (CATEGORY_CHANNEL, "gathering", "bot")


def test_both_mode_category_webhook_still_wins():
    report = live_report(both_mode_settings(route_gathering=WEBHOOK))
    assert (report.route, report.route_category, report.route_kind) == (WEBHOOK, "gathering", "webhook")


def test_both_mode_saved_webhook_still_wins():
    report = live_report(both_mode_settings(webhook_link=SAVED_WEBHOOK))
    assert (report.route, report.route_category, report.route_kind) == (SAVED_WEBHOOK, "default", "webhook")


def test_webhook_mode_is_unchanged():
    settings = both_mode_settings(discord_delivery_mode="webhook", route_gathering=CATEGORY_CHANNEL)
    report = live_report(settings)
    assert (report.route, report.route_category, report.route_kind) == ("", "gathering", None)


def test_bot_mode_is_unchanged():
    settings = both_mode_settings(discord_delivery_mode="discord_bot")
    report = live_report(settings)
    assert (report.route, report.route_category, report.route_kind) == (DEFAULT_CHANNEL, "default", "bot")


def test_both_mode_without_any_channel_starts_nothing(sent):
    settings = both_mode_settings(discord_channel_id="")
    report = live_report(settings)
    assert (report.route, report.route_kind) == ("", None)
    report.start("pine_tree", "10m", lambda: 0)
    if report.thread is not None:
        report.stop()
        report.thread.join(timeout=5)
    assert report.thread is None
    assert sent == []


def test_default_channel_post_goes_to_the_bot_endpoint(sent):
    report = live_report(both_mode_settings())
    report._publish_current("pine_tree", "10m", 61)
    assert len(sent) == 1
    assert sent[0]["kind"] == "post"
    assert sent[0]["url"] == f"https://discord.com/api/channels/{DEFAULT_CHANNEL}/messages"
    assert sent[0]["files"]["files[0]"][0] == "live_gather_report.png"


def test_default_channel_post_sends_the_bot_token(sent):
    report = live_report(both_mode_settings())
    report._publish_current("pine_tree", "10m", 61)
    assert sent[0]["headers"] == {"Authorization": f"Bot {BOT_TOKEN}"}


def test_default_channel_report_posts_one_message_and_then_edits_it(sent):
    report = live_report(both_mode_settings())
    report._publish_current("pine_tree", "10m", 61)
    report._publish_current("pine_tree", "10m", 62)
    assert [call["kind"] for call in sent] == ["post", "patch"]
    assert sent[1]["url"] == f"https://discord.com/api/channels/{DEFAULT_CHANNEL}/messages/900000000000000001"


def test_saved_webhook_still_posts_to_the_webhook(sent):
    report = live_report(both_mode_settings(webhook_link=SAVED_WEBHOOK))
    report._publish_current("pine_tree", "10m", 61)
    assert len(sent) == 1
    assert sent[0]["url"] == "https://discord.com/api/webhooks/100000000000000002/saved-webhook?wait=true"
    assert sent[0]["headers"] is None


def test_saved_webhook_posts_when_there_is_no_default_channel(sent):
    report = live_report(both_mode_settings(discord_channel_id="", webhook_link=SAVED_WEBHOOK))
    assert report.route_kind == "webhook"
    report._publish_current("pine_tree", "10m", 61)
    assert [call["url"] for call in sent] == ["https://discord.com/api/webhooks/100000000000000002/saved-webhook?wait=true"]


def test_bot_mode_post_uses_the_bot_token(sent):
    report = live_report(both_mode_settings(discord_delivery_mode="discord_bot"))
    report._publish_current("pine_tree", "10m", 61)
    assert sent[0]["headers"] == {"Authorization": f"Bot {BOT_TOKEN}"}


def test_both_mode_without_a_bot_token_starts_nothing(sent):
    report = live_report(both_mode_settings(discord_bot_token=""))
    report.start("pine_tree", "10m", lambda: 0)
    if report.thread is not None:
        report.stop()
        report.thread.join(timeout=5)
    assert report.thread is None
    assert sent == []


def test_both_mode_without_a_bot_token_keeps_the_webhook_route(sent):
    report = live_report(both_mode_settings(discord_bot_token="", webhook_link=SAVED_WEBHOOK))
    assert (report.route, report.route_kind) == (SAVED_WEBHOOK, "webhook")


def test_ping_content_is_unchanged(sent):
    report = live_report(both_mode_settings())
    report.ping_user_id = "123"
    report._publish_current("pine_tree", "10m", 61)
    payload = payload_of(sent[0])
    assert payload["content"] == "<@123>"
    assert payload["embeds"][0]["title"].endswith("Gathering Pine Tree: 01:01/10m")


def stop_if_started(report):
    if report.thread is not None:
        report.stop()
        report.thread.join(timeout=5)


def test_whitespace_only_token_in_both_mode_starts_nothing(sent):
    report = live_report(both_mode_settings(discord_bot_token="   "))
    assert report.bot_token == ""
    report.start("pine_tree", "10m", lambda: 0)
    stop_if_started(report)
    assert report.thread is None
    assert sent == []


def test_whitespace_only_token_in_bot_mode_starts_nothing(sent):
    report = live_report(both_mode_settings(discord_delivery_mode="discord_bot", discord_bot_token="   "))
    assert report.bot_token == ""
    report.start("pine_tree", "10m", lambda: 0)
    stop_if_started(report)
    assert report.thread is None
    assert sent == []


def test_a_usable_token_still_starts_the_report(sent):
    report = live_report(both_mode_settings())
    report.start("pine_tree", "10m", lambda: 0)
    assert report.thread is not None
    stop_if_started(report)
    assert report.bot_token == BOT_TOKEN


def test_a_usable_token_still_posts_that_token(sent):
    report = live_report(both_mode_settings())
    report._publish_current("pine_tree", "10m", 61)
    assert len(sent) == 1
    assert sent[0]["url"] == f"https://discord.com/api/channels/{DEFAULT_CHANNEL}/messages"
    assert sent[0]["headers"] == {"Authorization": f"Bot {BOT_TOKEN}"}


def test_a_usable_token_keeps_its_route_and_channel():
    report = live_report(both_mode_settings())
    assert (report.route, report.route_category, report.route_kind) == (DEFAULT_CHANNEL, "default", "bot")
    assert (report.channel_id, report.webhook_url) == (DEFAULT_CHANNEL, "")
    bot_mode = live_report(both_mode_settings(discord_delivery_mode="discord_bot"))
    assert (bot_mode.route, bot_mode.route_category, bot_mode.route_kind) == (DEFAULT_CHANNEL, "default", "bot")
    assert (bot_mode.channel_id, bot_mode.webhook_url) == (DEFAULT_CHANNEL, "")


def test_a_token_with_surrounding_spaces_posts_the_stripped_token(sent):
    report = live_report(both_mode_settings(discord_bot_token="  padded-token  "))
    report._publish_current("pine_tree", "10m", 61)
    assert sent[0]["headers"] == {"Authorization": "Bot padded-token"}


def test_a_leading_space_is_stripped_from_the_token(sent):
    report = live_report(both_mode_settings(discord_bot_token=" padded-token"))
    report._publish_current("pine_tree", "10m", 61)
    assert sent[0]["headers"] == {"Authorization": "Bot padded-token"}


def test_a_trailing_space_is_stripped_from_the_token(sent):
    report = live_report(both_mode_settings(discord_bot_token="padded-token "))
    report._publish_current("pine_tree", "10m", 61)
    assert sent[0]["headers"] == {"Authorization": "Bot padded-token"}


def test_a_missing_token_starts_nothing(sent):
    report = live_report(both_mode_settings(discord_bot_token=None))
    assert report.bot_token == ""
    report.start("pine_tree", "10m", lambda: 0)
    stop_if_started(report)
    assert report.thread is None
    assert sent == []


def test_a_digit_only_token_saved_as_a_number_posts_that_token(sent):
    report = live_report(both_mode_settings(discord_bot_token=123456789))
    assert report.bot_token == "123456789"
    report._publish_current("pine_tree", "10m", 61)
    assert sent[0]["headers"] == {"Authorization": "Bot 123456789"}
