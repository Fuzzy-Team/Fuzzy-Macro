import queue
from types import SimpleNamespace
from unittest import mock

import modules.macro_loop as macro_loop
from modules.controls.sleep import (
    INTERRUPT_COLLECT_PLANTER,
    INTERRUPT_FIND_ITEM,
    INTERRUPT_NONE,
    INTERRUPT_RESET,
    INTERRUPT_SKIP,
    InterruptRequested,
)


class _StopAfterPasses(Exception):
    pass


def _make_stub_macro(monkeypatch, settings, task_hooks, skip_task=None):
    """Run _run_macro's real task dispatcher against stubbed macro methods."""
    # the real clock writes to the user data folder from its own thread
    monkeypatch.setattr(macro_loop, "startPlanterClock", lambda run: None)
    clock = [1000.0]
    calls = []
    webhooks = []
    skip_task = skip_task or SimpleNamespace(value=INTERRUPT_NONE)
    run = SimpleNamespace(value=2)
    status = SimpleNamespace(value="idle")
    update_gui = SimpleNamespace(value=0)
    armed_states = []

    class FakeMacro:
        def __init__(self, *_args):
            self._loadedProfile = "test"
            self.setdat = dict(settings)
            self.fieldSettings = {}
            self.collectCooldowns = {"blue_booster": 0, "red_booster": 0, "mountain_booster": 0}
            self.location = "field"
            self.night = False
            self.vicFields = ["rose"]
            self.mondoHopped = False
            self.questObservations = {}
            self.questCards = {}
            self.questGatherInterruptMobs = {}
            self.questTaskWatchers = {}
            self.deferredQuestObjectives = set()
            self.completedQuestWatchTasks = set()
            self.completedQuestWatchObjectives = set()
            self.keyboard = mock.Mock()
            self.logger = mock.Mock()
            self.logger.webhook.side_effect = lambda title, desc="", *_a, **_k: webhooks.append((title, desc))

        def start(self):
            pass

        linkAway = False

        def startLink(self):
            pass

        def linkJobWaiting(self):
            return False

        def runLinkJobs(self):
            return False

        def checkAndReloadSettings(self):
            return False

        def onlyBeesmasQuests(self, _giver):
            return False

        def clear_task_status(self):
            pass

        def set_task_status(self, *_args, **_kwargs):
            pass

        def clearBlockingPopups(self):
            pass

        def reset(self, convert=True):
            calls.append(("reset", convert))

        def collect(self, name):
            calls.append(("collect", name))
            if "collect" in task_hooks:
                return task_hooks["collect"](self, name, skip_task, clock, calls)
            return None

        def gather(self, field, *args):
            calls.append(("gather", field))
            if "gather" in task_hooks:
                return task_hooks["gather"](self, field, skip_task, clock, calls)
            clock[0] += 600.0
            return True

        def stingerHuntOn(self):
            return self.setdat["stinger_hunt"]

        def stingerHuntDue(self):
            return self.setdat["stinger_hunt"] and self.night

        def stingerHunt(self):
            calls.append(("stingerHunt",))
            if "stingerHunt" in task_hooks:
                return task_hooks["stingerHunt"](self, skip_task, clock, calls)
            return None

        def killMob(self, mob, field):
            calls.append(("killMob", mob, field))
            if "killMob" in task_hooks:
                return task_hooks["killMob"](self, mob, field, skip_task, clock, calls)
            return True

        def hasRespawned(self, *_args, **_kwargs):
            return True

        def hasMobRespawned(self, *_args, **_kwargs):
            return True

        def bugRunAllows(self, *_args, **_kwargs):
            return True

        def pineTapDue(self, *_args, **_kwargs):
            return False

        def stumpTapDue(self):
            return False

        def hasScheduledRejoinArrived(self):
            return False

        def confirmNight(self):
            return True

        def closeQuestMenu(self):
            pass

        def startQuestTaskWatch(self, *_args, **_kwargs):
            return None

        def placePlanter(self, *_args, **_kwargs):
            return None

    import modules.macro as real_macro_module

    monkeypatch.setattr(real_macro_module, "macro", FakeMacro)
    monkeypatch.setattr(real_macro_module, "regularMobTypesInFields", {"clover": ["rhino_beetle"]})
    monkeypatch.setattr(real_macro_module, "fieldBoosterData", {"blue_booster": {}})
    monkeypatch.setattr(real_macro_module, "collectData", {})
    monkeypatch.setattr(macro_loop, "start_hang_watchdog", lambda _path: None)
    monkeypatch.setattr(macro_loop, "wait_while_paused", task_hooks.get("on_pass", lambda: None))
    monkeypatch.setattr(macro_loop, "is_stopped", lambda: False)
    monkeypatch.setattr(macro_loop, "paused_seconds", lambda: 0.0)
    monkeypatch.setattr(macro_loop, "arm_interrupts", lambda: armed_states.append(True))
    monkeypatch.setattr(macro_loop, "disarm_interrupts", lambda: armed_states.append(False))
    monkeypatch.setattr(macro_loop, "time", SimpleNamespace(time=lambda: clock[0], sleep=lambda _s: None))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: f"/tmp/{name}")
    monkeypatch.setattr(macro_loop.settingsManager, "modeRunsTask", lambda _mode, _task: True)
    monkeypatch.setattr(macro_loop.mouse, "mouseUp", lambda: None)
    monkeypatch.setattr(macro_loop.mouse, "click", lambda *_a, **_k: None)

    return run, skip_task, status, update_gui, calls, webhooks


