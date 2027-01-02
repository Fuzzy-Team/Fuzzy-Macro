"""The app loop next to a real macro process that stops itself, with the screen, input and Roblox faked."""
import importlib
import io
import json
import subprocess
import os
import sys
import threading
import time
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

PLAN = "FUZZY_TEST_PLAN"
SPEED = 20  # the app checks for a pop-up every 5 seconds


def fakeMacro(status, logQueue, updateGUI, run, *args):
    """Runs in the macro process. Each process takes the next step of the plan."""
    plan = Path(os.environ[PLAN])
    steps = json.loads(plan.read_text())
    started = plan.with_name("started")  # the status each macro process began with
    started.write_text(json.dumps([*(json.loads(started.read_text()) if started.exists() else []), status.value]))
    plan.write_text(json.dumps(steps[1:]))
    if not steps or steps[0] == "play":
        status.value = "playing"
    elif steps[0].startswith("rejoining"):
        status.value = "rejoining"
        if steps[0] == "rejoining crash":
            os._exit(1)
    elif steps[0] == "disconnect":
        status.value = "popup"
    elif steps[0] == "roblox closed":
        from modules.screen import virtual_display
        sys.exit(virtual_display.ROBLOX_CLOSED_EXIT)
    elif steps[0] == "play, then roblox closed":
        status.value = "playing"
        time.sleep(5)  # over a minute for the sped-up app
        from modules.screen import virtual_display
        sys.exit(virtual_display.ROBLOX_CLOSED_EXIT)
    elif steps[0] == "still saving":
        from modules.macro import rejoin
        rejoin.mouse = rejoin.keyboard = MagicMock()  # no real input
        rejoin.time = SimpleNamespace(sleep=lambda seconds: time.sleep(seconds / 60))
        macro = rejoin.RejoinMixin()
        macro.logger, macro.run, macro.skipServer = MagicMock(), run, None
        status.value = "rejoining"  # as _rejoin sets it
        kick = plan.with_name("kick")
        kick.touch()
        macro._applyJoinError({"code": "267", "reason": "still saving", "action": "saving"}, False, "", set())
        kick.unlink()
        plan.write_text(json.dumps(["waited", *steps[1:]]))
        status.value = "playing"
    else:
        from modules.logging import log as logModule
        from modules.macro import rejoin

        def slowSend(**data):
            time.sleep(0.3)
            status.value = "popup"
            time.sleep(1.5)
            if steps[0] == "crash while stopping":
                os._exit(1)

        logModule.logWebhook.webhook = slowSend
        rejoin.mouse = rejoin.keyboard = MagicMock()  # no real input
        macro = rejoin.RejoinMixin()
        url = "https://discord.com/api/webhooks/1/token"
        macro.logger, macro.run = logModule.log(Queue(), True, url, False, robloxWindow=MagicMock()), run
        if steps[0] == "join error seen by the app first":
            status.value = "popup"
            time.sleep(0.3)
        macro._applyJoinError({"code": "267", "reason": "a kick", "action": "abort"}, False, "", set())
        return
    while run.value:
        time.sleep(0.01)


class Done(BaseException):
    pass


@pytest.fixture
def runPlan(monkeypatch, tmp_path, trackAppProcesses):
    pytest.importorskip("eel")
    pytest.importorskip("pyautogui")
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

    def closeRoblox(name):
        gui.remoteStatus.value = "closed"  # its pop-up goes with it
        (tmp_path / "kick").unlink(missing_ok=True)

    appManager.closeApp.side_effect = closeRoblox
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
    monkeypatch.setattr(app.terminal_log, "start", MagicMock(side_effect=FileExistsError))  # the app opens without a log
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
        "blender_enable": False, "blender_slots": 0, "discord_rich_presence": True})
    # release_inputs is bound to the real mouse module, so it would post real releases.
    for name in ("release_inputs", "atexit", "signal", "subprocess", "mouse", "messageBox", "host_sync", "watch_for_hotkeys",
                 "DisplayColorProfile", "installFastCapture", "RichPresenceManager", "adjustImage"):
        monkeypatch.setattr(app, name, MagicMock())
    monkeypatch.setattr(app, "missingPermissions", lambda: [])
    monkeypatch.setattr(app, "robloxRunsAsAdmin", lambda: False)
    monkeypatch.setattr(app, "gather_entries", lambda *a: [])
    monkeypatch.setattr(app, "getWindowSize", lambda name: (0, 0, 800, 600))
    monkeypatch.setattr(app, "isRobloxPlayerRunningMac", lambda: True)
    monkeypatch.setattr(app, "time", SimpleNamespace(
        time=lambda: time.time() * SPEED, monotonic=time.monotonic, sleep=lambda seconds: None))

    def popup(*args, **kwargs):
        if gui.remoteStatus.value != "popup" and not (tmp_path / "kick").exists():
            return False
        time.sleep(0.6)  # long enough for the macro to decide to stop in the meantime
        return True

    monkeypatch.setattr(app, "locateImageOnScreen", popup)
    monkeypatch.setenv("FUZZY_AUTOSTART", "1")
    plan = tmp_path / "plan.json"
    monkeypatch.setenv(PLAN, str(plan))
    trackAppProcesses(app, gui)

    def runUntil(steps, finished):
        """Run the app until finished(run, steps left) is true."""
        plan.write_text(json.dumps(steps))
        deadline = time.monotonic() + 60

        def tick(seconds):
            time.sleep(0.02)
            left = plan.read_text()  # empty for a moment while a macro process rewrites it
            if left and finished(gui.run, json.loads(left)):
                raise Done
            assert time.monotonic() < deadline, "the app never got there"

        monkeypatch.setattr(app, "eel", SimpleNamespace(sleep=tick, loadTasks=lambda: None))
        try:
            with pytest.raises(Done):
                app.runApp(fakeMacro)
        finally:
            gui.run.value = 0  # ends a macro process that is still playing
        titles = [title or text for title, text in (call[0][:2] for call in logger.webhook.call_args_list)]
        return titles, appManager.closeApp.call_count

    runUntil.sent = logger.webhook.call_args_list  # every webhook call, with its color and route
    return runUntil


