import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / "src/webapp/scripts"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def run_page(script):
    result = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


GATHER_PAGE = """
const handlers = {}, loaded = [];
const jq = { load: () => jq, on: (event, target, run) => { handlers[target] = run; return jq; } };
globalThis.$ = () => jq;
globalThis.alert = () => {};
globalThis.localStorage = { setItem() {} };
const heading = { childNodes: [{ nodeValue: "Gather Field" }, { nodeValue: "Guide" }],
  get firstChild() { return this.childNodes[0]; }, set innerText(text) { this.childNodes = [{ nodeValue: text }]; } };
const picker = { click() {} }, elements = { "gather-field": heading, gather: { scrollTo() {} }, field: {}, field_enable: {},
  "gather-title": {}, "remove-field-button": { setAttribute() {} } };
globalThis.document = { getElementById: (id) => elements[id] ?? null, getElementsByClassName: () => [], createElement: () => picker };
globalThis.eel = { importPatterns: () => async () => ({ saved: ["mine"] }), loadFields: () => async () => ({}),
  getCurrentProfile: () => async () => "one" };
globalThis.loadSettings = async () => ({ fields: ["rose", "clover"], fields_enabled: [true, true] });
globalThis.setDropdownValue = globalThis.setDropdownData = () => {};
globalThis.loadQuests = async () => loaded.push("quests");
globalThis.loadBoost = async () => loaded.push("boost");
"""


def gather_page(body):
    return run_page(GATHER_PAGE + (SCRIPTS / "tabs/gather.js").read_text(encoding="utf-8") + f"""
        loadGatherPatterns = loadGatherEntryInputs = async () => {{}};
        renderGatherTabs = updateGatherPatternUI = showGatherPatternOptions = getSelectedGatherPattern = () => {{}};
        (async () => {{ {body} }})();""")


def test_an_imported_pattern_is_offered_on_the_quests_and_boost_tabs():
    """Their pattern lists are filled once, so a new pattern was missing until the app was reopened."""
    assert gather_page("""
        handlers["#import-patterns-button"]({ preventDefault() {}, stopPropagation() {} });
        await picker.onchange({ target: { files: [{ name: "mine.py", text: async () => "" }] } });
        console.log(JSON.stringify(loaded));
    """) == ["quests", "boost"]


def test_switching_gather_fields_keeps_the_guide_button():
    assert gather_page("""
        await switchGatherTab({ id: "field-2", isConnected: true, classList: { add() {} }, scrollIntoView() {} });
        console.log(JSON.stringify([elements["gather-title"].textContent, ...heading.childNodes.map((node) => node.nodeValue)]));
    """) == ["Gather Field 2", "Gather Field", "Guide"]


def test_blue_ai_keeps_its_own_hive_color():
    """Blue AI starts on the blue token order, and picking a color for it must not change Mixed AI's."""
    assert gather_page("""
        const settings = { ai_token_hive_color: "all", blue_ai_token_hive_color: "blue" };
        const seen = [];
        getSelectedGatherField = () => "pine tree";
        loadAITokenSettings = async () => settings;
        setFuzzyAITokenPending = () => {};
        renderFuzzyAITokenColor = async (color) => { seen.push(color); };
        eel = { saveDictProfileSettings: (values) => async () => { seen.push(values); } };
        for (const pattern of ["blue_ai_gather", "fuzzy_ai_gather"]) {
          getSelectedGatherPattern = () => pattern;
          await showFuzzyAITokenColor();
          await saveFuzzyAITokenDrafts({ fieldName: "pine tree", profile: "a" }, "white");
        }
        console.log(JSON.stringify(seen));
    """) == ["blue", {"blue_ai_token_hive_color": "white"}, "all", {"ai_token_hive_color": "white"}]