def _booster_settings(stinger_hunt=False):
    return {
        "macro_mode": "boost",
        "task_list": ["collect_blue_booster"],
        "blue_booster": True,
        "boost_seperate": 0,
        "gather_boosted": True,
        "stinger_hunt": stinger_hunt,
        "mondo_buff": False,
        "Auto_Field_Boost": False,
        "bees": 50,
    }


def _run_one_boost_pass(monkeypatch, settings, hooks, skip_task=None):
    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    hooks = {**hooks, "on_pass": on_pass}
    run, skip_task, status, update_gui, calls, webhooks = _make_stub_macro(monkeypatch, settings, hooks, skip_task)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # the stub raised it to stop the loop once the passes under test have run
    return calls, skip_task, webhooks


def test_active_boosted_gather_skip_stops_boost_loop(monkeypatch):
    def gather(_self, _field, _skip_task, clock, _calls):
        clock[0] += 60.0
        raise InterruptRequested(INTERRUPT_SKIP)

    calls, skip_task, _webhooks = _run_one_boost_pass(
        monkeypatch,
        _booster_settings(),
        {"collect": lambda *_a: "pine tree", "gather": gather},
    )
    assert [c for c in calls if c[0] == "gather"] == [("gather", "pine tree")]
    assert skip_task.value == INTERRUPT_NONE


def test_priority_task_skip_after_boosted_gather_keeps_boost_running(monkeypatch):
    gather_count = [0]

    def gather(self, _field, _skip_task, clock, _calls):
        gather_count[0] += 1
        clock[0] += 500.0
        self.night = gather_count[0] == 1
        return True

    def stinger_hunt(self, _skip_task, _clock, _calls):
        self.night = False
        raise InterruptRequested(INTERRUPT_SKIP)

    calls, skip_task, _webhooks = _run_one_boost_pass(
        monkeypatch,
        _booster_settings(stinger_hunt=True),
        {
            "collect": lambda *_a: "pine tree",
            "gather": gather,
            "stingerHunt": stinger_hunt,
        },
    )
    assert [c for c in calls if c[0] == "gather"] == [("gather", "pine tree"), ("gather", "pine tree")]
    assert ("stingerHunt",) in calls
    assert skip_task.value == INTERRUPT_NONE


def test_skip_arriving_between_tasks_does_not_end_boosted_gather(monkeypatch):
    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, calls, _webhooks = _make_stub_macro(
        monkeypatch,
        _booster_settings(),
        {
            "collect": lambda *_a: "pine tree",
            "on_pass": on_pass,
        },
    )
    # Trigger skipTask outside any armed runTask by hooking paused_seconds (called in the boosted gather loop).
    orig_paused = macro_loop.paused_seconds
    injected = [False]

    def paused_and_inject():
        if not injected[0]:
            injected[0] = True
            skip_task.value = INTERRUPT_SKIP
        return orig_paused()

    monkeypatch.setattr(macro_loop, "paused_seconds", paused_and_inject)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # the stub raised it to stop the loop once the passes under test have run
    assert [c for c in calls if c[0] == "gather"] == [("gather", "pine tree"), ("gather", "pine tree")]
    assert skip_task.value == INTERRUPT_NONE


