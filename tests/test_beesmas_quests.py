from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from modules.macro import quests
from modules.macro.game_data import quest_data
from modules.quest_planning import (BEESMAS_QUESTS, FIXED_LINE_GIVERS, empty_hand_in_switch_off,
                                    loot_tasks, objective_matches_text)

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
    ("polar bear", "polar bear's beesmas feast"): [
        "collect 10,000,000 pollen from the pumpkin patch. 0/10,000,000",
        "collect 2 hours of satisfying nectar. (0%)",
        "pop 10 puffshrooms in the pumpkin patch. 0/10",
        "pop 10 puffshrooms in the strawberry field. 0/10",
        "pop 1 rare puffshroom. 0/1",
        "collect 500 sunflower seeds. complete!",
        "collect 10 gingerbread bears. 1/10",
    ],
    ("brown bear", "brown bear's stockings"): [
        "collect 1,000,000 pollen from the clover field. complete!",
        "collect 500 ability tokens. complete!",
        "collect 250 tokens from sprouts. 21/250",
        "collect 25 bitterberries. complete!",
        "collect 5 field dice. complete!",
        "collect 5 micro-converters. complete!",
    ],
    ("black bear", "black bear's honey wreath"): [
        "make 5,000 honey. complete!",
        "collect 2,500 white pollen. 1,608/2,500",
        "catch 25 bloom petals. 0/25",
        "collect 25 honey tokens. 0/25",
        "collect 10 tokens from leaves. 0/10",
        "collect 10 snowflakes. 1/10",
    ],
    ("mother bear", "mother bear's gingerbread house"): [
        "collect 10,000 pollen from the sunflower field. complete!",
        "collect 100 treat tokens. complete!",
        "collect 100 strawberries. complete!",
        "collect 100 blueberries. complete!",
        "collect 100 gumdrops. 50/100",
        "collect 10 moon charms. complete!",
    ],
    ("honey bee", "honey bee's honey wreath"): [
        "make 999,999,999 honey. 0/999,999,999",
        "complete 99,999 honey conversion links. 0/99,999",
        "collect 99,999 honey tokens. 0/99,999",
        "collect 9,999 tokens from honeystorms. 0/9,999",
        "catch 999 yellow bloom petals. 0/999",
        "collect 999 honey tokens in the hub field. 0/999",
        "collect 999 honey gift lobs. 0/999",
        "discover the handsome hive combo. 0/1",
        "give honey bee a honey bee bear sticker. 0/1",
    ],
    ("bucko bee", "bucko bee's snow machine"): [
        "collect 500,000,000 pollen from the bamboo field. 0/500,000,000",
        "collect 1,000 snowflakes. 656/1,000",
        "catch 500 blue bloom petals. 162/500",
        "catch 100 cyan bloom petals. 10/100",
        "grow 50 bamboo shoots. 2/50",
        "collect 10 blue extracts from bamboo shoots. 1/10",
        'discover the "explosively cool" hive combo. 0/1',
        'discover the "blue team go!" hive combo. 0/1',
    ],
    ("riley bee", "riley bee's honeyday candles"): [
        "collect 500,000,000 pollen from the rose field. 388,968,847/500,000,000",
        "collect 100 soft waxes. 5/100",
        "collect 1 hour of flame heat. 0s (0%)",
        "defeat 10 fire ants. complete!",
        "defeat 500 brambles. 0/500",
        "collect 10 red extracts from the rosebud. 0/10",
        'discover the "mischief maker" hive combo. 0/1',
        'discover the "red team go!" hive combo. 0/1',
    ],
    ("spirit bear", "spirit bear's galentine's shrine"): [
        "collect 4,000,000,000 white pollen. 0/4,000,000,000",
        "collect 40,000,000 goo from the rose field. 0/40,000,000",
        "catch 4,000 white bloom petals. 0/4,000",
        "collect 1,100 tokens from wild windy bee. 0/1,100",
        "let lobs bounce 400 times. 0/400",
        "share 400 jelly bean tokens. 0/400",
        "match 80 pairs in memory match games. 0/80",
        "grow a rosebud to level 10. 0/10",
        "donate 1 star jelly to the wind shrine. 0/1",
        "obtain 1 pink chair sticker to give to spirit bear. 0/1",
    ],
}


