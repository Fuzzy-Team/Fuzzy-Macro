from threading import Event, Lock, Thread
from types import SimpleNamespace
from unittest import mock

import modules.macro_loop as macro_loop
from modules.controls.sleep import (
    INTERRUPT_COLLECT_PLANTER,
    INTERRUPT_NONE,
    INTERRUPT_RESET,
    INTERRUPT_SKIP,
    InterruptRequested,
)


class _StopAfterPasses(Exception):
    pass


def _make_stub_macro(monkeypatch, settings, task_hooks, skip_task=None):
    """Run _run_macro's real task dispatcher against stubbed macro methods."""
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
            self.AFBLIMIT = True
            self.AFBglitter = False
            self.cAFBglitter = False
            self.cAFBDice = False
            self.failed = False
            self.mondoHopped = False
            self.questObservations = {}
            self.questGatherInterruptMobs = {}
            self.questTaskWatchers = {}
            self.deferredQuestObjectives = set()
            self.completedQuestWatchTasks = set()
            self.completedQuestWatchObjectives = set()
            self.manualQuestNotices = {}
            self.keyboard = mock.Mock()
            self.logger = mock.Mock()
            self.logger.webhook.side_effect = lambda title, desc="", *_a, **_k: webhooks.append((title, desc))

        def start(self):
            pass

        def checkAndReloadSettings(self):
            return False

        def clear_task_status(self):
            pass

        def set_task_status(self, *_args, **_kwargs):
            pass

        def clearBlockingPopups(self):
            pass

        def reset(self, convert=True):
            calls.append(("reset", convert))
            if "reset" in task_hooks:
                return task_hooks["reset"](self, skip_task, clock, calls)
            return None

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

        def hasMondoRespawned(self):
            return False

        def stumpTapDue(self):
            return False

        def hasScheduledRejoinArrived(self):
            return False

        def confirmNight(self):
            return True

        def closeQuestMenu(self):
            pass

        def finishQuestTaskWatch(self, *_args, **_kwargs):
            return False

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


def _run_one_boost_pass(monkeypatch, settings, hooks, skip_task=None, skip_lock=None):
    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    hooks = {**hooks, "on_pass": on_pass}
    run, skip_task, status, update_gui, calls, webhooks = _make_stub_macro(monkeypatch, settings, hooks, skip_task)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task, skipLock=skip_lock)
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


def test_late_skip_without_checkpoint_in_priority_tail_keeps_boost_running(monkeypatch):
    gather_count = [0]

    def gather(self, _field, _skip_task, clock, _calls):
        gather_count[0] += 1
        clock[0] += 500.0
        self.night = gather_count[0] == 1
        return True

    def stinger_hunt(self, skip_task, _clock, _calls):
        # /skip arrives after the last interrupt checkpoint of the priority tail.
        self.night = False
        skip_task.value = INTERRUPT_SKIP

    calls, skip_task, _webhooks = _run_one_boost_pass(
        monkeypatch,
        _booster_settings(stinger_hunt=True),
        {"collect": lambda *_a: "pine tree", "gather": gather, "stingerHunt": stinger_hunt},
    )
    assert [c for c in calls if c[0] == "gather"] == [("gather", "pine tree"), ("gather", "pine tree")]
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


class _WriterWaitsForRelease:
    """Stands in for the shared lock while the cleanup holds it: a writer that arrives then runs when
    it is released, as the Discord writer's blocking acquire does with the real lock."""

    def __init__(self):
        self.pending = []

    def acquire(self, blocking=True):
        return True

    def release(self):
        writes, self.pending = self.pending, []
        for write in writes:
            write()


