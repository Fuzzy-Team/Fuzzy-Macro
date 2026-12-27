"""A macro start must not begin while a tool worker is still sending input to Roblox.

Asking a tool to stop only sets a flag; its worker finishes the step it is on first, and the step
can take seconds (the Auto Gifted Basic Bee scroll scan reads the screen 40 times in a row without
checking). The app's start path therefore has to wait for the workers to be gone, and refuse when
one of them never stops.
"""
import os
import sys
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

PLAN = "FUZZY_TEST_TOOL_STOP_PLAN"


class Window:
    mx, my, mw, mh = 100, 100, 1920, 1080
    yOffset, multi, isRetina, display_type = 21, 1, False, "retina"

    def setRobloxWindowBounds(self, setYOffset=True):
        return None


class Input:
    """Every input call a tool makes, with the time it was made."""

    def __init__(self):
        self.events = []
        self._lock = threading.Lock()

    def record(self, name):
        with self._lock:
            self.events.append((time.monotonic(), name))

    def calls(self, name):
        with self._lock:
            return [when for when, call in self.events if call == name]

    def after(self, moment):
        with self._lock:
            return [(when, call) for when, call in self.events if when > moment]

    def mouse(self):
        return SimpleNamespace(
            moveTo=lambda *a, **k: self.record("moveTo"),
            moveBy=lambda *a, **k: self.record("moveBy"),
            click=lambda *a, **k: self.record("click"),
            mouseDown=lambda *a, **k: self.record("mouseDown"),
            mouseUp=lambda *a, **k: self.record("mouseUp"),
            scroll=lambda *a, **k: self.record("scroll"),
            getPos=lambda: (640, 480),
        )


def settle(gui, seconds=20):
    """Leave no tool worker behind when a test ends."""
    gui.stopAllTools()
    deadline = time.monotonic() + seconds
    while gui.isAnyToolRunning() and time.monotonic() < deadline:
        time.sleep(0.05)


@pytest.fixture
def tools(monkeypatch):
    """The real gui and its real tool runners, with the screen, the window and the mouse faked."""
    pytest.importorskip("eel")
    pytest.importorskip("pyautogui")
    import gui
    import modules.submacros.autoGiftedBasicBee as afb

    sent = Input()
    frames = [0]
    stuck = {"armed": False, "entered": threading.Event(), "released": threading.Event()}

    def frame(*box):
        """A scroll scan compares neighbouring frames, so each one has its band elsewhere."""
        import numpy

        frames[0] += 1
        if stuck["armed"]:
            stuck["entered"].set()
            stuck["released"].wait(30)
        top = (frames[0] * 50) % 400
        picture = numpy.zeros((400, 200, 4), dtype=numpy.uint8)
        picture[top: top + 40, :, :] = 255
        return picture

    ocr = ModuleType("modules.screen.ocr")
    ocr.ocrRead = lambda image: []  # nothing is in the part of the inventory that is showing
    monkeypatch.setitem(sys.modules, "modules.screen.ocr", ocr)
    monkeypatch.setattr(afb, "mouse", sent.mouse())
    monkeypatch.setattr(afb, "appManager", SimpleNamespace(isAppOpen=lambda name: True, openApp=lambda name: None))
    monkeypatch.setattr(afb, "RobloxWindowBounds", Window)
    monkeypatch.setattr(afb, "mssScreenshot", lambda *box: SimpleNamespace())
    monkeypatch.setattr(afb, "mssScreenshotNP", frame)
    monkeypatch.setattr(afb, "uncheckGridView", lambda window: False)
    monkeypatch.setattr(gui, "_send_tool_webhook", lambda *a, **k: None)
    monkeypatch.setattr(gui, "_set_tool_presence", lambda *a, **k: None)
    monkeypatch.setattr(gui, "_clear_tool_presence", lambda *a, **k: None)
    gui.setRunState(3)
    try:
        yield SimpleNamespace(gui=gui, input=sent, stuck=stuck)
    finally:
        stuck["released"].set()
        settle(gui)


def startScanningAutoGiftedBasicBee(tools):
    """Start the tool and wait until it is scrolling the inventory to find an item."""
    gui, sent = tools.gui, tools.input
    assert gui.startAutoGiftedBasicBeeTool(1)["ok"]
    deadline = time.monotonic() + 20
    while not sent.calls("scroll") and time.monotonic() < deadline:
        time.sleep(0.01)
    assert sent.calls("scroll"), "the tool never started scanning the inventory"
    return sent.calls("scroll")[0]


