'''
Planter timers can be held while the macro is paused, stopped or closed.

Saved planter times are on the planter clock: the wall clock minus the seconds held so far, so
holding never rewrites a timer. With holding never turned on, it is the wall clock.

The macro process records when it was last running. The gap since then counts as held once, when
it runs again, and until then readers add it on the fly.
'''
import threading
import time

import modules.misc.settingsManager as settingsManager

CLOCK_FILE = "planter_clock.json"
SETTING = "planter_timers_hold"
# Longer than a beat, so a running macro is never read as held
GRACE_SECONDS = 10
BEAT_SECONDS = 1
# Run states in which the macro isn't running: stopping, stopped, paused
IDLE_STATES = (0, 3, 6)


def _load():
    try:
        data = settingsManager.loadUserJson(CLOCK_FILE)
        return {"held": float(data.get("held", 0)), "seen": float(data.get("seen", 0))}
    except Exception:
        return {"held": 0.0, "seen": 0.0}


def _gap(state, now):
    '''Seconds since the macro last ran that should be held'''
    gap = now - state["seen"]
    if state["seen"] <= 0 or gap <= GRACE_SECONDS:
        return 0.0
    try:
        return gap if settingsManager.loadSettings().get(SETTING) else 0.0
    except Exception:
        return 0.0


def heldSeconds():
    state = _load()
    return state["held"] + _gap(state, time.time())


def planterTime(wall=None):
    '''The planter clock now, or at a given wall time'''
    return (time.time() if wall is None else wall) - heldSeconds()


def beat(resumed):
    '''Record that the macro is running. resumed: it wasn't at the last beat, so settle the gap.'''
    state = _load()
    now = time.time()
    if resumed:
        state["held"] += _gap(state, now)
    state["seen"] = now
    settingsManager.saveUserJson(CLOCK_FILE, state)


def start(run):
    '''Keep the clock for as long as the macro process lives'''
    wasRunning = False

    def tick():
        nonlocal wasRunning
        try:
            running = run.value not in IDLE_STATES
        except Exception:
            return  # the app is shutting down
        if not running:
            wasRunning = False
            return
        try:
            beat(resumed=not wasRunning)
            wasRunning = True
        except Exception as error:
            print(f"Could not update the planter clock: {error}")

    def loop():
        while True:
            time.sleep(BEAT_SECONDS)
            tick()

    # settle before the first task reads a timer
    tick()
    threading.Thread(target=loop, daemon=True, name="planter-clock").start()
