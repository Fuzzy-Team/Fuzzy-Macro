import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from modules import private_servers
from modules.private_servers import ServerFinder, canonicalLink, deeplink, isPrivateServerLink, parseServers, savedLinkTarget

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
        field="Pine Tree", server_type="Stick Bug", hive_color="Blue", region="NA", slots={"available": 5},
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
    assert server["type"] == "Stick Bug"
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
  finderVerdict(finderCheck(vector, full)).text,
  finderCheck(server, {...empty, beeCounts: {...empty.beeCounts, fuzzy: bee(0, null)}}).missing,
  finderCheck(server, {...empty, beeCounts: {...empty.beeCounts, fuzzy: bee(1, null)}}).missing,
  finderCheck({...server, ssa: false}, {...full, ssa: "no"}).missing,
  finderCheck(server, {...full, ssa: ""})]));
"""
    full, empty, short, filtersOnly, vector, noFuzzy, oneFuzzy, noAmulet, passiveOnly = json.loads(subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert full == [True, {"missing": [], "unknown": []}, "You qualify"]
    assert empty[0] is False and empty[1]["missing"] == []
    assert filtersOnly[0] is False
    assert short[1]["missing"] == ["level 16", "Supreme Saturator", "Supreme Star Amulet", "Pop Star"]
    assert short[2] == "Needs level 16 +3"
    assert vector == "Check 1 gifted Vector"
    assert noFuzzy == ["1 gifted Fuzzy"] and oneFuzzy == []
    assert noAmulet == ["Pop Star"]
    assert passiveOnly == {"missing": [], "unknown": []}


@pytest.mark.parametrize("link", [
    LINK, SHARE, canonicalLink(LINK), canonicalLink(SHARE), LINK.replace("Link", ""), LINK.replace("privateServerLinkCode", "linkCode"),
    LINK.replace("https://", ""), LINK + "&code=x", "https://www.roblox.com/games/1537690962/share?privateServerLinkCode=5",
    "https://www.roblox.com/share?code=&type=Server", "junk", "",
])
def test_a_saved_link_is_read_as_rejoining_reads_it(link):
    from modules.macro.rejoin import RejoinMixin
    joined = RejoinMixin._privateServerDeeplink(None, 1537690962, link)
    if joined is None:
        assert savedLinkTarget(link) == link
        return
    kind, code = savedLinkTarget(link).split(" ")
    assert joined == (f"roblox://navigation/share_links?code={code}&type=Server" if kind == "share"
                      else f"roblox://placeID=1537690962&linkCode={code}")


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_bee_counts_settle_every_rule_they_can():
    """Compares each verdict with every hive the player's numbers allow."""
    source = (Path(__file__).parents[1] / "src/webapp/scripts/tabs/tools.js").read_text(encoding="utf-8")
    start = source.index("const FINDER_SPRINKLERS")
    script = source[start:source.index("function finderMatches", start)] + """
const wrong = [], amounts = [null, 0, 1, 2, 3], none = {count: null, gifted: null};
for (const count of amounts) for (const gifted of amounts) {
  const known = count !== null && gifted > count ? count : gifted; // gifted can't be more than the total
  const hives = [];
  for (let c = 0; c <= 6; c++) for (let g = 0; g <= c; g++)
    if ((count === null || c === count) && (known === null || g === known)) hives.push([c, g]);
  const profile = {color: "", level: null, bees: null, sprinkler: null, ssa: "", passives: [],
    beeCounts: {buoyant: none, tadpole: none, windy: none, fuzzy: {count, gifted}}};
  const compare = (rule, giftedRules, fits) => {
    const got = finderVerdict(finderCheck({hiveColor: "Any", level: 0, bees: 0, sprinkler: "", ssa: false, passive: "",
      beeRules: rule ? [{name: "Fuzzy Bee", ...rule}] : [], giftedRules}, profile)).kind;
    const fitting = hives.filter(fits).length;
    const want = !fitting ? "missing" : fitting === hives.length ? "qualify" : "unknown";
    if (got !== want) wrong.push([count, gifted, rule, giftedRules, got, want]);
  };
  compare({count: 0, gifted: 0, banned: true}, {}, ([c]) => c === 0);
  for (let n = 0; n <= 3; n++) {
    compare(null, {fuzzy: n}, ([, g]) => g >= n);
    for (let m = 0; m <= 3; m++) compare({count: n, gifted: m, banned: false}, {}, ([c, g]) => c >= n && g >= m);
  }
}
console.log(JSON.stringify(wrong));
"""
    assert json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout) == []


