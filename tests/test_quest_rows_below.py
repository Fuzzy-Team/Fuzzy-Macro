"""Reads a quest at the bottom of a long quest log, from a real Beesmas log scrolled one notch at a time."""
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image

from modules.macro import quests

HERE = Path(__file__).parent
LOG = np.array(Image.open(HERE / "quest-log-petal.png").convert("RGBA"))
LOG_BGR = cv2.cvtColor(LOG, cv2.COLOR_RGBA2BGR)
FLOOR = np.array(Image.open(HERE / "quest-log-floor.png").convert("RGBA"))
VIEW = 200  # how much of the log shows above the game world
TITLE = 126  # the quest's title in the log
# what the text engine read from each of the quest's rows, by the top of the row
ROWS = {160: ["Catch 50 Green Bloom Petals.", "49/50"],
        210: ["Catch 10 Pink Bloom Petals.", "Complete!"],
        260: ["Defeat 4 Rhino Beetles.", "Complete!"]}


def screenAt(offset, view=VIEW):
    return Image.fromarray(np.vstack([LOG[offset:offset + view], FLOOR]))


def box(top):
    return [[40, top], [260, top], [260, top + 16], [40, top + 16]]


def fakeOcr(offsets, view=VIEW):
    def read(image, *, bgr=False):
        pixels = np.array(image)
        assert bgr == (pixels.ndim == 3 and pixels.shape[2] == 3)
        if pixels.shape[0] == view + len(FLOOR):
            offset = next(o for o in offsets if np.array_equal(pixels, np.array(screenAt(o, view))))
            top = TITLE - offset
            return [(box(top), ("Polar Bear: Petal Tabbouleh", 0.9))] if 0 <= top < view - 8 else []
        # a crop of a title bar, which keeps the screen's color order
        if np.array_equal(LOG[TITLE - 6:TITLE - 6 + len(pixels)], pixels):
            return [(box(6), ("Polar Bear: Petal Tabbouleh", 0.9))]
        # a crop of one row: find where in the log it was taken from
        start = next((y for y in range(len(LOG) - len(pixels) + 1)
                      if np.array_equal(LOG_BGR[y:y + len(pixels), :pixels.shape[1]], pixels[..., :3])), None)
        for top, lines in ROWS.items():
            if start is not None and abs(start - top) < 10:
                return [(box(0), (line, 0.9)) for line in (lines if len(pixels) >= 34 else lines[:1])]
        return []
    return read


def rowsShown(picture):
    """The top of each of the quest's rows in the picture, by where the inside of the row matches the log exactly."""
    found = []
    for top in ROWS:
        inside = LOG_BGR[top + 10:top + 32, 10:290]
        found.append([y for y in range(len(picture) - 21) if np.array_equal(picture[y:y + 22, 10:290], inside)])
    return found


@pytest.fixture
def macro(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1112, multi=1, isRetina=False, display_type="built-in")
    macro.convertCyrillic = lambda text: text
    macro.questMenuOpen, macro.questMenuStep, macro.questGiverSteps = False, None, {}
    macro.questItemUses = {}
    macro.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    return macro


# the title just above the bottom edge, with none, a little or most of the first row showing
@pytest.mark.parametrize("offsets", [(0, 44, 98, 152), (6, 50, 104, 142), (20, 74, 128, 142)])
def test_rows_that_name_no_field_are_read_below_the_screen(monkeypatch, macro, offsets):
    monkeypatch.setattr(quests.ocr, "ocrRead", fakeOcr(offsets))
    found = macro.findQuest("polar bear", questScreens=[screenAt(offset) for offset in offsets])
    assert found is not None
    assert {row["action"]: row["status"] for row in macro.questObservations["polar bear"]} == {
        "gatherpetal_clover": "incomplete", "gatherpetal_strawberry": "complete", "kill_4_rhinobeetle": "complete"}
    assert macro.questObservations["polar bear"][0]["remaining"] == 1  # 49/50
    # the picture is the title and each row once, with no game world under it
    picture = cv2.imread("latest-quest.png")
    assert picture.shape[0] < 170
    shown = rowsShown(picture)
    assert [len(tops) for tops in shown] == [1, 1, 1] and shown == sorted(shown)


