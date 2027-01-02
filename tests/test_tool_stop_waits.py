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
from queue import Queue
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
            IS_WINDOWS=False,
            teleport=lambda *a, **k: self.record("teleport"),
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
    # once the real reader is loaded, imports take it from the package instead
    monkeypatch.setattr("modules.screen.ocr", ocr, raising=False)
    monkeypatch.setattr(afb, "mouse", sent.mouse())
    monkeypatch.setattr(afb, "appManager", SimpleNamespace(isAppOpen=lambda name: True, openApp=lambda name: None))
    monkeypatch.setattr(afb, "RobloxWindowBounds", Window)
    monkeypatch.setattr(afb, "mssScreenshot", lambda *box: SimpleNamespace())
    monkeypatch.setattr(afb, "mssScreenshotNP", frame)
    monkeypatch.setattr(afb, "uncheckGridView", lambda window: False)
    send_tool_webhook = gui._send_tool_webhook
    monkeypatch.setattr(gui, "_send_tool_webhook", lambda *a, **k: None)
    monkeypatch.setattr(gui, "_set_tool_presence", lambda *a, **k: None)
    monkeypatch.setattr(gui, "_clear_tool_presence", lambda *a, **k: None)
    gui.setRunState(3)
    try:
        yield SimpleNamespace(gui=gui, input=sent, stuck=stuck, send_tool_webhook=send_tool_webhook)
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
    worker = gui._auto_gifted_basic_bee_runner._thread  # captured before the shutdown
    assert worker is not None and worker.is_alive()
    gui.stopAllTools()
    stopped_request = time.monotonic()
    assert gui.isAnyToolRunning(), "no slow step to wait for: the test would prove nothing"

    gate = getattr(gui, "waitForToolsToStop", None)
    assert gate is not None, "the start path has no way to wait for a tool that was asked to stop"
    answer = {}
    asked = threading.Thread(target=lambda: answer.update(value=gate()), daemon=True)
    asked.start()
    # An active worker has to keep the gate blocked: this polls the worker itself, so a gate that
    # answered early cannot slip through between two checks.
    deadline = time.monotonic() + 20
    while gui.isAnyToolRunning():
        assert "value" not in answer, "the gate answered while a worker was still sending input"
        assert time.monotonic() < deadline, "the worker never stopped"
        time.sleep(0.01)  # a poll of the worker, not a delay to wait for one
    asked.join(20)
    assert answer.get("value") is True
    answered = time.monotonic()

    assert sent.calls("scroll")[-1] > stopped_request, "the worker had already stopped on its own"
    worker.join(20)  # synchronise on the worker instead of sleeping past its exit
    assert not worker.is_alive(), "the worker outlived the gate"
    assert sent.after(answered) == []


def test_the_gate_gives_up_on_a_worker_that_never_stops(tools):
    gui, stuck = tools.gui, tools.stuck
    startScanningAutoGiftedBasicBee(tools)
    stuck["armed"] = True  # the next read of the screen never returns
    assert stuck["entered"].wait(10)
    gui.stopAllTools()

    answer, polls = {}, []

    def service():
        polls.append(len(polls))
        return True

    asked = threading.Thread(target=lambda: answer.update(value=gui.waitForToolsToStop(timeout=1.0, service=service)), daemon=True)
    started = time.monotonic()
    asked.start()
    asked.join(20)

    assert "value" in answer, "waiting for a stuck tool never ended"
    assert answer["value"] is False
    assert len(polls) >= 2, "the gate gave up at its first poll instead of waiting out its timeout"
    # An instant refusal answers in milliseconds; half the timeout still rejects that by measurement
    # while leaving a factor of two to the second it actually waits.
    assert time.monotonic() - started >= 0.5
    assert time.monotonic() - started < 15
    assert gui.isAnyToolRunning()


@pytest.mark.parametrize("runner", ["_auto_clicker_runner", "_auto_gifted_basic_bee_runner", "_ssa_roller_runner", "_hotbar_buff_runner"])
def test_the_gate_waits_for_every_tool(tools, monkeypatch, runner):
    gui = tools.gui
    answer, polls = {}, []

    def service():
        polls.append(len(polls))
        return True

    with monkeypatch.context() as pretending:
        pretending.setattr(getattr(gui, runner), "is_active", lambda: True)
        asked = threading.Thread(
            target=lambda: answer.update(value=gui.waitForToolsToStop(timeout=0.2, service=service)),
            daemon=True)
        started = time.monotonic()
        asked.start()
        asked.join(20)
    assert answer.get("value") is False, "the gate did not wait for %s" % runner
    # An active runner keeps the gate blocked until it goes inactive or the timeout expires: a gate
    # that refuses at its first poll never reaches a second one.
    assert len(polls) >= 2, "the gate gave up on %s at its first poll" % runner
    assert time.monotonic() - started >= 0.1  # half the timeout it was given


def test_a_macro_start_ends_a_server_finder_join_and_waits_for_it(tools, monkeypatch):
    from modules.misc import appManager
    gui = tools.gui
    opening, step = threading.Event(), threading.Event()
    seen = []

    def openDeeplink(link, cancelled):
        opening.set()
        step.wait(20)
        seen.append(cancelled())

    link = "https://www.roblox.com/games/1537690962?privateServerLinkCode=1"
    monkeypatch.setattr(appManager, "openDeeplink", openDeeplink)
    monkeypatch.setattr(gui._server_finder, "find", lambda serverId: {"link": link})
    monkeypatch.setattr(gui, "run", SimpleNamespace(value=3))
    try:
        assert gui.joinFinderServer("a")["ok"]
        assert opening.wait(10)
        assert not gui.joinFinderServer("a")["ok"]
        assert gui.startAutoClickerTool()["message"] == "Roblox is still opening."
        assert not gui.isAnyToolRunning()
        gui.stopAllTools()  # what a macro start does, whether it came from the app, a hotkey or Discord
        assert gui.waitForToolsToStop(timeout=0.2) is False
    finally:
        step.set()
    assert gui.waitForToolsToStop(timeout=10) is True
    assert seen == [True]


