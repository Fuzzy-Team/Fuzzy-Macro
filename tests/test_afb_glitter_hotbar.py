"""A hotbar Glitter press counts as a boost unless the game refuses it, and a refusal fails open."""
import types

import pytest

from modules.controls import keyboard as keyboardModule, sleep as sleepModule
from modules.controls.sleep import INTERRUPT_AFB_REROLL, INTERRUPT_RESET, INTERRUPT_SKIP, InterruptRequested
from modules.macro import afb as afbModule, hive as hiveModule

REFUSAL_LOG = "the game refused it (you must be in a field), dice not held back"


class FeedSpinOut(BaseException):
    """The wait read the feed far past its deadline. Not an Exception, so the wait's own
    guards cannot swallow it and hide a wait that never ends."""


class FakeClock:
    """time.time(), time.monotonic() and time.sleep() on one clock, so no test really waits.

    A scheduled pause is served inside sleep() the way the pause-aware sleep blocks: the real
    clock and paused_seconds() both move by the pause length, so only running time counts.
    A scheduled interrupt is raised out of sleep() the way raise_if_interrupted() does, once, at
    the running time it is requested.
    pauseFor() is a pause the user starts during a read: it holds from now until its length has
    gone by, and every second of it moves paused_seconds() too, so a wait cannot spend it.
    """

    def __init__(self, start=1_800_000_000.0, pauseAt=None, pauseLength=0.0,
                 interruptAt=None, interruptAction=INTERRUPT_AFB_REROLL):
        self.start = start
        self.elapsed = 0.0
        self.pausedTotal = 0.0
        self.pauseAt = pauseAt
        self.pauseLength = pauseLength
        self.interruptAt = interruptAt
        self.interruptAction = interruptAction
        self.pausedUntil = None
        self.stopped = False

    def time(self):
        # Wall time is derived from the step count rather than summed on a 1.8e9 base, so the
        # hundreds of small steps a wait adds up cannot make it drift away from the running
        # time the macro's own deadline checks.
        return self.start + self.elapsed

    def monotonic(self):
        return self.elapsed

    perf_counter = monotonic

    def paused_seconds(self):
        return self.pausedTotal

    def paused(self):
        return self.pausedUntil is not None and self.elapsed < self.pausedUntil

    def pauseFor(self, seconds):
        self.pausedUntil = self.elapsed + seconds

    def unpaused(self):
        return self.elapsed - self.pausedTotal

    def sleep(self, seconds):
        remaining = max(0.0, float(seconds))
        while remaining > 0:
            if self.paused():
                step = min(remaining, self.pausedUntil - self.elapsed)
                self._tick(step)
                self.pausedTotal += step
                remaining -= step
                continue
            end = self.elapsed + remaining
            interruptAt = None if self.interruptAt is None else self.interruptAt + self.pausedTotal
            if interruptAt is not None and end >= interruptAt and (
                    self.pauseAt is None or interruptAt <= self.pauseAt):
                self._tick(max(0.0, interruptAt - self.elapsed))
                self.interruptAt = None
                raise InterruptRequested(self.interruptAction)
            if self.pauseAt is not None and end >= self.pauseAt:
                step = max(0.0, self.pauseAt - self.elapsed)
                self._tick(step)
                remaining -= step
                self.pausedTotal += self.pauseLength
                self._tick(self.pauseLength)
                self.pauseAt = None
            else:
                self._tick(remaining)
                remaining = 0.0

    def _tick(self, seconds):
        self.elapsed += seconds


class RefusalFeed:
    """What the search for the game's refusal reads.

    Nothing is up before the press unless `before` is set. An old refusal then stays up for
    `clearsAt` seconds of running time after the press, and the answer to this press appears at
    `refusalAt` (None means the game never refuses). Times are running time, so a pause does not
    move them.
    `failAfterPress` makes every read that follows the press raise, as a broken screen read would,
    and `failReads` names single reads (1 is the one before the press) that raise.
    `slowReads` gives single reads the seconds their capture takes, so a sample can come back
    late, `refusalOn` names the reads that show a refusal and replaces the time model, and
    `onRead` runs a side effect, such as the user pressing Stop, while a read is in flight.
    """

    def __init__(self, clock, before=False, clearsAt=0.0, refusalAt=None, maxReads=4000,
                 failAfterPress=False, failReads=(), slowReads=None, refusalOn=None, onRead=None):
        self.clock = clock
        self.before = before
        self.clearsAt = clearsAt
        self.refusalAt = refusalAt
        self.maxReads = maxReads
        self.failAfterPress = failAfterPress
        self.failReads = set(failReads)
        self.slowReads = dict(slowReads or {})
        self.refusalOn = None if refusalOn is None else set(refusalOn)
        self.onRead = onRead
        self.pressedAt = None
        self.reads = 0

    def read(self):
        self.reads += 1
        if self.reads > self.maxReads:
            raise FeedSpinOut("the macro kept reading the feed")
        if self.onRead is not None:
            self.onRead(self.reads)
        self.clock._tick(self.slowReads.get(self.reads, 0.0))
        if self.reads in self.failReads:
            raise RuntimeError("the screen read failed")
        if self.pressedAt is None:
            return self.before
        if self.failAfterPress:
            raise RuntimeError("the screen read failed")
        since = self.clock.unpaused() - self.pressedAt
        if self.refusalOn is not None:
            return self.reads in self.refusalOn
        if self.before and since < self.clearsAt:
            return True
        return self.refusalAt is not None and since >= self.refusalAt


