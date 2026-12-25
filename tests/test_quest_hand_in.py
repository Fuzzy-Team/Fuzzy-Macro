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
    macro.setdat = {}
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


@pytest.mark.parametrize("lines, clicked", [
    (["Mother Bear will take these", "stickers to complete the quest.", "Continue?"], False),
    (["quest. Continue?", "Mother Bear will take these"], False),
    ([""], False),
    (["Are you sure you want to use 1 Silver Egg?"], True),
])
def test_yes_is_never_pressed_on_a_hand_in(monkeypatch, lines, clicked):
    macro, clicks = yesBox(monkeypatch, lines)
    macro.clickYes()
    assert bool(clicks) is clicked


def test_no_thread_presses_yes_during_a_quest_visit(monkeypatch):
    macro, clicks = yesBox(monkeypatch, ["Are you sure you want to use 1 Glitter?"])
    macro.talkingToQuestGiver = True
    macro.clickYes()
    assert not clicks


def yesBox(monkeypatch, lines):
    clicks = []
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: [[None, (line, 1)] for line in lines])
    monkeypatch.setattr(screen, "mssScreenshotNP", lambda x, y, w, h: np.zeros((h, w, 4), np.uint8))
    monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: (1, (10, 10)))
    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screen.mouse, "moveTo", lambda *args: None)
    monkeypatch.setattr(screen.mouse, "moveBy", lambda *args: None)
    monkeypatch.setattr(screen.mouse, "click", lambda: clicks.append("yes"))
    macro = screen.ScreenMixin()
    macro.run = None
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600, multi=1)
    macro.adjustImage = lambda *args: None
    return macro, clicks


@pytest.mark.parametrize("lines, clicked", [
    (["Mother Bear will take these", "stickers to complete the quest.", "Continue?"], True),
    (["Are you sure you want to use 1 Silver Egg?"], False),
    ([""], False),
])
def test_allowing_items_presses_yes_only_on_a_hand_in(monkeypatch, lines, clicked):
    macro, clicks = yesBox(monkeypatch, lines)
    button = np.zeros((265, 580, 3), np.uint8)
    button[150:200, 60:200] = (60, 160, 40)
    monkeypatch.setattr(screen, "mssScreenshotNP", lambda x, y, w, h:
                        np.dstack([button, button[:, :, 0]]) if h == 265 else np.zeros((h, w, 4), np.uint8))
    macro.talkingToQuestGiver = True
    macro._noButton = lambda: (500, 300)
    assert macro.acceptHandIn() is clicked
    assert bool(clicks) is clicked


@pytest.mark.parametrize("allowed", [True, False])
def test_the_toggle_decides_what_a_hand_in_answers(monkeypatch, allowed):
    macro, events = giver(monkeypatch, 1)
    macro.setdat = {"quest_give_items": allowed}
    macro.acceptHandIn = lambda: events.count("dialog") == 1 and "yes" not in events and not events.append("yes")
    macro.clickdialog = lambda mustFindDialog=False: events.append("after yes" if mustFindDialog else "dialog")
    result = macro.getNewQuest("mother bear", True)
    assert (result == quests.HAND_IN_DECLINED) is not allowed
    assert ("yes" in events) is allowed and ("no" in events) is not allowed


def test_dialogue_without_a_box_is_never_answered_yes(monkeypatch):
    macro, clicks = yesBox(monkeypatch, ["Come back when the quest is complete."])
    macro._noButton = lambda: None
    assert not macro.acceptHandIn()
    assert not clicks


def test_one_missed_read_does_not_block_yes(monkeypatch):
    macro, clicks = yesBox(monkeypatch, [])
    reads = [[], [[None, ("Use 1 Silver Egg?", 1)]]]
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: reads.pop(0))
    assert not macro._isQuestHandInBox()