@pytest.mark.parametrize("started", ["tool", "macro"])
def test_a_server_finder_join_gives_way_to_a_start_just_before_it(tools, monkeypatch, started):
    from modules.misc import appManager
    gui = tools.gui
    run = SimpleNamespace(value=3)
    opened = []

    def find(serverId):  # the last step before the join asks for its turn
        if started == "tool":
            patch.setattr(gui._hotbar_buff_runner, "is_active", lambda: True)
        else:
            run.value = 2
        return {"link": "https://www.roblox.com/games/1537690962?privateServerLinkCode=1"}

    with monkeypatch.context() as patch:  # undone before the fixture waits for every tool to stop
        patch.setattr(appManager, "openDeeplink", lambda *args: opened.append(args))
        patch.setattr(gui._server_finder, "find", find)
        patch.setattr(gui, "run", run)
        answer = gui.joinFinderServer("a")
        assert not answer["ok"] and answer["busy"]
        assert not gui.isFinderJoining() and opened == []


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
def appLoop(monkeypatch, tmp_path, trackAppProcesses):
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
    gui.claimToolStarts.return_value = True
    monkeypatch.setitem(sys.modules, "gui", gui)
    for name, fake in {
        "modules.misc.appManager": appManager, "modules.misc.diagnostics": MagicMock(),
        "modules.reports.hourly": MagicMock(), "modules.reports.final": MagicMock(),
        "modules.misc.roblox_launcher": MagicMock(),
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
                 "DisplayColorProfile", "installFastCapture", "RichPresenceManager", "adjustImage"):
        monkeypatch.setattr(app, name, MagicMock())
    monkeypatch.setattr(app, "missingPermissions", lambda: [])
    monkeypatch.setattr(app, "robloxRunsAsAdmin", lambda: False)
    monkeypatch.setattr(app, "gather_entries", lambda *a: [])
    monkeypatch.setattr(app, "getWindowSize", lambda name: (0, 0, 800, 600))
    monkeypatch.setattr(app, "isRobloxPlayerRunningMac", lambda: True)
    monkeypatch.setattr(app, "locateImageOnScreen", lambda *a, **k: False)
    monkeypatch.setattr(app, "time", SimpleNamespace(
        time=lambda: time.time() * 20, monotonic=time.monotonic, sleep=lambda seconds: None))
    monkeypatch.setenv("FUZZY_AUTOSTART", "1")
    plan = tmp_path / "plan.json"
    monkeypatch.setenv(PLAN, str(plan))
    trackAppProcesses(app, gui)

    def runUntil(finished, target=fakeMacro):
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
                app.runApp(target)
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

    # The macro takes the tools' input before it asks them to stop, rejects a tool start while it
    # owns it, and takes a requested hop only once the wait has succeeded.
    gui.claimToolStarts.side_effect = lambda **kwargs: (note("claim"), True)[1]
    gui.stopAllTools.side_effect = lambda: note("stop")
    gui.waitForToolsToStop.side_effect = lambda **kwargs: (note("wait"), True)[1]
    gui.takeServerHopRequest.side_effect = lambda: (note("serverHop"), None)[1]
    gui.takeNightHopRequest.side_effect = lambda: (note("nightHop"), None)[1]
    gui.releaseToolStarts.side_effect = lambda: note("release")

    def finished(run, started):
        if run.value == 3 and not asked:
            run.value = 1  # all that /start does
        return started

    appLoop.runUntil(finished)
    assert [name for name, _, _ in asked[:5]] == ["claim", "stop", "wait", "serverHop", "nightHop"]
    assert asked[0] == ("claim", 1, False)
    assert asked[1] == ("stop", 1, False)
    assert asked[2] == ("wait", 1, False)
    # The tools' input is given back on the next pass, once the macro has been asked to start.
    assert [name for name, _, _ in asked[5:]] == ["release"]
    assert appLoop.started.exists()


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


def test_a_tool_start_is_refused_beside_a_macro_start_without_blocking(tools):
    gui = tools.gui
    assert gui.claimToolStarts() is True, "nothing else holds the tools' input"

    result = {}
    asked = threading.Thread(target=lambda: result.update(value=gui.startAutoClickerTool(100, 0)), daemon=True)
    asked.start()
    asked.join(10)
    assert not asked.is_alive(), "a tool start blocked on the macro's claim"
    assert result.get("value") == {"ok": False, "message": "Stop the macro before starting this tool."}
    assert gui.getAutoClickerStatus()["running"] is False

    assert gui.stopAllTools()["ok"] is True  # a stop is never behind the claim
    gui.releaseToolStarts()
    assert gui.claimToolStarts() is True  # and the tools' input comes back
    gui.releaseToolStarts()


def test_every_tool_start_goes_through_the_macros_claim(tools, monkeypatch):
    gui = tools.gui
    starts = {
        "startAutoClickerTool": lambda: gui.startAutoClickerTool(100, 0),
        "startAutoGiftedBasicBeeTool": lambda: gui.startAutoGiftedBasicBeeTool(1, None),
        "startSsaRollerTool": lambda: gui.startSsaRollerTool({"list": []}),
        "startHotbarBuffTool": lambda: gui.startHotbarBuffTool(),
    }
    assert gui.claimToolStarts() is True
    try:
        for name, start in starts.items():
            assert start() == {"ok": False, "message": "Stop the macro before starting this tool."}, name
    finally:
        gui.releaseToolStarts()
    assert gui.isAnyToolRunning() is False, "a tool started beside a macro start"


def test_the_gate_polls_a_service_and_gives_up_when_it_says_no(tools):
    gui, stuck = tools.gui, tools.stuck
    startScanningAutoGiftedBasicBee(tools)
    stuck["armed"] = True
    assert stuck["entered"].wait(10)
    gui.stopAllTools()

    polls, answer = [], {}

    def service():
        polls.append(len(polls))
        return len(polls) < 3  # the third poll says no

    asked = threading.Thread(
        target=lambda: answer.update(value=gui.waitForToolsToStop(timeout=20, service=service)), daemon=True)
    asked.start()
    asked.join(20)

    assert answer.get("value") is False, "the gate ignored the command it was asked to service"
    assert len(polls) == 3, "the gate did not stop at the poll that said no"
    assert gui.isAnyToolRunning(), "the gate waited for the worker anyway"


def test_a_refused_start_shows_the_stopped_state_and_does_not_block_the_loop(appLoop, monkeypatch):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules import app

    gui = appLoop.gui
    gui.waitForToolsToStop.return_value = False  # a tool that never stops
    opened, released, seen = threading.Event(), threading.Event(), {}

    def dialog(title, text):
        if title != "Tool Still Running":
            return  # the app's own start-up dialogs must not hold this test up
        seen["stateWhenShown"] = gui.run.value
        opened.set()
        released.wait(600)  # stays up: a loop that waits for it cannot pass this

    app.messageBox.msgBox = dialog
    retried = []

    def finished(run, macroStarted):
        if not retried and run.value == 3:
            retried.append("first")
            run.value = 1  # all that /start does
            return False
        if opened.is_set() and len(retried) == 1:
            retried.append("second")
            seen["stateWhileShown"] = run.value
            seen["shownWhileRetrying"] = not released.is_set()
            run.value = 1  # /start again while the message is still up
            return False
        if gui.waitForToolsToStop.call_count >= 2:
            seen["openWhenRetried"] = not released.is_set()
            return True
        return False

    try:
        answered = appLoop.runUntil(finished)
    finally:
        released.set()

    assert "Tool Still Running" in answered.titles, "the user was not told why the start was refused"
    assert seen["stateWhenShown"] == 3, "the stopped state was not published before the dialog"
    assert seen["stateWhileShown"] == 3, "the app loop was stuck on the start that was refused"
    assert seen["shownWhileRetrying"] is True, "the loop only ran again after the dialog was closed"
    assert seen.get("openWhenRetried") is True, "the retry's wait ran with the first message already closed"
    assert gui.waitForToolsToStop.call_count >= 2, "a retry was refused behind the dialog"


def test_a_stop_that_arrives_during_the_wait_is_kept_and_nothing_is_sent(appLoop, monkeypatch):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules import app

    gui, dialogs = appLoop.gui, []
    app.messageBox.msgBox = lambda title, text: dialogs.append(title)

    def stopDuringTheWait(**kwargs):
        gui.run.value = 0  # the stop hotkey
        return False  # and a tool that never stops

    gui.waitForToolsToStop.side_effect = stopDuringTheWait
    asked = []

    def finished(run, macroStarted):
        if not asked and run.value == 3:
            asked.append(True)
            run.value = 1  # all that /start does
            return False
        return gui.waitForToolsToStop.called and run.value != 1

    answered = appLoop.runUntil(finished)
    assert "Tool Still Running" not in dialogs, "a message was shown for a start that was already stopped"
    assert "Tool Still Running" not in answered.titles, "a webhook was sent for a start that was already stopped"
    assert gui.run.value != 1, "the newer state was overwritten with a refused start"
    assert not appLoop.started.exists()


