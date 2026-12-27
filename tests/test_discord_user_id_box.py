import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "src/webapp/scripts/script.js"

# Runs the real saveSetting on each typed value, then reports what was saved, rejected and left in the box.
PAGE = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const saveSetting = eval("(" + source.slice(source.indexOf("async function saveSettingNow("),
  source.indexOf("//returns a object based on the settings")) + ")");
let saved, rejected;
globalThis.document = { querySelectorAll: () => [] };
globalThis.getInputValue = () => box.value;
globalThis.saveSettingValue = async (type, id, value) => { saved = value; return true; };
globalThis.rejectSettingChange = async (id) => { rejected = true; };
const box = { id: "discord_user_id", dataset: { inputType: "string" } };
(async () => {
  const results = [];
  for (const typed of JSON.parse(process.argv[2])) {
    saved = null; rejected = false; box.value = typed;
    const ok = await saveSetting(box, "general");
    results.push({ saved, rejected, ok, shown: box.value });
  }
  console.log(JSON.stringify(results));
})();
"""


def save(*typed):
    run = subprocess.run(["node", "-e", PAGE, str(SCRIPT), json.dumps(typed)], capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_discord_user_id_is_saved_as_its_number():
    user_id = "123456789012345678"
    for result in save(user_id, f" {user_id} ", f"<@{user_id}>", f"<@!{user_id}>"):
        assert result == {"saved": user_id, "rejected": False, "ok": True, "shown": user_id}
    assert save("")[0] == {"saved": "", "rejected": False, "ok": True, "shown": ""}  # empty turns pings off


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_discord_username_is_not_saved():
    for result in save("someone", "@someone", "someone#1234", "1234", "someone123456789012345678", "123456789012345678a"):
        assert result["saved"] is None and result["rejected"] and not result["ok"]