@pytest.mark.parametrize("card", CARDS)
def test_every_row_matches_its_own_objective_and_no_other(card):
    giver, title = card
    actions = quest_data[giver][title]
    assert len(actions) == len(CARDS[card])
    for index, text in enumerate(CARDS[card]):
        assert [row for row, action in enumerate(actions) if objective_matches_text(action, text)] == [index]


@pytest.mark.parametrize("giver", ["onett", "panda bear", "science bear", "mother bear", "spirit bear"])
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


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("row", range(10))
@pytest.mark.parametrize("color", [(222, 195, 150), (247, 240, 229)])
def test_a_few_world_pixels_in_the_gap_do_not_end_the_log(scale, row, color):
    log = np.zeros((300 * scale, 300 * scale, 3), np.uint8)
    for top in (0, 110):
        log[top * scale:(top + 30) * scale] = (247, 240, 229)
        log[(top + 30) * scale:(top + 100) * scale] = (222, 195, 150)
    log[(100 + row) * scale, :3 * scale] = color  # snow or sky behind the see-through gap
    assert quests.findLogEnd(log) == 210 * scale
    assert len(quests.findTitleBars(log)) == 2


@pytest.mark.parametrize("scale", [1, 2])
def test_a_title_colored_stripe_in_the_world_is_not_a_card(scale):
    log = np.zeros((300 * scale, 300 * scale, 3), np.uint8)
    log[:30 * scale] = (247, 240, 229)
    log[30 * scale:100 * scale] = (222, 195, 150)
    log[110 * scale:, :3 * scale] = (222, 195, 150)
    log[113 * scale, :180 * scale] = (247, 240, 229)
    assert quests.findLogEnd(log) == 100 * scale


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
    assert title in BEESMAS_QUESTS and title in quest_data[giver]
    if giver not in FIXED_LINE_GIVERS:
        return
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
    ("polar bear", "polar bear: beetle brew", "polar bear's beesmas feast"),
    ("brown bear", "brown bear: straw-spide", "brown bear's stockings"),
    ("black bear", "black bear: just blue", "black bear's honey wreath"),
    ("mother bear", "treat tutorial", "mother bear's gingerbread house"),
    ("honey bee", "honey bee: honey hunt", "honey bee's honey wreath"),
    ("bucko bee", "bucko bee: medley", "bucko bee's snow machine"),
    ("riley bee", "riley bee: rampage", "riley bee's honeyday candles"),
    ("spirit bear", "spirit's starter", "spirit bear's galentine's shrine"),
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
    macro.noteTimedBearQuest = lambda giver, quest: None
    monkeypatch.setattr(quests.ocr, "ocrRead", lambda image, *, bgr=False: [])
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "time", SimpleNamespace(sleep=lambda seconds: None, time=lambda: 0))
    monkeypatch.setattr(quests.cv2, "imwrite", lambda *args: True)
    return macro


def titleRead(macro, giver, screens, **kwargs):
    titles = []
    macro.logger = SimpleNamespace(webhook=lambda heading, text, *args, **kwargs: (
        titles.append(text.split(": ", 1)[1]) if text.startswith("Quest Title") else None))
    macro.findQuest(giver, questScreens=[image for image, _ in screens], **kwargs)
    return titles[-1] if titles else None


def expectedTitle(giver, card):
    short = card.split(": ")[-1]
    return short if giver == "brown bear" or card in BEESMAS_QUESTS else quests.matchQuestTitle(giver, short)


