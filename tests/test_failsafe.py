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


def test_macos_close_forces_only_the_app_that_ignored_quit():
    import ast
    from pathlib import Path
    from types import SimpleNamespace

    source = Path('modules/misc/appManager.py').read_text()
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == 'closeApp')

    class App:
        def __init__(self, name):
            self.name = name
            self.terminated = False
            self.forced = False

        def localizedName(self):
            return self.name

        def isTerminated(self):
            return self.terminated

        def forceTerminate(self):
            self.forced = self.terminated = True

    roblox, other = App('Roblox'), App('Roblox Studio')
    clock = [0]

    def sleep(seconds):
        clock[0] += seconds

    namespace = {
        'NSWorkspace': SimpleNamespace(sharedWorkspace=lambda: SimpleNamespace(
            runningApplications=lambda: [roblox, other])),
        'subprocess': SimpleNamespace(call=lambda *a, **k: None,
                                      run=lambda *a, **k: None, DEVNULL=-3),
        'time': SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), source, 'exec'), namespace)
    namespace['closeApp']('Roblox')
    assert roblox.forced
    assert not other.forced
    assert 10 <= clock[0] < 11

    roblox.forced = False
    namespace['closeApp']('Roblox')
    assert not roblox.forced

    import pytest
    roblox.terminated = False
    roblox.forceTerminate = lambda: False
    with pytest.raises(RuntimeError, match='did not exit'):
        namespace['closeApp']('Roblox')
    assert clock[0] < 27


def test_disconnect_dialog_is_recognised_from_ocr_text():
    import ast
    from pathlib import Path

    source = Path('modules/app.py').read_text()
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == 'disconnectedFromText')
    namespace = {}
    exec(compile(ast.Module(body=[function], type_ignores=[]), source, 'exec'), namespace)
    read = namespace['disconnectedFromText']
    assert read("Disconnected You were disconnected for being idle 20 minutes (Error Code: 278) Leave Reconnect")
    assert read("DISCONNECTED")
    assert not read("Join Error (Error Code: 279)")
    assert not read("")
    assert not read(None)