def test_a_requested_hop_survives_a_refused_start(appLoop, monkeypatch):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui = appLoop.gui
    gui.waitForToolsToStop.return_value = False  # a tool that never stops
    asked = []

    def finished(run, macroStarted):
        if not asked and run.value == 3:
            asked.append(True)
            run.value = 1  # all that /start does
            return False
        return gui.waitForToolsToStop.called and run.value == 3

    appLoop.runUntil(finished)
    gui.takeServerHopRequest.assert_not_called()
    gui.takeNightHopRequest.assert_not_called()
    assert not appLoop.started.exists()


def discordStop(monkeypatch, run, queue):
    """The real /stop command, on a bot that never connects and shares the app loop's run state and queue.
    Returns a function that answers it with the text the bot sends."""
    import asyncio
    from unittest.mock import AsyncMock

    from modules.discord_bot import discordBot as botModule

    bots = []
    monkeypatch.setattr(botModule, "_patch_discord_response_footers", lambda response_class: None)
    monkeypatch.setattr(botModule.commands.Bot, "run", lambda bot, token: bots.append(bot))
    botModule.clear_settings_cache()
    botModule.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None, standby_command_queue=queue)

    def send():
        response = SimpleNamespace(send_message=AsyncMock())
        interaction = SimpleNamespace(user=SimpleNamespace(id=1), response=response)
        asyncio.run(bots[0].tree.get_command("stop").callback(interaction))
        return response.send_message.call_args[0][0]

    return send


@pytest.mark.parametrize("kind", ["night", "server"])
def test_a_discord_stop_on_a_stopped_macro_clears_the_hop_a_refused_start_left(tools, appLoop, monkeypatch, kind):
    """The hop request lives in the app process, so the bot's /stop has to reach the app loop with it."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules.discord_bot import discordBot as botModule
    from modules.reports.session_end import SessionWatch

    monkeypatch.setattr(SessionWatch, "begin", lambda self: None)
    for key in ("FUZZY_NIGHT_HOP", "FUZZY_SERVER_HOP"):
        monkeypatch.setenv(key, "")
    gui, proxy = tools.gui, appLoop.gui
    callTheRealGui(gui, proxy)
    for name in ("run", "_night_hop_requested", "_server_hop_request", "_night_hop_active", "_server_hop_run"):
        monkeypatch.setattr(gui, name, getattr(gui, name))
    seen = {}

    def wait(**kwargs):
        return proxy.waitForToolsToStop.call_count > 1  # the first start is refused; the next one goes on

    proxy.waitForToolsToStop.side_effect = wait

    def tick(run, started):
        gui.run = run
        if "requested" not in seen and run.value == 3:
            seen["requested"] = (gui.startNightHopTool() if kind == "night" else gui.startServerHopTool("emptiest"))["ok"]
            return False
        if "requested" in seen and "stop" not in seen and run.value == 3:
            assert gui._night_hop_requested or gui._server_hop_request, "the refused start did not leave its hop"
            seen["stop"] = discordStop(monkeypatch, run, standbyLocals()[0])()
            return False
        if "stop" in seen and "cleared" not in seen and run.value == 3:
            seen["cleared"] = not gui._night_hop_requested and gui._server_hop_request is None
            assert gui.start()["ok"], "the macro was not still stopped"
            return False
        return started and run.value == 2

    try:
        result = appLoop.runUntil(tick)
    finally:
        botModule.clear_settings_cache()
    assert seen["requested"] is True
    assert seen["stop"] == "Macro is already stopped"
    assert seen["cleared"], "the next Start still had the hop that /stop should have cancelled"
    assert not os.environ.get("FUZZY_NIGHT_HOP") and not os.environ.get("FUZZY_SERVER_HOP"), "the next start was a hop"
    assert "Macro Started" in result.titles


def test_a_discord_stop_during_standby_keeps_the_standby(appLoop, monkeypatch):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, seen = appLoop.gui, {}

    def tick(run, started):
        if "standby" not in seen:
            run.value = 3
            standbyLocals()[0].put({"action": "enable"})
            seen["standby"] = True
            return False
        if "stop" not in seen:
            assert standbyLocals()[1].active
            seen["stop"] = discordStop(monkeypatch, run, standbyLocals()[0])()
            return False
        seen["after"] = bool(standbyLocals()[1].active), run.value
        return True

    result = appLoop.runUntil(tick)
    assert seen["stop"] == "Macro is already stopped"
    assert seen["after"] == (True, 3), "/stop while stopped ended the standby"
    assert "Macro Standby Disabled" not in result.titles and "Macro Standby Enabled" in result.titles
    assert not appLoop.started.exists()


def test_a_start_asked_for_after_a_discord_stop_keeps_its_own_hop(tools, appLoop, monkeypatch):
    """The app loop only sees the stop later; a hop asked for meanwhile is newer than it."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules.reports.session_end import SessionWatch

    monkeypatch.setattr(SessionWatch, "begin", lambda self: None)
    for key in ("FUZZY_NIGHT_HOP", "FUZZY_SERVER_HOP"):
        monkeypatch.setenv(key, "")
    gui, proxy = tools.gui, appLoop.gui
    callTheRealGui(gui, proxy)
    for name in ("run", "_night_hop_requested", "_server_hop_request", "_night_hop_active", "_server_hop_run"):
        monkeypatch.setattr(gui, name, getattr(gui, name))
    seen = {}

    def tick(run, started):
        gui.run = run
        if "requested" not in seen and run.value == 3:
            standbyLocals()[0].put({"action": "cancel_hops"})  # what /stop queued a moment earlier
            seen["requested"] = gui.startServerHopTool("emptiest")["ok"]
            return False
        return started and run.value == 2

    appLoop.runUntil(tick)
    assert seen["requested"] is True
    assert os.environ.get("FUZZY_SERVER_HOP"), "the newer start lost its hop to the older stop"


@pytest.mark.parametrize("kind", ["night", "server"])
@pytest.mark.parametrize("outcome", ["stop", "standby", "timeout", "timeoutThenStandby", "replace"])
def test_next_start_after_an_interrupted_hop(tools, appLoop, monkeypatch, kind, outcome):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules.reports.session_end import SessionWatch

    monkeypatch.setattr(SessionWatch, "begin", lambda self: None)
    for key in ("FUZZY_NIGHT_HOP", "FUZZY_SERVER_HOP"):
        monkeypatch.setenv(key, "")
    gui, proxy = tools.gui, appLoop.gui
    for name in ("run", "_night_hop_requested", "_server_hop_request", "_night_hop_active", "_server_hop_run"):
        monkeypatch.setattr(gui, name, getattr(gui, name))
    proxy.takeServerHopRequest.side_effect = gui.takeServerHopRequest
    proxy.takeNightHopRequest.side_effect = gui.takeNightHopRequest
    proxy.cancelHopRequests.side_effect = lambda: gui.cancelHopRequests()
    requests, standby = [], []

    def request(mode):
        result = gui.startNightHopTool() if mode == "night" else gui.startServerHopTool("emptiest")
        assert result["ok"]
        requests.append(mode)

    def wait(service=None):
        if service is None or proxy.waitForToolsToStop.call_count > 1:
            return True
        if outcome == "stop":
            gui.run.value = 0  # /stop does not call gui.stop()
        elif not outcome.startswith("timeout"):
            queue = standbyLocals()[0]
            queue.put({"action": "enable"})
            if outcome == "replace":
                queue.put({"action": "disable"})
        return False  # also exercise a shutdown arriving on the last, unsuccessful poll

    def display(state):
        if state == 3 and outcome == "replace" and len(requests) == 1:
            # Standby has acknowledged this stop but the original wait has not returned to the loop.
            request("server" if kind == "night" else "night")

    proxy.waitForToolsToStop.side_effect = wait
    proxy.setRunState.side_effect = display

    def tick(run, started):
        if not requests and run.value == 3:
            gui.run = run
            request(kind)
        elif len(requests) == 2 and run.value == 3:
            pytest.fail("the new Start was lost")
        elif len(requests) == 1 and run.value == 3:
            assert not started and outcome != "replace"
            if outcome == "timeoutThenStandby" and not standby:
                assert gui._night_hop_requested or gui._server_hop_request, "nothing was left to cancel"
                standbyLocals()[0].put({"action": "enable"})
                standby.append(True)
                return False
            assert bool(standbyLocals()[1].active) == (outcome in ("standby", "timeoutThenStandby"))
            assert not gui._night_hop_active and not gui._server_hop_run
            assert gui.start()["ok"]
            requests.append(kind if outcome == "timeout" else "ordinary")
        return started

    result = appLoop.runUntil(tick)
    assert len(requests) == 2
    assert ("Tool Still Running" in result.titles) == outcome.startswith("timeout")
    assert bool(os.environ.get("FUZZY_NIGHT_HOP")) == (requests[-1] != "ordinary")
    assert bool(os.environ.get("FUZZY_SERVER_HOP")) == (requests[-1] == "server")
    assert not gui._night_hop_requested and not gui._server_hop_request


