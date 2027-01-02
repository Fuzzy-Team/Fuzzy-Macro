"""Finished quests that were not handed in, event titles read as normal quests, and the timed bears' hour."""
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image

from modules.macro import quests
from test_quest_rows_below import FLOOR, ROWS, VIEW, fakeOcr, macro, rowsShown, screenAt, splitTitle  # noqa: F401

# RGBA colors of the quest log
TITLE_BAR, CARD, GREEN, RED = (229, 240, 247, 255), (150, 195, 222, 255), (90, 200, 90, 255), (230, 90, 90, 255)


@pytest.mark.parametrize("text, expected", [
    ("complete!", True), ("completed", True), ("comnletetalk to brown bear", True), ("comp1ete", True),
    ("complte!", True), ("commplete", True), ("com plete", True),
    ("comnlote!", False), ("catch 50 green bloom petals. 49/50", False), ("collect 500 pollen from the pumpkin patch", False),
])
def test_one_misread_letter_is_still_complete(text, expected):
    assert quests.saysComplete(text) is expected


@pytest.mark.parametrize("text, expected", [
    ("complete 1 polar bear quest. 0/1", False), ("complete1 polar bear quest. o/1", False),
    ("comnletel polar bear quest.", False), (". complete i polar bear quest.", False),
    ("complete! polar bear quest. o/1", False), ("complete polar bear quest.", False),
    ("complete 99,999 honey conversion links. 45,263/99,999", False),
    ("complete 99,999 honey conversion links.", False),
    ("comnlete 99,999 honey conversion link.", False),
    ("complete 99,999 honey conversion links. complete!", True),
    ("complete 99,999 honey conversion links. comnlete!", True),
    ("complete 25 anomalies.", False), ("comnlete 25 anomalies. 3/25", False), ("complete 25 anomalies. complete!", True),
    ("complete round 8 in the retro swarm challenge.", False),
    ("complete round 8 in the retro swarm challenge. comnlete!", True),
    ("complete1", True), ("complete 1 polar bear quest. complete!", True), ("complete1 polar bear quest.comnletetalk to", True),
])
def test_an_objective_to_complete_something_is_not_the_complete_label(text, expected):
    assert quests.saysComplete(text) is expected


@pytest.mark.parametrize("left, right", [("Black Bear's", "Honey Wreatn"), ("Black Bear's", "HoneyWreath"),
                                         ("Black Bear's Honey", "Wreatn")])
def test_a_misread_event_title_is_not_the_givers_own_quest(monkeypatch, macro, left, right):
    monkeypatch.setattr(quests.ocr, "ocrRead", splitTitle(left, right))
    assert macro.findQuest("black bear", questScreens=[screenAt(100)], logDetection=False) is None
    assert "black bear" not in getattr(macro, "_last_quest_title", {})


@pytest.fixture
def timings(monkeypatch, macro):
    """The saved times, and a clock that only moves when a test moves it."""
    saved, clock = {}, [1000000.0]
    monkeypatch.setattr(quests, "time", SimpleNamespace(time=lambda: clock[0], sleep=time.sleep))
    monkeypatch.setattr(quests.settingsManager, "saveSettingFile", lambda key, value, path: saved.__setitem__(key, value))
    macro.saveTiming = lambda key: saved.__setitem__(key, clock[0])
    macro.getTiming = lambda key: saved.get(key, 0)
    return SimpleNamespace(saved=saved, clock=clock, start=clock[0])


