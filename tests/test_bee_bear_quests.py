"""Bee Bear has ten Beesmas quests, one at a time, and no normal quest."""
import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.macro import game_data, quests
from modules.misc import settingsManager
from modules.macro.game_data import quest_data
from modules.quest_planning import (BEESMAS_QUESTS, blocked_beesmas_row, empty_hand_in_switch_off, loot_tasks,
                                    make_quest_objectives, objective_matches_text)
from test_beesmas_quests import BOTH_CARDS, logScreen, questReader, titleRead
from test_discordBot import discord_app, profile  # noqa: F401

GIVER = "bee bear"
LINE = quest_data[GIVER]
CARDS = {
    "beesmas begins": ["make 1,000 honey. 0/1,000", "collect 250 white pollen. 0/250", "collect 250 red pollen. 0/250",
                       "collect 5 snowflakes. 0/5"],
    "the basics of beesmas": ["collect 5,000 pollen. 0/5,000", "collect 25 tokens in the clover field. 0/25",
                              "collect 25 tokens from the mushroom field. 0/25", "use 1 royal jelly. 0/1",
                              "feed 1 treat to your bees. complete!"],
    "our first delivery": ["collect 25,000 red pollen. 0/25,000", "catch 50 bloom petals. 0/50",
                           "collect 50 snowflake tokens. 0/50", "defeat 5 ladybugs. 0/5", "deliver a present. 0/1"],
    "beesmas is a business": ["make 200,000 honey. 0/200,000", "collect 50,000 pollen from the spider field. 0/50,000",
                              "collect 250 honey tokens. 0/250", "collect 25 black bloom petals. 0/25",
                              "collect 25 snowflakes. 0/25", "collect a gingerbread bear. 0/1", "defeat 2 spiders. 0/2",
                              "purchase 1 offer from bee bear's catalog. 0/1",
                              "help a character decorate for beesmas. complete!"],
    "sticky season": ["collect 100,000 goo. 0/100,000", "collect 50 gumdrops. 0/50",
                      "feed 25 strawberries to your bees. 0/25", "collect 10 sparkles tokens. 0/10",
                      "collect 5 stickers (without trading). 0/5", "stick 3 stickers to the sticker stack. 0/3",
                      "stick 1 sticker to your hive. 0/1"],
    "snow swappers": ["collect 200,000 pollen from the clover field. 0/200,000",
                      "collect 100,000 pollen from the pineapple patch. 0/100,000", "collect 100 snowflakes. 0/100",
                      "apply 20 stacks of field boosts. 0/20", "collect 1 slot swapper. 0/1", "use 1 slot swapper. 0/1",
                      "discover 1 hive combo. 0/1", "admire black bear's honey wreath. 0/1"],
    "up on the bamboo top": ["collect 500,000 pollen from white flowers. 0/500,000",
                             "collect 500,000 pollen from the bamboo field. 0/500,000", "defeat 25 rhino beetles. 0/25",
                             "grow 20 bamboo shoots. 0/20", "collect 10 field dice. 0/10", "collect 5 neonberries. 0/5",
                             "collect 25 snowflakes. 0/25", "deliver 2 presents. 0/2"],
    "beesmas is beaming": ["collect 1,500,000 pollen from the sunflower field. 0/1,500,000",
                           "level up the sunflower beams 10 times. 0/10", "collect 100 sunflower seeds. 0/100",
                           "collect 10 tokens from sticker sprouts. 0/10", "collect 10 oil. 0/10",
                           "collect 10 gingerbread bears. 0/10",
                           "check mother bear's gingerbread house 2 times. 0/2",
                           "buy 2 items from bee bear's catalog. 0/2"],
    "catching the festive feeling": ["collect 3,000,000 red pollen. 0/3,000,000", "catch 50 lobs. 0/50",
                                     "pop 1 level 6+ bloom. 0/1", "catch 50 violet bloom petals. 0/50",
                                     "collect 25 stingers. 0/25", "level up the rosebud to level 6. 0/6",
                                     "defeat 50 brambles. 0/50", "defeat 10 scorpions. 0/10",
                                     "collect 8 tokens from brown bear's stockings. 0/8"],
    "hero of the honeydays": ["collect 7,500,000 white pollen. 0/7,500,000",
                              "collect 1,000,000 pollen from the pine tree forest. 0/1,000,000",
                              "deal 10,000 damage with brave bees. 0/10,000",
                              "collect 2 hours of invigorating nectar. (0%)", "complete 25 anomalies. 0/25",
                              "collect 250 bitterberries. 0/250",
                              "deal 10,000 damage with the firebrand in the retro swarm challenge. 0/10,000",
                              "complete round 8 in the retro swarm challenge. 0/1",
                              "rank up your bamboo anomaly to rank 4. 0/4", "defeat 3 werewolves. 0/3",
                              "summon and defeat a level 7+ snowbear. 0/1", "deliver 5 presents. 0/5"],
}


