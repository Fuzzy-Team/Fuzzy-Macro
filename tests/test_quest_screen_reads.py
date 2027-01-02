import threading
from types import SimpleNamespace

import pytest

from modules.macro import quests


def test_the_scan_reads_ahead_and_leaves_unstarted_screens_to_whoever_asks(monkeypatch):
    started, release, reads = threading.Event(), threading.Event(), []

    def slowRead(screen):
        reads.append(screen[0])
        if screen == ["first"]:
            started.set()
            release.wait(10)
        return screen

    # the list ends after three screens
    scrolls = iter([(["second"], 50), (["third"], 50), (["third"], 0)])
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", lambda *args: ["first"])
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    engineLoads = []
    monkeypatch.setattr(quests.ocr, "loadOcrEngine", lambda: engineLoads.append(threading.get_ident()))
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600)
    macro.readQuestTitles = slowRead
    macro._scrollQuestsToTop = lambda: True
    macro.questScrollStep = lambda screen: 1
    macro.scrollQuestList = lambda screen, notches: started.wait(10) and next(scrolls)
    macro.toggleInventory = lambda state: None
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None

    first, second, third = macro.captureQuestScreenshots()
    # the engine loads on this (main) thread before any background read starts
    assert engineLoads == [threading.get_ident()]
    # the scan ended while the first screen was still being read
    assert started.wait(10) and reads == ["first"]
    assert macro.readQuestScreen(second) == ["second"]
    release.set()
    assert macro.readQuestScreen(first) == ["first"]
    assert reads == ["first", "second"]
    # screens that have been read are no longer held
    assert list(macro.questReads) == [id(third)]


