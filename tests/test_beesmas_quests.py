from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from modules.macro import quests
from modules.macro.game_data import quest_data
from modules.quest_planning import (BEESMAS_LINE_QUESTS, FIXED_LINE_GIVERS, empty_hand_in_switch_off,
                                    objective_matches_text)

# Each card's rows, worded as the game shows them
CARDS = {
    ("onett", "onett's yard art on the lid"): [
        "collect 100,000,000 pollen from the mountain top field. 0/100,000,000",
        "collect 250 stacks of inspire. 0/250",
        "catch 250 lobs. 0/250",
        "activate 25 anomalies. 0/25",
        "activate a hive combo in the retro swarm challenge, then complete round 10 or higher. 0/1",
        "earn the hive combo hotshot badge. 0/1",
        "obtain a shining star, black star, or cyan star sticker to give to onett. complete!",
    ],
    ("panda bear", "panda bear's snowbear"): [
        "defeat 5 spiders. 0/5",
        "defeat 5 vicious bees. 0/5",
        "collect 5 gingerbread bears. 1/5",
        "collect 100 snowflake tokens. 0/100",
        "earn 1 battle badge complete!",
        "obtain 6 blueberries to give to panda bear. complete!",
    ],
    ("science bear", "science bear's beesmas lights"): [
        "collect 400,000 pollen with the pulsar. 0/400,000",
        "collect 150,000 pollen with the electro-magnet. 0/150,000",
        "level up the sunflower beams 10 times. 0/10",
        "give a bee a mutation 5 times. 0/5",
        "discover a hive combo. 0/1",
        "chase 77 fireflies. 0/77",
        "obtain 1 traffic light sticker to give to science bear. 0/1",
    ],
}


@pytest.mark.parametrize("card", CARDS)
def test_every_row_matches_its_own_objective_and_no_other(card):
    giver, title = card
    actions = quest_data[giver][title]
    assert len(actions) == len(CARDS[card])
    for index, text in enumerate(CARDS[card]):
        assert [row for row, action in enumerate(actions) if objective_matches_text(action, text)] == [index]


@pytest.mark.parametrize("giver", ["onett", "panda bear", "science bear"])
def test_the_last_quest_of_a_line_is_not_the_beesmas_one(giver):
    assert "beesmas" not in list(quest_data[giver])[-1] and "'s " not in list(quest_data[giver])[-1]


def test_a_beesmas_card_is_part_of_the_quest_log():
    screen = np.zeros((300, 100, 3), np.uint8)
    screen[:80] = quests.BEESMAS_TITLE_BGR
    screen[80:250] = quests.BEESMAS_BODY_BGR
    assert quests.findLogEnd(screen) == 250


@pytest.mark.parametrize("scale", [1, 2])
def test_the_log_carries_on_past_the_gap_between_cards(scale):
    log = np.zeros((300 * scale, 300 * scale, 3), np.uint8)
    log[:100 * scale] = (247, 240, 229)
    log[110 * scale:200 * scale] = (247, 240, 229)
    log[260 * scale:] = (247, 240, 229)  # something in the game world, well below the log
    assert quests.findLogEnd(log) == 200 * scale


def test_a_stray_world_row_above_the_log_is_not_its_start():
    log = np.zeros((300, 300, 3), np.uint8)
    log[0] = log[80:200] = (247, 240, 229)
    assert quests.findLogEnd(log) == 200


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("gap", [0, 10])
def test_a_normal_log_does_not_grow_into_red_world(scale, gap):
    log = np.zeros((200 * scale, 300 * scale, 3), np.uint8)
    log[:100 * scale] = (247, 240, 229)
    log[(100 + gap) * scale:] = quests.BEESMAS_BODY_BGR
    assert quests.findLogEnd(log) == 100 * scale


