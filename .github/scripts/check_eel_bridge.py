"""Check that every eel call between the web UI and Python has a function on the other side.

Run from the repository root: python .github/scripts/check_eel_bridge.py
"""
import ast
import re
import sys
from pathlib import Path

SRC = Path("src")
WEBAPP = SRC / "webapp"
# eel's own Python API, not functions exposed by the web UI
EEL_API = {"expose", "init", "start", "sleep", "spawn", "show"}

JS_EXPOSE = re.compile(r"\beel\.expose\(\s*([\w.]+)\s*(?:,\s*['\"](\w+)['\"])?")


def isEel(node, attr=None):
    """node is eel.<attr> (any attribute when attr is None)."""
    return (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == "eel" and attr in (None, node.attr))


def lastName(node):
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", None)


pyExposed, pyCalls, scanned = set(), {}, None
for path in SRC.rglob("*.py"):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if isEel(d, "expose"):
                    pyExposed.add(node.name)
                elif isinstance(d, ast.Call) and isEel(d.func, "expose"):
                    # @eel.expose("name") registers the function under that name
                    alias = d.args[0] if d.args else None
                    pyExposed.add(alias.value if isinstance(alias, ast.Constant) else node.name)
        elif isinstance(node, ast.Call) and isEel(node.func):
            if node.func.attr == "expose" and node.args:
                alias = node.args[1] if len(node.args) > 1 else None
                pyExposed.add(alias.value if isinstance(alias, ast.Constant) else lastName(node.args[0]))
            elif node.func.attr == "init":
                # eel only scans web files whose names end with one of these for eel.expose()
                for kw in node.keywords:
                    if kw.arg == "allowed_extensions":
                        scanned = ast.literal_eval(kw.value)
            elif node.func.attr not in EEL_API and not node.func.attr.startswith("_"):
                pyCalls.setdefault(node.func.attr, path)

if scanned is None:
    sys.exit("could not find eel.init(..., allowed_extensions=[...]) with a literal list in src")


def activeLines(text):
    """Web file text without whole-line // comments, so commented-out calls don't count."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))


webFiles = {p: activeLines(p.read_text(encoding="utf-8")) for p in WEBAPP.rglob("*") if p.suffix in (".js", ".html") and p.name != "jquery.js"}
jsExposed, errors = set(), []
for path, text in webFiles.items():
    names = {alias or target.split(".")[-1] for target, alias in JS_EXPOSE.findall(text)}
    if names and not any(path.name.endswith(ext) for ext in scanned):
        errors.append(f"{path} exposes {sorted(names)}, but gui.py's eel.init only scans {scanned}")
    jsExposed |= names

for path, text in webFiles.items():
    # "js" is the <script src="/eel.js"> tag
    for name in sorted(set(re.findall(r"\beel\.(\w+)", text)) - {"expose", "js"} - pyExposed):
        errors.append(f"{path} calls eel.{name}, which no Python function exposes")

for name, path in sorted(pyCalls.items()):
    if name not in jsExposed:
        errors.append(f"{path} calls eel.{name}, which no web UI script exposes")

print("\n".join(errors) or f"eel bridge OK: {len(pyExposed)} Python and {len(jsExposed)} web UI functions")
sys.exit(1 if errors else 0)
