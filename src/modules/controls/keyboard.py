from __future__ import annotations

from contextlib import contextmanager, suppress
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
    from modules.misc.appManager import robloxTakesText, robloxWindowGone
    keys.PAUSE = pag.PAUSE
    #On a Mac every key event costs a 0.01 second wait in pyautogui, and each sleep runs a few milliseconds over. The
    #paths are timed there, so without this the glider opens too early after the cannon. Before Python 3.11, sleeps on
    #Windows round up to the next multiple of about 0.016 seconds, which makes up for most of it on most paths.
    KEY_CATCH_UP = 0.015 if sys.version_info >= (3, 11) else 0
    #pydirectinput's codes for Page Up and Page Down aren't real scan codes, so Roblox never saw them
    _PAGE_KEYS = {"pageup": (0x21, 0x49), "pagedown": (0x22, 0x51)} #virtual key, scan code
    def _pageKeys(send, up):
        def wrapper(key, *args, **kwargs):
            # The app takes up to 10 seconds to notice a closed Roblox, and until it restarts the macro the
            # presses would go to whatever window is in front. Releases still go through.
            if not up and robloxWindowGone():
                return False
            if key not in _PAGE_KEYS:
                sent = send(key, *args, **kwargs)
                time.sleep(KEY_CATCH_UP)
                return sent
            ctypes.windll.user32.keybd_event(*_PAGE_KEYS[key], 0x1 | (0x2 if up else 0), 0) #extended key, key up
            time.sleep(KEY_CATCH_UP)
            if kwargs.get("_pause", True):
                time.sleep(keys.PAUSE)
            return True
        return wrapper
    keys.keyDown = _pageKeys(keys.keyDown, False)
    keys.keyUp = _pageKeys(keys.keyUp, True)
elif sys.platform == "darwin":
    from modules.misc.appManager import robloxTakesText, useSessionEventTap
    useSessionEventTap()
    keys = pag
else:
    from modules.misc.appManager import robloxTakesText
    keys = pag
if sys.platform.startswith("linux"):
    from modules.controls import linux_input

_keyWatcher = None
_watchedKeys = None

def watchKeys(note):
    """Call note(key, down) for every key this process sends from now on."""
    global _keyWatcher, _watchedKeys
    _keyWatcher = note
    if _watchedKeys is keys:
        return
    _watchedKeys = keys
    def watched(send, downs):
        def wrapper(*args, **kwargs):
            result = send(*args, **kwargs)
            watcher = _keyWatcher
            key = args[0] if args else kwargs.get("key", kwargs.get("keys"))
            if watcher is not None and result is not False and key is not None and key != "fn": #let go of before every key on a Mac
                try:
                    for down in downs:
                        watcher(key, down)
                except Exception:
                    pass
            return result
        return wrapper
    keys.keyDown = watched(keys.keyDown, (True,))
    keys.keyUp = watched(keys.keyUp, (False,))
    if sys.platform == "darwin": #pydirectinput's press goes through the two above; pyautogui calls _keyDown/_keyUp directly
        keys.press = watched(keys.press, (True, False))

class _Hold(str):
    """The name of a key and the thread that holds it. down is False while a pause has let go of it."""
    def __new__(cls, key, down=True):
        hold = super().__new__(cls, key)
        hold.owner = threading.current_thread()
        hold.down = down
        return hold

#keys held through keyboard.keyDown, so a pause can let go of them and press them again
_held = []
#a key released by another thread must not go down again after that
_heldLock = threading.RLock()

#the thread typing into a text box in the game, where every other key would land as text
_typingThread = None

@contextmanager
def typing_text():
    """Keep the keys of other threads waiting while this one types into a text box. Gives False, and
    holds nothing back, while any key is down: a walk would type its key and stop moving."""
    global _typingThread
    if _typingThread is threading.current_thread(): # already held further out
        yield True
        return
    end = time.monotonic() + 0.3 # long enough for a tap to finish
    while True:
        with _heldLock:
            allowed = not _held and _typingThread is None
            if allowed:
                _typingThread = threading.current_thread()
        if allowed or time.monotonic() >= end:
            break
        time.sleep(0.01)
    try:
        yield allowed
    finally:
        if allowed:
            _typingThread = None