class Host(afbModule.AFBMixin):
    """The real AFB mixin over stand-ins for the screen, the keyboard, travel and the inventory."""

    def __init__(self, clock, feed, slot, glitterInInventory=False, pauseOnLog=None, pauseHold=0.0,
                 pressDelay=0.0):
        self.clock = clock
        self.pauseOnLog = pauseOnLog  # the message the user pauses inside the posting of
        self.pauseHold = pauseHold
        self.pressDelay = pressDelay  # running time the key takes to go down after it was asked for
        self.pausesStarted = []  # (message, clock time) for every pause this host started
        self.feed = feed
        self.glitterInInventory = glitterInInventory
        self.setdat = {
            "AFB_rebuff": 1, "AFB_glitter": True, "AFB_dice": "field dice",
            "AFB_slotD": 1, "AFB_slotG": slot, "AFB_field": "sunflower",
            "AFB_limit": 0, "AFB_limit_on": False, "AFB_attempts": 1,
            "Auto_Field_Boost": True,
        }
        self.AFBglitter = True  # a dice roll already landed, so the next rebuff is Glitter
        self.cAFBglitter = False
        self.cAFBDice = False
        self.AFBLIMIT = False
        self.failed = False
        self.afb = False
        self.refusalWaits = 0
        self.logs = []
        self.postedWhilePaused = []  # whether a pause was running when each message went out
        self.pressed = []
        self.pressTimes = []
        self.pressedWhilePaused = []
        self.readsAt = []
        self.searched = []  # every template the macro asked the screen for, in order
        self.writes = []
        self.resets = []
        self.inventoryToggles = []
        self.clickedYes = 0
        self.logger = types.SimpleNamespace(webhook=self._webhook)
        self.keyboard = keyboardModule.keyboard(28, False, None)

    def _webhook(self, *args, **kwargs):
        message = args[1] if len(args) > 1 else ""
        self.logs.append(message)
        self.postedWhilePaused.append(self.clock.paused())
        if self.pauseOnLog is not None and self.pauseOnLog in message:
            # the user paused while this message was being posted
            self.pausesStarted.append((message, self.clock.time()))
            self.clock.pauseFor(self.pauseHold)

    def _allowed(self, kind):
        self.clock._tick(self.pressDelay)
        return True

    def _down(self, key, **kwargs):
        self.pressed.append(str(key))
        self.pressTimes.append(self.clock.time())
        self.pressedWhilePaused.append(self.clock.paused())
        self.feed.pressedAt = self.clock.unpaused()

    def pressHotbarSlot(self, slot):
        # The macro's hotbar press, however it is routed: the slot key goes down and nothing else
        # happens, so every assertion about a press sees the same key whichever caller sent it.
        self.keyboard.press(str(slot))
        return True

    def blueTextImageSearch(self, text, threshold=0.7, screen=None):
        self.searched.append(text)
        self.readsAt.append(len(self.pressed))
        # The dice pass still looks for a boost message, and none is ever on screen here; the
        # Glitter path asks the game about the only thing it prints for a press, its refusal.
        if text == "boosted":
            return False
        assert text == "notinfield"
        return self.feed.read()

    def travelToField(self, field, label):
        return True

    def goToField(self, field):
        return True

    def findItemInInventory(self, item, *args, **kwargs):
        return (400, 300) if self.glitterInInventory else None

    def useItemInInventory(self, *args, **kwargs):
        return True if self.glitterInInventory else False

    def toggleInventory(self, mode):
        self.inventoryToggles.append(mode)

    def clickYes(self):
        self.clickedYes += 1

    def reset(self, *args, **kwargs):
        self.resets.append((args, kwargs))
        return True

    def clear_task_status(self):
        pass

    def hasRespawned(self, name, cooldown, applyMobRespawnBonus=False, timing=None):
        return self.clock.time() - (timing or 0) >= cooldown


def makeMacro(tmp_path, monkeypatch, slot=4, glitterInInventory=False,
              before=False, clearsAt=0.0, refusalAt=None, pauseAt=None, pauseLength=0.0,
              stopAfterPress=False, interruptAt=None, readFailsAfterPress=False,
              failReads=(), slowReads=None, refusalOn=None, pauseOnRead=None, pauseHold=0.0,
              stopOnRead=None, pauseOnLog=None, pressDelay=0.0):
    """A host whose AFB timings are written into this test's tmp_path, never the user's data."""
    clock = FakeClock(pauseAt=pauseAt, pauseLength=pauseLength, interruptAt=interruptAt)

    def onRead(index):
        if index == pauseOnRead:
            clock.pauseFor(pauseHold)  # the user paused while this read was running
        if index == stopOnRead:
            clock.stopped = True  # the user pressed Stop while this read was running

    feed = RefusalFeed(clock, before=before, clearsAt=clearsAt, refusalAt=refusalAt,
                       failAfterPress=readFailsAfterPress, failReads=failReads,
                       slowReads=slowReads, refusalOn=refusalOn,
                       onRead=onRead if (pauseOnRead or stopOnRead) else None)
    host = Host(clock, feed, slot, glitterInInventory=glitterInInventory,
                pauseOnLog=pauseOnLog, pauseHold=pauseHold, pressDelay=pressDelay)
    class State:
        @property
        def value(self):
            return 0 if clock.stopped or (stopAfterPress and host.pressed) else 6 if clock.paused() else 1

    monkeypatch.setattr(sleepModule, "_run_state", State())
    monkeypatch.setattr(sleepModule, "_pausedSince", None)
    monkeypatch.setattr(sleepModule, "_pausedTotal", 0.0)
    monkeypatch.setattr(sleepModule, "_pauses", [])
    monkeypatch.setattr(sleepModule.pause_aware_time, "_time", clock)
    monkeypatch.setattr(sleepModule, "time", clock)
    monkeypatch.setattr(sleepModule, "paused_seconds", clock.paused_seconds)
    monkeypatch.setattr(keyboardModule, "time", clock)
    monkeypatch.setattr(keyboardModule, "keys", types.SimpleNamespace(
        keyDown=host._down, keyUp=lambda *a, **kw: None))
    monkeypatch.setattr(keyboardModule.virtual_display, "input_allowed", host._allowed)
    monkeypatch.setattr(keyboardModule.virtual_display, "stalled", lambda: False)
    host.seeded = {"AFB_dice_cd": clock.time() - 120, "AFB_glitter_cd": clock.time() - 120}
    afbModule.settingsManager.saveDict(str(tmp_path / "AFB.txt"), {
        **host.seeded, "AFB_limit": clock.time(),
    })
    monkeypatch.setattr(afbModule.settingsManager, "getUserDataPath",
                        lambda filename: str(tmp_path / filename))
    saveSettingFile = afbModule.settingsManager.saveSettingFile

    def recordingSave(name, value, path):
        host.writes.append((name, value, clock.time(), clock.paused()))
        return saveSettingFile(name, value, path)

    monkeypatch.setattr(afbModule.settingsManager, "saveSettingFile", recordingSave)
    monkeypatch.setattr(afbModule, "time", clock)
    monkeypatch.setattr(afbModule, "paused_seconds", clock.paused_seconds, raising=False)
    monkeypatch.setattr(afbModule, "is_paused", clock.paused, raising=False)
    monkeypatch.setattr(afbModule, "is_stopped",
                        (lambda: feed.pressedAt is not None) if stopAfterPress else (lambda: clock.stopped))
    real = getattr(host, "_AFBGlitterRefused", None)
    if real is not None:
        def counted(*args, **kwargs):
            host.refusalWaits += 1
            return real(*args, **kwargs)
        monkeypatch.setattr(host, "_AFBGlitterRefused", counted)
    return host


