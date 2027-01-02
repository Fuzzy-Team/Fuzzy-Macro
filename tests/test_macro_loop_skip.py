import math
import queue
from types import SimpleNamespace
from unittest import mock

import pytest

import modules.macro_loop as macro_loop
from modules.controls.sleep import (
    INTERRUPT_AFB_REROLL,
    INTERRUPT_COLLECT_PLANTER,
    INTERRUPT_FIND_ITEM,
    INTERRUPT_NONE,
    INTERRUPT_RESET,
    INTERRUPT_RUN_TASK,
    INTERRUPT_SKIP,
    INTERRUPT_STICKER_SPROUT,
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

        def applySavedSettings(self):
            return False, False

        def checkAndReloadSettings(self):
            return False

        def onlyBeesmasQuests(self, _giver):
            return False

        def AFBRebuffSeconds(self):
            return 900

        def clear_task_status(self):
            pass

        def set_task_status(self, *_args, **_kwargs):
            pass

        def clearBlockingPopups(self):
            pass

        def reset(self, convert=True):
            calls.append(("reset", convert))
            self.location = "spawn"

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

        def hasMondoRespawned(self):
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


def _run_requests(monkeypatch, commands, hooks, settings=None, left_over=(), macro_attributes=None, requests=None, action=INTERRUPT_RUN_TASK, made=None):
    """Interrupt the first task with `commands` queued, as /runtask and /gather do, and return the calls after it."""
    requests = requests or queue.Queue()
    for command in left_over:
        requests.put(command)
    asked = []

    def collect(self, name, slot, clock, calls):
        if not asked:
            asked.append(len(calls))
            self.completedQuestWatchTasks.add("collect_wealth_clock")  # a quest that needed it is done
            self.questTaskWatchers["planters"] = []
            for command in commands:
                requests.put(command)
            slot.value = action
            raise InterruptRequested(action)
        return hooks.get("collect", lambda *_a: None)(self, name, slot, clock, calls)

    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    settings = {**_booster_settings(), "gather_boosted": False, **(settings or {})}
    run, skip_task, status, update_gui, calls, webhooks = _make_stub_macro(
        monkeypatch, settings, {**hooks, "collect": collect, "on_pass": on_pass})
    if made is not None:
        made[:] = [run, skip_task]
    import modules.macro as real_macro_module
    for name, value in (macro_attributes or {}).items():
        monkeypatch.setattr(real_macro_module.macro, name, value, raising=False)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task, planterCommandQueue=requests)
    except _StopAfterPasses:
        pass  # the stub raised it to stop the loop once the passes under test have run
    return [call for call in calls[asked[0]:] if call[0] != "reset"], webhooks, requests


def test_a_requested_task_runs_once_even_if_it_is_off(monkeypatch):
    """A quest that is done with the task does not hold it back either."""
    calls, webhooks, _ = _run_requests(monkeypatch, [{"action": "task", "task": "collect_wealth_clock"}], {})
    assert calls == [("collect", "wealth_clock")]
    assert ("Requested Task", "Starting: Collect Wealth Clock") in webhooks


def test_a_requested_booster_is_followed_by_the_boosted_gather(monkeypatch):
    calls, _webhooks, _ = _run_requests(
        monkeypatch, [{"action": "task", "task": "collect_blue_booster"}],
        {"collect": lambda *_a: "pine tree"}, {"gather_boosted": True})
    assert calls == [("collect", "blue_booster"), ("gather", "pine tree"), ("gather", "pine tree")]


def test_a_requested_bug_is_killed_in_the_chosen_fields_where_it_is_back(monkeypatch):
    settings = {"ladybug_fields": ["mushroom", "strawberry"]}
    request = [{"action": "task", "task": "kill_ladybug"}]
    calls, _webhooks, _ = _run_requests(monkeypatch, request, {}, settings)
    assert sorted(calls) == [("killMob", "ladybug", "mushroom"), ("killMob", "ladybug", "strawberry")]
    calls, _webhooks, _ = _run_requests(monkeypatch, request, {}, settings,
                                        macro_attributes={"hasMobRespawned": lambda _self, _mob, field: field == "mushroom"})
    assert calls == [("killMob", "ladybug", "mushroom")]