@pytest.mark.parametrize("color", [(222, 195, 150), (247, 240, 229), tuple(quests.BEESMAS_BODY_BGR)])
def test_past_a_gap_only_a_title_bar_carries_the_log_on(color):
    log = np.zeros((200, 300, 3), np.uint8)
    log[:100] = quests.BEESMAS_TITLE_BGR
    log[110:, :12] = color  # a few pixels of something, not a bar across the log
    assert quests.findLogEnd(log) == 100


@pytest.mark.parametrize("card", CARDS)
def test_a_beesmas_hand_in_never_saves_the_giver_off(card):
    giver, title = card
    assert giver in FIXED_LINE_GIVERS and title in BEESMAS_LINE_QUESTS and title in quest_data[giver]
    last = list(quest_data[giver])[-1]
    assert empty_hand_in_switch_off(title, last, True, 1) == "skip"
    assert empty_hand_in_switch_off(title, last, False, 1) is None
    assert empty_hand_in_switch_off(last, last, True, 1) == "off"


@pytest.mark.parametrize("scale", [1, 2])
def test_red_in_the_gap_does_not_make_the_next_normal_card_a_beesmas_one(scale):
    log = np.zeros((400 * scale, 300 * scale, 3), np.uint8)
    log[:20 * scale] = quests.BEESMAS_TITLE_BGR
    log[20 * scale:100 * scale, :12 * scale] = quests.BEESMAS_BODY_BGR
    log[100 * scale:110 * scale] = quests.BEESMAS_BODY_BGR  # scenery filling the gap
    log[110 * scale:140 * scale] = (247, 240, 229)
    log[140 * scale:250 * scale, :12 * scale] = (222, 195, 150)
    log[250 * scale:] = quests.BEESMAS_BODY_BGR
    assert quests.findLogEnd(log) == 250 * scale


# A normal card and a Beesmas card for each giver that can show both
BOTH_CARDS = [
    ("onett", "star journey 1", "onett's yard art on the lid"),
    ("panda bear", "panda bear: lesson on ladybugs", "panda bear's snowbear"),
    ("science bear", "science bear: preliminary research", "science bear's beesmas lights"),
]


def logScreen(*titles):
    """A quest screen holding these titles, one under the other, as (pixels, text read from it)."""
    pixels = np.zeros((600, 300, 4), np.uint8)
    pixels[..., 3] = 255
    boxes = []
    for index, title in enumerate(titles):
        top = 20 + index * 200
        pixels[top:top + 30, :, :3] = (229, 240, 247)  # RGB
        boxes.append(([[10, top], [290, top], [290, top + 25], [10, top + 25]], (title, 1.0)))
    return Image.fromarray(pixels, "RGBA"), boxes


def questReader(monkeypatch, screens):
    texts = {id(image): boxes for image, boxes in screens}
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=750, multi=1, isRetina=False, display_type="built-in")
    macro.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    macro.convertCyrillic = lambda text: text
    macro.readQuestScreen = lambda screen: texts[id(screen)]
    macro.questMenuOpen, macro.questGiverSteps, macro.questItemUses = False, {}, {}
    macro.questMenuStep = None
    monkeypatch.setattr(quests.ocr, "ocrRead", lambda image, *, bgr=False: [])
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "time", SimpleNamespace(sleep=lambda seconds: None, time=lambda: 0))
    monkeypatch.setattr(quests.cv2, "imwrite", lambda *args: True)
    return macro