def diceReady(host):
    return host.hasAFBRespawned("AFB_dice_cd", host.setdat["AFB_rebuff"] * 60)


def rebuffed(host):
    return "Rebuffed: Glitter" in host.logs


def refused(host):
    return any(REFUSAL_LOG in line for line in host.logs)


def askedOnlyAboutTheRefusal(host):
    """The Glitter path must not look for a boost message: the game prints none for a working press."""
    assert set(host.searched) == {"notinfield"}


# --- a press the game does not refuse is a rebuff -----------------------------------------

def test_a_hotbar_press_the_game_does_not_refuse_holds_the_dice_back(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.pressed == ["4"]
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]  # held back from the press
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert host.resets == [((), {})]
    assert diceReady(host) is False


def test_the_wait_stops_after_fifteen_seconds(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    waited = host.clock.unpaused() - host.feed.pressedAt
    # The wait runs out at 15.0 s of running time; a deadline twice as long or half as short misses
    # both ends of this window, and the read count stays near one read per 0.05 s of that wait.
    assert 15.0 <= waited <= 15.5
    assert host.feed.reads <= 320


def test_a_refusal_does_not_hold_the_dice_back(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=0.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    askedOnlyAboutTheRefusal(host)
    assert host.logs == ["Rebuffing: Glitter",
                         f"Glitter: Pressed hotbar slot 4, {REFUSAL_LOG}"]
    assert "Rebuffed: Glitter" not in host.logs
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert diceReady(host) is True
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert host.feed.reads <= 5  # the answer came back at once, so the wait did not run out


def test_a_refusal_a_few_reads_after_the_press_still_ends_the_wait(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=0.2)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert host.feed.reads > 2
    assert diceReady(host) is True


# --- a refusal that was already up before the press is not this press's answer ---------------

def test_a_refusal_already_up_before_the_press_is_not_blamed_on_it(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=1.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.clock.unpaused() - host.feed.pressedAt >= 1.0  # the old refusal had to clear first
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert diceReady(host) is False


def test_a_refusal_already_up_that_never_clears_is_not_blamed_on_it(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=9999.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.AFBglitter is False and host.cAFBglitter is False


def test_a_refusal_that_answers_after_the_old_one_cleared_is_blamed_on_it(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=1.0, refusalAt=2.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert host.clock.unpaused() - host.feed.pressedAt >= 2.0
    assert diceReady(host) is True


# --- a sample that only comes back once the wait is over ------------------------------------

def test_a_refusal_that_only_comes_back_after_the_wait_does_not_count(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalOn=(2,), slowReads={2: 15.25})
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert diceReady(host) is False


def test_a_final_look_after_an_interrupt_that_comes_back_late_is_not_a_refusal(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalOn=(3,), slowReads={3: 15.5},
                     interruptAt=0.54)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_an_interrupt_with_a_final_look_inside_the_wait_still_records_the_refusal(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalOn=(3,), interruptAt=0.54)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_a_failed_final_look_after_an_interrupt_is_not_a_refusal(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, failReads=(3,), interruptAt=0.54)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert diceReady(host) is False


# --- a read that fails proves nothing ------------------------------------------------------

def test_a_failed_read_never_counts_as_a_refusal(tmp_path, monkeypatch):
    # Every read after the press fails, so there is no evidence either way: the wait runs out and
    # the press counts as the boost it was, because a failed read is not a refusal.
    host = makeMacro(tmp_path, monkeypatch, slot=4, readFailsAfterPress=True)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert host.resets == [((), {})]
    assert host.feed.reads > 250  # it kept trying until the wait was over
    assert host.clock.unpaused() - host.feed.pressedAt >= 15.0


def test_nothing_readable_never_refuses(tmp_path, monkeypatch):
    # The read before the press fails too, so the stale guard is armed and never cleared.
    host = makeMacro(tmp_path, monkeypatch, slot=4, failReads=(1,), readFailsAfterPress=True)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert diceReady(host) is False
    assert host.feed.reads > 250


def test_a_failed_read_does_not_clear_a_refusal_that_was_already_up(tmp_path, monkeypatch):
    # The refusal from before the press never left the feed, and three reads failed in between.
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=9999.0,
                     failReads=(2, 3, 4))
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert diceReady(host) is False


def test_unscored_frame_cannot_clear_a_stale_refusal(tmp_path, monkeypatch):
    import cv2
    import numpy as np
    from modules.screen import imageSearch

    host = makeMacro(tmp_path, monkeypatch, slot=4)
    target = np.arange(64, dtype=np.uint8).reshape(8, 8)
    screen = np.zeros((40, 40), dtype=np.uint8)
    screen[10:18, 10:18] = target
    match = imageSearch.templateMatch
    reads = []

    def failMatch(*args):
        if 2 <= len(reads) <= 4:
            raise cv2.error("match failed")
        return match(*args)

    def search(text):
        reads.append(len(host.pressed))
        assert text == "notinfield"
        if len(reads) == 6:
            host.clock._tick(16)
        return imageSearch.locateImageInScreen(target, screen, 0.7)

    monkeypatch.setattr(imageSearch, "templateMatch", failMatch)
    monkeypatch.setattr(imageSearch, "getScreenData", lambda: {"display_type": "built-in"})
    monkeypatch.setattr(host, "blueTextImageSearch", search)
    assert host.AFB() == ["sunflower"]
    assert reads == [0, 1, 1, 1, 1, 1]
    assert rebuffed(host) and not refused(host)
    # Other image searches keep treating an unscored frame as a miss.
    reads[:] = [0, 1]
    assert imageSearch.locateImageInScreen(target, screen, 0.7) is None


def test_a_failed_read_before_the_press_keeps_the_refusal_guard(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=9999.0, failReads=(1,))
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.pressed == ["4"]
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.readsAt.count(0) == 1
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]


def test_a_failed_read_before_the_press_does_not_stop_the_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, failReads=(1,))
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.readsAt.count(0) == 1
    assert host.pressed == ["4"]
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.resets == [((), {})]
    assert host.AFBglitter is False and host.cAFBglitter is False


def test_a_clear_frame_after_a_failed_read_still_lets_a_fresh_refusal_count(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=1.0, refusalAt=2.0,
                     failReads=(1,))
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert diceReady(host) is True


# --- pause and stop ------------------------------------------------------------------------

def test_a_pause_does_not_spend_the_wait(tmp_path, monkeypatch):
    # The press lands 0.5 s into the run, so the pause starts 0.3 s after it.
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=10.0, pauseAt=0.8, pauseLength=20.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.clock.pausedTotal == 20.0
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]


def test_a_stop_during_the_wait_writes_nothing(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, stopAfterPress=True)
    assert host._AFBApplyGlitter("sunflower", 4) is False
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") == host.seeded["AFB_glitter_cd"]
    assert host.logs == ["Rebuffing: Glitter"]
    assert host.resets == []
    assert host.AFBglitter is True and host.cAFBglitter is False
    # the wait ends with the stop instead of running to its deadline
    assert host.feed.reads == 1


def test_a_stop_during_a_read_after_the_press_writes_nothing(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalOn=(3,), stopOnRead=3)
    assert host._AFBApplyGlitter("sunflower", 4) is False
    askedOnlyAboutTheRefusal(host)
    assert host.writes == []
    assert host.resets == []
    assert host.AFBglitter is True


def test_no_key_goes_down_after_a_stop_during_the_read_before_the_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, stopOnRead=1)
    assert host._AFBApplyGlitter("sunflower", 4) is False
    assert host.pressed == []
    askedOnlyAboutTheRefusal(host)
    assert host.writes == []
    assert host.resets == []
    assert host.AFBglitter is True and host.cAFBglitter is False