@pytest.mark.parametrize("kind", ["night", "server"])
def test_a_new_hop_supersedes_a_pending_retry(tools, monkeypatch, kind):
    gui = tools.gui
    monkeypatch.setattr(gui.settingsManager, "loadAllSettings", lambda: {})
    monkeypatch.setattr(gui, "run", SimpleNamespace(value=3))
    monkeypatch.setattr(gui, "_night_hop_requested", False)
    monkeypatch.setattr(gui, "_server_hop_request", None)
    for mode in (kind, "night" if kind == "server" else "server"):
        gui.run.value = 3  # a timeout refused the previous start
        assert (gui.startNightHopTool() if mode == "night" else gui.startServerHopTool("emptiest"))["ok"]
        assert bool(gui._night_hop_requested) == (mode == "night")
        assert bool(gui._server_hop_request) == (mode == "server")


@pytest.mark.parametrize("command", ["enable", "quit"])
def test_shutdown_during_claim_leaves_the_tool_its_claim(tools, appLoop, monkeypatch, command):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, proxy = tools.gui, appLoop.gui
    assert gui.claimToolStarts()

    def claim(**kwargs):
        standbyLocals()[0].put({"action": command})
        started = time.monotonic()
        answer = gui.claimToolStarts(timeout=3, **kwargs)
        assert time.monotonic() - started < 2, "shutdown waited for the claim timeout"
        return answer

    proxy.claimToolStarts.side_effect = claim
    proxy.releaseToolStarts.side_effect = gui.releaseToolStarts

    def tick(run, started):
        if proxy.claimToolStarts.called:
            assert standbyLocals()[1].active
            return True
        if run.value == 3:
            run.value = 1
        return False

    try:
        if command == "quit":
            with pytest.raises(SystemExit):
                appLoop.runUntil(tick)
        else:
            assert "Tool Still Running" not in appLoop.runUntil(tick).titles
        assert not appLoop.started.exists()
        assert all(not call.kwargs for call in proxy.waitForToolsToStop.call_args_list), "the start waited for the tools"
        proxy.releaseToolStarts.assert_not_called()
        assert not gui.claimToolStarts(timeout=0)
    finally:
        gui.releaseToolStarts()


def callTheRealGui(gui, proxy):
    """Send the app loop's and the hotkeys' calls to the real gui, except the ones that need a window."""
    for name in ("startAutoClickerTool", "startAutoGiftedBasicBeeTool", "startHotbarBuffTool", "isAnyToolRunning",
                 "stopAllTools", "claimToolStarts", "waitForToolsToStop", "releaseToolStarts", "getRunState", "setRunState",
                 "takeServerHopRequest", "takeNightHopRequest", "cancelHopRequests"):
        getattr(proxy, name).side_effect = getattr(gui, name)
    proxy.isKeybindRecording.return_value = False


def fakeWorker(monkeypatch, runner):
    """Replace what a tool's worker does. The tool's real start and stop still own the thread."""
    began, release = [], threading.Event()

    def work(*args):
        began.append(threading.current_thread())
        if len(began) == 1:
            release.wait(30)  # a step that takes a while to notice the stop
        runner._stop_event.wait(30)
        runner._update_status(running=False, state="idle")

    monkeypatch.setattr(runner, "_run", work)
    return began, release


