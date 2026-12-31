import json
import shutil
import subprocess

import pytest
import requests

import pilot_modules
from modules.misc import pilot_features

entry = pilot_modules.load("server_finder")
private_servers = pilot_modules.load("server_finder", "servers")
ServerFinder, deeplink = private_servers.ServerFinder, private_servers.deeplink
isPrivateServerLink, parseServers = private_servers.isPrivateServerLink, private_servers.parseServers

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


def test_old_gifted_flags_and_missing_sprinklers_are_read():
    server = parseServers({"servers": [row(requirements={
        "minimum_sprinkler": "N/A", "gifted_bees": {"fuzzy": 2},
        "required_bees": [{"name": "Tadpole Bee", "count": 8, "gifted": True}]})]})[0]
    assert server["sprinkler"] == ""
    assert server["requiredBees"][0] == "8x Tadpole Bee (1 gifted)"
    assert server["beeRules"] == [{"name": "Tadpole Bee", "count": 8, "gifted": 1, "banned": False}]
    assert server["giftedRules"] == {"buoyant": 0, "tadpole": 0, "fuzzy": 2}


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_game_profile_is_checked_against_a_server():
    source = (pilot_modules.FEATURES / "server_finder/panel.js").read_text(encoding="utf-8")
    start = source.index("const FINDER_SPRINKLERS")
    logic = source[start:source.index("function finderMatches", start)]
    script = logic + """
const server = {hiveColor: "Blue", level: 16, bees: 45, sprinkler: "Supreme Saturator", ssa: true, passive: "Pop Star",
  beeRules: [{name: "Tadpole Bee", count: 8, gifted: 1, banned: false}, {name: "Windy Bee", count: 0, gifted: 0, banned: true}],
  giftedRules: {buoyant: 0, tadpole: 0, fuzzy: 1}};
const bee = (count, gifted) => ({count, gifted});
const full = {color: "Blue", level: 16, bees: 45, sprinkler: 5, ssa: "yes", passives: ["Pop Star"],
  beeCounts: {buoyant: bee(null, null), tadpole: bee(8, 1), fuzzy: bee(1, 1), windy: bee(0, null)}};
const empty = {color: "", level: null, bees: null, sprinkler: null, ssa: "", passives: [],
  beeCounts: {buoyant: bee(null, null), tadpole: bee(null, null), fuzzy: bee(null, null), windy: bee(null, null)}};
const short = {...full, level: 15, sprinkler: 4, ssa: "no", passives: []};
const filtersOnly = {...empty, color: "Blue", level: 17, bees: 50};
console.log(JSON.stringify([full, empty, short, filtersOnly].map((profile) =>
  [finderProfileIsSet(profile), finderCheck(server, profile), finderVerdict(finderCheck(server, profile)).text])));
"""
    full, empty, short, filtersOnly = json.loads(subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert full == [True, {"missing": [], "unknown": []}, "You qualify"]
    assert empty[0] is False and empty[1]["missing"] == []
    assert filtersOnly[0] is False
    assert short[1]["missing"] == ["level 16", "Supreme Saturator", "Supreme Star Amulet", "Pop Star"]
    assert short[2] == "Needs level 16 +3"


@pytest.fixture
def saved(monkeypatch):
    """The feature's settings file, as a dict."""
    settings = {}
    monkeypatch.setattr(pilot_features, "currentProfile", lambda: "main")
    monkeypatch.setattr(pilot_features, "loadSettings", lambda _id: settings)
    monkeypatch.setattr(pilot_features, "saveSettings", lambda _id, changes, profile=None: settings.update(changes))
    return settings


def test_the_player_profile_is_checked_before_it_is_saved(saved):
    assert entry.load()["settings"] == {"hive_color": "any", "bees": 0, "level": 0, "gear": {}}
    entry.save({"hive_color": "Red", "bees": "999", "gear": {
        "sprinkler": "5", "ssa": "maybe", "passive-1": "Pop Star", "windy": "2", "fuzzy": "x", "other": 1}}, "main")
    assert saved == {"hive_color": "Red", "bees": 50, "gear": {"sprinkler": "5", "passive-1": "Pop Star", "windy": 2}}
    with pytest.raises(ValueError):
        entry.save({"private_server_link": LINK}, "main")


def test_joining_needs_an_idle_macro_and_a_listed_server(monkeypatch, saved):
    from modules.misc import appManager
    opened = []
    monkeypatch.setattr(appManager, "openDeeplink", lambda link: opened.append(link))
    monkeypatch.setattr(entry.threading, "Thread", lambda target, args, daemon: type("T", (), {"start": lambda _self: target(*args)})())
    monkeypatch.setattr(entry, "_finder", ServerFinder())
    entry._finder._servers = parseServers({"servers": [row()]})
    monkeypatch.setattr(pilot_features, "_busyCheck", None)
    assert not entry.join("a1")["ok"]       # the GUI hasn't said that nothing is running
    pilot_features.setBusyCheck(lambda: True)
    assert not entry.join("a1")["ok"] and entry.state()["busy"]
    pilot_features.setBusyCheck(lambda: False)
    assert not entry.join("missing")["ok"] and not opened
    assert entry.join("a1")["ok"] and opened == [deeplink(LINK)]


def test_only_a_listed_server_is_put_in_a_website_link(monkeypatch):
    opened = []
    monkeypatch.setattr(entry.webbrowser, "open", lambda url, new: opened.append(url))
    monkeypatch.setattr(entry, "_finder", ServerFinder())
    entry.openPage("a1&next=x")
    entry._finder._servers = parseServers({"servers": [row()]})
    entry.openPage("a1")
    assert opened == [private_servers.SITE + "/", private_servers.SITE + "/?server=a1"]