@pytest.mark.parametrize("step", ["join error", "join error seen by the app first"])
def test_a_popup_does_not_restart_a_macro_that_is_stopping_itself(runPlan, step):
    titles, closed = runPlan([step, "play"], lambda run, left: run.value == 3 or not left)
    assert titles == ["Macro Started", "Macro Stopped"]
    assert closed == 0


@pytest.mark.parametrize("pause", [None, "between ticks", "inside a tick"])
def test_a_kick_the_rejoin_is_waiting_out_does_not_restart_the_macro(runPlan, monkeypatch, tmp_path, pause):
    import modules.screen.virtual_display as virtual_display
    gui, ticks = sys.modules["gui"], []

    def displayActive():
        # The app asks this between updating the status and looking for a pop-up.
        if pause == "inside a tick" and len(ticks) >= 20 and gui.run.value == 6 and gui.remoteStatus.value == "paused":
            gui.run.value = 2
        return False

    monkeypatch.setattr(virtual_display, "active", displayActive)

    def finished(run, left):
        if pause and (tmp_path / "kick").exists():
            ticks.append(run.value)
            if len(ticks) == 5:
                run.value = 6
            elif len(ticks) == 15 and pause == "between ticks":
                run.value = 2
        return left == ["waited", "play"] or not left

    titles, closed = runPlan(["still saving", "play"], finished)
    assert titles == ["Macro Started"] + ["Macro Paused", "Macro Resumed"] * bool(pause)
    assert closed == 0


@pytest.mark.parametrize("ending", ["stop", "crash", "crashes in a row", "/rejoin"])
def test_a_new_macro_process_does_not_start_as_rejoining(runPlan, monkeypatch, tmp_path, ending):
    import modules.misc.settingsManager as settingsManager
    from modules import app
    # Discord presence would set its own idle status.
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {
        "blender_enable": False, "blender_slots": 0, "discord_rich_presence": False})
    sys.modules["modules.misc.appManager"].closeApp.side_effect = None  # it only sets a status in these tests
    gui = sys.modules["gui"]
    steps = ["rejoining", "play"]
    if ending == "crash":
        steps = ["rejoining crash", "play"]
    elif ending == "crashes in a row":
        monkeypatch.setattr(app, "CRASH_RESTART_DELAYS", (1,))
        steps = ["rejoining crash", "rejoining crash", "play"]
    asked = []

    def finished(run, left):
        if run.value == 3 and left == ["play"]:
            if ending == "stop":
                assert gui.remoteStatus.value == "", "Discord's /status still shows the stopped task"
            run.value = 1  # the user presses Start
        elif not asked and gui.remoteStatus.value == "rejoining" and ending in ("stop", "/rejoin"):
            asked.append(True)
            run.value = 0 if ending == "stop" else 4
        return not left

    runPlan(steps, finished)
    started = json.loads((tmp_path / "started").read_text())
    assert len(started) == len(steps) and "rejoining" not in started


def test_a_popup_seen_before_a_crash_does_not_restart_the_replacement(runPlan):
    titles, closed = runPlan(["crash while stopping", "play"], lambda run, left: not left)
    assert titles == ["Macro Started", "Macro Crashed"]
    assert closed == 0


def startAgain(run, left):
    """Press Start once the first macro has stopped itself. Finished when every step has run."""
    if run.value == 3 and len(left) == 2:
        # The old pop-up is gone, or the app could act on it before a slow new process shows its own
        sys.modules["gui"].remoteStatus.value = "closed"
        run.value = 1
    return not left


def test_starting_again_after_a_self_stop_still_rejoins_on_a_disconnect(runPlan):
    titles, closed = runPlan(["join error", "disconnect", "play"], startAgain)
    assert titles == ["Macro Started", "Macro Stopped", "Macro Started", "Disconnected"]
    assert closed == 1


def test_start_ends_the_popup_pause_from_the_last_run(runPlan, monkeypatch):
    from modules import app
    monkeypatch.setitem(globals(), "SPEED", 4)

    def startAgainInRealTime(run, left):
        # Without the speed-up, the 2 minute pause outlasts runUntil's 60 second limit
        if run.value == 3 and len(left) == 2:
            now, started = app.time.time(), time.monotonic()
            app.time.time = lambda: now + time.monotonic() - started
        return startAgain(run, left)

    titles, closed = runPlan(["join error seen by the app first", "disconnect", "play"], startAgainInRealTime)
    assert titles == ["Macro Started", "Macro Stopped", "Macro Started", "Disconnected"]
    assert closed == 1