MAIN, FIRST, SECOND, THIRD = private_servers.LINK_SETTINGS


@pytest.fixture
def links(monkeypatch, tmp_path):
    """The real gui saving to real profiles in a temporary folder, with one server listed."""
    pytest.importorskip("eel")
    pytest.importorskip("pyautogui")
    import gui
    from modules.misc import settingsManager
    monkeypatch.setattr(settingsManager, "getProfilesDir", lambda: str(tmp_path / "profiles"))
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(tmp_path / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    monkeypatch.setattr(settingsManager, "profileName", "a")
    for name in "ab":
        settingsManager.ensureProfileFiles(name)

    def switch(name):
        (tmp_path / "current_profile.txt").write_text(name)

    def saved():
        settings = settingsManager.loadAllSettings()
        return {key: settings[key] for key in private_servers.LINK_SETTINGS if settings[key]}

    switch("a")
    server = parseServers({"servers": [row()]})[0]
    monkeypatch.setattr(gui._server_finder, "find", lambda serverId: server if serverId == "a1" else None)
    return SimpleNamespace(save=gui.saveFinderLink, set=settingsManager.saveGeneralSetting, saved=saved, switch=switch,
                           link=server["link"])


@pytest.mark.parametrize("key", [MAIN, SECOND])
@pytest.mark.parametrize("link", [LINK, LINK.replace("Link", "")])
def test_a_server_already_saved_is_not_added_as_a_backup(links, key, link):
    links.set(key, link)
    assert links.save("a1", True)["changes"] == {}
    assert links.saved() == {key: link}


def test_using_and_backing_up_one_server_saves_it_once(links):
    assert links.save("a1", True)["ok"] and links.save("a1")["ok"]
    assert links.saved() == {MAIN: links.link}
    links.save("a1", True)
    assert links.saved() == {MAIN: links.link}


def test_a_backup_replaced_while_the_question_is_open_is_kept(links):
    links.set(MAIN, SHARE)
    links.set(FIRST, LINK)
    question = links.save("a1")
    assert links.saved() == {MAIN: SHARE, FIRST: LINK}
    newer = SHARE.replace("abc123", "newer")
    links.set(FIRST, newer)
    assert links.save("a1", False, question["confirm"])["ok"]
    assert links.saved() == {MAIN: links.link, FIRST: newer}


def test_the_question_is_asked_again_if_the_main_server_changed(links):
    links.set(MAIN, SHARE)
    question = links.save("a1")
    newer = SHARE.replace("abc123", "newer")
    links.set(MAIN, newer)
    assert links.save("a1", False, question["confirm"])["confirm"]["link"] == newer
    assert links.saved() == {MAIN: newer}


def test_an_answer_is_not_saved_to_a_profile_switched_to_in_between(links):
    links.set(MAIN, SHARE)
    question = links.save("a1")
    links.switch("b")
    result = links.save("a1", False, question["confirm"])
    assert not result["ok"] and "profile changed" in result["message"]
    assert links.saved() == {}


def test_a_switch_while_the_question_is_made_does_not_move_it(links, monkeypatch):
    import gui
    links.set(MAIN, SHARE)
    links.switch("b")
    links.set(MAIN, SHARE)
    links.switch("a")
    choose = private_servers.useLinkChanges

    def switchFirst(settings, link):
        monkeypatch.setattr(gui.settingsManager, "profileName", "b")
        return choose(settings, link)

    monkeypatch.setattr(private_servers, "useLinkChanges", switchFirst)
    question = links.save("a1")
    assert question["confirm"]["profile"] == "a"
    links.switch("b")
    assert not links.save("a1", False, question["confirm"])["ok"]
    assert links.saved() == {MAIN: SHARE}


def test_full_backup_slots_are_left_alone(links):
    full = {key: SHARE.replace("abc123", f"full{n}") for n, key in enumerate((FIRST, SECOND, THIRD))}
    for key, link in full.items():
        links.set(key, link)
    answer = links.save("a1", True)
    assert not answer["ok"] and answer["full"]
    assert links.saved() == full


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_game_profile_is_one_save_to_the_profile_it_was_opened_in():
    source = (Path(__file__).parents[1] / "src/webapp/scripts/tabs/tools.js").read_text(encoding="utf-8")
    code = source[source.index("const FINDER_PROFILE_FILTERS"):source.index("async function refreshServerFinderStatus")]
    script = """
const saves = [], FINDER_PAGE_SIZE = 5, serverFinder = {profile: "a"};
const values = {"server-finder-profile-color": "Blue", "server-finder-profile-bees": "45",
  "server-finder-profile-level": "", "server-finder-ssa": "yes"};
const box = {style: {}};
const document = {getElementById: (id) => id === "server-finder-profile" ? box
  : {id, max: "50", value: values[id], type: /bees|level/.test(id) ? "number" : "div"}, addEventListener: () => {}};
const eel = {saveDictProfileSettings: (...save) => async () => saves.push(save)};
const finderValue = (id) => values[id], finderGearInputs = () => ["ssa"], trackSave = (save) => save;
const shown = {}, setFinderValue = (id, value) => { shown[id] = value; }, renderServerFinder = () => {};
// another profile was selected while this one was saved
const cachedSettings = {server_finder_hive_color: "Red", server_finder_bees: 30, server_finder_level: 9};
// this read answers last but is older than the one the cache holds
const loadAllSettings = async () => ({server_finder_hive_color: "White", server_finder_bees: 1, server_finder_level: 1});
""" + code + "saveFinderProfile().then(() => console.log(JSON.stringify([saves, shown])));"
    saves, shown = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert saves == [[{"server_finder_gear": {"ssa": "yes"}, "server_finder_hive_color": "Blue",
                       "server_finder_bees": 45, "server_finder_level": 0}, "a"]]
    assert shown == {"server_finder_hive_color": "Red", "server_finder_bees": 30, "server_finder_level": 9}


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_game_profile_opens_with_the_values_of_the_profile_it_saves_to():
    source = (Path(__file__).parents[1] / "src/webapp/scripts/tabs/tools.js").read_text(encoding="utf-8")
    code = source[source.index("const FINDER_PROFILE_FILTERS"):source.index("function closeFinderProfile")]
    script = """
let selected = "a", reads = 0;
const serverFinder = {}, shown = {}, box = {style: {}, querySelector: () => ({focus: () => {}})};
const document = {getElementById: () => box}, finderGearInputs = () => [];
const setFinderValue = (id, value) => { shown[id] = value; };
const eel = {getCurrentProfile: () => async () => selected};
const loadAllSettings = async () => {
  if (!reads++) selected = "b"; // switched from Discord between the two reads
  return {server_finder_hive_color: selected};
};
""" + code + "openFinderProfile().then(() => console.log(JSON.stringify([serverFinder.profile, shown['server-finder-profile-color']])));"
    assert json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout) == ["b", "b"]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