@pytest.mark.parametrize("title", CARDS)
def test_every_row_matches_its_own_objective_and_no_other(title):
    assert list(CARDS) == list(LINE)
    assert title in BEESMAS_QUESTS and len(CARDS[title]) == len(LINE[title])
    for index, text in enumerate(CARDS[title]):
        assert [row for row, action in enumerate(LINE[title]) if objective_matches_text(action, text)] == [index], text


@pytest.mark.parametrize("title", CARDS)
def test_rows_for_one_thing_are_read_when_the_card_writes_a(title):
    for index, text in enumerate(CARDS[title]):
        text = re.sub(r"(?<=[a-z]) 1 (?=[a-z])", " a ", text)
        assert [row for row, action in enumerate(LINE[title]) if objective_matches_text(action, text)] == [index], text


@pytest.mark.parametrize("shown", ["{}", "bee bear: {}", "beebear: {}", "bee bear {}"])
def test_each_title_is_read_with_or_without_his_name(monkeypatch, questState, shown):
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: True)
    for title in LINE:
        for text in (shown.format(title), shown.format(title)[:-1]):
            screens = [logScreen(text, "polar bear: beetle brew")]
            assert titleRead(questReader(monkeypatch, screens), GIVER, screens) == title


def test_his_card_is_not_read_as_another_givers(monkeypatch, questState):
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: True)
    for giver in {giver for giver, _, _ in BOTH_CARDS}:
        for title in LINE:
            for texts in ((title,), ("bee bear: " + title,), *((row,) for row in CARDS[title]),
                          *((row.rsplit(" ", 1)[0],) for row in CARDS[title])):
                screens = [logScreen(*texts)]
                for beesmas in (False, True):
                    assert titleRead(questReader(monkeypatch, screens), giver, screens, beesmas=beesmas) is None, (giver, texts)


def macroReading(monkeypatch, reads, **setdat):
    """A macro whose reads of Bee Bear's card give these pending rows in turn; None is no card."""
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: True)
    macro = quests.QuestMixin()
    macro.setdat = setdat
    macro._last_quest_title = {}
    macro.questItemUses, macro.read, macro.presses, left = {}, [], [], list(reads)

    def readQuestCard(giver, screens, keepOpen, log, cache, beesmas):
        macro.read.append(beesmas)
        rows = left.pop(0) if len(left) > 1 else left[0]
        if rows is None:
            return None
        return macro.recordQuestObjectives(giver, "sticky season", ["pollengoo_any"], [rows])
    macro.readQuestCard = readQuestCard
    macro.goToQuestGiver = lambda giver, reason: True
    macro.giveHandIn = macro.declineHandIn = lambda giver: False
    macro.clickdialog, macro.reset = lambda: True, lambda **kwargs: None
    macro.keyboard = SimpleNamespace(press=macro.presses.append)
    return macro


def test_only_his_beesmas_card_is_looked_for(monkeypatch, questState):
    macro = macroReading(monkeypatch, ["incomplete"])
    assert macro.findQuest(GIVER) == ["pollengoo_any"]
    assert macro.read == [True] and macro._last_quest_title == {GIVER: "sticky season"}


@pytest.mark.parametrize("onlyBeesmas", [False, True])
def test_a_hand_in_talks_on_for_the_next_quest(monkeypatch, questState, onlyBeesmas):
    macro = macroReading(monkeypatch, [None, "incomplete"], quest_only_beesmas=onlyBeesmas)
    assert macro.getNewQuest(GIVER, True) == ["pollengoo_any"]
    assert macro.presses == ["e"] * 3  # two after the hand-in, one more because no quest showed yet


@pytest.mark.parametrize("off", ["the event", "the setting"])
def test_he_is_left_alone_without_beesmas_quests(monkeypatch, questState, off):
    macro = macroReading(monkeypatch, ["incomplete"], quest_beesmas=off != "the setting")
    if off == "the event":
        monkeypatch.setattr(quests.QuestMixin, "beesmasOn", lambda self: False)
    assert macro.findQuest(GIVER) is None and macro.read == []


def test_the_end_of_his_line_never_saves_him_off():
    titles = list(LINE)
    assert empty_hand_in_switch_off(titles[-1], titles[-1], True, 1) == "skip"
    assert empty_hand_in_switch_off(titles[2], titles[-1], True, 1) is None  # one missed read mid-line
    assert empty_hand_in_switch_off(titles[2], titles[-1], True, 3) == "skip"


