"""An alarm keybind must not hold every key of the stop keybind.

The listener stops the macro whenever every stop key is held, before it looks at any other
keybind, so a keybind that holds them all fires instead of doing its own job. The keybind
editor already refuses that for Start, Pause and the tool keybinds; these tests hold it to
the same rule for alarms, in both directions.

Both page programs read the real src/webapp/scripts/script.js and evaluate its own source,
so nothing about the functions under review is re-implemented here.
"""
import ast
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "src/webapp/scripts/script.js"
HOTKEYS = ROOT / "src/modules/controls/hotkeys.py"

node_only = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# Fakes only the DOM those functions read: one element per saved keybind, and a
# querySelectorAll that honours the attribute prefix the real code asks for.
PAGE = r"""
const source = require("fs").readFileSync(process.argv[1], "utf8");
const [keybind, currentId, saved] = JSON.parse(process.argv[2]);
const boxes = {};
for (const [id, savedKeybind] of Object.entries(saved)) {
  boxes[id] = {
    id,
    dataset: { keybind: savedKeybind },
    triggerFunction: id.startsWith("alarm-keybind-") ? "saveAlarmKeybind(this)" : "",
  };
}
globalThis.document = {
  querySelectorAll: (selector) => {
    const prefix = /^\[data-trigger-function\^='(.*)'\]$/.exec(selector);
    if (!prefix) return [];
    return Object.values(boxes).filter((box) => box.triggerFunction.startsWith(prefix[1]));
  },
  getElementById: (id) => boxes[id] || null,
};
console.log(eval(
  source.slice(source.indexOf("const keybindModifierOrder"), source.indexOf("async function saveKeybind"))
  + "JSON.stringify({ conflict: getKeybindConflict(keybind, currentId) || null,"
  + " error: keybindValidationError(keybind, currentId) })"
));
"""

# Drives the real recording handlers: the keys are typed into the box and then released.
RECORD = r"""
const source = require("fs").readFileSync(process.argv[1], "utf8");
const part = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const [id, keys, saved] = JSON.parse(process.argv[2]);
const handlers = {}, writes = [], alerts = [], displays = {};
const boxes = {};
for (const [boxId, keybind] of Object.entries(saved)) {
  boxes[boxId] = {
    id: boxId,
    dataset: { keybind },
    style: {},
    triggerFunction: boxId.startsWith("alarm-keybind-") ? "saveAlarmKeybind(this)" : "",
    querySelector: () => ({ set textContent(value) { displays[boxId] = value; } }),
    contains: () => true,
    getAttribute: () => "writeKeybind(this)",
  };
}
globalThis.document = {
  addEventListener: (name, fn) => { handlers[name] = fn; },
  removeEventListener: (name) => { delete handlers[name]; },
  getElementById: (boxId) => boxes[boxId] || null,
  querySelectorAll: (selector) => {
    const prefix = /^\[data-trigger-function\^='(.*)'\]$/.exec(selector);
    if (!prefix) return [];
    return Object.values(boxes).filter((box) => box.triggerFunction.startsWith(prefix[1]));
  },
};
globalThis.window = {};
globalThis.setTimeout = () => {};
globalThis.alert = (error) => alerts.push(error);
globalThis.writeKeybind = (box) => writes.push(box.dataset.keybind);
globalThis.loadAllSettings = async () => saved;
globalThis.updateStartButtonText = async () => {};
const event = { preventDefault() {}, stopPropagation() {} };
eval(part("const keybindModifierOrder", "// Function to check if current key combination")
  + part("let keybindRecording", "let zoomLevel = 1;")
  + `startKeybindRecording(id);
     for (const [code, key] of keys) handlers.keydown({ ...event, code, key });
     handlers.keyup(event);
     console.log(JSON.stringify([alerts, writes, boxes[id].dataset.keybind]));`);
"""


def check(binding, setting, saved):
    """Return the conflict id and the message the real keybind editor reports."""
    run = subprocess.run(
        ["node", "-e", PAGE, str(SCRIPT), json.dumps([binding, setting, saved])],
        capture_output=True, text=True, check=True,
    )
    return json.loads(run.stdout)


def record(setting, keys, saved):
    """Type `keys` into the box for `setting` and return (alerts, writes, saved value)."""
    run = subprocess.run(
        ["node", "-e", RECORD, str(SCRIPT), json.dumps([setting, keys, saved])],
        capture_output=True, text=True, check=True,
    )
    return json.loads(run.stdout)


