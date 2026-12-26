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