@pytest.fixture(autouse=True)
def beesmasOn(monkeypatch, questState):
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: True)


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
@pytest.mark.parametrize("layout", ["beesmas below", "beesmas on an earlier screen"])
def test_each_of_a_givers_two_cards_is_read_in_either_order(monkeypatch, giver, normal, beesmas, layout):
    screens = {
        "beesmas below": [logScreen(normal, beesmas)],
        "beesmas on an earlier screen": [logScreen(beesmas), logScreen(normal)],
    }[layout]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, giver, screens, beesmas=False) == expectedTitle(giver, normal)
    assert titleRead(macro, giver, screens, beesmas=True) == beesmas


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS[:3])
@pytest.mark.parametrize("ending", [". 0/1", ".", "", " 0/1", ". 3/6"])
def test_the_end_of_a_wrapped_row_is_not_a_title(monkeypatch, giver, normal, beesmas, ending):
    macro = questReader(monkeypatch, [])
    for title, isBeesmas in ((beesmas, True), (normal, False)):
        for screens in ([logScreen(title, giver + ending)], [logScreen(title), logScreen(giver + ending)]):
            macro.readQuestScreen = lambda screen, texts={id(image): boxes for image, boxes in screens}: texts[id(screen)]
            assert titleRead(macro, giver, screens, beesmas=isBeesmas) == expectedTitle(giver, title)


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
def test_only_the_beesmas_title_is_told_as_one(giver, normal, beesmas):
    for text in (giver, giver[:-1], giver + ":", giver + " les", *(title for title in quest_data[giver] if title != beesmas)):
        assert not quests.isBeesmasTitle(giver, text)
    assert quests.isBeesmasTitle(giver, beesmas) and quests.isBeesmasTitle(giver, beesmas[:-1])


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
def test_a_beesmas_title_with_lost_spaces_is_not_the_normal_quest(monkeypatch, giver, normal, beesmas):
    name = beesmas[len(giver) + 3:]
    for text in (giver + "'s" + name, giver.replace(" ", "") + "'s " + name, beesmas.replace(" ", ""),
                 giver + "' s " + name, giver + " " + name):
        assert quests.isBeesmasTitle(giver, text), text
        screens = [logScreen(text)]
        assert titleRead(questReader(monkeypatch, screens), giver, screens, beesmas=False) is None, text
        screens = [logScreen(text, normal)]
        assert titleRead(questReader(monkeypatch, screens), giver, screens, beesmas=False) == expectedTitle(giver, normal), text


def twoCards(normal, beesmas):
    """A macro whose card reads give these pending rows; None is a card that isn't there."""
    macro = quests.QuestMixin()
    macro.setdat, macro.questItemUses = {}, {}
    cards = {False: normal, True: beesmas}
    titles = {False: "polar bear: beetle brew", True: "polar bear's beesmas feast"}

    def readQuestCard(giver, screens, keepOpen, log, cache, beesmas):
        if cards[beesmas] is None:
            return None
        macro._last_quest_title = {giver: titles[bool(beesmas)]}
        macro.recordQuestObjectives(giver, titles[bool(beesmas)], ["gather_pumpkin", "kill_2_ant"],
                                    ["incomplete" if action in cards[bool(beesmas)] else "complete"
                                     for action in ("gather_pumpkin", "kill_2_ant")])
        return cards[bool(beesmas)]
    macro.readQuestCard = readQuestCard
    return macro


@pytest.mark.parametrize("reads, talks", [
    ([([], ["gather_pumpkin"]), (["kill_2_ant"], ["gather_pumpkin"])], 1),  # one talk was not enough
    ([(["kill_2_ant"], ["gather_pumpkin"])], 0),  # both there, neither ready
    ([(["kill_2_ant"], None), (["kill_2_ant"], None)], 1),  # nothing more to give
    ([(None, []), (None, None), ([], None), (None, None), (["kill_2_ant"], None)], 3),  # no endless talking
])
def test_the_giver_is_talked_to_again_only_while_it_helps(monkeypatch, reads, talks):
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = quests.QuestMixin()
    presses, left = [], list(reads)
    macro.findQuest = lambda giver, **kwargs: macro.questCards.__setitem__(giver, dict(enumerate(left.pop(0))))
    macro.keyboard = SimpleNamespace(press=presses.append)
    macro.clickdialog = lambda: True
    macro.giveHandIn = lambda giver: True
    assert macro.talkUntilQuestsSettled("polar bear")
    assert presses == ["e"] * talks