@pytest.mark.parametrize("backup, result, states, kept", [
    (False, {"ok": True}, [["x", "", "", ""], ["x", "z", "", ""], ["y", "x", "", ""]], [True, True, False]),
    (False, {"ok": True}, [["y", "", "", ""]], [False]),  # replaced before the page read the links back
    (True, {"ok": True}, [["y", "x", "", ""], ["y", "", "", ""]], [True, False]),
    (True, {"ok": False, "full": True}, [["", "1", "2", "3"], ["", "1", "", "3"]], [True, False]),
    (True, {"ok": False, "full": True}, [["", "1", "", "3"]], [False]),
])
def test_a_save_message_stays_only_while_it_is_true(backup, result, states, kept):
    source = (Path(__file__).parents[1] / "src/webapp/scripts/tabs/tools.js").read_text(encoding="utf-8")
    code = (source[source.index("function setFinderMessage"):source.index("// hive colour, bees and level are the same")]
            + source[source.index("function saveFinderLink"):source.index("async function joinFinderServer")])
    script = f"const backup = {json.dumps(backup)}, result = {json.dumps(result)}, states = {json.dumps(states)};" + """
const serverFinder = {version: 1}, trackSave = (save) => save, renderServerFinder = () => {};
result.message = "Done";
const layoutFinderList = () => {}, finderFilterKey = () => "";
const eel = {saveFinderLink: () => async () => result, getServerFinderState: () => async () => ({version: 1, saved: states[0]})};
""" + code + """saveFinderLink({id: "a1", target: "x"}, backup).then(() => console.log(JSON.stringify(states.map((saved) => {
  applyFinderState({version: 1, saved});
  return !!serverFinder.message;
}))));"""
    assert json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout) == kept


