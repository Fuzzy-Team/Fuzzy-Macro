from types import SimpleNamespace

import numpy as np
import pytest

from modules.macro import quests, screen


def giver(monkeypatch, popupAfterDialog):
    """A quest visit where the hand-in pop-up shows after that many dialogs, or never for None."""
    events = []
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = quests.QuestMixin()
    macro.goToQuestGiver = lambda *args: True
    macro.clickdialog = lambda: events.append("dialog")
    macro.keyboard = SimpleNamespace(press=lambda key: events.append(key))
    macro.logger = SimpleNamespace(webhook=lambda *args, **kwargs: events.append("notice"))
    def clickNo():
        if events.count("dialog") != popupAfterDialog or "no" in events:
            return False
        events.append("no")
        return True

    macro.clickNo = clickNo
    macro.reset = lambda: events.append("reset")
    macro.findQuest = lambda questGiver: ["gather_clover"]
    return macro, events


@pytest.mark.parametrize("popupAfterDialog, expected", [
    (0, ["no", "notice", "reset"]),
    (1, ["dialog", "no", "notice", "reset"]),
    (2, ["dialog", "e", "e", "dialog", "no", "notice", "reset"]),
])
def test_a_hand_in_that_takes_items_is_answered_no(monkeypatch, popupAfterDialog, expected):
    macro, events = giver(monkeypatch, popupAfterDialog)
    assert macro.getNewQuest("mother bear", True) == quests.HAND_IN_DECLINED
    assert events == expected


def test_a_normal_hand_in_gets_the_next_quest(monkeypatch):
    macro, events = giver(monkeypatch, None)
    assert macro.getNewQuest("mother bear", True) == ["gather_clover"]
    assert "no" not in events


@pytest.mark.parametrize("text, clicked", [
    ("Mother Bear will take these stickers to complete the quest. Continue?", False),
    ("Are you sure you want to use 1 Silver Egg?", True),
])
def test_yes_is_never_pressed_on_a_hand_in(monkeypatch, text, clicked):
    clicks = []
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: [[None, (text, 1)]])
    monkeypatch.setattr(screen, "mssScreenshotNP", lambda *args: np.zeros((265, 580, 4), np.uint8))
    monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: (1, (10, 10)))
    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    macro = screen.ScreenMixin()
    macro.run = None
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600, multi=1)
    macro.adjustImage = lambda *args: None
    macro._clickYesAt = lambda *args, **kwargs: clicks.append("yes") or True
    macro.clickYes()
    assert bool(clicks) is clicked
