import pytest
import requests

from modules import private_servers
from modules.private_servers import ServerFinder, deeplink, isPrivateServerLink, parseServers

LINK = "https://www.roblox.com/games/1537690962/Bee-Swarm-Simulator?privateServerLinkCode=12345678"
SHARE = "https://www.roblox.com/share?code=abc123&type=Server"


def row(serverId="a1", link=LINK, **extra):
    return {"id": serverId, "link": link, **extra}


class Response:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.payload


@pytest.mark.parametrize("link", [LINK, SHARE])
def test_accepts_roblox_private_server_links(link):
    assert isPrivateServerLink(link)


@pytest.mark.parametrize("link", [
    None,
    "",
    LINK.replace("https", "http"),
    LINK.replace("www.roblox.com", "www.roblox.com.example.com"),
    LINK.replace("www.roblox.com", "user@example.com"),
    LINK.replace("1537690962", "999"),
    LINK.replace("12345678", ""),
    LINK + " extra",
    "https://www.roblox.com/share?code=abc123&type=ExperienceInvite",
    "roblox://placeID=1537690962&linkCode=1",
    "https://[broken",
])
def test_rejects_other_links(link):
    assert not isPrivateServerLink(link)


def test_deeplinks():
    assert deeplink(LINK) == "roblox://placeID=1537690962&linkCode=12345678"
    assert deeplink(SHARE) == "roblox://navigation/share_links?code=abc123&type=Server"


def test_parses_a_listing():
    server = parseServers({"servers": [row(
        field="Pine Tree", hive_color="Blue", region="NA", slots={"available": 5},
        requirements={"minimum_bees": 35, "minimum_level": 16, "minimum_sprinkler": "None", "ssa_required": True,
                      "ssa_passive": "Pop Star", "required_bees": [
                          {"name": "Buoyant Bee", "count": 17, "gifted": 2},
                          {"name": "Demon Bee", "notAllowed": True}],
                      "gifted_bees": {"fuzzy": 1, "other": ["Vector Bee"]}},
        tasks={"allowed": ["Quests"], "required": []},
    )]})[0]
    assert (server["bees"], server["level"], server["hives"], server["sprinkler"]) == (35, 16, 5, "")
    assert server["requiredBees"] == [
        "17x Buoyant Bee (2 gifted)", "No Demon Bee", "1x gifted Fuzzy Bee", "Gifted Vector Bee"]
    assert server["allowedTasks"] == ["Quests"]


def test_skips_unusable_rows_and_survives_wrong_types():
    servers = parseServers({"servers": [
        "junk",
        row("bad id&x"),
        row("b", link="https://example.com"),
        row("c", requirements="?", slots=[], tasks=None, notes=5),
    ]})
    assert [server["id"] for server in servers] == ["c"]
    assert servers[0]["hives"] is None


@pytest.mark.parametrize("payload", [None, {}, {"servers": {}}, {"servers": [{"name": "x"}]}])
def test_rejects_a_changed_response(payload):
    with pytest.raises(ValueError):
        parseServers(payload)


def test_finder_caches_and_keeps_the_list_when_a_refresh_fails(monkeypatch):
    now = [0.0]
    responses = [Response({"servers": [row()]}), Response({}, 500)]
    monkeypatch.setattr(private_servers.requests, "get", lambda *args, **kwargs: responses.pop(0))
    finder = ServerFinder(clock=lambda: now[0])
    finder.refresh().join(timeout=5)
    state = finder.state()
    assert state["servers"][0]["id"] == "a1"
    assert finder.state(state["version"])["servers"] is None
    assert finder.refresh() is None
    now[0] += private_servers.CACHE_SECONDS
    finder.refresh().join(timeout=5)
    assert finder.state()["error"] == "Couldn't reach Fuzzy Servers"
    assert finder.find("a1")["link"] == LINK
    assert finder.find("missing") is None


@pytest.mark.parametrize("link", [
    LINK + "&code=evil",
    LINK + "&code=x%26type%3DExperienceInvite%26foo%3Dbar&type=Server",
    LINK + "&code=abc%0Aevil",
    LINK + "&privateServerLinkCode=99999999",
    SHARE + "&code=other",
    SHARE + "&type=Server",
])
def test_rejects_ambiguous_or_duplicate_link_parameters(link):
    assert not isPrivateServerLink(link)
    with pytest.raises(ValueError):
        deeplink(link)


def test_a_game_link_with_a_share_code_is_not_turned_into_a_share_link():
    link = "https://www.roblox.com/games/1537690962/Bee-Swarm-Simulator?privateServerLinkCode=12345678&code=evil"
    assert not isPrivateServerLink(link)


@pytest.mark.parametrize("rows", [
    [{"id": "a1", "url": LINK}],
    [row("a1", link="https://example.com")],
])
def test_a_list_with_no_usable_servers_keeps_the_old_list(rows):
    with pytest.raises(ValueError):
        parseServers({"servers": rows})
    assert parseServers({"servers": []}) == []


def test_bad_json_is_reported_as_an_unreadable_list(monkeypatch):
    class BadJson(Response):
        def json(self):
            raise requests.exceptions.JSONDecodeError("bad", "", 0)

    monkeypatch.setattr(private_servers.requests, "get", lambda *args, **kwargs: BadJson({}))
    finder = ServerFinder()
    finder.refresh().join(timeout=5)
    assert finder.state()["error"] == "Fuzzy Servers sent a list the macro couldn't read"


def test_remote_fields_are_bounded_and_wrong_types_are_ignored():
    long_link = "https://www.roblox.com/games/1537690962?privateServerLinkCode=" + "x" * 3000
    servers = parseServers({"servers": [
        row("a1", slots={"available": True}, requirements={
            "ssa_required": "false", "minimum_bees": True, "minimum_level": 10**9}),
        row("a1", field="Rose"),
        row("b" * 65),
        row("c", link=long_link),
    ]})
    assert [server["id"] for server in servers] == ["a1"]
    assert servers[0]["hives"] is None
    assert servers[0]["ssa"] is False
    assert servers[0]["bees"] == 0
    assert servers[0]["level"] == 1_000_000
    assert servers[0]["field"] == "Any"
