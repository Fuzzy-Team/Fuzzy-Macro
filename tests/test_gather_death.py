import threading
import time
from functools import partial
from types import SimpleNamespace
from unittest.mock import MagicMock, call

import pytest

from modules.macro import gather, inventory, inventory_search, shift_lock
from modules.quest_planning import choose_quest_gather
from test_hotbar import _gatherHost


@pytest.mark.parametrize("matches, gatherSeconds, died, deadly", [
    ([True, True], 40, True, True),
    ([True, True], 200, True, False),
    ([True, False], 14, False, False),  # one close match of other text
], ids=["quick-death", "later-death", "single-match"])
def test_a_death_ends_the_gather(monkeypatch, matches, gatherSeconds, died, deadly):
    """Only mob fights looked for the "died" message, so a gather that ended in a death carried on at the hive."""
    events = []
    host = _gatherHost(monkeypatch, events)
    host.stumpTapDue.return_value = False
    host.stingerHuntDue.return_value = False
    seen = list(matches)
    host.blueTextImageSearch = lambda name: name == "died" and bool(seen) and seen.pop(0)
    elapsed = [gatherSeconds]
    monkeypatch.setattr(gather.GatherSession, "elapsed", lambda self: elapsed[0])

    def run_cycle(*args, **kwargs):  # a pattern long enough for the watcher to look twice
        end = time.time() + 2.5
        while time.time() < end and not (host.died is True):
            time.sleep(0.05)
        cycles.append(1)
        elapsed[0] += 26  # the pattern finishes well after the death was seen
        return "e_lol"

    monkeypatch.setattr(gather.GatherSession, "run_cycle", run_cycle)
    cycles = []
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True}, stopWhen=lambda: bool(cycles))

    assert (("", "Player died", "red", "screen") in [call.args for call in host.logger.webhook.call_args_list]) is died
    assert host.reset.called
    assert host.noteDeadlyField.called is deadly


@pytest.mark.parametrize("stopped", [False, True], ids=["auto-field-boost-due", "stopped"])
def test_a_death_goes_before_other_reasons_to_end_the_gather(monkeypatch, stopped):
    """Anything else due after the pattern ended the gather first, and the field wasn't skipped. A Stop still wins."""
    host = _gatherHost(monkeypatch, [])
    host.stumpTapDue.return_value = False
    host.stingerHuntDue.return_value = False
    host.setdat["Auto_Field_Boost"], host.AFBLIMIT = True, False
    host.canAFBInterruptGather.return_value = True
    host.blueTextImageSearch = lambda name: name == "died"
    monkeypatch.setattr(gather.GatherSession, "elapsed", lambda self: 5)
    cycles = []
    monkeypatch.setattr(gather, "is_stopped", lambda: stopped and bool(cycles))

    def run_cycle(*args, **kwargs):
        end = time.time() + 2.5
        while time.time() < end and host.died is not True:
            time.sleep(0.05)
        cycles.append(1)
        return "e_lol"

    monkeypatch.setattr(gather.GatherSession, "run_cycle", run_cycle)
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True})

    host.noteDeadlyField.assert_called_once_with("pine tree")
    assert not host.AFB.called
    assert host.reset.called is not stopped


def test_a_death_at_mondo_is_left_to_mondo(monkeypatch):
    """Mondo sets died too, and the gather it interrupted then reset a second time, even after a retry that worked."""
    host = _gatherHost(monkeypatch, [])
    host.stumpTapDue.return_value = False
    host.stingerHuntDue.return_value = False
    host.setdat["mondo_buff"] = host.setdat["mondo_buff_interrupt_gathering"] = True
    host.hasMondoRespawned.return_value = True
    host.blueTextImageSearch = lambda name: False
    host.collectMondoBuff.side_effect = lambda **kwargs: setattr(host, "died", True)
    monkeypatch.setattr(gather.GatherSession, "run_cycle", lambda self, *args, **kwargs: "e_lol")

    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True})

    host.collectMondoBuff.assert_called_once_with(mayStay=True)
    assert host.reset.call_args_list == [call(convert=False)]
    assert "Player died" not in [entry.args[1] for entry in host.logger.webhook.call_args_list]


