"""Pauses a gather while another window is in front of Roblox, and resumes it afterwards."""
import math
import threading
import time

from modules.controls.sleep import is_paused
from modules.logging import terminal
from modules.misc import appManager

RUNNING = 2
PAUSED = 6
AWAY_SECONDS = 1 #a window that flashes up for a moment doesn't pause
POLL_SECONDS = 0.5
BRING_SECONDS = 5 #how often to try to put Roblox in front. Windows can refuse while someone is typing
UNKNOWN = "unknown" #the windows could not be read


def bringRobloxBack():
    appManager.openApp("Roblox")


class FocusPause:
    """Decides when to pause and resume. It only resumes pauses it made itself."""

    def __init__(self, limitSeconds=0):
        self.limitSeconds = limitSeconds #0 waits for as long as it takes
        self.pausedAt = None
        self.bringAt = None
        self._awaySince = None
        self._armed = True

    def update(self, inFront, state, now):
        """inFront is None when Roblox is closed. Returns "pause", "back", "bring" or None. UNKNOWN never pauses or
        ends a pause, but a resume by hand is still noticed. After the limit it asks for Roblox to be brought to the
        front, and the pause ends once it is there, so no key goes to another window."""
        if self.pausedAt is not None:
            if state != PAUSED: #resumed by the user, who may not have clicked Roblox yet
                self.pausedAt = self._awaySince = None
                self._armed = False
            elif inFront is UNKNOWN:
                return None
            elif inFront or inFront is None:
                self.pausedAt = self._awaySince = None
                return "back"
            elif now >= self.bringAt:
                self.bringAt = now + BRING_SECONDS
                return "bring"
            return None
        if inFront is UNKNOWN: #the time away starts over, because nothing shows Roblox was away all along
            self._awaySince = None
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
        self.bringAt = now + self.limitSeconds if self.limitSeconds > 0 else math.inf
        return "pause"


class FocusPauseWatcher:
    """Runs FocusPause on a thread for one gather. run is the macro's shared run state."""

    def __init__(self, run, limitMinutes, notify, inFront=appManager.robloxInFront, bringBack=bringRobloxBack):
        self.run = run
        self.notify = notify
        self.limitMinutes = limitMinutes
        self._limitText = f"{limitMinutes:g} minute{'' if limitMinutes == 1 else 's'}"
        self._inFront = inFront
        self._bringBack = bringBack
        self._rule = FocusPause(limitMinutes * 60)
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._noticed = False #whether this pause's limit was reported
        self._unreadable = False #whether the last look failed, so a run of failures is printed once

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _look(self):
        try:
            inFront = self._inFront()
        except Exception as error:
            if not self._unreadable:
                terminal.warn(f"Could not check which window is in front: {error}", every=0)  # _unreadable limits it
            self._unreadable = True
            return UNKNOWN
        self._unreadable = False
        return inFront

    def _setRun(self, expected, value):
        """Change the run state unless something else, such as Stop, changed it first. The state has no lock shared
        with the app, so this looks again right before writing."""
        if self.run.value != expected:
            return False
        self.run.value = value
        is_paused() #notes when the pause starts or ends, so timers leave it out even while no one else is looking
        return True

    def stop(self):
        """End the watch. If the gather ends during a pause it made, the pause goes on here under the same rules, because
        ending a gather presses keys. It ends once Roblox is in front or closed, or with Stop or a resume by hand."""
        with self._lock:
            self._stopped.set()
            paused, self._rule.pausedAt = self._rule.pausedAt is not None, None
        if not paused:
            return
        bringAt = self._rule.bringAt
        while self.run.value == PAUSED:
            is_paused() #shows the hang check that the macro is only waiting
            inFront = self._look()
            if inFront is not UNKNOWN and inFront is not False:
                self._setRun(PAUSED, RUNNING)
                return
            try:
                if inFront is False and time.monotonic() >= bringAt and self.run.value == PAUSED: #Stop can arrive while the windows are read
                    bringAt = time.monotonic() + BRING_SECONDS
                    self._bringBack()
            except Exception as error:
                terminal.warn(f"Could not bring Roblox to the front: {error}")
            time.sleep(POLL_SECONDS)

    def _loop(self):
        while not self._stopped.wait(POLL_SECONDS):
            try:
                self.check(time.monotonic())
            except Exception as error:
                terminal.warn(f"The check for another window in front of Roblox failed: {error}")

    def check(self, now):
        inFront = self._look()
        with self._lock:
            if self._stopped.is_set():
                return
            action = self._rule.update(inFront, self.run.value, now)
            if action == "pause" and not self._setRun(RUNNING, PAUSED):
                self._rule.pausedAt = None
                return
            if action == "back" and not self._setRun(PAUSED, RUNNING):
                return
        if action == "pause":
            self._noticed = False
            limit = f", and the macro brings it back after {self._limitText}" if self.limitMinutes > 0 else ""
            self.notify(f"Another window is in front of Roblox. Gathering continues when Roblox is back in front{limit}")
        elif action == "bring":
            if not self._noticed:
                self._noticed = True
                self.notify(f"Roblox was not in front for {self._limitText}, so the macro is bringing it back")
            if self.run.value == PAUSED and not self._stopped.is_set(): #either can change while the message is sent
                self._bringBack()
