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
    """A quest list that scrolls by a fixed distance for every notch and stops at its ends.
    late: every so many screenshots miss the last scroll. lag: how many pixels short of its place the
    list still is on the first screenshot after a scroll."""

    def __init__(self, monkeypatch, cards=20, view=700, notch=50, late=0, lag=0):
        self.lag, self.shown = lag, 0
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

    def place(self):
        """Where the list comes to rest after the scrolls so far."""
        return min(self.end, max(0, self.position + self.pending * self.notch))

    def screenshot(self, *args):
        self.shots += 1
        before = self.position
        if not self.late or self.shots % self.late:
            self.position, self.pending = self.place(), 0
        self.shown = self.position - int(np.sign(self.position - before)) * self.lag
        log = self.frames[self.shots % 2][self.shown:self.shown + self.view]
        world = np.zeros((150, 300, 3), dtype=np.uint8)
        world[:] = WORLD
        return Image.fromarray(np.vstack([log, world])).convert("RGBA")

    def read(self, image):
        self.reads += 1
        return [([(20, 8), (280, 8), (280, 22), (20, 22)], ("title", 0.9))]


@pytest.fixture
def macro():
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1710, mh=1000, multi=1, isRetina=False, display_type="built-in")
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
    # the place noted for each screen is where the list was
    assert len(macro.questScanSteps) == len(screens)
    assert set(macro.questScanSteps) <= set(seen) and macro.questScanSteps[-1] == game.end
    if not late:
        assert game.shots < game.end / notch / 2 + 12


@pytest.mark.parametrize("view", [400, 700])
@pytest.mark.parametrize("lag", [20, 45])
@pytest.mark.parametrize("late", [2, 3, 4])
def test_a_first_notch_that_measures_short_skips_nothing(monkeypatch, macro, view, lag, late):
    game = Game(monkeypatch, view=view, late=late, lag=lag)
    shown = []
    monkeypatch.setattr(macro, "readQuestTitles", lambda screen: [])
    screenshot = game.screenshot
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", lambda *args: (screenshot(), shown.append(game.shown))[0])
    macro.captureQuestScreenshots()

    assert game.position == game.end
    for top in range(0, game.end + view, 50):
        assert any(position <= top and top + 40 <= position + view for position in shown), top


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("moved", [50, 97, 150, 250, 380])
def test_cards_that_look_alike_do_not_turn_a_scroll_around(scale, moved):
    rng = np.random.RandomState(0)
    row = np.where(rng.rand(12, 60) < 0.4, 255, 0).astype(np.uint8)
    titles = [np.where(rng.rand(14, 60) < 0.4, 255, 0) for _ in range(3)]
    text = np.zeros((1400, 60), np.uint8)
    for card in range(9):  # the same three cards over and over
        text[card * 150 + 8:card * 150 + 22] = titles[card % 3]
        for top in (40, 80, 120):
            text[card * 150 + top:card * 150 + top + 12] = row
    before, after = text[:480].copy(), text[moved:moved + 480].copy()
    after[60:370][rng.rand(310, 60) < 0.02] = 30  # pulsing rows are never quite the same twice
    before, after = (np.repeat(image, scale, axis=0) for image in (before, after))
    assert quests.listShift(before, after, downOnly=True) == moved * scale
    if moved == 50:  # a strip a tenth of the log tall matches the other way round here
        assert quests.listShift(before, after) == moved * scale


def test_a_stop_ends_a_scroll_between_notches(monkeypatch, macro):
    scrolled = []
    monkeypatch.setattr(quests.mouse, "scroll", lambda clicks, pause=False: scrolled.append(clicks))
    monkeypatch.setattr(quests.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: len(scrolled) >= 3)
    macro.scrollQuestList(8)
    assert scrolled == [-1, -1, -1]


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


@pytest.fixture
def cardFinder(monkeypatch, macro, tmp_path):
    """Looks a giver up in the live list, where only one card has a title that can be read."""
    monkeypatch.chdir(tmp_path)
    macro.convertCyrillic = lambda text: text
    macro.questMenuOpen, macro.questMenuStep, macro.questGiverSteps, macro.questItemUses = False, None, {}, {}

    def toggleQuest():
        macro.questMenuOpen = not macro.questMenuOpen
    macro.toggleQuest = toggleQuest
    monkeypatch.setattr(quests.mouse, "moveTo", lambda *args: None)

    def find(game, card, giver, title):
        bar = np.array(game.frames[0][card * CARD:card * CARD + 30])
        shownAt = []

        def read(image):
            pixels = np.array(image)[..., :3]
            isCard = pixels.shape == bar.shape and np.array_equal(pixels, bar)
            return [([(20, 8), (280, 8), (280, 22), (20, 22)], (title, 0.9))] if isCard else []
        monkeypatch.setattr(quests.ocr, "ocrRead", read)
        macro.logger = SimpleNamespace(webhook=lambda heading, text, *args, **kwargs: (
            shownAt.append(card * CARD - game.place()) if text.startswith("Quest Title") else None))
        macro.findQuest(giver, keepQuestMenuOpen=True)
        return shownAt
    return find


@pytest.mark.parametrize("lag", [0, 8, 20])
@pytest.mark.parametrize("card", [4, 25, 40, 58])
def test_a_beesmas_card_far_down_a_long_list_is_scrolled_back_to(monkeypatch, macro, cardFinder, card, lag):
    game = Game(monkeypatch, cards=60, lag=lag)
    # the first screenshot after the first notch shows it short, so notches measure too small
    shownAt = cardFinder(game, card, "science bear", "science bear's beesmas lights")
    assert len(shownAt) == 1 and 0 <= shownAt[0] <= game.view - 30
    assert macro._last_quest_title["science bear"] == "science bear's beesmas lights"


@pytest.mark.parametrize("lag", [0, 8, 20])
def test_a_giver_found_by_the_scan_is_returned_to_without_searching(monkeypatch, macro, cardFinder, lag):
    game = Game(monkeypatch, cards=60, lag=lag)
    screens = macro.captureQuestScreenshots(keepOpen=True)
    macro.questMenuOpen = True
    bar = game.frames[0][30 * CARD:30 * CARD + 30]
    where = next(i for i, screen in enumerate(screens) for top, bottom in quests.findTitleBars(np.array(screen)[..., 2::-1])
                 if np.array_equal(np.array(screen)[top:bottom, :, :3], bar))
    macro.questGiverSteps = {"bucko bee": macro.questScanSteps[where]}
    macro.questTitleReads.clear()
    assert len(screens) > where + 10
    shots = game.shots
    monkeypatch.setattr(macro, "_scrollQuestsToTop", lambda: pytest.fail("went back to the top to search"))
    assert len(cardFinder(game, 30, "bucko bee", "bucko bee: medley")) == 1
    assert game.shots - shots < 50


def test_an_empty_crop_has_no_quest_log():
    assert quests.findLogEnd(np.zeros((0, 300, 3), np.uint8)) is None
