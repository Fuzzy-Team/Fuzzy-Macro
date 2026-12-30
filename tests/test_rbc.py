from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from modules import rbc_rules as rules
from modules.macro import rbc
from modules.macro.game_data import fieldFaceNorthKeys
from modules.rbc_rules import Line, Objective, Quest, Screen, Upgrade

QUESTS = [
    Line("Robo Bear Challenge: Round 1", 267, 40), Line("Choose a Quest!", 260, 93),
    Line("Quest A", 146, 135), Line("Quest B", 387, 136),
    Line("• Collect 20,000 Red", 122, 179), Line("Pollen.", 68, 197),
    Line("• Collect 20,000 Blue", 123, 234), Line("Pollen.", 67, 253),
    Line("• M1ke 60,000 Honey.", 370, 189), Line("• Collect 30,000 Red", 363, 235), Line("Pollen.", 310, 254),
    Line("Cogs: 10", -58, 486), Line("Reward: 10 Cogs", 149, 416), Line("Reward: 13 Cogs", 390, 416),
    Line("Reroll (1 Rem1ining)", 146, 481),
]
BEES = [
    Line("Active Bees (3)", -102, 74), Line("Robo Bear Challenge: Round 2", 267, 40), Line("Choose a Bee!", 263, 90),
    Line("* Vector Bee (Lvl 22)", 261, 136), Line("Beequip: None, Mutation: +4", 253, 158), Line("Movespeed", 186, 179),
    Line("* Demo Bee (Lvl 21)", 245, 220), Line("Beequip: Demon Talisman, Mutation: None", 269, 248),
    Line("Cogs: 21", -58, 486), Line("Reroll (Cost: 4 Cogs)", 146, 481),
]
UPGRADES = [
    Line("Robo Bear Challenge: Round 3", 266, 41), Line("Purchase Upgrades with Cogs!", 265, 92),
    Line("[Overfit: Blue] LVL 1 (Max 10) Cost: 8 Cogs", 244, 125), Line("x1.25 Blue Pollen, x0.95 Player Movespeed", 261, 164),
    Line("[Credit] LVL 1 (Max 3)", 128, 209), Line("Cost: 7 Cogs", 387, 209), Line("+2 Cogs Per Round", 261, 248),
    Line("Cogs: 34", -60, 485), Line("Reroll (Cost: 5 Cogs)", 146, 481), Line("START ROUND", 372, 479),
]


def test_reads_the_quest_choice():
    screen = rules.parse_screen(QUESTS)
    assert (screen.state, screen.round, screen.cogs, screen.rerolls_left) == ("quests", 1, 10, 1)
    assert [(o.kind, o.target, o.amount) for o in screen.quests[0].objectives] == [
        ("pollen", "red", 20000), ("pollen", "blue", 20000)]
    # A misread verb still counts as an objective, so the quest doesn't look easier than it is
    assert [(o.kind, o.target) for o in screen.quests[1].objectives] == [("honey", "any"), ("pollen", "red")]
    assert [quest.reward for quest in screen.quests] == [10, 13]


def test_reads_the_bee_choice():
    screen = rules.parse_screen(BEES)
    assert (screen.state, screen.round, screen.reroll_cost) == ("bees", 2, 4)
    assert [bee[0] for bee in screen.bees] == ["vector", "demo"]


def test_reads_the_upgrades_with_the_cost_on_the_same_line_or_its_own():
    screen = rules.parse_screen(UPGRADES)
    assert screen.state == "upgrades" and screen.cogs == 34
    assert [(u.name, u.cost) for u in screen.upgrades] == [("overfit: blue", 8), ("credit", 7)]


