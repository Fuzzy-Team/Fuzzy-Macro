import json
import shutil
import subprocess
from pathlib import Path

import pytest

PLANTERS = Path(__file__).parents[1] / "src/webapp/scripts/tabs/planters.js"

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def test_a_failed_drop_order_save_is_undone():
    # the real ranking code, with a stand-in page and a save that fails once
    source = PLANTERS.read_text(encoding="utf-8")
    ranking = source[source.index("let planterDrops = []"):source.index("let planterLoadVersion = 0")]
    script = """
const elements = {};
const element = () => ({querySelector: () => ({dataset: {}})});
globalThis.document = {getElementById: id => elements[id] ||= element()};
const planterDropIcons = {}, setDropdownData = () => {}, updatePlanterCards = () => {}, updatePlanterDropToggles = () => {};
const drops = ["glue", "oil", "stingers"].map(id => ({id, name: id}));
globalThis.eel = {getPlanterDrops: () => async () => drops, getPlanterDropPlanters: () => async () => ({})};
let planterLoadVersion = 1, fail = false, disk = null;
const saveSettingValue = async (type, id, value) => { if (fail) return false; disk = [...value]; return true; };
""" + ranking + """
(async () => {
    await loadPlanterDropRanking({planter_drop_order: ["glue"]}, 1);
    fail = true;
    addPlanterDrop("oil");
    await new Promise(setImmediate);
    const shown = [...planterDropOrder];
    fail = false;
    addPlanterDrop("stingers");
    await new Promise(setImmediate);
    console.log(JSON.stringify([shown, disk]));
})();
"""
    result = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [["glue"], ["glue", "stingers"]]