def titleRead(macro, giver, screens, **kwargs):
    macro._last_quest_title = {}
    macro.findQuest(giver, questScreens=[image for image, _ in screens], logDetection=False, **kwargs)
    return macro._last_quest_title.get(giver)


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
@pytest.mark.parametrize("layout", ["beesmas above", "beesmas below", "beesmas on an earlier screen", "beesmas only"])
def test_the_beesmas_card_is_only_read_when_the_giver_has_no_other(monkeypatch, giver, normal, beesmas, layout):
    screens = {
        "beesmas above": [logScreen(beesmas, normal)],
        "beesmas below": [logScreen(normal, beesmas)],
        "beesmas on an earlier screen": [logScreen(beesmas), logScreen(normal)],
        "beesmas only": [logScreen(beesmas), logScreen()],
    }[layout]
    macro = questReader(monkeypatch, screens)
    wanted = beesmas if layout == "beesmas only" else quests.matchQuestTitle(giver, normal.split(": ")[-1])
    assert titleRead(macro, giver, screens) == wanted


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
@pytest.mark.parametrize("ending", [". 0/1", ".", "", " 0/1", ". 3/6"])
def test_the_end_of_a_wrapped_row_is_not_a_title(monkeypatch, giver, normal, beesmas, ending):
    macro = questReader(monkeypatch, [])
    for title in (beesmas, normal):
        for screens in ([logScreen(title, giver + ending)], [logScreen(title), logScreen(giver + ending)]):
            macro.readQuestScreen = lambda screen, texts={id(image): boxes for image, boxes in screens}: texts[id(screen)]
            macro.beesmasOnlyGivers = set()
            assert titleRead(macro, giver, screens) == quests.matchQuestTitle(giver, title.split(": ")[-1])


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
def test_a_normal_title_cut_down_to_the_givers_name_is_not_the_beesmas_one(giver, normal, beesmas):
    for text in (giver, giver[:-1], giver + ":", giver + " les", giver + "'s"):
        assert quests.matchQuestTitle(giver, text) != beesmas
    assert quests.matchQuestTitle(giver, beesmas) == quests.matchQuestTitle(giver, beesmas[:-1]) == beesmas
    for title in quest_data[giver]:
        assert quests.matchQuestTitle(giver, title) == title
        assert title == beesmas or quests.matchQuestTitle(giver, f"{giver} {title}") != beesmas


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
def test_one_watched_screen_does_not_show_there_is_no_normal_card(monkeypatch, giver, normal, beesmas):
    macro, setCards, find = openList(monkeypatch, [beesmas], [])
    watched, readLive = [logScreen(beesmas)], macro.readQuestScreen
    macro.readQuestScreen = lambda screen: watched[0][1] if screen is watched[0][0] else readLive(screen)
    assert titleRead(macro, giver, watched, wholeList=False) is None
    # once a search of the whole list has shown only the Beesmas card, the watched screen is enough
    assert find(giver)[0] == beesmas
    assert titleRead(macro, giver, watched, wholeList=False) == beesmas


def listScroller(screens, position):
    """Scrolls a list where every notch is 50 pixels and brings up the next screen."""
    def scroll(screen, notches):
        before = position[0]
        position[0] = max(0, min(before + notches, len(screens) - 1))
        return screens[position[0]][0], (position[0] - before) * 50
    return scroll


@pytest.mark.parametrize("cards, wanted, endsAt", [
    (["beesmas", "nothing", "normal"], "lesson on ladybugs", 2),
    (["beesmas", "nothing", "nothing"], "panda bear's snowbear", 0),
    (["nothing", "nothing", "beesmas"], "panda bear's snowbear", 2),
])
def test_a_live_search_reaches_the_end_of_the_list_before_using_the_beesmas_card(monkeypatch, cards, wanted, endsAt):
    titles = {"beesmas": ["panda bear's snowbear"], "normal": ["panda bear: lesson on ladybugs"], "nothing": []}
    screens = [logScreen(*titles[card]) for card in cards]
    macro = questReader(monkeypatch, screens)
    position = [0]
    macro.toggleInventory = lambda state: None
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None
    macro._scrollQuestsToTop = lambda: not position.__setitem__(0, 0)
    monkeypatch.setattr(quests, "screenshotQuest", lambda window: screens[position[0]][0])

    macro.scrollQuestList = listScroller(screens, position)
    # where the list stood when the title was picked, before reading its rows scrolls on
    pickedAt = []
    macro.logger = SimpleNamespace(webhook=lambda title, text, *args, **kwargs: (
        pickedAt.append(position[0]) if text.startswith("Quest Title") else None))
    macro.findQuest("panda bear", keepQuestMenuOpen=True)
    assert macro._last_quest_title["panda bear"] == wanted
    assert macro.questGiverSteps["panda bear"] == endsAt * 50
    assert pickedAt == [endsAt]


