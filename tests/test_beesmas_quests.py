from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from modules.macro import quests
from modules.macro.game_data import quest_data
from modules.quest_planning import (BEESMAS_QUESTS, FIXED_LINE_GIVERS, empty_hand_in_switch_off,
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
    return short if giver == "brown bear" and card not in BEESMAS_QUESTS else quests.matchQuestTitle(giver, short)


@pytest.fixture(autouse=True)
def beesmasOn(monkeypatch):
    monkeypatch.setattr(quests.game_data, "BEESMAS_ON", True)


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
@pytest.mark.parametrize("layout", ["beesmas above", "beesmas below", "beesmas on an earlier screen"])
def test_each_of_a_givers_two_cards_is_read_in_either_order(monkeypatch, giver, normal, beesmas, layout):
    screens = {
        "beesmas above": [logScreen(beesmas, normal)],
        "beesmas below": [logScreen(normal, beesmas)],
        "beesmas on an earlier screen": [logScreen(beesmas), logScreen(normal)],
    }[layout]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, giver, screens, beesmas=False) == expectedTitle(giver, normal)
    assert titleRead(macro, giver, screens, beesmas=True) == beesmas


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
def test_one_card_alone_is_not_read_as_the_other(monkeypatch, giver, normal, beesmas):
    for only, missing in ((beesmas, False), (normal, True)):
        screens = [logScreen(only), logScreen()]
        macro = questReader(monkeypatch, screens)
        assert titleRead(macro, giver, screens, beesmas=missing) is None


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
@pytest.mark.parametrize("ending", [". 0/1", ".", "", " 0/1", ". 3/6"])
def test_the_end_of_a_wrapped_row_is_not_a_title(monkeypatch, giver, normal, beesmas, ending):
    macro = questReader(monkeypatch, [])
    for title, isBeesmas in ((beesmas, True), (normal, False)):
        for screens in ([logScreen(title, giver + ending)], [logScreen(title), logScreen(giver + ending)]):
            macro.readQuestScreen = lambda screen, texts={id(image): boxes for image, boxes in screens}: texts[id(screen)]
            assert titleRead(macro, giver, screens, beesmas=isBeesmas) == expectedTitle(giver, title)


@pytest.mark.parametrize("giver, normal, beesmas", BOTH_CARDS)
def test_a_normal_title_cut_down_to_the_givers_name_is_not_the_beesmas_one(giver, normal, beesmas):
    for text in (giver, giver[:-1], giver + ":", giver + " les", giver + "'s"):
        assert quests.matchQuestTitle(giver, text) != beesmas
    assert quests.matchQuestTitle(giver, beesmas) == quests.matchQuestTitle(giver, beesmas[:-1]) == beesmas
    for title in quest_data[giver]:
        assert quests.matchQuestTitle(giver, title) == title
        assert title == beesmas or quests.matchQuestTitle(giver, f"{giver} {title}") != beesmas


def twoCards(normal, beesmas):
    """A macro whose card reads give these pending rows; None is a card that isn't there."""
    macro = quests.QuestMixin()
    macro.setdat, macro.questItemUses = {}, {}
    cards = {False: normal, True: beesmas}
    titles = {False: "polar bear: beetle brew", True: "polar bear's beesmas feast"}

    def readQuestCard(giver, questScreens=None, keepQuestMenuOpen=False, logDetection=True, ocrCache=None, beesmas=False,
                      wholeList=True):
        if cards[bool(beesmas)] is None:
            return None
        macro._last_quest_title = {giver: titles[bool(beesmas)]}
        macro.recordQuestObjectives(giver, titles[bool(beesmas)], ["gather_pumpkin", "kill_2_ant"],
                                    ["incomplete" if action in cards[bool(beesmas)] else "complete"
                                     for action in ("gather_pumpkin", "kill_2_ant")])
        return cards[bool(beesmas)]
    macro.readQuestCard = readQuestCard
    return macro, cards


