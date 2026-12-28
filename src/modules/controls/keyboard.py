from __future__ import annotations

from contextvars import ContextVar
import pyautogui as pag
from modules.screen import virtual_display
import sys
import threading
import time
from typing import TYPE_CHECKING
import modules.controls.sleep as sleepModule
from modules.controls.sleep import begin_walk_step, check_run_state, is_paused, is_stopped, raise_if_walk_blocked, wait_while_paused, walk_on_hold

if TYPE_CHECKING:
    from modules.submacros.hasteCompensation import HasteCompensationRevamped

#pydirectinput sends scancodes, which Roblox on Windows reads (pyautogui only sends virtual keys)
if sys.platform == "win32":
    import ctypes
    import pydirectinput as keys
    from modules.misc.appManager import robloxWindowGone
    keys.PAUSE = pag.PAUSE
    #pydirectinput's codes for Page Up and Page Down aren't real scan codes, so Roblox never saw them
    _PAGE_KEYS = {"pageup": (0x21, 0x49), "pagedown": (0x22, 0x51)} #virtual key, scan code
    def _pageKeys(send, up):
        def wrapper(key, *args, **kwargs):
            # The app takes up to 10 seconds to notice a closed Roblox, and until it restarts the macro the
            # presses would go to whatever window is in front. Releases still go through.
            if not up and robloxWindowGone():
                return False
            if key not in _PAGE_KEYS:
                return send(key, *args, **kwargs)
            ctypes.windll.user32.keybd_event(*_PAGE_KEYS[key], 0x1 | (0x2 if up else 0), 0) #extended key, key up
            if kwargs.get("_pause", True):
                time.sleep(keys.PAUSE)
            return True
        return wrapper
    keys.keyDown = _pageKeys(keys.keyDown, False)
    keys.keyUp = _pageKeys(keys.keyUp, True)
else:
    from modules.misc.appManager import useSessionEventTap
    useSessionEventTap()
    keys = pag

#keys currently held down through keyboard.keyDown, so a pause can let go of them and press them again
_held = []

#Shift presses that reached the game, so a cleanup after Stop knows whether there is one to undo
_shiftPresses = 0

def shiftPresses():
    return _shiftPresses

def _sendDown(k, pause):
    global _shiftPresses
    sent = keys.keyDown(k, _pause=pause)
    _shiftPresses += k == "shift"
    return sent

#walks re-plan the distance left this often, from the latest movespeed
WALK_TICK = 0.01
#the movespeed thread stops once no walk has asked for the speed for this long
SPEED_IDLE_SECONDS = 1
SPEED_POLL_SECONDS = 0.1


def _noteKeyChange(key):
    check = sleepModule.walkCheck  # another thread may clear it in between
    if check:
        check.keysChanged(key)


def _pausePoint(beforeResume=None):
    """Release the held keys, wait for resume, then press them again. beforeResume() runs just before the press.
    Returns the seconds spent paused so the caller can push its deadline back by that much."""
    start = time.perf_counter()
    held = list(_held)
    with walk_on_hold():
        for k in held:
            keys.keyUp(k, _pause=False)
        if not wait_while_paused():
            if beforeResume: beforeResume()
            # Stop can arrive during window validation on resume.
            if virtual_display.input_allowed("key") and not is_stopped():
                for k in list(_held): # as it is now, not as it was before the wait
                    _sendDown(k, False)
    return time.perf_counter() - start


def _holdFor(duration, until=None, walkStep=True):
    """Sleep while the keys stay held, pausing and stopping promptly. Time spent paused doesn't count.
    until() is checked every 10 ms and ends the wait early when it returns True.
    walkStep=False is for a key press, which can happen in the middle of a walk without being a step of it."""
    end = time.perf_counter() + duration
    if walkStep:
        begin_walk_step(duration)
    while True:
        stopped, paused = check_run_state()
        if stopped:
            return
        if paused or virtual_display.stalled():
            end += _pausePoint()
            continue  # Stop may have been requested while waiting; don't run until().
        raise_if_walk_blocked()
        if until and until():
            return
        remaining = end - time.perf_counter()
        if remaining <= 0:
            return
        time.sleep(min(WALK_TICK, remaining))


_dispatch = ContextVar("key_dispatch", default=None)

class HotbarDispatch:
    """Observe the first slot down on this thread, not a background press or a repeat on resume."""
    def __init__(self, key):
        self.key = key
        self.wallTime = self.activeTime = None

    def __enter__(self):
        self.token = _dispatch.set(self)
        return self

    def __exit__(self, *exc):
        _dispatch.reset(self.token)


