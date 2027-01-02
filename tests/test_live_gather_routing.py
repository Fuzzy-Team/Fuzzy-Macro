import pytest

from modules.logging.log import build_route_settings, get_default_delivery_route
from modules.reports.live_gather import LiveGatherReport


WEBHOOK = "https://discord.com/api/webhooks/100000000000000001/test-webhook"
DEFAULT_WEBHOOK = "https://discord.com/api/webhooks/100000000000000002/test-default"
GATHER_CHANNEL = "100000000000000003"
FALLBACK_CHANNEL = "100000000000000004"
DEFAULT_CHANNEL = "100000000000000005"


def gathering_report(mode, **settings):
    settings = {"discord_delivery_mode": mode, **settings}
    return LiveGatherReport(
        get_default_delivery_route(settings),
        None,
        route_settings=build_route_settings(settings),
        delivery_mode=mode,
    )


@pytest.mark.parametrize("settings, expected", [
    pytest.param({"route_gathering": WEBHOOK, "discord_channel_id": DEFAULT_CHANNEL},
                 (DEFAULT_CHANNEL, "default", "bot"), id="saved-webhook-uses-default-channel"),
    pytest.param({"route_gathering": WEBHOOK, "route_live_gather_report": FALLBACK_CHANNEL,
                  "discord_channel_id": DEFAULT_CHANNEL},
                 (FALLBACK_CHANNEL, "live_gather_report", "bot"), id="saved-webhook-uses-category-fallback"),
    pytest.param({"route_gathering": GATHER_CHANNEL, "route_live_gather_report": FALLBACK_CHANNEL,
                  "discord_channel_id": DEFAULT_CHANNEL},
                 (GATHER_CHANNEL, "gathering", "bot"), id="category-channel-takes-precedence"),
    pytest.param({"route_default": FALLBACK_CHANNEL, "discord_channel_id": DEFAULT_CHANNEL},
                 (FALLBACK_CHANNEL, "default", "bot"), id="advanced-default-channel-takes-precedence"),
    pytest.param({"route_gathering": WEBHOOK, "route_default": DEFAULT_WEBHOOK, "webhook_link": DEFAULT_WEBHOOK},
                 ("", "gathering", None), id="only-webhooks-no-bot-route"),
    pytest.param({}, ("", "gathering", None), id="no-routes-configured"),
])
def test_bot_only_live_gather_routing(settings, expected):
    report = gathering_report("discord_bot", **settings)
    assert (report.route, report.route_category, report.route_kind) == expected


@pytest.mark.parametrize("mode, settings, expected", [
    pytest.param("both", {"route_gathering": GATHER_CHANNEL, "webhook_link": DEFAULT_WEBHOOK},
                 (GATHER_CHANNEL, "gathering", "bot"), id="both-keeps-gathering-channel"),
    pytest.param("both", {"route_gathering": WEBHOOK, "webhook_link": DEFAULT_WEBHOOK},
                 (WEBHOOK, "gathering", "webhook"), id="both-keeps-gathering-webhook"),
    pytest.param("both", {"webhook_link": DEFAULT_WEBHOOK},
                 (DEFAULT_WEBHOOK, "default", "webhook"), id="both-keeps-default-webhook"),
    pytest.param("webhook", {"route_gathering": GATHER_CHANNEL, "webhook_link": DEFAULT_WEBHOOK},
                 (DEFAULT_WEBHOOK, "default", "webhook"), id="webhook-mode-skips-channel"),
    pytest.param("webhook", {"route_gathering": WEBHOOK, "webhook_link": DEFAULT_WEBHOOK},
                 (WEBHOOK, "gathering", "webhook"), id="webhook-mode-keeps-gathering-webhook"),
])
def test_other_delivery_modes_keep_live_gather_routes(mode, settings, expected):
    report = gathering_report(mode, **settings)
    assert (report.route, report.route_category, report.route_kind) == expected


def test_a_report_stopped_while_it_takes_the_picture_posts_nothing(monkeypatch):
    report = gathering_report("both", webhook_link=DEFAULT_WEBHOOK)
    sent = []
    monkeypatch.setattr(report, "_send_or_edit", lambda *args: sent.append(args))
    monkeypatch.setattr(report, "_capture_honey_pollen", lambda: b"picture")
    report._publish_current("rose", "10m", 5)
    assert len(sent) == 1
    monkeypatch.setattr(report, "_capture_honey_pollen", lambda: report.stop() or b"picture")
    report._publish_current("rose", "10m", 5)
    assert len(sent) == 1
