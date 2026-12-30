#custom sleep function with pause support
import contextlib
from collections import deque
from contextvars import ContextVar
import faulthandler
import os
import re
import time
import threading

# Module-level reference to the run state (multiprocessing.Value)
_run_state = None
_interrupt_action = None
_resume_callback = None
# The WalkCheck of the route being walked (modules/submacros/walk_check.py). It can end a walk by raising, from the
# keyboard's waits and from the sleeps a path makes while it holds keys down.
walkCheck = None
# Interrupt requests are only delivered while a task is running. The task runner
# arms them for its duration on every thread, so helper threads a task spawns
# (AFB's glitter/field pair, mob watchers) still abort with InterruptRequested and
# hand it back to the caller. Rejoining, startup and menu scanning stay disarmed,
# so an action requested there waits for the next task instead of raising inside a
# sleep that would kill the macro process.
_interruptLock = threading.Lock()
_interruptDepth = 0

INTERRUPT_NONE = 0
INTERRUPT_SKIP = 1
INTERRUPT_RESET = 2
INTERRUPT_AFB_REROLL = 3
INTERRUPT_COLLECT_PLANTER = 4
INTERRUPT_STICKER_SPROUT = 5
INTERRUPT_FIND_ITEM = 6
INTERRUPT_RUN_TASK = 7


def take_interrupt(slot, expected=None):
    """Consume a pending action, leaving a different, newer request in place."""
    if slot is None:
        return INTERRUPT_NONE
    if hasattr(slot, "take"):
        return slot.take(expected)
    # Plain, single-process callers may only provide a .value attribute.
    action = int(slot.value)
    if expected is not None and action != expected:
        return INTERRUPT_NONE
    if action != INTERRUPT_NONE:
        slot.value = INTERRUPT_NONE
    return action


# Arming applies to helper threads too, but only the task's own stack guarantees a reset.
interrupt_reset_owner = ContextVar("interrupt_reset_owner", default=None)


class InterruptRequested(Exception):
    def __init__(self, action):
        self.action = action
        self.returningFromGlitter = False
        self._consumed = False
        super().__init__(f"Interrupt requested: {action}")

    def consume(self, slot):
        # Gather re-raises the same exception. A second take could erase a new request of the same kind.
        if not self._consumed:
            take_interrupt(slot, self.action)
            self._consumed = True


_cleaning_interrupt = ContextVar("cleaning_interrupt", default=False)


@contextlib.contextmanager
def interrupt_cleanup(error, slot):
    """Don't let a sleep during gather cleanup replace the exception being handed to the runner."""
    if not isinstance(error, InterruptRequested):
        yield
        return
    error.consume(slot)
    previous = _cleaning_interrupt.get()
    _cleaning_interrupt.set(True)
    try:
        yield
    finally:
        _cleaning_interrupt.set(previous)


def begin_walk_step(amount):
    """Tell the walk check that a wait of this many seconds or studs starts with the keys now held."""
    check = walkCheck  # another thread may clear it in between
    if check:
        check.begin(amount)


def raise_if_walk_blocked():
    check = walkCheck
    if check:
        check.check()


@contextlib.contextmanager
def walk_on_hold():
    """The walk check doesn't count time in here. For waits that let go of the walking keys, until they are pressed again."""
    check = walkCheck
    if check:
        check.hold()
    try:
        yield
    finally:
        if check:
            check.release()


def set_run_state(run):
    """Set the shared run state for pause checking"""
    global _run_state
    _run_state = run


def set_interrupt_action(interrupt_action):
    """Set the shared interrupt action for task interruption checks."""
    global _interrupt_action
    _interrupt_action = interrupt_action


def set_resume_callback(callback):
    """Set a callback to run after a paused macro resumes."""
    global _resume_callback
    _resume_callback = callback


def arm_interrupts():
    """Deliver interrupt requests until the matching disarm_interrupts()."""
    global _interruptDepth
    with _interruptLock:
        _interruptDepth += 1


def disarm_interrupts():
    global _interruptDepth
    with _interruptLock:
        _interruptDepth = max(0, _interruptDepth - 1)


