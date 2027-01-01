import contextlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from modules.macro import afb, collectibles, inventory, quests, screen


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
    (["Mother Bear will take these stickers."], False),
    (["quest. Continue?", "Mother Bear will take these"], False),
    ([""], False),
    (["Are you sure you want to use 1 Silver Egg?"], True),
    (["Add Gingerbread Bear Sticker?"], True),
    (["Mother Bear"], False),
    (["Mother Bear will"], False),
    (["Use Glue?"], True),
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
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: [[[[0, row]], (line, 1)] for row, line in enumerate(lines)])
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
    (["Mother Bear will take these", "blueberries to complete the", "quest. Continue?"], True),
    (["Black Bear will take these", "stickers to complete the quest."], False),
    (["Abandon this quest?"], False),
    (["Use a ticket to complete the quest?"], False),
    (["Mother Bear will take your hive slot. Complete?"], False),
    (["Are you sure you want to use 1 Silver Egg?"], False),
    ([""], False),
])
def test_allowing_items_presses_yes_only_on_that_givers_hand_in(monkeypatch, lines, clicked):
    macro, clicks = yesBox(monkeypatch, lines)
    button = np.zeros((385, 580, 4), np.uint8)
    button[270:320, 60:200, :3] = (60, 160, 40)
    monkeypatch.setattr(screen, "mssScreenshotNP", lambda x, y, w, h: button)
    macro.talkingToQuestGiver = True
    macro._noButton = lambda: None if clicks else (500, 300)
    assert macro.acceptHandIn("mother bear") is clicked
    assert bool(clicks) is clicked


@pytest.mark.parametrize("giverName", ["onett", "honey bee", "bucko bee", "riley bee"])
def test_only_bears_are_ever_given_items(monkeypatch, giverName):
    macro, events = giver(monkeypatch, 1)
    macro.setdat = {"quest_give_items": True}
    macro.acceptHandIn = lambda name: pytest.fail("asked to press Yes")
    assert macro.getNewQuest(giverName, True) == quests.HAND_IN_DECLINED


@pytest.mark.parametrize("allowed", [True, False])
def test_the_toggle_decides_what_a_hand_in_answers(monkeypatch, allowed):
    macro, events = giver(monkeypatch, 1)
    macro.setdat = {"quest_give_items": allowed}
    macro.acceptHandIn = lambda name: events.count("dialog") == 1 and "yes" not in events and not events.append("yes")
    macro.clickdialog = lambda mustFindDialog=False: events.append("after yes" if mustFindDialog else "dialog")
    result = macro.getNewQuest("mother bear", True)
    assert (result == quests.HAND_IN_DECLINED) is not allowed
    assert ("yes" in events) is allowed and ("no" in events) is not allowed


@pytest.mark.parametrize("beesmas, given", [(True, False), (False, True)])
def test_nothing_is_given_while_a_beesmas_quest_left_alone_could_be_asking(monkeypatch, beesmas, given):
    macro, _ = giver(monkeypatch, 1)
    macro.setdat = {"quest_give_items": True, "quest_beesmas": False}
    macro.beesmasOn = lambda: beesmas
    macro.acceptHandIn = lambda name: True
    macro.clickdialog = lambda mustFindDialog=False: None
    assert macro.giveHandIn("science bear") is given


def test_dialogue_without_a_box_is_never_answered_yes(monkeypatch):
    macro, clicks = yesBox(monkeypatch, ["Come back when the quest is complete."])
    macro._noButton = lambda: None
    assert not macro.acceptHandIn("mother bear")
    assert not clicks


def test_one_missed_read_does_not_block_yes(monkeypatch):
    macro, clicks = yesBox(monkeypatch, [])
    reads = [[], [[None, ("Use 1 Silver Egg?", 1)]]]
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda img: reads.pop(0))
    assert not macro._isQuestHandInBox()