def test_quests_leave_a_deadly_field_alone_for_a_while(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(gather, "time", type("Time", (), {"time": staticmethod(lambda: now[0])}))
    macro = gather.GatherMixin()
    macro.fieldSettings = {"cactus": {"shape": "e_lol"}, "spider": {"shape": "e_lol"}}
    macro.logger = type("Logger", (), {"webhook": lambda *args, **kwargs: None})()
    row = {"title": "beetle brew", "id": ("black bear", 0), "giver": "black bear", "row": 0, "action": "gather_cactus", "kind": "gather",
           "field": "cactus", "color": "any", "status": "incomplete"}
    settings = {"black_bear_quest": True, "fields": [], "fields_enabled": []}

    macro.noteDeadlyField("cactus")
    assert choose_quest_gather([row], settings, macro.questFieldSettings()) is None
    now[0] += gather.DEADLY_FIELD_SECONDS
    assert choose_quest_gather([row], settings, macro.questFieldSettings())["field"] == "cactus"


@pytest.mark.parametrize("seenDuring", ["timers", "hold"])
def test_no_pattern_starts_after_a_death(monkeypatch, seenDuring):
    """A death seen during an inventory search left the next pattern to run, and click, at the hive."""
    host = _gatherHost(monkeypatch, [])
    host.stumpTapDue.return_value = False
    host.stingerHuntDue.return_value = False
    host.blueTextImageSearch = lambda name: False
    patterns, holds = [], []
    monkeypatch.setattr(gather.GatherSession, "run_cycle", lambda self, *args, **kwargs: patterns.append(1) or "e_lol")

    def die():
        host.died = host.diedGathering = True

    if seenDuring == "timers":
        host.useInventoryTimers.side_effect = die
        host.holdGatherClick = lambda: holds.append(1) or True
    else:
        host.holdGatherClick = lambda: die() or True
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True})

    assert not patterns and not holds
    assert host.reset.call_count == 1


@pytest.mark.parametrize("died, presses", [(False, 1), (True, 0)])
def test_an_inventory_search_leaves_the_click_up_after_a_death(monkeypatch, died, presses):
    pressed = []
    monkeypatch.setattr(inventory, "mouse", SimpleNamespace(mouseUp=lambda: None, mouseDown=lambda: pressed.append(1)))
    monkeypatch.setattr(inventory_search, "robloxTakesText", lambda: True)
    host = inventory.InventoryMixin()
    host._inventoryInteractionLock, host._gatherInputLock = threading.RLock(), threading.RLock()
    host.isGathering, host.run, host.died = True, None, False
    host._detect_shift_lock_state_with_retries = lambda: None
    host.moveMouseToDefault = lambda: None
    with host.inventoryInteraction():
        host.died = died
    assert len(pressed) == presses


@pytest.mark.parametrize("infinite, active, mode, reset", [
    (True, False, "normal", True),      # off the field with a full bag, which stood still for three hours
    (True, True, "normal", False),
    (False, False, "normal", False),    # its backpack limit ends this one
    (True, False, "alt", False),
], ids=["stuck", "making-honey", "limited", "alt"])
def test_an_infinite_gather_with_a_full_bag_and_no_honey_resets(monkeypatch, infinite, active, mode, reset):
    host = _gatherHost(monkeypatch, [])
    host.stumpTapDue.return_value = host.stingerHuntDue.return_value = host.blueTextImageSearch.return_value = False
    host.isInactiveHoneyResetPaused.return_value = False
    host.setdat.update(inactive_honey_reset=True, inactive_honey_timeout=0.5, macro_mode=mode)
    host.getBackpack.return_value = 100
    host.isActiveHoney.return_value = active
    monkeypatch.setattr(gather, "FULL_BAG_STUCK_SECONDS", 0.5)
    cycles = []

    def run_cycle(*args, **kwargs):
        time.sleep(2.5)
        cycles.append(1)
        return "e_lol"

    monkeypatch.setattr(gather.GatherSession, "run_cycle", run_cycle)
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True, "infinite_gather": infinite}, stopWhen=lambda: bool(cycles))

    ended = ("Gathering: interrupted", "Inactive Honey Reset (Beta)", "orange", "screen")
    assert (ended in [call.args for call in host.logger.webhook.call_args_list]) is reset


def test_a_gather_waits_for_roblox_when_a_search_ends_with_another_app_in_front(monkeypatch):
    inFront, pressed, shiftLock = [True], [], []
    monkeypatch.setattr(inventory, "mouse", SimpleNamespace(mouseUp=lambda: None, mouseDown=lambda: pressed.append(1)))
    monkeypatch.setattr(inventory_search, "robloxTakesText", lambda: inFront.pop(0) if len(inFront) > 1 else inFront[0])
    monkeypatch.setattr(inventory_search, "sleep", lambda seconds: None)
    host = inventory.InventoryMixin()
    host._inventoryInteractionLock, host._gatherInputLock = threading.RLock(), threading.RLock()
    host.isGathering, host.run, host.died = True, None, False
    host.logger = MagicMock()
    host.checkPauseAndWait = lambda: False
    host._detect_shift_lock_state_with_retries = lambda: {"state": True}
    host.releaseShiftLock = lambda: shiftLock.append(False)
    host.enableShiftLock = lambda: shiftLock.append(True)
    host.moveMouseToDefault = lambda: None

    with host.inventoryInteraction():
        host._robloxAway = True
        inFront[:] = [False, True]

    assert not host._gatherLostRoblox
    assert shiftLock == [False, True] and pressed == [1]


