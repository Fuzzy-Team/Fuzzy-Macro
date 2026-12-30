import json
import shutil
import subprocess

import pytest

from modules.reports import interactive_page

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


@pytest.mark.parametrize("picks, replies, shown", [
    (["old", "new"], ["new", "old"], "new"),
    (["old", "new"], ["old", "new"], "new"),
    (["old", "live"], ["old"], "live"),
    (["old"], ["old"], "old"),
])
def test_a_report_that_loads_late_does_not_replace_a_later_pick(picks, replies, shown):
    source = open(interactive_page.__file__, encoding="utf-8").read()
    start = source.index("const viewId = ")
    state = source[start:source.index("// A cookie", start)]
    start = source.index("async function choosePick(id) {")
    choose = source[start:source.index("\n}\n", start) + 2]
    script = f"""
        let kind = "session", zoom, hover;
        const waiting = {{}}, refresh = () => {{}}, renderPick = () => {{}};
        const fetchEntry = (id) => new Promise((resolve) => {{ waiting[id] = resolve; }});
        {state} {choose}
        (async () => {{
            const done = {json.dumps(picks)}.map(choosePick);
            for (const id of {json.dumps(replies)}) {{ waiting[id]({{}}); await new Promise(setImmediate); }}
            await Promise.all(done);
            console.log(viewId.session);
        }})();"""
    result = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == shown