def test_a_macro_that_lost_roblox_is_replaced_like_a_disconnect(runPlan):
    titles, closed = runPlan(["roblox closed", "play"], lambda run, left: not left)
    assert titles == ["Macro Started", "Disconnected"]
    assert closed == 0  # there is no Roblox to close


@pytest.mark.parametrize("title, settings, fields, text", [
    ("Field Drift Compensation", {"fields": ["rose"], "fields_enabled": [True], "sprinkler_type": "diamond"},
     {"rose": {"field_drift_compensation": True}}, "Field Drift Compensation enabled for rose field"),
    ("Blender", {"blender_enable": True, "blender_slots": 2, "blender_item_1": "none", "blender_repeat_1": False,
                 "blender_repeat_inf_1": False, "blender_item_2": "none", "blender_repeat_2": False, "blender_repeat_inf_2": False},
     {}, "no more items left to craft"),
], ids=["field drift", "blender"])
def test_a_start_warning_is_sent_to_discord_instead_of_waiting_at_the_mac(runPlan, monkeypatch, title, settings, fields, text):
    """A native dialog waits for a click, so a /start from Discord could not finish while it was up."""
    import gevent
    import modules.gather_session as gather_session
    import modules.misc.settingsManager as settingsManager
    from modules import app

    monkeypatch.setattr(settingsManager, "loadFields", lambda: fields)
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: dict(
        {"blender_enable": False, "blender_slots": 0, "discord_rich_presence": False}, **settings))
    monkeypatch.setattr(app, "gather_entries", gather_session.gather_entries)

    def finished(run, left):
        gevent.sleep(0.01)  # a dialog's worker finishes through gevent, as in the real window loop
        return not left

    titles, closed = runPlan(["play"], finished)

    assert "Macro Started" in titles
    shown = [call.args[0] if call.args else call.kwargs.get("title") for call in app.messageBox.msgBox.call_args_list]
    assert title not in shown, "Start waited for a click"
    sent = [call for call in runPlan.sent if call.args[0] == title]
    assert len(sent) == 1, "the warning was not sent once"
    assert text in sent[0].args[1] and sent[0].args[2] == "orange"
    assert sent[0].kwargs == {"route_category": "system"}
    assert closed == 0


def test_a_stop_during_the_start_warnings_still_cancels_the_start(runPlan, monkeypatch, tmp_path):
    from modules import app

    real = app.warnAboutSettings
    warned = []

    def warn(logger, *args, **kwargs):
        real(logger, *args, **kwargs)
        warned.append(True)
        sys.modules["gui"].run.value = 0  # /stop arrives once the warnings have been sent

    monkeypatch.setattr(app, "warnAboutSettings", warn)
    titles, closed = runPlan(["play"], lambda run, left: warned and run.value == 3)

    assert "Macro Started" not in titles
    assert not (tmp_path / "started").exists()


def missingPermission(monkeypatch, app):
    monkeypatch.setattr(app, "missingPermissions", lambda: ["Accessibility"])


def robloxAsAdmin(monkeypatch, app):
    monkeypatch.setattr(app, "robloxRunsAsAdmin", lambda: True)


def failedVirtualDisplay(monkeypatch, app):
    import modules.misc.settingsManager as settingsManager
    import modules.screen.virtual_display as virtual_display
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {
        "blender_enable": False, "blender_slots": 0, "discord_rich_presence": False, "use_1080p_virtual_display": True})
    monkeypatch.setattr(app.sys, "platform", "darwin")  # only macOS has the virtual display
    virtual_display.DisplaySession.return_value.start.side_effect = virtual_display.DisplayError("Fuzzy Display stopped responding. Restart the macro.")


@pytest.mark.parametrize("title, refuse, text", [
    ("Missing Permission", missingPermission, "Terminal does not have the Accessibility permission"),
    ("Roblox Runs As Administrator", robloxAsAdmin, "Roblox is running as administrator"),
    ("Virtual Display Error", failedVirtualDisplay, "Fuzzy Display stopped responding"),
], ids=["missing permission", "roblox as administrator", "virtual display"])
def test_a_refused_start_is_sent_to_discord_instead_of_waiting_at_the_mac(runPlan, monkeypatch, tmp_path, title, refuse, text):
    """A native dialog waits for a click, so a /start from Discord could not finish and /stop was not
    acted on while it was up. The start is still refused."""
    import gevent
    from modules import app

    refuse(monkeypatch, app)
    released, shown = threading.Event(), []

    def dialog(shownTitle, shownText):
        shown.append(shownTitle)
        if shownTitle == title:
            released.wait(600)  # stays up: a loop that waits for it never publishes the stopped state

    app.messageBox.msgBox = dialog

    def finished(run, left):
        gevent.sleep(0.01)  # a dialog's worker finishes through gevent, as in the real window loop
        sent = [call for call in runPlan.sent if call.args[0] == title]
        if sent:
            assert run.value == 3, "the app loop was still waiting at the dialog"
        return bool(sent)

    try:
        titles, closed = runPlan(["play"], finished)
    finally:
        released.set()

    assert title not in shown, "Start waited for a click"
    sent = [call for call in runPlan.sent if call.args[0] == title]
    assert len(sent) == 1, "the refusal was not sent once"
    assert text in sent[0].args[1] and sent[0].args[2] == "red"
    assert sent[0].kwargs == {"route_category": "system"}
    assert titles == [title], "the macro started or something else was sent"
    assert not sys.modules["modules.reports.hourly"].HourlyReport.return_value.resetAllStats.called, "the start went on after the refusal"
    assert not (tmp_path / "started").exists()
    assert closed == 0


