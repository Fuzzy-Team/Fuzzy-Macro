"""A Glitter rebuff from a hotbar slot is confirmed, not assumed, and an unconfirmed press fails open."""
import types

import pytest

from modules.controls.sleep import INTERRUPT_AFB_REROLL, InterruptRequested
from modules.macro import afb as afbModule


class FeedSpinOut(BaseException):
    """The wait read the blue text far past its deadline. Not an Exception, so the wait's own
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
        self.now = start
        self.elapsed = 0.0
        self.pausedTotal = 0.0
        self.pauseAt = pauseAt
        self.pauseLength = pauseLength
        self.interruptAt = interruptAt
        self.interruptAction = interruptAction
        self.pausedUntil = None
        self.stopped = False

    def time(self):
        return self.now

    def monotonic(self):
        return self.elapsed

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
        self.now += seconds
        self.elapsed += seconds


class BlueFeed:
    """What the boost-message search reads.

    Nothing is up before the press unless `before` is set. An old message then stays up for
    `clearsAt` seconds of running time after the press, and a fresh one appears at `freshAt`
    (None means it never appears). Times are running time, so a pause does not move them.
    `failAfterPress` makes every read that follows the press raise, as a broken screen read would,
    and `failReads` names single reads (1 is the one before the press) that raise.
    `slowReads` gives single reads the seconds their capture takes, so a sample can come back
    late, `messageOn` names the reads that show a message and replaces the time model, and
    `onRead` runs a side effect, such as the user pressing Stop, while a read is in flight.
    """

    def __init__(self, clock, before=False, clearsAt=0.0, freshAt=None, maxReads=4000,
                 failAfterPress=False, failReads=(), slowReads=None, messageOn=None, onRead=None):
        self.clock = clock
        self.before = before
        self.clearsAt = clearsAt
        self.freshAt = freshAt
        self.maxReads = maxReads
        self.failAfterPress = failAfterPress
        self.failReads = set(failReads)
        self.slowReads = dict(slowReads or {})
        self.messageOn = None if messageOn is None else set(messageOn)
        self.onRead = onRead
        self.pressedAt = None
        self.reads = 0

    def read(self):
        self.reads += 1
        if self.reads > self.maxReads:
            raise FeedSpinOut("the macro kept reading the blue text")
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
        if self.messageOn is not None:
            return self.reads in self.messageOn
        if self.before and since < self.clearsAt:
            return True
        return self.freshAt is not None and since >= self.freshAt


class Host(afbModule.AFBMixin):
    """The real AFB mixin over stand-ins for the screen, the keyboard, travel and the inventory."""

    def __init__(self, clock, feed, slot, glitterInInventory=False, pauseOnLog=None, pauseHold=0.0):
        self.clock = clock
        self.pauseOnLog = pauseOnLog  # the message the user pauses inside the posting of
        self.pauseHold = pauseHold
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
        self.confirmCalls = 0
        self.logs = []
        self.postedWhilePaused = []  # whether a pause was running when each message went out
        self.pressed = []
        self.pressTimes = []
        self.pressedWhilePaused = []
        self.readsAt = []
        self.writes = []
        self.resets = []
        self.inventoryToggles = []
        self.clickedYes = 0
        self.logger = types.SimpleNamespace(webhook=self._webhook)
        self.keyboard = types.SimpleNamespace(press=self._press)

    def _webhook(self, *args, **kwargs):
        message = args[1] if len(args) > 1 else ""
        self.logs.append(message)
        self.postedWhilePaused.append(self.clock.paused())
        if self.pauseOnLog is not None and self.pauseOnLog in message:
            # the user paused while this message was being posted
            self.pausesStarted.append((message, self.clock.time()))
            self.clock.pauseFor(self.pauseHold)

    def _press(self, key):
        self.pressed.append(str(key))
        self.pressTimes.append(self.clock.time())
        self.pressedWhilePaused.append(self.clock.paused())
        self.feed.pressedAt = self.clock.unpaused()

    def blueTextImageSearch(self, text, threshold=0.7, screen=None):
        assert text == "boosted"
        self.readsAt.append(len(self.pressed))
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
              before=False, clearsAt=0.0, freshAt=None, pauseAt=None, pauseLength=0.0,
              stopAfterPress=False, interruptAt=None, readFailsAfterPress=False,
              failReads=(), slowReads=None, messageOn=None, pauseOnRead=None, pauseHold=0.0,
              stopOnRead=None, pauseOnLog=None):
    """A host whose AFB timings are written into this test's tmp_path, never the user's data."""
    clock = FakeClock(pauseAt=pauseAt, pauseLength=pauseLength, interruptAt=interruptAt)

    def onRead(index):
        if index == pauseOnRead:
            clock.pauseFor(pauseHold)  # the user paused while this read was running
        if index == stopOnRead:
            clock.stopped = True  # the user pressed Stop while this read was running

    feed = BlueFeed(clock, before=before, clearsAt=clearsAt, freshAt=freshAt,
                    failAfterPress=readFailsAfterPress, failReads=failReads,
                    slowReads=slowReads, messageOn=messageOn,
                    onRead=onRead if (pauseOnRead or stopOnRead) else None)
    host = Host(clock, feed, slot, glitterInInventory=glitterInInventory,
                pauseOnLog=pauseOnLog, pauseHold=pauseHold)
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
    real = getattr(host, "_AFBConfirmGlitterBoost", None)
    if real is not None:
        def counted(*args, **kwargs):
            host.confirmCalls += 1
            return real(*args, **kwargs)
        monkeypatch.setattr(host, "_AFBConfirmGlitterBoost", counted)
    return host


def diceReady(host):
    return host.hasAFBRespawned("AFB_dice_cd", host.setdat["AFB_rebuff"] * 60)


def confirmed(host):
    return "Rebuffed: Glitter" in host.logs


def unconfirmed(host):
    return any("boost not confirmed" in line for line in host.logs)


# --- a press that brings up a boost is a rebuff, exactly as before -------------------------

def test_a_hotbar_press_that_brings_up_a_boost_is_a_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.pressed == ["4"]
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    assert host.resets == [((), {})]
    assert host.getAFBtiming("AFB_dice_cd") > host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert diceReady(host) is False


def test_a_boost_message_a_few_reads_after_the_press_still_confirms(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.2)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.feed.reads > 2
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    assert diceReady(host) is False


def test_a_message_already_up_is_waited_out_before_a_fresh_one_counts(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=1.0, freshAt=2.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert confirmed(host)
    assert host.clock.unpaused() >= 2.4  # the old message had to clear first
    assert host.getAFBtiming("AFB_dice_cd") > host.seeded["AFB_dice_cd"]
    assert diceReady(host) is False


# --- no confirmable boost: fail open, never a hard failure --------------------------------

def test_an_unconfirmed_press_logs_that_the_boost_was_not_confirmed(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.pressed == ["4"]
    assert unconfirmed(host)
    assert "Rebuffed: Glitter" not in host.logs
    assert any("hotbar slot 4" in line for line in host.logs)


def test_an_unconfirmed_press_does_not_postpone_the_dice(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert diceReady(host) is True


def test_an_unconfirmed_press_still_gathers_and_keeps_the_glitter_cooldown(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.resets == [((), {})]  # the rebuff's own reset, no extra trip to the hive
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert host.AFBglitter is False and host.cAFBglitter is False


def test_a_message_already_up_that_never_clears_is_not_a_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=9999.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.AFBglitter is False and host.cAFBglitter is False


def test_a_message_already_up_that_clears_without_a_fresh_one_is_not_a_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=1.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert host.clock.unpaused() < 16.0
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]


def test_a_boost_message_after_the_wait_is_not_a_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=20.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]


def test_the_wait_stops_after_fifteen_seconds(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    waited = host.clock.unpaused() - host.feed.pressedAt
    assert 14.9 <= waited <= 15.2
    assert host.feed.reads <= 320


# --- pause and stop ------------------------------------------------------------------------

def test_a_pause_does_not_spend_the_wait(tmp_path, monkeypatch):
    # The press lands 0.5 s into the run, so the pause starts 0.3 s after it.
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=10.0, pauseAt=0.8, pauseLength=20.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.clock.pausedTotal == 20.0
    assert confirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") > host.seeded["AFB_dice_cd"]


def test_a_stop_during_the_wait_writes_nothing(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, stopAfterPress=True)
    assert host._AFBApplyGlitter("sunflower", 4) is False
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") == host.seeded["AFB_glitter_cd"]
    assert host.logs == ["Rebuffing: Glitter"]
    assert host.resets == []
    assert host.AFBglitter is True and host.cAFBglitter is False
    # the wait ends with the stop instead of running to its deadline
    assert host.feed.reads == 1


# --- an interrupt request during the wait ---------------------------------------------------

def test_an_interrupt_request_keeps_a_rebuff_that_already_happened(tmp_path, monkeypatch):
    # The press lands 0.5 s in and the request 0.7 s after it, while the macro sleeps; the message
    # comes up between the last polled look (0.65 s after the press) and the one that follows.
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.68, interruptAt=1.2)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    assert host.getAFBtiming("AFB_dice_cd") > host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert host.resets == [((), {})]
    assert diceReady(host) is False
    assert host.feed.reads <= 20  # the wait ended with the request


def test_an_interrupt_request_with_no_message_fails_open(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, interruptAt=1.2)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert unconfirmed(host)
    assert "Rebuffed: Glitter" not in host.logs
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert host.resets == [((), {})]
    assert diceReady(host) is True
    assert host.clock.unpaused() < 2.0  # the wait ended with the request, not at its deadline


def test_a_request_that_ends_the_wait_is_still_handed_on(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, interruptAt=1.2)
    with pytest.raises(InterruptRequested) as caught:
        host._AFBApplyGlitter("sunflower", 4)
    assert caught.value.action == INTERRUPT_AFB_REROLL  # the same request, not a new one


def test_an_interrupt_request_while_a_stale_message_is_up_fails_open(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=9999.0, interruptAt=1.2)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert host.feed.reads <= 20  # the stale message was not read a second time


def test_an_interrupt_request_after_the_rebuff_released_the_afb_latch(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.68, interruptAt=1.2)
    with pytest.raises(InterruptRequested):
        host.AFB()
    assert confirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") > host.seeded["AFB_dice_cd"]
    assert host.AFBglitter is False
    assert host.afb is False  # AFB() releases its own latch on every exit


def test_a_failed_screen_read_after_the_press_does_not_throw_away_the_glitter(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, readFailsAfterPress=True)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert host.AFBglitter is False and host.cAFBglitter is False
    assert host.resets == [((), {})]


# --- the whole AFB pass, both ways --------------------------------------------------------

def test_afb_returns_the_target_fields_after_an_unconfirmed_hotbar_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host.AFB() == ["sunflower"]
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert diceReady(host) is True


def test_afb_returns_the_target_fields_after_a_confirmed_hotbar_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.0)
    assert host.AFB() == ["sunflower"]
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    assert host.getAFBtiming("AFB_dice_cd") > host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert diceReady(host) is False


def test_an_unconfirmed_press_is_not_retried_on_the_next_gate(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host.AFB() == ["sunflower"]
    host.AFB()
    assert host.pressed.count("4") == 1
    assert "1" in host.pressed  # the next gate rolls the dice instead
    assert host.confirmCalls == 1


# --- paths that must not change -------------------------------------------------------------

def test_the_inventory_search_still_rebuffs_when_glitter_is_found(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=0, glitterInInventory=True)
    assert host._AFBApplyGlitter("sunflower", 0) is not False
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    assert host.getAFBtiming("AFB_dice_cd") > host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert host.resets == [((), {})]
    assert host.feed.reads == 0
    assert host.confirmCalls == 0


def test_the_inventory_search_still_reports_missing_glitter(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=0, glitterInInventory=False)
    assert host._AFBApplyGlitter("sunflower", 0) is False
    assert "Glitter: Not found in inventory" in host.logs
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") == host.seeded["AFB_glitter_cd"]
    assert host.feed.reads == 0
    assert host.confirmCalls == 0


def test_the_dice_pass_reads_nothing_before_its_own_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    host.AFBglitter = False  # a dice roll is due, Glitter is not
    assert host.AFB() is None
    assert host.pressed == ["i", "i", "pageup", "1", "pagedown", "o", "o", "o"]
    assert set(host.readsAt) == {4}  # every read came after the dice press
    assert "Auto Field Boost: Timeout" in host.logs
    assert "Rebuffing: Glitter" not in host.logs
    assert host.confirmCalls == 0


# --- a read that fails proves nothing ------------------------------------------------------

def test_a_failed_read_does_not_clear_a_message_that_was_already_up(tmp_path, monkeypatch):
    # The message from before the press never left the feed, and three reads failed in between.
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=9999.0,
                     failReads=(2, 3, 4))
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert "Rebuffed: Glitter" not in host.logs
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert diceReady(host) is True


def test_a_failed_read_before_the_press_keeps_the_message_guard(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=9999.0, failReads=(1,))
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.pressed == ["4"]
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]


def test_a_failed_read_before_the_press_does_not_stop_the_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, failReads=(1,))
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.pressed == ["4"]
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]
    assert host.resets == [((), {})]
    assert host.AFBglitter is False and host.cAFBglitter is False


def test_a_clear_frame_after_a_failed_read_still_lets_a_fresh_message_count(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, before=True, clearsAt=1.0, freshAt=2.0,
                     failReads=(1,))
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert confirmed(host)
    assert diceReady(host) is False


def test_nothing_readable_never_records_a_boost(tmp_path, monkeypatch):
    # Every read fails, so there is no evidence either way: the wait runs out and nothing counts.
    host = makeMacro(tmp_path, monkeypatch, slot=4, failReads=(1,), readFailsAfterPress=True)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert diceReady(host) is True
    assert host.feed.reads > 250  # it kept trying until the wait was over
    assert host.clock.unpaused() - host.feed.pressedAt >= 15.0


# --- a sample that only comes back once the wait is over ------------------------------------

def test_a_sample_that_only_comes_back_after_the_wait_is_not_a_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, messageOn=(2,), slowReads={2: 15.25})
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert diceReady(host) is True


def test_a_final_look_after_an_interrupt_that_comes_back_late_is_not_a_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, messageOn=(3,), slowReads={3: 15.5},
                     interruptAt=0.52)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert unconfirmed(host)
    assert "Rebuffed: Glitter" not in host.logs
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") > host.seeded["AFB_glitter_cd"]


def test_an_interrupt_with_a_final_look_inside_the_wait_still_records_the_rebuff(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, messageOn=(3,), interruptAt=0.52)
    with pytest.raises(InterruptRequested):
        host._AFBApplyGlitter("sunflower", 4)
    assert confirmed(host)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]


# --- stop and pause are checked after every read and before anything is written ------------

def test_no_key_goes_down_after_a_stop_during_the_read_before_the_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, stopOnRead=1)
    assert host._AFBApplyGlitter("sunflower", 4) is False
    assert host.pressed == []
    assert host.writes == []
    assert host.resets == []
    assert host.AFBglitter is True and host.cAFBglitter is False


def test_a_stop_during_a_read_after_the_press_writes_nothing(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, messageOn=(3,), stopOnRead=3)
    assert host._AFBApplyGlitter("sunflower", 4) is False
    assert host.writes == []
    assert host.resets == []
    assert host.AFBglitter is True


def test_a_pause_during_the_confirming_read_holds_back_every_cooldown(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, messageOn=(2,), pauseOnRead=2, pauseHold=6.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert confirmed(host)
    names = [name for name, _, _, _ in host.writes]
    assert names == ["AFB_dice_cd", "AFB_glitter_cd"]
    assert all(not paused for _, _, _, paused in host.writes)
    assert all(when > host.pressTimes[0] + 6.0 for _, _, when, _ in host.writes)


def test_a_pause_before_the_press_does_not_let_the_slot_go_down(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, pauseOnRead=1, pauseHold=6.0, freshAt=0.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.pressed == ["4"]
    assert host.pressedWhilePaused == [False]  # the pause was waited out first
    assert confirmed(host)


def test_a_pause_inside_the_rebuffed_webhook_holds_back_the_dice_cooldown(tmp_path, monkeypatch):
    # The pause starts while the "Rebuffed: Glitter" message is going out, so the dice write that
    # comes after that message is the first thing that has to be held back.
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.0,
                     pauseOnLog="Rebuffed: Glitter", pauseHold=6.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert [message for message, _ in host.pausesStarted] == ["Rebuffed: Glitter"]
    assert [name for name, _, _, _ in host.writes] == ["AFB_dice_cd", "AFB_glitter_cd"]
    assert all(not paused for _, _, _, paused in host.writes)  # nothing landed while paused
    # 0.01 s of slack: this fake clock adds up hundreds of small steps, so its wall time drifts a
    # few microseconds; a write that went through the pause would be off by the whole 6.0 s.
    resumedAt = host.pausesStarted[0][1] + 6.0
    assert host.clock.pausedTotal >= 6.0 - 0.01  # the pause was waited out, not skipped
    assert all(when >= resumedAt - 0.01 for _, _, when, _ in host.writes)
    # both cooldowns still start at the press, so holding the write changed nothing else
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_a_pause_after_the_first_check_holds_back_the_glitter_cooldown(tmp_path, monkeypatch):
    # Nothing was confirmed, so the Glitter cooldown is the only one left to write, and the pause
    # starts in the webhook that follows the first stop and pause check.
    host = makeMacro(tmp_path, monkeypatch, slot=4,
                     pauseOnLog="boost not confirmed", pauseHold=6.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert [message for message, _ in host.pausesStarted] == [
        "Glitter: Pressed hotbar slot 4, no boost message seen, boost not confirmed"]
    assert [name for name, _, _, _ in host.writes] == ["AFB_glitter_cd"]
    assert all(not paused for _, _, _, paused in host.writes)  # nothing landed while paused
    # 0.01 s of slack: this fake clock adds up hundreds of small steps, so its wall time drifts a
    # few microseconds; a write that went through the pause would be off by the whole 6.0 s.
    resumedAt = host.pausesStarted[0][1] + 6.0
    assert host.clock.pausedTotal >= 6.0 - 0.01  # the pause was waited out, not skipped
    assert all(when >= resumedAt - 0.01 for _, _, when, _ in host.writes)
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]  # the dice roll stays due


def test_a_pause_the_instant_the_wait_returns_posts_and_writes_nothing_until_it_resumes(tmp_path, monkeypatch):
    # The outer guard between the confirming wait and the rebuff decision is the only one that
    # covers a pause that starts at that instant; the guards before the writes come later.
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.0)
    confirm = host._AFBConfirmGlitterBoost
    started = []

    def pausingConfirm(*args, **kwargs):
        result = confirm(*args, **kwargs)
        host.clock.pauseFor(600.0)  # the user pauses the moment the wait says yes
        started.append(host.clock.time())
        return result

    host._AFBConfirmGlitterBoost = pausingConfirm
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]
    assert host.postedWhilePaused == [False, False]  # nothing was posted while paused
    assert host.clock.pausedTotal >= 600.0 - 0.01  # the pause was waited out, not shut out
    assert [name for name, _, _, _ in host.writes] == ["AFB_dice_cd", "AFB_glitter_cd"]
    assert all(not paused for _, _, _, paused in host.writes)
    # 0.01 s of slack on the fake clock: a write through the pause would be off by 600 s
    resumedAt = started[0] + 600.0
    assert all(when >= resumedAt - 0.01 for _, _, when, _ in host.writes)
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.resets == [((), {})]


def test_a_stop_inside_the_rebuffed_webhook_writes_nothing_behind_the_message(tmp_path, monkeypatch):
    # Stop arrives while the "Rebuffed: Glitter" message goes out: the message is already posted,
    # so nothing may be recorded behind it and the rebuff must not be carried out.
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.0)
    post = host._webhook

    def stoppingWebhook(*args, **kwargs):
        post(*args, **kwargs)
        if args[1] == "Rebuffed: Glitter":
            host.clock.stopped = True  # the user pressed Stop while that message went out

    host.logger.webhook = stoppingWebhook
    assert host._AFBApplyGlitter("sunflower", 4) is False
    assert host.logs == ["Rebuffing: Glitter", "Rebuffed: Glitter"]  # the message still went out
    assert host.writes == []
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]
    assert host.getAFBtiming("AFB_glitter_cd") == host.seeded["AFB_glitter_cd"]
    assert host.resets == []
    assert host.AFBglitter is True and host.cAFBglitter is False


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
    hotbar = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=0.0)
    hotbar.saveAFB = spy
    assert hotbar._AFBApplyGlitter("sunflower", 4) is not False
    press = hotbar.pressTimes[0]
    # two positional arguments, the second being the moment the slot was pressed
    assert calls == [(("AFB_dice_cd", press), {}), (("AFB_glitter_cd", press), {})]


# --- the cooldown starts when the slot was pressed, not when the wait ended ----------------

def test_a_confirmed_rebuff_starts_both_cooldowns_at_the_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4, freshAt=2.0)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert confirmed(host)
    assert host.clock.time() - host.pressTimes[0] >= 2.0  # the message came up well after it
    assert host.getAFBtiming("AFB_dice_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]


def test_an_unconfirmed_press_starts_the_glitter_cooldown_at_the_press(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=4)
    assert host._AFBApplyGlitter("sunflower", 4) is not False
    assert unconfirmed(host)
    assert host.getAFBtiming("AFB_glitter_cd") == host.pressTimes[0]
    assert host.getAFBtiming("AFB_dice_cd") == host.seeded["AFB_dice_cd"]


def test_the_inventory_rebuff_still_starts_its_cooldowns_when_it_writes_them(tmp_path, monkeypatch):
    host = makeMacro(tmp_path, monkeypatch, slot=0, glitterInInventory=True)
    before = host.clock.time()
    assert host._AFBApplyGlitter("sunflower", 0) is not False
    assert host.getAFBtiming("AFB_dice_cd") >= before
