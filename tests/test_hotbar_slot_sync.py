"""The Boost page keeps the hotbar and the settings that name its slots together."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / "src/webapp/scripts"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# Runs the real slot code on fake settings. Every load and save takes a moment, as it does in the app.
PAGE = """
const fs = require("fs"), vm = require("vm");
const script = fs.readFileSync(process.argv[1] + "/script.js", "utf8");
const boost = fs.readFileSync(process.argv[1] + "/tabs/boost.js", "utf8");
const settings = JSON.parse(process.argv[2]);
const shown = {}, rejected = [];
const wait = () => new Promise((done) => setTimeout(done, 2));
Object.assign(globalThis, {
  slotArray: [1, 2, 3, 4, 5, 6, 7],
  document: { getElementById: () => null, querySelectorAll: () => [] },
  getInputValueFromElement: (ele) => ele.value,
  loadAllSettings: async () => { await wait(); return { ...settings }; },
  saveSettingValue: async (type, id, value) => { await wait(); settings[id] = value; return true; },
  rejectSettingChange: async (id) => { rejected.push(id); },
  loadInputs: (values) => Object.assign(shown, values),
  alert: () => {},
});
const slice = (from, to) => script.slice(script.indexOf(from), script.indexOf(to));
vm.runInThisContext(boost.slice(boost.indexOf("const boostHotbarItems"), boost.indexOf("const boostHotbarItemOptions"))
  + boost.slice(boost.indexOf("const sprinklerItem"), boost.indexOf("//a slot without an item saved shows"))
  + slice("let hotbarSlotSaves", "async function finishSettingSaves") + slice("async function saveSettingNow(", "//returns a object based on"));
Promise.all(JSON.parse(process.argv[3]).map(([id, value]) =>
  saveSettingNow({ dataset: { settingId: id }, value }, "profile"))).then((saved) => {
  console.log(JSON.stringify({ settings, shown, rejected, saved }));
});
"""


def save(settings, *changes):
    """Make the changes at once, as a quick user does, and return what was saved, shown and rejected."""
    settings = {"sprinkler_slot": 7, "AFB_dice": "field dice", **settings}
    run = subprocess.run(["node", "-e", PAGE, str(SCRIPTS), json.dumps(settings), json.dumps(changes)],
                         capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


def test_glitter_from_wherever_it_is_leaves_the_hotbar_alone():
    result = save({"hotbar4_item": "glitter", "glitter_slot": 4, "AFB_slotG": 4, "tad_alt_glitter_slot": 4}, ["AFB_slotG", 0])
    assert result["settings"]["hotbar4_item"] == "glitter"
    assert result["settings"]["AFB_slotG"] == 0


def test_an_inventory_item_cannot_move_onto_the_sprinklers_slot():
    row = {"hotbar7_item": "glitter", "hotbar7_from_inventory": True}
    result = save(row, ["hotbar7_from_inventory", False])
    assert result["rejected"] == ["hotbar7_from_inventory"] and result["settings"]["hotbar7_from_inventory"] is True
    assert save({**row, "hotbar7_item": "none"}, ["hotbar7_from_inventory", False])["rejected"] == []
    assert save(row, ["hotbar7_item", "other"])["rejected"] == ["hotbar7_item"]  # it can't come from the inventory


def test_two_quick_changes_cannot_both_take_one_slot():
    result = save({"hotbar3_item": "none"}, ["sprinkler_slot", 3], ["hotbar3_item", "glue"])
    assert result["saved"] == [True, False]
    assert result["settings"]["sprinkler_slot"] == 3
    assert result["settings"]["hotbar3_item"] == "sprinkler builder"


def test_the_page_shows_the_last_of_two_quick_changes():
    result = save({"glitter_slot": 1, "hotbar1_item": "glitter"}, ["glitter_slot", 2], ["glitter_slot", 5])
    for id in ("glitter_slot", "AFB_slotG", "hotbar5_item", "hotbar2_item"):
        assert result["shown"][id] == result["settings"][id]
    assert result["settings"]["glitter_slot"] == 5 and result["settings"]["hotbar2_item"] == "none"


@pytest.mark.parametrize("slots, expected", [
    ({"AFB_slotD": 2}, 2),  # Field Dice is saved in the sprinkler's slot, so it isn't followed there
    ({"AFB_slotD": 7}, 0),  # Smooth Dice had the slot the sprinkler is in now
    ({"AFB_slotD": 2, "hotbar4_item": "field dice"}, 4),
])
def test_auto_field_boost_never_takes_the_sprinklers_slot(slots, expected):
    result = save({"hotbar7_item": "field dice", **slots}, ["AFB_dice", "field dice"])
    assert result["settings"]["AFB_slotD"] == expected
    assert result["settings"]["sprinkler_slot"] == 7