def discordCommand(monkeypatch, run, name):
    """The real /start or /stop command, on a bot that never connects and shares the app loop's run state,
    standby queue and recorded stop reason. Called from inside the app loop. /start only ends once the app
    loop has answered, so the command runs in a thread. Returns the interaction that records what was sent."""
    import asyncio
    from unittest.mock import AsyncMock

    from modules.discord_bot import discordBot as botModule

    frame_ = sys._getframe()
    while frame_ is not None and "standbyCommandQueue" not in frame_.f_locals:
        frame_ = frame_.f_back
    assert frame_ is not None, "the app loop's standby queue was not found"
    bots = []
    monkeypatch.setattr(botModule, "_patch_discord_response_footers", lambda response_class: None)
    monkeypatch.setattr(botModule.commands.Bot, "run", lambda bot, token: bots.append(bot))
    botModule.clear_settings_cache()
    botModule.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None,
                         standby_command_queue=frame_.f_locals["standbyCommandQueue"], remote_state=frame_.f_locals["remoteState"])
    interaction = SimpleNamespace(user=SimpleNamespace(id=1), response=SimpleNamespace(send_message=AsyncMock()),
                                  edit_original_response=AsyncMock(), followup=SimpleNamespace(send=AsyncMock()))
    interaction.thread = threading.Thread(target=asyncio.run, args=(bots[0].tree.get_command(name).callback(interaction),), daemon=True)
    interaction.thread.start()
    return interaction


def replies(interaction):
    """A command's first reply and the message it ended on (an edit, or a follow-up in prefix mode)."""
    first = interaction.response.send_message.call_args[0][0]
    edit, followup = interaction.edit_original_response.call_args, interaction.followup.send.call_args
    last = edit.kwargs["embed"].description if edit else followup.args[0] if followup else first
    return first, last


@pytest.mark.parametrize("title, refuse, text", [
    ("Missing Permission", missingPermission, "Terminal does not have the Accessibility permission"),
    ("Roblox Runs As Administrator", robloxAsAdmin, "Roblox is running as administrator"),
    ("Virtual Display Error", failedVirtualDisplay, "Fuzzy Display stopped responding"),
], ids=["missing permission", "roblox as administrator", "virtual display"])
def test_a_start_from_discord_that_is_refused_is_answered_and_the_macro_stays_stopped(runPlan, monkeypatch, tmp_path, title, refuse, text):
    import gevent
    monkeypatch.delenv("FUZZY_AUTOSTART")
    from modules import app

    refuse(monkeypatch, app)
    shown = []
    app.messageBox.msgBox = lambda title, text: shown.append(title)
    commands = {}

    def finished(run, left):
        gevent.sleep(0.01)  # a dialog's worker finishes through gevent, as in the real window loop
        if "start" not in commands and run.value == 3:
            commands["start"] = discordCommand(monkeypatch, run, "start")
            return False
        refused = run.value == 3 and [call for call in runPlan.sent if call.args[0] == title]
        if refused and "stop" not in commands and not commands["start"].thread.is_alive():
            commands["stop"] = discordCommand(monkeypatch, run, "stop")  # nothing holds the app loop up now
            return False
        return bool(refused) and "stop" in commands and not commands["stop"].thread.is_alive()

    titles, closed = runPlan(["play"], finished)

    assert replies(commands["start"])[0] == "Starting Macro"
    assert replies(commands["start"])[1].startswith(f"The macro did not start: {title}: {text}")
    assert replies(commands["stop"]) == ("Macro is already stopped", "Macro is already stopped")
    assert title not in shown, "Start waited for a click"
    assert titles == [title], "the macro started or something else was sent"
    assert not (tmp_path / "started").exists()
    assert closed == 0


@pytest.mark.parametrize("sent, dialogs", [(False, 1), (True, 0)], ids=["not sent to Discord", "sent to Discord"])
def test_a_start_without_cloudflared_does_not_wait_for_its_dialog(runPlan, monkeypatch, sent, dialogs):
    """/stream enable and /start from a phone froze the app, and /stop with it, until someone clicked OK."""
    import threading

    import gevent
    import modules.logging.log as logModule
    import modules.misc.settingsManager as settingsManager
    import modules.submacros.stream as stream
    from modules import app

    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {
        "blender_enable": False, "blender_slots": 0, "discord_rich_presence": False, "enable_stream": True})
    logModule.log().can_send.return_value = sent
    stream.cloudflaredStream.return_value.videoActive = False
    stream.cloudflaredStream.return_value.isCloudflaredInstalled = lambda: False
    shown, clicked, click = [], [], threading.Event()

    def msgBox(title, text):
        shown.append(title)
        if title == "Cloudflared not installed":  # the window's own start-up dialogs are also shown
            click.wait(5)
            clicked.append(title)
    app.messageBox.msgBox = msgBox

    def finished(run, left):
        gevent.sleep(0.01)  # a dialog's worker finishes through gevent, as in the real window loop
        return not left

    titles, closed = runPlan(["play"], finished)
    clickedInTime = list(clicked)
    click.set()

    assert shown.count("Cloudflared not installed") == dialogs and not clickedInTime
    assert "Cloudflared not installed" in titles and "Macro Started" in titles
    assert closed == 0


