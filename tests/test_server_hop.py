import pytest
import requests

from modules import server_list
from modules.server_list import (
    HopHistory,
    ServerBrowser,
    ServerList,
    ServerListError,
    hopOptions,
    parseServerPage,
    requestServerPage,
)

PLACE = 1537690962


def row(serverId, playing, maxPlayers=6):
    return {"id": serverId, "playing": playing, "maxPlayers": maxPlayers, "ping": 70, "playerTokens": []}


class Response:
    def __init__(self, payload=None, status=200, headers=None):
        self.payload, self.status_code, self.headers = payload, status, headers or {}

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def responses(monkeypatch):
    queue, urls = [], []

    def get(url, **kwargs):
        # anonymous: nothing but the address and a timeout may be sent
        assert set(kwargs) == {"timeout"}
        urls.append(url)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(server_list.requests, "get", get)
    return queue, urls


@pytest.fixture(autouse=True)
def historyFile(monkeypatch, tmp_path):
    monkeypatch.setattr(server_list.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))


def test_request_keeps_night_hop_address(responses):
    queue, urls = responses
    queue.extend([Response(), Response()])
    requestServerPage(1537690962)
    requestServerPage(1537690962, 2, "a=b/c")
    base = "https://games.roblox.com/v1/games/1537690962/servers/0?sortOrder="
    assert urls == [f"{base}1&excludeFullGames=true&limit=100",
                    f"{base}2&excludeFullGames=true&limit=100&cursor=a%3Db%2Fc"]


def test_parse_skips_full_and_broken_rows():
    servers, cursor = parseServerPage({"nextPageCursor": "next", "data": [
        row("a", 1), row("full", 6), row("bad id&x", 1), {"id": "b"}, None, row("c", 5)]})
    assert [server["id"] for server in servers] == ["a", "c"]
    assert cursor == "next"
    assert parseServerPage({"data": []}) == ([], None)


@pytest.mark.parametrize("payload", [None, [], {}, {"data": {}}, {"data": [{"jobId": "a"}]}])
def test_parse_rejects_a_changed_response(payload):
    with pytest.raises(ValueError):
        parseServerPage(payload)


def test_pages_are_cached_briefly(responses):
    queue, urls = responses
    clock = Clock()
    servers = ServerList(PLACE, clock)
    queue.extend([Response({"data": [row("a", 1)]}), Response({"data": [row("b", 1)]})])
    assert servers.page("emptiest")[0][0]["id"] == "a"
    assert servers.page("emptiest")[0][0]["id"] == "a"
    clock.now += server_list.CACHE_SECONDS
    assert servers.page("emptiest")[0][0]["id"] == "b"
    assert len(urls) == 2


def test_rate_limit_backs_off_without_more_requests(responses):
    queue, urls = responses
    clock = Clock()
    servers = ServerList(PLACE, clock)
    queue.extend([Response(status=429, headers={"x-ratelimit-reset": "10"}),
                  Response(status=429, headers={"Retry-After": "10"}),
                  Response({"data": []}, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "7"})])
    with pytest.raises(ServerListError) as first:
        servers.page("emptiest")
    with pytest.raises(ServerListError):
        servers.page("fullest")
    assert first.value.retryAfter == 10 and len(urls) == 1
    clock.now += 10
    with pytest.raises(ServerListError) as second:
        servers.page("emptiest")
    assert second.value.retryAfter == 20
    clock.now += 20
    assert servers.page("emptiest") == ([], None)
    assert servers.retryIn() == 7  # the last allowed request was used up


@pytest.mark.parametrize("response, message", [
    (requests.ConnectionError(), "Check your internet connection"),
    (Response(status=503), "error 503"),
    (Response(ValueError("not JSON")), "format"),
    (Response({"data": "gone"}), "format"),
])
def test_failures_are_reported(responses, response, message):
    responses[0].append(response)
    with pytest.raises(ServerListError, match=message):
        ServerList(PLACE).page("emptiest")


def test_target_is_emptiest_or_fullest_and_pages_lazily(responses):
    queue, urls = responses
    queue.append(Response({"data": [row("one", 1), row("four", 4)], "nextPageCursor": "p2"}))
    servers = ServerList(PLACE)
    assert servers.findTarget("emptiest", set())["id"] == "one"
    assert servers.findTarget("emptiest", {"one"})["id"] == "four"
    assert len(urls) == 1
    queue.append(Response({"data": [row("two", 2)]}))
    assert servers.findTarget("emptiest", {"one", "four"})["id"] == "two"
    assert servers.findTarget("emptiest", {"one", "four", "two"}) is None
    queue.append(Response({"data": [row("five", 5), row("three", 3)]}))
    assert servers.findTarget("fullest", set())["id"] == "five"
    assert "sortOrder=2" in urls[-1]


def test_history_expires_and_keeps_run_progress():
    clock = Clock()
    history = HopHistory(clock)
    history.markFailed("bad")
    history.markVisited("seen")
    history.setProgress("run", 3, "Joined 3 of 5 servers")
    assert HopHistory(clock).excluded() == {"bad", "seen"}
    assert HopHistory(clock).hops("run") == 3
    assert HopHistory(clock).hops("another run") == 0
    clock.now += server_list.VISITED_MEMORY_SECONDS
    assert HopHistory(clock).excluded() == {"bad"}
    clock.now += server_list.FAILED_MEMORY_SECONDS
    assert HopHistory(clock).excluded() == set()


def test_options_need_keep_hopping_for_limit_and_night():
    saved = {"server_hop_limit": 500, "server_hop_stop_at_night": True}
    once = hopOptions(saved, "fullest")
    assert (once["order"], once["limit"], once["stopAtNight"]) == ("fullest", 1, False)
    repeat = hopOptions(dict(saved, server_hop_keep_hopping=True), "nonsense")
    assert (repeat["order"], repeat["limit"], repeat["stopAtNight"]) == ("emptiest", 100, True)


def test_browser_appends_pages_and_keeps_the_list_on_error(responses):
    queue, _ = responses
    clock = Clock()
    browser = ServerBrowser(ServerList(PLACE, clock))
    queue.extend([Response({"data": [row("a", 1)], "nextPageCursor": "p2"}),
                  Response({"data": [row("a", 1), row("b", 2)]}),
                  requests.Timeout()])
    browser.refresh("emptiest").join()
    browser.refresh("emptiest", more=True).join()
    state = browser.state("emptiest")
    assert [server["id"] for server in state["servers"]] == ["a", "b"]
    assert not state["hasMore"] and not state["loading"] and not state["error"]
    assert browser.refresh("emptiest", more=True) is None
    clock.now += server_list.CACHE_SECONDS
    HopHistory().markFailed("b")
    browser.refresh("emptiest").join()
    state = browser.state("emptiest")
    assert "Couldn't reach Roblox" in state["error"]
    assert [server["note"] for server in state["servers"]] == ["", "failed"]