@pytest.mark.parametrize("setting, runner", [
    ("auto_gifted_basic_bee_start_keybind", "_auto_gifted_basic_bee_runner"),
    ("autoclicker_keybind", "_auto_clicker_runner"),
    ("hotbar_buff_start_keybind", "_hotbar_buff_runner"),
])
def test_a_hotkey_restart_does_not_outlive_standby(tools, appLoop, monkeypatch, setting, runner):
    """A key pressed while its tool is still stopping waits for the old worker. Standby stops every
    tool during that wait, so the key must not bring the tool back once the worker is gone."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules.controls import hotkeys

    gui, proxy = tools.gui, appLoop.gui
    callTheRealGui(gui, proxy)
    runner = getattr(gui, runner)
    began, release = fakeWorker(monkeypatch, runner)
    settings = {"start_keybind": "F1", "stop_keybind": "F3", "hotbar_buff_start_keybind": "", setting: "F8"}
    monkeypatch.setattr(gui.settingsManager, "loadAllSettings", lambda: dict(
        settings, blender_enable=False, blender_slots=0, discord_rich_presence=False))
    monkeypatch.setattr(hotkeys, "keyboard", SimpleNamespace(
        Listener=lambda **callbacks: SimpleNamespace(start=lambda: None, **callbacks)))
    monkeypatch.setattr(hotkeys, "messageBox", MagicMock())
    monkeypatch.setattr(hotkeys, "DEBOUNCE_SECONDS", 0)
    joining, standbyDone, seen = threading.Event(), threading.Event(), {}

    def press():
        seen["listener"].on_press("Key.f8")
        seen["listener"].on_release("Key.f8")

    def claim(**kwargs):
        standbyLocals()[0].put({"action": "enable"})  # /standby arrives while the start waits
        seen["claimed"] = gui.claimToolStarts(**kwargs)
        return seen["claimed"]

    proxy.claimToolStarts.side_effect = claim

    def tick(run, started):
        if "key" not in seen and run.value == 3:
            seen["listener"] = hotkeys.watch_for_hotkeys(run)()
            press()
            assert gui.isAnyToolRunning(), "the key never started the tool"
            old = runner._thread
            runner.stop()

            def join(timeout=None):
                if threading.current_thread() is seen["key"]:
                    joining.set()
                    standbyDone.wait(30)
                    release.set()  # the old worker ends inside the restart's own join
                    timeout = 10
                threading.Thread.join(old, timeout)

            old.join = join
            seen["key"] = threading.Thread(target=press, daemon=True)
            seen["key"].start()
            assert joining.wait(10), "the restart did not wait for the old worker"
            run.value = 1  # all that /start does
        elif standbyLocals()[1].active:
            standbyDone.set()
            seen["key"].join(20)
            assert not seen["key"].is_alive() and run.value == 3
            seen["afterStandby"] = len(began), gui.isAnyToolRunning()
            if seen["afterStandby"] == (1, False):
                press()  # a newer press is a new request
                seen["afterNewPress"] = gui.isAnyToolRunning()
            return True
        return False

    try:
        appLoop.runUntil(tick)
    finally:
        standbyDone.set()
        release.set()
    assert seen["claimed"] is False
    assert seen["afterStandby"] == (1, False), "the tool started again after standby"
    assert seen["afterNewPress"] is True
    assert not appLoop.started.exists()


@pytest.mark.parametrize("name, runner, args", [
    ("startAutoClickerTool", "_auto_clicker_runner", ()),
    ("startAutoGiftedBasicBeeTool", "_auto_gifted_basic_bee_runner", ()),
    ("startSsaRollerTool", "_ssa_roller_runner", ({"main_passive": "pop"},)),
    ("startHotbarBuffTool", "_hotbar_buff_runner", ()),
])
def test_a_stop_during_any_tool_start_wins(tools, monkeypatch, name, runner, args):
    gui = tools.gui
    began, release = fakeWorker(monkeypatch, getattr(gui, runner))
    release.set()
    stops = []

    def stopOnce(answer):
        if not stops:
            stops.append(gui.stopAllTools())
        return answer

    with monkeypatch.context() as during:
        during.setattr(gui.settingsManager, "loadAllSettings", lambda: stopOnce({}))
        during.setattr(gui, "getRunState", lambda: stopOnce(3))
        assert getattr(gui, name)(*args)["ok"] is False
    assert stops and not began and not gui.isAnyToolRunning()
    assert getattr(gui, name)(*args)["ok"] is True, "a start after the stop was refused too"


@pytest.mark.parametrize("kind", ["night", "server"])
def test_an_ordinary_start_after_a_hop_is_not_shown_as_one(tools, appLoop, monkeypatch, kind):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules.reports.session_end import SessionWatch
    from modules.server_list import HopHistory

    monkeypatch.setattr(SessionWatch, "begin", lambda self: None)
    for key in ("FUZZY_NIGHT_HOP", "FUZZY_SERVER_HOP"):
        monkeypatch.setenv(key, "")
    gui, proxy = tools.gui, appLoop.gui
    callTheRealGui(gui, proxy)
    for name in ("run", "_night_hop_requested", "_server_hop_request", "_night_hop_active", "_server_hop_run"):
        monkeypatch.setattr(gui, name, None)
    shown = []

    def look(when):
        state = gui.getServerHopState("emptiest")
        shown.append((when, state["hopping"], state["macroRunning"], state["progress"]))

    def wait(**kwargs):
        look("waiting")
        return gui.waitForToolsToStop(**kwargs)

    proxy.waitForToolsToStop.side_effect = wait

    def tick(run, started):
        gui.run = run
        if not shown:
            assert (gui.startNightHopTool() if kind == "night" else gui.startServerHopTool("emptiest"))["ok"]
            look("requested")
        elif len(shown) == 2 and started and run.value == 2:
            if kind == "server":
                HopHistory().setProgress(gui._server_hop_run["run"], 1, "Hopped", done=True)
            look("running")
            run.value = 0  # all that /stop does
        elif len(shown) == 3 and run.value == 3:
            appLoop.started.unlink()
            look("stopped")
            run.value = 1  # all that /start does
            look("starting")
        elif len(shown) == 6 and started and run.value == 2:
            look("running")
            return True
        return False

    appLoop.runUntil(tick)
    searching = "Hopping servers until one is night" if kind == "night" else ""
    finished = "" if kind == "night" else "Hopped"
    assert shown == [
        ("requested", True, False, searching), ("waiting", True, False, searching),
        ("running", True, False, searching or finished), ("stopped", False, False, finished),
        ("starting", False, True, ""), ("waiting", False, True, ""), ("running", False, True, ""),
    ]


def standbyLocals():
    """The app loop's own standby queue and state, the way the Discord bot reaches them."""
    frame_ = sys._getframe()
    while frame_ is not None:
        if frame_.f_code.co_name == "runApp" and "standbyCommandQueue" in frame_.f_locals:
            locals_ = frame_.f_locals
            return locals_["standbyCommandQueue"], locals_["standbyState"]
        frame_ = frame_.f_back
    raise AssertionError("the app loop's standby queue was not found")


def test_a_standby_command_queued_during_the_wait_cancels_the_start(appLoop, monkeypatch):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, asked, seen = appLoop.gui, [], {}

    def wait(service=None):
        if service is None:
            return True  # the standby's own wait
        queue, state = standbyLocals()
        queue.put({"action": "enable"})  # /standby enable arrives while the tools stop
        asked.append(service())
        seen["active"] = bool(state.active)
        return False  # a tool that never stops

    gui.waitForToolsToStop.side_effect = wait
    started = []

    def finished(run, macroStarted):
        if not started and run.value == 3:
            started.append(True)
            run.value = 1  # all that /start does
            return False
        return gui.waitForToolsToStop.called and run.value != 1

    answered = appLoop.runUntil(finished)
    assert asked == [False], "the queued shutdown did not cancel the start"
    assert seen["active"] is True, "the queued shutdown was not processed while the macro waited"
    assert not appLoop.started.exists()
    assert "Tool Still Running" not in answered.titles


def test_a_standby_command_that_arrives_with_the_last_poll_cancels_the_start(appLoop, monkeypatch):
    """The wait succeeds, and the shutdown was queued just before it answered: the start path
    has to look at the queue once more before it starts anything."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, seen = appLoop.gui, {}

    def wait(service=None):
        if service is None:
            return True  # the standby's own wait
        queue, state = standbyLocals()
        queue.put({"action": "enable"})
        seen["activeAfterWait"] = bool(state.active)
        return True  # the tools stopped, so the wait itself succeeded

    gui.waitForToolsToStop.side_effect = wait
    started = []

    def finished(run, macroStarted):
        if not started and run.value == 3:
            started.append(True)
            run.value = 1  # all that /start does
            return False
        if gui.waitForToolsToStop.called and run.value != 1:
            seen["activeWhenTheLoopCameBack"] = bool(standbyLocals()[1].active)
            return True
        return False

    answered = appLoop.runUntil(finished)
    assert seen["activeAfterWait"] is False, "the shutdown was processed before the wait answered"
    assert seen["activeWhenTheLoopCameBack"] is True, "the queued shutdown was still waiting when the start went on"
    assert not appLoop.started.exists(), "the macro started before the queued shutdown was processed"
    assert "Tool Still Running" not in answered.titles


def runAppLocals(name):
    """A local of the running app loop, the way the Discord bot and the signals reach it."""
    frame_ = sys._getframe()
    while frame_ is not None:
        if frame_.f_code.co_name == "runApp" and name in frame_.f_locals:
            return frame_.f_locals
        frame_ = frame_.f_back
    raise AssertionError("the app loop's %s was not found" % name)


def test_a_quit_request_during_the_wait_ends_the_app_loop(appLoop, monkeypatch):
    """A quit signal has to be seen between the gate's polls, the way showMessageBox sees it."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, seen = appLoop.gui, []

    def wait(service=None):
        runAppLocals("quitRequested")["quitRequested"].append(15)  # a quit while the tools stop
        if service is not None:
            service()
        seen.append(True)
        return True  # the tool then exits, so nothing else stops the start

    gui.waitForToolsToStop.side_effect = wait
    started = []

    def finished(run, macroStarted):
        if not started and run.value == 3:
            started.append(True)
            run.value = 1  # all that /start does
            return False
        return gui.waitForToolsToStop.called

    with pytest.raises(SystemExit):
        appLoop.runUntil(finished)
    assert not appLoop.started.exists(), "the macro began after a quit request"