@pytest.mark.parametrize("change", [{"isGathering": False}, {"_gatherLostRoblox": True}])
def test_a_search_does_not_wait_for_a_gather_that_is_already_over(monkeypatch, change):
    monkeypatch.setattr(inventory, "mouse", SimpleNamespace(mouseUp=lambda: None, mouseDown=lambda: None))
    monkeypatch.setattr(inventory_search, "robloxTakesText", lambda: True)
    host = inventory.InventoryMixin()
    host._inventoryInteractionLock, host._gatherInputLock = threading.RLock(), threading.RLock()
    host.isGathering, host.run, host.died = True, None, False
    host._detect_shift_lock_state_with_retries = lambda: None
    host.moveMouseToDefault = lambda: None
    with host.inventoryInteraction():
        host._robloxAway = True
        vars(host).update(change)
        host._waitForRobloxInFront = MagicMock()
    assert not host._waitForRobloxInFront.called


def _losingHost(monkeypatch, when="timers", **options):
    """A gather whose inventory use finds another app in front: its own, or another thread's while it waits or walks."""
    host = _gatherHost(monkeypatch, [], **options)
    host.stumpTapDue.return_value = host.stingerHuntDue.return_value = False
    host.blueTextImageSearch = lambda name: False
    host.reset.side_effect = lambda **kwargs: setattr(host, "location", "spawn")
    host.patterns, host._gatherLostRoblox = [], False

    def lose():
        host._gatherLostRoblox = True

    def acquire():
        host._inventoryInteractionLock.acquire()
        if when == "lock" and host.isGathering is True:
            lose()
        return True

    def run_cycle(self, *args, **kwargs):
        host.patterns.append(1)
        if when == "pattern":
            lose()
        return "e_lol"

    host.acquireInventoryForGather.side_effect = acquire
    host.useInventoryTimers.side_effect = lose if when == "timers" else None
    monkeypatch.setattr(gather.GatherSession, "run_cycle", run_cycle)
    return host


@pytest.mark.parametrize("when", ["timers", "lock", "pattern"])
@pytest.mark.parametrize("due", ["nothing", "cooldown", "field-alt"])
def test_a_search_that_lost_roblox_interrupts_the_gather(monkeypatch, when, due):
    host = _losingHost(monkeypatch, when)
    monkeypatch.setattr(gather, "is_field_alt", lambda settings: due == "field-alt")
    monkeypatch.setattr(gather, "field_alt_leave_reason", lambda *args: "moved" if host._gatherLostRoblox else None)
    monkeypatch.setattr(gather.settingsManager, "loadSettings", lambda: host.setdat)
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True},
                              stopWhen=lambda: due == "cooldown" and host._gatherLostRoblox)

    titles = [call.args[0] for call in host.logger.webhook.call_args_list]
    assert "Gathering: interrupted" in titles
    assert not {"Cooldown gathering finished", "Gathering: Ended"} & set(titles)
    assert len(host.patterns) == host.holdGatherClick.call_count == (when == "pattern")
    assert host.isGathering is False and host.moveMouseToDefault.called  # the normal cleanup
    host.reset.assert_called_once_with()


def test_the_gather_after_a_lost_one_starts_from_the_hive(monkeypatch):
    host = _losingHost(monkeypatch)
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True})
    startedFrom = []
    host.travelToField.side_effect = lambda *args, **kwargs: startedFrom.append(host.location)
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True})
    assert startedFrom == ["spawn"]


@pytest.mark.parametrize("setting", [True, False])
@pytest.mark.parametrize("on", [True, False])
def test_shift_lock_ends_off_after_a_lost_gather(monkeypatch, setting, on):
    """Whatever the gather had it set to, as it can be toggled by hand meanwhile."""
    host = _losingHost(monkeypatch, shift_lock=setting)
    game = {"on": False}
    monkeypatch.setattr(shift_lock, "mouse", SimpleNamespace(moveTo=lambda *args: None))
    monkeypatch.setattr(shift_lock, "time", SimpleNamespace(sleep=lambda seconds: None))
    host.keyboard.press = lambda key, **kwargs: key == "shift" and game.update(on=not game["on"])
    host._detect_shift_lock_state_with_retries = lambda: {"state": game["on"]}
    for name in ("ensure_shift_lock_off", "enableShiftLock", "releaseShiftLock", "disableShiftLock"):
        setattr(host, name, partial(getattr(shift_lock.ShiftLockMixin, name), host))

    def lose():
        assert game["on"] is setting
        game["on"] = on
        host._gatherLostRoblox = True

    host.useInventoryTimers.side_effect = lose
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True})
    assert game["on"] is host._gatherShiftLockEnabled is False


def test_a_gather_that_kept_roblox_is_not_interrupted(monkeypatch):
    host = _losingHost(monkeypatch, when=None)
    host.isBalloonEveryDue.return_value, host.getBackpack.return_value = False, 0
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True}, stopWhen=lambda: len(host.patterns) == 2)
    titles = [call.args[0] for call in host.logger.webhook.call_args_list]
    assert "Cooldown gathering finished" in titles and "Gathering: interrupted" not in titles
    assert len(host.patterns) == host.holdGatherClick.call_count == 2 and not host.ensure_shift_lock_off.called