def test_reads_upgrades_split_into_words():
    row = [("[Overfit:", 76, 123), ("Red]", 160, 124), ("LVL", 206, 126), ("(Max 10)", 274, 127), ("Cost:", 359, 123)]
    window = [Line("START ROUND", 374, 481), Line("[Nullify]", 78, 209), Line("Cost:", 347, 209), Line("10 Cogs", 426, 209)]
    screen = rules.parse_screen(window + [Line(*word) for word in row] + [Line("Cogs", 441, 125)])
    assert [(u.name, u.cost) for u in screen.upgrades] == [("overfit: red", None), ("nullify", 10)]
    # A price that can't be read is never bought
    assert rules.choose_upgrade(screen.upgrades, ("overfit: red",), 99) == (None, None)


@pytest.mark.parametrize("text, kind, target", [
    ("Collect 20,000 Dlue Pollen.", "pollen", "blue"),
    ("Collect 1,600,000 White Pollen.", "pollen", "white"),
    ("Collect 50,000 Pollen from the Blue Flower Field.", "pollen", "blue flower"),
    ("Collect 50,000 Pollen from the Pine Tree Forest.", "pollen", "pine tree"),
    ("Collect 225,000 Pollen.", "pollen", "any"),
    ("Convert 90,000 Pollen at Hive.", "convert", "any"),
    ("Defeat 25 Mechsquitos.", "defeat", "mechsquito"),
    ("Defeat 1 Coqmower.", "defeat", "cogmower"),
])
def test_reads_objectives(text, kind, target):
    objective = rules.parse_objective(text)
    assert (objective.kind, objective.target) == (kind, target)


def quest(*texts, reward=0):
    return Quest([rules.parse_objective(text) for text in texts], reward)


def test_picks_the_quest_that_suits_the_hive():
    red, blue = quest("Collect 100 Red Pollen."), quest("Collect 100 Blue Pollen.")
    assert rules.choose_quest([red, blue], "blue", 1) == ("pick", 1)
    assert rules.choose_quest([red, blue], "red", 1) == ("pick", 0)


def test_the_free_reroll_is_only_for_two_convert_quests():
    convert = quest("Convert 100 Pollen at Hive.")
    assert rules.choose_quest([convert, convert], "red", 1) == ("reroll", None)
    assert rules.choose_quest([convert, convert], "red", 0)[0] == "pick"
    assert rules.choose_quest([convert, quest("Collect 100 Blue Pollen.")], "red", 1) == ("pick", 1)


def test_the_reward_decides_between_equal_quests():
    assert rules.choose_quest([quest("Collect 1 Pollen.", reward=10), quest("Collect 1 Pollen.", reward=13)], "red", 0) == ("pick", 1)


def test_buys_what_it_can_afford_and_locks_one_upgrade():
    offers = [Upgrade("credit", 30, 0, 125), Upgrade("optimize", 40, 0, 209), Upgrade("virus", 5, 0, 294)]
    priority = ("optimize", "credit")
    assert rules.choose_upgrade(offers, priority, 35) == ("buy", offers[0])
    assert rules.choose_upgrade(offers, priority, 35, keep_cogs=10) == ("lock", offers[1])
    # A second lock would unlock it again or freeze another card
    assert rules.choose_upgrade(offers, priority, 10, locked={"optimize"}) == (None, None)
    assert rules.choose_upgrade(offers, priority, 10, can_lock=False) == (None, None)


def test_priority_settings_accept_loose_names():
    assert rules.parse_priority("Buoyant, crimsn , nonsense", rules.BEES, ("bear",)) == ("buoyant", "crimson")
    assert rules.parse_priority("", rules.BEES, ("bear",)) == ("bear",)
    for color in ("red", "blue", "white"):
        assert set(rules.DEFAULT_BEES[color]) <= set(rules.BEES)
        assert set(rules.default_upgrades(color)) <= set(rules.UPGRADES)


def test_field_objectives_go_first_and_finished_ones_are_skipped():
    fields = {"red": "rose", "blue": "bamboo", "white": "spider"}
    objectives = [Objective("pollen", "blue"), Objective("pollen", "cactus")]
    assert rules.next_objective(objectives, fields, "red")[1] == "cactus"
    objectives[1].complete = True
    assert rules.next_objective(objectives, fields, "red")[1] == "bamboo"
    objectives[0].complete = True
    assert rules.next_objective(objectives, fields, "red") is None