@node_only
@pytest.mark.parametrize("binding,saved,conflict", [
    ("Ctrl+F3", {"stop_keybind": "F3"}, "Stop Macro"),
    ("Shift+Alt+F8", {"stop_keybind": "Alt+F8"}, "Stop Macro"),
    ("F3+F4", {"stop_keybind": "F3"}, "Stop Macro"),
    ("Ctrl+F3", {"stop_keybind": "F3", "start_keybind": "F1", "alarm-keybind-1": "F6"}, "Stop Macro"),
], ids=["modifier-around-stop", "extra-modifier", "second-key", "other-rows-present"])
def test_an_alarm_keybind_may_not_hold_every_stop_key(binding, saved, conflict):
    result = check(binding, "alarm-keybind-0", saved)
    assert result["conflict"] == "stop_keybind"
    assert conflict in result["error"]


@node_only
@pytest.mark.parametrize("binding,saved", [
    ("F3", {"alarm-keybind-0": "Ctrl+F3"}),
    ("Alt+F8", {"alarm-keybind-0": "Shift+Alt+F8"}),
    ("F3", {"alarm-keybind-0": "Ctrl+F3", "alarm-keybind-1": "F6"}),
], ids=["alarm-holds-modifier", "alarm-holds-all", "one-of-two-alarms"])
def test_stop_may_not_be_recorded_under_an_alarm_that_holds_it(binding, saved):
    result = check(binding, "stop_keybind", saved)
    assert result["conflict"] == "alarm-keybind-0"
    assert "an alarm" in result["error"]


@node_only
@pytest.mark.parametrize("binding,setting,saved", [
    ("F6", "alarm-keybind-0", {"stop_keybind": "F3"}),
    ("F3", "alarm-keybind-0", {"stop_keybind": "Ctrl+F3"}),
    ("Alt+F9", "alarm-keybind-0", {"stop_keybind": "Alt+F8"}),
    ("F8", "alarm-keybind-0", {"stop_keybind": "Alt+F8"}),
    ("Ctrl+F3", "alarm-keybind-0", {"alarm-keybind-0": "Ctrl+F3"}),
    ("F3", "stop_keybind", {"alarm-keybind-0": ""}),
    ("Ctrl+F3", "alarm-keybind-0", {"stop_keybind": ""}),
    ("Shift+F9", "start_keybind", {"stop_keybind": "F8"}),
    ("Shift+F8", "stop_keybind", {"start_keybind": "F8"}),
    ("Shift+F8", "pause_keybind", {"alarm-keybind-0": "Ctrl+F8"}),
], ids=["unrelated-key", "stop-holds-the-alarm-instead", "shares-one-modifier",
        "shares-the-plain-key-only", "same-keybind-as-itself", "stop-next-to-an-empty-alarm",
        "alarm-next-to-an-empty-stop", "start-shares-no-key", "stop-holds-start-instead",
        "pause-and-alarm-share-a-key"])
def test_keybinds_that_do_not_hold_every_stop_key_are_still_accepted(binding, setting, saved):
    result = check(binding, setting, saved)
    assert result["conflict"] is None
    assert result["error"] == ""


@node_only
@pytest.mark.parametrize("binding,setting,saved,message", [
    ("Shift+F8", "start_keybind", {"stop_keybind": "F8"}, "Stop Macro"),
    ("Shift+F8", "pause_keybind", {"stop_keybind": "F8"}, "Stop Macro"),
    ("F8+F9", "autoclicker_keybind", {"stop_keybind": "F8"}, "Stop Macro"),
    ("F8", "stop_keybind", {"start_keybind": "Shift+F8"}, "Start Macro"),
], ids=["start", "pause", "tool", "stop-under-start"])
def test_the_fixed_keybinds_keep_the_stop_rule(binding, setting, saved, message):
    result = check(binding, setting, saved)
    assert result["conflict"] is not None
    assert message in result["error"]


@node_only
@pytest.mark.parametrize("binding,setting,saved,message", [
    ("Ctrl+F6", "alarm-keybind-0", {"alarm-keybind-1": "Ctrl+F6"}, "an alarm"),
    ("F6", "alarm-keybind-0", {"start_keybind": "F6"}, "Start Macro"),
    ("F6", "pause_keybind", {"alarm-keybind-0": "F6"}, "an alarm"),
    ("F8", "alarm-keybind-0", {"stop_keybind": "F8"}, "Stop Macro"),
], ids=["alarm-copies-an-alarm", "alarm-copies-start", "pause-copies-an-alarm", "alarm-copies-stop"])
def test_an_exact_duplicate_is_still_refused(binding, setting, saved, message):
    result = check(binding, setting, saved)
    assert result["conflict"] is not None
    assert message in result["error"]


