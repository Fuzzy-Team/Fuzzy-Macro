import json
import shutil
import subprocess
from pathlib import Path

import pytest

SEARCH = Path(__file__).parents[1] / "src/webapp/scripts/search.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


@pytest.mark.parametrize("open_slot, sprinkler, found", [(1, 1, 2), (3, 1, 3), (2, 2, 1), (1, 0, 1)])
def test_a_hotbar_setting_is_found_in_one_slot_that_has_it(open_slot, sprinkler, found):
    """The sprinkler's slot shows no timer settings, and while it was open, the default, a search found none."""
    source = SEARCH.read_text(encoding="utf-8")
    hidden = source[source.index("const SEARCH_RESULT_LIMIT"):source.index("function searchSettings(")]
    script = f"""
        const page = {{ matches: () => false }}, slots = [];
        page.querySelectorAll = () => slots;
        const rows = [1, 2, 3].map((slot) => {{
          const names = [".game-hotbar-panel", slot === {open_slot} && ".active", slot === {sprinkler} && ".sprinkler-slot"];
          const panel = {{ parentElement: page, display: slot === {open_slot} ? "block" : "none", matches: (name) => names.includes(name) }};
          slots.push(panel);
          return {{ slot, parentElement: panel, display: slot === {sprinkler} ? "none" : "flex", matches: () => false }};
        }});
        globalThis.getComputedStyle = (el) => el;
        {hidden}
        console.log(JSON.stringify(rows.filter((row) => !searchRowHidden(row, page, null)).map((row) => row.slot)));"""
    result = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [found]
