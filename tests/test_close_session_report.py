"""Closing the app during a session, paused or not, still sends the session report."""
import ast
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.logging import webhook
from modules.reports import session_end

APP = Path(__file__).resolve().parents[1] / "src" / "modules" / "app.py"


def compileFunctions(*names):
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    found = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name in names}
    return compile(ast.Module(body=[found[name] for name in names], type_ignores=[]), str(APP), "exec")


@pytest.fixture
def app():
    events = []

    def note(name):
        return lambda *args, **kwargs: events.append(name)

    scope = dict(
        signal=SimpleNamespace(SIGTERM=signal.SIGTERM, SIG_IGN=signal.SIG_IGN, signal=lambda *args: None),
        time=time, Thread=threading.Thread, current_thread=threading.current_thread,
        main_thread=threading.main_thread, _removeWindowsCloseHandler=lambda: None,
        release_inputs=lambda: None, macroProc=object(), nightHopRun=False,
        standbyState=SimpleNamespace(active=False), run=SimpleNamespace(value=6),
        diagnostics=SimpleNamespace(stop=note("diagnostics")), stopStandbyKeepAwake=lambda: None,
        stopApp=note("macro stopped"), displaySession=SimpleNamespace(close=lambda: None),
        gui=SimpleNamespace(closeWindow=note("window closed")),
        settingsManager=SimpleNamespace(saveSettingFile=lambda *args: None, getUserDataPath=lambda name: name),
        logModule=SimpleNamespace(finishMessages=lambda timeout: events.append("webhooks sent") or True),
        discordMessageQueue=queue.Queue(), richPresenceManager=None, terminal=SimpleNamespace(warn=note("warning")),
        sessionWatch=SimpleNamespace(active=True, reportQueued=False, end=note("helper dismissed")), setdat={}, queue=queue,
        logger=SimpleNamespace(discordMessageQueue=None),
        session_end=SimpleNamespace(sendSessionReport=note("report"), sendBotMessages=lambda *args: events.append("sent without the bot") or True),
        discordBotProc=SimpleNamespace(is_alive=lambda: "bot stopped" not in events, terminate=note("bot stopped"),
                                       join=lambda timeout=None: None),
    )
    exec(compileFunctions("finishDiscordMessages", "botCanSend", "onExit"), scope)
    return SimpleNamespace(scope=scope, events=events, close=lambda: scope["onExit"]())


@pytest.mark.parametrize("state", [2, 6])
def test_closing_during_a_session_sends_the_report_after_the_macro_stops(app, state):
    app.scope["run"].value = state
    app.close()
    assert app.events == ["diagnostics", "macro stopped", "window closed", "report", "webhooks sent",
                          "helper dismissed", "bot stopped"]


def test_no_report_without_a_session(app):
    app.scope["sessionWatch"].active = False
    app.close()
    assert "report" not in app.events
    assert "webhooks sent" in app.events  # the report of a Stop just before may still be on its way


def test_closing_before_the_settings_load_has_settings_to_read():
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    runApp = next(node for node in tree.body if getattr(node, "name", "") == "runApp")
    assigned = [node.lineno for node in runApp.body if isinstance(node, ast.Assign)
                and any(getattr(target, "id", "") == "setdat" for target in node.targets)]
    registered = next(node.lineno for node in runApp.body if ast.unparse(node) == "_exitHandlers.append(onExit)")
    assert assigned and assigned[0] < registered


def brokenQueue():
    raise EOFError


@pytest.mark.parametrize("gone", [
    {"discordBotProc": None}, {"discordMessageQueue": SimpleNamespace(qsize=brokenQueue, join=brokenQueue)}])
def test_the_report_is_sent_without_the_bot_when_the_bot_is_gone(app, gone):
    app.scope.update(gone)
    app.close()
    assert isinstance(app.scope["logger"].discordMessageQueue, queue.Queue)
    assert app.events.index("report") < app.events.index("sent without the bot") < app.events.index("helper dismissed")