def test_tool_messages_use_the_chosen_time_format(monkeypatch):
    pytest.importorskip("eel")
    pytest.importorskip("pyautogui")
    import gui
    logger = MagicMock(webhookTimeFormat=24)
    monkeypatch.setattr(gui, "_tool_logger", logger)
    monkeypatch.setattr(gui.settingsManager, "loadAllSettings", lambda: {"webhook_time_format": 12})
    gui._refresh_tool_logger_settings()
    assert logger.webhookTimeFormat == 12


def onTheFuzzyDisplay(monkeypatch, failures, closed=False):
    """The app's display check raises each failure in turn, then finds the display healthy."""
    import modules.screen.virtual_display as virtual_display
    failures = list(failures)

    def state(**kwargs):
        assert kwargs == {"wait": False}, "the app's loop must never wait on the helper"
        if failures:
            raise failures.pop(0)
        return {"window_ready": True}

    monkeypatch.setattr(virtual_display, "active", lambda: True)
    monkeypatch.setattr(virtual_display, "screen_size", lambda: (1920, 1080))
    monkeypatch.setattr(virtual_display, "state", state)
    monkeypatch.setattr(virtual_display, "roblox_closed", lambda: closed)
    virtual_display.DisplaySession.return_value.process.poll.return_value = None
    return failures


def test_a_short_display_stall_does_not_stop_the_app(runPlan, monkeypatch):
    from modules.screen.virtual_display import DisplayStalled
    failures = onTheFuzzyDisplay(monkeypatch, [DisplayStalled("slow")] * 3)
    titles, closed = runPlan(["play"], lambda run, left: not failures and not left and run.value == 2)
    assert titles == ["Macro Started"]
    assert closed == 0


def test_a_display_error_from_a_closing_roblox_rejoins(runPlan, monkeypatch):
    from modules.screen.virtual_display import DisplayError
    armed = []

    def finished(run, left):
        # Fail the display check once the first macro is running.
        if len(left) == 1 and not armed:
            armed.append(onTheFuzzyDisplay(monkeypatch, [DisplayError("Cannot read Roblox window geometry.")], closed=True))
        return not left

    titles, closed = runPlan(["play", "play"], finished)
    assert titles == ["Macro Started", "Disconnected"]
    assert closed == 0  # there is no Roblox to close


def test_replacements_for_a_roblox_that_never_opens_are_limited(runPlan):
    titles, closed = runPlan(["roblox closed"] * 6 + ["play"], lambda run, left: run.value == 3 or not left)
    assert titles[:-1] == ["Macro Started"] + ["Disconnected"] * 5
    assert "closed 6 times in a row" in titles[-1]
    assert closed == 0  # there is no Roblox to close


def test_playing_for_a_while_clears_the_replacement_limit(runPlan):
    steps = ["roblox closed"] * 5 + ["play, then roblox closed", "play"]
    titles, closed = runPlan(steps, lambda run, left: run.value == 3 or not left)
    assert titles == ["Macro Started"] + ["Disconnected"] * 6
    assert closed == 0  # there is no Roblox to close


@pytest.mark.parametrize("persists", [True, False])
def test_a_display_error_stops_the_app_only_if_it_outlasts_the_closed_roblox_check(runPlan, monkeypatch, persists):
    """Roblox was not found closed, as when a rejoin has already opened a new one."""
    import modules.screen.virtual_display as virtual_display
    from modules.screen.virtual_display import DisplayError
    armed, ticks = [], []

    def finished(run, left):
        if left:
            return False
        if not armed:
            # A helper keeps some errors until its next command, so those are still there after the check.
            errors = [DisplayError("first")] + [DisplayError("still there")] * (1000 if persists else 0)
            armed.append(onTheFuzzyDisplay(monkeypatch, errors))
        ticks.append(None)
        return run.value == 3 if persists else len(ticks) == 30 and run.value == 2

    titles, _ = runPlan(["play"], finished)
    if persists:
        assert titles == ["Macro Started", "Virtual Display Error", "Macro Stopped"]
    else:
        assert titles == ["Macro Started"]


def test_stop_works_while_a_display_error_is_being_checked(runPlan, monkeypatch):
    import threading
    import modules.screen.virtual_display as virtual_display
    from modules.screen.virtual_display import DisplayError
    release, checking, armed = threading.Event(), threading.Event(), []

    def slowCheck():
        checking.set()
        release.wait(20)
        return False

    def finished(run, left):
        if len(left) == 1 and not armed:
            armed.append(onTheFuzzyDisplay(monkeypatch, [DisplayError("Cannot read Roblox window geometry.")]))
            monkeypatch.setattr(virtual_display, "roblox_closed", slowCheck)
        elif checking.is_set() and run.value == 2:
            run.value = 0  # Stop
        return run.value == 3

    started = time.monotonic()
    try:
        titles, _ = runPlan(["play", "play"], finished)
    finally:
        release.set()
    assert time.monotonic() - started < 15
    assert titles == ["Macro Started", "Macro Stopped"]