def test_a_skip_ends_all_fields_of_a_requested_bug(monkeypatch):
    def skip(*_args):
        raise InterruptRequested(INTERRUPT_SKIP)

    calls, _webhooks, _ = _run_requests(monkeypatch, [{"action": "task", "task": "kill_ladybug"}], {"killMob": skip})
    assert len(calls) == 1


def test_a_requested_gather_repeats_until_its_minutes_are_over(monkeypatch):
    minutes = []

    def gather(_self, _field, settings):
        minutes.append(settings["mins"])
        now = macro_loop.time.time() + 600.0
        monkeypatch.setattr(macro_loop, "time", SimpleNamespace(time=lambda: now, sleep=lambda _s: None))

    _run_requests(monkeypatch, [{"action": "gather", "field": "rose", "minutes": 25}], {}, macro_attributes={"gather": gather})
    assert minutes == [25, 15, 5]


@pytest.mark.parametrize("ends", ["skip", "newer", "stop"])
def test_an_infinite_gather_repeats_with_the_fields_own_time_until_it_is_ended(monkeypatch, ends):
    """A reset and another request in between do not end it."""
    seen, made, requests = [], [], queue.Queue()

    def gather(_self, field, settings=None):
        seen.append((field, settings))
        now = macro_loop.time.time() + 86400.0
        monkeypatch.setattr(macro_loop, "time", SimpleNamespace(time=lambda: now, sleep=lambda _s: None))
        if len(seen) == 2:
            raise InterruptRequested(INTERRUPT_RESET)
        if len(seen) == 4:
            requests.put({"action": "task", "task": "collect_treat_dispenser"})
            raise InterruptRequested(INTERRUPT_RUN_TASK)
        if len(seen) == 6 and ends == "skip":
            raise InterruptRequested(INTERRUPT_SKIP)
        if len(seen) == 6 and ends == "newer":
            requests.put({"action": "gather", "field": "clover", "minutes": None})
            raise InterruptRequested(INTERRUPT_RUN_TASK)
        if len(seen) == 6 and ends == "stop":
            made[0].value = 0
            monkeypatch.setattr(macro_loop, "is_stopped", lambda: True)

    calls, _webhooks, _ = _run_requests(monkeypatch, [{"action": "gather", "field": "rose", "minutes": math.inf}], {},
                                        requests=requests, macro_attributes={"gather": gather}, made=made)
    assert seen == [("rose", {"plant_sprout": False})] * 6 + [("clover", None)] * (ends == "newer")
    assert calls == [("collect", "treat_dispenser")]


def test_a_skip_or_a_newer_gather_ends_a_requested_one(monkeypatch):
    def skip(*_args):
        raise InterruptRequested(INTERRUPT_SKIP)

    asked = [{"action": "gather", "field": "rose", "minutes": 60}]
    calls, _webhooks, _ = _run_requests(monkeypatch, asked, {"gather": skip})
    assert calls == [("gather", "rose")]

    requests = queue.Queue()

    def newer(_self, field, slot, clock, _calls):
        clock[0] += 600.0
        if field == "rose":
            requests.put({"action": "gather", "field": "clover", "minutes": None})
            raise InterruptRequested(INTERRUPT_RUN_TASK)

    calls, _webhooks, _ = _run_requests(monkeypatch, asked, {"gather": newer}, requests=requests)
    assert calls == [("gather", "rose"), ("gather", "clover")]


def test_a_request_left_by_an_earlier_session_is_dropped(monkeypatch):
    calls, webhooks, requests = _run_requests(
        monkeypatch, [{"action": "task", "task": "collect_wealth_clock"}], {},
        left_over=[{"action": "task", "task": "collect_treat_dispenser"}, _collect("blue_clay")])
    assert calls == [("collect", "wealth_clock")] and requests.empty()
    said = [text for title, text in webhooks if title == "Request Dropped"]
    assert len(said) == 2 and "Collect Treat Dispenser" in said[0] and "collect Blue Clay" in said[1]


def _collect(planter):
    return {"action": "collect", "planter": planter, "field": "rose", "mode": 0, "index": 0}


