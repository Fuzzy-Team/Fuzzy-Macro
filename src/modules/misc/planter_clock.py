'''
Planter timers can be held while the macro is paused, stopped or closed.

Saved planter times are on the planter clock: the wall clock minus the seconds held so far, so
holding never rewrites a timer. With holding never turned on, it is the wall clock.

The macro process records when it was last running and whether holding was on. The gap since then
counts as held once, when it runs again, and until then readers add it on the fly.
'''
import json
import threading
import time

from modules.logging import terminal
import modules.misc.settingsManager as settingsManager
from modules.misc.macro_profile import fileLock

CLOCK_FILE = "planter_clock.json"
SETTING = "planter_timers_hold"
# Longer than a beat, so a running macro is never read as held
GRACE_SECONDS = 10
BEAT_SECONDS = 1
# The file is written less often than the run state is checked, still well inside the grace period
SAVE_SECONDS = 5
# Run states in which the macro isn't running: stopping, stopped, paused
IDLE_STATES = (0, 3, 6)
# What readers last got, for when the file can't be read
_lastHeld = 0.0


def _load():
    '''The saved clock. A missing or empty file is a new one; a file that can't be read raises,
    so that it is never saved over as zero.'''
    text = settingsManager.loadUserText(CLOCK_FILE)
    data = json.loads(text) if text.strip() else {}
    state = {"held": float(data.get("held", 0)), "seen": float(data.get("seen", 0))}
    if "hold" in data:
        state["hold"] = bool(data["hold"])
    return state


def _holding():
    try:
        return bool(settingsManager.loadSettings().get(SETTING))
    except Exception:
        return None


def _gap(state, now):
    '''Seconds since the macro last ran that should be held'''
    gap = now - state["seen"]
    if state["seen"] <= 0 or gap <= GRACE_SECONDS:
        return 0.0
    # holding as it was when the macro last ran; older files didn't save it
    hold = state["hold"] if "hold" in state else _holding()
    return gap if hold else 0.0


def heldSeconds():
    global _lastHeld
    try:
        state = _load()
    except Exception:
        return _lastHeld
    _lastHeld = state["held"] + _gap(state, time.time())
    return _lastHeld


def planterTime(wall=None):
    '''The planter clock now, or at a given wall time'''
    return (time.time() if wall is None else wall) - heldSeconds()


def beat(resumed):
    '''Record that the macro is running. resumed: it wasn't at the last beat, so settle the gap.'''
    # two macro processes can overlap for a moment
    with fileLock(settingsManager.getUserDataPath(CLOCK_FILE + ".lock"), timeout=1):
        state = _load()
        now = time.time()
        if resumed:
            state["held"] += _gap(state, now)
        state["seen"] = now
        hold = _holding()
        if hold is not None:
            state["hold"] = hold
        settingsManager.saveUserJson(CLOCK_FILE, state)


def start(run):
    '''Keep the clock for as long as the macro process lives'''
    wasRunning = False
    savedAt = 0.0
    lastError = None

    def tick():
        nonlocal wasRunning, savedAt, lastError
        try:
            running = run.value not in IDLE_STATES
        except Exception:
            return  # the app is shutting down
        # also write once on going idle, so the held time starts from when it stopped
        if (not running and not wasRunning) or (running and wasRunning and time.time() - savedAt < SAVE_SECONDS):
            return
        try:
            beat(resumed=running and not wasRunning)
            wasRunning = running
            savedAt = time.time()
            lastError = None
        except Exception as error:
            # tried again at the next beat, so only say it once
            if str(error) != lastError:
                terminal.warn(f"Could not update the planter clock: {error}")
                lastError = str(error)

    def loop():
        while True:
            time.sleep(BEAT_SECONDS)
            tick()

    # settle before the first task reads a timer
    tick()
    threading.Thread(target=loop, daemon=True, name="planter-clock").start()