def openList(monkeypatch, *cards):
    """A live quest list with these titles on its screens. Closing the menu goes through the real toggleQuest."""
    screens = [logScreen(*titles) for titles in cards]
    macro = questReader(monkeypatch, screens)
    position, trips, pickedAt = [0], [], []
    # where the list stood when the title was picked, before reading its rows scrolls on
    macro.logger = SimpleNamespace(webhook=lambda title, text, *args, **kwargs: (
        pickedAt.append(position[0]) if text.startswith("Quest Title") else None))
    macro.toggleInventory = lambda state: setattr(macro, "questMenuOpen", False)
    macro.moveMouseToDefault = lambda: None
    macro._scrollQuestsToTop = lambda: trips.append("top") or not position.__setitem__(0, 0)
    macro.scrollQuestList = listScroller(screens, position)
    macro.questNotch, macro.questMostNotches = 50, 1
    macro.questScrollStep = lambda screen: 1
    for name in ("moveTo", "moveBy", "click"):
        monkeypatch.setattr(quests.mouse, name, lambda *args: None)
    monkeypatch.setattr(quests, "screenshotQuest", lambda window: screens[position[0]][0])

    def setCards(*cards):
        screens[:] = [logScreen(*titles) for titles in cards]
        texts = {id(image): boxes for image, boxes in screens}
        macro.readQuestScreen = lambda screen: texts[id(screen)]

    def find(giver):
        macro._last_quest_title = {}
        trips.clear()
        macro.findQuest(giver, keepQuestMenuOpen=True)
        return macro._last_quest_title.get(giver), pickedAt[-1], len(trips)
    return macro, setCards, find


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
def test_a_recorded_beesmas_card_is_returned_to_without_searching(monkeypatch, giver, normal, beesmas):
    macro, setCards, find = openList(monkeypatch, [], [], [beesmas], [], ["polar bear: beetle brew"])
    assert find(giver) == (beesmas, 2, 2)  # to the top to search, then again to go back to the card
    assert find("polar bear")[1] == 4
    assert find(giver) == (beesmas, 2, 0)
    assert macro.questGiverSteps[giver] == 100 and giver in macro.beesmasOnlyGivers


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
@pytest.mark.parametrize("cards", ["normal below", "normal above"])
def test_a_normal_card_beside_a_recorded_beesmas_one_wins(monkeypatch, giver, normal, beesmas, cards):
    macro, setCards, find = openList(monkeypatch, [], [beesmas], [])
    find(giver)
    setCards([], [beesmas, normal] if cards == "normal below" else [normal, beesmas], [])
    assert find(giver) == (quests.matchQuestTitle(giver, normal.split(": ")[-1]), 1, 0)
    assert giver not in macro.beesmasOnlyGivers


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
@pytest.mark.parametrize("where", [0, 3])
def test_a_normal_quest_taken_after_the_beesmas_card_was_recorded_is_found(monkeypatch, giver, normal, beesmas, where):
    macro, setCards, find = openList(monkeypatch, [], [beesmas], [], [])
    assert find(giver)[0] == beesmas
    macro.closeQuestMenu()  # every trip to a quest giver starts with a reset, which does this
    cards = [[], [beesmas], [], []]
    cards[where] = [normal]
    setCards(*cards)
    assert find(giver)[:2] == (quests.matchQuestTitle(giver, normal.split(": ")[-1]), where)


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
def test_saved_screens_that_miss_the_normal_title_do_not_hide_it_from_the_live_read(monkeypatch, giver, normal, beesmas):
    macro, setCards, find = openList(monkeypatch, [normal], [], [beesmas], [])
    saved = [logScreen(), logScreen(), logScreen(beesmas), logScreen()]  # no title read on the first, and no rows
    texts, readLive = {id(image): boxes for image, boxes in saved}, macro.readQuestScreen
    macro.readQuestScreen = lambda screen: texts[id(screen)] if id(screen) in texts else readLive(screen)
    macro.questMenuOpen, macro.questMenuStep, macro.questScanSteps = True, 0, [0, 50, 100, 150]
    assert macro.findQuest(giver, questScreens=[image for image, _ in saved], logDetection=False) is None
    assert find(giver)[:2] == (quests.matchQuestTitle(giver, normal.split(": ")[-1]), 0)


