import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "src/webapp/scripts/script.js"

# Runs the real recording functions with a stand-in box, then reports the background they left on it.
PAGE = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const part = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const display = {};
const box = { dataset: {}, style: { background: "var(--textbox-bg)" }, querySelector: () => display };
globalThis.document = { getElementById: () => box, addEventListener() {}, removeEventListener() {} };
globalThis.window = {};
globalThis.setTimeout = () => {};
globalThis.handleKeybindKeyDown = globalThis.handleKeybindKeyUp = globalThis.handleKeybindClickOutside = () => {};
eval(part("let keybindRecording", "function handleKeybindClickOutside")
  + part("function stopKeybindRecording", "function handleKeybindKeyDown")
  + `startKeybindRecording("box");
     const during = { ...box.style };
     stopKeybindRecording();
     console.log(JSON.stringify([during, box.style]));`);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_recording_a_keybind_keeps_the_theme_background():
    run = subprocess.run(["node", "-e", PAGE, str(SCRIPT)], capture_output=True, text=True, check=True)
    for style in json.loads(run.stdout):
        assert style["background"] == "var(--textbox-bg)"
        assert "backgroundColor" not in style


VALIDATION = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const settings = JSON.parse(process.argv[4]);
globalThis.document = {
  querySelectorAll: () => [{id: "alarm0"}],
  getElementById: (id) => settings[id] ? {dataset: {keybind: settings[id]}} : null,
};
console.log(eval(source.slice(source.indexOf("const keybindModifierOrder"), source.indexOf("async function saveKeybind"))
  + "keybindValidationError(process.argv[2], process.argv[3])"));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("binding,setting,saved,conflict", [
    ("Shift+F8", "start_keybind", {"stop_keybind": "F8"}, "Stop Macro"),
    ("F8", "stop_keybind", {"start_keybind": "Shift+F8"}, "Start Macro"),
    ("Alt+Shift+F8", "pause_keybind", {"stop_keybind": "F8+Alt"}, "Stop Macro"),
    ("F8+F9", "autoclicker_keybind", {"stop_keybind": "F8"}, "Stop Macro"),
    ("Shift+F8", "stop_keybind", {"start_keybind": "F8"}, ""),
    ("Shift+F9", "start_keybind", {"stop_keybind": "F8"}, ""),
    ("Shift+F8", "start_keybind", {"stop_keybind": ""}, ""),
    ("Shift+F8", "alarm0", {"stop_keybind": "F8"}, "Stop Macro"),
    ("F8", "stop_keybind", {"alarm0": "Shift+F8"}, "an alarm"),
    ("F8", "alarm0", {"stop_keybind": "F8"}, "Stop Macro"),
    ("F8", "autoclicker_keybind", {"start_keybind": "F8"}, "Start Macro"),
])
def test_keybind_validation_accounts_for_stop_priority(binding, setting, saved, conflict):
    run = subprocess.run(["node", "-e", VALIDATION, str(SCRIPT), binding, setting, json.dumps(saved)],
                         capture_output=True, text=True, check=True)
    if conflict:
        assert conflict in run.stdout
    else:
        assert run.stdout.strip() == ""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("event,name", [
    ({"code": "KeyG", "key": "g"}, "G"),
    ({"code": "KeyG", "key": "\u00a9"}, "G"),  # Option+G on a Mac
    ({"code": "Digit1", "key": "!"}, "1"),
    ({"code": "Numpad1", "key": "1"}, "Numpad1"),
    ({"code": "AltRight", "key": "AltGraph"}, "Alt"),
])
def test_recorded_keys_get_the_names_the_listener_uses(event, name):
    page = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
console.log(eval(source.slice(source.indexOf("const keybindModifierOrder"), source.indexOf("function sortKeybindKeys"))
  + "keybindKeyFromEvent(JSON.parse(process.argv[2]))"));
