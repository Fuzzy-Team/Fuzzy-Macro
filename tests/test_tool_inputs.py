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
globalThis.addEventListener = () => {};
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
    assert 'settingTextbox("autoclicker-interval-ms"' in page
    assert 'id: "autoclicker_interval_ms"' not in page
    assert 'settingTextbox("autoclicker_interval_ms"' not in page


CALCULATORS = """
for (const id of ["start-level", "end-level", "bonus", "bee-count", "warning", "total-bond", "total-treats-label", "total-treats",
                  "total-cost-one", "total-cost-bees-label", "total-cost-bees", "breakdown-cost-bees-label", "breakdown"])
  element(`bond-calc-${id}`);
for (const id of ["next-price", "next-price-unit", "custom-amount", "budget", "budget-unit", "warning", "max", "max-cost", "presets-breakdown"])
  element(`ticket-calc-${id}`);
const box = (id) => elements.get(id);
const listeners = {};
for (const made of elements.values()) made.addEventListener = (type, run) => (listeners[made.id + type] ||= []).push(run);
const send = (id, type) => listeners[id + type].forEach((run) => run({ type, target: box(id) }));
const type = (id, text) => { for (const value of ["", ...text]) { box(id).value += value; if (!value) box(id).value = ""; send(id, "input"); } };
Object.assign(box("bond-calc-start-level"), { value: "1" });
Object.assign(box("bond-calc-end-level"), { value: "2" });
Object.assign(box("bond-calc-bonus"), { value: "100" });
Object.assign(box("bond-calc-bee-count"), { value: "50" });
Object.assign(box("ticket-calc-next-price-unit"), { value: "1000000" });
Object.assign(box("ticket-calc-custom-amount"), { value: "1" });
initializeBondTreatCalculator();
initializeTicketPriceCalculator();
"""


@pytest.mark.parametrize("setting, text, left", [
    ("bond-calc-bee-count", "25", 25), ("bond-calc-bee-count", "99", 50), ("bond-calc-bee-count", "", 1),
    ("bond-calc-bonus", "12.5", 12.5), ("ticket-calc-custom-amount", "250", 250), ("ticket-calc-custom-amount", "", 1),
])
def test_a_calculator_box_can_be_erased_and_typed_in(setting, text, left):
    """The minimum came back into the empty box, so 25 became 125."""
    typed, label, after = run_page(CALCULATORS + f"""
        type("{setting}", "{text}");
        const typed = box("{setting}").value, label = box("bond-calc-total-treats-label").textContent;
        send("{setting}", "change");
        console.log(JSON.stringify([typed, label, box("{setting}").value]));
    """)
    assert typed == text
    assert after == left
    if "bee" in setting:
        assert label == f"Treats Needed ({left} Bee{'s' if left > 1 else ''})"
