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


def _app_manager_function(name, **namespace):
    import ast
    from pathlib import Path

    source = Path('modules/misc/appManager.py').read_text()
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == name)
    exec(compile(ast.Module(body=[function], type_ignores=[]), source, 'exec'), namespace)
    return namespace[name]


def test_macos_background_account_posts_input_to_its_own_session(monkeypatch):
    """The HID tap belongs to the account on the physical screen, so a second account must not use it."""
    from types import ModuleType, SimpleNamespace

    session, posted = {}, []
    allowed = True
    quartz = SimpleNamespace(kCGHIDEventTap=0, kCGSessionEventTap=1,
                             CGEventPost=lambda tap, event: posted.append(tap),
                             CGPreflightPostEventAccess=lambda: allowed,
                             CGSessionCopyCurrentDictionary=lambda: session)
    pynput_keyboard = ModuleType('pynput.keyboard')
    monkeypatch.setitem(sys.modules, 'Quartz', quartz)
    monkeypatch.setitem(sys.modules, 'pynput.keyboard', pynput_keyboard)
    system_post = quartz.CGEventPost

    def install(**darwin):
        quartz.CGEventPost = system_post
        pynput_keyboard._darwin = SimpleNamespace(**darwin)
        _app_manager_function('useSessionEventTap')()
        _app_manager_function('useSessionEventTap')()  # mouse.py and keyboard.py both install it

    def taps():
        posted.clear()
        quartz.CGEventPost(0, 'event')
        getattr(pynput_keyboard._darwin, 'CGEventPost', quartz.CGEventPost)(0, 'event')
        return posted

    install(CGEventPost=system_post)
    assert taps() == [0, 0]
    session['kCGSSessionOnConsoleKey'] = False  # another account takes the screen mid-run
    assert taps() == [1, 1]
    session['kCGSSessionOnConsoleKey'] = True
    assert taps() == [0, 0]
    session = None
    assert taps() == [0, 0]
    allowed = False
    install(CGEventPost=system_post)
    assert taps() == [1, 1]
    install()  # pynput 1.7.6 has no CGEventPost of its own
    assert not hasattr(pynput_keyboard._darwin, 'CGEventPost')
    assert taps() == [1, 1]
    mouse_darwin = SimpleNamespace(CGEventPost=system_post)
    monkeypatch.setitem(sys.modules, 'pynput.mouse._darwin', mouse_darwin)
    install()
    assert mouse_darwin.CGEventPost is quartz.CGEventPost


def test_macos_link_retries_stop_at_the_deadline_or_when_cancelled():
    from types import SimpleNamespace

    clock, timeouts, sleeps = [0], [], []
    launched = [True]
    results = [False]

    def open_with(link, timeout=30):
        timeouts.append(timeout)
        clock[0] += 9.5
        return results[0]

    helper_calls = []
    open_deeplink = _app_manager_function(
        'openDeeplink',
        startRobloxBesideOtherAccount=lambda cancelled=lambda: False: (helper_calls.append(1), launched[0])[1],
        openWith=open_with,
        time=SimpleNamespace(monotonic=lambda: clock[0],
                             sleep=lambda s: (sleeps.append(s), clock.__setitem__(0, clock[0] + s))),
    )
    # Cancelling before launch never starts Roblox or submits the link.
    open_deeplink('roblox://', cancelled=lambda: True)
    assert helper_calls == [] and timeouts == [] and sleeps == []
    open_deeplink('roblox://')
    assert helper_calls == [1] and timeouts == [20, 9.5] and clock[0] == 20
    # Cancelling after a failed attempt exits immediately without sleeping, and a second attempt
    # during the same registration window keeps retrying until the original deadline.
    timeouts.clear()
    sleeps.clear()
    open_deeplink('roblox://', cancelled=lambda: bool(timeouts))
    assert timeouts == [20] and sleeps == []
    launched[0] = False
    timeouts.clear()
    results[0] = True
    open_deeplink('roblox://')
    assert timeouts == [10.5]
    # Once open succeeds, the next call goes straight to the normal non-retrying openWith(link).
    timeouts.clear()
    open_deeplink('roblox://')
    assert timeouts == [30]
    # A second attempt just before the deadline still gets long enough for open to finish.
    launched[0], results[0] = True, False
    open_deeplink('roblox://', cancelled=lambda: len(timeouts) > 1)
    launched[0], results[0] = False, True
    timeouts.clear()
    clock[0] += 10.25
    open_deeplink('roblox://')
    assert timeouts == [5]


    # Cancelling during the fallback launch stops before submitting the link.
    launched[0] = False
    timeouts.clear()
    cancel_after_helper = [False]

    def helper_that_cancels(cancelled=lambda: False):
        cancel_after_helper[0] = True
        return False

    open_deeplink_cancel = _app_manager_function(
        'openDeeplink', startRobloxBesideOtherAccount=helper_that_cancels, openWith=open_with,
        time=SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda s: sleeps.append(s)),
    )
    open_deeplink_cancel('roblox://', cancelled=lambda: cancel_after_helper[0])
    assert timeouts == []
    # Cancelling right after spawning Roblox still records the 20s registration retry window.
    cancel_after_spawn = [False]

    def helper_spawns_then_cancels(cancelled=lambda: False):
        cancel_after_spawn[0] = True
        return True

    open_deeplink_spawn = _app_manager_function(
        'openDeeplink', startRobloxBesideOtherAccount=helper_spawns_then_cancels, openWith=open_with,
        time=SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda s: sleeps.append(s)),
    )
    open_deeplink_spawn('roblox://', cancelled=lambda: cancel_after_spawn[0])
    assert timeouts == []
    assert open_deeplink_spawn._retryUntil == clock[0] + 20


def test_macos_starts_roblox_directly_only_beside_another_account():
    import os
    from types import SimpleNamespace

    player = '/Applications/Roblox.app/Contents/MacOS/RobloxPlayer'

    def launched(listing, error=None, cancelled_after_scan=False):
        started = []
        cancelled = [False]

        def run(*a, **k):
            if cancelled_after_scan:
                cancelled[0] = True
            return SimpleNamespace(stdout=listing)

        def popen(args, **kwargs):
            if error:
                raise error
            started.append(args)
        start = _app_manager_function(
            'startRobloxBesideOtherAccount',
            os=SimpleNamespace(getuid=lambda: 502, path=os.path),
            subprocess=SimpleNamespace(run=run,
                                       Popen=popen,
                                       DEVNULL=-3, SubprocessError=subprocess.SubprocessError),
            NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: SimpleNamespace(
                URLForApplicationWithBundleIdentifier_=lambda _: SimpleNamespace(path=lambda: '/Applications/Roblox.app'))))
        assert start(cancelled=lambda: cancelled[0]) == bool(started)
        return started

    assert launched(f'  501 {player}\n') == [[player]]
    assert launched(f'  501 {player}\n', cancelled_after_scan=True) == []
    assert launched(f'  501 {player}\n  502 {player}\n') == []
    assert launched(f'  501 {player}\n', OSError()) == []  # openDeeplink falls back to open
    assert launched('  501 /Applications/RobloxStudio.app/Contents/MacOS/RobloxStudio\n') == []
