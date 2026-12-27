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
