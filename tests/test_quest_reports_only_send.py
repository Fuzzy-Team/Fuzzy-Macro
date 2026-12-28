import ast
import textwrap
from pathlib import Path
from queue import Queue
from types import SimpleNamespace

import pytest

from modules.logging import log as logModule
from modules.macro import gather, quests, reports


GATHER_SOURCE = Path(gather.__file__).read_text(encoding="utf-8")
WEBHOOK = "https://discord.com/api/webhooks/1/token"


class _Window:
    mx, my, mw, mh, yOffset = 0, 0, 800, 600, 0


class _Report:
    """Stands in for a live report: records that it was built and started, and reaches neither Discord nor the screen."""

    def __init__(self, kind, args, kwargs):
        self.kind, self.args, self.kwargs = kind, args, kwargs
        self.started = None
        self.stopped = False

    def start(self, *args, **kwargs):
        self.started = (args, kwargs)

    def stop(self):
        self.stopped = True


@pytest.fixture
def built(monkeypatch):
    """Every report the real create methods of ReportMixin build, with only the report classes standing in."""
    built = []

    def factory(kind):
        def make(*args, **kwargs):
            built.append(_Report(kind, args, kwargs))
            return built[-1]
        return make

    for kind, name in (("gather", "LiveGatherReport"), ("quest", "LiveQuestProgressReport"),
                       ("badge", "LiveBadgeProgressReport")):
        monkeypatch.setattr(reports, name, factory(kind))
    return built


class _Macro(quests.QuestMixin, reports.ReportMixin):
    """The real quest watcher and the real report factories; the screen, the input and Discord stand in."""

    def __init__(self, **settings):
        self.setdat = dict(settings)
        self.robloxWindow = _Window()
        self.messages = []
        self.questObservations = {}
        self.questTaskWatchers = {"kill_mobs": [("polar bear", "kill_ladybug")]}
        self.completedQuestWatchObjectives = set()
        self.completedQuestWatchTasks = set()
        self.deferredQuestObjectives = set()
        self.questMenuOpen = False
        self.run = SimpleNamespace(value=2)
        self.logger = SimpleNamespace(webhook=lambda *args, **kwargs: self.messages.append((args, kwargs)))
        self.captureQuestWatchScreen = self.captureBadgeWatchScreen = lambda: None
        self.findQuest = lambda giver, **kwargs: self.questObservations.get(giver)
        self.moveMouseToDefault = self.toggleQuest = lambda *args, **kwargs: None

    def watch(self, status="incomplete"):
        self.questObservations["polar bear"] = [
            {"id": ("polar bear", "kill_ladybug", 0), "title": "ladybugs", "action": "kill_ladybug",
             "status": status},
        ]
        return self


def _gather_report_block():
    """The statements of gather() that build and start the live reports, as they stand in the real module."""
    function = next(node for node in ast.walk(ast.parse(GATHER_SOURCE))
                    if isinstance(node, ast.FunctionDef) and node.name == "gather")
    first = next(index for index, node in enumerate(function.body)
                 if isinstance(node, ast.Assign) and ast.unparse(node) == "liveGatherReport = None")
    last = next(index for index, node in enumerate(function.body)
                if isinstance(node, ast.Assign) and ast.unparse(node).startswith("fullBag = HeldCondition"))
    return textwrap.indent(ast.unparse(ast.Module(body=function.body[first:last], type_ignores=[])), "    ")


def _elapsed():
    return 12.0


def _paused():
    return False


def gather_reports(macro, quest_menu_kept_open=False, badge_menu_kept_open=False):
    """Run those statements against `macro`. Returns the cleanup callbacks they registered."""
    cleanups = []
    namespace = dict(vars(gather), self=macro, field="pine tree", gatherTimeLimit=60,
                     isSproutGather=False, getGatherTime=_elapsed, isGatherPaused=_paused,
                     questMenuKeptOpen=quest_menu_kept_open, questWatchGiver="polar bear",
                     questWatchObjective="kill_ladybug", badgeMenuKeptOpen=badge_menu_kept_open,
                     badgeName="gifted", badgeWatchTier=None,
                     gatherSession=SimpleNamespace(add_cleanup=cleanups.append))
    exec("def run():\n" + _gather_report_block(), namespace)
    namespace["run"]()
    return cleanups