def test_a_stop_during_a_wait_that_succeeds_leaves_the_real_stats_alone(appLoop, monkeypatch):
    """The tool exits after /stop, so the wait succeeds: the start path has to stop right after the
    wait, before it archives and resets the real hourly report or starts a new statistics session."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    import importlib

    import modules.reports as reports
    import modules.misc.settingsManager as settingsManager
    from modules import app

    # The fixture stands in for the report modules; this one needs the real ones.
    for moduleName in ("modules.reports.hourly", "modules.reports.statistics"):
        sys.modules.pop(moduleName, None)
        attribute = moduleName.rsplit(".", 1)[1]
        if hasattr(reports, attribute):
            delattr(reports, attribute)
    importlib.import_module("modules.reports.hourly")
    realStatistics = importlib.import_module("modules.reports.statistics")

    realStatistics.startSession()  # a real session, so a second one is visible
    settingsManager.saveUserLiteral("hourly_report_history.txt", [{"marker": "kept"}])
    historyPath = Path(settingsManager.getUserDataPath("hourly_report_history.txt"))
    beforeStatistics = realStatistics.load()
    assert historyPath.exists() and "kept" in historyPath.read_text()

    gui = appLoop.gui

    def stopWhileTheToolExits(**kwargs):
        gui.run.value = 0  # /stop during the wait
        return True  # and the tool then exits, so the wait succeeds

    gui.waitForToolsToStop.side_effect = stopWhileTheToolExits
    started = []

    def finished(run, macroStarted):
        if not started and run.value == 3:
            started.append(True)
            run.value = 1  # all that /start does
            return False
        return gui.waitForToolsToStop.called and run.value != 1

    answered = appLoop.runUntil(finished)
    assert realStatistics.load() == beforeStatistics, "a new statistics session was started after the Stop"
    assert "kept" in historyPath.read_text(), "the real hourly report was archived and reset after the Stop"
    assert not appLoop.started.exists()
    assert "Tool Still Running" not in answered.titles


# --------------------------------- Keep or reroll from Discord ---------------------------------

def Shared():
    """The value the app's manager shares between the bee tool and the Discord bot."""
    from modules.controls.bee_prompt_slot import BeePromptSlot

    return BeePromptSlot()


BEE_SETTINGS = {"discord_delivery_mode": "discord_bot", "discord_bot_token": "token", "route_default": "123", "discord_command_style": "slash"}