def test_late_non_skip_interrupt_in_priority_tail_is_preserved(monkeypatch):
    def collect(_self, _name, _skip_task, _clock, _calls):
        return "pine tree"

    def gather(self, _field, skip_task, clock, _calls):
        clock[0] += 950.0
        # Non-skip interrupts (e.g. collect planter) must NOT be cleared by the finally block.
        skip_task.value = INTERRUPT_COLLECT_PLANTER
        return True

    calls, skip_task, _webhooks = _run_one_boost_pass(
        monkeypatch,
        _booster_settings(),
        {"collect": collect, "gather": gather},
    )
    assert skip_task.value == INTERRUPT_COLLECT_PLANTER
    assert ("gather", "pine tree") in calls


def test_reset_after_late_skip_take_reaches_next_task_once(monkeypatch):
    from modules.controls.interrupt_slot import InterruptSlot

    class ResetAfterTake(InterruptSlot):
        def take(self, expected=None):
            action = super().take(expected)
            if action == INTERRUPT_SKIP:
                self.set(INTERRUPT_RESET)
            return action

    def gather(_self, _field, slot, clock, calls):
        clock[0] += 500
        if calls.count(("gather", "pine tree")) == 1:
            slot.set(INTERRUPT_SKIP)
        return True

    calls, slot, webhooks = _run_one_boost_pass(
        monkeypatch, _booster_settings(), {"collect": lambda *_a: "pine tree", "gather": gather},
        skip_task=ResetAfterTake(),
    )
    assert any("Ignored late skip" in desc for _, desc in webhooks)
    assert [title for title, _ in webhooks].count("Task Reset") == 1
    assert calls.count(("gather", "pine tree")) == 2
    assert slot.get() == INTERRUPT_NONE


def test_caught_reset_is_consumed_before_the_retry(monkeypatch):
    def collect(_self, name, slot, _clock, calls):
        if calls.count(("collect", name)) == 1:
            slot.value = INTERRUPT_RESET
            raise InterruptRequested(INTERRUPT_RESET)
        assert slot.value == INTERRUPT_NONE

    calls, _, webhooks = _run_one_boost_pass(monkeypatch, _booster_settings(), {"collect": collect})
    assert calls.count(("collect", "blue_booster")) == 2
    assert [title for title, _ in webhooks].count("Task Reset") == 1


def test_caught_skip_preserves_a_replacement_reset(monkeypatch):
    def gather(_self, _field, slot, clock, _calls):
        clock[0] += 950
        slot.value = INTERRUPT_RESET
        raise InterruptRequested(INTERRUPT_SKIP)

    _, slot, webhooks = _run_one_boost_pass(
        monkeypatch, _booster_settings(), {"collect": lambda *_a: "pine tree", "gather": gather},
    )
    assert any(title == "Task Skipped" for title, _ in webhooks)
    assert slot.value == INTERRUPT_RESET


def test_gather_handoff_does_not_consume_a_second_skip(monkeypatch):
    from modules.controls.sleep import interrupt_cleanup

    def gather(_self, _field, slot, clock, _calls):
        clock[0] += 950
        slot.value = INTERRUPT_SKIP
        interrupt = InterruptRequested(INTERRUPT_SKIP)
        with interrupt_cleanup(interrupt, slot):
            assert slot.value == INTERRUPT_NONE
            slot.value = INTERRUPT_SKIP
        raise interrupt

    _, slot, webhooks = _run_one_boost_pass(
        monkeypatch, _booster_settings(), {"collect": lambda *_a: "pine tree", "gather": gather},
    )
    assert any(title == "Task Skipped" for title, _ in webhooks)
    assert slot.value == INTERRUPT_SKIP


