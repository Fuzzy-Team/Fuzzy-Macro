"""Pauses a gather while another window is in front of Roblox, and resumes it afterwards."""
import threading
import time

from modules.controls.sleep import is_paused
from modules.misc import appManager

RUNNING = 2
PAUSED = 6
AWAY_SECONDS = 1 #a window that flashes up for a moment doesn't pause
POLL_SECONDS = 0.5
RETURN_SECONDS = 1 #how long to wait for Roblox to come to the front


def bringRobloxBack():
    """Put Roblox in front before a pause ends, so the first keys don't go to the window that was there."""
    try:
        appManager.openApp("Roblox")
        end = time.monotonic() + RETURN_SECONDS
        while appManager.robloxInFront() is False and time.monotonic() < end:
            time.sleep(0.1)
    except Exception as error:
        print(f"Could not bring Roblox to the front: {error}")


class FocusPause:
    """Decides when to pause and resume. It only resumes pauses it made itself."""

    def __init__(self, limitSeconds=0):
        self.limitSeconds = limitSeconds #0 waits for as long as it takes
        self.pausedAt = None
        self._awaySince = None
        self._armed = True

    def update(self, inFront, state, now):
        """inFront is None when Roblox is closed. Returns "pause", "back", "limit" or None."""
        if self.pausedAt is not None:
            if state != PAUSED: #resumed by the user, who may not have clicked Roblox yet
                self.pausedAt = self._awaySince = None
                self._armed = False
            elif inFront or inFront is None:
                self.pausedAt = self._awaySince = None
                return "back"
            elif self.limitSeconds > 0 and now - self.pausedAt >= self.limitSeconds:
                self.pausedAt = self._awaySince = None
                self._armed = False
                return "limit"
            return None
        if inFront:
            self._armed = True
        if inFront or inFront is None or state != RUNNING or not self._armed:
            self._awaySince = None
            return None
        if self._awaySince is None:
            self._awaySince = now
        if now - self._awaySince < AWAY_SECONDS:
            return None
        self.pausedAt = now
        return "pause"


class FocusPauseWatcher:
    """Runs FocusPause on a thread for one gather. run is the macro's shared run state."""

    def __init__(self, run, limitMinutes, notify, inFront=appManager.robloxInFront, bringBack=bringRobloxBack):
        self.run = run
        self.notify = notify
        self.limitMinutes = limitMinutes
        self._inFront = inFront
        self._bringBack = bringBack
        self._rule = FocusPause(limitMinutes * 60)
        self._lock = threading.Lock()
        self._stopped = threading.Event()

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _setRun(self, expected, value):
        """Change the run state unless something else, such as Stop, changed it first. The state has no lock shared
        with the app, so this looks again right before writing."""
        if self.run.value != expected:
            return False
        self.run.value = value
        is_paused() #notes when the pause starts or ends, so timers leave it out even while no one else is looking
        return True

    def _resumeInFront(self):
        if self.run.value != PAUSED:
            return False
        self._bringBack()
        return self._setRun(PAUSED, RUNNING)

    def stop(self):
        """End the watch. A pause it made ends too, because nothing else would resume it."""
        with self._lock:
            self._stopped.set()
            if self._rule.pausedAt is not None:
                self._resumeInFront() #ending a gather presses keys
            self._rule.pausedAt = None

    def _loop(self):
        while not self._stopped.wait(POLL_SECONDS):
            try:
                self.check(time.monotonic())
            except Exception as error:
                print(f"Could not check which window is in front: {error}")

    def check(self, now):
        inFront = self._inFront()
        with self._lock:
            if self._stopped.is_set():
                return
            action = self._rule.update(inFront, self.run.value, now)
            if action == "pause" and not self._setRun(RUNNING, PAUSED):
                self._rule.pausedAt = None
                return
            if action == "back" and not self._setRun(PAUSED, RUNNING):
                return
            if action == "limit" and not self._resumeInFront():
                return
        if action == "pause":
            limit = f", or after {self.limitMinutes:g} minutes" if self.limitMinutes > 0 else ""
            self.notify(f"Another window is in front of Roblox. Gathering continues when Roblox is back in front{limit}")
        elif action == "limit":
            self.notify(f"Roblox was not in front for {self.limitMinutes:g} minutes, so the macro brought it back")