def test_reads_the_round_panel():
    lines = [Line("ROUND: 2", 34, 14), Line("TIME: 4: 57", 149, 14), Line("Collect 120.000 Pollen.", 112, 41),
             Line("COGS: 21", 34, 131), Line("QUIT", 167, 139)]
    status, objectives = rules.parse_round(lines)
    assert status == "active" and [(o.kind, o.amount) for o in objectives] == [("pollen", 120000)]
    assert rules.seconds_left(lines) == 297 and rules.panel_cogs(lines) == 21
    assert rules.parse_round([Line("Collect 120,000 Pollen. Complete!", 0, 0)])[0] == "complete"
    assert rules.parse_round([Line("Return to Robo Bear", 0, 0)])[0] == "complete"
    assert rules.parse_round([Line("Challenge Failed", 0, 0)])[0] == "failed"


def test_dialogue_without_a_start_option_means_no_pass():
    assert rules.dialogue_step([Line("Start Challenge", 1, 1), Line("Explain", 1, 2), Line("Cancel", 1, 3)])[0] == "start"
    assert rules.dialogue_step([Line("Explain", 1, 2), Line("Cancel", 1, 3)])[0] == "no pass"
    assert rules.dialogue_step([Line("Click to continue", 1, 1)])[0] == "continue"
    assert rules.dialogue_step([Line("Talk to Robo Bear", 1, 1)]) == (None, None)


def test_only_the_ticket_prompt_is_paid():
    assert rules.is_paid_pass_prompt("spend 50 tickets to use the robo pass dispenser")
    assert not rules.is_paid_pass_prompt("use free robo pass dispenser")
    assert not rules.is_paid_pass_prompt("spend 10 tickets to use the ant pass dispenser")