@pytest.mark.parametrize("raises", [True, False], ids=["while walking to it", "while the character resets"])
def test_a_second_request_does_not_lose_the_first_planter(monkeypatch, raises):
    requests, collected, tries = queue.Queue(), [], []

    def second(slot):
        requests.put(_collect("red_clay"))
        slot.value = INTERRUPT_COLLECT_PLANTER

    def collect_planter(_self, planter, _field):
        tries.append(planter)
        if raises and len(tries) == 1:
            second(made[1])
            raise InterruptRequested(INTERRUPT_COLLECT_PLANTER)
        collected.append(planter)
        return True

    made, resets = [], []

    def reset(_self, convert=True):
        resets.append(convert)
        if not raises and len(resets) == 1:
            second(made[1])

    _run_requests(monkeypatch, [_collect("blue_clay")], {}, requests=requests, action=INTERRUPT_COLLECT_PLANTER, made=made,
                  macro_attributes={"collectPlanter": collect_planter, "reset": reset})
    assert sorted(collected) == ["blue_clay", "red_clay"]
    assert made[1].value == INTERRUPT_NONE


def test_a_request_whose_own_interrupt_comes_late_is_still_done_once(monkeypatch):
    """The bot fills the queue first and sets the interrupt after it."""
    done = []

    def collect(_self, _name, _slot, _clock, _calls):
        done.append(True)
        if len(done) == 1:
            raise InterruptRequested(INTERRUPT_RUN_TASK)

    calls, _webhooks, _ = _run_requests(monkeypatch, [{"action": "task", "task": "collect_wealth_clock"}], {"collect": collect})
    assert calls == [("collect", "wealth_clock")] * 2


def test_the_same_request_sent_twice_is_done_once(monkeypatch):
    requests = queue.Queue()
    request = {"action": "task", "task": "collect_wealth_clock"}

    def collect(_self, _name, _slot, _clock, calls):
        if calls.count(("collect", "wealth_clock")) == 1:
            requests.put(dict(request))
            raise InterruptRequested(INTERRUPT_RUN_TASK)

    calls, webhooks, _ = _run_requests(monkeypatch, [request], {"collect": collect}, requests=requests)
    assert calls == [("collect", "wealth_clock")] * 2
    assert webhooks.count(("Requested Task", "Starting: Collect Wealth Clock")) == 1


def test_a_finished_task_is_not_repeated_for_a_request_that_came_after_it(monkeypatch):
    requests, resets = queue.Queue(), []

    def reset(_self, convert=True):
        resets.append(convert)
        if len(resets) == 2:  # the one after the requested task
            requests.put({"action": "task", "task": "collect_treat_dispenser"})
            raise InterruptRequested(INTERRUPT_RUN_TASK)

    calls, _webhooks, _ = _run_requests(monkeypatch, [{"action": "task", "task": "collect_wealth_clock"}], {},
                                        requests=requests, macro_attributes={"reset": reset})
    assert calls == [("collect", "wealth_clock"), ("collect", "treat_dispenser")]


@pytest.mark.parametrize("action", [INTERRUPT_SKIP, INTERRUPT_RESET])
def test_a_skip_or_reset_right_after_a_request_does_not_strand_it(monkeypatch, action):
    calls, _webhooks, requests = _run_requests(monkeypatch, [{"action": "task", "task": "collect_wealth_clock"}], {}, action=action)
    assert calls[0] == ("collect", "wealth_clock") and requests.empty()
    assert len(calls) == (2 if action == INTERRUPT_RESET else 1)  # a Reset still does its own task again


def test_every_offered_task_reaches_its_own_macro_method(monkeypatch):
    from modules.macro.game_data import bossRespawnTimes
    from modules.misc.task_requests import mob_fields, requestable_tasks
    import modules.macro as real_macro_module

    real = real_macro_module.macro
    expected = {"ant_challenge": [("antChallenge",)], "collect_sticker_printer": [("collectStickerPrinter",)]}
    for boss in bossRespawnTimes:
        first, *rest = boss.split("_")
        expected["kill_" + boss] = [(first + "".join(word.title() for word in rest),)]
    done = []
    methods = {name: lambda _self, name=name: done.append((name,)) for ((name,),) in expected.values()}
    assert all(hasattr(real, name) for name in methods)
    for task in requestable_tasks({"beesmas_override": True}):
        done.clear()
        calls, _webhooks, _ = _run_requests(monkeypatch, [{"action": "task", "task": task}], {}, macro_attributes=methods)
        kind, _, name = task.partition("_")
        if task not in expected:
            expected[task] = [("killMob", name, field) for field in mob_fields(name, {})] if kind == "kill" else [("collect", name)]
        assert calls + done == expected[task], task