@node_only
@pytest.mark.parametrize("binding,saved,message", [
    ("A", {"stop_keybind": "F3"}, "used by the macro"),
    ("F5", {"stop_keybind": "F3"}, "reserved by the browser"),
    ("Ctrl+T", {"stop_keybind": "F3"}, "reserved by the browser"),
    ("Ctrl+Shift", {"stop_keybind": "F3"}, "Include a non-modifier key"),
], ids=["macro-key", "browser-key", "browser-shortcut", "modifiers-only"])
def test_reserved_keys_are_still_blocked_for_an_alarm(binding, saved, message):
    result = check(binding, "alarm-keybind-0", saved)
    assert result["conflict"] is None
    assert message in result["error"]


@node_only
def test_recording_an_alarm_that_holds_every_stop_key_is_refused():
    alerts, writes, binding = record(
        "alarm-keybind-0", [("ControlLeft", "Control"), ("F3", "F3")],
        {"stop_keybind": "F3", "alarm-keybind-0": ""},
    )
    assert len(alerts) == 1 and "Stop Macro" in alerts[0]
    assert writes == []
    assert binding == ""


@node_only
def test_recording_an_alarm_that_leaves_a_stop_key_out_is_saved():
    alerts, writes, binding = record(
        "alarm-keybind-0", [("ControlLeft", "Control"), ("F4", "F4")],
        {"stop_keybind": "F3", "alarm-keybind-0": ""},
    )
    assert alerts == []
    assert writes == ["Ctrl+F4"]
    assert binding == "Ctrl+F4"


@node_only
def test_recording_stop_under_an_alarm_that_holds_it_is_refused():
    alerts, writes, binding = record(
        "stop_keybind", [("F3", "F3")],
        {"stop_keybind": "F6", "alarm-keybind-0": "Ctrl+F3"},
    )
    assert len(alerts) == 1 and "an alarm" in alerts[0]
    assert writes == []
    assert binding == "F6"


@node_only
def test_recording_stop_under_an_alarm_that_leaves_a_key_out_is_saved():
    alerts, writes, binding = record(
        "stop_keybind", [("F3", "F3")],
        {"stop_keybind": "F6", "alarm-keybind-0": "Ctrl+F4"},
    )
    assert alerts == []
    assert writes == ["F3"]
    assert binding == "F3"


@node_only
def test_recording_a_fixed_keybind_that_holds_every_stop_key_is_still_refused():
    alerts, writes, binding = record(
        "start_keybind", [("ControlLeft", "Control"), ("F3", "F3")],
        {"start_keybind": "F1", "stop_keybind": "F3"},
    )
    assert len(alerts) == 1 and "Stop Macro" in alerts[0]
    assert writes == []
    assert binding == "F1"


def listener_functions():
    """The real matchers out of hotkeys.py, with only their module constants and settings."""
    source = HOTKEYS.read_text(encoding="utf-8")
    tree = ast.parse(source)
    namespace = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in {"MODIFIER_KEYS", "IGNORED_KEYS", "KEY_ALIASES"}
            for target in node.targets
        ):
            exec(ast.get_source_segment(source, node), namespace)
        if isinstance(node, ast.FunctionDef) and node.name in {"normalize_key_name", "parse_keybind"}:
            exec(ast.get_source_segment(source, node), namespace)
    watch = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "watch_for_hotkeys")
    for node in ast.walk(watch):
        if isinstance(node, ast.FunctionDef) and node.name in {"keys_match_keybind", "is_stop_keybind_held"}:
            exec(ast.get_source_segment(source, node), namespace)
    return namespace


def test_the_listener_stops_the_macro_for_an_alarm_that_holds_every_stop_key():
    namespace = listener_functions()
    settings = {"stop_keybind": "F3", "alarms": [{"id": "a1", "keybind": "Ctrl+F3"}]}
    namespace["get_settings"] = lambda: settings
    namespace["pressed_keys"] = {"Ctrl", "F3"}
    assert namespace["is_stop_keybind_held"]() is True
    assert namespace["keys_match_keybind"](settings["alarms"][0]["keybind"]) is True

    # the other direction: the alarm key alone fires and the macro keeps running
    namespace["pressed_keys"] = {"Ctrl"}
    assert namespace["is_stop_keybind_held"]() is False
    assert namespace["keys_match_keybind"](settings["alarms"][0]["keybind"]) is False