def test_a_start_from_discord_stops_a_running_tool(runPlan, monkeypatch, tmp_path):
    monkeypatch.delenv("FUZZY_AUTOSTART")
    gui, asked = sys.modules["gui"], []
    gui.stopAllTools.side_effect = lambda: asked.append((gui.run.value, (tmp_path / "started").exists()))

    def finished(run, left):
        if run.value == 3 and not asked:
            run.value = 1  # all that /start does
        return not left

    runPlan(["play"], finished)
    assert asked == [(1, False)]  # before the macro process begins


def test_resume_waits_for_a_stalled_helper_without_blocking_the_app(runPlan, monkeypatch):
    import modules.screen.virtual_display as virtual_display
    from modules.screen.virtual_display import DisplayStalled
    calls, seen = [], {"ticks": 0, "armed": False}

    def finished(run, left):
        if left:
            return False
        if not seen["armed"]:
            seen["armed"] = True
            stalls = onTheFuzzyDisplay(monkeypatch, [])
            seen["stalls"] = stalls
            monkeypatch.setattr(virtual_display, "command", lambda action, **k: calls.append((action, {n: v for n, v in k.items() if n != "cancelled"})))
            monkeypatch.setattr(virtual_display, "prepare_window", lambda cancelled=None: calls.append(("prepare", {})))
            run.value = 6
            return False
        seen["ticks"] += 1
        if seen["ticks"] == 5:
            assert calls == [("hide", {"wait": False})]
            seen["stalls"].extend([DisplayStalled("slow")] * 10)
            run.value = 2
        elif seen["ticks"] == 8:
            assert calls == [("hide", {"wait": False})], "resume must not send commands to a stalled helper"
        return ("show", {}) in calls

    runPlan(["play"], finished)
    assert calls == [("hide", {"wait": False}), ("prepare", {}), ("show", {})]


def test_stop_during_a_resume_wait_stops_without_a_display_error(runPlan, monkeypatch):
    import gevent
    import modules.screen.virtual_display as virtual_display
    seen = {"ticks": 0, "armed": False, "stopped": False}

    def finished(run, left):
        if left:
            return False
        if not seen["armed"]:
            seen["armed"] = True
            onTheFuzzyDisplay(monkeypatch, [])

            def prepare(cancelled):
                assert not cancelled()
                gevent.spawn(setattr, run, "value", 3)  # the window's Stop button, while the helper is stalled
                assert cancelled()
                seen["stopped"] = True
                raise virtual_display.DisplayWaitStopped("Stopped while waiting for Fuzzy Display.")

            monkeypatch.setattr(virtual_display, "command", lambda action, **kwargs: None)
            monkeypatch.setattr(virtual_display, "prepare_window", prepare)
            run.value = 6
            return False
        seen["ticks"] += 1
        if seen["ticks"] == 5:
            run.value = 2
        return seen["stopped"] and run.value == 3

    titles, _ = runPlan(["play"], finished)
    assert "Virtual Display Error" not in titles and "Macro Resumed" not in titles


def test_pausing_again_during_a_resume_wait_still_hides_the_preview(runPlan, monkeypatch, tmp_path):
    """The real hide and placement wait, on a helper whose status is 2 s old. Another command holds the lock at
    the first Pause, so its hide is still unsent when the resume starts."""
    import fcntl
    import json
    import threading
    import time
    import modules.screen.virtual_display as virtual_display
    sent = tmp_path / "command.json"
    seen = {"ticks": 0}

    with open(tmp_path / "command.lock", "a") as lock:
        def finished(run, left):
            if left:
                return False
            if not seen["ticks"]:
                onTheFuzzyDisplay(monkeypatch, [])
                monkeypatch.setenv(virtual_display.ENV, str(tmp_path))
                status = {"protocol": 1, "updated": time.time() - 2, "window_ready": True, "error": ""}
                (tmp_path / "status.json").write_text(json.dumps(status))
                fcntl.flock(lock, fcntl.LOCK_EX)
                run.value = 6
            seen["ticks"] += 1
            if seen["ticks"] == 5:
                assert not sent.exists()
                run.value = 2
                threading.Timer(0.5, setattr, (run, "value", 6)).start()
            elif seen["ticks"] > 5 and run.value == 6:
                fcntl.flock(lock, fcntl.LOCK_UN)
            return sent.exists()

        titles, _ = runPlan(["play"], finished)
    assert json.loads(sent.read_text())["action"] == "hide"
    assert "Virtual Display Error" not in titles and "Macro Resumed" not in titles


