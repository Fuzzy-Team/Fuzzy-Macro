"""Exercise scheduled-rejoin decisions and real timing writes without launching Roblox."""
import ast
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
if __name__ == "__main__":
    sys.path.insert(0, str(SRC))

from modules.misc import settingsManager


def source(relative):
    path = SRC / "modules" / relative
    return ast.parse(path.read_bytes(), filename=str(path))


def execute(body, namespace):
    tree = ast.fix_missing_locations(ast.Module(body=body, type_ignores=[]))
    exec(compile(tree, "<scheduled rejoin source>", "exec"), namespace)


def methods(relative, class_name, names, namespace):
    cls = next(node for node in source(relative).body
               if isinstance(node, ast.ClassDef) and node.name == class_name)
    cls.bases = []
    cls.body = [node for node in cls.body if getattr(node, "name", None) in names]
    execute([cls], namespace)
    return namespace[class_name]


def load_scheduler(clock, sleeps):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(clock(), tz=tz)

    # Load the production methods without the rest of the native macro stack.
    rejoin = methods("macro/rejoin.py", "RejoinMixin", {
        "_parseRejoinAtTime", "hasScheduledRejoinArrived", "_joinErrorFromText", "_applyJoinError",
    }, dict(datetime=FixedDatetime, timezone=timezone, re=re, time=SimpleNamespace(sleep=sleeps.append),
            mouse=SimpleNamespace(mouseUp=lambda: None), keyboard=SimpleNamespace(releaseMovement=lambda: None),
            is_stopped=lambda: False, _joinScreenshot=lambda macro: None))
    timing = methods("macro/core.py", "macro", {"getTiming", "saveTiming", "hasRespawned"},
                     dict(settingsManager=settingsManager, time=SimpleNamespace(time=clock, sleep=sleeps.append)))

    guard, = (node for node in ast.walk(source("macro_loop.py")) if isinstance(node, ast.If)
              and any(isinstance(child, ast.Attribute) and child.attr == "hasScheduledRejoinArrived"
                      for child in ast.walk(node.test))
              and any(isinstance(child, ast.Attribute) and child.attr == "rejoin"
                      for statement in node.body for child in ast.walk(statement)))
    poll = ast.parse("def poll(macro):\n    taskCompleted = False\n    return taskCompleted").body[0]
    poll.body.insert(1, guard)
    env = {"is_stopped": lambda: False}
    execute([poll], env)
    return type("Scheduler", (rejoin, timing), {}), env["poll"]


class ScheduledRejoinTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = directory.name
        settings = dict(getProjectRoot=lambda: root, SELECTION_FILE=str(Path(root) / "selection.json"),
                        _macro_profile_store=None, presetName=settingsManager.DEFAULT_CURRENT_PROFILE,
                        accountName=settingsManager.DEFAULT_CURRENT_PROFILE, _READ_CACHE={})
        manager = patch.multiple(settingsManager, **settings)
        manager.start()
        self.addCleanup(manager.stop)
        settingsManager.initializeMacroProfile()
        self.stamp = 0
        self.sleeps = []
        self.scheduler, self.poll = load_scheduler(lambda: self.stamp, self.sleeps)
        self.macro = self.scheduler()
        self.macro.mondoHopped = False
        self.configure(rejoin_schedule_type="daily", rejoin_at_time="00:30", rejoin_timezone="local")

    def configure(self, **changes):
        for key, value in changes.items():
            self.assertTrue(settingsManager.applyMacroProfileChange("general", key, value)["ok"])
        self.macro.setdat = settingsManager.loadAllSettings()

    def pacific_time(self):
        if not hasattr(time, "tzset"):
            self.skipTest("Host cannot set a process-local timezone via tzset")
        tz = patch.dict(os.environ, {"TZ": "America/Los_Angeles"})
        tz.start()

        def restore():
            tz.stop()
            time.tzset()

        self.addCleanup(restore)
        time.tzset()
        for offset in ("-07:00", "-08:00"):
            wall = f"2026-11-01T01:30:00{offset}"
            instant = datetime.fromisoformat(wall).timestamp()
            self.assertEqual(datetime.fromtimestamp(instant), datetime(2026, 11, 1, 1, 30))
            self.assertEqual(datetime.fromtimestamp(instant).fold, int(offset == "-08:00"))

    def at(self, instant):
        self.stamp = datetime.fromisoformat(instant).timestamp()

    def due(self, instant, expected):
        self.at(instant)
        self.assertIs(self.macro.hasScheduledRejoinArrived(), expected, instant)

    def test_success_before_fall_back_prevents_a_second_rejoin(self):
        self.pacific_time()
        self.due("2026-11-01T00:29:59-07:00", False)
        self.due("2026-11-01T00:35:00-07:00", True)
        self.at("2026-11-01T00:40:00-07:00")
        self.macro.rejoin = lambda _message: True
        self.assertTrue(self.poll(self.macro))
        self.assertEqual(self.scheduler().getTiming("rejoin_every"), self.stamp)
        self.due("2026-11-01T01:55:00-07:00", False)
        self.due("2026-11-01T02:05:00-08:00", False)
        self.due("2026-11-02T00:29:59-08:00", False)
        self.due("2026-11-02T00:30:00-08:00", True)

    def test_ambiguous_time_is_due_from_its_first_occurrence(self):
        self.pacific_time()
        self.configure(rejoin_at_time="01:30")
        self.due("2026-11-01T01:29:59-07:00", False)
        self.due("2026-11-01T01:30:00-07:00", True)
        self.macro.rejoin = lambda _message: True
        self.assertTrue(self.poll(self.macro))
        self.due("2026-11-01T01:15:00-08:00", False)
        self.due("2026-11-01T01:30:00-08:00", False)
        self.due("2026-11-01T02:05:00-08:00", False)

    def test_failed_attempt_can_retry_in_repeated_hour_before_wall_time_recurs(self):
        self.pacific_time()
        self.configure(rejoin_at_time="01:30")
        self.at("2026-10-31T01:30:00-07:00")
        self.macro.saveTiming("rejoin_every")
        previous_success = self.macro.getTiming("rejoin_every")
        self.at("2026-11-01T01:35:00-07:00")
        outcomes = iter((False, True))
        self.macro.rejoin = lambda _message: next(outcomes)
        self.assertTrue(self.poll(self.macro))
        self.assertEqual(self.macro.getTiming("rejoin_every"), previous_success)
        self.due("2026-11-01T01:15:00-08:00", True)
        self.assertTrue(self.poll(self.macro))
        self.assertEqual(self.macro.getTiming("rejoin_every"), self.stamp)
        self.due("2026-11-01T01:30:00-08:00", False)

    def test_skipped_time_is_due_at_the_first_poll_after_the_jump(self):
        self.pacific_time()
        self.configure(rejoin_at_time="02:30")
        # A run from the prior date finished well after local midnight but before this target.
        self.at("2026-03-08T01:45:00-08:00")
        self.macro.saveTiming("rejoin_every")
        self.due("2026-03-08T01:59:59-08:00", False)
        self.due("2026-03-08T03:00:00-07:00", True)
        self.macro.saveTiming("rejoin_every")
        self.due("2026-03-08T03:00:01-07:00", False)
        self.due("2026-03-08T03:30:00-07:00", False)
        self.due("2026-03-09T02:29:59-07:00", False)
        self.due("2026-03-09T02:30:00-07:00", True)

    def test_local_schedule_follows_local_not_utc_date(self):
        self.pacific_time()
        self.configure(rejoin_at_time="23:00")
        self.at("2026-11-01T23:05:00-08:00")
        self.macro.saveTiming("rejoin_every")
        self.due("2026-11-02T00:01:00-08:00", False)
        self.due("2026-11-02T22:59:59-08:00", False)
        self.due("2026-11-02T23:00:00-08:00", True)

    def test_utc_schedule_follows_utc_even_across_local_fall_back(self):
        if hasattr(time, "tzset"):
            self.pacific_time()
        self.configure(rejoin_at_time="08:30", rejoin_timezone="utc")
        self.due("2026-11-01T08:29:59+00:00", False)
        self.due("2026-11-01T08:30:00+00:00", True)
        self.macro.saveTiming("rejoin_every")
        self.due("2026-11-01T10:05:00+00:00", False)
        self.due("2026-11-02T08:29:59+00:00", False)
        self.due("2026-11-02T08:30:00+00:00", True)

    def test_interval_cooldown_remains_elapsed_time(self):
        if hasattr(time, "tzset"):
            self.pacific_time()
        self.configure(rejoin_schedule_type="hours", rejoin_every=2)
        self.at("2026-11-01T00:40:00-07:00")
        self.macro.saveTiming("rejoin_every")
        self.due("2026-11-01T01:39:59-08:00", False)
        self.due("2026-11-01T01:40:00-08:00", True)
        self.configure(rejoin_every=0)
        self.due("2026-11-02T01:40:00-08:00", False)

    def test_join_rate_limit_keeps_its_cooldown(self):
        self.macro.logger = SimpleNamespace(webhook=lambda *_args, **_kwargs: None)
        error = self.macro._joinErrorFromText("Too Many Requests (Error Code: 429)")
        self.assertFalse(self.macro._applyJoinError(error, False, None, set()))
        self.assertEqual(sum(self.sleeps), 30)  # one sleep, or one per second


if __name__ == "__main__":
    unittest.main()