def test_a_session_is_open_until_its_report_is_sent(monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(session_end.subprocess, "Popen", refuse)
    watch = session_end.SessionWatch()
    assert not watch.active
    with pytest.raises(OSError):
        watch.begin()
    assert watch.active and not watch.reportQueued  # closing the app normally still sends the report without the helper
    watch.end()
    assert not watch.active


def test_the_bot_stays_up_until_it_has_sent_its_messages(app):
    messages = app.scope["discordMessageQueue"]
    app.scope["session_end"].sendSessionReport = lambda *args, **options: messages.put("report")

    def bot():
        messages.get()
        time.sleep(0.2)
        app.events.append("bot sent")
        messages.task_done()

    threading.Thread(target=bot, daemon=True).start()
    app.close()
    assert app.events.index("bot sent") < app.events.index("bot stopped")


def test_a_bot_that_dies_with_the_report_leaves_it_to_the_helper(app):
    app.scope["session_end"].sendSessionReport = lambda *args, **options: app.events.append("bot stopped")
    app.close()
    assert "helper dismissed" not in app.events


def test_a_bot_that_never_sends_cannot_hold_up_closing(app):
    app.scope["discordMessageQueue"].put("stuck")
    started = time.monotonic()
    assert app.scope["finishDiscordMessages"](0.2) is False
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("change", [
    {"finishDiscordMessages": lambda: False},  # still queued when the time ran out
    {"discordBotProc": None, "session_end": SimpleNamespace(sendSessionReport=lambda *args, **options: None, sendBotMessages=lambda *args: False)},
])
def test_a_report_that_did_not_go_out_is_left_to_the_helper(app, change):
    app.scope.update(change)
    app.close()
    assert "helper dismissed" not in app.events


@pytest.mark.parametrize("botAlive", [True, False])
def test_closing_right_after_stop_leaves_a_report_the_bot_lost_to_the_helper(app, botAlive):
    app.scope["sessionWatch"].active, app.scope["sessionWatch"].reportQueued = False, True
    if not botAlive:
        app.scope["discordBotProc"].is_alive = lambda: False
    app.close()
    assert "report" not in app.events
    assert ("helper dismissed" in app.events) == botAlive


def test_standby_dismisses_the_helper():
    events = []
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    function = next(node for node in ast.walk(tree) if getattr(node, "name", "") == "processStandbyCommands")
    outer = ast.parse("def build():\n    richPresenceManager = None\n    nextRestartAt = 0\n    return processStandbyCommands")
    outer.body[0].body.insert(2, function)
    commands = queue.Queue()
    commands.put({"action": "enable"})
    quiet = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    scope = dict(
        standbyCommandQueue=commands, startStandbyKeepAwake=lambda: True, time=time, logger=quiet,
        standbyState=SimpleNamespace(active=False, deadline=0.0), run=SimpleNamespace(value=2), status=SimpleNamespace(value=""),
        gui=SimpleNamespace(stopAllTools=lambda: None, waitForToolsToStop=lambda: True, setRunState=lambda state: None),
        displaySession=SimpleNamespace(close=lambda: None), appManager=SimpleNamespace(closeApp=lambda name: None),
        stopApp=lambda: events.append("macro stopped"), noteStopped=lambda reason: None,
        sessionWatch=SimpleNamespace(end=lambda: events.append("helper dismissed")))
    exec(compile(outer, str(APP), "exec"), scope)
    scope["build"]()()
    assert events == ["helper dismissed", "macro stopped"]


@pytest.mark.parametrize("settings, expected", [({"webhook_time_format": 12}, 12), ({}, 24)])
def test_the_report_uses_the_chosen_time_format(settings, expected):
    logger = SimpleNamespace()
    session_end.applySettings(logger, settings)
    assert logger.webhookTimeFormat == expected


def stopReport():
    """The end of the main loop's Stop branch, from the report on."""
    for node in ast.walk(ast.parse(APP.read_text(encoding="utf-8"))):
        body = getattr(node, "body", None)
        if isinstance(body, list):
            for i, line in enumerate(body):
                if isinstance(line, ast.Assign) and getattr(line.targets[0], "id", "") == "botWasUp":
                    return compile(ast.Module(body=body[i:], type_ignores=[]), str(APP), "exec")


@pytest.mark.parametrize("bot, sent, dismissed", [
    ([True, True], True, True),
    ([False, False], True, True),  # no bot, so the webhook carried it
    ([True, True], False, False),
    ([True, False], True, False),  # the bot died with the report
])
def test_stop_keeps_the_helper_until_the_report_is_out(bot, sent, dismissed):
    events, states = [], list(bot)
    watch = SimpleNamespace(active=True, end=lambda: events.append("helper dismissed"))
    exec(stopReport(), dict(
        botCanSend=lambda: states.pop(0), time=time, logger=None, setdat={}, sessionWatch=watch,
        session_end=SimpleNamespace(sendSessionReport=lambda *args: events.append("report")),
        finishDiscordMessages=lambda timeout: sent))
    assert events == ["report"] + ["helper dismissed"] * dismissed
    assert not watch.active


def test_exit_cleanup_runs_once():
    ran = []
    scope = {"_exitHandlers": [lambda: ran.append(1)], "_shutdownLock": threading.RLock()}
    exec(compileFunctions("shutDown"), scope)
    scope["shutDown"]()
    scope["shutDown"]()
    assert ran == [1]


@pytest.fixture
def helperFolder(tmp_path):
    """The real helper, writing a file where it would make the report."""
    folder = tmp_path / "modules" / "reports"
    folder.mkdir(parents=True)
    source = Path(session_end.__file__).read_text(encoding="utf-8")
    sent = tmp_path / "sent"
    (folder / "session_end.py").write_text(
        source.replace("        _sendAfterAppClosed()", f"        open({str(sent)!r}, 'w').close()"), encoding="utf-8")
    return tmp_path


def startApp(folder, body):
    code = f"import sys, time\nfrom modules.reports import session_end\nwatch = session_end.SessionWatch()\n{body}"
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    return subprocess.Popen([sys.executable, "-c", code], cwd=folder, env=env, stdout=subprocess.PIPE, text=True)


def waitFor(path, seconds):
    deadline = time.monotonic() + seconds
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    return path.exists()


def test_a_killed_app_leaves_the_helper_to_send_the_report(helperFolder):
    app = startApp(helperFolder, "watch.begin()\nprint('ready', flush=True)\ntime.sleep(60)")
    assert app.stdout.readline().strip() == "ready"
    time.sleep(0.5)
    assert not (helperFolder / "sent").exists()
    app.kill()
    app.communicate()
    assert waitFor(helperFolder / "sent", 20)


def test_the_helper_sends_nothing_after_a_normal_end(helperFolder):
    app = startApp(helperFolder, "watch.begin()\nwatch.end()\nwatch.end()")
    app.communicate(timeout=30)
    assert app.returncode == 0
    assert not waitFor(helperFolder / "sent", 2)


@pytest.mark.parametrize("status, fallback", [(200, False), (403, True)])
def test_the_report_goes_to_the_bots_channel_without_the_bot(monkeypatch, tmp_path, status, fallback):
    image = tmp_path / "report.png"
    image.write_bytes(b"png")
    posts, fallbacks = [], []
    monkeypatch.setattr(webhook.requests, "post", lambda url, **options: posts.append((url, options))
                        or SimpleNamespace(status_code=status, ok=status == 200))
    monkeypatch.setattr(webhook, "webhook", lambda url, *args: fallbacks.append(url))
    webhook.sendAsBot("token", dict(channel_id="12", title="Session Complete", desc="Runtime: 5s", time="00:13:02", color="A020F0",
                                    imagePath=str(image), ping_user_id="7", time_format=24, fallback_webhook="hook",
                                    fields=[{"name": "Honey", "value": "5B"}]), time.monotonic() + 5)
    (url, options), = posts
    payload = json.loads(options["data"]["payload_json"])
    assert url.endswith("/channels/12/messages") and options["headers"] == {"Authorization": "Bot token"}
    assert payload["content"] == "<@7>" and payload["embeds"][0]["color"] == 0xA020F0
    assert payload["embeds"][0]["image"]["url"] == "attachment://screenshot.png"
    assert options["files"]["files[0]"] == ("screenshot.png", b"png")
    assert bool(fallbacks) == fallback


@pytest.mark.parametrize("limit, sent, waits", [(600, True, [65]), (15, False, [])])
def test_a_rate_limited_report_waits_as_long_as_discord_asks(monkeypatch, limit, sent, waits):
    answers = [SimpleNamespace(status_code=429, ok=False, headers={"Retry-After": "65"}), SimpleNamespace(status_code=200, ok=True)]
    waited = []
    monkeypatch.setattr(webhook.requests, "post", lambda url, **options: answers.pop(0))
    monkeypatch.setattr(webhook.clock, "sleep", waited.append)
    data = dict(channel_id="12", title="Session Complete", desc="", time="00:13:02", color="A020F0", time_format=24)
    assert webhook.sendAsBot("token", data, time.monotonic() + limit) is sent
    assert waited == waits


def test_the_helper_makes_its_report_without_touching_roblox(monkeypatch):
    from modules.logging import log
    from modules.misc import settingsManager
    made = []
    monkeypatch.setattr(session_end.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(settingsManager, "loadAllSettings", dict)
    monkeypatch.setattr(log, "finishMessages", lambda timeout: True)
    monkeypatch.setattr(session_end, "sendSessionReport", lambda *args, **options: made.append(options))
    session_end._sendAfterAppClosed()
    assert made == [{"readScreen": False}]