def test_the_gate_waits_for_a_worker_that_is_still_scrolling(tools):
    gui, sent = tools.gui, tools.input
    startScanningAutoGiftedBasicBee(tools)
    gui.stopAllTools()
    stopped_request = time.monotonic()
    assert gui.isAnyToolRunning(), "no slow step to wait for: the test would prove nothing"

    gate = getattr(gui, "waitForToolsToStop", None)
    assert gate is not None, "the start path has no way to wait for a tool that was asked to stop"
    assert gate() is True
    answered = time.monotonic()

    assert sent.calls("scroll")[-1] > stopped_request, "the worker had already stopped on its own"
    time.sleep(0.5)  # a worker left behind would still be sending input
    assert sent.after(answered) == []


def test_the_gate_gives_up_on_a_worker_that_never_stops(tools):
    gui, stuck = tools.gui, tools.stuck
    startScanningAutoGiftedBasicBee(tools)
    stuck["armed"] = True  # the next read of the screen never returns
    assert stuck["entered"].wait(10)
    gui.stopAllTools()

    answer = {}
    asked = threading.Thread(target=lambda: answer.update(value=gui.waitForToolsToStop(timeout=1.0)), daemon=True)
    started = time.monotonic()
    asked.start()
    asked.join(20)

    assert "value" in answer, "waiting for a stuck tool never ended"
    assert answer["value"] is False
    assert time.monotonic() - started < 15
    assert gui.isAnyToolRunning()


@pytest.mark.parametrize("runner", ["_auto_clicker_runner", "_auto_gifted_basic_bee_runner", "_ssa_roller_runner", "_hotbar_buff_runner"])
def test_the_gate_waits_for_every_tool(tools, monkeypatch, runner):
    gui = tools.gui
    answer = {}
    with monkeypatch.context() as pretending:
        pretending.setattr(getattr(gui, runner), "is_active", lambda: True)
        asked = threading.Thread(target=lambda: answer.update(value=gui.waitForToolsToStop(timeout=0.2)), daemon=True)
        asked.start()
        asked.join(20)
    assert answer.get("value") is False, "the gate did not wait for %s" % runner


def test_the_gate_is_free_when_no_tool_is_running(tools):
    started = time.monotonic()
    assert tools.gui.waitForToolsToStop() is True
    assert time.monotonic() - started < 1


def fakeMacro(status, logQueue, updateGUI, run, *args):
    """Runs in the macro process: it only records that the macro began."""
    started = Path(os.environ[PLAN]).with_name("started")
    started.write_text(started.read_text() + "1" if started.exists() else "1")
    status.value = "playing"
    while run.value:
        time.sleep(0.01)


class Done(BaseException):
    pass