def test_onnx_and_easyocr_reads_run_one_at_a_time(monkeypatch):
    import time

    import numpy as np

    from modules.screen import ocr, onnx_ocr

    lock, state = threading.Lock(), {"inside": 0, "worst": 0}

    def timed():
        with lock:
            state["inside"] += 1
            state["worst"] = max(state["worst"], state["inside"])
        time.sleep(0.05)
        with lock:
            state["inside"] -= 1
        return []

    monkeypatch.setattr(onnx_ocr, "readText", lambda img: timed())

    class FakeEasyReader:
        def readtext(self, img):
            return timed()

    monkeypatch.setattr(ocr, "easyocrReader", FakeEasyReader())

    threads = [
        threading.Thread(target=ocr.ocrOnnx, args=("img",)),
        threading.Thread(target=ocr.ocrEasy, args=(np.zeros((2, 2)),)),
        threading.Thread(target=ocr.ocrOnnx, args=("img",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    assert state["worst"] == 1


# lines as read from a 1920x1080 game window showing Black Bear's choice, relative to the capture
GIVE = [[[119, 234], [372, 234], [372, 260], [119, 260]], ("• Give Present to Black Bear.", 1.0)]
TALK = [[[117, 281], [301, 281], [301, 301], [117, 301]], ("• Talk to Black Bear.", 1.0)]
TALK_LINE = (640 + (117 + 301) // 2, 540 + (281 + 301) // 2)


def dialogMacro(monkeypatch, screens, multi=1):
    """A macro whose dialog area reads as screens[0], moving to the next screen on each click."""
    clicks, position = [], [(0, 0)]

    def click():
        clicks.append(position[0])
        if len(screens) > 1:
            screens.pop(0)

    monkeypatch.setattr(quests, "mssScreenshot", lambda x, y, w, h: SimpleNamespace(width=w * multi))
    monkeypatch.setattr(quests.ocr, "ocrRead", lambda img: [
        [[[px * multi, py * multi] for px, py in box], text] for box, text in screens[0]])
    monkeypatch.setattr(quests, "average_hash", lambda img: 0 if screens[0] else 100)
    monkeypatch.setattr(quests, "locateImageOnScreen", lambda *args, **kwargs: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests, "time", SimpleNamespace(sleep=lambda seconds: None, time=lambda: 0.0))
    monkeypatch.setattr(quests.mouse, "moveTo", lambda x, y: position.__setitem__(0, (x, y)))
    monkeypatch.setattr(quests.mouse, "moveBy", lambda *args: None)
    monkeypatch.setattr(quests.mouse, "click", click)
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, multi=multi)
    macro.adjustImage = lambda *args: None
    # Yes clicks can be refused during a quest visit, so the choice can't rely on them
    macro._clickYesAt = lambda *args, **kwargs: None
    return macro, clicks


@pytest.mark.parametrize("multi", [1, 2])
def test_the_present_choice_is_answered_with_talk_to(monkeypatch, multi):
    macro, clicks = dialogMacro(monkeypatch, [[GIVE, TALK], []], multi)
    macro.clickdialog()
    assert clicks[0] == TALK_LINE
    assert clicks[1:] and all(spot == (960, clicks[-1][1]) for spot in clicks[1:])


def test_a_talk_to_click_that_does_not_take_is_tried_again_before_anything_else(monkeypatch):
    macro, clicks = dialogMacro(monkeypatch, [[GIVE, TALK], [GIVE, TALK], []])
    macro.clickdialog()
    assert clicks[:2] == [TALK_LINE, TALK_LINE]


def test_a_bullet_read_as_a_letter_is_still_the_choice(monkeypatch):
    lines = [[box, (text.replace("•", "o"), 1.0)] for box, (text, _) in (GIVE, TALK)]
    macro, clicks = dialogMacro(monkeypatch, [lines, []])
    macro.clickdialog()
    assert clicks[0] == TALK_LINE


def test_the_present_choice_is_left_alone_when_talk_to_cannot_be_read(monkeypatch):
    macro, clicks = dialogMacro(monkeypatch, [[GIVE]])
    macro.clickdialog()
    assert clicks == []


def test_only_the_line_right_under_give_present_is_talk_to(monkeypatch):
    later = [[[117, 420], [301, 420], [301, 440], [117, 440]], ("Go talk to Mother Bear", 1.0)]
    nearer = [[[117, 330], [301, 330], [301, 350], [117, 350]], ("To talk to me again", 1.0)]
    macro, clicks = dialogMacro(monkeypatch, [[nearer, GIVE, TALK], []])
    macro.clickdialog()
    assert clicks[0] == TALK_LINE

    macro, clicks = dialogMacro(monkeypatch, [[GIVE, later]])
    macro.clickdialog()
    assert clicks == []


def test_a_choice_that_cannot_be_read_is_not_a_hand_in(monkeypatch):
    macro, clicks = dialogMacro(monkeypatch, [[GIVE]])
    resets = []
    macro.goToQuestGiver = lambda *args: True
    macro.reset = lambda **kwargs: resets.append(kwargs)
    macro.setdat, macro.clickNo = {}, lambda: False
    assert macro.getNewQuest("black bear", True) is False
    assert clicks == [] and resets == [{"convert": False}]


@pytest.mark.parametrize("box_still_open", [True, False])
def test_a_dialog_that_clicks_do_not_close_is_reported(monkeypatch, box_still_open):
    macro, clicks = dialogMacro(monkeypatch, [[TALK]])
    # only the confident search sees a box that is really there
    monkeypatch.setattr(quests, "locateImageOnScreen",
                        lambda img, x, y, w, h, threshold, **kwargs: (1, (0, 0)) if box_still_open and threshold == 0.8 else None)
    nudges, messages = [], []
    monkeypatch.setattr(quests.mouse, "moveBy", lambda *args: nudges.append(len(clicks)))
    macro.logger = SimpleNamespace(webhook=lambda title, text, *args: messages.append(text))

    if box_still_open:
        with pytest.raises(quests.QuestDialogStuck):
            macro.clickdialog()
    else:
        assert macro.clickdialog() is None
    assert len(clicks) == 80 and nudges == [20, 40, 60]
    assert bool(messages) is box_still_open


def test_a_quest_visit_stuck_on_a_dialog_rejoins(monkeypatch):
    macro, clicks = dialogMacro(monkeypatch, [[TALK]])
    rejoins = []

    def stuck():
        raise quests.QuestDialogStuck

    macro.goToQuestGiver = lambda *args: True
    macro.clickdialog, macro.handInDeclined = stuck, lambda giver: False
    macro.rejoin = lambda **kwargs: rejoins.append(macro.talkingToQuestGiver)
    macro.reset = lambda **kwargs: pytest.fail("a reset can't close the dialog")

    assert macro.getNewQuest("polar bear", True) is False
    assert rejoins == [False]


def test_quest_webhook_uses_player_facing_names():
    body = quests.formatQuestReport(["pollen_conversion", "donate_1_star jelly"],
                                    ["gathergoo_rose", "manual_let lobs bounce 400 times", "use_400_jellybean"],
                                    ["pairs_80", "gatherpetal_pine_tree", "unknown_action"])
    assert body == ("**Completed Objectives:**\nComplete Honey Conversion Links\nDonate 1 Star Jelly to the Wind Shrine"
                    "\n\n**Incomplete Objectives:**\nCollect Goo in Rose\nLet Lobs Bounce 400 Times (manual)\nUse 400 Jelly Beans"
                    "\n\n**Unread Objectives:**\nMatch 80 Memory Match pairs\nGather Petals in Pine Tree Field\nunknown_action")
    assert quests.quest_title_label("spirit bear's galentine's shrine") == "Spirit Bear's Galentine's Shrine"


@pytest.mark.parametrize("action, label", [
    ("feed_*_blueberry", "Feed Blueberries to Bees"),
    ("feed_1_treat", "Feed 1 Treat to Bees"),
    ("kill_1_werewolf", "Defeat 1 Werewolf"),
    ("kill_10_fireant", "Defeat 10 Fire Ants"),
    ("pollengoo_any", "Collect Goo"),
    ("collect_blue-booster", "Use the Blue Booster"),
    ("challenge_ant", "Play the Ant Challenge"),
    ("use_1_unknown", "use_1_unknown"),
])
def test_quest_report_preserves_objective_details(action, label):
    assert quests.objectiveLabel(action) == label
