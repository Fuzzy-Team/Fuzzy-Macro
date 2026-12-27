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

    def time(self):
        return self.now

    def monotonic(self):
        return self.elapsed

    def paused_seconds(self):
        return self.pausedTotal

    def unpaused(self):
        return self.elapsed - self.pausedTotal

    def sleep(self, seconds):
        remaining = max(0.0, float(seconds))
        while remaining > 0:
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
    `failAfterPress` makes every read that follows the press raise, as a broken screen read would.
    """

    def __init__(self, clock, before=False, clearsAt=0.0, freshAt=None, maxReads=4000,
                 failAfterPress=False):
        self.clock = clock
        self.before = before
        self.clearsAt = clearsAt
        self.freshAt = freshAt
        self.maxReads = maxReads
        self.failAfterPress = failAfterPress
        self.pressedAt = None
        self.reads = 0

    def read(self):
        self.reads += 1
        if self.reads > self.maxReads:
            raise FeedSpinOut("the macro kept reading the blue text")
        if self.pressedAt is None:
            return self.before
        if self.failAfterPress:
            raise RuntimeError("the screen read failed")
        since = self.clock.unpaused() - self.pressedAt
        if self.before and since < self.clearsAt:
            return True
        return self.freshAt is not None and since >= self.freshAt


class Host(afbModule.AFBMixin):
    """The real AFB mixin over stand-ins for the screen, the keyboard, travel and the inventory."""

    def __init__(self, clock, feed, slot, glitterInInventory=False):
        self.clock = clock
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
        self.pressed = []
        self.readsAt = []
        self.resets = []
        self.inventoryToggles = []
        self.clickedYes = 0
        self.logger = types.SimpleNamespace(webhook=self._webhook)
        self.keyboard = types.SimpleNamespace(press=self._press)

    def _webhook(self, *args, **kwargs):
        self.logs.append(args[1] if len(args) > 1 else "")

    def _press(self, key):
        self.pressed.append(str(key))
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
              stopAfterPress=False, interruptAt=None, readFailsAfterPress=False):
    """A host whose AFB timings are written into this test's tmp_path, never the user's data."""
    clock = FakeClock(pauseAt=pauseAt, pauseLength=pauseLength, interruptAt=interruptAt)
    feed = BlueFeed(clock, before=before, clearsAt=clearsAt, freshAt=freshAt,
                    failAfterPress=readFailsAfterPress)
    host = Host(clock, feed, slot, glitterInInventory=glitterInInventory)
    host.seeded = {"AFB_dice_cd": clock.time() - 120, "AFB_glitter_cd": clock.time() - 120}
    afbModule.settingsManager.saveDict(str(tmp_path / "AFB.txt"), {
        **host.seeded, "AFB_limit": clock.time(),
    })
    monkeypatch.setattr(afbModule.settingsManager, "getUserDataPath",
                        lambda filename: str(tmp_path / filename))
    monkeypatch.setattr(afbModule, "time", clock)
    monkeypatch.setattr(afbModule, "paused_seconds", clock.paused_seconds, raising=False)
    monkeypatch.setattr(afbModule, "is_stopped",
                        (lambda: feed.pressedAt is not None) if stopAfterPress else (lambda: False))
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
