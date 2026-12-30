import json
import shutil
import subprocess
from pathlib import Path

import pytest
import requests

from modules import private_servers
from modules.private_servers import ServerFinder, canonicalLink, deeplink, isPrivateServerLink, parseServers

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
    assert server["beeRules"][-1] == {"name": "Vector Bee", "count": 0, "gifted": 1, "banned": False}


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
    assert finder.find("a1")["link"] == "https://www.roblox.com/games/1537690962?privateServerLinkCode=12345678"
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
    source = (Path(__file__).parents[1] / "src/webapp/scripts/tabs/tools.js").read_text(encoding="utf-8")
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
const vector = {...server, beeRules: [{name: "Vector Bee", count: 0, gifted: 1, banned: false}]};
console.log(JSON.stringify([...[full, empty, short, filtersOnly].map((profile) =>
  [finderProfileIsSet(profile), finderCheck(server, profile), finderVerdict(finderCheck(server, profile)).text]),
  finderVerdict(finderCheck(vector, full)).text]));
"""
    full, empty, short, filtersOnly, vector = json.loads(subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert full == [True, {"missing": [], "unknown": []}, "You qualify"]
    assert empty[0] is False and empty[1]["missing"] == []
    assert filtersOnly[0] is False
    assert short[1]["missing"] == ["level 16", "Supreme Saturator", "Supreme Star Amulet", "Pop Star"]
    assert short[2] == "Needs level 16 +3"
    assert vector == "Check 1 gifted Vector"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_a_saved_link_is_recognised_however_it_was_written():
    source = (Path(__file__).parents[1] / "src/webapp/scripts/tabs/tools.js").read_text(encoding="utf-8")
    start = source.index("function finderLinkTarget")
    script = source[start:source.index("function finderDetails", start)] + (
        f"console.log(JSON.stringify({json.dumps([LINK, canonicalLink(LINK), SHARE, canonicalLink(SHARE), 'junk', ''])}"
        ".map(finderLinkTarget)))")
    targets = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert targets == ["place 12345678"] * 2 + ["share abc123"] * 2 + ["junk", ""]


@pytest.mark.parametrize("link", [
    LINK,
    SHARE,
    LINK + "&PrivateServerLinkCode=evil456",
    SHARE + "&Code=evil456&TYPE=ExperienceInvite",
    "https://www.roblox.com/games/1537690962/share?privateServerLinkCode=12345678",
    "https://www.roblox.com/games/1537690962/Bee-Swarm-share?privateServerLinkCode=12345678",
])
def test_joining_now_and_rejoining_with_the_saved_link_go_to_the_same_server(link):
    from modules.macro.rejoin import RejoinMixin
    saved = parseServers({"servers": [row(link=link)]})[0]["link"]
    assert RejoinMixin._privateServerDeeplink(None, 1537690962, saved) == deeplink(link)
