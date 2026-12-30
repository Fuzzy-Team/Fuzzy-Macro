"""Short lists show every option, and still read and save as a dropdown does."""
import json
import re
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


def test_the_start_location_pad_saves_every_location_the_macro_knows():
    from modules.quest_planning import OBJECTIVE_SETTING_CHOICES
    html = run('settingRowHTML(settingStartLocation("start_location", "distance", "field"), 0)')
    pad, distance = html.split('id="distance"')
    values = lambda part: re.findall(r' data-value="([^"]+)" title|class="option"[^>]* data-value="(\d+)"', part)
    assert {name for name, _ in values(pad)} == set(OBJECTIVE_SETTING_CHOICES["start_location"])
    assert [number for _, number in values(distance)] == list(OBJECTIVE_SETTING_CHOICES["distance"])


def test_the_flower_count_uses_the_macros_field_sizes():
    from modules.macro.game_data import startLocationDimensions
    source = (SCRIPTS / "script.js").read_text(encoding="utf8")
    start, end = source.index("const fieldWalkTimes"), source.index("// say what the start location settings add up to")
    sizes, *texts = run(source[start:end] + """;
        [fieldWalkTimes, startLocationFlowers("strawberry", "lower right", 7), startLocationFlowers("strawberry", "top", 10),
         startLocationFlowers("dandelion", "left", 1), startLocationFlowers("rose", "center", 5), startLocationFlowers("hive hub", "left", 5)]""")
    assert sizes == {field: size for field, size in startLocationDimensions.items() if field != "hive hub"}
    assert texts == ["6 flowers right and 5 down", "7 flowers up", "1 flower left", "", ""]


QUEST_POPUP = """
const fs = require("fs"), vm = require("vm"), saved = [];
Object.assign(globalThis, { document: { addEventListener() {} } });
vm.runInThisContext(fs.readFileSync(process.argv[1] + "/ui-builder.js", "utf8"));
const html = buildInput("quest_mapping_size", { name: "dropdown", data: ["Auto", "M"], triggerFunction: "", choices: "" })
  + buildInput("quest_mapping_mins", { name: "textbox", inputType: "float", triggerFunction: "" })
  // the ids the options get once the menu has been used
  + '<div class="option" id="quest_mapping_size-option-0">';
const parts = [...html.matchAll(/<(\\w+)([^>]*)>/g)].map(([, tag, rest]) => ({
  tag, id: rest.match(/\\bid ?= ?"?([\\w-]+)/)?.[1] || "", classes: rest.match(/class ?= ?"([^"]*)"/)?.[1].split(" ") || [],
}));
for (const part of parts) part.dataset = { settingId: part.id.replace("quest_mapping_", "quest_objective_pollen_red_") };
// only what the page's selector needs: a tag or class, and the start of the id
document.querySelectorAll = (list) => parts.filter((part) => list.split(",").some((one) => {
  const [, name, start] = one.trim().match(/^#quest-gather-modal ([.\\w-]*)\\[id\\^="([^"]+)"\\]$/);
  return part.id.startsWith(start) && (!name || name === part.tag || (name[0] === "." && part.classes.includes(name.slice(1))));
}));
Object.assign(globalThis, {
  getInputValueFromElement: () => "m", closeQuestGatherSettings() {}, showQuestObjectiveTiles() {}, loadAllSettings: async () => ({}),
  eel: { saveDictProfileSettings: (changes) => async () => { saved.push(changes); } },
});
const quests = fs.readFileSync(process.argv[1] + "/tabs/quests.js", "utf8");
const cut = (start) => quests.slice(quests.indexOf(start), quests.indexOf("\\n}", quests.indexOf(start)) + 2);
vm.runInThisContext(cut("function questGatherInputs") + "\\n" + cut("async function saveQuestGatherSettings"));
saveQuestGatherSettings().then(() => console.log(JSON.stringify(saved)));
"""


def test_the_quest_popup_saves_only_its_settings():
    """The menus' own ids were sent as settings, and one unknown setting refuses them all."""
    result = subprocess.run(["node", "-e", QUEST_POPUP, str(SCRIPTS)], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [{"quest_objective_pollen_red_size": "m", "quest_objective_pollen_red_mins": "m"}]


def test_every_pollen_objective_has_a_color_or_an_icon():
    from modules.quest_planning import gather_objective_types, load_quest_catalog
    source = (SCRIPTS / "tabs/quests.js").read_text(encoding="utf-8")
    start = source.index("const questObjectiveIcons = {")
    icons = run(source[start:source.index("\n};", start) + 3] + "\nquestObjectiveIcons")
    pollen = {item["value"][7:] for item in gather_objective_types(load_quest_catalog()) if item["value"].startswith("pollen_") and not item.get("field")}
    assert {"red", "honey", "conversion"} <= pollen
    assert {name for name in pollen if f"pollen_{name}" not in icons} == {"any", "blue", "red", "white"}
    missing = [icon for icon in icons.values() if not (SCRIPTS.parent / "assets/items" / f"{icon}.png").is_file()]
    assert missing == []


@pytest.mark.parametrize("typed, shown, picked", [
    ("", ["None", "Gifted Gold Egg", "Gold Egg", "Box O Frogs"], None),
    ("Egg gold", ["Gifted Gold Egg", "Gold Egg"], "Gifted Gold Egg"),
    # what Enter picks starts with the text, even below another match
    ("gold egg", ["Gifted Gold Egg", "Gold Egg"], "Gold Egg"),
    ("box-o", ["Box O Frogs"], "Box O Frogs"),
    ("honey", [], None),
])
def test_a_searchable_dropdown_shows_what_is_typed(typed, shown, picked):
    html = run('buildInput("x", settingSearchDropdown("x", "Name", "", ["None"]).type)')
    assert "dropdown-search" in html and "dropdown-search" not in run('buildInput("x", settingDropdown("x", "Name", "", ["None"]).type)')
    source = (SCRIPTS / "script.js").read_text(encoding="utf8")
    start, end = source.index("function filterDropdown("), source.index("function highlightDropdownOption(")
    result = run(source[start:end] + """;
        let picked = null, none = false;
        globalThis.highlightDropdownOption = (area, options, option) => { picked = option?.textContent ?? null; };
        const options = ["None", "Gifted Gold Egg", "Gold Egg", "Box O Frogs"].map((textContent) => ({ textContent, style: {} }));
        const area = { nextElementSibling: { firstElementChild: { children: options, classList: { toggle: (_, on) => { none = on; } } } } };
        filterDropdown({ value: """ + json.dumps(typed) + """, closest: () => area, removeAttribute() {} });
        [options.filter((x) => x.style.display !== "none").map((x) => x.textContent), picked, none]""")
    assert result == [shown, picked, not shown]