def test_a_pause_during_the_refusal_read_holds_back_every_cooldown(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalOn=(2,), pauseOnRead=2, pauseHold=6.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    names = [name for name, _, _, _ in host.writes]
    assert names == ["AFB_glitter_cd"]  # a refusal writes no dice cooldown at all
    assert all(not paused for _, _, _, paused in host.writes)
    assert all(when > host.pressTimes[0] + 6.0 for _, _, when, _ in host.writes)


def test_a_pause_before_the_press_does_not_let_the_slot_go_down(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, pauseOnRead=1, pauseHold=6.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.pressed == ["4"]
    assert host.pressedWhilePaused == [False]  # the pause was waited out first
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)


def test_a_pause_inside_the_rebuffed_webhook_holds_back_the_dice_cooldown(tmp_path, monkeypatch):
    # The pause starts while the "Rebuffed: Glitter" message is going out, so the dice write that
    # comes after that message is the first thing that has to be held back.
    host = makeMacro(tmp_path, monkeypatch, slot=4, pauseOnLog="Rebuffed: Glitter", pauseHold=6.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    askedOnlyAboutTheRefusal(host)
    assert [message for message, _ in host.pausesStarted] == ["Rebuffed: Glitter"]
    assert [name for name, _, _, _ in host.writes] == ["AFB_dice_cd", "AFB_glitter_cd"]
    assert all(not paused for _, _, _, paused in host.writes)  # nothing landed while paused
    # 0.01 s of slack: a write that went through the pause would be off by the whole 6.0 s, so
    # nothing here can pass by a rounding accident.
    resumedAt = host.pausesStarted[0][1] + 6.0
    assert host.clock.pausedTotal >= 6.0 - 0.01  # the pause was waited out, not skipped
    assert all(when >= resumedAt - 0.01 for _, _, when, _ in host.writes)
    # both cooldowns still start at the press, so holding the write changed nothing else
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_a_pause_after_the_first_check_holds_back_the_glitter_cooldown(tmp_path, monkeypatch):
    # The game refused, so the Glitter cooldown is the only one left to write, and the pause
    # starts in the webhook that follows the first stop and pause check.
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=0.0,
                     pauseOnLog="the game refused it", pauseHold=6.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert [message for message, _ in host.pausesStarted] == [
        f"Glitter: Pressed hotbar slot 4, {REFUSAL_LOG}"]
    assert [name for name, _, _, _ in host.writes] == ["AFB_glitter_cd"]
    assert all(not paused for _, _, _, paused in host.writes)  # nothing landed while paused
    # 0.01 s of slack: a write that went through the pause would be off by the whole 6.0 s, so
    # nothing here can pass by a rounding accident.
    resumedAt = host.pausesStarted[0][1] + 6.0
    assert host.clock.pausedTotal >= 6.0 - 0.01  # the pause was waited out, not skipped
    assert all(when >= resumedAt - 0.01 for _, _, when, _ in host.writes)
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]  # the dice roll stays due


def test_a_pause_the_instant_the_wait_returns_posts_and_writes_nothing_until_it_resumes(tmp_path, monkeypatch):
    # The outer guard between the wait and the decision is the only one that covers a pause that
    # starts at that instant; the guards before the writes come later.
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    wait = host._AFBGlitterRefused
    started = []

    def pausingWait(*args, **kwargs):
        result = wait(*args, **kwargs)
        host.clock.pauseFor(600.0)  # the user pauses the moment the wait says the game did not refuse
        started.append(host.clock.time())
        return result

    host._AFBGlitterRefused = pausingWait
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    askedOnlyAboutTheRefusal(host)
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    assert host.postedWhilePaused == [False, False]  # nothing was posted while paused
    assert host.clock.pausedTotal >= 600.0 - 0.01  # the pause was waited out, not shut out
    assert [name for name, _, _, _ in host.writes] == ["AFB_dice_cd", "AFB_glitter_cd"]
    assert all(not paused for _, _, _, paused in host.writes)
    # 0.01 s of slack: a write through the pause would be off by the whole 600 s
    resumedAt = started[0] + 600.0
    assert all(when >= resumedAt - 0.01 for _, _, when, _ in host.writes)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.resets == [((), {})]


def test_a_stop_inside_the_rebuffed_webhook_writes_nothing_behind_the_message(tmp_path, monkeypatch):
    # Stop arrives while the "Rebuffed: Glitter" message goes out: the message is already posted,
    # so nothing may be recorded behind it and the rebuff must not be carried out.
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    post = host._webhook

    def stoppingWebhook(*args, **kwargs):
        post(*args, **kwargs)
        if args[1] == "Rebuffed: Glitter":
            host.clock.stopped = True  # the user pressed Stop while that message went out

    host.logger.webhook = stoppingWebhook
    assert host._AFBApplyGlitter("sunflower", 4) is False
    askedOnlyAboutTheRefusal(host)
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]  # the message still went out
    assert host.writes == []
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") == host.seeded["AFB_glitter_cd"]
    assert host.resets == []
    assert host.AFBglitter is True and host.cAFBglitter is False


