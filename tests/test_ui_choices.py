"""Short lists show every option, and still read and save as a dropdown does."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / "src/webapp/scripts"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

PAGE = """
const fs = require("fs"), vm = require("vm");
Object.assign(globalThis, { document: { addEventListener() {} } });
vm.runInThisContext(fs.readFileSync(process.argv[1] + "/ui-builder.js", "utf8"));
console.log(JSON.stringify(vm.runInThisContext(process.argv[2])));
"""


def run(code):
    result = subprocess.run(["node", "-e", PAGE, str(SCRIPTS), code], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


@pytest.mark.parametrize("data, buttons", [
    (["Move On", "Rejoin"], True),
    ([1, 2, 3, 4], True),
    (['<img src="a very long path that is not part of the name.png">Field Dice', "Smooth Dice"], True),
    ([], False),
    (["Default (Poppins)"], False),
    ([1, 2, 3, 4, 5, 6], False),
    (["Always", "Every", "Every Gather", "Balloon Blessing", "Never"], False),
])
def test_only_a_few_short_options_become_buttons(data, buttons):
    html = run(f'settingRowHTML(settingDropdown("x", "Name", "", {json.dumps(data)}), 0)')
    assert ("choice-buttons" in html) is buttons
    assert ("select-menu" in html) is not buttons


def test_a_row_can_stay_a_dropdown():
    html = run('settingRowHTML({ id: "x", title: "Name", desc: "", type: { name: "dropdown", data: ["Auto", "On", "Off"], choices: "" } }, 0)')
    assert "select-menu" in html


def test_buttons_save_the_same_values_as_the_dropdown():
    row = 'settingDropdown("x", "Name", "", ["Slash (/)", { label: "Every Loop", value: "every iteration" }])'
    values = "(html) => [...html.matchAll(/data-value ?= ?\"([^\"]*)\"/g)].map((x) => x[1]).filter((x) => x !== 'none')"
    buttons, dropdown = run(f'[settingRowHTML({row}, 0), buildInput("x", {row}.type)].map({values})')
    assert buttons == dropdown == ["slash (/)", "every iteration"]


def test_a_slot_picker_offers_zero_only_when_the_item_can_be_found():
    values = "(html) => [...html.matchAll(/ data-value=\"(\\d)\"/g)].map((x) => Number(x[1]))"
    named, found = run(f'["", "Find it for me"].map((find) => settingRowHTML(settingSlot("x", "Slot", "", find), 0)).map({values})')
    assert named == [1, 2, 3, 4, 5, 6, 7]
    assert found == [0, *named]