@pytest.mark.parametrize("normal, beesmas, expected", [
    (["kill_2_ant"], ["gather_pumpkin"], ["kill_2_ant", "gather_pumpkin"]),
    (["gather_pumpkin"], ["gather_pumpkin"], ["gather_pumpkin"]),
    (["kill_2_ant"], None, ["kill_2_ant"]),
    (None, ["gather_pumpkin"], ["gather_pumpkin"]),
    ([], ["gather_pumpkin"], []),
    (["kill_2_ant"], [], []),
    (None, None, None),
])
def test_the_two_quests_of_a_giver_are_worked_as_one(normal, beesmas, expected):
    macro, _ = twoCards(normal, beesmas)
    assert macro.findQuest("polar bear", questScreens=[object()]) == expected
    titles = [row["title"] for row in macro.questObservations.get("polar bear") or []]
    assert titles == (["polar bear: beetle brew"] * 2 if normal is not None else []) + \
        (["polar bear's beesmas feast"] * 2 if beesmas is not None else [])
    if normal is not None:
        assert macro._last_quest_title["polar bear"] == "polar bear: beetle brew"


def test_a_finished_beesmas_quest_the_giver_would_not_take_does_not_bring_us_back():
    macro, _ = twoCards(["kill_2_ant"], [])
    assert macro.findQuest("polar bear", questScreens=[object()]) == []
    macro.beesmasHandInFails["polar bear"] = (1, quests.time.time())
    assert macro.findQuest("polar bear", questScreens=[object()]) == ["kill_2_ant"]


@pytest.mark.parametrize("beesmas", [False, True])
def test_reading_one_quest_again_keeps_the_other(beesmas):
    macro, cards = twoCards(["kill_2_ant"], ["gather_pumpkin"])
    macro.findQuest("polar bear", questScreens=[object()])
    before = [row["id"] for row in macro.questObservations["polar bear"]]
    other = next(row["id"] for row in macro.questObservations["polar bear"]
                 if (row["title"] in BEESMAS_QUESTS) != beesmas)
    macro.questItemUses[other] = 2
    cards[beesmas] = []
    assert macro.findQuest("polar bear", questScreens=[object()], beesmas=beesmas) == []
    assert [row["id"] for row in macro.questObservations["polar bear"]] == before
    assert macro.questItemUses == {other: 2}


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
    macro.setdat, macro.questCards, presses, left = {}, {}, [], list(reads)
    macro.findQuest = lambda giver, **kwargs: macro.questCards.__setitem__(giver, left.pop(0))
    macro.keyboard = SimpleNamespace(press=presses.append)
    macro.clickdialog = lambda: True
    macro.giveHandIn = lambda giver: True
    assert macro.talkUntilBothQuestsSettled("polar bear")
    assert presses == ["e"] * talks


def test_beesmas_quests_are_left_alone_out_of_season(monkeypatch):
    macro, _ = twoCards(["kill_2_ant"], ["gather_pumpkin"])
    monkeypatch.setattr(quests.game_data, "BEESMAS_ON", False)
    assert macro.findQuest("polar bear", questScreens=[object()]) == ["kill_2_ant"]
    macro.setdat = {"beesmas_override": True}
    assert macro.findQuest("polar bear", questScreens=[object()]) == ["kill_2_ant", "gather_pumpkin"]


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


@pytest.mark.parametrize("giver, cut", [("polar bear", "polar bear's beesmas"), ("riley bee", "riley bee's honeyday")])
def test_the_titles_once_read_as_prickly_pears_and_medley_are_rejected(monkeypatch, giver, cut):
    screens = [logScreen(cut)]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, giver, screens) is None


@pytest.mark.parametrize("title", ["polar bear's beesmas feast", "spirit bear's galentine's shrine"])
def test_out_of_season_a_newer_beesmas_title_matches_no_quest(monkeypatch, title):
    monkeypatch.setattr(quests.game_data, "BEESMAS_ON", False)
    giver = title.split("'s ")[0]
    screens = [logScreen(title)]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, giver, screens) is None
    assert quests.matchQuestTitle(giver, title, quests.LINE_BEESMAS_QUESTS) not in BEESMAS_QUESTS


