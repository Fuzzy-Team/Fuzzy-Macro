import json
import shutil
import subprocess
from pathlib import Path

import pytest

GATHER = Path(__file__).parents[1] / "src/webapp/scripts/tabs/gather.js"

PAGE = """
const saved = [], alerts = [], handlers = {};
const form = { shape: "skillet", width: 1, mins: 10 };
const jq = { load: () => jq, on: (event, target, run) => { handlers[target] = run; return jq; } };
globalThis.$ = () => jq;
globalThis.alert = (text) => alerts.push(text);
globalThis.confirm = () => true;
globalThis.document = { getElementById: () => null };
globalThis.getInputValue = (id) => id === "field" ? "pine tree" : form[id];
globalThis.getDropdownValue = () => "pine tree";
globalThis.generateSettingObject = () => ({ ...form });
globalThis.loadInputs = globalThis.setDropdownData = () => {};
globalThis.eel = {
  saveGatherEntry: (...data) => async () => { saved.push(data[2]); },
  saveField: (_, data) => async () => { saved.push(data); },
  getCurrentProfile: () => async () => "one",
  loadGatherEntry: () => async () => ({ shape: "skillet", width: 1, mins: 10 }),
};
"""


def run_page(body):
    script = PAGE + GATHER.read_text(encoding="utf-8") + f"""
      updateGatherPatternUI = showGatherPatternOptions = () => {{}};
      getSelectedGatherField = () => "pine tree";
      (async () => {{ {body} await new Promise(setImmediate); console.log(JSON.stringify([saved, alerts])); }})();"""
    result = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


@pytest.mark.parametrize("mins, ok", [("12.5", True), ("0", True), ("NaN", False)])
def test_a_number_that_cannot_be_read_is_not_saved(mins, ok):
    """"." was saved as nothing, and the next gather there failed on it."""
    saved, alerts = run_page(f"form.mins = {mins}; saveField();")
    assert [entry["mins"] for entry in saved] == ([float(mins)] if ok else [])
    assert alerts == ([] if ok else ["Field 1 settings were not saved: enter a number"])


def test_the_defaults_take_what_the_form_shows():
    """The button left out the form's own preset, so saving could bring back an older one for the same pattern."""
    saved, _ = run_page("""
        setActiveGatherFieldData({ pattern_presets: { e_lol: { width: 3 } } });
        await handlers["#save-field-defaults-button"]({ preventDefault() {} });
    """)
    assert saved[0]["pattern_presets"] == {"e_lol": {"width": 3}, "skillet": {"shape": "skillet", "width": 1, "mins": 10}}


@pytest.mark.parametrize("pick, stored", [(False, "red_ai_gather"), (True, "fuzzy_ai_gather")])
def test_a_color_ai_in_another_color_field_stays_saved_until_another_pattern_is_picked(pick, stored):
    """The page shows Mixed AI there, and editing the minutes saved that over Red AI."""
    script = PAGE + GATHER.read_text(encoding="utf-8") + f"""
      updateGatherPatternUI = () => {{}};
      getSelectedGatherField = () => "pine tree";
      gatherPatterns = [{{ value: "fuzzy_ai_gather" }}, {{ value: "red_ai_gather", supported_fields: ["rose"] }}];
      eel.loadGatherEntry = () => async () => ({{ shape: "red_ai_gather", width: 4, mins: 20 }});
      loadInputs = (data) => Object.assign(form, {{ shape: data.shape, width: data.width, mins: data.mins }});
      (async () => {{
        await loadGatherEntryInputs();
        const shown = form.shape;
        {"saveFieldPatternChange();" if pick else ""}
        form.mins = 21;
        saveField();
        await handlers["#save-field-defaults-button"]({{ preventDefault() {{}} }});
        await new Promise(setImmediate);
        const off = form.shape;
        showDisabledGatherPatterns = true;
        eel.loadGatherEntry = () => async () => saved[saved.length - 2];
        await loadGatherEntryInputs();
        console.log(JSON.stringify([shown, off, form.shape, ...saved.slice(-2).map((x) => [x.shape, x.mins])]));
      }})();"""
    result = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["fuzzy_ai_gather", "fuzzy_ai_gather", stored, [stored, 21], [stored, 21]]


# Four entries on a page whose Home order is still being saved
LIST = """
    globalThis.toTitleCase = (text) => text;
    const sent = [], card = { focus() {}, field: "pine tree" };
    const once = () => { let done; return [new Promise((x) => { done = x; }), done]; };
    const [order, orderSaved] = once(), [home, homeDrawn] = once();
    globalThis.document = { getElementById: () => card, getElementsByClassName: () => [1, 2, 3, 4] };
    globalThis.loadSettings = async () => ({ fields: ["pine tree", "rose", "clover", "bamboo"] });
    globalThis.settingSaves = Promise.resolve();
    globalThis.trackSave = (save) => { settingSaves = Promise.allSettled([settingSaves, save]); return save; };
    globalThis.taskListEditQueue = order;
    globalThis.loadTasks = () => home;
    const send = (name) => (...data) => async () => { sent.push([name, ...data]); };
    Object.assign(eel, { removeGatherEntry: send("remove"), moveGatherEntry: send("move") });
    switchGatherTab = async () => {};
    gatherProfile = "one";
    const settle = () => new Promise((done) => setTimeout(done, 5));
"""


def test_a_removed_field_is_the_one_that_was_confirmed():
    """The Home order can still be saving when the profile changes, and the new profile lost its field."""
    saved, _ = run_page(LIST + """
        handlers["#remove-field-button"]();
        let waited = false;
        settingSaves.then(() => { waited = true; });
        await settle();
        saved.push(waited);
        gatherProfile = "two";
        getSelectedGatherField = () => "rose";
        orderSaved(); homeDrawn(); await settle();
        saved.push(waited, ...sent);
    """)
    assert saved == [False, True, ["remove", 0, "pine tree", "one"]]


def test_an_edit_is_saved_while_home_redraws_a_new_order():
    saved, _ = run_page(LIST + """
        runFieldOperation(() => changeGatherOrder(0, 1));
        saveField(); await settle();
        const early = saved.length;
        orderSaved(); await settle();
        saveField(); await settle();
        saved.splice(0, saved.length, early, saved.length, fieldOperationRunning, ...sent);
        homeDrawn();
    """)
    assert saved == [0, 1, True, ["move", 0, "pine tree", 1, "one"]]


def test_a_moved_field_is_the_one_on_the_card():
    """Discord can swap the entry's field while the Home order is saving."""
    saved, _ = run_page(LIST + """
        changeGatherOrder(0, 1);
        loadSettings = async () => ({ fields: ["sunflower", "rose", "clover", "bamboo"] });
        orderSaved(); await settle();
        saved.splice(0, saved.length, ...sent);
    """)
    assert saved == [["move", 0, "pine tree", 1, "one"]]
