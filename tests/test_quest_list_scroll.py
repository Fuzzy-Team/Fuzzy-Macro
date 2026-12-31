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
    late: every so many screenshots miss the last scroll, or (every, howMany in a row). lag: how many
    pixels short of its place the list still is on the first screenshot after a scroll. All in points."""

    def __init__(self, monkeypatch, cards=20, view=700, notch=50, late=0, lag=0, scale=1):
        self.frames = [listImage(cards), listImage(cards, DULL)]
        if scale > 1:
            self.frames = [np.repeat(np.repeat(frame, scale, axis=0), scale, axis=1) for frame in self.frames]
        self.scale, self.lag, self.shown = scale, lag * scale, 0
        self.view, self.notch = view * scale, notch * scale
        self.late, self.lateRun = late if isinstance(late, tuple) else (late, 1)
        self.position, self.pending, self.shots, self.reads = 0, 0, 0, 0
        self.end = cards * CARD * scale - self.view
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
        if not self.late or self.shots % self.late >= self.lateRun:
            self.position, self.pending = self.place(), 0
        self.shown = self.position - int(np.sign(self.position - before)) * self.lag
        log = self.frames[self.shots % 2][self.shown:self.shown + self.view]
        world = np.zeros((150 * self.scale, 300 * self.scale, 3), dtype=np.uint8)
        world[:] = WORLD
        return Image.fromarray(np.vstack([log, world])).convert("RGBA")

    def read(self, image, *, bgr=False):
        self.reads += 1
        return [([(20, 8), (280, 8), (280, 22), (20, 22)], ("title", 0.9))]


@pytest.fixture
def macro():
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1710, mh=1000, multi=1, isRetina=False, display_type="built-in")
    macro.toggleInventory = lambda state: None
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None
    return macro


def test_a_pulsing_row_does_not_keep_the_list_from_ending(monkeypatch, macro):
    game = Game(monkeypatch)
    assert macro._scrollQuestsToTop()
    assert game.shots == 27 and game.position == 0  # 13 to settle, 1 to check the wheel, 13 to settle again


@pytest.mark.parametrize("stale", [3, 6, 11])
@pytest.mark.parametrize("seen", [0, 1, 4])
def test_a_game_that_stops_drawing_on_the_way_up_does_not_start_the_scan_early(monkeypatch, macro, stale, seen):
    game, shots = Game(monkeypatch), []
    game.position = 3000
    # a scroll goes 5 notches up, so the way up takes a while
    monkeypatch.setattr(quests.mouse, "scroll", lambda clicks, pause=False: game.scroll(min(clicks, 5)))
    screenshot, last = game.screenshot, [game.screenshot()]

    def freeze(*args):
        shots.append(1)
        if not seen < len(shots) <= seen + stale:
            last[0] = screenshot(*args)
        return last[0]
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", freeze)
    assert macro._scrollQuestsToTop()
    assert game.position == 0 and not game.pending


def test_title_bars_are_found_whole_or_not_at_all(monkeypatch):
    game = Game(monkeypatch)
    game.position = 10  # the first bar is cut off by the top edge
    game.view = 610  # and the fourth by the bottom edge
    screen = np.array(game.screenshot())[:, :, 2::-1]
    assert quests.findTitleBars(screen) == [(190, 220), (390, 420)]


def test_no_title_bars_are_told_apart_from_no_quest_log():
    world = np.full((400, 300, 3), WORLD[::-1], dtype=np.uint8)
    assert quests.findTitleBars(world) is None


def scan(monkeypatch, macro, game, keepOpen=False):
    """Scan the list, checking that the screens show every title and row whole, where the scan says they are."""
    monkeypatch.setattr(macro, "readQuestTitles", lambda screen: [])
    screens, steps = macro.captureQuestScreenshots(keepOpen=keepOpen), macro.questScanSteps
    assert len(screens) == len(steps) and steps[-1] == game.end
    for screen, step in zip(screens, steps):
        log = np.array(screen)[:game.view, :, :3]
        assert any(np.array_equal(log, frame[step:step + game.view]) for frame in game.frames), step
    for top in range(0, game.end + game.view, 50 * game.scale):
        assert any(step <= top and top + 40 * game.scale <= step + game.view for step in steps), top
    return screens


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("late", [0, 2, 3, 6, (5, 2)])
@pytest.mark.parametrize("lag", [0, 20, 50])
@pytest.mark.parametrize("view, notch", [(400, 50), (500, 100), (700, 54), (700, 130)])
def test_every_title_and_row_is_whole_on_a_screen(monkeypatch, macro, view, notch, lag, late, scale):
    game = Game(monkeypatch, cards=6, view=view, notch=notch, lag=lag, late=late, scale=scale)
    scan(monkeypatch, macro, game, keepOpen=True)
    # and the way back to any place goes there directly, leaving no scroll that is still to come
    for target in (game.end // 2, 0):
        shots = game.shots
        macro.scrollQuestListTo(target)
        assert game.position == macro.questMenuStep and not game.pending
        assert abs(game.position - target) <= game.notch / 2
        assert game.shots - shots <= 60


@pytest.mark.parametrize("start", [0, 1250, 3300])
@pytest.mark.parametrize("lag", [0, 20, 50])
def test_reversed_wheel_still_scans_from_the_top_and_returns_to_a_card(monkeypatch, macro, start, lag):
    game = Game(monkeypatch, lag=lag)
    game.position = start
    monkeypatch.setattr(quests.mouse, "scroll", lambda clicks, pause=False: game.scroll(-clicks))
    scan(monkeypatch, macro, game, keepOpen=True)
    assert macro.questScrollUp == -1
    macro.scrollQuestListTo(400)
    assert game.position == macro.questMenuStep == 400


def test_a_long_list_is_scanned_in_long_scrolls(monkeypatch, macro):
    game = Game(monkeypatch)
    assert len(scan(monkeypatch, macro, game)) < game.end / game.notch / 4
    assert game.shots < 105  # about 45 of them to be sure that the list is at its top and at its end


def test_a_scroll_the_game_misses_does_not_end_the_scan(monkeypatch, macro):
    game = Game(monkeypatch)
    turns = []
    monkeypatch.setattr(quests.mouse, "scroll", lambda clicks, pause=False: (
        turns.append(clicks), None if len(turns) in (2, 9) else game.scroll(clicks)))
    scan(monkeypatch, macro, game)


@pytest.mark.parametrize("stale", [3, 6, 12, 20])
@pytest.mark.parametrize("scroll", [1, 2, 6])
def test_a_game_that_stops_drawing_for_a_moment_does_not_end_the_scan(monkeypatch, macro, stale, scroll):
    game, scrolls, frozen = Game(monkeypatch), [], []
    scrollQuestList, screenshot = macro.scrollQuestList, game.screenshot

    def countScroll(screen, notches):
        scrolls.append(notches)
        if len(scrolls) == scroll:
            frozen.extend([screen] * stale)
        return scrollQuestList(screen, notches)
    monkeypatch.setattr(macro, "scrollQuestList", countScroll)
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", lambda *args: frozen.pop() if frozen else screenshot(*args))
    scan(monkeypatch, macro, game)
    assert len(scrolls) > 6


@pytest.mark.parametrize("stale", [4, 10, 16])
@pytest.mark.parametrize("scroll", [2, 5, 9])
def test_a_stutter_does_not_skip_cards_when_one_notch_is_almost_half_the_log(monkeypatch, macro, stale, scroll):
    game, scrolls, frozen = Game(monkeypatch, view=400, notch=170), [], []
    scrollQuestList, screenshot = macro.scrollQuestList, game.screenshot

    def countScroll(screen, notches):
        scrolls.append(notches)
        if len(scrolls) == scroll:
            frozen.extend([screen] * stale)
        return scrollQuestList(screen, notches)
    monkeypatch.setattr(macro, "scrollQuestList", countScroll)
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", lambda *args: frozen.pop() if frozen else screenshot(*args))
    scan(monkeypatch, macro, game)
    assert len(scrolls) > 9


def test_a_scroll_still_gliding_at_the_end_of_its_wait_does_not_count_for_the_next_one(monkeypatch, macro):
    game, speed = Game(monkeypatch), [7]
    macro.questNotch, macro.questMostNotches = 50, 8

    def glide(*args):
        step = min(speed[0], game.pending * game.notch - glide.done)
        glide.done += step
        game.position += step
        game.shots += 1
        return Image.fromarray(np.vstack([game.frames[0][game.position:game.position + game.view],
                                          np.full((150, 300, 3), WORLD, np.uint8)])).convert("RGBA")
    glide.done = 0
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", glide)
    screen, first = macro.scrollQuestList(glide(), 6)
    assert first < 200  # it was still gliding
    speed[0] = 1000
    screen, second = macro.scrollQuestList(screen, 1)
    assert first + second == game.position == 350 and second > 150
    assert macro.questNotch == 50
    macro.questNotch = None
    assert macro.scrollQuestList(screen, 1)[1] == macro.questNotch == 50  # the next one measures again


def test_scrolls_that_keep_going_too_far_do_not_go_back_and_forth(monkeypatch, macro):
    game = Game(monkeypatch)
    game.position = macro.questMenuStep = 200
    macro.questNotch, macro.questMostNotches = 50, 8
    scrollQuestList, screenshot, places, frozen = macro.scrollQuestList, game.screenshot, [], []

    def lateScroll(screen, notches):
        frozen.extend([screen] * 20)  # so one more notch is sent, and both land together
        result = scrollQuestList(screen, notches)
        places.append(game.position)
        return result
    monkeypatch.setattr(macro, "scrollQuestList", lateScroll)
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", lambda *args: frozen.pop() if frozen else screenshot(*args))
    frozen.append(game.screenshot())
    macro.scrollQuestListTo(250)
    assert places == [300, 200]
    assert macro.questMenuStep == game.position


def test_a_list_shorter_than_the_log_is_one_screen(monkeypatch, macro):
    game = Game(monkeypatch, cards=2, view=400)
    game.frames = [np.vstack([frame, np.full((300, 300, 3), LOG, np.uint8)]) for frame in game.frames]
    game.view = 700
    assert len(scan(monkeypatch, macro, game)) == 1


def test_a_list_that_never_rests_does_not_set_the_scroll_length(monkeypatch, macro):
    game = Game(monkeypatch)
    screen, macro.questNotch, macro.questMostNotches = game.screenshot(), None, 1

    def glide(*args):
        game.position += 7
        return game.screenshot()
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", glide)
    monkeypatch.setattr(quests.mouse, "scroll", lambda clicks, pause=False: None)
    _, moved = macro.scrollQuestList(screen, 1)
    assert moved == game.position and game.shots == 21
    assert macro.questNotch is None and macro.questMostNotches == 1


@pytest.mark.parametrize("stopped", [False, True])
def test_a_stopped_watch_does_not_open_the_menu_again(monkeypatch, macro, stopped):
    did = []
    macro.questObservations = {}
    macro.findQuest = lambda *args, **kwargs: None
    macro.toggleQuest, macro.moveMouseToDefault = lambda: did.append("toggle"), lambda: did.append("mouse")
    monkeypatch.setattr(quests, "is_stopped", lambda: stopped)
    objective = {"giver": "onett", "id": 1, "title": "star journey 1"}
    assert macro.readWatchedQuestObjective(objective, reposition=True) == "unknown"
    assert did == ([] if stopped else ["toggle", "mouse"])


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("moved", [50, 97, 150, 250, 380])
@pytest.mark.parametrize("start", [0, 40, 90])  # how far the first card is above the screen
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_cards_that_look_alike_do_not_throw_off_a_scroll(scale, moved, start, seed):
    rng = np.random.RandomState(seed)
    row = np.where(rng.rand(12, 60) < 0.4, 255, 0).astype(np.uint8)
    titles = [np.where(rng.rand(14, 60) < 0.4, 255, 0) for _ in range(3)]
    text = np.zeros((1400, 60), np.uint8)
    for card in range(9):  # the same three cards over and over
        text[card * 150 + 8:card * 150 + 22] = titles[card % 3]
        for top in (40, 80, 120):
            text[card * 150 + top:card * 150 + top + 12] = row
    before, after = (text[top:top + 480].copy() for top in (start, start + moved))
    after[60:370][rng.rand(310, 60) < 0.02] = 30  # pulsing rows are never quite the same twice
    before, after = (np.repeat(image, scale, axis=0) for image in (before, after))
    assert quests.listShift(before, after) == moved * scale


def test_a_pause_or_stop_takes_hold_between_notches(monkeypatch, macro):
    game, log = Game(monkeypatch), []
    monkeypatch.setattr(quests.mouse, "scroll", lambda clicks, pause=False: log.append(clicks))
    # returns once the macro goes on, and True when it was stopped
    monkeypatch.setattr(quests, "wait_while_paused", lambda: log.append("wait") or len(log) > 6)
    screen = game.screenshot()
    assert macro.scrollQuestList(screen, 8) == (screen, 0)
    assert log == ["wait", -1, "wait", -1, "wait", -1, "wait"]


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
    monkeypatch.setattr(quests.ocr, "ocrRead", lambda image, *, bgr=False: sizes.append(image.size) or [])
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

        def read(image, *, bgr=False):
            pixels = np.array(image)[..., :3]
            isCard = pixels.shape == bar.shape and np.array_equal(pixels, bar)
            return [([(20, 8), (280, 8), (280, 22), (20, 22)], (title, 0.9))] if isCard else []
        monkeypatch.setattr(quests.ocr, "ocrRead", read)
        macro.logger = SimpleNamespace(webhook=lambda heading, text, *args, **kwargs: (
            shownAt.append(card * CARD - game.place()) if text.startswith("Quest Title") else None))
        macro.findQuest(giver, keepQuestMenuOpen=True, beesmas="'s " in title)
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
    assert game.shots - shots < 80  # about 21 scrolls, each seen gliding and then at rest twice


def test_an_empty_crop_has_no_quest_log():
    assert quests.findLogEnd(np.zeros((0, 300, 3), np.uint8)) is None


def test_a_stop_at_the_end_of_a_search_leaves_the_mouse_alone_on_the_next_one(monkeypatch, macro, cardFinder):
    game, did, scrolls = Game(monkeypatch, cards=6), [], []
    stopped = [False]
    monkeypatch.setattr(quests, "is_stopped", lambda: stopped[0])
    monkeypatch.setattr(quests.mouse, "moveTo", lambda *args: did.append("move"))
    macro.moveMouseToDefault = lambda: did.append("default")
    toggleQuest = macro.toggleQuest
    macro.toggleQuest = lambda: (did.append("toggle"), toggleQuest())

    def scroll(clicks, pause=False):
        did.append("scroll")
        game.scroll(clicks)
        if clicks < 0 and game.position == game.end:
            scrolls.append(clicks)
            stopped[0] = len(scrolls) >= 2  # while it checks that the list has ended
    monkeypatch.setattr(quests.mouse, "scroll", scroll)
    assert cardFinder(game, 0, "onett", "no quest") == []
    assert stopped[0] and macro.questMenuOpen
    did.clear()
    assert macro.findQuest("onett", keepQuestMenuOpen=True, beesmas=False) is None
    objective = {"giver": "onett", "id": 1, "title": "star journey 1"}
    assert macro.readWatchedQuestObjective(objective, reposition=True) == "unknown"
    assert did == []


def test_first_title_with_only_its_padding_clipped_is_read(monkeypatch, macro):
    game = Game(monkeypatch, cards=4)
    game.position = 7
    screen = game.screenshot()
    assert quests.findTitleBars(np.array(screen)[..., 2::-1])[0] == (0, 23)
    assert macro.readQuestTitles(screen)[0][0][0][1] == 8