def waitUntil(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert condition(), "the condition never became true"


@pytest.fixture
def rollingBee(tools, monkeypatch):
    """The bee tool on a roll that reads "Gifted Basic Bee" every time, so it asks keep or reroll.
    Its dialogs are recorded instead of shown; nothing is sent to Discord unless a test asks for it."""
    import modules.screen
    import modules.submacros.autoGiftedBasicBee as afb
    from modules.logging import log as logModule

    ocr = sys.modules["modules.screen.ocr"]
    ocr.ocrRead = lambda image: [("", ("Gifted Basic Bee", 1))]
    monkeypatch.setattr(modules.screen, "ocr", ocr, raising=False)  # the tool imports the name again, lazily
    monkeypatch.setattr(afb, "time", SimpleNamespace(sleep=lambda seconds: None, time=time.time))
    monkeypatch.setattr(tools.gui, "_send_tool_webhook", tools.send_tool_webhook)  # the real one queues for the bot
    dialogs, queue, webhooks = [], Queue(), []
    monkeypatch.setattr(afb.messageBox, "msgBoxOkCancel", lambda title, body: dialogs.append(body) or True)
    runner = tools.gui._auto_gifted_basic_bee_runner
    monkeypatch.setattr(runner, "_find_item_in_inventory", lambda item: {"royaljelly": (40, 180), "basicegg": (40, 220)}[item])
    monkeypatch.setattr(runner, "_drag_item_to_bee_slot", lambda item, slot: None)
    monkeypatch.setattr(runner, "_wait_for_yes_and_click", lambda: True)
    monkeypatch.setattr(runner, "_match_template_on_image", lambda *args: False)

    def deliver(settings):
        """Give the gui a real logger with these delivery settings; its messages queue for the bot.
        Webhook deliveries are recorded, not sent: tests do not reach Discord."""
        monkeypatch.setattr(tools.gui.settingsManager, "loadAllSettings", lambda: settings)
        monkeypatch.setattr(logModule.logWebhook, "webhook", lambda **data: webhooks.append(data["desc"]))
        logger = logModule.log(Queue(), False, "", False, discordMessageQueue=queue, routeSettings=logModule.build_route_settings(settings))
        monkeypatch.setattr(tools.gui, "_tool_logger", logger)

    try:
        yield SimpleNamespace(gui=tools.gui, runner=runner, dialogs=dialogs, queue=queue, webhooks=webhooks, deliver=deliver, start=tools.gui.startAutoGiftedBasicBeeTool)
    finally:
        settle(tools.gui)


def questionQueued(bee):
    """Wait for the tool's question to reach the bot's message queue, past the tool's other messages."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        data = bee.queue.get(timeout=20)
        if "_beePrompt" in data:
            assert (data["title"], data["channel_id"]) == ("Auto Gifted Basic Bee", "123")
            assert "Keep the bee" in data["desc"] and "Reroll" in data["desc"]
            return data["_beePrompt"]
    raise AssertionError("the question never reached the bot's queue")


def startAsking(bee, monkeypatch):
    """Start the tool with the bot's shared value in place; returns the value and the question's number."""
    shared = Shared()
    monkeypatch.setattr(bee.runner, "command", shared)
    assert bee.start(1)["ok"]
    return shared, questionQueued(bee)


def questionsQueued(bee):
    return sum(1 for data in list(bee.queue.queue) if "_beePrompt" in data)


def test_the_question_goes_to_discord_with_keep_and_reroll_and_keep_stops_the_tool(rollingBee, monkeypatch):
    bee = rollingBee
    bee.deliver(BEE_SETTINGS)
    shared, prompt_id = startAsking(bee, monkeypatch)
    assert bee.dialogs == [], "the local dialog opened although Discord is asking"
    assert bee.runner.get_status()["running"] is True
    shared.value = f"sent:{prompt_id}"  # what the bot writes once it has posted the message
    shared.value = f"keep:{prompt_id}"  # the Keep the bee button
    waitUntil(lambda: not bee.gui.isAnyToolRunning())
    status = bee.runner.get_status()
    assert (status["result"], status["message"]) == ("stopped", "Stopped after a paused result was kept.")
    assert (status["royal_jellies_used"], status["basic_eggs_used"]) == (1, 0), "the bee was rerolled"
    assert bee.dialogs == []


def test_reroll_from_discord_rolls_again_and_asks_again(rollingBee, monkeypatch):
    bee = rollingBee
    bee.deliver(BEE_SETTINGS)
    shared, prompt_id = startAsking(bee, monkeypatch)
    shared.value = f"reroll:{prompt_id}"
    assert questionQueued(bee) != prompt_id, "the tool did not ask again after the reroll"
    assert bee.runner.get_status()["basic_eggs_used"] == 1, "no Basic Egg was used after the reroll"
    assert bee.dialogs == []
    shared.value = f"keep:{prompt_id + 1}"
    waitUntil(lambda: not bee.gui.isAnyToolRunning())
    status = bee.runner.get_status()
    assert (status["rolls"], status["royal_jellies_used"], status["basic_eggs_used"]) == (2, 1, 1), "jelly, egg"
    assert status["result"] == "stopped"


@pytest.mark.parametrize("posted, reason", [(True, "nobody answered in Discord"), (False, "the question could not be sent to Discord")])
def test_a_question_nobody_answers_keeps_the_bee(rollingBee, monkeypatch, posted, reason):
    from modules.submacros.autoGiftedBasicBee import AutoGiftedBasicBeeRunner

    monkeypatch.setattr(AutoGiftedBasicBeeRunner, "DISCORD_SEND_TIMEOUT", 0.3)
    monkeypatch.setattr(AutoGiftedBasicBeeRunner, "DISCORD_ANSWER_TIMEOUT", 0.3)
    bee = rollingBee
    bee.deliver(BEE_SETTINGS)
    shared, prompt_id = startAsking(bee, monkeypatch)
    if posted:
        shared.value = f"sent:{prompt_id}"
    waitUntil(lambda: not bee.gui.isAnyToolRunning())
    status = bee.runner.get_status()
    assert (status["result"], status["message"]) == ("stopped", f"Stopped and kept the bee because {reason}.")
    assert (status["royal_jellies_used"], status["basic_eggs_used"]) == (1, 0), "the bee was rerolled without an answer"
    assert bee.dialogs == [], "a dialog opened after Discord was asked"
    assert shared.value == f"closed:{prompt_id}", "the bot was not told that its buttons are too late"


def test_a_stop_while_discord_is_asked_keeps_the_bee_and_ends_the_wait_at_once(rollingBee, monkeypatch):
    bee = rollingBee
    bee.deliver(BEE_SETTINGS)
    shared, prompt_id = startAsking(bee, monkeypatch)
    shared.value = f"sent:{prompt_id}"
    assert bee.gui.isAnyToolRunning()
    began = time.monotonic()
    bee.gui.stopAllTools()
    assert bee.gui.waitForToolsToStop(timeout=5) is True, "the worker kept waiting for Discord after the Stop"
    elapsed = time.monotonic() - began
    assert elapsed < 2, f"a /start after the Stop waited {elapsed:.2f}s for the worker"
    status = bee.runner.get_status()
    assert (status["result"], status["message"]) == ("stopped", "Stopped by user.")
    assert (status["royal_jellies_used"], status["basic_eggs_used"]) == (1, 0), "the bee was rerolled after the Stop"
    assert shared.value == f"closed:{prompt_id}"
    shared.value = f"reroll:{prompt_id}"  # a button pressed after the worker is gone changes nothing
    assert bee.runner.get_status()["basic_eggs_used"] == 0
    assert not bee.gui.isAnyToolRunning()


@pytest.mark.parametrize("settings", [
    {"discord_delivery_mode": "webhook", "webhook_link": "https://discord.com/api/webhooks/1/main"},
    {**BEE_SETTINGS, "discord_command_style": "prefix"},
    {**BEE_SETTINGS, "route_default": ""},
    {**BEE_SETTINGS, "discord_bot_token": " "},
], ids=["webhook", "prefix-bot", "no-channel", "no-token"])
def test_without_bot_buttons_the_local_dialog_asks_as_before(rollingBee, monkeypatch, settings):
    bee = rollingBee
    monkeypatch.setattr(bee.runner, "command", Shared())
    bee.deliver(settings)
    assert bee.start(1)["ok"]
    waitUntil(lambda: not bee.gui.isAnyToolRunning())
    assert bee.dialogs == ["Gifted Basic Bee detected.\nPress OK to keep it and stop, or Cancel to continue rerolling."]
    assert questionsQueued(bee) == 0, "a question without buttons was queued for the bot"
    status = bee.runner.get_status()
    assert (status["result"], status["message"]) == ("stopped", "Stopped after a paused result was kept.")
    if settings["discord_delivery_mode"] == "webhook":
        # The tool's last message goes out by webhook: wait for it while the sender is still faked.
        waitUntil(lambda: "Auto Gifted Basic Bee: Stopped after a paused result was kept." in bee.webhooks)
        assert not any("Keep the bee" in desc for desc in bee.webhooks), "the question went out by webhook"


def test_without_a_logger_the_local_dialog_asks_as_before(rollingBee):
    bee = rollingBee
    assert bee.start(1)["ok"]
    waitUntil(lambda: not bee.gui.isAnyToolRunning())
    assert len(bee.dialogs) == 1 and bee.runner.get_status()["result"] == "stopped"


@pytest.mark.parametrize("style", ["slash", "prefix"])
def test_on_legacy_discord_py_the_bee_question_goes_to_discord_for_either_style(rollingBee, monkeypatch, style):
    from modules.discord_bot import legacyCommands

    monkeypatch.setattr(legacyCommands, "IS_LEGACY", True)
    bee = rollingBee
    bee.deliver({**BEE_SETTINGS, "discord_command_style": style})
    shared, prompt_id = startAsking(bee, monkeypatch)
    shared.value = f"sent:{prompt_id}"
    shared.value = f"keep:{prompt_id}"
    waitUntil(lambda: not bee.gui.isAnyToolRunning())
    assert bee.dialogs == []
    assert bee.runner.get_status()["result"] == "stopped"


@pytest.mark.parametrize("answer, kept", [("reroll", False), ("keep", True)])
def test_an_answer_that_lands_as_the_wait_times_out_is_honoured(monkeypatch, answer, kept):
    from modules.controls.bee_prompt_slot import BeePromptSlot
    from modules.submacros.autoGiftedBasicBee import AutoGiftedBasicBeeRunner

    class AnsweredAtTheDeadline(BeePromptSlot):
        def move(self, prompt_id, states, to):
            if to == "closed" and self.value == f"waiting:{prompt_id}":
                self.value = f"{answer}:{prompt_id}"  # accepted between the tool's read and its close
            return super().move(prompt_id, states, to)

    runner = AutoGiftedBasicBeeRunner(event_callback=lambda *a, **k: True)
    slot = runner.command = AnsweredAtTheDeadline()
    monkeypatch.setattr(AutoGiftedBasicBeeRunner, "DISCORD_SEND_TIMEOUT", 0)

    assert runner._ask_discord(slot, "Gifted Basic Bee detected.")[0] is kept
    assert slot.value == f"{answer}:1"


def test_a_stop_from_discord_ends_only_the_bee_tool_with_the_bee_kept(rollingBee, monkeypatch):
    bee = rollingBee
    bee.deliver(BEE_SETTINGS)
    shared, prompt_id = startAsking(bee, monkeypatch)
    others = []
    monkeypatch.setattr(bee.gui, "stopAllTools", lambda: others.append(True))
    assert shared.move(prompt_id, ("waiting", "sent"), "stopping")
    waitUntil(lambda: shared.value == f"closed:{prompt_id}")
    waitUntil(lambda: not bee.gui._auto_gifted_basic_bee_runner.is_active())
    assert bee.runner.get_status()["basic_eggs_used"] == 0, "the bee was rerolled after the Stop"
    assert bee.dialogs == [] and others == []


def test_spawned_clients_share_the_bee_slot_and_cannot_strand_it(monkeypatch):
    import multiprocessing
    from modules.controls.bee_prompt_slot import register_bee_prompt_slot

    # A long TMPDIR can exceed the manager's Unix socket path limit.
    monkeypatch.setenv("TMPDIR", "/tmp")
    register_bee_prompt_slot()
    ctx = multiprocessing.get_context("spawn")
    with ctx.Manager() as manager:
        slot = manager.BeePromptSlot()
        slot.value = "sent:3"
        proc = ctx.Process(target=_answerAndDie, args=(slot,))
        proc.start()
        try:
            proc.join(20)
            assert proc.exitcode == 0
        finally:
            if proc.is_alive():
                proc.kill()
                proc.join(5)
        assert slot.value == "reroll:3"
        assert slot.move(3, ("reroll",), "closed") is True


def _answerAndDie(slot):
    import os

    slot.move(3, ("waiting", "sent"), "reroll")
    os._exit(0)  # no client-side cleanup


def remoteState():
    """The app loop's record of why the macro stopped and what a start waits for, as the bot reads it."""
    return runAppLocals("remoteState")["remoteState"]


def test_a_refused_start_records_for_discord_the_text_its_alert_carries(appLoop, monkeypatch):
    """The bot's /start reply quotes the refusal, so the record must hold the alert's own text and
    be there before the stopped state is."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules import app

    gui, seen, asked = appLoop.gui, {}, []
    gui.waitForToolsToStop.return_value = False  # a tool that never stops

    # The record takes the app's clock when it is written: if the state is already 3 at that
    # moment, the bot could have read the old reason.
    clock = app.time

    def now():
        if asked and not seen.get("done"):
            seen.setdefault("stateWhenTimed", []).append(gui.run.value)
        return clock.time()

    monkeypatch.setattr(app, "time", SimpleNamespace(time=now, monotonic=clock.monotonic, sleep=clock.sleep))

    def finished(run, macroStarted):
        if not asked and run.value == 3:
            asked.append(True)
            run.value = 1  # all that /start does
            return False
        if gui.waitForToolsToStop.called and run.value == 3:
            seen["reasonWhenStopped"] = remoteState().reason
            logger = runAppLocals("logger")["logger"]
            seen["alert"] = [call.args[1] for call in logger.webhook.call_args_list if call.args[0] == "Tool Still Running"]
            seen["done"] = True
            return True
        return False

    appLoop.runUntil(finished)
    assert seen["alert"], "the app sent no alert for the refused start"
    assert seen["reasonWhenStopped"] == "Tool Still Running: " + seen["alert"][-1]
    assert 3 not in seen["stateWhenTimed"], "the reason was recorded after the state said stopped"


def test_a_stop_requested_by_the_user_replaces_an_old_reason_with_stopped(appLoop):
    """A refusal must not stay the last reason once a later run was stopped by hand."""
    seen, stopped = {}, []

    def finished(run, macroStarted):
        if "state" not in seen:
            state = seen["state"] = remoteState()
            state.reason = "Missing Permission: an earlier refusal"
        if macroStarted and run.value == 2:
            stopped.append(True)
            run.value = 0  # /stop or the stop hotkey
        if stopped and run.value == 3:
            seen["reasonAfterStop"] = seen["state"].reason
            return True
        return False

    answered = appLoop.runUntil(finished)
    assert "Macro Stopped" in answered.titles
    assert seen["reasonAfterStop"] == "Stopped"


def test_the_tool_wait_is_shared_as_what_a_start_is_waiting_for(appLoop, monkeypatch):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, seen, started = appLoop.gui, {}, []

    def wait(**kwargs):
        seen["duringTheWait"] = remoteState().waitingTool
        return True  # the tool stopped in time

    gui.waitForToolsToStop.side_effect = wait

    def finished(run, macroStarted):
        if not started and run.value == 3:
            started.append(True)
            run.value = 1  # all that /start does
            return False
        seen["afterTheWait"] = remoteState().waitingTool
        return macroStarted

    appLoop.runUntil(finished)
    assert seen == {"duringTheWait": True, "afterTheWait": False}


def signInMacro(status, logQueue, updateGUI, run, skipTask, presence, discordMessageQueue, planterCommandQueue,
                skipServer, signInPending, playerListQueue, **kwargs):
    """The macro process during a rejoin that waits for the user to sign in to Roblox."""
    signInPending.value = 1
    fakeMacro(status, logQueue, updateGUI, run, skipTask, presence, discordMessageQueue, planterCommandQueue, skipServer,
              signInPending, playerListQueue)


def test_the_bot_is_told_while_a_tool_runs(appLoop, monkeypatch):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    running, seen = [True], []
    appLoop.gui.isAnyToolRunning.side_effect = lambda: running[0]

    def finished(run, macroStarted):
        frame_ = sys._getframe()
        while "remoteState" not in frame_.f_locals:
            frame_ = frame_.f_back
        shared = frame_.f_locals["remoteState"].toolRunning
        if not seen or seen[-1] != shared:
            seen.append(shared)
        if shared:
            running[0] = False
        return seen == [False, True, False]

    appLoop.runUntil(finished)


def test_a_pending_sign_in_is_shared_with_the_discord_bot(appLoop):
    """The sign-in wait is the macro process's; /status shows it while the macro runs."""
    seen = {}

    def finished(run, macroStarted):
        seen["signInPending"] = remoteState().signInPending
        return bool(seen["signInPending"])

    appLoop.runUntil(finished, signInMacro)
    assert seen["signInPending"] is True


def test_when_the_task_and_the_session_began_is_shared_with_the_discord_bot(appLoop, monkeypatch):
    """Rich Presence shows "paused" as the task, which does not start the task again."""
    from modules import app
    import modules.misc.settingsManager as settingsManager
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {"blender_enable": False, "blender_slots": 0, "discord_rich_presence": True})
    monkeypatch.setattr(app, "RichPresenceManager", lambda *_args, **_kwargs: SimpleNamespace(start=lambda: None, set_enabled=lambda _on: None))
    seen = []

    def finished(run, macroStarted):
        times = remoteState().startedAt, remoteState().taskStart[1]
        if seen or macroStarted and times[1] > times[0] > 0 and run.value == 2:
            seen.append(times)
            run.value = 6 if 10 < len(seen) < 20 else 2
        return len(seen) == 40

    appLoop.runUntil(finished)
    assert len(set(seen[5:])) == 1  # the task sets its name just after it starts


