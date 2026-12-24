import json
import shutil
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "src/webapp/scripts/tabs/tools.js"

# Runs the real tools.js with a stand-in page and Eel. Settings replies arrive when a test calls reply().
PAGE = """
const elements = new Map();
const element = (id, props = {}) => {
  const listeners = {};
  const made = {
    id, value: "", checked: false, options: [], style: {}, classList: { toggle() {} },
    addEventListener: (type, run) => (listeners[type] ||= []).push(run),
    matches: () => TOOL_IDS.includes(id),
    edit(change) {
      Object.assign(made, change);
      for (const run of documentListeners.input || []) run({ target: made });
      for (const run of listeners.change || []) run({ target: made });
    },
    ...props,
  };
  elements.set(id, made);
  return made;
};
const PAUSES = ["gifted-other", "legendary", "mythic"].map((name) => `auto-gifted-basic-bee-pause-${name}`);
const TOOL_IDS = ["autoclicker-interval-ms", "autoclicker-start-delay-seconds", "auto-gifted-basic-bee-delay", ...PAUSES];
const documentListeners = {};
globalThis.document = {
  addEventListener: (type, run) => (documentListeners[type] ||= []).push(run),
  getElementById: (id) => elements.get(id) || null,
  querySelectorAll: (query) => {
    const ids = query.startsWith("#autoclicker") ? TOOL_IDS : query.startsWith("[id^='auto-gifted") ? PAUSES : [];
    return ids.map((id) => elements.get(id));
  },
};
for (const id of TOOL_IDS) element(id, PAUSES.includes(id) ? { type: "checkbox" } : {});
element("ssa-main-passive", { options: [{ value: "pop" }] });
for (const id of ["ssa-double-passive", "ssa-honey-limit", "ssa-safety", "ssa-wait-for-command", "ssa-manual-review"]) element(id);

const saved = {}, started = [], replies = [];
const answer = (value) => async () => value;
globalThis.eel = {
  saveProfileSetting: (name, value) => { saved[name] = value; return answer(); },
  startAutoGiftedBasicBeeTool: (delay, pauses) => { started.push([delay, pauses]); return answer({}); },
  startAutoClickerTool: (interval, delay) => { started.push([interval, delay]); return answer({}); },
};
globalThis.window = globalThis;
globalThis.loadAllSettings = () => new Promise((resolve) => replies.push(resolve));
const jq = { load: () => jq, on: () => jq };
globalThis.$ = () => jq;
const box = elements.get("auto-gifted-basic-bee-pause-mythic");
const interval = elements.get("autoclicker-interval-ms");
const reply = async (index, settings) => { replies[index](settings); await new Promise(setImmediate); };
"""


def run_page(body):
    script = PAGE + TOOLS.read_text(encoding="utf-8") + f"\n(async () => {{ initializeAutoGiftedBasicBeeTool(); {body} }})();"
    result = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def test_an_edit_made_during_the_read_is_kept_and_started():
    saved, started = run_page("""
        restoreSsaRollerSettings();
        box.edit({ checked: true });
        await reply(0, { auto_gifted_basic_bee_pause_mythic: false, auto_gifted_basic_bee_pause_legendary: true });
        await startAutoGiftedBasicBeeTool();
        console.log(JSON.stringify([saved, started]));
    """)
    assert saved == {"auto_gifted_basic_bee_pause_mythic": True}
    pauses = started[0][1]
    assert pauses["pause_on_mythic"] is True and pauses["pause_on_legendary"] is True  # the rest of the reply still counts


def test_typing_that_is_not_saved_yet_is_kept():
    value = run_page("""
        restoreSsaRollerSettings();
        interval.value = "250";
        for (const run of documentListeners.input) run({ target: interval });
        await reply(0, { autoclicker_interval_ms: 100 });
        console.log(JSON.stringify(interval.value));
    """)
    assert value == "250"


def test_a_late_reply_from_the_last_profile_is_ignored():
    shown = run_page("""
        restoreSsaRollerSettings();
        restoreSsaRollerSettings();
        await reply(1, { auto_gifted_basic_bee_pause_mythic: true, autoclicker_interval_ms: 200, ssa_roller_settings: {} });
        await reply(0, { auto_gifted_basic_bee_pause_mythic: false, autoclicker_interval_ms: 50 });
        console.log(JSON.stringify([box.checked, interval.value]));
    """)
    assert shown == [True, 200]


def test_the_next_profile_replaces_earlier_edits():
    shown = run_page("""
        restoreSsaRollerSettings();
        box.edit({ checked: true });
        await reply(0, {});
        restoreSsaRollerSettings();
        await reply(1, { auto_gifted_basic_bee_pause_mythic: false });
        console.log(JSON.stringify(box.checked));
    """)
    assert shown is False


def test_loading_every_input_by_its_setting_name_misses_these():
    # loadInputs looks elements up by setting name and also runs on late replies
    page = (TOOLS.parents[2] / "htmlImports/tabs/tools.html").read_text(encoding="utf-8")
    assert (
        'id: "autoclicker-interval-ms"' in page
        or 'settingTextbox("autoclicker-interval-ms"' in page
    )
    assert 'id: "autoclicker_interval_ms"' not in page
    assert 'settingTextbox("autoclicker_interval_ms"' not in page
