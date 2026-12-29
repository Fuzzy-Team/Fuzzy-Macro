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