@pytest.fixture
def appLoop(monkeypatch, tmp_path):
    """The real app loop next to a macro process that records its own start."""
    pytest.importorskip("eel")
    pytest.importorskip("pyautogui")
    import gevent
    from modules import app
    import modules.controls.keyboard as keyboard
    import modules.logging.log as logModule
    import modules.misc.settingsManager as settingsManager
    import modules.screen.screenData as screenData
    import modules.screen.virtual_display as virtual_display
    import modules.submacros.stream as stream

    gui, appManager, logger = MagicMock(), MagicMock(), MagicMock()
    gui.takeServerHopRequest.return_value = gui.takeNightHopRequest.return_value = None
    monkeypatch.setitem(sys.modules, "gui", gui)
    for name, fake in {
        "modules.misc.appManager": appManager, "modules.misc.diagnostics": MagicMock(),
        "modules.reports.hourly": MagicMock(), "modules.reports.final": MagicMock(),
        "modules.reports.vicious": MagicMock(), "modules.misc.roblox_launcher": MagicMock(),
    }.items():
        package, attribute = name.rsplit(".", 1)
        monkeypatch.setitem(sys.modules, name, fake)
        monkeypatch.setattr(__import__(package, fromlist=["_"]), attribute, fake, raising=False)
    monkeypatch.setattr(keyboard, "keyboard", MagicMock())
    monkeypatch.setattr(logModule, "installCrashLog", lambda: None)
    monkeypatch.setattr(app.terminal_log, "start", MagicMock(side_effect=FileExistsError))
    monkeypatch.setattr(logModule, "log", lambda *a, **k: logger)
    monkeypatch.setattr(virtual_display, "DisplaySession", MagicMock())
    monkeypatch.setattr(screenData, "setScreenData", lambda: None)
    monkeypatch.setattr(stream, "cloudflaredStream", MagicMock())
    for name in ("ensureRuntimeData", "initializeMacroProfile", "saveSettingFile", "setAppRunState"):
        monkeypatch.setattr(settingsManager, name, lambda *a, **k: None)
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: str(tmp_path))
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(settingsManager, "loadFields", lambda: {})
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {
        "blender_enable": False, "blender_slots": 0, "discord_rich_presence": False})
    for name in ("release_inputs", "atexit", "signal", "subprocess", "mouse", "messageBox", "host_sync", "watch_for_hotkeys",
                 "DisplayColorProfile", "offerFastCapture", "RichPresenceManager", "adjustImage"):
        monkeypatch.setattr(app, name, MagicMock())
    monkeypatch.setattr(app, "missingPermissions", lambda: [])
    monkeypatch.setattr(app, "gather_entries", lambda *a: [])
    monkeypatch.setattr(app, "getWindowSize", lambda name: (0, 0, 800, 600))
    monkeypatch.setattr(app, "isRobloxPlayerRunningMac", lambda: True)
    monkeypatch.setattr(app, "locateImageOnScreen", lambda *a, **k: False)
    monkeypatch.setattr(app, "time", SimpleNamespace(
        time=lambda: time.time() * 20, monotonic=time.monotonic, sleep=lambda seconds: None))
    monkeypatch.setenv("FUZZY_AUTOSTART", "1")
    plan = tmp_path / "plan.json"
    monkeypatch.setenv(PLAN, str(plan))

    def runUntil(finished):
        plan.write_text("[]")
        deadline = time.monotonic() + 60
        state = []

        def tick(seconds):
            gevent.sleep(0.02)  # the real loop yields here, so a native dialog can finish
            if finished(gui.run, (tmp_path / "started").exists()):
                state.append(gui.run.value)
                raise Done
            assert time.monotonic() < deadline, "the app never got there"

        monkeypatch.setattr(app, "eel", SimpleNamespace(sleep=tick, loadTasks=lambda: None))
        try:
            with pytest.raises(Done):
                app.runApp(fakeMacro)
        finally:
            gui.run.value = 0
        return SimpleNamespace(
            titles=[title or text for title, text in (call[0][:2] for call in logger.webhook.call_args_list)],
            run=state[0],
        )

    return SimpleNamespace(gui=gui, started=tmp_path / "started", runUntil=runUntil)


def test_a_start_from_discord_stops_the_tools_and_waits_before_the_macro_begins(appLoop, monkeypatch):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, asked = appLoop.gui, []

    def note(name):
        asked.append((name, gui.run.value, appLoop.started.exists()))

    gui.stopAllTools.side_effect = lambda: note("stop")
    gui.waitForToolsToStop.side_effect = lambda: (note("wait"), True)[1]

    def finished(run, started):
        if run.value == 3 and not asked:
            run.value = 1  # all that /start does
        return started

    appLoop.runUntil(finished)
    assert asked == [("stop", 1, False), ("wait", 1, False)]


def refusedStart(appLoop, monkeypatch):
    """A /start that arrives while a tool still owns input, with the real start path answering it."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui = appLoop.gui
    gui.waitForToolsToStop.return_value = False  # a tool that never stops
    asked = []

    def finished(run, macroStarted):
        if not asked and run.value == 3:
            asked.append(True)
            run.value = 1  # all that /start does
            return False
        return macroStarted or (gui.waitForToolsToStop.called and run.value == 3)

    return appLoop.runUntil(finished)


def test_a_start_from_discord_does_not_begin_while_a_tool_is_still_stopping(appLoop, monkeypatch):
    answered = refusedStart(appLoop, monkeypatch)
    assert not appLoop.started.exists(), "the macro began while a tool still owned input"
    assert "Macro Started" not in answered.titles
    assert answered.run == 3


def test_a_start_that_is_refused_tells_the_user_why(appLoop, monkeypatch):
    answered = refusedStart(appLoop, monkeypatch)
    assert "Tool Still Running" in answered.titles
