import json
import shutil
import subprocess
from pathlib import Path

import pytest

BOOST = Path(__file__).parents[1] / "src/webapp/scripts/tabs/boost.js"

PAGE = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const [fields, enabled, field] = JSON.parse(process.argv[2]);
const DEFAULTS = { "pine tree": { shape: "defaults" }, rose: { shape: "rose defaults" } };
const saved = {};
const eel = {
  loadFields: () => async () => DEFAULTS,
  loadGatherEntry: (index) => async () => ({ shape: `entry ${index}`, width: 7 }),
  saveDictProfileSettings: (values) => async () => Object.assign(saved, values),
};
const loadAllSettings = async () => ({ fields, fields_enabled: enabled, tad_alt_default_field: field });
const loadInputs = () => {}, showTadAltDefaultPatterns = () => {}, setTimeout = () => {};
const button = { classList: { contains: () => false, add() {}, remove() {} } };
eval(source.slice(source.indexOf("async function copyHostFieldSettingsToTadAlt"), source.indexOf("function clearAFBData"))
  + `copyHostFieldSettingsToTadAlt(button).then(() => console.log(JSON.stringify([button.textContent, saved.tad_alt_gather_shape])));`);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("fields, enabled, field, copied", [
    (["rose", "pine tree"], [True, True], "pine tree", "entry 1"),
    (["pine tree", "pine tree"], [False, True], "pine_tree", "entry 1"),
    (["pine tree", "rose"], [False, False], "Pine Tree", "entry 0"),
    (["rose"], [True], "pine tree", "defaults"),
], ids=["its-entry", "enabled-first", "not-enabled", "not-in-the-list"])
def test_copy_settings_copies_what_the_gather_tab_shows(fields, enabled, field, copied):
    """It copied the field's defaults, which the Gather tab no longer saves to."""
    run = subprocess.run(["node", "-e", PAGE, str(BOOST), json.dumps([fields, enabled, field])],
                         capture_output=True, text=True, check=True)
    assert json.loads(run.stdout) == ["Copied", copied]
