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
const settings = JSON.parse(process.argv[2]), filled = JSON.parse(process.argv[4]);
const shown = {}, rejected = [], alerts = [];
const wait = () => new Promise((done) => setTimeout(done, 2));
Object.assign(globalThis, {
  slotArray: [1, 2, 3, 4, 5, 6, 7],
  document: { getElementById: (id) => (filled[id] ? { dataset: { filled: filled[id] } } : null), querySelectorAll: () => [] },
  getInputValueFromElement: (ele) => ele.value,
  loadAllSettings: async () => { await wait(); return { ...settings }; },
  saveSettingValue: async (type, id, value) => { await wait(); settings[id] = value; return true; },
  rejectSettingChange: async (id) => { rejected.push(id); },
  loadInputs: (values) => Object.assign(shown, values),
  alert: (text) => alerts.push(text),
});
const slice = (from, to) => script.slice(script.indexOf(from), script.indexOf(to));
vm.runInThisContext(boost.slice(boost.indexOf("const boostHotbarItems"), boost.indexOf("const boostHotbarItemOptions"))
  + boost.slice(boost.indexOf("const sprinklerItem"), boost.indexOf("//a slot without an item saved shows"))
  + slice("let hotbarSlotSaves", "async function finishSettingSaves") + slice("async function saveSettingNow(", "//returns a object based on"));
Promise.all(JSON.parse(process.argv[3]).map(([id, value]) =>
  saveSettingNow({ dataset: { settingId: id }, value }, "profile"))).then((saved) => {
  console.log(JSON.stringify({ settings, shown, rejected, saved, alerts }));
});
"""


def save(settings, *changes, filled={}):
    """Make the changes at once, as a quick user does, and return what was saved, shown and rejected."""
    settings = {"sprinkler_slot": 7, "AFB_dice": "field dice", **settings}
    run = subprocess.run(["node", "-e", PAGE, str(SCRIPTS), json.dumps(settings), json.dumps(changes), json.dumps(filled)],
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


def test_gumdrops_picked_in_a_second_slot_leave_the_first():
    """Goo pressed one slot and the Glue Dispenser the other."""
    for change in (["hotbar5_item", "gumdrops"], ["goo_slot", 5]):
        settings = save({"goo_slot": 2, "hotbar2_item": "gumdrops", "hotbar2_use_when": "gathering"}, change)["settings"]
        assert settings["goo_slot"] == 5
        assert settings["hotbar2_item"] == "none"
        assert settings["hotbar2_use_when"] == "never"  # its timer kept pressing the slot


@pytest.mark.parametrize("change", [["hotbar5_item", "gumdrops"], ["goo_slot", 5]])
def test_gumdrops_only_shown_in_a_slot_stop_its_timer_too(change):
    """An older profile names the slot in Gumdrop Slot alone, and Boost shows the item there."""
    row = {"goo_slot": 3, "hotbar3_item": "none", "hotbar3_use_when": "gathering"}
    settings = save(row, change, filled={"hotbar3_item": "gumdrops"})["settings"]
    assert settings["goo_slot"] == 5
    assert settings["hotbar3_use_when"] == "never"


def test_a_copy_used_from_the_inventory_stays():
    row = {"hotbar2_item": "glitter", "hotbar2_from_inventory": True}
    assert save(row, ["hotbar5_item", "glitter"])["settings"]["hotbar2_item"] == "glitter"


@pytest.mark.parametrize("change", [["glitter_slot", 3], ["hotbar3_item", "glitter"], ["sprinkler_slot", 3], ["hotbar3_item", "other"]])
def test_putting_an_item_over_the_gumdrops_asks_for_their_new_slot(change):
    """Gumdrops can't come from the inventory, so goo would press the other item."""
    row = {"goo_slot": 3, "hotbar3_item": "gumdrops"}
    alerts = save(row, change)["alerts"]
    assert len(alerts) == 1 and "Gumdrop Slot still says 3" in alerts[0]
    moved = save({**row, "hotbar5_item": "gumdrops"}, change)
    assert moved["alerts"] == [] and moved["settings"]["goo_slot"] == 5


@pytest.mark.parametrize("enabled", [True, False])
def test_putting_an_item_over_the_magic_beans_asks_for_their_new_slot(enabled):
    row = {"goo_slot": 3, "sprouts_enable": enabled, "sprouts_magic_bean_slot": 1}
    alerts = save(row, ["hotbar1_item", "glue"])["alerts"]
    assert [("Magic Bean Slot still says 1" in alert) for alert in alerts] == [True] * enabled
    assert save(row, ["hotbar1_item", "other"])["alerts"] == []  # the hotbar calls them "Other"


@pytest.mark.parametrize("dice", ["smooth dice", "loaded dice"])
@pytest.mark.parametrize("change, slot", [
    (["sprinkler_slot", 4], 0), (["hotbar4_item", "field dice"], 0),
    (["hotbar4_item", "none"], 4), (["hotbar4_item", "other"], 4),
])
def test_dice_whose_slot_is_taken_come_from_the_inventory(dice, change, slot):
    assert save({"AFB_dice": dice, "AFB_slotD": 4, "hotbar4_item": "glue"}, change)["settings"]["AFB_slotD"] == slot


@pytest.mark.parametrize("dice", ["smooth dice", "loaded dice"])
@pytest.mark.parametrize("item, slot", [("field dice", 0), ("none", 4), ("other", 4)])
def test_changing_the_dice_leaves_the_field_dice_slot(dice, item, slot):
    row = {"AFB_dice": "field dice", "AFB_slotD": 4, "hotbar4_item": item}
    result = save(row, ["AFB_dice", dice])["settings"]
    assert (result["AFB_slotD"], result["hotbar4_item"]) == (slot, item)