def interrupts_armed():
    return _interruptDepth > 0


def get_interrupt_action():
    if _interrupt_action is None:
        return INTERRUPT_NONE
    try:
        return int(_interrupt_action.value)
    except Exception:
        return INTERRUPT_NONE


def raise_if_interrupted():
    """Raise on a pending action, but only for a caller that armed interrupts."""
    if not interrupts_armed() or _cleaning_interrupt.get():
        return
    action = get_interrupt_action()
    if action != INTERRUPT_NONE:
        raise InterruptRequested(action)

# A screen capture, text read, window query or input event can hang inside macOS and never return.
# The macro's main thread checks pause/stop, takes screenshots or clicks at least every few seconds
# while it is healthy, and each of those calls heartbeat(). If HANG_SECS pass without one,
# faulthandler writes every thread's stack to HANG_FILE and exits with code 1, and the main app
# reports the crash and restarts the macro.
HANG_SECS = 180
HANG_FILE = "hang.txt"
_hangFile = None
_hangThread = None
_lastBeat = 0.0

def start_hang_watchdog(path):
    """Call once from the macro process's main thread. Only that thread's heartbeats count."""
    global _hangFile, _hangThread
    _hangFile = open(path, "w")
    _hangThread = threading.get_ident()

def hang_watchdog_started():
    """True only in the process where start_hang_watchdog() has run."""
    return _hangFile is not None

def heartbeat(anyThread=False):
    """Push the hang deadline back. Re-arms the timer at most once a second."""
    global _lastBeat
    if _hangFile is None or (not anyThread and threading.get_ident() != _hangThread):
        return
    now = time.monotonic()
    if now - _lastBeat >= 1:
        _lastBeat = now
        faulthandler.dump_traceback_later(HANG_SECS, exit=True, file=_hangFile)

def hang_exit(reason):
    """Write every thread's stack to HANG_FILE and exit with code 1, as the timer does. Does nothing
    outside the macro process."""
    if _hangFile is None:
        return
    _hangFile.write(reason + "\n")
    _hangFile.flush()
    faulthandler.dump_traceback(file=_hangFile)
    _hangFile.flush()
    os._exit(1)

def summarize_hang(trace, limit=1800):
    """Shrink a hang dump to fit a Discord message. faulthandler lists threads newest first and the
    main thread last, so the start of the dump is mostly idle timer threads. Threads waiting in a
    pause-aware sleep or an Event wait are left out; the stuck thread and the main thread stay."""
    header, *blocks = re.split(r"(?m)^(?=(?:Current thread|Thread) 0x)", trace.strip())
    if not blocks:
        return header[:limit]
    blocks = [re.sub(r'File "[^"]*/([^"/]+)"', r'File "\1"', b.strip()).split("\n") for b in blocks]
    idle = lambda frames: len(frames) > 1 and re.search(r'(sleep.py", line \d+ in (sleep|wait_while_paused|is_paused)|threading.py", line \d+ in wait)$', frames[1])
    kept = [b for b in blocks[:-1] if not idle(b)] + blocks[-1:]
    notes = [header.strip()]
    if len(kept) < len(blocks):
        notes.append(f"({len(blocks) - len(kept)} idle threads left out)")
    for frameCount in (12, 8, 5, 3):
        out = "\n".join(notes) + "\n\n" + "\n\n".join("\n".join(b[:frameCount + 1]) for b in kept)
        if len(out) <= limit:
            return out
    return out[:limit]

def pause_hang_watchdog():
    """Turn the timer off while the main thread waits on something with no time limit, such as a
    dialog or a model download. The next heartbeat turns it back on."""
    global _lastBeat
    if _hangFile is None or threading.get_ident() != _hangThread:
        return
    faulthandler.cancel_dump_traceback_later()
    _lastBeat = 0.0

# Total seconds spent paused. Every pause loop checks the state about every 0.1s, so the start
# and end of a pause are seen whichever loop is waiting, and overlapping waiters count once.
_pausedTotal = 0.0
_pausedSince = None
_pauses = deque(maxlen=64)  # finished pauses as (start, end) on time.monotonic()
_pauseLock = threading.Lock()