def test_skipped_mob_is_not_retried_in_same_pass_and_retries_next_pass(monkeypatch):
    passes = [0]
    mob_attempts = []
    settings = {
        "macro_mode": "boost",
        "task_list": ["kill_rhino_beetle", "kill_rhino_beetle"],
        "rhino_beetle": True,
        "stinger_hunt": False,
        "mondo_buff": False,
        "Auto_Field_Boost": False,
        "bees": 50,
    }

    def on_pass():
        passes[0] += 1
        if passes[0] > 2:
            raise _StopAfterPasses()

    def kill_mob(_self, mob, field, _skip_task, _clock, _calls):
        mob_attempts.append((passes[0], mob, field))
        if passes[0] == 1:
            raise InterruptRequested(INTERRUPT_SKIP)
        return True

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(
        monkeypatch,
        settings,
        {"killMob": kill_mob, "on_pass": on_pass},
    )
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # the stub raised it to stop the loop once the passes under test have run
    # Pass 1 listed kill_rhino_beetle twice, but skipping the first call prevents a second attempt in pass 1.
    assert [a for a in mob_attempts if a[0] == 1] == [(1, "rhino_beetle", "clover")]
    # Pass 2 clears skippedCalls, so the mob is retried.
    assert (2, "rhino_beetle", "clover") in mob_attempts


def test_a_failed_hop_stays_rejoining_until_the_next_one(monkeypatch):
    import modules.macro as real_macro_module
    seen = []

    def nightHop(self):
        seen.append(self.shown)
        if len(seen) == 3:
            raise _StopAfterPasses()
        self.shown = "rejoining"

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(
        monkeypatch, {**_booster_settings(), "macro_mode": "night"}, {})
    monkeypatch.setattr(real_macro_module.macro, "shown", "", raising=False)
    monkeypatch.setattr(real_macro_module.macro, "nightHop", nightHop, raising=False)
    monkeypatch.setattr(real_macro_module.macro, "clear_task_status", lambda self: setattr(self, "shown", ""))
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass
    assert seen == ["", "rejoining", "rejoining"]


def test_a_hop_joins_before_anything_looks_at_the_game(monkeypatch):
    # With Fuzzy Display on and no game open, reading the screen raises and the hop never starts.
    import modules.macro as real_macro_module

    def nightHop(self):
        hopped.append("nightHop")
        raise _StopAfterPasses()

    hopped = []
    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(
        monkeypatch, {**_booster_settings(), "macro_mode": "night"}, {})
    monkeypatch.setattr(real_macro_module.macro, "nightHop", nightHop, raising=False)
    monkeypatch.setattr(real_macro_module.macro, "clearBlockingPopups",
                        mock.Mock(side_effect=RuntimeError("no verified game area")))
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass
    assert hopped == ["nightHop"]


def test_players_requests_wait_for_the_task_and_survive_a_finditem_and_startup(monkeypatch):
    """One queued before the macro started is served, and one that arrives during /finditem is served after it."""
    commands, players = queue.Queue(), queue.Queue()
    players.put(11)  # asked while the macro was still starting
    events = []

    def capture(_allowed):
        events.append("captured")
        return "Roblox isn't open", []

    def collect(_self, _name, slot, _clock, calls):
        if calls.count(("collect", "blue_booster")) == 1:
            events.append("task")
            commands.put({"action": "finditem", "item": "Cog"})
            slot.value = INTERRUPT_FIND_ITEM
            raise InterruptRequested(INTERRUPT_FIND_ITEM)
        return "pine tree"

    def find_item(_self, _query):
        players.put(22)
        events.append("searched")
        return "No Cog", None

    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 2:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(
        monkeypatch, _booster_settings(), {"collect": collect, "on_pass": on_pass})
    import modules.macro as real_macro_module
    monkeypatch.setattr(real_macro_module.macro, "findItemReport", find_item, raising=False)
    monkeypatch.setattr(macro_loop, "capturePlayerList", capture)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task,
                              planterCommandQueue=commands, playerListQueue=players)
    except _StopAfterPasses:
        pass  # the stub raised it to stop the loop once the passes under test have run
    assert events == ["captured", "task", "searched", "captured"] and players.empty()