def test_a_gifted_bee_is_named_once():
    def bees(required, gifted):
        rows = [{"name": name, "count": count, "gifted": needed} for name, count, needed in required]
        return parseServers({"servers": [row(requirements={"required_bees": rows, "gifted_bees": gifted})]})[0]["requiredBees"]
    assert bees([("Fuzzy Bee", 1, 1), ("Vector Bee", 2, 1)], {"fuzzy": 1, "other": ["Vector Bee"]}) == [
        "1x Fuzzy Bee (1 gifted)", "2x Vector Bee (1 gifted)"]
    assert bees([("Fuzzy Bee", 1, 0)], {"fuzzy": 1}) == ["1x Fuzzy Bee", "1x gifted Fuzzy Bee"]
    assert bees([("Fuzzy Bee", 3, 1)], {"fuzzy": 2}) == ["3x Fuzzy Bee (1 gifted)", "2x gifted Fuzzy Bee"]
    assert bees([], {"fuzzy": 10 ** 9}) == ["1000000x gifted Fuzzy Bee"]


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


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_picking_a_field_keeps_servers_for_any_field():
    source = (Path(__file__).parents[1] / "src/webapp/scripts/tabs/tools.js").read_text(encoding="utf-8")
    code = source[source.index("function finderMatches"):source.index("function finderNeeds")]
    script = """
const values = {server_finder_hive_color: "any", "server-finder-field": "Pine Tree"};
const finderValue = (id) => values[id] || "", finderProfile = () => ({}), finderProfileIsSet = () => false;
const document = {getElementById: () => ({checked: false})};
const serverFinder = {servers: ["Pine Tree", "Any", "Rose"].map((field) => ({field, hiveColor: "Any", updated: ""}))};
""" + code + "console.log(JSON.stringify(finderMatches().map((server) => server.field)));"
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == ["Pine Tree", "Any"]


def test_only_a_real_true_bans_a_bee_and_a_broken_row_is_skipped():
    rows = ["broken", {"name": "Demon Bee", "notAllowed": "false", "count": 2}]
    server = parseServers({"servers": [row(requirements={"required_bees": rows})]})[0]
    assert server["requiredBees"] == ["2x Demon Bee"]
    assert [rule["banned"] for rule in server["beeRules"]] == [False]


@pytest.mark.parametrize("cancelled, opened", [(True, []), (False, ["roblox://x"])])
def test_a_cancelled_windows_join_does_not_open_the_link(monkeypatch, cancelled, opened):
    from modules.misc import appManager
    links = []
    monkeypatch.setattr(appManager, "noteOpenRoblox", lambda: None)
    monkeypatch.setattr(appManager, "roblox_launcher", SimpleNamespace(open_link=links.append), raising=False)
    appManager.openDeeplinkWin("roblox://x", lambda: cancelled)
    assert links == opened