def collectible(monkeypatch, lines, **setdat):
    """A collectible facing a real Yes button and a box that reads as `lines`."""
    macro, clicks = yesBox(monkeypatch, lines)
    saved, events = [], []
    monkeypatch.setattr(collectibles.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "locateImageOnScreen", lambda *args, **kwargs: (1, (0, 0)))
    monkeypatch.setattr(collectibles.mouse, "moveTo", lambda *args: None)
    monkeypatch.setattr(collectibles.mouse, "moveBy", lambda *args: None)
    monkeypatch.setattr(collectibles.mouse, "click", lambda: None)
    monkeypatch.setattr(collectibles.settingsManager, "saveProfileSetting", lambda *args: saved.append(args))

    class Macro(screen.ScreenMixin, collectibles.CollectiblesMixin):
        pass

    macro.__class__ = Macro
    macro.setdat = setdat
    macro.clickNo = lambda: events.append("no")
    macro.keyboard = SimpleNamespace(press=lambda key: None, walk=lambda *args: None)
    macro.logger = SimpleNamespace(webhook=lambda title, text, *args, **kwargs: events.append(text))
    macro.updateGUI = SimpleNamespace(value=0)
    macro.saveTiming = lambda name: events.append("retry later")
    return macro, saved, events, clicks


def runPrinter(macro, monkeypatch):
    monkeypatch.setattr(collectibles.mouse, "click", lambda: None)
    macro.set_task_status = lambda *args, **kwargs: None
    macro.walkPath = lambda folder, place: None
    macro.travelToField = lambda *args, **kwargs: True
    macro.runPath = lambda path: None
    macro.isBesideE = lambda words: True
    macro.collectStickerPrinter()


def runStack(macro, monkeypatch):
    monkeypatch.setattr(collectibles, "mssScreenshot", lambda *args: None)
    assert macro.claimStickerStack() is False


@pytest.mark.parametrize("run, setting, extra", [
    (runPrinter, "sticker_printer", {"sticker_printer_egg": "silver"}),
    (runStack, "sticker_stack", {"sticker_stack_item": "ticket"}),
])
@pytest.mark.parametrize("showing", [True, False])
def test_only_a_missing_yes_button_switches_a_collectible_off(monkeypatch, run, setting, extra, showing):
    macro, saved, events, _ = collectible(monkeypatch, [""], **{setting: True}, **extra)
    if not showing:
        monkeypatch.setattr(screen, "locateImageInScreen", lambda *args: None)
        monkeypatch.setattr(screen, "mssScreenshotNP", lambda x, y, w, h: np.zeros((h, w, 4), np.uint8))
    run(macro, monkeypatch)
    assert saved == ([] if showing else [(setting, False)])
    assert ("no" in events) is showing
    assert not any("Claimed" in str(event) or "Activated" in str(event) for event in events)


@pytest.mark.parametrize("answer, used", [(None, None), (True, True)])
def test_an_item_is_not_reported_used_when_yes_is_left_alone(monkeypatch, answer, used):
    monkeypatch.setattr(inventory.mouse, "moveTo", lambda *args: None)
    monkeypatch.setattr(inventory.mouse, "moveBy", lambda *args, **kwargs: None)
    monkeypatch.setattr(inventory.mouse, "click", lambda: None)
    macro = inventory.InventoryMixin()
    events = []
    macro.inventoryInteraction = contextlib.nullcontext
    macro.checkPauseAndWait = lambda: False
    macro.robloxWindow = SimpleNamespace(mx=0, my=0)
    macro._otherItemInBox = lambda name: None
    macro._noButton = lambda: None
    macro.clickYes = lambda: answer
    macro.clickNo = lambda: events.append("no")
    macro.toggleInventory = lambda state: None
    assert macro.useItemInInventory(x=1, y=1) is used
    assert events == ([] if used else ["no"])


def test_a_click_that_leaves_the_box_up_is_not_a_hand_in(monkeypatch):
    macro, clicks = yesBox(monkeypatch, ["Mother Bear will take these", "stickers to complete the quest."])
    button = np.zeros((385, 580, 4), np.uint8)
    button[270:320, 60:200, :3] = (60, 160, 40)
    monkeypatch.setattr(screen, "mssScreenshotNP", lambda x, y, w, h: button)
    macro._noButton = lambda: (500, 300)
    assert not macro.acceptHandIn("mother bear")