def test_the_gingerbread_house_row_uses_the_players_own_task():
    row = make_quest_objectives(GIVER, "beesmas is beaming", ["collect_gingerbread-house"], ["incomplete"])[0]
    assert blocked_beesmas_row(row, {"gingerbread": False}, {})
    assert not blocked_beesmas_row(row, {"gingerbread": True}, {})


def test_invigorating_nectar_comes_from_planters_that_keep_it():
    row = make_quest_objectives(GIVER, "hero of the honeydays", ["nectar_invigorating"], ["incomplete"])[0]
    assert loot_tasks(row, {"planters_mode": 2, "auto_priority_0_nectar": "invigorating"}) == ["planters"]
    assert loot_tasks(row, {"planters_mode": 2, "auto_priority_0_nectar": "satisfying"}) == []


@pytest.mark.parametrize("prompt, reached", [("open beequip storage", False), ("talk to bee bear", True)])
def test_the_beequip_storage_beside_him_is_not_him(monkeypatch, prompt, reached):
    from modules.macro.screen import ScreenMixin
    macro = quests.QuestMixin()
    macro.isBesideE = lambda *args, **kwargs: ScreenMixin.isBesideE(macro, *args, **kwargs)
    macro.getTextBesideE = lambda: prompt
    macro.setdat, macro.logger = {}, SimpleNamespace(webhook=lambda *args, **kwargs: None)
    macro.reset, macro.runPath = lambda **kwargs: True, lambda path: None
    macro.keyboard = SimpleNamespace(press=lambda key: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "time", SimpleNamespace(sleep=lambda seconds: None))
    assert macro.goToQuestGiver(GIVER, "test") is reached


@pytest.mark.parametrize("on, override, shown", [(True, False, True), (False, True, True), (False, False, False)])
def test_discord_only_lists_him_during_beesmas(discord_app, monkeypatch, on, override, shown):  # noqa: F811
    from modules.discord_bot import discordBot

    monkeypatch.setattr(game_data, "BEESMAS_ON", on)
    settingsManager.saveDictProfileSettings({"bee_bear_quest": True, "spirit_bear_quest": True})
    settingsManager.saveGeneralSetting("beesmas_override", override)
    discordBot.clear_settings_cache()

    def embed(command):
        return discord_app.command(command).send_message.await_args.kwargs["embed"]

    assert ("🐝 **Bee Bear**" in [field.name for field in embed("quests").fields]) is shown
    tasks = embed("tasklist").description
    assert "Quest: Spirit Bear" in tasks and ("Quest: Bee Bear" in tasks) is shown

    def suggested(command, option, text):
        suggest = discord_app.tree.get_command(command)._params[option].autocomplete
        return [choice.value for choice in asyncio.run(suggest(None, text))]

    assert suggested("disabletask", "task", "bear") == ["quest_spirit_bear"] + ["quest_bee_bear"] * shown
    assert suggested("quest", "quest", "bee_bear") == ["bee_bear"] * shown
    assert suggested("setting", "setting", "bee bear") == ["bee_bear_quest_gather_interrupt", "bee_bear_quest"] * shown


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_beesmas_tasks_leaves_him_when_he_is_hidden():
    source = (Path(__file__).parents[1] / "src/webapp/scripts/tabs/quests.js").read_text(encoding="utf-8")
    start = source.index("function openBeesmasQuest()")
    code = source[start:source.index("\n}", start) + 2] + """
let off = false;
const document = { body: { classList: { contains: () => off } } };
const beesmasQuests = [{ giver: "Onett", title: "a" }, { giver: "Bee Bear", title: "b" }, { giver: "Bee Bear", title: "c" }];
const openBeesmasGiver = "Bee Bear", openBeesmasTitle = "c";
const before = openBeesmasQuest().title;
off = true;
console.log(before, openBeesmasQuest().giver);"""
    result = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True)
    assert result.stdout.split() == ["c", "Onett"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_app_only_lists_him_during_beesmas():
    source = (Path(__file__).parents[1] / "src/webapp/scripts/script.js").read_text(encoding="utf-8")
    start = source.index("let beesmasOn;")
    code = source[start:source.index("\n}", start) + 2] + """
const forced = { beesmas_override: true }, hidden = [];
for (beesmasOn of [undefined, true, false])
  hidden.push(taskOutOfSeason("quest_bee_bear", {}), taskOutOfSeason("quest_bee_bear", forced), taskOutOfSeason("quest_onett", {}));
console.log(JSON.stringify(hidden));"""
    result = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [False] * 6 + [True, False, False]