def test_a_title_cut_off_by_the_bottom_edge_is_shown_whole(monkeypatch, macro):
    offsets, view = (0, 44, 98, 152, 190), 142
    monkeypatch.setattr(quests.ocr, "ocrRead", fakeOcr(offsets, view))
    assert macro.findQuest("polar bear", questScreens=[screenAt(offset, view) for offset in offsets]) is not None
    picture = cv2.imread("latest-quest.png")
    # the whole title bar exactly as in the log, then each row once
    assert np.array_equal(picture[:34], LOG_BGR[TITLE:TITLE + 34])
    assert picture.shape[0] < 170
    shown = rowsShown(picture)
    assert [len(tops) for tops in shown] == [1, 1, 1] and shown == sorted(shown)


def test_rows_are_not_told_by_place_across_a_missed_row(monkeypatch, macro):
    # The middle row is missed and the next quest's first row is not, so three rows are still counted.
    offsets = (0, 44, 98, 152)
    log = np.vstack([LOG, LOG[300:320]])
    log[208:256] = log[205]
    log[300:] = log[205]
    log[308:352] = LOG[208:252]
    monkeypatch.setitem(globals(), "LOG", log)
    monkeypatch.setitem(globals(), "LOG_BGR", cv2.cvtColor(log, cv2.COLOR_RGBA2BGR))
    monkeypatch.setitem(globals(), "ROWS", {160: ["Unreadable", "49/50"], 260: ["Unreadable", "Complete!"],
                                            310: ["Unreadable", "Complete!"]})
    monkeypatch.setattr(quests.ocr, "ocrRead", fakeOcr(offsets))
    assert macro.findQuest("polar bear", questScreens=[screenAt(offset) for offset in offsets]) is None


def splitTitle(left, right):
    """A text engine that reads the title bar as two boxes and no rows."""
    def read(image, *, bgr=False):
        if image.height > 40:
            return []
        return [([[40, 6], [120, 6], [120, 22], [40, 22]], (left, 0.9)),
                ([[130, 6], [240, 6], [240, 22], [130, 22]], (right, 0.9))]
    return read


def test_a_title_read_as_two_boxes_is_matched_whole(monkeypatch, macro):
    monkeypatch.setattr(quests.ocr, "ocrRead", splitTitle("Bucko Bee:", "Medley"))
    macro.findQuest("bucko bee", questScreens=[screenAt(100)], logDetection=False)
    assert macro._last_quest_title["bucko bee"] == "medley"


def test_half_a_beesmas_title_is_not_the_givers_own_quest(monkeypatch, macro):
    monkeypatch.setattr(quests.ocr, "ocrRead", splitTitle("Black Bear's", "Honey Wreath"))
    assert macro.findQuest("black bear", questScreens=[screenAt(100)], logDetection=False, beesmas=False) is None
    assert "black bear" not in getattr(macro, "_last_quest_title", {})


@pytest.mark.parametrize("giver, left, right, title", [
    ("science bear", "Science Bear's Beesmas", "Lights", "science bear's beesmas lights"),
    ("onett", "Onett's Yard Art", "on the Lid", "onett's yard art on the lid"),
    ("panda bear", "Panda Bear's", "Snowbear", "panda bear's snowbear"),
])
def test_half_a_beesmas_card_title_does_not_name_a_normal_quest(monkeypatch, macro, giver, left, right, title):
    monkeypatch.setattr(quests.ocr, "ocrRead", splitTitle(left, right))
    macro.findQuest(giver, questScreens=[screenAt(100)], logDetection=False)
    assert macro._last_quest_title[giver] == title
