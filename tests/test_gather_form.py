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