def test_a_roblox_reopened_after_it_was_seen_closed_is_left_open(runPlan):
    """The user pauses as the macro exits for a closed Roblox, opens Roblox again and resumes."""
    ticks = []

    def finished(run, left):
        if left == ["play"]:
            ticks.append(run.value)
            if len(ticks) == 1:
                run.value = 6
            elif len(ticks) == 30:
                run.value = 2
        return not left

    titles, closed = runPlan(["roblox closed", "play"], finished)
    assert titles == ["Macro Started", "Macro Paused", "Macro Resumed", "Disconnected"]
    assert closed == 0


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS checks for the Roblox process")
def test_a_roblox_that_exited_is_not_closed_again_after_it_is_reopened(runPlan, monkeypatch):
    """The app itself notices the process is gone, as the user pauses and then opens Roblox again."""
    from modules import app
    running, checks, ticks = [True], [], []

    def isRunning():
        checks.append(running[0])
        return running[0]

    monkeypatch.setattr(app, "isRobloxPlayerRunningMac", isRunning)
    onTheFuzzyDisplay(monkeypatch, [])
    import modules.screen.virtual_display as virtual_display
    monkeypatch.setattr(virtual_display, "prepare_window", lambda cancelled=None: None)
    monkeypatch.setattr(virtual_display, "command", lambda action, **kwargs: None)

    def finished(run, left):
        if len(left) != 1:
            return not left
        if running[0] and True in checks and not ticks:
            running[0] = False
        elif checks.count(False) >= 2:
            ticks.append(run.value)
            if len(ticks) == 1:
                run.value, running[0] = 6, True
            elif len(ticks) == 30:
                run.value = 2
        return False

    titles, closed = runPlan(["play", "play"], finished)
    assert titles == ["Macro Started", "Macro Paused", "Macro Resumed", "Disconnected"]
    assert closed == 0


@pytest.fixture
def realAppManager():
    """Taken before runPlan puts a fake in its place."""
    return importlib.import_module("modules.misc.appManager")


@pytest.mark.skipif(sys.platform != "darwin", reason="Roblox's background copy is a macOS process")
def test_resume_does_not_open_the_background_copy_of_a_quit_roblox(realAppManager, runPlan, monkeypatch):
    """Opening it brings up Roblox's home page, which looks like a game and stops the rejoin."""
    import Quartz
    from modules import app
    player = "/Applications/Roblox.app/Contents/MacOS/RobloxPlayer"
    args, opened, ticks = [player], [], []

    def ps(command, **kwargs):
        stdout = "    7 {}\n".format(player) if command[-1] == "pid=,comm=" else args[0]
        return SimpleNamespace(stdout=stdout, returncode=0)

    monkeypatch.setattr(realAppManager, "subprocess",
                        SimpleNamespace(run=ps, SubprocessError=subprocess.SubprocessError))
    monkeypatch.setattr(realAppManager, "os", SimpleNamespace(popen=lambda command: io.StringIO(player)))
    monkeypatch.setattr(realAppManager, "NSWorkspace", MagicMock())
    for name in ("runAppleScript", "openWith"):
        monkeypatch.setattr(realAppManager, name, lambda *a: opened.append(a))
    monkeypatch.setattr(Quartz, "CGWindowListCopyWindowInfo", lambda *a: [])
    sys.modules["modules.misc.appManager"].openApp.side_effect = realAppManager.openAppMac
    monkeypatch.setattr(app, "isRobloxPlayerRunningMac", realAppManager.isRobloxPlayerRunningMac)
    onTheFuzzyDisplay(monkeypatch, [])
    import modules.screen.virtual_display as virtual_display
    monkeypatch.setattr(virtual_display, "prepare_window", lambda cancelled=None: None)
    monkeypatch.setattr(virtual_display, "command", lambda action, **kwargs: None)

    def finished(run, left):
        if len(left) != 1:
            return not left
        ticks.append(run.value)
        if len(ticks) == 3:  # the game has been seen open
            run.value, args[0] = 6, player + " -launchToTray"
        elif len(ticks) == 30:
            run.value = 2
        return False

    titles, closed = runPlan(["play", "play"], finished)
    assert titles == ["Macro Started", "Macro Paused", "Macro Resumed", "Disconnected"]
    assert opened == [] and closed == 0


def test_pausing_again_during_a_stall_still_hides_the_preview(runPlan, monkeypatch):
    import modules.screen.virtual_display as virtual_display
    from modules.screen.virtual_display import DisplayStalled
    calls, seen = [], {"ticks": 0, "busy": True, "stalls": None}

    def command(action, **kwargs):
        if seen["busy"]:
            return False
        calls.append(action)

    def finished(run, left):
        if left:
            return False
        if not seen["ticks"]:
            seen["stalls"] = onTheFuzzyDisplay(monkeypatch, [])
            monkeypatch.setattr(virtual_display, "command", command)
            run.value = 6
        seen["ticks"] += 1
        if seen["ticks"] == 4:
            seen["stalls"].extend([DisplayStalled("slow")] * 100)
            run.value = 2  # held by the stall
        elif seen["ticks"] == 8:
            run.value, seen["busy"] = 6, False
        return seen["ticks"] == 12

    runPlan(["play"], finished)
    assert calls == ["hide"]