def _waitForTyping(cleanup=False):
    """False when a Stop came during the wait, so the key must not be sent. A cleanup key still goes, once the text is done."""
    waited = 0
    while _typingThread not in (None, threading.current_thread()):
        if is_stopped() and (not cleanup or waited >= 2):
            return False
        time.sleep(0.01)
        waited += 0.01
    return not waited or cleanup or not is_stopped()

def _releaseEach(sender, combo):
    """Release the keys of a shortcut, last one first. One that fails must not leave Ctrl or Command held."""
    error = None
    for key in reversed(combo):
        try:
            sender.keyUp(key, _pause=False)
        except Exception as e:
            error = error or e
    if error:
        raise error

class _Withheld(threading.local):
    """Keys the display kept from this thread's move: refused before they went down, or dropped at a pause
    point. The waits that follow must not spend the move's time or distance on them until they are released."""
    def __init__(self):
        self.keys = set()

_withheld = _Withheld()

#Shift presses that reached the game, so a cleanup after Stop knows whether there is one to undo
_shiftPresses = 0

def shiftPresses():
    return _shiftPresses

def _sendDown(k, pause):
    global _shiftPresses
    keys.keyDown(k, _pause=pause)
    _shiftPresses += k == "shift"

#walks re-plan the distance left this often, from the latest movespeed
WALK_TICK = 0.01
#the movespeed thread stops once no walk has asked for the speed for this long
SPEED_IDLE_SECONDS = 1
SPEED_POLL_SECONDS = 0.1
#what a move that lost a key to the display waits, so a caller that repeats the move cannot turn the
#refusal into a spin on the display's checks
REFUSED_SETTLE_SECONDS = 0.25
MOVE_KEYS = ("w", "a", "s", "d", "space")


def _ownHolds():
    """The keys this thread holds. Its pauses and refusals leave the keys of other threads alone."""
    return [hold for hold in list(_held) if hold.owner is threading.current_thread()]


def _refused(remaining, key=None):
    """True when the display kept a key of this thread's move from the game, so the move must not be charged
    any more time or distance. remaining is what the wait still had to go, in seconds.
    With key, only that key counts: a press in the middle of a walk is not the walk."""
    if not (key in _withheld.keys if key else _withheld.keys):
        return False
    raise_if_walk_blocked()
    if not key:
        #the rest of the move would walk another way
        _dropKeys(MOVE_KEYS)
    end = time.perf_counter() + min(REFUSED_SETTLE_SECONDS, remaining)
    while not is_stopped():
        left = end - time.perf_counter()
        if left <= 0:
            break
        time.sleep(min(WALK_TICK, left))
    return True


def _dropKeys(names=None):
    """Give up on this thread's held keys, or only on those in names. The move that asked for them ends."""
    with _heldLock:
        for k in _ownHolds():
            if names is None or k in names:
                _held.remove(k)
                _withheld.keys.add(k)
                _noteKeyChange(k)
                if k.down:
                    keys.keyUp(k, _pause=False)


def _lifted():
    """True when a key this thread holds is still up because of a pause that is over by now."""
    return any(not k.down for k in _ownHolds())


def _noteKeyChange(key):
    check = sleepModule.walkCheck  # another thread may clear it in between
    if check:
        check.keysChanged(key)


def _pausePoint(beforeResume=None):
    """Release the held keys, wait for resume, then press them again. beforeResume() runs just before the press.
    Returns the seconds spent paused so the caller can push its deadline back by that much."""
    start = time.perf_counter()
    with walk_on_hold():
        with _heldLock:
            for k in _ownHolds():
                k.down = False
                keys.keyUp(k, _pause=False)
        allowed = False
        if not wait_while_paused():
            if beforeResume: beforeResume()
            # Stop can arrive during window validation on resume.
            allowed = virtual_display.input_allowed("key") and not is_stopped()
        if allowed:
            with _heldLock:
                for k in _ownHolds(): # as it is now, not as it was before the wait
                    k.down = True
                    _sendDown(k, False)
        elif not is_paused(): # paused again: the next tick waits that out too
            _dropKeys()
    return time.perf_counter() - start


