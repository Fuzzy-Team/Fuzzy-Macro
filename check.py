"""Check Fuzzy Macro without starting the app."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
# Find ShellCheck beside this Python even when its environment is not activated.
os.environ["PATH"] = os.path.dirname(PYTHON) + os.pathsep + os.environ.get("PATH", "")
PORTABLE_TESTS = [
    "tests/test_ai_gather_sim.py",
    "tests/test_blas_threads.py",
    "tests/test_convertAhkPattern.py",
    "tests/test_desktop_duplication.py",
    "tests/test_diagnostics.py",
    "tests/test_hive_colors.py",
    "tests/test_macro_profile.py",
    "tests/test_mini_window.py",
    "tests/test_natro_import.py",
    "tests/test_onnx_ocr.py",
    "tests/test_patternSync.py",
    "tests/test_pepper_present.py",
    "tests/test_ort_backend.py",
    "tests/test_overlay.py",
    "tests/test_planter_clock.py",
    "tests/test_quest_planning.py",
    "tests/test_fast_capture.py",
    "tests/test_roblox_launcher.py",
    "tests/test_roblox_log.py",
    "tests/test_server_hop.py",
    "tests/test_settingsManager.py",
    "tests/test_statistics.py",
    "tests/test_stream_tunnel.py",
    "tests/test_task_rules.py",
    "tests/test_terminal.py",
    "tests/test_terminal_log.py",
    "tests/test_testing_library.py",
    "tests/test_publish.py",
]


def run(*command):
    try:
        subprocess.run(command, cwd=ROOT, check=True)
    except FileNotFoundError:
        sys.exit(f"Could not find {command[0]}. Follow the setup steps in CONTRIBUTING.md.")
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)


def check_js_syntax(script):
    return subprocess.run(["node", "--check", script], cwd=ROOT, capture_output=True)


def parallel_options():
    """Split the full suite over two to four processes, fewer when the machine is already busy."""
    if find_spec("xdist") is None:
        return []
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0  # not on Windows
    spare = (os.cpu_count() or 1) - int(load)
    return ["-n", str(max(2, min(4, spare))), "--dist", "worksteal"]


def lint():
    # Paths and patterns rely on names injected at runtime.
    run(PYTHON, "-m", "ruff", "check", "--select", "F,E9,FA102",
        "--target-version", "py39", "src", ".github/scripts", "tools", "check.py")
    run(PYTHON, ".github/scripts/check_eel_bridge.py")
    scripts = sorted((ROOT / "src/webapp").rglob("*.js"))
    scripts.extend((ROOT / "features").glob("*/panel.js"))
    if scripts:
        with ThreadPoolExecutor(max_workers=4) as executor:
            try:
                results = list(executor.map(check_js_syntax, scripts))
            except FileNotFoundError:
                sys.exit("Could not find node. Follow the setup steps in CONTRIBUTING.md.")
        failed_code = 0
        for result in results:
            # Node writes UTF-8, which the Windows locale may not be, so pass its bytes through unchanged.
            if result.stdout:
                sys.stdout.buffer.write(result.stdout)
            if result.stderr:
                sys.stderr.buffer.write(result.stderr)
            if result.returncode != 0 and failed_code == 0:
                failed_code = result.returncode
        if failed_code:
            sys.exit(failed_code)
    run("shellcheck", "-S", "warning", "run_macro.command", "install_dependencies.command", "Recover.command")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", nargs="?", default="all",
                        choices=["all", "compile", "lint", "test"])
    parser.add_argument("--full", action="store_true", help="Run all macOS tests instead of the portable tests")
    args = parser.parse_args()
    if args.group in ("all", "compile"):
        run(PYTHON, "-W", "error::SyntaxWarning", "-m", "compileall", "-q",
            "src", "paths", "settings", "features")
    if args.group in ("all", "lint"):
        lint()
    if args.group in ("all", "test"):
        if args.full:
            # tests/conftest.py changes directory, so the test processes need an absolute path.
            run(PYTHON, "-m", "pytest", "-q", *parallel_options(), str(ROOT / "tests"))
        else:
            run(PYTHON, "-m", "pytest", "-q", *PORTABLE_TESTS)