def test_only_beesmas_does_not_talk_when_the_beesmas_card_is_missing(monkeypatch):
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = quests.QuestMixin()
    macro.setdat = {"quest_only_beesmas": True, "quest_beesmas": True}
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: True)
    presses = []
    macro.findQuest = lambda giver, **kwargs: macro.questCards.__setitem__(giver, {True: None})
    macro.keyboard = SimpleNamespace(press=presses.append)
    macro.clickdialog = lambda: True
    macro.giveHandIn = lambda giver: True
    assert macro.talkUntilQuestsSettled("honey bee")
    assert presses == []


def test_only_beesmas_hand_in_does_not_press_for_a_normal_quest(monkeypatch):
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = twoCards(None, [])
    macro.setdat["quest_only_beesmas"] = True
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: True)
    presses = []
    macro.goToQuestGiver = lambda giver, reason: True
    macro.giveHandIn = macro.declineHandIn = lambda giver: False
    macro.clickdialog = lambda: True
    macro.keyboard = SimpleNamespace(press=presses.append)
    macro.reset = lambda **kwargs: None
    macro.talkUntilQuestsSettled = lambda giver: True
    # Hand-in removed the Beesmas card; another E would take the normal quest instead
    macro.readQuestCard = lambda *args: None
    macro.getNewQuest("honey bee", True)
    assert presses == []


def test_only_beesmas_quests_leaves_the_normal_ones_alone(monkeypatch):
    macro = twoCards(["kill_2_ant"], ["gather_pumpkin"])
    assert macro.findQuest("honey bee") == ["kill_2_ant", "gather_pumpkin"]
    macro.setdat["quest_only_beesmas"] = True  # the normal quest read before is dropped too
    for screens in (None, [object()]):
        assert macro.findQuest("honey bee", questScreens=screens) == ["gather_pumpkin"]
        assert {row["title"] for row in macro.questObservations["honey bee"]} == {"polar bear's beesmas feast"}
    assert macro.findQuest("polar bear") == ["kill_2_ant", "gather_pumpkin"]
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: False)
    assert not macro.onlyBeesmasQuests("honey bee")


def test_a_beesmas_quest_missed_on_the_way_back_is_looked_for_again(monkeypatch):
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = twoCards(None, ["gather_pumpkin"])
    macro.setdat["quest_only_beesmas"] = True
    readQuestCard = macro.readQuestCard
    macro.goToQuestGiver = lambda giver, reason: True
    macro.giveHandIn = macro.declineHandIn = lambda giver: False
    macro.clickdialog, macro.keyboard = lambda: True, SimpleNamespace(press=lambda key: None)
    macro.reset = lambda **kwargs: setattr(macro, "readQuestCard", lambda *args: None)
    assert macro.getNewQuest("honey bee", False) is None
    assert macro.questCards["honey bee"] == {}  # not known to be gone
    macro.readQuestCard = readQuestCard
    assert macro.findQuest("honey bee") == ["gather_pumpkin"]


def test_beesmas_quests_are_left_alone_out_of_season(monkeypatch):
    macro = twoCards(["kill_2_ant"], ["gather_pumpkin"])
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: False)
    assert macro.findQuest("polar bear", questScreens=[object()]) == ["kill_2_ant"]
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: True)
    assert macro.findQuest("polar bear", questScreens=[object()]) == ["kill_2_ant", "gather_pumpkin"]


@pytest.mark.parametrize("screens", [None, [object()]])
def test_beesmas_quests_can_be_switched_off(screens):
    macro = twoCards(["kill_2_ant"], ["gather_pumpkin"])
    assert macro.findQuest("honey bee") == ["kill_2_ant", "gather_pumpkin"]  # on unless switched off
    macro.setdat.update(quest_beesmas=False, quest_only_beesmas=True)
    assert not macro.onlyBeesmasQuests("honey bee")
    assert macro.findQuest("honey bee", questScreens=screens) == ["kill_2_ant"]  # the one read before is dropped too
    assert {row["title"] for row in macro.questObservations["honey bee"]} == {"polar bear: beetle brew"}