REQUESTS = [{"action": "task", "task": "collect_wealth_clock"}, {"action": "task", "task": "kill_ladybug"},
            {"action": "gather", "field": "rose", "minutes": 60}, {"action": "gather", "field": "rose", "minutes": None}]


@pytest.mark.parametrize("before", [True, False], ids=["during the reset before it", "during it"])
@pytest.mark.parametrize("request_", REQUESTS)
def test_stop_ends_a_request_and_the_ones_after_it(monkeypatch, request_, before):
    made, requests = [], queue.Queue()

    def stop(*_args, **_kwargs):
        made[0].value = 0
        requests.put({"action": "task", "task": "collect_treat_dispenser"})
        monkeypatch.setattr(macro_loop, "is_stopped", lambda: True)

    calls, _webhooks, _ = _run_requests(monkeypatch, [request_], dict.fromkeys(("collect", "killMob", "gather"), stop), made=made, requests=requests,
                                        macro_attributes={"reset": stop} if before else None)
    assert len(calls) == (0 if before else 1)


@pytest.mark.parametrize("later, expected", [
    ({"action": "task", "task": "collect_wealth_clock"}, [("collect", "wealth_clock"), ("gather", "rose")]),
    ({"action": "gather", "field": "clover", "minutes": None}, [("gather", "clover")]),
])
def test_a_request_sent_before_an_earlier_gather_begins_does_not_wait_for_it(monkeypatch, later, expected):
    calls, _webhooks, requests = _run_requests(monkeypatch, [{"action": "gather", "field": "rose", "minutes": 10}, later], {})
    assert calls == expected and requests.empty()


def test_a_newer_gather_replaces_one_without_minutes(monkeypatch):
    requests = queue.Queue()

    def newer(_self, field, _slot, _clock, _calls):
        if field == "rose":
            requests.put({"action": "gather", "field": "clover", "minutes": None})
            raise InterruptRequested(INTERRUPT_RUN_TASK)

    calls, _webhooks, _ = _run_requests(monkeypatch, [{"action": "gather", "field": "rose", "minutes": None}], {"gather": newer}, requests=requests)
    assert calls == [("gather", "rose"), ("gather", "clover")]


@pytest.mark.parametrize("before", [True, False], ids=["during the reset before it", "during it"])
@pytest.mark.parametrize("action", [INTERRUPT_AFB_REROLL, INTERRUPT_STICKER_SPROUT])
@pytest.mark.parametrize("request_, call", [(REQUESTS[0], ("collect", "wealth_clock")), (REQUESTS[3], ("gather", "rose"))])
def test_a_reroll_or_sticker_sprout_does_not_lose_the_request(monkeypatch, request_, call, action, before):
    made, resets, between = [], [], []
    monkeypatch.setattr(macro_loop.settingsManager, "saveSettingFile", lambda *_args: None)

    def cutOff(_self, _name, _slot, _clock, calls):
        if not before and calls.count(call) == 1:
            raise InterruptRequested(action)

    def reset(_self, convert=True):
        resets.append(convert)
        if before and len(resets) == 1:
            made[1].value = action

    calls, _webhooks, _ = _run_requests(
        monkeypatch, [request_], {"collect": cutOff, "gather": cutOff}, made=made,
        macro_attributes={"reset": reset, "AFB": lambda _self, gatherInterrupt: between.append("AFB"),
                          "collectStickerSprout": lambda _self: between.append("sprout")})
    assert calls == [call] * (1 if before else 2)
    assert between == ["AFB" if action == INTERRUPT_AFB_REROLL else "sprout"]


