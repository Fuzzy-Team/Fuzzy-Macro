"""Check Fuzzy Macro without starting the app."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
PORTABLE_TESTS = [
    "tests/test_convertAhkPattern.py",
    "tests/test_macro_profile.py",
    "tests/test_patternSync.py",
    "tests/test_quest_planning.py",
    "tests/test_settingsManager.py",
    "tests/test_stream_tunnel.py",
]


def run(*command):
    try:
        subprocess.run(command, cwd=ROOT, check=True)
    except FileNotFoundError:
        sys.exit(f"Could not find {command[0]}. Follow the setup steps in CONTRIBUTING.md.")
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)


def lint():
    # Paths and patterns rely on names injected at runtime.
    run(PYTHON, "-m", "ruff", "check", "--select", "F,E9,FA102",
        "--target-version", "py39", "src", ".github/scripts", "check.py")
    run(PYTHON, ".github/scripts/check_eel_bridge.py")
    for script in sorted((ROOT / "src/webapp").rglob("*.js")):
        run("node", "--check", script)
    run("shellcheck", "-S", "warning", "run_macro.command", "install_dependencies.command")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", nargs="?", default="all",
                        choices=["all", "compile", "lint", "test"])
    parser.add_argument("--full", action="store_true", help="Run all macOS tests instead of the portable tests")
    args = parser.parse_args()
    if args.group in ("all", "compile"):
        run(PYTHON, "-W", "error::SyntaxWarning", "-m", "compileall", "-q",
            "src", "paths", "settings")
    if args.group in ("all", "lint"):
        lint()
    if args.group in ("all", "test"):
        run(PYTHON, "-m", "pytest", "-q", *(["tests"] if args.full else PORTABLE_TESTS))
