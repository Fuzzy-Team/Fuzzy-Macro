import numpy as np
import pytest

from modules.macro import quests
from modules.macro.game_data import quest_data
from modules.quest_planning import objective_matches_text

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