class Game(rbc.RoboBearMixin):
    """A challenge that answers clicks the way the game should, without a screen."""

    def __init__(self, monkeypatch, failsAt=None, ignoredClicks=0, **settings):
        self.setdat = {"rbc_hive_color": "red", "rbc_target_round": 2, "rbc_upgrade_priority": "credit", "stinger_hunt": True,
                       "rbc_lock_upgrades": False, **settings}
        self.clock = 0.0
        clock = SimpleNamespace(time=lambda: self.clock, sleep=self.sleep)
        monkeypatch.setattr(rbc, "time", clock)
        monkeypatch.setattr(rbc, "is_stopped", lambda: False)
        self.round, self.cogs, self.stage, self.beesLeft = 1, 10, "outside", 3
        self.passes, self.failsAt, self.ignoredClicks = 1, failsAt, ignoredClicks
        self.credit = True
        self.gathered, self.seenSettings, self.drives = [], [], []
        self.location = "spawn"
        self.logger, self.tadAltSync, self.collectCooldowns = MagicMock(), MagicMock(), {}
        self.timings = {}

    def sleep(self, seconds):
        self.clock += seconds

    def checkPauseAndWait(self):
        return False

    def set_task_status(self, *args, **kwargs):
        pass

    clear_task_status = clickdialog = _closeRewards = set_task_status

    def getTiming(self, name):
        return self.timings.get(name, 0)

    def saveTiming(self, name):
        self.timings[name] = self.clock + 1

    def hasRespawned(self, name, cooldown):
        return name in self.timings and self.clock - self.timings[name] >= cooldown

    def goToQuestGiver(self, giver, reason):
        self.location = "quest"
        if self.stage == "outside" and self.passes:
            self.passes -= 1
            self.stage = "quests"
        elif self.stage == "finished":
            self.round += 1
            self.stage, self.beesLeft, self.credit = "quests", 2, True
        return True

    def reset(self, convert=True):
        self.location = "spawn"
        return True

    def _rbcMiddle(self):
        return [Line("Explain", 5, 1), Line("Cancel", 5, 2)] if self.stage == "outside" else []

    def readChallengeWindow(self):
        base = dict(round=self.round, cogs=self.cogs)
        if self.stage == "quests":
            return Screen("quests", quests=[quest("Collect 5 Blue Pollen."), quest("Collect 5 Red Pollen.")], rerolls_left=1, **base)
        if self.stage == "bees":
            return Screen("bees", bees=[(rules.BEES[self.beesLeft], 1, 1), ("crimson", 2, 2)], reroll_cost=4, **base)
        if self.stage == "upgrades":
            return Screen("upgrades", upgrades=[Upgrade("credit", 7, 0, 125)] if self.credit else [], **base)
        return None

    def readRoundPanel(self):
        if self.stage not in ("round", "finished"):
            return None
        done = self.stage == "finished"
        return SimpleNamespace(status="complete" if done else "active", objectives=[Objective("pollen", "red", 5, done)],
                               seconds=100, cogs=self.cogs, blank=False, round=self.round, quit=Line("QUIT", 9, 9), origin=(0, 0, 1))

    def _rbcClick(self, x, y, origin=None):
        if self.ignoredClicks:
            self.ignoredClicks -= 1
        elif origin:
            self.stage = "outside"
        elif self.stage == "quests":
            self.quest, self.stage = (x, y), "bees"
        elif self.stage == "bees":
            self.beesLeft -= 1
            if not self.beesLeft:
                self.stage = "upgrades"
        elif self.stage == "upgrades" and (x, y) == rules.START_BUTTON:
            self.stage = "round"
        elif self.stage == "upgrades":
            self.cogs, self.credit = self.cogs - 7, False

    def _rbcConfirm(self, about):
        return True

    def _rbcSnapshot(self):
        return "snapshot.png"

    def gather(self, field, overrides, stopWhen=None):
        self.gathered.append(field)
        self.seenSettings.append(self.setdat["stinger_hunt"])
        assert overrides["return"] == "reset" and not stopWhen()
        self.sleep(10)
        self.stage = "outside" if self.round == self.failsAt else "finished"
        self.cogs += 10
        assert stopWhen() or self.failsAt

    def useItemInInventory(self, name):
        self.drives.append((self.round, name))
        return True


def summary(game):
    return game.logger.webhook.call_args_list[-1].args[1]


def test_plays_to_the_target_round_then_quits(monkeypatch):
    game = Game(monkeypatch)
    game.roboBearChallenge()
    assert game.gathered == ["rose", "rose"]
    assert game.quest == rules.QUEST_CARD_CENTERS[1]
    assert game.stage == "outside" and game.round == 3  # the round after the target was only started to quit it
    text = summary(game)
    assert "Reached round 2" in text and "Rounds: 2/2" in text
    assert text.count("Credit") == 2 and text.count("Crimson") == 7
    # Nothing else could interrupt the challenge, and the user's settings are back afterwards
    assert game.seenSettings == [False, False] and game.setdat["stinger_hunt"] is True


def test_clicks_that_do_nothing_are_tried_again(monkeypatch):
    game = Game(monkeypatch, ignoredClicks=2)
    game.roboBearChallenge()
    assert "Rounds: 2/2" in summary(game)


def test_a_window_that_never_reacts_ends_the_run(monkeypatch):
    game = Game(monkeypatch, ignoredClicks=10**9)
    game.roboBearChallenge()
    assert "could not be set up" in summary(game) and game.gathered == []


def test_a_lost_challenge_is_reported(monkeypatch):
    game = Game(monkeypatch, failsAt=2)
    game.roboBearChallenge()
    assert "Challenge ended" in summary(game) and "Rounds: 1/2" in summary(game)


def test_a_reset_picks_the_same_challenge_up_again(monkeypatch):
    game = Game(monkeypatch)
    game.stage, game.round, game.passes = "round", 2, 0
    game.roboBearChallenge()
    assert game.gathered == ["rose"] and "Rounds: 2/2" in summary(game)