# --- an interrupt request during the wait ---------------------------------------------------

def test_an_interrupt_request_keeps_a_refusal_that_already_happened(tmp_path, monkeypatch):
    # The press lands 0.5 s in and the request 0.7 s after it, while the macro sleeps; the refusal
    # comes up between the last polled look (0.65 s after the press) and the one that follows.
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=0.68, interruptAt=1.2)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert host.resets == [((), {})]
    assert diceReady(host) is True
    assert host.feed.reads <= 20  # the wait ended with the request


def test_an_interrupt_request_with_no_refusal_still_holds_the_dice_back(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, interruptAt=1.2)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert host.resets == [((), {})]
    assert diceReady(host) is False
    assert host.clock.unpaused() < 2.0  # the wait ended with the request, not at its deadline


def test_a_request_that_ends_the_wait_is_still_handed_on(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, interruptAt=1.2)
    with pytest.raises(InterruptRequested) as caught:
        host._AFBApplyGlitter("sunflower", 4)
    askedOnlyAboutTheRefusal(host)
    assert caught.value.action == INTERRUPT_AFB_REROLL  # the same request, not a new one


def test_an_interrupt_request_while_a_stale_refusal_is_up_never_refuses(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=9999.0, interruptAt=1.2)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.feed.reads <= 20  # the stale refusal was not read a second time


def test_an_interrupt_request_after_the_rebuff_released_the_afb_latch(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, interruptAt=1.2)
    with pytest.raises(InterruptRequested):
        host.AFB()
    assert rebuffed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.AFBglitter is False
    assert host.afb is False  # AFB() releases its own latch on every exit


# --- the whole AFB pass, both ways --------------------------------------------------------

def test_afb_returns_the_target_fields_after_a_hotbar_press_the_game_did_not_refuse(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host.AFB() == ["sunflower"]
    assert rebuffed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert diceReady(host) is False


def test_afb_returns_the_target_fields_after_a_refused_hotbar_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=0.0)
    assert host.AFB() == ["sunflower"]
    assert refused(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert diceReady(host) is True


def test_a_refused_press_is_not_retried_on_the_next_gate(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=0.0)
    assert host.AFB() == ["sunflower"]
    host.AFB()
    assert host.pressed.count("4") == 1
    assert "1" in host.pressed  # the next gate rolls the dice instead
    assert host.refusalWaits == 1


# --- the paths that never ask the game about a Glitter press --------------------------------

def test_the_inventory_paths_read_nothing_and_only_a_hotbar_press_asks_the_game(tmp_path, monkeypatch):
    inventory = makeMacro(tmp_path, monkeypatch, slot=0, glitterInInventory=True)
    before = inventory.clock.time()
    assert inventory._AFBApplyGlitter("sunflower", 0) is not False
    assert inventory.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    assert inventory.getAFBtiming("AFB_dice_cd") >= before
    assert inventory.getAFBtiming("AFB_glitter_cd") > inventory.seeded["AFB_glitter_cd"]
    assert inventory.resets == [((), {})]
    assert inventory.searched == []  # the box was confirmed, so nothing was read
    assert inventory.refusalWaits == 0

    missing = makeMacro(tmp_path, monkeypatch, slot=0, glitterInInventory=False)
    assert missing._AFBApplyGlitter("sunflower", 0) is False
    assert "Glitter: Not found in inventory" in missing.logs
    assert missing.getAFBtiming("AFB_dice_cd") == missing.seeded["AFB_dice_cd"]
    assert missing.getAFBtiming("AFB_glitter_cd") == missing.seeded["AFB_glitter_cd"]
    assert missing.searched == []
    assert missing.refusalWaits == 0

    hotbar = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=0.0)
    assert hotbar._AFBApplyGlitter("sunflower", 4) is not False
    askedOnlyAboutTheRefusal(hotbar)  # only the hotbar path looks at the feed, and only for a refusal
    assert refused(hotbar)
    assert diceReady(hotbar) is True


def test_the_dice_pass_reads_nothing_before_its_own_press_and_only_glitter_asks_the_game(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    host.AFBglitter = False  # a dice roll is due, Glitter is not
    assert host.AFB() is None
    assert host.pressed == ["i", "i", "pageup", "1", "pagedown", "o", "o", "o"]
    assert set(host.readsAt) == {4}  # every read came after the dice press
    assert set(host.searched) == {"boosted"}  # the dice pass looks for a boost message, not a refusal
    assert "Auto Field Boost: Timeout" in host.logs
    assert "Rebuffing: Glitter" not in host.logs
    assert host.refusalWaits == 0

    # the same host with a Glitter due asks the game about its refusal and nothing else
    glitter = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=0.0)
    assert glitter._AFBApplyGlitter("sunflower", 4) is not False
    askedOnlyAboutTheRefusal(glitter)
    assert refused(glitter)
    assert diceReady(glitter) is True


def test_saveAFB_gets_one_argument_on_the_inventory_path_and_two_on_the_hotbar_path(tmp_path, monkeypatch):
    # Test doubles elsewhere in the repo replace saveAFB with a stub that takes one argument,
    # so the inventory path has to call it with one argument, while the hotbar path passes the
    # captured press time as the second. Both call shapes are recorded on both paths.
    calls = []

    def spy(*args, **kwargs):
        calls.append((args, kwargs))

    inventory = makeMacro(tmp_path, monkeypatch, slot=0, glitterInInventory=True)
    inventory.saveAFB = spy
    assert inventory._AFBApplyGlitter("sunflower", 0) is not False
    # one positional argument and no keyword, both cooldown names, in order
    assert calls == [(("AFB_dice_cd",), {}), (("AFB_glitter_cd",), {})]

    calls.clear()
    hotbar = makeMacro(tmp_path, monkeypatch, slot=4)
    hotbar.saveAFB = spy
    assert hotbar._AFBApplyGlitter("sunflower", 4) is not False
    press = hotbar.pressTimes[0]
    # two positional arguments, the second being the moment the slot was pressed
    assert calls == [(("AFB_dice_cd", press), {}), (("AFB_glitter_cd", press), {})]