class _ResetLandsAfterTheSkipRead:
    """A skipTask whose Discord writer sends a Reset right after the cleanup reads a finished Skip.
    With the shared lock the write waits for its release; without one it lands between the read and the clear."""

    def __init__(self, lock):
        self._value = INTERRUPT_NONE
        self._lock = lock
        self._armed = False

    @property
    def value(self):
        read = self._value
        if self._armed:
            self._armed = False
            if self._lock is None:
                self._value = INTERRUPT_RESET
            else:
                self._lock.pending.append(lambda: setattr(self, "_value", INTERRUPT_RESET))
        return read

    @value.setter
    def value(self, action):
        self._armed = action == INTERRUPT_SKIP
        self._value = action


def _late_skip_in_gather(self, _field, skip_task, clock, _calls):
    clock[0] += 500.0
    self.night = False
    skip_task.value = INTERRUPT_SKIP  # /skip arrives after the task's last checkpoint
    return True


def test_late_skip_clear_under_the_shared_lock_keeps_a_reset_written_in_between(monkeypatch):
    skip_task = _ResetLandsAfterTheSkipRead(_WriterWaitsForRelease())
    _calls, skip_task, webhooks = _run_one_boost_pass(
        monkeypatch, _booster_settings(), {"collect": lambda *_a: "pine tree", "gather": _late_skip_in_gather},
        skip_task=skip_task, skip_lock=skip_task._lock,
    )
    assert any(title == "Task Skipped" and "Ignored late skip" in desc for title, desc in webhooks)
    # The Reset that arrived during the cleanup was handled instead of being erased by it.
    assert any(title == "Task Reset" for title, _desc in webhooks)


def test_without_the_shared_lock_the_reset_written_in_between_is_lost(monkeypatch):
    """The race the lock closes: the cleanup's clear erases a Reset written right after its read."""
    skip_task = _ResetLandsAfterTheSkipRead(None)
    _calls, skip_task, webhooks = _run_one_boost_pass(
        monkeypatch, _booster_settings(), {"collect": lambda *_a: "pine tree", "gather": _late_skip_in_gather},
        skip_task=skip_task,
    )
    assert any(title == "Task Skipped" and "Ignored late skip" in desc for title, desc in webhooks)
    assert not any(title == "Task Reset" for title, _desc in webhooks)


def test_interrupt_slot_lock_works_with_real_locks_and_never_waits_forever(monkeypatch):
    """The cleanup's lock must hold back a writer with a plain lock and with a multiprocessing manager
    lock (what app.py passes), run as before without one, and not hang on a lock held elsewhere."""
    import time as real_time
    from multiprocessing import Manager

    from modules.controls.sleep import interrupt_slot_lock

    with interrupt_slot_lock(None):
        pass  # no lock: the body simply runs

    # The manager's socket is created by its own process under TMPDIR, which can be too long for a socket path.
    monkeypatch.setenv("TMPDIR", "/tmp")
    manager = Manager()
    for lock in (Lock(), manager.Lock()):
        with interrupt_slot_lock(lock):
            assert lock.acquire(False) is False  # held for the body
        assert lock.acquire(False) is True       # and released afterwards
        lock.release()
        # A writer that holds the lock is waited for until it releases, not skipped.
        acquired = Event()
        release = Event()
        entered = Event()

        def hold():
            with lock:
                acquired.set()
                release.wait(5)

        def waiter():
            with interrupt_slot_lock(lock, wait=5):
                entered.set()

        holder = Thread(target=hold)
        wait_thread = Thread(target=waiter)
        holder.start()
        try:
            assert acquired.wait(5)
            wait_thread.start()
            # With the holder pinned, the waiter must stay blocked until release.
            assert not entered.wait(0.05)
            release.set()
            assert entered.wait(5)
        finally:
            release.set()
            holder.join(5)
            wait_thread.join(5)
    # A lock whose holder never releases (its process died inside the cleanup) is not waited on forever.
    stuck = Lock()
    stuck.acquire()
    started = real_time.monotonic()
    with interrupt_slot_lock(stuck, wait=0.05):
        pass
    assert real_time.monotonic() - started < 2
    stuck.release()
    manager.shutdown()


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