def test_the_normal_quest_is_still_asked_for_when_the_beesmas_one_took_the_talk(monkeypatch):
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    macro = twoCards(None, ["gather_pumpkin"])
    macro.setdat["quest_beesmas"] = False
    normalQuest = twoCards(["kill_2_ant"], ["gather_pumpkin"]).readQuestCard
    presses = []
    macro.goToQuestGiver = lambda giver, reason: True
    macro.giveHandIn = macro.declineHandIn = lambda giver: False
    macro.clickdialog, macro.reset = lambda: True, lambda **kwargs: None

    def press(key):
        presses.append(key)
        if len(presses) == 3:  # two for the first talk
            macro.readQuestCard = normalQuest
    macro.keyboard = SimpleNamespace(press=press)
    assert macro.getNewQuest("honey bee", False) == ["kill_2_ant"]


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


@pytest.mark.parametrize("title", sorted(BEESMAS_QUESTS))
def test_a_cut_off_beesmas_title_is_never_read_as_a_normal_quest(monkeypatch, title):
    giver = next(giver for giver in quest_data if title in quest_data[giver])
    for cut in [title.rsplit(" ", 1)[0]] + [title[:length].rstrip() for length in range(len(giver) + 3, len(title))]:
        screens = [logScreen(cut)]
        macro = questReader(monkeypatch, screens)
        # Read as the Beesmas quest or not at all
        assert titleRead(macro, giver, screens, beesmas=False) is None, cut


@pytest.fixture
def visited(monkeypatch):
    """Visit Polar Bear, whose log shows these two quests throughout, at a time that can be moved."""
    clock = [100000.0]
    monkeypatch.setattr(quests, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)

    def run(normal, beesmas, declines=False):
        macro = twoCards(normal, beesmas)
        macro.goToQuestGiver = lambda giver, reason: True
        macro.giveHandIn, macro.declineHandIn = lambda giver: False, lambda giver: declines
        macro.clickdialog, macro.keyboard, macro.reset = lambda: True, SimpleNamespace(press=lambda key: None), lambda: None
        return macro, clock, macro.getNewQuest("polar bear", True)
    return run


def test_a_beesmas_quest_that_stays_finished_is_left_for_an_hour(visited):
    macro, clock, left = visited(["kill_2_ant"], [])
    assert left == macro.findQuest("polar bear") == ["kill_2_ant"]
    clock[0] += 60 * 60
    assert macro.findQuest("polar bear") == []


@pytest.mark.parametrize("normal, beesmas, left", [
    (["kill_2_ant"], [], ["kill_2_ant"]),
    ([], ["gather_pumpkin"], ["gather_pumpkin"]),
    ([], [], None),  # no telling which one asked
])
def test_a_declined_hand_in_leaves_only_the_quest_that_asked(visited, normal, beesmas, left):
    macro, _, result = visited(normal, beesmas, declines=True)
    assert result == quests.HAND_IN_DECLINED
    assert macro.setAsideDeclinedQuest("polar bear") == left
    # The same quest asks again on every talk, which no longer ends the visit
    assert macro.handInDeclined("polar bear") is (left is None)


@pytest.mark.parametrize("normal", [None, []])
@pytest.mark.parametrize("talks", [2, 3, 5, 99])
def test_a_beesmas_quest_left_alone_that_asks_for_items_does_not_end_the_visit(visited, normal, talks):
    """It asks on every talk, and the giver's normal quest only comes up after some of them."""
    macro, _, _ = visited(["kill_2_ant"], [])
    presses = []
    macro.setdat["quest_beesmas"] = False
    macro.questCards.clear()

    def readQuestCard(*_args):
        left = ["kill_2_ant"] if len(presses) >= talks else normal
        if left is not None:
            macro.recordQuestObjectives("polar bear", "polar bear: beetle brew", ["kill_2_ant"],
                                        ["incomplete" if left else "complete"])
        return left
    macro.readQuestCard = readQuestCard
    macro.declineHandIn = lambda giver: True
    macro.keyboard = SimpleNamespace(press=presses.append)
    result = macro.getNewQuest("polar bear", normal == [])
    if talks < 99:
        assert result == ["kill_2_ant"]
    else:  # a finished one that is never taken is what asked, or can't be handed in
        assert result == (quests.HAND_IN_DECLINED if normal == [] else None)