def test_a_standby_during_a_start_records_stopped(appLoop, monkeypatch):
    """/standby while the macro starts ends it on the stopped state like a refused start does."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, seen, started = appLoop.gui, {}, []

    def wait(service=None):
        if service is None:
            return True  # the standby's own wait
        standbyLocals()[0].put({"action": "enable"})  # /standby arrives while the tools stop
        return False  # a tool that never stops

    gui.waitForToolsToStop.side_effect = wait

    def finished(run, macroStarted):
        if not started and run.value == 3:
            started.append(True)
            run.value = 1  # all that /start does
            return False
        if gui.waitForToolsToStop.called and run.value == 3:
            seen["reason"] = remoteState().reason
            return True
        return False

    answered = appLoop.runUntil(finished)
    assert "Tool Still Running" not in answered.titles
    assert seen["reason"] == "Stopped"


@pytest.mark.parametrize("starting", [False, True])
def test_standby_closes_roblox_only_after_a_tool_has_finished_its_step(tools, appLoop, monkeypatch, starting):
    """Its remaining scrolls and clicks would go to the window behind Roblox. `starting`: a start is waiting for the tool too."""
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, closed, asked = tools.gui, [], []
    callTheRealGui(gui, appLoop.gui)
    monkeypatch.setattr(gui, "setRunState", lambda state: None)
    appManager = sys.modules["modules.misc.appManager"]
    appManager.closeApp.side_effect = lambda name: closed.append((time.monotonic(), gui.isAnyToolRunning()))
    startScanningAutoGiftedBasicBee(tools)

    def finished(run, macroStarted):
        if not asked and run.value == 3:
            asked.append(True)
            if starting:
                run.value = 1
            standbyLocals()[0].put({"action": "enable"})
            return False
        return bool(closed) and not gui.isAnyToolRunning()

    result = appLoop.runUntil(finished)
    assert "Macro Standby Enabled" in result.titles and result.run == 3
    assert [running for _, running in closed] == [False], "Roblox was closed under a working tool"
    assert tools.input.after(closed[0][0]) == []