def readLogEndingAtItsLastRow(monkeypatch, macro, giver, title, rows):
    """Read a quest whose last row ends on the log's last pixel, so the list cannot scroll any further."""
    colors = [(GREEN[0] - i * 10, GREEN[1], GREEN[2], 255) if "complete" in text.lower() else (RED[0] - i * 10, *RED[1:])
              for i, text in enumerate(rows)]
    log = np.zeros((40 + len(rows) * 50 - 5, 300, 4), np.uint8)
    log[:] = CARD
    log[0:34] = TITLE_BAR
    for i, color in enumerate(colors):
        log[40 + i * 50:85 + i * 50, 5:295] = color
    shot = Image.fromarray(np.vstack([log, FLOOR]))

    def read(image, *, bgr=False):
        pixels = np.array(image)
        middle = pixels[pixels.shape[0] // 2, 10, :3].tolist()
        box = [[40, 8], [260, 8], [260, 24], [40, 24]]
        if not bgr:
            return [(box, (f"{giver.title()}: {title}", 0.9))] if middle == list(TITLE_BAR[:3]) else []
        return [(box, (text, 0.9)) for text, color in zip(rows, colors) if middle == list(color[2::-1])]

    monkeypatch.setattr(quests.ocr, "ocrRead", read)
    monkeypatch.setattr(quests, "screenshotQuest", lambda window: shot)
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "mouse", SimpleNamespace(scroll=lambda *args: None, moveTo=lambda *args: None))
    macro._scrollQuestsToTop = lambda: True
    macro.questScrollStep = lambda screen: 1
    macro.scrollQuestList = lambda screen, notches: (screen, 0)
    macro.toggleInventory = lambda state: None
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None
    macro.parseQuestObjective = lambda text: None
    macro.mapObjectiveToMacroAction = lambda parsed, text: []
    macro.findQuest(giver, logDetection=False)
    return {row["action"]: row["status"] for row in macro.questObservations[giver]}


def test_a_finished_last_row_of_the_log_is_read(monkeypatch, macro, timings):
    statuses = readLogEndingAtItsLastRow(monkeypatch, macro, "black bear", "spirit of springtime", [
        "Collect pollen from the Sunflower Field. Complete!", "Collect pollen from the Strawberry Field. Comnlete!"])
    assert statuses == {"gather_sunflower": "complete", "gather_strawberry": "complete"}


def test_an_unfinished_last_row_of_the_log_stays_unread(monkeypatch, macro, timings):
    statuses = readLogEndingAtItsLastRow(monkeypatch, macro, "black bear", "spirit of springtime", [
        "Collect pollen from the Sunflower Field. Complete!", "Collect pollen from the Strawberry Field. 1/5"])
    assert sorted(statuses.values()) == ["complete", "unknown"]


def test_a_blue_flower_field_row_is_not_also_blue_pollen(monkeypatch, macro, timings):
    statuses = readLogEndingAtItsLastRow(monkeypatch, macro, "brown bear", "Blue-Bluf-Cact", [
        "Collect 5 Blue Pollen. 1/5", "Collect 5 pollen from the Blue Flower Field. Complete!",
        "Collect 5 pollen from the Cactus Field. Complete!"])
    assert statuses == {"pollen_blue": "incomplete", "gather_blue flower": "complete", "gather_cactus": "complete"}


def test_a_finished_row_is_read_where_the_list_stops_scrolling(monkeypatch, macro):
    # the title's screen shows no whole row, and the list stops with the last one on the log's bottom edge
    bottom = max(ROWS) + 44
    offsets = (0, 44, 98, bottom - VIEW)
    monkeypatch.setattr(quests.ocr, "ocrRead", fakeOcr(offsets))
    macro.findQuest("polar bear", questScreens=[screenAt(offset) for offset in offsets])
    assert [row["status"] for row in macro.questObservations["polar bear"]] == ["incomplete", "complete", "complete"]


def test_a_finished_row_cut_by_the_first_screen_stays_in_the_quest_picture(monkeypatch, macro):
    # the title's screen ends partway into the second row, which already says it is complete
    view, offsets = sorted(ROWS)[1] + 36, (0, 40, 70)
    monkeypatch.setattr(quests.ocr, "ocrRead", fakeOcr(offsets, view))
    macro.findQuest("polar bear", questScreens=[screenAt(offset, view) for offset in offsets])
    picture = cv2.imread("latest-quest.png")
    assert [len(tops) for tops in rowsShown(picture)] == [1, 1, 1]


def test_a_quest_first_seen_in_the_log_starts_the_hour_once(macro, timings):
    def see(later, title):
        timings.clock[0] = timings.start + later
        macro.recordQuestObjectives("black bear", title, ["pollen_white"], ["incomplete"])
        return timings.saved["black_bear_quest_cd"] - timings.start

    timings.saved["black_bear_quest_cd"] = 0
    assert see(0, "a") == 0
    assert see(5000, "a") == 0  # the same quest does not start it again
    assert see(5100, "b") == 5100
    assert see(5200, "c") == 5100  # a recent time is kept


def test_brown_bear_quests_are_told_apart_by_their_objectives(macro, timings):
    macro.recordQuestObjectives("brown bear", "red-cact", ["pollen_red", "gather_cactus"], ["incomplete"] * 2)
    timings.clock[0] += 5000
    macro.recordQuestObjectives("brown bear", "red-cacl", ["pollen_red", "gather_cactus"], ["incomplete"] * 2)
    assert timings.saved["brown_bear_quest_cd"] == timings.start


