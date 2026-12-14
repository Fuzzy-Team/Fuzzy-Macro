"""Check that every eel call between the web UI and Python has a function on the other side.

Run from the repository root: python .github/scripts/check_eel_bridge.py
"""
import re
import sys
from pathlib import Path

SRC = Path("src")
WEBAPP = SRC / "webapp"
# eel's own Python API, not functions exposed by the web UI
EEL_API = {"expose", "init", "start", "sleep", "spawn", "show"}

EXPOSE_CALL = re.compile(r"\beel\.expose\(\s*([\w.]+)\s*(?:,\s*['\"](\w+)['\"])?")
DECORATED = re.compile(r"@eel\.expose\s*\n\s*def\s+(\w+)")


def exposed(text):
    names = set(DECORATED.findall(text))
    for target, alias in EXPOSE_CALL.findall(text):
        names.add(alias or target.split(".")[-1])
    return names


pyFiles = {p: p.read_text(encoding="utf-8") for p in SRC.rglob("*.py")}
webFiles = {p: p.read_text(encoding="utf-8") for p in WEBAPP.rglob("*") if p.suffix in (".js", ".html") and p.name != "jquery.js"}

# eel only scans web files whose names end with one of gui.py's allowed_extensions for eel.expose()
allowed = re.search(r"allowed_extensions=\[([^\]]*)\]", pyFiles[SRC / "gui.py"]).group(1)
scanned = re.findall(r"['\"]([^'\"]+)['\"]", allowed)

pyExposed = set().union(*(exposed(t) for t in pyFiles.values()))
jsExposed = set()
errors = []
for path, text in webFiles.items():
    names = exposed(text)
    if names and not any(path.name.endswith(ext) for ext in scanned):
        errors.append(f"{path} exposes {sorted(names)}, but gui.py's eel.init only scans {scanned}")
    jsExposed |= names

for path, text in webFiles.items():
    # "js" is the <script src="/eel.js"> tag
    for name in sorted(set(re.findall(r"\beel\.(\w+)", text)) - {"expose", "js"} - pyExposed):
        errors.append(f"{path} calls eel.{name}, which no Python function exposes")

for path, text in pyFiles.items():
    for name in sorted(set(re.findall(r"\beel\.(\w+)\(", text)) - EEL_API - jsExposed):
        if not name.startswith("_"):
            errors.append(f"{path} calls eel.{name}, which no web UI script exposes")

print("\n".join(errors) or f"eel bridge OK: {len(pyExposed)} Python and {len(jsExposed)} web UI functions")
sys.exit(1 if errors else 0)