@pytest.mark.parametrize("resume", [False, True])
def test_a_pause_hides_the_preview_once_the_other_command_ends(runPlan, monkeypatch, resume):
    import modules.screen.virtual_display as virtual_display
    calls, seen = [], {"ticks": 0, "busy": True}

    def command(action, **kwargs):
        sent = not (action == "hide" and seen["busy"])
        calls.append((action, sent))
        return sent and None

    def finished(run, left):
        if left:
            return False
        if not seen["ticks"]:
            onTheFuzzyDisplay(monkeypatch, [])
            monkeypatch.setattr(virtual_display, "command", command)
            monkeypatch.setattr(virtual_display, "prepare_window", lambda cancelled=None: None)
            run.value = 6
        seen["ticks"] += 1
        if seen["ticks"] == 5:
            assert calls and not any(sent for _, sent in calls)
            if resume:
                run.value = 2
            else:
                seen["busy"] = False
        elif seen["ticks"] == 8 and resume:
            seen["busy"] = False  # too late for the pause's hide
        return seen["ticks"] == 12

    runPlan(["play"], finished)
    sent = [action for action, was in calls if was]
    assert sent == (["show"] if resume else ["hide"])


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS checks for the Roblox process")
@pytest.mark.parametrize("virtualDisplay", [False, True])
def test_only_the_virtual_display_limits_restarts_for_a_roblox_that_exits(runPlan, monkeypatch, virtualDisplay):
    from modules import app
    plan = Path(os.environ[PLAN])
    seen = {}

    def isRunning():
        """Each macro process gets a Roblox window, which then exits."""
        left = plan.read_text()
        if left in ("", json.dumps(["play"] * 7 + ["spare"])):
            return False  # the first macro process hasn't started yet
        seen[left] = seen.get(left, 0) + 1
        return seen[left] == 1

    monkeypatch.setattr(app, "isRobloxPlayerRunningMac", isRunning)
    if virtualDisplay:
        onTheFuzzyDisplay(monkeypatch, [])

    titles, closed = runPlan(["play"] * 7 + ["spare"], lambda run, left: run.value == 3 or left == [])
    if virtualDisplay:
        assert titles[:-1] == ["Macro Started"] + ["Disconnected"] * 5
        assert "closed 6 times in a row" in titles[-1]
        assert closed == 0
    else:
        assert titles == ["Macro Started"] + ["Disconnected"] * 7
        assert closed == 7


def test_a_roblox_that_closes_during_a_rejoin_is_left_to_the_rejoin(runPlan, monkeypatch):
    """An outage: the join attempts keep failing, and Roblox quits in one of them."""
    import modules.screen.virtual_display as virtual_display
    from modules.screen.virtual_display import DisplayError
    failures, ticks = [], []

    def finished(run, left):
        if left:
            return False
        if not ticks:
            failures.append(onTheFuzzyDisplay(monkeypatch, [DisplayError("Cannot read Roblox window geometry.")], closed=True))
        ticks.append(None)
        return len(ticks) == 30

    titles, closed = runPlan(["rejoining"], finished)
    assert failures == [[]]
    assert titles == ["Macro Started"] and closed == 0


# ------------------------------- Start again / Dismiss under a stop alert -------------------------------

def stopAlerts(runPlan):
    """The Discord messages that asked the bot for Start again / Dismiss buttons."""
    return [title or text for (title, text), kwargs in ((call[0][:2], call[1]) for call in runPlan.sent)
            if kwargs.get("extra") == {"_stopAlert": True}]


def test_only_the_alert_that_stopped_the_macro_for_good_gets_start_again_buttons(runPlan):
    """The reconnects are followed by a replacement, so only the last alert leaves the macro stopped."""
    titles, closed = runPlan(["roblox closed"] * 6 + ["play"], lambda run, left: run.value == 3)  # the alert is sent first
    assert titles[:-1] == ["Macro Started"] + ["Disconnected"] * 5
    assert stopAlerts(runPlan) == titles[-1:]
    assert "closed 6 times in a row" in stopAlerts(runPlan)[0]


def test_the_rapid_crash_alert_gets_start_again_buttons_but_the_crash_alerts_do_not(runPlan):
    titles, closed = runPlan(["rejoining crash"] * 6 + ["play"], lambda run, left: run.value == 3 or not left)
    assert titles == ["Macro Started"] + ["Macro Crashed"] * 6 + [stopAlerts(runPlan)[0]]
    assert "rapid crashes" in titles[7]


def test_a_stop_by_the_user_gets_no_buttons(runPlan):
    """Whoever pressed Stop knows the macro is stopped, so the alert that says so needs no Start again."""
    stopped = []

    def finished(run, left):
        if run.value == 2 and not stopped:
            stopped.append(run.value)
            run.value = 0  # Stop
        return bool(stopped) and run.value == 3

    titles, _ = runPlan(["play"], finished)
    assert titles == ["Macro Started", "Macro Stopped"] and stopAlerts(runPlan) == []


def test_the_auto_stop_alert_gets_start_again_buttons(runPlan, monkeypatch):
    """Auto Stop ends the run by itself, so its alert offers Start again. The Stop that follows is only the app
    carrying it out, so that alert has no buttons."""
    from modules.misc import settingsManager

    load = settingsManager.loadAllSettings
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {**load(), "auto_stop_after": 0.01})  # 36 s at app speed
    titles, _ = runPlan(["play"], lambda run, left: run.value == 3)
    assert titles == ["Macro Started", "Macro Auto Stopped", "Macro Stopped"]
    assert stopAlerts(runPlan) == ["Macro Auto Stopped"]


def test_linux_starts_its_processes_fresh(runPlan, monkeypatch):
    """A forked macro shares the app's connection to the X server, which ends it with "X connection to :0 broken"."""
    from modules import app
    methods = []

    def setMethod(method):
        methods.append(method)
        raise Done

    monkeypatch.setattr(app, "sys", SimpleNamespace(platform="linux", version_info=(3, 12)))
    monkeypatch.setattr(app.multiprocessing, "set_start_method", setMethod)
    runPlan([], lambda run, left: False)
    assert methods == ["spawn"]