"""
    run = subprocess.run(["node", "-e", page, str(SCRIPT), json.dumps(event)], capture_output=True, text=True, check=True)
    assert run.stdout.strip() == name


RECORDING = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const part = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const [id, keys, settings] = JSON.parse(process.argv[2]);
const handlers = {}, writes = [], alerts = [];
const boxes = Object.fromEntries(Object.entries(settings).map(([id, keybind]) => {
  const display = {};
  return [id, {id, dataset: {keybind}, style: {}, querySelector: () => display,
    getAttribute: () => "writeBinding(this)"}];
}));
const document = {
  addEventListener: (name, fn) => { handlers[name] = fn; },
  removeEventListener: (name) => { delete handlers[name]; },
  getElementById: (id) => boxes[id],
  querySelectorAll: () => [],
};
const window = {}, setTimeout = () => {}, alert = (error) => alerts.push(error);
const writeBinding = (box) => writes.push(box.dataset.keybind);
const loadAllSettings = async () => settings;
const event = {preventDefault() {}, stopPropagation() {}};
eval(part("const keybindModifierOrder", "// Function to check if current key combination")
  + part("let keybindRecording", "/*\\n=============================================\\nImage Zoom Functionality")
  + `startKeybindRecording(id);
     for (const [code, key] of keys) handlers.keydown({...event, code, key});
     handlers.keyup(event);
     console.log(JSON.stringify([alerts, writes, boxes[id].dataset.keybind]));`);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("setting,keys,saved,conflict,accepted", [
    ("stop_keybind", [("Equal", "+"), ("F8", "F8")],
     {"start_keybind": "F8+F9", "stop_keybind": "F3"}, "Start Macro", None),
    ("stop_keybind", [("ShiftLeft", "Shift"), ("Equal", "+"), ("F8", "F8")],
     {"start_keybind": "Shift++F8+F9+", "stop_keybind": "F3"}, "Start Macro", None),
    ("start_keybind", [("ShiftLeft", "Shift"), ("Equal", "+"), ("F8", "F8"), ("F9", "F9")],
     {"start_keybind": "F1", "stop_keybind": "Shift+++F8"}, "Stop Macro", None),
    ("start_keybind", [("ShiftLeft", "Shift"), ("F8", "F8"), ("F9", "F9")],
     {"start_keybind": "F1", "stop_keybind": "Shift+++F8"}, "Stop Macro", None),
    ("stop_keybind", [("ShiftLeft", "Shift"), ("Equal", "+"), ("F8", "F8")],
     {"start_keybind": "F8", "stop_keybind": "F3"}, "", "Shift+++F8"),
    ("start_keybind", [("F8", "F8")],
     {"start_keybind": "F1", "stop_keybind": "+++"}, "", "F8"),
], ids=["recorded-plus-stop", "recorded-plus-stop-saved-gaps", "recorded-plus-action-saved-gaps",
        "recorded-action-saved-gaps", "reverse-overlap-keeps-serialization", "no-parsed-stop-keys"])
def test_recording_compares_stop_as_the_listener_parses_it(setting, keys, saved, conflict, accepted):
    run = subprocess.run(["node", "-e", RECORDING, str(SCRIPT), json.dumps([setting, keys, saved])],
                         capture_output=True, text=True, check=True)
    alerts, writes, binding = json.loads(run.stdout)
    if conflict:
        assert len(alerts) == 1 and conflict in alerts[0]
        assert not writes
        assert binding == saved[setting]
    else:
        assert not alerts
        assert writes == [accepted]
        assert binding == accepted


CLICK_AWAY = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const part = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const display = {}, handlers = {};
const box = { dataset: { keybind: process.argv[2] }, style: {}, querySelector: () => display, contains: () => false };
const document = { getElementById: () => box, addEventListener: (name, fn) => { handlers[name] = fn; }, removeEventListener() {} };
const window = {}, setTimeout = (fn) => fn();
eval(part("const keybindModifierOrder", "// Function to check if current key combination")
  + part("let keybindRecording", "/*\\n=============================================\\nImage Zoom Functionality")
  + `startKeybindRecording("box"); const during = display.textContent; handlers.click({}); console.log(JSON.stringify([during, display.textContent]));`);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("saved, shown", [("F9", "F9"), ("Shift+F8", "Shift + F8"), ("", "Click to record")])
def test_clicking_away_shows_the_saved_key_again(saved, shown):
    run = subprocess.run(["node", "-e", CLICK_AWAY, str(SCRIPT), saved], capture_output=True, text=True, check=True)
    during, after = json.loads(run.stdout)
    assert during.startswith("Press key combination")
    assert after == shown


LABELS = """
const fs = require("fs");
const [script, home, tools] = ["script.js", "tabs/home.js", "tabs/tools.js"].map((name) => fs.readFileSync(process.argv[1] + "/" + name, "utf8"));
const cut = (source, start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const settings = JSON.parse(process.argv[2]), made = {};
const document = { getElementById: (id) => id.endsWith("_keybind") ? null
  : made[id] ||= { parts: {}, classList: { toggle() {} }, setAttribute() {},
      querySelector(part) { return this.parts[part] ||= { textContent: "" }; } } };
const label = (id) => made[id].title;
const loadAllSettings = async () => settings, keybindIds = [];
const eel = { getRunState: () => async () => 3 };
eval(home.slice(0, home.indexOf("//toggle the start/stop/pause button"))
  + cut(tools, "async function refreshToolStopHotkey", "async function loadTools").split("\\n}\\n")[0] + "\\n}\\n"
  + cut(script, "// Function to update all keybind displays", "function stopKeybindRecording")
  + `(async () => { await updateKeybindDisplay(); const start = label("start-btn");
       renderRunButtons(6, settings); const paused = label("pause-btn");
       renderRunButtons(2, settings);
       console.log(JSON.stringify([start, paused, label("stop-btn"), made["autoclicker_stop_hotkey"]?.textContent,
                                   made["hotbar-buff-start-hotkey"]?.textContent, made["hotbar-buff-pause-hotkey"]?.textContent])); })()`);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("settings, shown", [
    ({"start_keybind": "F6", "stop_keybind": "F9", "pause_keybind": "F7", "hotbar_buff_start_keybind": "F8"},
     ["Start [F6]", "Unpause [F7]", "Stop [F9]", "F9", "F8", "F7"]),
    ({}, ["Start [F1]", "Unpause [F2]", "Stop [F3]", "F3", "F4", "F2"]),
    ({"start_keybind": "", "stop_keybind": "", "pause_keybind": "", "hotbar_buff_start_keybind": ""},
     ["Start", "Unpause", "Stop", "", "", ""]),
], ids=["changed", "defaults", "cleared"])
def test_home_and_tools_show_the_keys_that_work_now(settings, shown):
    run = subprocess.run(["node", "-e", LABELS, str(SCRIPT.parent), json.dumps(settings)], capture_output=True, text=True, check=True)
    assert json.loads(run.stdout) == shown


SWITCH = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const start = source.indexOf(process.argv[2]), end = source.indexOf("\\n}", start) + 2;
const document = { querySelector: () => null, getElementById: () => null }, window = {};
const loadAllSettings = async () => ({}), loadInputs = () => {}, updateDiscordUniversalRouteText = () => {};
let refreshed = 0;
const refreshToolStopHotkey = async () => { refreshed++; };
eval("(async () => { const refresh = " + source.slice(start, end) + "; await refresh('b'); console.log(refreshed); })()");
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("file, function", [
    ("tabs/config.js", "async function refreshAllSettings"),
    ("script.js", "async function (profile) {\n  "),
], ids=["in the app", "from Discord"])
def test_switching_profile_updates_the_keys_on_tools(file, function):
    run = subprocess.run(["node", "-e", SWITCH, str(SCRIPT.parent / file), function], capture_output=True, text=True, check=True)
    assert run.stdout.split()[-1] == "1"