def check_run_state():
    """Return (stopped, paused) with one proxy read on steady-state ticks."""
    global _pausedTotal, _pausedSince
    state = _run_state.value if _run_state is not None else None
    paused = state == 6
    # while paused every thread waits on purpose, even a main thread joining a worker,
    # so any thread's check keeps the macro alive
    heartbeat(anyThread=paused)
    if paused != (_pausedSince is not None):
        with _pauseLock:
            # another thread may have recorded a newer change while this one waited
            state = _run_state.value if _run_state is not None else None
            paused = state == 6
            now = time.monotonic()
            if paused and _pausedSince is None:
                _pausedSince = now
            elif not paused and _pausedSince is not None:
                _pausedTotal += now - _pausedSince
                _pauses.append((_pausedSince, now))
                _pausedSince = None
    return state == 0, paused

def is_paused():
    """Check if macro is currently paused (state 6)"""
    _, paused = check_run_state()
    return paused

def paused_seconds():
    """Seconds spent paused so far, including a pause still going. Take two readings and subtract
    to get the time paused in between, so timers can leave pauses out."""
    is_paused()
    with _pauseLock:
        return _pausedTotal + (time.monotonic() - _pausedSince if _pausedSince is not None else 0)

def pauses_since(start):
    """Pauses that reach past start (a time.monotonic() value), including one still going."""
    is_paused()
    with _pauseLock:
        spans = [span for span in _pauses if span[1] > start]
        if _pausedSince is not None:
            spans.append((_pausedSince, time.monotonic()))
        return spans

def is_stopped():
    """Check if macro stop was requested (state 0)"""
    heartbeat()
    if _run_state is None:
        return False
    return _run_state.value == 0

def wait_while_paused():
    """Wait while the macro is paused, return True if stop was requested"""
    stopped, paused = check_run_state()
    if stopped or not paused:
        return stopped
    with walk_on_hold():
        while paused:
            time.sleep(0.1)
            stopped, paused = check_run_state()
            if stopped:
                return True
        # The resume callback redetects the Roblox window and can toggle fullscreen, so it runs on
        # the main thread only. Every waiting thread used to run it, so one pause redetected the
        # window once per waiter.
        on_main_thread = threading.current_thread() is threading.main_thread()
        if _resume_callback is not None and on_main_thread:
            if is_stopped():
                return True
            try:
                _resume_callback()
            except Exception:
                pass
            return is_stopped()
    return False

def sleep(duration, get_now=time.perf_counter):
    """Pause-aware sleep function"""
    if duration <= 0:
        return

    raise_if_interrupted()

    if wait_while_paused():
        return  # Stop was requested

    begin_walk_step(duration)
    now = get_now()
    end = now + duration
    while now < end:
        raise_if_interrupted()
        stopped, paused = check_run_state()
        if stopped:
            return
        if paused and wait_while_paused():
            return
        raise_if_walk_blocked()

        remaining = end - now
        chunk = min(0.05, remaining)
        if chunk > 0:
            time.sleep(chunk)
        now = get_now()

# Kept for custom patterns that import it by name
pauseable_sleep = sleep


class _PauseAwareTimeModule:
    """The time module, but sleep() respects pause and interrupt state."""

    def __init__(self, time_module):
        self._time = time_module

    def sleep(self, duration):
        if threading.current_thread() is not threading.main_thread():
            end = time.perf_counter() + max(0, duration)
            begin_walk_step(duration)
            while True:
                stopped, paused = check_run_state()
                if paused:
                    with walk_on_hold():
                        time.sleep(0.1)
                    continue
                remaining = end - time.perf_counter()
                if remaining <= 0 or stopped:
                    return
                raise_if_walk_blocked()
                time.sleep(min(0.05, remaining))
        return sleep(duration)

    def __getattr__(self, name):
        return getattr(self._time, name)


pause_aware_time = _PauseAwareTimeModule(time)
