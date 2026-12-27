"""Finished quests that were not handed in, event titles read as normal quests, and the timed bears' hour."""
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from modules.macro import quests
from test_quest_rows_below import FLOOR, ROWS, VIEW, fakeOcr, macro, screenAt, splitTitle  # noqa: F401

# RGBA colors of the quest log
TITLE_BAR, CARD, GREEN, RED = (229, 240, 247, 255), (150, 195, 222, 255), (90, 200, 90, 255), (230, 90, 90, 255)


@pytest.mark.parametrize("text, expected", [
    ("complete!", True), ("completed", True), ("comnletetalk to brown bear", True), ("comp1ete", True),
    ("complte!", True), ("commplete", True), ("com plete", True),
    ("comnlote!", False), ("catch 50 green bloom petals. 49/50", False), ("collect 500 pollen from the pumpkin patch", False),
])
def test_one_misread_letter_is_still_complete(text, expected):
    assert quests.readsAs(text, "complete") is expected


@pytest.mark.parametrize("left, right", [("Black Bear's", "Honey Wreatn"), ("Black Bear's", "HoneyWreath"),
                                         ("Black Bear's Honey", "Wreatn")])
def test_a_misread_event_title_is_not_the_givers_own_quest(monkeypatch, macro, left, right):
    monkeypatch.setattr(quests.ocr, "ocrRead", splitTitle(left, right))
    assert macro.findQuest("black bear", questScreens=[screenAt(100)], logDetection=False) is None
    assert "black bear" not in getattr(macro, "_last_quest_title", {})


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


def test_a_finished_last_row_of_the_log_is_read(monkeypatch, macro):
    statuses = readLogEndingAtItsLastRow(monkeypatch, macro, "black bear", "spirit of springtime", [
        "Collect pollen from the Sunflower Field. Complete!", "Collect pollen from the Strawberry Field. Comnlete!"])
    assert statuses == {"gather_sunflower": "complete", "gather_strawberry": "complete"}


def test_an_unfinished_last_row_of_the_log_stays_unread(monkeypatch, macro):
    statuses = readLogEndingAtItsLastRow(monkeypatch, macro, "black bear", "spirit of springtime", [
        "Collect pollen from the Sunflower Field. Complete!", "Collect pollen from the Strawberry Field. 1/5"])
    assert sorted(statuses.values()) == ["complete", "unknown"]


def test_a_blue_flower_field_row_is_not_also_blue_pollen(monkeypatch, macro):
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


@pytest.fixture
def visit(monkeypatch, macro):
    """Visit Brown Bear and find `found` in the quest log, `later` seconds after the start."""
    saved, clock = {}, [1000000.0]
    start = clock[0]
    monkeypatch.setattr(quests, "time", SimpleNamespace(time=lambda: clock[0], sleep=time.sleep))
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests.settingsManager, "saveSettingFile", lambda key, value, path: saved.__setitem__(key, value))
    macro.goToQuestGiver = lambda giver, reason: True
    macro.giveHandIn = macro.declineHandIn = lambda giver: False
    macro.clickdialog = lambda: True
    macro.keyboard = SimpleNamespace(press=lambda key: None)
    macro.reset = lambda **kwargs: None
    macro.saveTiming = lambda key: saved.__setitem__(key, clock[0])
    macro.getTiming = lambda key: saved.get(key, 0)

    def run(later, found):
        clock[0] = start + later
        macro.findQuest = lambda giver: found
        macro.getNewQuest("brown bear", True)
        return saved["brown_bear_quest_cd"] - start, saved["brown_bear_quest_state"]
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