def started_like_before(report):
    """The quest report was started with the giver, the objective, the clock, the pause check and its activity."""
    args, kwargs = report.started
    return args[:2] == ("polar bear", "kill_ladybug") and args[2] is _elapsed and args[3] is _paused \
        and kwargs == {"activity": "Quest Progress"}


def test_gather_does_not_publish_the_quest_report_with_only_send_reports(built):
    macro = _Macro(only_send_hourly_report=True, live_gather_report=True, quest_progress_watch=True)
    cleanups = gather_reports(macro, quest_menu_kept_open=True)
    assert built == []
    assert cleanups == []


def test_gather_publishes_the_quest_report_as_before_without_only_send_reports(built):
    macro = _Macro(only_send_hourly_report=False, live_gather_report=True, quest_progress_watch=True)
    cleanups = gather_reports(macro, quest_menu_kept_open=True)
    assert [report.kind for report in built] == ["gather", "quest"]
    quest = built[1]
    assert started_like_before(quest)
    assert cleanups[-1].__self__ is quest


def test_gather_quest_report_does_not_depend_on_the_live_gather_report_setting(built):
    macro = _Macro(only_send_hourly_report=False, live_gather_report=False, quest_progress_watch=True)
    gather_reports(macro, quest_menu_kept_open=True)
    assert [report.kind for report in built] == ["quest"]


def test_task_watch_does_not_publish_the_quest_report_with_only_send_reports(built):
    macro = _Macro(only_send_hourly_report=True, live_gather_report=True, quest_progress_watch=True).watch()
    macro.startQuestTaskWatch("kill_mobs")
    assert built == []


def test_task_watch_publishes_the_quest_report_as_before_without_only_send_reports(built):
    macro = _Macro(only_send_hourly_report=False, live_gather_report=True, quest_progress_watch=True).watch()
    context = macro.startQuestTaskWatch("kill_mobs")
    assert [report.kind for report in built] == ["quest"]
    args, kwargs = built[0].started
    assert args[:2] == ("polar bear", "kill_ladybug") and callable(args[2]) and callable(args[3])
    assert kwargs == {"activity": "Quest Progress"}
    assert context["report"] is built[0]


def test_task_watch_quest_report_does_not_depend_on_the_live_gather_report_setting(built):
    macro = _Macro(only_send_hourly_report=False, live_gather_report=False, quest_progress_watch=True).watch()
    context = macro.startQuestTaskWatch("kill_mobs")
    assert [report.kind for report in built] == ["quest"]
    assert context["report"] is built[0]


@pytest.mark.parametrize("only_send, live_gather, expected", [
    pytest.param(True, True, [], id="only-send-reports-on"),
    pytest.param(False, True, ["gather", "badge"], id="live-gather-report-on"),
    pytest.param(False, False, [], id="live-gather-report-off"),
])
def test_the_gather_and_badge_reports_keep_their_own_rule(built, only_send, live_gather, expected):
    macro = _Macro(only_send_hourly_report=only_send, live_gather_report=live_gather)
    gather_reports(macro, badge_menu_kept_open=True)
    assert [report.kind for report in built] == expected


def test_the_watcher_still_watches_its_objective_without_a_report(monkeypatch, built):
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = _Macro(only_send_hourly_report=True, live_gather_report=True, quest_progress_watch=True).watch()
    context = macro.startQuestTaskWatch("kill_mobs")
    assert context["task"] == "kill_mobs"
    assert context["quest_giver"] == "polar bear"
    assert context["objective"] == "kill_ladybug"
    assert context["watched_objective"] is macro.questObservations["polar bear"][0]
    assert macro.finishQuestTaskWatch(context) is False
    assert macro.messages[0][0][0] == "Live Quest Progress"


@pytest.mark.parametrize("only_send, expected", [
    pytest.param(True, [], id="only-send-reports-on"),
    pytest.param(False, ["Live Quest Progress"], id="only-send-reports-off"),
])
def test_the_plain_quest_message_is_suppressed_by_only_send_reports(monkeypatch, only_send, expected):
    sent = []
    monkeypatch.setattr(logModule._outbox, "send", lambda put, data, image=None: sent.append(data["title"]))
    logger = logModule.log(Queue(), True, WEBHOOK, False, hourlyReportOnly=only_send, robloxWindow=_Window())
    logger.webhook("Live Quest Progress", "Watching Polar Bear: Kill Ladybug", "light blue")
    assert sent == expected