def test_no_pass_waits_until_the_free_dispenser_gives_one(monkeypatch):
    game = Game(monkeypatch)
    game.passes, game.timings["robo_pass_dispenser"] = 0, 0.5
    game.roboBearChallenge()
    assert "No Robo Pass left" in summary(game) and not game.roboBearChallengeDue()
    game.timings["robo_pass_dispenser"] = game.clock + 100
    assert game.roboBearChallengeDue()


def test_uses_a_drive_in_the_last_round_only(monkeypatch):
    game = Game(monkeypatch, rbc_drive="red", rbc_use_drives="last round")
    game.roboBearChallenge()
    assert game.drives == [(2, "red drive")]


def test_finds_the_windows_by_their_green_titles(monkeypatch):
    screen = np.full((1080, 1920, 4), 40, np.uint8)
    screen[275:345, 692:1220] = (83, 213, 74, 255)
    screen[430:471, 1705:1920] = (85, 214, 74, 255)
    macro = rbc.RoboBearMixin()
    macro.convertCyrillic = lambda text: text
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, multi=1)
    monkeypatch.setattr(rbc, "mssScreenshotNP", lambda x, y, w, h: screen[y:y + h, x:x + w])
    reads = []

    def read(image):
        reads.append(image.size)
        box = [(205, 90), (225, 90), (225, 100), (205, 100)]  # just right of the title's left edge
        return [[box, ("START ROUND", 1)]]

    monkeypatch.setattr(rbc.ocr, "ocrRead", read)
    assert macro.readChallengeWindow().state == "upgrades"
    left, top, size = macro._rbcOrigin
    assert (left, top) == (692, 275) and size == pytest.approx(1, abs=0.01)
    assert macro.readRoundPanel().origin == (1705, 471, 1)
    screen[:] = 40
    assert macro.readChallengeWindow() is None and macro.readRoundPanel() is None


def test_a_yes_is_only_clicked_for_the_expected_question():
    macro, clicked = rbc.RoboBearMixin(), []
    macro._rbcClick = lambda x, y: clicked.append((x, y))
    macro._rbcMiddle = lambda: [Line("Hand in your stickers?", 1, 1), Line("Yes", 2, 2)]
    assert not macro._rbcConfirm(rbc.START_QUESTION) and clicked == []
    macro._rbcMiddle = lambda: [Line("Use a Robo Pass?", 1, 1), Line("Yes", 2, 2)]
    assert macro._rbcConfirm(rbc.START_QUESTION) and clicked == [(2, 2)]


def test_an_unexpected_screen_waits_before_using_another_pass(monkeypatch):
    game = Game(monkeypatch, ignoredClicks=10**9, rbc_runs=3)
    game.passes, game.timings["robo_bear_challenge"] = 3, 0
    game.roboBearChallenge()
    assert game.passes == 2 and game.timings["robo_bear_challenge"] > 0


def shop(monkeypatch, lines, cogsAfter):
    game = Game(monkeypatch)
    game.stage, game.cogs, game.clicks = "finished", 120, []
    game.runPath = lambda name: None
    game.isBesideE = lambda words: True
    game.keyboard = MagicMock()
    game._rbcMiddle = lambda: lines

    def click(x, y, origin=None):
        game.clicks.append((x, y))
        game.cogs = cogsAfter(game.cogs)

    game._rbcClick = click
    record = rules.RunRecord()
    game._buyDrives(record, SimpleNamespace(drive="red"))
    return game, record


def test_only_a_clear_drive_offer_is_bought(monkeypatch):
    offer = [Line("Red Drive", 1, 1), Line("50 Cogs", 1, 2), Line("Purchase", 3, 3)]
    for button in ("Purchase", "Craft", "Craft Item"):
        game, record = shop(monkeypatch, offer[:2] + [Line(button, 3, 3)], lambda cogs: cogs - 50)
        assert record.drives_bought == 2 and len(game.clicks) == 2
    # One click is all it risks when the Cogs don't go down
    game, record = shop(monkeypatch, offer, lambda cogs: cogs)
    assert record.drives_bought == 0 and len(game.clicks) == 1
    for lines in (offer + [Line("Buy", 4, 4)], offer + [Line("Robux", 4, 4)], [Line("Buy", 3, 3)]):
        game, record = shop(monkeypatch, lines, lambda cogs: cogs - 50)
        assert game.clicks == []


