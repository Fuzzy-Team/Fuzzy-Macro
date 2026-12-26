"""Scrolls the quest list several notches at a time and reads only its title bars."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from modules.macro import quests

LOG = (150, 195, 222)  # RGB
TITLE = (229, 240, 247)
BEESMAS_TITLE = (59, 176, 88)
BRIGHT, DULL = (104, 252, 92), (140, 208, 132)  # a finished row pulses between these
TEXT = (30, 40, 50)
WORLD = (90, 60, 40)
CARD = 200  # a title bar and three rows


def listImage(cards, rowColor=BRIGHT):
    image = np.zeros((cards * CARD, 300, 3), dtype=np.uint8)
    image[:] = LOG
    for card in range(cards):
        top = card * CARD
        image[top:top + 30] = BEESMAS_TITLE if card % 3 == 1 else TITLE
        rng = np.random.RandomState(card)
        for y, height in ((top + 8, 14), (top + 48, 12), (top + 98, 12), (top + 148, 12)):
            if y > top + 30:
                image[y - 8:y + 32, 8:290] = rowColor
            # a long title covers most of its bar
            image[y:y + height, 20:280][rng.rand(height, 260) < 0.8] = TEXT
    return image


class Game:
    """A quest list that scrolls by a fixed distance for every notch and stops at its ends."""

    def __init__(self, monkeypatch, cards=20, view=700, notch=50, late=0):
        self.frames = [listImage(cards), listImage(cards, DULL)]
        self.view, self.notch, self.late = view, notch, late
        self.position, self.pending, self.shots, self.reads = 0, 0, 0, 0
        self.end = cards * CARD - view
        monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", self.screenshot)
        monkeypatch.setattr(quests.mouse, "scroll", self.scroll)
        monkeypatch.setattr(quests, "sleep", lambda seconds: None)
        monkeypatch.setattr(quests.time, "sleep", lambda seconds: None)
        monkeypatch.setattr(quests, "is_stopped", lambda: False)
        monkeypatch.setattr(quests.ocr, "loadOcrEngine", lambda: None)
        monkeypatch.setattr(quests.ocr, "ocrRead", self.read)

    def scroll(self, clicks, pause=False):
        self.pending -= clicks

    def screenshot(self, *args):
        self.shots += 1
        if not self.late or self.shots % self.late:
            self.position = min(self.end, max(0, self.position + self.pending * self.notch))
            self.pending = 0
        log = self.frames[self.shots % 2][self.position:self.position + self.view]
        world = np.zeros((150, 300, 3), dtype=np.uint8)
        world[:] = WORLD
        return Image.fromarray(np.vstack([log, world])).convert("RGBA")

    def read(self, image):
        self.reads += 1
        return [([(20, 8), (280, 8), (280, 22), (20, 22)], ("title", 0.9))]


@pytest.fixture
def macro():
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1710, mh=1000, multi=1)
    macro.toggleInventory = lambda state: None
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None
    return macro


def test_a_pulsing_row_does_not_keep_the_list_from_ending(monkeypatch):
    game = Game(monkeypatch)
    listEnd = quests.ListEnd()
    assert listEnd.moved(game.screenshot())
    assert [listEnd.moved(game.screenshot()), listEnd.moved(game.screenshot())] == [False, False]
    assert listEnd.ended


def test_title_bars_are_found_whole_or_not_at_all(monkeypatch):
    game = Game(monkeypatch)
    game.position = 10  # the first bar is cut off by the top edge
    game.view = 610  # and the fourth by the bottom edge
    screen = np.array(game.screenshot())[:, :, 2::-1]
    assert quests.findTitleBars(screen) == [(190, 220), (390, 420)]


def test_no_title_bars_are_told_apart_from_no_quest_log():
    world = np.full((400, 300, 3), WORLD[::-1], dtype=np.uint8)
    assert quests.findTitleBars(world) is None


@pytest.mark.parametrize("view, notch, late", [(700, 50, 0), (700, 54, 0), (400, 50, 0), (700, 130, 0), (700, 50, 3)])
def test_every_title_and_row_is_whole_on_a_screen(monkeypatch, macro, view, notch, late):
    game = Game(monkeypatch, view=view, notch=notch, late=late)
    positions = []
    monkeypatch.setattr(macro, "readQuestTitles", lambda screen: [])
    screenshot = game.screenshot
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", lambda *args: (screenshot(), positions.append(game.position))[0])
    screens = macro.captureQuestScreenshots()

    assert game.position == game.end
    seen = sorted(set(positions))
    for top in range(0, game.end + view, 50):
        assert any(position <= top and top + 40 <= position + view for position in seen)
    # the notches counted for each screen lead back to it
    assert len(macro.questScanSteps) == len(screens)
    for step in macro.questScanSteps[:-1]:
        assert min(step * notch, game.end) in seen
    if not late:
        assert game.shots < game.end / notch / 2 + 12


def test_a_title_bar_is_read_once(monkeypatch, macro):
    game = Game(monkeypatch)
    first = macro.readQuestTitles(game.screenshot())
    game.position = 50
    second = macro.readQuestTitles(game.screenshot())
    assert game.reads == 4  # the three bars left on screen a notch further down are the same ones
    # a title is placed where its bar is on this screen
    assert [box[0][1] for box, _line in first] == [8, 208, 408, 608]
    assert [box[0][1] for box, _line in second] == [158, 358, 558]


def test_a_screen_without_the_log_colors_is_read_whole(monkeypatch, macro):
    sizes = []
    monkeypatch.setattr(quests.ocr, "ocrRead", lambda image: sizes.append(image.size) or [])
    macro.readQuestTitles(Image.new("RGBA", (300, 500), WORLD + (255,)))
    assert sizes == [(300, 500)]
