import time

import pytest

from modules.macro import gather
from modules.quest_planning import choose_quest_gather
from test_hotbar import _gatherHost


@pytest.mark.parametrize("matches, gatherSeconds, died, deadly", [
    ([True, True], 14, True, True),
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
    monkeypatch.setattr(gather.GatherSession, "elapsed", lambda self: gatherSeconds)

    def run_cycle(*args, **kwargs):  # a pattern long enough for the watcher to look twice
        end = time.time() + 2.5
        while time.time() < end and not (host.died is True):
            time.sleep(0.05)
        cycles.append(1)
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