def test_walks_are_slower_until_hasty_bee_is_picked():
    game = rbc.RoboBearMixin()
    game.setdat = {"rbc_hasty_bee": True}
    game.keyboard = SimpleNamespace(ws=29.9, hasteCompensation=SimpleNamespace(baseMoveSpeed=29.9))
    record = rules.RunRecord()
    game._rbcSetSpeed(record)
    game._rbcSetSpeed(record)
    assert game.keyboard.ws == pytest.approx(26)
    assert game.keyboard.hasteCompensation.baseMoveSpeed == pytest.approx(26)
    record.bees.append("hasty")
    game._rbcSetSpeed(record)
    assert game.keyboard.ws == pytest.approx(29.9)
    record.bees.clear()
    game._rbcSetSpeed(record)
    game._rbcSetSpeed(None)
    assert game.keyboard.ws == pytest.approx(29.9)


def test_walk_speed_is_left_alone_without_the_hasty_bee_setting():
    game = rbc.RoboBearMixin()
    game.setdat = {}
    game.keyboard = SimpleNamespace(ws=29.9, hasteCompensation=SimpleNamespace(baseMoveSpeed=29.9))
    game._rbcSetSpeed(rules.RunRecord())
    assert game.keyboard.ws == 29.9


def test_walk_paths_leave_the_camera_the_way_the_next_field_expects():
    # Periods turned from the hive's camera after goToField; north is 4
    headings = {field: (4 - sum(1 if key == "." else -1 for key in fieldFaceNorthKeys[field] or [])) % 8
                for field in fieldFaceNorthKeys}
    paths = sorted((Path(__file__).parents[1] / "paths" / "rbc").glob("*/*.py"))
    assert len(paths) == 42
    for path in paths:
        macro = MagicMock()
        exec(compile(path.read_text(), str(path), "exec"), {"self": macro, "sleep": lambda _: None})
        turned = sum(1 if call.args[0] == "." else -1 for call in macro.keyboard.press.call_args_list)
        source = headings["rose"] if path.parent.name == "robo bear" else headings[path.parent.name]
        assert (source + turned - headings[path.stem]) % 8 == 0, path
        held = [call.args[0] for call in macro.keyboard.keyDown.call_args_list]
        assert held == [call.args[0] for call in macro.keyboard.keyUp.call_args_list], path


def test_walks_between_quest_fields_only_when_turned_on(monkeypatch):
    monkeypatch.chdir(Path(__file__).parents[1] / "src")
    for direct, route in ((False, None), (True, ["rbc/robo bear/rose"])):
        game = Game(monkeypatch, rbc_direct_routes=direct)
        overrides = []
        finish = game.gather

        def gather(field, settings, stopWhen=None):
            overrides.append(dict(settings))
            finish(field, {**settings, "return": "reset"}, stopWhen)

        game.gather = gather
        game.roboBearChallenge()
        assert [settings.get("direct_route") for settings in overrides] == [route, route]
        assert overrides[0]["return"] == ("stay" if direct else "reset")


def test_a_field_without_a_walk_goes_by_the_hive(monkeypatch):
    monkeypatch.chdir(Path(__file__).parents[1] / "src")
    game = Game(monkeypatch)
    game.location = "rose"
    assert game._rbcRoute("pine tree") == ["rbc/rose/pine tree"]
    assert game._rbcRoute("pumpkin") is None
    game.location, game._rbcAtRoboBear = "quest", True
    assert game._rbcRoute("pine tree") == ["rbc/robo bear/rose", "rbc/rose/pine tree"]
    assert game._rbcRoute("pumpkin") is None