def test_a_finished_beesmas_quest_is_tried_a_few_times_with_a_wait_between(monkeypatch):
    clock = [100000.0]
    monkeypatch.setattr(quests, "time", SimpleNamespace(time=lambda: clock[0]))
    macro, _ = twoCards(None, [])
    visits = 0
    for _ in range(12):
        if macro.findQuest("polar bear", questScreens=[object()]) == []:
            visits += 1
            macro.noteBeesmasHandIn("polar bear")
            assert macro.findQuest("polar bear", questScreens=[object()]) is None
            assert macro.beesmasHandInWaiting("polar bear")
        clock[0] += quests.BEESMAS_HAND_IN_WAIT / 2
    assert visits == quests.BEESMAS_HAND_IN_TRIES


@pytest.mark.parametrize("normal, beesmas, left", [
    (["kill_2_ant"], [], ["kill_2_ant"]),
    ([], ["gather_pumpkin"], ["gather_pumpkin"]),
])
def test_a_declined_hand_in_leaves_only_the_quest_that_asked(normal, beesmas, left):
    macro, _ = twoCards(normal, beesmas)
    macro.forgetQuestCards("polar bear")
    macro.findQuest = lambda giver, **kwargs: quests.QuestMixin.findQuest(macro, giver, questScreens=[object()])
    assert macro.setAsideDeclinedQuest("polar bear")
    assert macro.pendingQuestRows("polar bear") == left
    macro.findQuest("polar bear")
    assert {row["title"] in BEESMAS_QUESTS for row in macro.questObservations["polar bear"]} == {normal == []}
    # The same quest asks again on every talk, which no longer ends the visit
    macro.giveHandIn, macro.declineHandIn = lambda giver: False, lambda giver: True
    assert not macro.handInDeclined("polar bear")


@pytest.mark.parametrize("status, tried_again", [("unknown", False), ("incomplete", True)])
def test_only_a_row_read_as_unfinished_clears_the_hand_in_tries(status, tried_again):
    macro, _ = twoCards(None, [])

    def readQuestCard(giver, beesmas=False, **kwargs):
        if not beesmas:
            return None
        title = "polar bear's beesmas feast"
        macro._last_quest_title = {giver: title}
        return macro.recordQuestObjectives(giver, title, ["gather_pumpkin", "kill_2_ant"], [status, "complete"])

    macro.readQuestCard = readQuestCard
    tries = (quests.BEESMAS_HAND_IN_TRIES, quests.time.time())
    macro.prepareQuestCards()
    macro.beesmasHandInFails["polar bear"] = tries
    macro.findQuest("polar bear", questScreens=[object()])
    macro.noteBeesmasHandIn("polar bear")
    assert macro.beesmasHandInFails.get("polar bear") == (None if tried_again else tries)


def test_out_of_season_a_misread_giver_does_not_turn_a_beesmas_title_into_a_normal_one(monkeypatch):
    monkeypatch.setattr(quests.game_data, "BEESMAS_ON", False)
    screens = [logScreen("Mother Beor's Gingerbread House")]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, "mother bear", screens) is None


def test_known_cards_are_read_without_another_walk_down_the_list():
    macro, _ = twoCards(["kill_2_ant"], ["gather_pumpkin"])
    walks = []
    macro.closeQuestMenu = lambda: None
    macro.captureQuestScreenshots = lambda **kwargs: walks.append(1) or [object()]
    macro.questMenuOpen = False
    for _ in range(4):
        assert macro.findQuest("polar bear") == ["kill_2_ant", "gather_pumpkin"]
    assert len(walks) == 1