def test_a_profile_change_reloads_the_boost_tab_behind_another_tab():
    """The kept-sticker summary still counted the last profile's stickers."""
    source = (SCRIPTS / "script.js").read_text(encoding="utf-8")
    refresh = source[source.index("window.refreshCurrentTabContent ="):source.index("eel.expose(window.refreshCurrentTabContent")]
    assert "boost" in run_page("""
        const window = globalThis, loaded = [];
        const document = { querySelector: () => null, getElementById: () => null };
        for (const name of ["Tasks", "Collect", "Boost", "Quests", "Planters"]) globalThis["load" + name] = async () => loaded.push(name.toLowerCase());
    """ + refresh + """
        window.refreshCurrentTabContent("two").then(() => console.log(JSON.stringify(loaded)));
    """)


@pytest.mark.parametrize("page, profile, loaded", [
    ("config-rules", "two", ["config-rules"]),
    ("config-rules", "one", []),  # runs after most tasks, and a reload would drop a rule that isn't saved yet
    (None, "two", []),
])
def test_a_profile_change_reloads_the_config_page_behind_another_tab(page, profile, loaded):
    """Task Rules and Profiles still showed the old profile after /swapprofile."""
    source = (SCRIPTS / "script.js").read_text(encoding="utf-8")
    refresh = source[source.index("window.refreshCurrentTabContent ="):source.index("eel.expose(window.refreshCurrentTabContent")]
    assert run_page(f"const page = {json.dumps(page and {'id': page})}, profile = {json.dumps(profile)};" + """
        let configProfile = "one";
        const window = globalThis, loaded = [];
        const document = { querySelector: (selector) => selector.startsWith("#config-placeholder") ? page : null, getElementById: () => null };
        globalThis.switchConfigTab = async (target) => loaded.push(target.id);
    """ + refresh + """
        window.refreshCurrentTabContent(profile).then(() => window.refreshCurrentTabContent(profile))
          .then(() => console.log(JSON.stringify(loaded)));
    """) == loaded


def test_clicking_beside_a_zoomed_picture_closes_it():
    """The box that centers the picture covers the whole background, so it got every click."""
    source = (SCRIPTS / "script.js").read_text(encoding="utf-8")
    zoom = source[source.index("let zoomLevel = 1;"):source.index("function zoomImageAtMouse")]
    assert run_page("""
        const element = () => ({ style: {}, appendChild() {}, addEventListener() {} });
        globalThis.document = { ...element(), body: element(), createElement: element };
    """ + zoom + """
        initializeImageZoom();
        const open = [zoomedImage, imageContainer, zoomModal].map((target) => {
          zoomModal.style.display = "block";
          zoomModal.onclick({ target });
          return zoomModal.style.display === "block";
        });
        console.log(JSON.stringify(open));
    """) == [True, False, False]


def test_the_stream_page_reconnects_after_every_failed_video(monkeypatch):
    """It waited for a fourth error, but the browser reports one and stops, so the picture stayed broken."""
    from modules.submacros.stream import cloudflaredStream

    monkeypatch.setattr(cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    page = cloudflaredStream().index("key")
    script = page[page.index("<script>") + len("<script>"):page.index("</script>")]
    requests = run_page("""
        const requests = [], timers = [];
        const retry = () => timers.splice(0).forEach((run) => run && run());
        const node = { addEventListener() {}, replaceChildren() {} };
        const img = { removeAttribute() {}, set src(url) { requests.push(url.split("&t=")[0]); } };
        globalThis.setInterval = () => {};
        globalThis.setTimeout = (run) => timers.push(run);
        globalThis.clearTimeout = (id) => { if (id) timers[id - 1] = null; };
        globalThis.fetch = () => new Promise(() => {});
        console.error = console.log;
        const print = console.log;
        console.log = () => {};
        const page = { hidden: false, addEventListener: (event, run) => { page[event] = run; }, getElementById: () => node, querySelector: () => img };
        globalThis.document = page;
    """ + script + """
        page.DOMContentLoaded();
        for (let failure = 0; failure < 2; failure++) { img.onerror(); img.onerror(); retry(); }
        page.hidden = true;
        page.visibilitychange();
        img.onerror();
        retry();
        print(JSON.stringify(requests));
    """)
    assert requests == ["/video_feed?k=key"] * 3  # one for each round of failures, none while hidden