def _holdFor(duration, until=None, walkStep=True, key=None):
    """Sleep while the keys stay held, pausing and stopping promptly. Time spent paused doesn't count,
    nor does a move that lost a key to the display, which ends early.
    until() is checked every 10 ms and ends the wait early when it returns True.
    walkStep=False is for a key press, which can happen in the middle of a walk without being a step of it.
    key is the one key a press waits on. Returns True only when the whole duration was held."""
    end = time.perf_counter() + duration
    if walkStep:
        begin_walk_step(duration)
    while True:
        stopped, paused = check_run_state()
        if stopped:
            return False
        if _refused(end - time.perf_counter(), key):
            return False
        if paused or virtual_display.stalled() or _lifted():
            end += _pausePoint()
            continue  # Stop may have been requested while waiting; don't run until().
        raise_if_walk_blocked()
        if until and until():
            return False
        remaining = end - time.perf_counter()
        if remaining <= 0:
            return True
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
            time.sleep(SPEED_POLL_SECONDS)
            if time.monotonic() >= self._speedWanted or is_stopped():
                break
            if is_paused():
                continue
            self._speed = self.hasteCompensation.getHaste()

    def _walkDistance(self, distance, until=None, on_progress=None):
        """Keep the held keys down until distance (studs) is covered. Every 10 ms it takes the
        latest movespeed and works out what is left, so a speed change mid-walk changes how long
        the rest takes. A global Stop ends the walk and returns False.
        until() is checked on every tick and ends the walk early when it returns True.
        on_progress() gets the fraction walked so far after every tick and every pause.
        Returns False if until() ended it, or if the display kept a key of the walk from the game,
        which leaves walkLeft at the distance it still had to go."""
        self.walkLeft = distance
        last = time.perf_counter()
        speed = self.currentSpeed()
        total = distance
        begin_walk_step(distance)
        while distance > 0:
            stopped, paused = check_run_state()
            if stopped:
                return False
            if _refused(distance / speed if speed > 0 else REFUSED_SETTLE_SECONDS):
                return False
            if paused or virtual_display.stalled() or _lifted():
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

    #the walks return False if they ended before the whole time or distance was walked
    def walk(self, k, t, applyHaste=True, method='predictive', until=None):
        try:
            keyboard.keyDown(k, False)
            if applyHaste and self.enableHasteCompensation:
                if method == 'predictive':
                    return self.predictiveTimeWait(t, until)
                return self.timeWait(t)  # Original method
            return _holdFor(t * 28 / self.ws, until)
        finally:
            keyboard.keyUp(k, False)

    def multiWalk(self, keys, t, applyHaste=True, method='predictive'):
        try:
            for k in keys:
                keyboard.keyDown(k, False)

            if applyHaste and self.enableHasteCompensation:
                if method == 'predictive':
                    return self.predictiveTimeWait(t)
                return self.timeWait(t)
            return _holdFor(t * 28 / self.ws)
        finally:
            for k in keys:
                keyboard.keyUp(k, False)

    @staticmethod
    # press through the platform key backend (pyautogui on macOS and Linux, pydirectinput on Windows)
    def pagPress(k, allowed=None, kind="key"):
        if not _waitForTyping():
            return False
        if not virtual_display.input_allowed(kind) or (allowed is not None and not allowed()):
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
        if not _waitForTyping(kind == "cleanup"):
            return
        if not virtual_display.input_allowed(kind):
            stopped, paused = check_run_state()
            with _heldLock:
                if paused and k not in _held:
                    _held.append(_Hold(k, False)) #resume presses it with the other held keys
                elif not stopped and not paused and k not in _held:
                    _withheld.keys.add(k) #nothing went down, so the wait that follows must not charge for it
            return
        _withheld.keys.discard(k)
        with _heldLock:
            keyboard._trackDown(k)
            _sendDown(k, pause)

    @staticmethod
    def _trackDown(k):
        #for some reason, the function key is sometimes held down, causing it to open the dock or enable dictation
        if sys.platform == "darwin":
            keyboard.keyUp('fn', False)
        elif sys.platform == "win32":
            time.sleep(KEY_CATCH_UP) #a Mac spends this on releasing fn
        elif sys.platform.startswith("linux"):
            time.sleep(linux_input.KEY_CATCH_UP)
        with _heldLock:
            if k in _held:
                _held.remove(k) #this thread's from now on
            else:
                _noteKeyChange(k)
            _held.append(_Hold(k))

    @staticmethod
    def keyUp(k, pause = True):
        _withheld.keys.discard(k)
        with _heldLock:
            if k in _held:
                _held.remove(k)
                _noteKeyChange(k)
            keys.keyUp(k, _pause = pause)

    def press(self,key, delay = 0.02, cleanup = False, walkStep = False):
        if not _waitForTyping(cleanup):
            return False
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
            else:
                keyboard.keyDown(key, False, kind)
            return _holdFor(delay, walkStep=walkStep, key=key)
        finally:
            keyboard.keyUp(key, False)

    def write(self, text, interval = 0.1):
        if not virtual_display.input_allowed("key"):
            return
        if sys.platform.startswith("linux"):
            linux_input.type_text(text, interval)
            return
        pag.typewrite(text, interval)

    @staticmethod
    def tapKeys(names, interval, cleanup=False):
        """Tap keys in a text box, where a tuple is a shortcut such as ("ctrl", "a"). Returns False at
        the first key held back, such as when Roblox isn't in front. cleanup goes on after a Stop or pause, so the box can still be left."""
        for name in names:
            if not cleanup and any(check_run_state()):
                return False
            if not virtual_display.input_allowed("leave" if cleanup else "key"):
                return False
            if not robloxTakesText():
                return False
            combo = name if isinstance(name, tuple) else (name,)
            # On Windows, Roblox ignores pyautogui's Ctrl+A and Backspace in a text box, though its letters arrive
            sender = pag if len(name) == 1 or name == "space" else keys
            try:
                for key in combo:
                    sender.keyDown(key, _pause=False)
                    time.sleep(0.01)
            finally:
                _releaseEach(sender, combo)
            time.sleep(interval)
        return True

    def slowPress(self,k):
        if not _waitForTyping() or not virtual_display.input_allowed("key"):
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
            if stopped or _refused(st + maxTime - time.perf_counter()):
                return False
            if paused or virtual_display.stalled() or _lifted():
                elapsed = _pausePoint()
                st += elapsed
                prevTime += elapsed
                continue
            now = time.perf_counter()
            remainingMax = st + maxTime - now
            remainingDist = (target_distance - traveledDistance) / prevSpeed - (now - prevTime) if prevSpeed > 0 else WALK_TICK
            sleepTime = min(WALK_TICK, remainingMax, remainingDist)
            if sleepTime > 0:
                time.sleep(sleepTime)
            currentTime = time.perf_counter()
            speed = self.getMoveSpeed()

            delta_t = currentTime - prevTime

            # Apply trapezoidal integration to calculate traveled distance
            traveledDistance += ((prevSpeed + speed) / 2) * delta_t

            prevTime = currentTime
            prevSpeed = speed
        return True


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
                return self.tileWait(tiles)
            finally:
                self.keyUp(key, False)
        else:
            return self.press(key,(tiles/8.3)*28/self.ws, walkStep=True)

    def multiTileWalk(self, keys, tiles, applyHaste = True):
        key_list = list(keys)
        if tiles <= 0 or not key_list:
            return False

        try:
            for key in key_list:
                keyboard.keyDown(key, False)
            if applyHaste:
                return self.tileWait(tiles)
            return _holdFor((tiles / 8.3) * 28 / self.ws)
        finally:
            for key in reversed(key_list):
                keyboard.keyUp(key, False)

    #for the app, once it has ended a macro process that could have been in the middle of a shortcut
    @staticmethod
    def releaseShortcut():
        with suppress(Exception): # stopping goes on without it
            keys.keyUp("command" if sys.platform == "darwin" else "ctrl", _pause=False)

    #release all movement keys (wasd, space)
    @staticmethod
    def releaseMovement():
        for k in MOVE_KEYS:
            keyboard.keyUp(k, False)