@pytest.mark.parametrize("pressed", ["pause", "stop"])
def test_no_extra_talk_is_started_once_paused_and_stopped(monkeypatch, pressed):
    macro = quests.QuestMixin()
    macro.setdat, presses = {}, []
    macro.findQuest = lambda giver, **kwargs: macro.questCards.__setitem__(giver, ([], None))
    macro.keyboard = SimpleNamespace(press=presses.append)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests, "wait_while_paused", lambda: True)  # paused, then stopped
    assert macro.talkUntilBothQuestsSettled("polar bear")
    assert presses == []


def test_a_read_that_misses_rows_leaves_no_card_to_go_by():
    macro, _ = twoCards(None, [])
    assert macro.findQuest("polar bear", questScreens=[object()]) == []

    def missedRows(giver, beesmas=False, **kwargs):
        macro.questCardSeen = bool(beesmas)  # the Beesmas title shows, but not all its rows
        return None

    macro.readQuestCard = missedRows
    assert macro.findQuest("polar bear", questScreens=[object()]) is None
    assert "polar bear" not in macro.questCards


def test_one_missed_normal_title_after_a_visit_is_looked_for_again(monkeypatch):
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    saved, reads = [], []
    monkeypatch.setattr(quests.settingsManager, "saveSettingFile", lambda *args: None)
    macro = quests.QuestMixin()
    macro.setdat = {}
    macro.goToQuestGiver = lambda *args: True
    macro.handInDeclined = lambda giver: False
    macro.clickdialog = lambda: True
    macro.talkUntilBothQuestsSettled = lambda giver: True
    macro.keyboard = SimpleNamespace(press=lambda key: None)
    macro.reset = lambda **kwargs: None
    macro.getTiming = lambda name: 0
    macro.saveTiming = saved.append

    def findQuest(giver, **kwargs):
        # The first scan misses the normal title; a read of the known cards only never sees it
        macro.prepareQuestCards()
        missed = not reads or giver in macro.questCardsKnown
        reads.append(giver)
        macro.questCards[giver] = (None if missed else ["gather_pumpkin"], ["kill_2_ant"])
        macro.questCardsKnown[giver] = (not missed, True)
        return ["kill_2_ant"]

    macro.findQuest = findQuest
    macro.getNewQuest("black bear", False)
    assert "black_bear_normal_quest_cd" not in saved


@pytest.mark.parametrize("title", ["Honey Wreath?", "Honey Bee's Honey Wreath?", "HoneyWreath?", "Honey Wreatn",
                                   "Honey Beo's Honey Wreath"])
def test_the_honey_wreath_is_read_with_or_without_the_bees_name(monkeypatch, title):
    screens = [logScreen(title)]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, "honey bee", screens, beesmas=True) == "honey bee's honey wreath"
    assert titleRead(macro, "honey bee", screens, beesmas=False) is None


@pytest.mark.parametrize("title", ["Black Bear's Honey Wreath", "Black Bear's Honey Wreatn", "Black Bears Honey Wreath",
                                   "Black Bear's Honey", "Bear's Honey Wreath", "'s Honey Wreath", "s Honey Wreath",
                                   "Honey Hunt", "Honey Bee: Honey Hunt", "Honey Bee Bear sticker"])
def test_other_titles_are_not_the_honey_wreath(monkeypatch, title):
    screens = [logScreen(title)]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, "honey bee", screens, beesmas=True) is None


@pytest.mark.parametrize("title", ["Honey Wrea", "Honey Wreath?", "Honey Bee Bear sticker"])
def test_the_honey_wreath_card_is_not_read_as_honey_hunt(monkeypatch, title):
    screens = [logScreen(title)]
    macro = questReader(monkeypatch, screens)
    assert titleRead(macro, "honey bee", screens, beesmas=False) is None


@pytest.mark.parametrize("title", ["Honey Wreath?", "Honey Bee's Honey Wreath?", "Honey Bee's Honey"])
def test_honey_bees_wreath_is_not_black_bears(monkeypatch, title):
    screens = [logScreen(title)]
    macro = questReader(monkeypatch, screens)
    for beesmas in (False, True):
        assert titleRead(macro, "black bear", screens, beesmas=beesmas) is None