def test_a_beesmas_card_that_moved_is_searched_for_from_the_top(monkeypatch):
    macro, setCards, find = openList(monkeypatch, [], [], ["panda bear's snowbear"], [])
    find("panda bear")
    setCards(["panda bear's snowbear"], [], [], [])
    assert find("panda bear") == ("panda bear's snowbear", 0, 2)


def test_a_beesmas_card_at_a_place_recorded_for_a_normal_one_does_not_count(monkeypatch):
    macro, setCards, find = openList(monkeypatch, [], ["panda bear: lesson on ladybugs"], [], [])
    find("panda bear")
    setCards([], ["panda bear's snowbear"], [], ["panda bear: lesson on ladybugs"])
    assert find("panda bear")[:2] == ("lesson on ladybugs", 3)


@pytest.mark.parametrize("scale", [1, 2])
def test_a_normal_log_does_not_grow_into_title_green_world(scale):
    log = np.zeros((200 * scale, 300 * scale, 3), np.uint8)
    log[:100 * scale] = (247, 240, 229)
    log[100 * scale:, :2 * scale] = quests.BEESMAS_TITLE_BGR
    assert quests.findLogEnd(log) == 100 * scale


def test_a_beesmas_title_bar_is_cut_off_before_its_rows_are_read(monkeypatch):
    image, boxes = logScreen()
    pixels = np.array(image)
    pixels[20:60, :, :3] = quests.BEESMAS_TITLE_BGR[::-1]
    pixels[60:120, :, :3] = quests.BEESMAS_BODY_BGR[::-1]
    pixels[70:110, 8:292, :3] = (230, 60, 60)  # the one row, unfinished
    pixels[28:53, 20:180, :3] = pixels[78:103, 20:180, :3] = 0  # the text on the bar and on the row
    screen = (Image.fromarray(pixels, "RGBA"),
              [([[10, 25], [290, 25], [290, 50], [10, 50]], ("science bear's beesmas lights", 1.0))])
    macro = questReader(monkeypatch, [screen])
    actions = quest_data["science bear"]["science bear's beesmas lights"]
    monkeypatch.setitem(quest_data["science bear"], "science bear's beesmas lights", actions[:2])
    # the screen is BGR by the time it is read: the green bar reads as finished, the red row as not
    monkeypatch.setattr(quests.ocr, "ocrRead", lambda image, *, bgr=False: [[None, (
        "complete!" if np.array(image)[..., 1].mean() > np.array(image)[..., 2].mean() else "0/1", 1.0)]])
    # the second row is off screen, and the title bar must not stand in for it
    assert macro.findQuest("science bear", questScreens=[screen[0]], logDetection=False) is None


def test_a_stop_on_the_way_back_to_the_beesmas_card_records_nothing(monkeypatch):
    screens = [logScreen(), logScreen("panda bear's snowbear")]
    macro = questReader(monkeypatch, screens)
    position, trips = [0], []
    macro.toggleInventory = lambda state: None
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None
    macro._scrollQuestsToTop = lambda: trips.append("top") or len(trips) == 1
    monkeypatch.setattr(quests, "is_stopped", lambda: len(trips) > 1)
    monkeypatch.setattr(quests, "screenshotQuest", lambda window: screens[position[0]][0])
    macro.scrollQuestList = listScroller(screens, position)
    assert macro.findQuest("panda bear", keepQuestMenuOpen=True, logDetection=False) is None
    assert len(trips) == 2 and macro.questGiverSteps == {}
