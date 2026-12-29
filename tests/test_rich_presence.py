"""Replay the app's Discord presence branch without importing native input modules."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.discord_bot import richPresence


MODULES = Path(__file__).resolve().parents[1] / "src" / "modules"


def compile_node(path, matches):
    source = MODULES / path
    node = next(node for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))) if matches(node))
    return compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec")


@pytest.fixture
def presence(monkeypatch):
    sync_presence = compile_node("app.py", lambda node: isinstance(node, ast.If)
                                 and ast.unparse(node.test) == "richPresenceManager is None and discord_rp_enabled")
    task_producer = compile_node("macro/core.py", lambda node: isinstance(node, ast.FunctionDef)
                                 and node.name == "set_task_status")
    gather_producer = compile_node("macro/gather.py", lambda node: isinstance(node, ast.Expr)
                                   and ast.unparse(node) == "self.set_task_status(f'gather_{field}', task='gather', field=field)")
    task_scope = {"json": json}
    exec(task_producer, task_scope)
    run, status, override = (SimpleNamespace(value=value) for value in (2, "", ""))
    producer = SimpleNamespace(status=status, presence=override)

    def set_task(*args, **kwargs):
        task_scope["set_task_status"](producer, *args, **kwargs)

    producer.set_task_status = set_task

    def gather(field):
        exec(gather_producer, {"self": producer, "field": field})

    scope = dict(RichPresenceManager=richPresence.RichPresenceManager, richPresenceManager=None,
                 discord_rp_enabled=True, standby_active=False, statusBeforePause="",
                 run=run, status=status, presence=override,
                 terminal=SimpleNamespace(info=lambda _: None, warn=lambda _: None))
    updates = []
    rpc = SimpleNamespace(update=lambda **payload: updates.append(payload))
    monkeypatch.setattr(richPresence.RichPresenceManager, "start", lambda self: None)

    def tick(*, sync=True):
        if sync:
            exec(sync_presence, scope)
        manager = scope["richPresenceManager"]
        manager.rpc = rpc
        manager.connected = manager.running = True
        monkeypatch.setattr(richPresence, "time", SimpleNamespace(
            time=lambda: 1000, sleep=lambda _: setattr(manager, "running", False)))
        manager.update_loop()
        return [update["state"] for update in updates]

    def finish_stop():
        # Execute the real supervisor Stop path up to and including its finally,
        # without starting the macro or generating the final report.
        source = MODULES / "app.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        (stop_branch,) = [node for node in ast.walk(tree) if isinstance(node, ast.If)
                          and ast.unparse(node.test) == "run_value == 0"
                          and any(isinstance(stmt, ast.Try) and stmt.finalbody for stmt in node.body)]
        cleanup = next(i for i, stmt in enumerate(stop_branch.body) if isinstance(stmt, ast.Try))
        scope.update(run_value=0, macroProc=object(), setdat={"macro_mode": "alt"},
                     showRunState=lambda _: None, gui=SimpleNamespace(stopAllTools=lambda: None),
                     logger=SimpleNamespace(webhook=lambda *args, **kwargs: None),
                     displaySession=SimpleNamespace(close=lambda: None),
                     reportStopped=lambda reason: setattr(run, "value", 3),
                     stopApp=lambda **kwargs: tick(sync=False))  # Forced Stop: no worker task cleanup.
        exec(compile(ast.Module(body=stop_branch.body[:cleanup + 1], type_ignores=[]),
                     str(source), "exec"), scope)

    def set_tool_activity():
        set_tool_presence = compile_node("../gui.py", lambda node: isinstance(node, ast.FunctionDef)
                                         and node.name == "_set_tool_presence")
        tool_scope = {"_tool_presence": override}
        exec(set_tool_presence, tool_scope)
        tool_scope["_set_tool_presence"]("tool_auto_clicker")

    return SimpleNamespace(tick=tick, gather=gather, set_task=set_task, run=run,
                           updates=updates, finish_stop=finish_stop, set_tool_activity=set_tool_activity)


def test_pause_hides_gather_until_resume_without_losing_its_payload(presence):
    presence.gather("sunflower")
    assert presence.tick() == ["Gathering in Sunflower Field"]

    presence.run.value = 6
    assert presence.tick() == ["Gathering in Sunflower Field", "Paused"]
    assert "small_image" not in presence.updates[-1]
    assert presence.tick() == ["Gathering in Sunflower Field", "Paused"]

    presence.run.value = 2
    assert presence.tick() == ["Gathering in Sunflower Field", "Paused", "Gathering in Sunflower Field"]
    assert presence.updates[0] == presence.updates[-1]


@pytest.mark.parametrize(("field", "resumed"), [("clover", "Gathering in Clover Field"), (None, "Idle")])
def test_resume_uses_task_changes_that_arrived_while_paused(presence, field, resumed):
    presence.gather("sunflower")
    presence.tick()
    presence.run.value = 6
    presence.tick()
    if field is None:
        presence.set_task(None)
    else:
        presence.gather(field)
    assert presence.tick(sync=False) == ["Gathering in Sunflower Field", "Paused"]

    presence.run.value = 2
    assert presence.tick() == ["Gathering in Sunflower Field", "Paused", resumed]


def test_resume_restores_plain_task_status_without_an_override(presence):
    presence.set_task("gather_sunflower", update_presence=False)
    assert presence.tick() == ["Gathering in Sunflower Field"]
    presence.run.value = 6
    assert presence.tick() == ["Gathering in Sunflower Field", "Paused"]
    presence.run.value = 2
    assert presence.tick() == ["Gathering in Sunflower Field", "Paused", "Gathering in Sunflower Field"]


@pytest.mark.parametrize("worker_override", [True, False])
def test_completed_stop_cannot_publish_the_old_task_before_next_supervisor_tick(presence, worker_override):
    if worker_override:
        presence.gather("sunflower")
    else:
        presence.set_task("gather_sunflower", update_presence=False)
    presence.run.value = 6
    assert presence.tick() == ["Paused"]  # The app creates a new manager with the macro already paused.

    # Stop arrives after the supervisor's presence block. Poll during cleanup,
    # then immediately after the app publishes the fully stopped state.
    presence.run.value = 0
    presence.finish_stop()
    assert presence.run.value == 3
    assert presence.tick(sync=False) == ["Paused", "Idle"]
    presence.set_tool_activity()
    assert presence.tick(sync=False) == ["Paused", "Idle", "Using Auto Clicker"]


@pytest.mark.parametrize("worker_override", [True, False])
def test_start_immediately_after_stop_cannot_publish_a_previous_task(presence, worker_override):
    if worker_override:
        presence.gather("sunflower")
    else:
        presence.set_task("gather_sunflower", update_presence=False)
    assert presence.tick() == ["Gathering in Sunflower Field"]
    presence.run.value = 0
    presence.finish_stop()
    assert presence.run.value == 3

    # A Start request can arrive during final reporting, before the supervisor
    # has seen the stopped state. No new worker has published any task yet.
    presence.run.value = 1
    assert presence.tick(sync=False) == ["Gathering in Sunflower Field", "Idle"]
    assert presence.tick() == ["Gathering in Sunflower Field", "Idle"]
    presence.run.value = 2
    presence.gather("clover")
    assert presence.tick() == ["Gathering in Sunflower Field", "Idle", "Gathering in Clover Field"]


def test_enabling_presence_with_an_already_running_tool(presence):
    presence.run.value = 3
    presence.set_tool_activity()
    assert presence.tick() == ["Using Auto Clicker"]