def test_the_reset_after_a_visit_may_use_items_again(monkeypatch):
    for popupAfterDialog in (0, 1, 2, None):
        macro, events = giver(monkeypatch, popupAfterDialog)
        del macro.goToQuestGiver  # the real one starts the visit
        monkeypatch.setattr(quests, "time", SimpleNamespace(sleep=lambda seconds: None, time=lambda: 0.0))
        macro.travelToField = macro.isBesideE = lambda *args, **kwargs: True
        macro.runPath = lambda path: None
        macro.walkPath = lambda folder, place: None
        duringVisit, duringReset = [], []
        press, dialog = macro.keyboard.press, macro.clickdialog
        macro.keyboard.press = lambda key: (duringVisit.append(macro.talkingToQuestGiver), press(key))
        macro.clickdialog = lambda: (duringVisit.append(macro.talkingToQuestGiver), dialog())
        macro.reset = lambda **kwargs: duringReset.append(macro.talkingToQuestGiver)
        macro.getNewQuest("polar bear", True)
        assert duringVisit and all(duringVisit)
        assert duringReset == [False]


def test_no_item_is_used_while_a_giver_is_talking():
    macro = inventory.InventoryMixin()
    macro.talkingToQuestGiver = True
    # anything it touched would raise: the macro has no window, mouse target or No button
    assert macro.useItemInInventory("glitter") is None


def test_green_scenery_after_the_sticker_stack_confirms_is_not_a_failure(monkeypatch, tmp_path):
    cooldown = tmp_path / "sticker_stack.txt"
    cooldown.write_text("0")
    macro, saved, events, _ = collectible(monkeypatch, [""], sticker_stack=True, sticker_stack_item="ticket")
    answers = iter([True, None])
    macro.clickYes = lambda **kwargs: next(answers)
    macro._noButton = lambda: None
    monkeypatch.setattr(collectibles, "mssScreenshot", lambda *args: None)
    monkeypatch.setattr(collectibles.settingsManager, "ensureUserFile", lambda name: str(cooldown))
    monkeypatch.setattr(collectibles.settingsManager, "saveUserText", lambda *args: None)
    assert macro.claimStickerStack() is True
    assert "no" not in events and saved == []


@pytest.mark.parametrize("coords", [(1, 1), None])
def test_afb_goes_back_to_dice_when_glitter_cannot_be_confirmed(monkeypatch, coords):
    monkeypatch.setattr(afb, "is_stopped", lambda: False)
    macro = afb.AFBMixin()
    macro.AFBglitter = macro.cAFBglitter = True
    macro.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    macro.findItemInInventory = lambda name: coords
    macro.useItemInInventory = lambda *args, **kwargs: None
    macro.travelToField = macro.goToField = lambda *args: True
    macro.toggleInventory = lambda state: None
    macro.reset = lambda **kwargs: None
    macro.saveAFB = lambda name: pytest.fail("counted as used")
    assert macro._AFBApplyGlitter("clover", 0) is False
    assert not macro.AFBglitter and not macro.cAFBglitter


@pytest.mark.parametrize("coords", [(1, 1), None])
def test_afb_counts_glitter_that_was_used(monkeypatch, coords):
    monkeypatch.setattr(afb, "is_stopped", lambda: False)
    macro = afb.AFBMixin()
    saved = []
    macro.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    macro.findItemInInventory = lambda name: coords
    used = []
    macro.useItemInInventory = lambda *args, **kwargs: not used.append("glitter")
    macro.travelToField = lambda *args: True
    macro.goToField = lambda field: True
    macro.toggleInventory = lambda state: None
    macro.saveAFB = saved.append
    macro.reset = lambda **kwargs: None
    macro.afb = False
    macro._AFBApplyGlitter("clover", 0)
    assert used == ["glitter"]
    assert "AFB_glitter_cd" in saved


def test_the_gui_does_not_load_the_ocr_code():
    code = "import sys, modules.macro_loop; sys.exit('modules.screen.ocr' in sys.modules)"
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1] / "src", check=True, timeout=60)