def test_a_brown_bear_objective_lost_to_a_misread_is_the_same_quest(monkeypatch, macro, timings):
    rows = ["Collect Red Pollen. 0/100", "Collect Pollen from the Cactus Field. 0/100"]
    readLogEndingAtItsLastRow(monkeypatch, macro, "brown bear", "Red-Cact", rows)
    timings.clock[0] += 5000
    del macro.questTitleReads  # both fake screens are the same pixels, so their titles would be shared
    readLogEndingAtItsLastRow(monkeypatch, macro, "brown bear", "Red-Cacl", rows)
    assert timings.saved["brown_bear_quest_cd"] == timings.start
    assert [row["action"] for row in macro.questObservations["brown bear"]] == ["pollen_red"]


@pytest.fixture
def visit(monkeypatch, macro, timings):
    """Visit Brown Bear and find `found` in the quest log, `later` seconds after the start."""
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    macro.goToQuestGiver = lambda giver, reason: True
    macro.giveHandIn = macro.declineHandIn = lambda giver: False
    macro.clickdialog = lambda: True
    macro.keyboard = SimpleNamespace(press=lambda key: None)
    macro.reset = lambda **kwargs: None

    def run(later, found, readTakes=0, submit=True):
        timings.clock[0] = timings.start + later

        def findQuest(giver):
            timings.clock[0] += readTakes
            if found:  # reading a quest remembers it
                macro.noteTimedBearQuest(giver, ",".join(found))
            return found
        macro.findQuest = findQuest
        macro.getNewQuest("brown bear", submit)
        return timings.saved["brown_bear_quest_cd"] - timings.start, timings.saved["brown_bear_quest_state"]
    return run


def test_the_bears_hour_runs_from_when_the_quest_was_taken(visit):
    assert visit(0, ["pollen_red"]) == (0, 0)
    assert visit(1200, None) == (0, 1)


def test_a_bear_with_no_recent_quest_waits_an_hour_from_the_visit(visit):
    assert visit(0, ["pollen_red"]) == (0, 0)
    assert visit(5000, None) == (5000, 1)


def test_a_quest_still_finished_after_the_visit_is_not_a_new_one(visit):
    assert visit(0, ["pollen_red"]) == (0, 0)
    assert visit(1200, []) == (0, 0)


def test_a_refusal_just_before_the_hour_ends_does_not_start_another(visit):
    assert visit(0, ["pollen_red"]) == (0, 0)
    assert visit(3590, None, readTakes=30) == (0, 1)


def test_a_visit_after_a_missed_title_keeps_the_hour(visit):
    assert visit(0, ["pollen_red"], submit=False) == (0, 0)
    assert visit(2400, ["pollen_red"], submit=False) == (0, 0)
    assert visit(4000, ["pollen_red"], submit=False) == (0, 0)  # an hour that has run out stays run out


def test_the_same_quest_taken_again_after_a_hand_in_starts_a_new_hour(visit):
    visit(0, ["pollen_red"], submit=False)
    assert visit(3700, ["pollen_red"]) == (3700, 0)  # handed in and taken on one visit
    assert visit(3800, None) == (3700, 1)  # handed in, nothing new yet
    assert visit(7400, ["pollen_red"], submit=False) == (7400, 0)


def test_a_beesmas_quest_missed_by_the_second_read_is_still_worked_on(visit, monkeypatch, macro, timings):
    """The log is read again when the normal quest is missing, which must not lose the Beesmas quest just found."""
    beesmasReads = []

    def readQuestCard(giver, _screens, _keepOpen, _log, _cache, beesmas):
        if beesmas:
            beesmasReads.append(giver)
        if beesmas and len(beesmasReads) == 1:
            macro.questObservations[giver] = [{"title": "brown bear's stockings"}]
            return ["pollen_red"]
        return None

    visit(0, ["pollen_red"])
    del macro.findQuest  # read for real from here on
    macro.beesmasOn = lambda: True
    macro.talkUntilQuestsSettled = lambda giver: True
    macro.readQuestCard = readQuestCard
    macro.questCards.clear()
    assert macro.getNewQuest("brown bear", True) == ["pollen_red"]
    assert timings.saved["brown_bear_quest_state"] == 0