def test_the_same_gather_can_be_asked_for_again_after_a_skip(monkeypatch):
    """Windows' clock can show the same time for both, so their arguments are equal."""
    requests, minutes = queue.Queue(), []

    def gather(_self, _field, settings):
        minutes.append(settings["mins"])
        if len(minutes) == 1:
            requests.put({"action": "gather", "field": "rose", "minutes": 30})
            raise InterruptRequested(INTERRUPT_SKIP)
        now = macro_loop.time.time() + 600.0
        monkeypatch.setattr(macro_loop, "time", SimpleNamespace(time=lambda: now, sleep=lambda _s: None))

    _run_requests(monkeypatch, [{"action": "gather", "field": "rose", "minutes": 30}], {}, requests=requests, macro_attributes={"gather": gather})
    assert minutes == [30, 30, 20, 10]


def test_a_requested_gather_leaves_out_pauses_and_the_endless_switch(monkeypatch):
    seen, paused = [], [0.0]

    def gather(_self, _field, settings):
        seen.append(settings)
        paused[0] += 300.0
        now = macro_loop.time.time() + 600.0
        monkeypatch.setattr(macro_loop, "time", SimpleNamespace(time=lambda: now, sleep=lambda _s: None))
        monkeypatch.setattr(macro_loop, "paused_seconds", lambda: paused[0])

    _run_requests(monkeypatch, [{"action": "gather", "field": "rose", "minutes": 10}], {}, macro_attributes={"gather": gather})
    assert seen == [{"plant_sprout": False, "mins": 10, "infinite_gather": False}, {"plant_sprout": False, "mins": 5, "infinite_gather": False}]


def test_a_reset_during_a_requested_gather_keeps_its_time_left(monkeypatch):
    minutes = []

    def gather(_self, _field, settings):
        minutes.append(settings["mins"])
        now = macro_loop.time.time() + 600.0
        monkeypatch.setattr(macro_loop, "time", SimpleNamespace(time=lambda: now, sleep=lambda _s: None))
        if len(minutes) == 1:
            raise InterruptRequested(INTERRUPT_RESET)

    _run_requests(monkeypatch, [{"action": "gather", "field": "rose", "minutes": 20}], {}, macro_attributes={"gather": gather})
    assert minutes == [20, 10]


def test_skipping_another_request_keeps_the_other_fields_of_a_bug(monkeypatch):
    requests, killed = queue.Queue(), []

    def kill(*_args):
        killed.append(True)
        if len(killed) == 1:
            requests.put({"action": "task", "task": "collect_wealth_clock"})
            raise InterruptRequested(INTERRUPT_RUN_TASK)

    def skip(*_args):
        raise InterruptRequested(INTERRUPT_SKIP)

    calls, _webhooks, _ = _run_requests(monkeypatch, [{"action": "task", "task": "kill_ladybug"}], {"killMob": kill, "collect": skip}, requests=requests)
    assert calls.count(("collect", "wealth_clock")) == 1
    assert len({call for call in calls if call[0] == "killMob"}) == 3


def test_a_skip_before_a_request_begins_skips_it(monkeypatch):
    made = []

    def reset(_self, convert=True):
        made[1].value = INTERRUPT_SKIP

    calls, webhooks, _ = _run_requests(monkeypatch, REQUESTS[:1], {}, made=made, macro_attributes={"reset": reset})
    assert calls == [] and ("Task Skipped", "Skipped: Collect Wealth Clock") in webhooks


def test_a_field_cleared_on_the_way_is_not_visited_again(monkeypatch):
    """A killed bug's path can go straight on to the next field and clear it too."""
    killed = []
    calls, _webhooks, _ = _run_requests(monkeypatch, REQUESTS[1:2], {"killMob": lambda *_args: killed.append(True)},
                                        macro_attributes={"hasMobRespawned": lambda *_args: not killed})
    assert [call[0] for call in calls] == ["killMob"]


def test_a_requested_bug_that_is_nowhere_yet_is_said(monkeypatch):
    calls, webhooks, _ = _run_requests(monkeypatch, REQUESTS[1:2], {}, macro_attributes={"hasMobRespawned": lambda *_args: False})
    assert calls == [] and ("Requested Task", "Ladybug is not back in any of its fields yet") in webhooks


