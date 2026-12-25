from types import SimpleNamespace

import pytest

from modules.macro import quests


def giver(monkeypatch, popupAfterDialog):
    """A quest visit where the hand-in pop-up shows after the given dialog, or never for 0."""
    events = []
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = quests.QuestMixin()
    macro.goToQuestGiver = lambda *args: True
    macro.clickdialog = lambda: events.append("dialog")
    macro.keyboard = SimpleNamespace(press=lambda key: events.append(key))
    macro.logger = SimpleNamespace(webhook=lambda *args, **kwargs: events.append("notice"))
    macro.clickYes = lambda detectOnly: events.count("dialog") == popupAfterDialog and "no" not in events
    macro.clickNo = lambda: events.append("no") or True
    macro.reset = lambda: events.append("reset")
    macro.findQuest = lambda questGiver: ["gather_clover"]
    return macro, events


@pytest.mark.parametrize("popupAfterDialog, expected", [
    (1, ["dialog", "notice", "no", "reset"]),
    (2, ["dialog", "e", "e", "dialog", "notice", "no", "reset"]),
])
def test_a_hand_in_that_takes_items_is_answered_no(monkeypatch, popupAfterDialog, expected):
    macro, events = giver(monkeypatch, popupAfterDialog)
    assert macro.getNewQuest("mother bear", True) == quests.HAND_IN_DECLINED
    assert events == expected


def test_a_normal_hand_in_gets_the_next_quest(monkeypatch):
    macro, events = giver(monkeypatch, 0)
    assert macro.getNewQuest("mother bear", True) == ["gather_clover"]
    assert "no" not in events
