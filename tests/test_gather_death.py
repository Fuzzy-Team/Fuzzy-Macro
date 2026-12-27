import threading
import time
from types import SimpleNamespace

import pytest

from modules.macro import gather, inventory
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


def test_quests_leave_a_deadly_field_alone_for_a_while(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(gather, "time", type("Time", (), {"time": staticmethod(lambda: now[0])}))
    macro = gather.GatherMixin()
    macro.fieldSettings = {"cactus": {"shape": "e_lol"}, "spider": {"shape": "e_lol"}}
    macro.logger = type("Logger", (), {"webhook": lambda *args, **kwargs: None})()
    row = {"id": ("black bear", 0), "giver": "black bear", "row": 0, "action": "gather_cactus", "kind": "gather",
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
        host.died = True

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
    host = inventory.InventoryMixin()
    host._inventoryInteractionLock, host._gatherInputLock = threading.RLock(), threading.RLock()
    host.isGathering, host.run, host.died = True, None, False
    host._detect_shift_lock_state_with_retries = lambda: None
    host.moveMouseToDefault = lambda: None
    with host.inventoryInteraction():
        host.died = died
    assert len(pressed) == presses