# --- the cooldown starts when the slot was pressed, not when the wait ended ----------------

def test_a_rebuff_starts_both_cooldowns_at_the_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    # the wait ran out, so both cooldowns were written long after the press and still carry it
    assert host.clock.unpaused() - host.feed.pressedAt >= 15.0
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_a_refused_press_starts_the_glitter_cooldown_at_the_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, refusalAt=2.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert host.clock.time() - host.pressTimes[0] >= 2.0  # the refusal came well after the press
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]


def test_a_press_that_waited_for_its_turn_starts_the_wait_when_the_key_goes_down(tmp_path, monkeypatch):
    # The macro asks for the press and the key only goes down 6 s later, which is what a press
    # that has to wait for the macro's own slot thread looks like.
    host = makeMacro(tmp_path, monkeypatch, slot=4, pressDelay=6.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert rebuffed(host)
    askedOnlyAboutTheRefusal(host)
    # the game still gets its whole 15 s after the key went down
    waited = host.clock.unpaused() - host.feed.pressedAt
    assert 15.0 <= waited <= 15.5
    # and both cooldowns start at the key, not while the press was still waiting
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_a_refusal_after_a_press_that_waited_for_its_turn_is_still_read(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, pressDelay=6.0, refusalAt=0.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert refused(host)
    askedOnlyAboutTheRefusal(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert diceReady(host) is True


def test_failed_dispatch_releases_the_key_and_does_not_taint_a_retry(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch)
    releases = []

    def failed(key, **kwargs):
        raise OSError("key backend failed")

    with monkeypatch.context() as patch:
        patch.setattr(keyboardModule.keys, "keyDown", failed)
        patch.setattr(keyboardModule.keys, "keyUp", lambda key, **kw: releases.append(key))
        with pytest.raises(OSError):
            host.AFB()
    assert releases[-1] == "4" and "4" not in keyboardModule._held
    assert not host.writes and not host.afb and not rebuffed(host)
    assert host.AFB() == ["sunflower"]
    assert rebuffed(host) and host.pressed == ["4"]


def test_stop_during_input_validation_prevents_dispatch(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch)

    def stop(kind):
        host.clock.stopped = True
        return True

    monkeypatch.setattr(keyboardModule.virtual_display, "input_allowed", stop)
    assert host.AFB() is None
    assert not host.pressed and not host.writes and not host.resets


def test_pause_during_input_validation_dates_the_press_from_resume(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, refusalAt=0)
    checks = []

    def pauseOnce(kind):
        if not checks:
            host.clock.pauseFor(20)
        checks.append(kind)
        return True

    monkeypatch.setattr(keyboardModule.virtual_display, "input_allowed", pauseOnce)
    assert host.AFB() == ["sunflower"]
    assert len(checks) == 2 and host.pressed == ["4"] and refused(host)
    assert host.pressTimes[0] >= host.clock.start + 20.5
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_resume_during_hold_does_not_restart_the_cooldowns(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, refusalAt=0)

    def send(key, **kwargs):
        host._down(key)
        if len(host.pressed) == 1:
            host.clock.pauseFor(5)

    monkeypatch.setattr(keyboardModule.keys, "keyDown", send)
    assert host.AFB() == ["sunflower"]
    assert host.pressed == ["4", "4"] and refused(host)
    assert host.pressTimes[1] >= host.pressTimes[0] + 5
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_another_threads_down_does_not_count_for_a_withheld_press(tmp_path, monkeypatch):
    import threading
    host = makeMacro(tmp_path, monkeypatch)

    def allow(kind):
        if threading.current_thread() is not threading.main_thread():
            return True
        other = threading.Thread(target=host.keyboard.press, args=("4",))
        other.start()
        other.join(timeout=2)
        assert not other.is_alive()
        return False

    monkeypatch.setattr(keyboardModule.virtual_display, "input_allowed", allow)
    assert host.AFB() is None
    assert host.pressed == ["4"]  # only the background thread
    assert not host.writes and not rebuffed(host)


@pytest.mark.parametrize("blocked", ["display", "backend"])
def test_a_key_that_never_went_down_does_not_count(tmp_path, monkeypatch, blocked):
    host = makeMacro(tmp_path, monkeypatch)
    if blocked == "display":
        monkeypatch.setattr(keyboardModule.virtual_display, "input_allowed", lambda kind: False)
    else:
        # The Windows window guard returns False instead of calling the backend.
        monkeypatch.setattr(keyboardModule.keys, "keyDown", lambda *a, **kw: False)
    assert host.AFB() is None
    assert host.pressed == []
    assert host.writes == [] and host.refusalWaits == 0
    assert not rebuffed(host) and not refused(host)
    assert host.AFBglitter and not host.afb
    assert host.resets == [((), {"convert": True})]


def test_a_key_held_back_while_converting_goes_back_to_the_hive(tmp_path, monkeypatch):
    # Glitter comes due during a conversion, so AFB leaves the hive for the field and has to come back.
    host = makeMacro(tmp_path, monkeypatch)
    host.__class__ = type("ConvertingHost", (Host, hiveModule.HiveMixin), {})
    monkeypatch.setattr(keyboardModule.virtual_display, "input_allowed", lambda kind: kind != "key" or host.at == "hive")
    monkeypatch.setattr(hiveModule, "time", host.clock)
    host.at, trips = "hive", []

    def goToField(field):
        host.at = "field"
        trips.append(field)
        return True

    def reset(*args, **kwargs):
        host.at = "hive"
        host.resets.append((args, kwargs))
        return True

    host.goToField, host.reset = goToField, reset
    host.setdat.update(convert_balloon="never", convert_wait=0, inactive_honey_reset=False, disable_tool_at_hive=True)
    host.location, host.startHoneyUnchecked, host.enableNightDetection = "spawn", False, False
    host.hourlyReport = types.SimpleNamespace(addHourlyStat=lambda *args: None)
    host.isBesideEImage = lambda *args, **kwargs: True
    host.isBesideE = lambda *args, **kwargs: True
    host.set_task_status = lambda *args, **kwargs: None
    host.liveGatherReportEnabled = lambda: False
    host.isBalloonEveryDue = lambda: False
    host.useQuestItems = lambda *args: None
    host.getHoney = lambda: 0
    host.getBackpack = lambda: 50
    host.useInventoryTimers = lambda: None
    host.vicFields, host.night = [], False
    host.stingerHuntDue = lambda *args, **kwargs: False
    host.convertSecsToMinsAndSecs = str
    host.checkPauseAndWait = lambda: False

    def getTextBesideE():
        # The conversion is over once the player is back, and in the field there is no prompt to read.
        host.clock.sleep(1)
        return "" if host.at == "field" else "pollen" if trips else "stop making honey"

    host.getTextBesideE = getTextBesideE

    host.convert()
    assert trips == ["sunflower"]
    assert host.at == "hive" and host.resets == [((), {"convert": False})]
    assert not rebuffed(host)


@pytest.mark.parametrize("duration, fresh", [(14.97, True), (14.98, False), (14.99, False)])
def test_deadline_runs_from_down_not_release(tmp_path, monkeypatch, duration, fresh):
    # 16 s waiting for the key, then a 20 ms key hold before the read starts.
    host = makeMacro(tmp_path, monkeypatch, pressDelay=16, refusalOn=(2,), slowReads={2: duration})
    assert host.AFB() == ["sunflower"]
    assert host.feed.pressedAt == 16.5
    assert refused(host) is fresh
    assert rebuffed(host) is not fresh
    assert diceReady(host) is fresh
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_backend_and_release_delay_do_not_move_the_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, pressDelay=6, refusalOn=(2,), slowReads={2: 14.5})

    def send(key, **kwargs):
        host._down(key)
        host.clock._tick(0.6)  # the backend can wait after posting the event
        return True

    monkeypatch.setattr(keyboardModule.keys, "keyDown", send)
    assert host.AFB() == ["sunflower"]
    assert host.pressed == ["4"] and rebuffed(host)
    assert [value for _, value, _, _ in host.writes] == host.pressTimes * 2


# --- a request that ends the wait must not cut the hive reset short ------------------------

def runGlitterTask(host, slot):
    # Exercise the actual nested dispatcher without starting the game or the outer infinite loop.
    import ast
    import inspect
    from modules import macro_loop

    tree = ast.parse(inspect.getsource(macro_loop))
    task, = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "runTask"]
    factory = ast.parse("def factory():\n    taskCompleted = lastNectarRead = runningTask = None\n    return runTask")
    factory.body[0].body.insert(1, task)
    scope = dict(vars(macro_loop), macro=host, skipTask=slot, status=types.SimpleNamespace(value="afb"),
                 mouse=types.SimpleNamespace(mouseUp=lambda: None), freshQuestReads=set(), skippedCalls=[],
                 modeRuns=lambda mode: mode == "auto_field_boost")
    exec(compile(factory, macro_loop.__file__, "exec"), scope)
    host.questTaskWatchers = {}
    host.mondoHopped = False
    host.gather = host.stumpTapDue = host.hasScheduledRejoinArrived = lambda: False
    host.hasRespawned = lambda *args: True
    scope["factory"]()(resetAfter=False)


@pytest.mark.parametrize("case", ["runner-sleep", "runner-same", "runner-replace", "runner-partial", "sleep", "fresh", "late", "pause", "pause-fresh", "pause-stop",
                                  "release", "release-pause", "second", "second-same", "disarmed"])
def test_a_request_that_ends_the_wait_does_not_stop_the_hive_reset(tmp_path, monkeypatch, case):
    """The real HiveMixin.reset over the real pause-aware sleep and the real interrupt delivery.

    An armed request left pending would be delivered during the reset itself. Run the reset
    through conversion with a simulated key backend to catch partial key sequences.
    """
    import cv2
    import numpy as np
    from modules.controls.sleep import INTERRUPT_NONE, arm_interrupts
    from modules.macro import hive as hiveModule

    class SleepClock(FakeClock):
        def sleep(self, seconds):
            super().sleep(seconds)
            if state.value == 6 and self.elapsed >= 3:
                state.value = 0 if case == "pause-stop" else 1
            if self.elapsed > 60:
                raise FeedSpinOut("reset never finished")

    clock = SleepClock()
    slot = types.SimpleNamespace(value=INTERRUPT_NONE)
    state = types.SimpleNamespace(value=1)  # running: 0 is Stop and 6 is a pause

    monkeypatch.setattr(sleepModule, "time", clock)
    monkeypatch.setattr(sleepModule.sleep, "__defaults__", (clock.perf_counter,))
    monkeypatch.setattr(sleepModule.pause_aware_time, "_time", clock)
    monkeypatch.setattr(sleepModule, "_run_state", state)
    monkeypatch.setattr(sleepModule, "_interrupt_action", slot)
    monkeypatch.setattr(sleepModule, "_interruptDepth", 0)
    monkeypatch.setattr(sleepModule, "_pausedSince", None)
    monkeypatch.setattr(sleepModule, "_pausedTotal", 0.0)
    monkeypatch.setattr(sleepModule, "walkCheck", None)
    runner = case.startswith("runner-")
    if not runner and case != "disarmed":
        arm_interrupts()
    monkeypatch.setattr(keyboardModule, "time", clock)
    monkeypatch.setattr(keyboardModule.virtual_display, "input_allowed", lambda kind: True)
    monkeypatch.setattr(keyboardModule.virtual_display, "stalled", lambda: False)
    request = INTERRUPT_RESET if case == "late" else INTERRUPT_SKIP
    fresh = case in ("runner-same", "runner-replace", "runner-partial", "fresh", "pause-fresh", "release", "second", "second-same", "disarmed")
    keyStates = []
    writes = []

    class ResetHost(afbModule.AFBMixin, hiveModule.HiveMixin):
        def __init__(self):
            self.setdat = {
                "AFB_rebuff": 1, "AFB_glitter": True, "AFB_dice": "field dice",
                "AFB_slotD": 1, "AFB_slotG": 4, "AFB_field": "sunflower",
                "AFB_limit": 0, "AFB_limit_on": False, "AFB_attempts": 1,
                "Auto_Field_Boost": True, "AFB_wait": 0, "hive_number": 3,
            }
            self.AFBglitter = True
            self.cAFBglitter = self.cAFBDice = self.AFBLIMIT = self.failed = self.afb = False
            self.canDetectNight = True
            self.alreadyConverted = False
            self.location = "field"
            self.skipTask = slot  # the interrupt slot the runner set on the macro
            self.logs = []
            self.pressed = []
            self.converted = 0
            self.reads = 0
            self.searched = []
            self.logger = types.SimpleNamespace(
                webhook=lambda *args, **kwargs: self.logs.append(args[1] if len(args) > 1 else ""))
            self.keyboard = keyboardModule.keyboard(28, False, None)
            self.robloxWindow = types.SimpleNamespace(
                mx=0, my=0, mw=720, mh=480, multi=1, display_type="retina",
                setRobloxWindowBounds=lambda: None)

        # stand-ins for the screen and for everything reset() drives outside the reset itself
        def blueTextImageSearch(self, text, threshold=0.7, screen=None):
            self.searched.append(text)
            assert text == "notinfield"
            self.reads += 1
            if self.reads == 2 and not case.startswith("release") and case != "runner-partial":
                slot.value = request
                if case.startswith("pause"):
                    state.value = 6
                if case == "late":
                    clock._tick(15.1)
            return self.reads >= 2 and (fresh or case == "late")

        def saveAFB(self, name, when=None):
            writes.append((name, when, state.value))
            return super().saveAFB(name, when)

        def adjustImage(self, folder, name):
            return None

        def pressHotbarSlot(self, slot):
            # The macro's hotbar press, however it is routed: the slot key goes down and nothing
            # else happens, so the reset's key list sees the same press whichever caller sent it.
            self.keyboard.press(str(slot))
            return True

        def travelToField(self, field, label):
            return True

        def goToField(self, field):
            return True

        def closeQuestMenu(self):
            pass

        def clickdialog(self, mustFindDialog=False):
            if case == "runner-partial" and not raised:
                slot.value = request
            if case in ("runner-same", "runner-replace"):
                slot.value = INTERRUPT_RESET if case == "runner-replace" else request
            if case.startswith("second"):
                slot.value = INTERRUPT_RESET if case == "second" else request

        def clickNo(self):
            pass

        def closeBlenderGUI(self):
            pass

        def moveMouseToDefault(self):
            pass

        def clear_task_status(self):
            pass

        def set_task_status(self, *args, **kwargs):
            pass

        def convert(self, *args, **kwargs):
            if runner:
                assert self.afb  # otherwise a still-due dice roll can start inside convert()
            self.converted += 1
            return True

    host = ResetHost()

    def down(key, **kwargs):
        host.pressed.append(key)
        keyStates.append(state.value)

    def up(key, **kwargs):
        if key == "4" and case.startswith("release"):
            slot.value = request
            if case == "release-pause":
                state.value = 6

    monkeypatch.setattr(keyboardModule, "keys", types.SimpleNamespace(keyDown=down, keyUp=up))
    afbModule.settingsManager.saveDict(str(tmp_path / "AFB.txt"), {
        "AFB_dice_cd": clock.time() - 120, "AFB_glitter_cd": clock.time() - 120,
        "AFB_limit": clock.time(),
    })
    monkeypatch.setattr(afbModule.settingsManager, "getUserDataPath",
                        lambda filename: str(tmp_path / filename))
    # no popup and no empty health bar is ever on screen, and the hive pad is right under the player
    monkeypatch.setattr(hiveModule, "locateImageOnScreen", lambda *args, **kwargs: None)
    hivePad = cv2.cvtColor(np.full((10, 200, 3), (110, 180, 230), np.uint8), cv2.COLOR_HLS2BGR)
    monkeypatch.setattr(hiveModule, "mssScreenshot", lambda *args, **kwargs: hivePad)
    monkeypatch.setattr(hiveModule, "pillowToCv2", lambda image: image)

    raised = []
    raiseIfInterrupted = sleepModule.raise_if_interrupted

    def recordRequest():
        try:
            raiseIfInterrupted()
        except InterruptRequested as error:
            raised.append(error)
            raise

    monkeypatch.setattr(sleepModule, "raise_if_interrupted", recordRequest)
    if case == "pause-stop":
        assert host._AFBApplyGlitter("sunflower", 4) is False
        assert host.pressed == ["4"] and not writes and not rebuffed(host)
        assert not host.converted
        return

    if runner:
        runGlitterTask(host, slot)
        assert not host.afb and not sleepModule.interrupts_armed()
        assert host.logs.count("Skipped: Afb") == 1
        assert slot.value == {"runner-same": request, "runner-replace": INTERRUPT_RESET}.get(case, INTERRUPT_NONE)
        if case == "runner-partial":
            assert len(raised) == 1 and raised[0]._consumed
            assert host.logs.count("Resetting character, Attempt: 1") == 2
    elif case == "disarmed":
        assert host._AFBApplyGlitter("sunflower", 4) is not False
        assert slot.value == request
    else:
        with pytest.raises(InterruptRequested) as caught:
            host._AFBApplyGlitter("sunflower", 4)
        if case == "sleep":
            assert raised == [caught.value]  # the runner receives the original exception
        assert caught.value.action == request and caught.value._consumed
        caught.value.consume(slot)  # the runner must not take a second request again
        expected = {"second": INTERRUPT_RESET, "second-same": request}.get(case, INTERRUPT_NONE)
        assert slot.value == expected

    askedOnlyAboutTheRefusal(host)
    assert refused(host) is fresh and rebuffed(host) is not fresh
    expectedNames = ["AFB_glitter_cd"] if fresh else ["AFB_dice_cd", "AFB_glitter_cd"]
    assert writes == [(name, clock.start + 0.5, 1) for name in expectedNames]
    assert host.pressed == ["4", "esc", "r", "w", "enter", "esc", "r", "w", "enter"] + ["o"] * 8
    assert set(keyStates) == {1}
    assert host.converted == 1