def test_a_requested_task_without_hotbar_uses_left_is_refused(monkeypatch):
    calls, webhooks, _ = _run_requests(monkeypatch, REQUESTS[:1], {},
                                       macro_attributes={"hasRespawned": lambda _self, name, *_args: name != "wealth_clock"})
    assert calls == [] and any("no uses left" in text for _title, text in webhooks)


def test_field_alts_do_not_gather_the_boost_they_asked_for(monkeypatch):
    monkeypatch.setattr(macro_loop, "is_field_alt", lambda _settings: True)
    calls, _webhooks, _ = _run_requests(monkeypatch, [{"action": "task", "task": "collect_blue_booster"}],
                                        {"collect": lambda *_a: "pine tree"}, {"gather_boosted": True})
    assert calls == [("collect", "blue_booster")]


def test_a_request_hides_the_quest_watch_only_while_it_runs(monkeypatch):
    during = []

    def collect(self, *_args):
        during.append((self, self.questTaskWatchers, set(self.completedQuestWatchTasks)))

    _run_requests(monkeypatch, REQUESTS[:1], {"collect": collect})
    (macro, watchers, completed), = during
    assert watchers == {} and completed == set()
    assert macro.questTaskWatchers == {"planters": []} and macro.completedQuestWatchTasks == {"collect_wealth_clock"}


def test_stop_during_a_newer_request_does_not_go_back_to_the_first(monkeypatch):
    made, requests = [], queue.Queue()

    def newer(*_args):
        requests.put(REQUESTS[0])
        raise InterruptRequested(INTERRUPT_RUN_TASK)

    def stop(*_args):
        made[0].value = 0
        monkeypatch.setattr(macro_loop, "is_stopped", lambda: True)

    calls, _webhooks, _ = _run_requests(monkeypatch, REQUESTS[3:], {"gather": newer, "collect": stop}, made=made, requests=requests)
    assert calls == [("gather", "rose"), ("collect", "wealth_clock")]


def test_a_planter_collected_before_a_newer_request_still_loses_its_timer(monkeypatch):
    requests, collected = queue.Queue(), []

    def stump_tap_due(_self):  # one of the checks after a task
        if collected and requests.empty() and len(collected) == 1:
            collected.append("then")
            requests.put(REQUESTS[0])
            raise InterruptRequested(INTERRUPT_RUN_TASK)
        return False

    def collect_planter(_self, planter, _field):
        collected.append(planter)
        return True

    _calls, webhooks, _ = _run_requests(monkeypatch, [_collect("blue_clay")], {}, requests=requests, action=INTERRUPT_COLLECT_PLANTER,
                                        macro_attributes={"collectPlanter": collect_planter, "stumpTapDue": stump_tap_due})
    assert collected == ["blue_clay", "then"]
    assert any("cleared its timer" in text for _title, text in webhooks)


def test_an_inventory_search_is_done_while_alt_mode_waits_for_its_host(monkeypatch):
    commands, searched, passes = queue.Queue(), [], [0]

    def on_pass():
        passes[0] += 1
        if passes[0] == 2:
            commands.put({"action": "finditem", "item": "Cog"})
        if passes[0] > 3:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(
        monkeypatch, {**_booster_settings(), "macro_mode": "alt"}, {"on_pass": on_pass})
    import modules.macro as real_macro_module
    monkeypatch.setattr(real_macro_module.macro, "findItemReport", lambda _self, name: (searched.append(name), None), raising=False)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task, planterCommandQueue=commands)
    except _StopAfterPasses:
        pass  # the stub raised it to stop the loop once the passes under test have run
    assert searched == ["Cog"]


def test_a_request_is_refused_while_hopping_servers(monkeypatch):
    commands = queue.Queue()
    commands.put({"action": "task", "task": "collect_wealth_clock"})
    hopped = []

    def night_hop(self):
        if hopped:
            raise _StopAfterPasses()
        hopped.append(True)
        commands.put({"action": "task", "task": "collect_wealth_clock"})
        raise InterruptRequested(INTERRUPT_RUN_TASK)

    run, skip_task, status, update_gui, calls, webhooks = _make_stub_macro(
        monkeypatch, {**_booster_settings(), "macro_mode": "night"}, {})
    import modules.macro as real_macro_module
    monkeypatch.setattr(real_macro_module.macro, "nightHop", night_hop, raising=False)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task, planterCommandQueue=commands)
    except _StopAfterPasses:
        pass
    assert not [call for call in calls if call[0] == "collect"]
    assert ("Requested Task", "Collect Wealth Clock can't run in this macro mode") in webhooks


