import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "src/webapp/scripts/tabs/task_rules.js"

PAGE = """
const assert = require("node:assert/strict");
const $ = () => ({ on() {} });
const inputs = {}, saves = [];
let save, focused, message;
const document = {
  createElement: () => ({
    dataset: {}, validity: {},
    append(...children) {
      for (const child of children) {
        if (child.dataset.rule) inputs[child.dataset.rule] = child;
        if (child.textContent === "Save rules") save = child.onclick;
      }
    },
    focus() { focused = this.dataset.rule; },
    querySelectorAll: () => Object.values(inputs),
  }),
  getElementById: () => null,
};
const alert = text => { message = text; };
const loadAllSettings = async () => ({});
const saveSettingValue = async (...args) => { saves.push(args); return true; };
eval(require("fs").readFileSync(process.argv[1], "utf8") + `
(async () => {
  const [kind, setting, key] = process.argv.slice(2);
  const minutes = {cooldown_mins: 0.5, retry_wait_mins: 1.5};
  taskRuleEditor(kind, "collect_wealth_clock", minutes, {});
  for (const typed of ["0.5", "2.5", "-1", "9007199254740993", ""]) {
    focused = message = null;
    inputs[key].validity.badInput = typed === "";
    inputs[key].value = typed;
    save();
    await taskRuleEdits;
    assert.deepEqual(saves, [], typed);
    assert.equal(focused, key);
    assert.ok(message);
  }
  inputs[key].validity.badInput = false;
  for (const typed of ["0", "3", ""]) {
    inputs[key].value = typed;
    save();
    await taskRuleEdits;
    const rules = typed ? {...minutes, [key]: Number(typed)} : minutes;
    assert.deepEqual(saves.splice(0), [["profile", setting, {collect_wealth_clock: rules}]]);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });`);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("kind,setting", [("task", "task_rules"), ("group", "task_groups")])
@pytest.mark.parametrize("key", ["per_hour", "per_session", "max_retries"])
def test_save_rules_checks_counts_but_allows_fractional_minutes(kind, setting, key):
    subprocess.run(["node", "-e", PAGE, str(SCRIPT), kind, setting, key], check=True)