class keyboard:
    def __init__(self, walkspeed, enableHasteCompensation, hasteCompensation: HasteCompensationRevamped):
        self.ws = walkspeed
        self.enableHasteCompensation = enableHasteCompensation
        self.hasteCompensation = hasteCompensation

        #latest movespeed, kept current by a background thread while walks are running
        self._speed = 0
        self._speedWanted = 0
        self._speedThread = None
        #studs the last distance walk still had to go: above 0 if it ended early, below 0 if it ran over
        self.walkLeft = 0

    def currentSpeed(self):
        """The movespeed from the buff bar. A background thread reads it while walks keep asking,
        so a walk never waits on a screen capture. The first call after a quiet spell reads it here.
        With haste compensation off it is the configured movespeed and nothing is captured."""
        if not self.enableHasteCompensation:
            return self.ws
        self._speedWanted = time.monotonic() + SPEED_IDLE_SECONDS
        if self._speedThread is None or not self._speedThread.is_alive():
            self._speed = self.hasteCompensation.getHaste()
            self._speedThread = threading.Thread(target=self._readSpeed, daemon=True)
            self._speedThread.start()
        return self._speed

    def _readSpeed(self):
        while time.monotonic() < self._speedWanted and not is_stopped():
            if is_paused():
                time.sleep(0.1)
                continue
            self._speed = self.hasteCompensation.getHaste()
            time.sleep(SPEED_POLL_SECONDS)

    def _walkDistance(self, distance, until=None, on_progress=None):
        """Keep the held keys down until distance (studs) is covered. Every 10 ms it takes the
        latest movespeed and works out what is left, so a speed change mid-walk changes how long
        the rest takes. A global Stop ends the walk and returns False.
        until() is checked on every tick and ends the walk early when it returns True.
        on_progress() gets the fraction walked so far after every tick and every pause.
        Returns False if until() ended it."""
        self.walkLeft = distance
        last = time.perf_counter()
        speed = self.currentSpeed()
        total = distance
        begin_walk_step(distance)
        while distance > 0:
            stopped, paused = check_run_state()
            if stopped:
                return False
            if paused or virtual_display.stalled():
                #a long pause ends the movespeed thread, so the next read waits on the screen: do that with the keys up
                last += _pausePoint(self.currentSpeed)
                if on_progress:
                    on_progress(1 - distance / total)
                continue
            raise_if_walk_blocked()
            if until and until():
                return False
            #a speed of zero would never get there
            if speed <= 0:
                break
            time.sleep(min(WALK_TICK, distance / speed))
            now = time.perf_counter()
            distance -= speed * (now - last)
            self.walkLeft = distance
            last = now
            if on_progress:
                on_progress(1 - distance / total)
            speed = self.currentSpeed()
        return True

    #duration is seconds at the base speed of 28
    def predictiveTimeWait(self, duration, until=None):
        return self._walkDistance(28 * duration, until)

    def walk(self, k, t, applyHaste=True, method='predictive', until=None):
        try:
            keyboard.keyDown(k, False)
            if applyHaste and self.enableHasteCompensation:
                if method == 'predictive':
                    self.predictiveTimeWait(t, until)
                else:
                    self.timeWait(t)  # Original method
            else:
                _holdFor(t * 28 / self.ws, until)
        finally:
            keyboard.keyUp(k, False)

    def multiWalk(self, keys, t, applyHaste=True, method='predictive'):
        try:
            for k in keys:
                keyboard.keyDown(k, False)

            if applyHaste and self.enableHasteCompensation:
                if method == 'predictive':
                    self.predictiveTimeWait(t)
                else:
                    self.timeWait(t)
            else:
                _holdFor(t * 28 / self.ws)
        finally:
            for k in keys:
                keyboard.keyUp(k, False)

    @staticmethod
    # press through the platform key backend (pyautogui on macOS, pydirectinput on Windows)
    def pagPress(k, allowed=None):
        if not virtual_display.input_allowed("key") or (allowed is not None and not allowed()):
            return False
        if allowed is None:
            keys.press(k)
        else:
            # keys.press adds about 0.3 s of pauses on Windows, which would stretch the caller's own spacing
            try:
                keys.keyDown(k, _pause=False)
                time.sleep(0.03)
            finally:
                keys.keyUp(k, _pause=False)
        return True
    @staticmethod
    def keyDown(k, pause = True, kind = "key"):
        if not virtual_display.input_allowed(kind):
            if is_paused() and k not in _held:
                _held.append(k) #resume presses it with the other held keys
                return
            return False
        keyboard._trackDown(k)
        return _sendDown(k, pause)

    @staticmethod
    def _trackDown(k):
        #for some reason, the function key is sometimes held down, causing it to open the dock or enable dictation
        if sys.platform == "darwin":
            keyboard.keyUp('fn', False)
        if k not in _held:
            _held.append(k)
            _noteKeyChange(k)

    @staticmethod
    def keyUp(k, pause = True):
        if k in _held:
            _held.remove(k)
            _noteKeyChange(k)
        keys.keyUp(k, _pause = pause)

    def press(self,key, delay = 0.02, cleanup = False, walkStep = False):
        """False if the key was not sent."""
        observer = _dispatch.get()
        kind = "cleanup" if cleanup else "key"
        try:
            if observer is not None and observer.key == key and observer.wallTime is None:
                # Revalidate after a pause rather than letting resume send an unobserved first down.
                while True:
                    allowed = virtual_display.input_allowed(kind)
                    if not is_paused():
                        break
                    if wait_while_paused():
                        return False
                if not allowed or is_stopped():
                    return False
                keyboard._trackDown(key)
                if is_stopped() or is_paused():
                    return False
                # PyAutoGUI returns None and can sleep after posting. Windows can decline explicitly.
                paused = sleepModule.paused_seconds()
                clock = sleepModule.pause_aware_time
                wall, active = clock.time(), clock.monotonic() - paused
                if keys.keyDown(key, _pause=False) is False:
                    return False
                observer.wallTime, observer.activeTime = wall, active
                sent = True
            else:
                sent = keyboard.keyDown(key, False, kind) is not False
            _holdFor(delay, walkStep=walkStep)
            return sent
        finally:
            keyboard.keyUp(key, False)

    def write(self, text, interval = 0.1):
        if virtual_display.input_allowed("key"):
            pag.typewrite(text, interval)
    def slowPress(self,k):
        if not virtual_display.input_allowed("key"):
            return
        keys.keyDown(k)
        time.sleep(0.08)
        keys.keyUp(k)

    def getMoveSpeed(self):
        movespeed = self.hasteCompensation.getHaste()
        return movespeed
    
    def timeWait(self, duration):

        baseSpeed = 28
        target_distance = baseSpeed * duration
        traveledDistance = 0
        maxTime = baseSpeed/24*duration

        st = time.perf_counter()
        prevTime = st
        prevSpeed = self.getMoveSpeed()

        while traveledDistance < target_distance and prevTime-st < maxTime:
            stopped, paused = check_run_state()
            if stopped:
                break
            if paused or virtual_display.stalled():
                elapsed = _pausePoint()
                st += elapsed
                prevTime += elapsed
                continue
            currentTime = time.perf_counter()
            speed = self.getMoveSpeed()

            delta_t = currentTime - prevTime

            # Apply trapezoidal integration to calculate traveled distance
            traveledDistance += ((prevSpeed + speed) / 2) * delta_t

            prevTime = currentTime
            prevSpeed = speed


    #wait the given seconds with the keys already held; a pause lets go of them and presses them again on resume
    def hold(self, seconds):
        _holdFor(seconds)

    #walk n tiles (4 studs each) with the keys already held, less a 1/8 stud head start
    def tileWait(self, n, hasteCap=0, until=None, *, on_progress=None):
        return self._walkDistance(n * 4 - 1 / 8, until, on_progress)

    def tileWalk(self, key, tiles, applyHaste = True):
        if applyHaste:
            try:
                self.keyDown(key, False)
                self.tileWait(tiles)
            finally:
                self.keyUp(key, False)
        else:
            self.press(key,(tiles/8.3)*28/self.ws, walkStep=True)

    def multiTileWalk(self, keys, tiles, applyHaste = True):
        key_list = list(keys)
        if tiles <= 0 or not key_list:
            return False

        try:
            for key in key_list:
                keyboard.keyDown(key, False)
            if applyHaste:
                self.tileWait(tiles)
            else:
                _holdFor((tiles / 8.3) * 28 / self.ws)
        finally:
            for key in reversed(key_list):
                keyboard.keyUp(key, False)
        return True

    #release all movement keys (wasd, space)
    @staticmethod
    def releaseMovement():
        keys = ["w","a","s","d","space"]
        for k in keys:
            keyboard.keyUp(k, False)
