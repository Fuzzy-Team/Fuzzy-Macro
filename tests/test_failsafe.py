import subprocess
import sys


def test_input_modules_turn_off_the_pyautogui_failsafe():
    """A cursor resting on a screen corner must not make mouse or key calls raise and crash the macro."""
    code = (
        "import pyautogui as pag\n"
        "assert pag.FAILSAFE\n"
        "import modules.controls.mouse, modules.controls.keyboard\n"
        "print(pag.FAILSAFE)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"