def test_a_quest_that_is_not_in_the_list_is_searched_for_again_only_after_a_talk():
    macro = twoCards(["kill_2_ant"], None)
    read, readQuestCard = [], macro.readQuestCard
    macro.readQuestCard = lambda *args: read.append(args[-1]) or readQuestCard(*args)
    macro.findQuest("polar bear")
    macro.findQuest("polar bear")
    macro.questCards.pop("polar bear")
    macro.findQuest("polar bear")
    assert read == [False, True, False, False, True]


def test_a_quest_the_read_lost_is_looked_for_again():
    macro = twoCards(["kill_2_ant"], ["gather_pumpkin"])
    macro.findQuest("polar bear")
    readQuestCard, macro.readQuestCard = macro.readQuestCard, lambda *args: None
    assert macro.findQuest("polar bear") is None
    macro.readQuestCard = readQuestCard
    assert macro.findQuest("polar bear") == ["kill_2_ant", "gather_pumpkin"]


def test_a_scan_that_misses_a_quests_rows_leaves_the_last_read_alone():
    macro = twoCards(["kill_2_ant"], ["gather_pumpkin"])
    macro.findQuest("polar bear")
    before, readQuestCard = macro.questObservations["polar bear"], macro.readQuestCard

    def missedRows(*args):
        macro.questCardSeen = True  # the Beesmas title shows, but not all its rows
        return None if args[-1] else readQuestCard(*args)
    macro.readQuestCard = missedRows
    assert macro.findQuest("polar bear", questScreens=[object()]) is None
    assert macro.questObservations["polar bear"] == before


@pytest.mark.parametrize("title, match", [
    ("Honey Wreath?", True), ("Honey Bee's Honey Wreath?", True), ("Honey Wreatn", True),
    ("Black Bear's Honey Wreath", False), ("Black Bear's Honey Wreatn", False),
    ("Honey Bee: Honey Hunt", False), ("Honey Bee Bear sticker", False),
])
def test_only_honey_bees_wreath_matches(monkeypatch, title, match):
    screens = [logScreen(title)]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, "honey bee", screens, beesmas=True) == ("honey bee's honey wreath" if match else None)
    if match:
        assert titleRead(macro, "black bear", screens, beesmas=True) is None


@pytest.mark.parametrize("action, settings, tasks", [
    ("loot_25_bitterberries", {"spider": True}, ["kill_spider"]),
    ("loot_25_bitterberries", {"spider": True, "spider_loot": False}, []),
    ("loot_5_micro-converter", {"coconut_crab": True}, ["kill_coconut_crab"]),
    ("loot_5_micro-converter", {"mondo_buff": True, "mondo_buff_loot": True}, ["mondo_buff"]),
    ("loot_5_micro-converter", {"mondo_buff": True}, []),
    ("loot_5_micro-converter", {"mondo_buff": True, "mondo_buff_loot": True, "mondo_buff_damage": True}, []),
    ("loot_100_soft wax", {"quest_blender_item": "soft wax", "winter_memory_match": True},
     ["blender_quest_craft", "collect_winter_memory_match"]),
    ("loot_100_gumdrops", {"quest_blender_item": "field dice", "memory_match": True,
                           "memory_match_disabled_rewards": ["gumdrops"]}, []),
    ("nectar_satisfying", {"planters_mode": 2, "auto_priority_1_nectar": "satisfying"}, ["planters"]),
    ("nectar_satisfying", {"planters_mode": 2, "auto_priority_1_nectar": "satisfying", "auto_upkeep_nectars": 1}, []),
])
def test_a_drop_only_uses_sources_the_player_enabled(action, settings, tasks):
    assert loot_tasks({"action": action}, settings) == tasks