@pytest.mark.parametrize("settings, due, expected", [
    ({}, False, [("collect", "blue_booster"), ("gather", "rose")]),
    ({"walk_between_fields": False}, False, [("collect", "blue_booster"), ("reset", True), ("gather", "rose")]),
    ({}, True, [("collect", "blue_booster"), ("reset", True), ("gather", "rose")]),
])
def test_a_gather_after_a_booster_may_start_where_the_booster_is(monkeypatch, settings, due, expected):
    """collect() leaves a place there is a walk from, and only a gather can go on from it."""
    def collect(player, *_args):
        if player.setdat["walk_between_fields"]:
            player.location = "place red booster"
        type(player).canWalkOn = lambda self: self.setdat["walk_between_fields"]
        type(player).hasScheduledRejoinArrived = lambda self: due
        type(player).rejoin = lambda self, *_args: False
        return "rose"

    settings = {**_booster_settings(), "walk_between_fields": True, **settings}
    calls, _skip_task, _webhooks = _run_one_boost_pass(monkeypatch, settings, {"collect": collect})
    assert calls[:len(expected)] == expected


def test_a_booster_resets_as_before_when_the_backpack_is_too_full(monkeypatch):
    def collect(player, *_args):
        player.location = "place red booster"
        type(player).canWalkOn = lambda self: False
        return "rose"

    calls, _skip_task, _webhooks = _run_one_boost_pass(monkeypatch, _booster_settings(), {"collect": collect})
    assert calls[:3] == [("collect", "blue_booster"), ("reset", True), ("gather", "rose")]


@pytest.mark.parametrize("due", [False, True])
def test_a_trip_after_mondo_starts_at_the_hive(monkeypatch, due):
    def collect(player, *_args):
        type(player).hasMondoRespawned = lambda self: not visits
        type(player).collectMondoBuff = mondo
        return "rose"

    def mondo(player, mayStay=False):
        visits.append(mayStay)
        player.location = "place mondo"
        type(player).hasScheduledRejoinArrived = lambda self: due
        type(player).rejoin = lambda self, *_args: False

    visits = []
    calls, _skip_task, _webhooks = _run_one_boost_pass(monkeypatch, {**_booster_settings(), "mondo_buff": True}, {"collect": collect})
    assert visits == [True]
    assert calls[:3] == [("collect", "blue_booster"), ("reset", True)] + [("reset", True) if due else ("gather", "rose")]


def test_another_task_after_a_booster_starts_at_the_hive(monkeypatch):
    def collect(player, *_args):
        player.location = "place red booster"
        type(player).canWalkOn = lambda self: True
        type(player).pineTapDue = lambda self, _field: True
        type(player).tapField = lambda self, _field: player.keyboard.tapped(player.location)
        player.keyboard.tapped = starts.append
        return "pine tree"

    starts = []
    calls, _skip_task, _webhooks = _run_one_boost_pass(
        monkeypatch, {**_booster_settings(), "walk_between_fields": True}, {"collect": collect})
    assert starts == ["spawn"] and calls[1] == ("reset", True)


@pytest.mark.parametrize("due", [False, True])
def test_a_gather_that_mondo_interrupted_may_end_on_mountain_top(monkeypatch, due):
    """The next gather glides from there, unless something that starts at the hive comes first."""
    def gather(player, *_args):
        player.location = "place mondo"
        type(player).hasScheduledRejoinArrived = lambda self: due
        type(player).rejoin = lambda self, *_args: False
        _args[2][0] += 600.0

    calls, _skip_task, _webhooks = _run_one_boost_pass(
        monkeypatch, _booster_settings(), {"collect": lambda *_args: "pine tree", "gather": gather})
    first = calls.index(("gather", "pine tree"))
    assert calls[first + 1] == (("reset", True) if due else ("gather", "pine tree"))
