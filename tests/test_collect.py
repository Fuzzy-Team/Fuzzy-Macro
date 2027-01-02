import math
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import MagicMock, call

import cv2
import pytest

from modules.macro import collectibles, game_data
from modules.macro.screen import ScreenMixin
from modules.misc.imageManipulation import adjustImage
from modules.screen.imageSearch import locateTransparentImage

SRC = Path(__file__).parents[1] / "src"


@pytest.mark.parametrize("enabled, got_pass", [(False, False), (True, False), (True, True)])
def test_ant_challenge_respects_free_dispenser_setting(monkeypatch, enabled, got_pass):
    monkeypatch.setattr(collectibles.time, "sleep", lambda _: None)
    macro = MagicMock(setdat={"ant_pass_dispenser": enabled}, questCollectBackoff={})
    macro.getTextBesideE.side_effect = ["Need 1 Ant Pass", "" if got_pass else "Need 1 Ant Pass"]
    macro.isBesideE.return_value = False
    collectibles.CollectiblesMixin.antChallenge(macro)
    assert macro.collect.call_args_list == ([call("ant_pass_dispenser")] if enabled else [])
    assert ("ant_challenge" in macro.questCollectBackoff) is not got_pass
    macro.keyboard.press.assert_not_called()


@pytest.mark.parametrize("objective, prompt, maxed", [
    ("ant_pass_dispenser", "you already have 10 or moreant passes", True),
    ("robo_pass_dispenser", "you already have 10 or more robo passes", True),
    ("ant_pass_dispenser", "use free ant pass dispenser (1:20:00)", False),
])
def test_a_full_stock_of_passes_counts_as_arrived(objective, prompt, maxed, monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.setdat = {}
    macro.collectCooldowns = {objective: 100}
    macro.collectBackedOff = objective  # left by a failed try that a Reset cut short
    macro.cdTextToSecs.return_value = 4800
    macro.isBesideE.side_effect = lambda words, *_a, **_k: prompt if any(word in prompt for word in words) else False
    collectibles.CollectiblesMixin.collect(macro, objective)
    assert macro.runPath.call_count == 1  # no second trip
    assert macro.collectBackedOff is None
    macro.keyboard.walk.assert_not_called()
    # a cooldown read off the prompt is saved as the time left
    expected = {} if maxed else {"remaining": 4800}
    macro.saveTiming.assert_called_once_with(objective, **expected)
    said = " ".join(str(call.args[1]) for call in macro.logger.webhook.call_args_list)
    assert ("already have the most" in said) is maxed
    assert not any(call.args[:1] == ("e",) for call in macro.keyboard.press.call_args_list)


@pytest.mark.parametrize("prompt, cooldown", [
    # a misread comma in the honey count above the prompt is where the ":" comes from
    ("02,475:668,986epollen0/291,707,145claim 1 royal jelly per giftedbee (50 royal jellies).", False),
    ("claim 1 royal jelly per giftedbee (50 royal jellies:", False),
    ("claim 1 royal jelly per giftedbee (50 royal jellies).", False),
    ("claim 1 royal jelly per giftedbee (50 royal jellies)(21:59:10)", True),
    ("claim 1 royal jelly per giftedbee (21:59:10)", True),
    ("claim 1 royal jelly per giftedbee (21:59:1o", True),
    ("02,475:668,986claim 1 royal jelly per giftedbee (45s)", True),
])
def test_an_amount_in_brackets_is_not_a_cooldown(monkeypatch, prompt, cooldown):
    """"(50 Royal Jellies)" counted as 50 seconds left, so the free jelly was never claimed."""
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "sleep", lambda seconds: None)
    macro = MagicMock(setdat={}, collectCooldowns={"royal_jelly_dispenser": 22 * 60 * 60})
    macro.isBesideE.return_value = prompt
    macro.cdTextToSecs = lambda *args: ScreenMixin.cdTextToSecs(None, *args)
    collectibles.CollectiblesMixin.collect(macro, "royal_jelly_dispenser")
    said = " ".join(str(call.args[1]) for call in macro.logger.webhook.call_args_list)
    assert ("is on cooldown" in said) is cooldown
    assert (call("e") in macro.keyboard.press.call_args_list) is not cooldown


def test_another_prompt_saying_already_is_not_a_full_stock():
    words = game_data.collectData["ant_pass_dispenser"][0]
    assert not any(word in "you have already claimed this" for word in words)


def test_only_a_booster_prompt_counts_as_reaching_a_field_booster():
    """The Instant Converter's prompt also says "Use", and pressing E there can spend a Ticket."""
    def arrived(prompt, words):
        return bool(ScreenMixin.isBesideE(SimpleNamespace(getTextBesideE=lambda: prompt), words))

    misread = ["booster"[:i] + "#" + "booster"[i + 1:] for i in range(len("booster"))]
    for words, *_ in game_data.fieldBoosterData.values():
        for booster in ["booster", *misread]:
            assert arrived(f"use blue field {booster} (34:12)", words), booster
        assert not arrived("use the instant converter (1 ticket)", words)


def test_the_coconut_dispenser_waits_an_hour_after_three_failed_trips(monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.collectCooldowns = {"coconut_dispenser": 4 * 60 * 60}
    macro.isBesideE.return_value = False
    collectibles.CollectiblesMixin.collect(macro, "coconut_dispenser")
    assert macro.runPath.call_count == 3
    macro.saveTiming.assert_called_once_with("coconut_dispenser", remaining=60 * 60)
    assert macro.collectBackedOff == "coconut_dispenser"  # the retry rules count it as a failure
    macro.travelToField.return_value = False  # a Reset runs collect again, and the cannon can't be reached
    collectibles.CollectiblesMixin.collect(macro, "coconut_dispenser")
    assert macro.collectBackedOff == "coconut_dispenser"
    assert macro.collectCooldowns["coconut_dispenser"] == 4 * 60 * 60  # a later collect still waits the full time


class _Ground:
    """A player on a line towards a prompt, and the spot two studs south of it that Stockings steps to."""
    def __init__(self, monkeypatch, objective, zones, slide=0):
        monkeypatch.setattr(collectibles, "is_stopped", lambda: self.stopped)
        monkeypatch.setattr(collectibles.time, "sleep", lambda seconds: None)
        self.stopped, self.objective, self.zones, self.slide = False, objective, zones, slide
        self.x = self.side = self.farthest = self.lowest = 0.0
        self.held, self.pressed = set(), []
        self.macro = macro = MagicMock(setdat={}, collectCooldowns={objective: 3600}, unreachedDispenser=None)
        self.forward = game_data.collectData[objective][1]
        macro.keyboard.keyDown.side_effect = lambda key, *_a: self.held.add(key)
        macro.keyboard.keyUp.side_effect = lambda key, *_a: self.held.discard(key)
        macro.keyboard.tileWait.side_effect = self.tileWait
        macro.keyboard.walk.side_effect = lambda key, t, *_a: self.move(key, t * 28)
        macro.runPath.side_effect = lambda *_a, **_k: setattr(self, "x", 0.0)  # each try travels again
        macro.keyboard.press.side_effect = lambda key: self.pressed.append((key, self.prompt()))
        macro.isBesideE.side_effect = lambda words, *_a, **_k: ScreenMixin.isBesideE(
            SimpleNamespace(getTextBesideE=self.prompt), words)
        macro.isBesideEImage.side_effect = lambda name: self.zone() is not None and self.zone()[3]
        macro.cdTextToSecs.return_value = 100

    def zone(self):
        return next((z for z in self.zones if z[0] <= self.x <= z[1] and (len(z) < 5 or z[4] == self.side)), None)

    def prompt(self):
        return self.zone()[2] if self.zone() else ""

    def move(self, key, studs):
        if key == "s" and self.objective == "stockings":  # a sidestep there, and the way back elsewhere
            self.side += 1
        else:
            self.x += studs if key == self.forward else -studs
        self.farthest, self.lowest = max(self.farthest, self.x), min(self.lowest, self.x)

    def tileWait(self, tiles, until):
        left = tiles * 4 - 1 / 8
        while left > 0:
            if self.stopped:
                return False
            if until():
                self.move(self.forward, self.slide)
                self.macro.keyboard.walkLeft = left - self.slide
                return False
            self.move(self.forward, min(0.25, left))
            left -= 0.25
        return True

    def trips(self):
        return self.macro.runPath.call_args_list.count(((f"collect/{self.objective}",), {"fileMustExist": False}))

    def collect(self):
        collectibles.CollectiblesMixin.collect(self.macro, self.objective)
        assert not self.held
        assert self.farthest <= 6 * 0.2 * 28 + 1e-6 and self.lowest >= -1e-6
        return self


TREAT = "use treat dispenser"


@pytest.mark.parametrize("slide", [0, 7])  # the second runs on past the prompt, out of its reach
def test_the_walk_stops_at_the_e_key_and_presses_once(monkeypatch, slide):
    ground = _Ground(monkeypatch, "treat_dispenser", [(10, 16, TREAT, True)], slide).collect()
    assert ground.pressed and set(ground.pressed) == {("e", TREAT)}
    assert ground.farthest < 18
    assert ground.trips() == 1


def test_another_prompt_on_the_way_is_not_pressed(monkeypatch):
    zones = [(3, 6, "convert pollen", True), (20, 25, TREAT, True)]
    ground = _Ground(monkeypatch, "treat_dispenser", zones).collect()
    assert ground.pressed and set(ground.pressed) == {("e", TREAT)}


@pytest.mark.parametrize("start", [1, 14, 30])
def test_a_cooldown_with_no_e_key_is_still_read(monkeypatch, start):
    ground = _Ground(monkeypatch, "treat_dispenser", [(start, start + 6, TREAT + " (12:00)", False)]).collect()
    assert ground.pressed == []
    ground.macro.saveTiming.assert_called_once_with("treat_dispenser", remaining=100)


def test_a_prompt_that_never_shows_fails_as_before(monkeypatch):
    ground = _Ground(monkeypatch, "treat_dispenser", []).collect()
    assert ground.pressed == []
    assert ground.macro.runPath.call_count == 3
    assert ground.macro.reset.call_count == 2


@pytest.mark.parametrize("how", ["stop", "skip"])
def test_stop_and_skip_end_the_walk_with_the_key_up(monkeypatch, how):
    ground = _Ground(monkeypatch, "treat_dispenser", [])

    def act():
        if ground.x < 5:
            return
        if how == "skip":
            raise KeyboardInterrupt
        ground.stopped = True

    ground.macro.raiseIfInterrupted.side_effect = act
    if how == "skip":
        with pytest.raises(KeyboardInterrupt):
            ground.collect()
    else:
        ground.collect()
    assert not ground.held and ground.x < 6 and ground.pressed == []


def test_stockings_steps_back_onto_the_circle_after_passing_behind_it(monkeypatch):
    # only reached from two steps to the side, on the way back
    zones = [(10, 16, "check inside stocking", True, 2)]
    ground = _Ground(monkeypatch, "stockings", zones).collect()
    assert ground.pressed and set(ground.pressed) == {("e", "check inside stocking")}
    assert ground.trips() == 1


def test_a_missed_wreath_is_not_tried_again(monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.collectCooldowns = {"wreath": 30 * 60}
    macro.isBesideE.return_value = False
    collectibles.CollectiblesMixin.collect(macro, "wreath")
    assert macro.runPath.call_count == 1
    macro.reset.assert_not_called()  # the caller resets
    macro.saveTiming.assert_called_once_with("wreath")
    assert macro.collectBackedOff == "wreath"


@pytest.mark.parametrize("fixture, shown", (
    ("prompt-make-honey.png", True),
    ("message-locked-feast.png", False),
    ("message-wealth-cooldown.png", False),
))
def test_only_a_real_prompt_shows_the_e_key(fixture, shown):
    template = adjustImage(str(SRC / "images/menu"), "ebutton", "built-in")
    crop = cv2.imread(str(Path(__file__).parent / fixture))
    assert (locateTransparentImage(template, crop, 0.75) is not None) is shown


def test_a_locked_beesmas_item_is_not_reported_as_collected(monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.collectCooldowns = {"feast": 90 * 60}
    macro.isBesideE.return_value = "an empty plate... where's the beesmas feast, polar bear?"
    macro.isBesideEImage.return_value = None
    collectibles.CollectiblesMixin.collect(macro, "feast")
    assert not any(call.args[:1] == ("e",) for call in macro.keyboard.press.call_args_list)
    said = " ".join(str(call.args[1]) for call in macro.logger.webhook.call_args_list)
    assert "not unlocked" in said and "Collected" not in said
    macro.saveTiming.assert_called_once_with("feast")


def test_one_missed_look_at_the_e_key_is_not_a_locked_item(monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles.time, "sleep", lambda seconds: None)
    macro = MagicMock()
    macro.collectCooldowns = {"feast": 90 * 60}
    macro.isBesideE.return_value = "dig in to the beesmas feast"
    macro.isBesideEImage.side_effect = [None] + [(1, 1)] * 20
    collectibles.CollectiblesMixin.collect(macro, "feast")
    said = " ".join(str(call.args[1]) for call in macro.logger.webhook.call_args_list)
    assert "not unlocked" not in said


def test_the_gummy_beacon_keeps_its_own_messages(monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.collectCooldowns = {"gummy_beacon": 8 * 60 * 60}
    macro.isBesideE.return_value = "gummy siege in progress"
    macro.isBesideEImage.return_value = None
    collectibles.CollectiblesMixin.collect(macro, "gummy_beacon")
    assert "already active" in macro.logger.webhook.call_args.args[1]


@pytest.mark.parametrize("stickerFound", [True, False])
def test_sticker_stack_only_runs_out_of_tickets_when_it_used_one(monkeypatch, stickerFound):
    """With Sticker/Ticket, a sticker whose confirm box was missed turned Sticker Stack off with "No Tickets left"."""
    host = MagicMock()
    host.setdat = {"sticker_stack_item": "sticker/ticket", "sticker_stack": True, "sticker_stack_keep": ""}
    host.robloxWindow = MagicMock(mx=0, my=0, mw=1000, mh=800, multi=1)
    host.stickerOnKeepList.return_value = ""
    host.clickYes.return_value = False
    host.cdTextToSecs.return_value = 20 * 60
    saved = {}
    monkeypatch.setattr(collectibles, "mouse", MagicMock())
    monkeypatch.setattr(collectibles, "time", MagicMock(time=lambda: 0))
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "mssScreenshot", lambda *_args: None)
    monkeypatch.setattr(collectibles.ocr, "ocrRead", lambda _screen: [(None, ("(0:20:00)", 1))])
    monkeypatch.setattr(collectibles, "locateTransparentImagesOnScreen",
                        lambda *_args: [(1, (50, 50))] if stickerFound else [])
    monkeypatch.setattr(collectibles.settingsManager, "saveProfileSetting", saved.__setitem__)
    monkeypatch.setattr(collectibles.settingsManager, "saveUserText", lambda *_args: None)

    assert collectibles.CollectiblesMixin.claimStickerStack(host) is stickerFound
    assert saved == ({} if stickerFound else {"sticker_stack": False})


def _walker(monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.unreachedDispenser = None
    macro.collectCooldowns = dict.fromkeys(["coconut_dispenser", "treat_dispenser"], 4 * 60 * 60)

    def visit(objective="coconut_dispenser", arrives=False):
        """Run one visit and return (trips, resets between them)."""
        macro.reset_mock()
        macro.isBesideE.return_value = "use dispenser" if arrives else False
        collectibles.CollectiblesMixin.collect(macro, objective)
        return macro.runPath.call_args_list.count(((f"collect/{objective}",), {"fileMustExist": False})), macro.reset.call_count

    return macro, visit


def test_a_backed_off_dispenser_gets_one_try_until_it_is_reached(monkeypatch):
    macro, visit = _walker(monkeypatch)
    assert visit() == (3, 2)
    assert visit("treat_dispenser", arrives=True) == (1, 0)  # reaching another dispenser proves nothing about this one
    for _ in range(2):
        assert visit() == (1, 0)
        macro.saveTiming.assert_called_once_with("coconut_dispenser", remaining=60 * 60)
    assert visit(arrives=True) == (1, 0)
    assert macro.unreachedDispenser is None
    assert visit() == (3, 2)


def test_other_dispensers_keep_three_tries(monkeypatch):
    macro, visit = _walker(monkeypatch)
    visit()
    for _ in range(2):
        assert visit("treat_dispenser") == (3, 2)
    assert macro.unreachedDispenser == "coconut_dispenser"


@pytest.mark.parametrize("objective, cooldown, wait", [
    ("treat_dispenser", 60 * 60, 30 * 60),
    ("treat_dispenser", 10 * 60, 10 * 60),
    ("honeystorm", 4 * 60 * 60, 30 * 60),
    ("buy_ant_pass", 0, None),
])
@pytest.mark.parametrize("stopped", [False, True])
def test_a_collect_that_was_not_reached_is_left_for_a_while(monkeypatch, objective, cooldown, wait, stopped):
    macro, visit = _walker(monkeypatch)
    macro.collectBackedOff = None
    macro.collectCooldowns[objective] = cooldown
    macro.leaveUnreached = lambda name: collectibles.CollectiblesMixin.leaveUnreached(macro, name)
    if stopped:
        macro.logger.webhook.side_effect = lambda _title, text, *_a, **_k: (
            monkeypatch.setattr(collectibles, "is_stopped", lambda: True) if "Failed to reach" in text else None)
    visit(objective)
    if wait and not stopped:
        macro.saveTiming.assert_called_once_with(objective, remaining=wait)
        assert macro.collectBackedOff == objective  # the retry rules count it as a failure
        assert macro.logger.webhook.call_args.args[1].endswith(f"for {wait // 60} minutes")
    else:
        macro.saveTiming.assert_not_called()
        assert macro.collectBackedOff is None


def test_an_unreached_sticker_stack_is_left_for_half_an_hour(monkeypatch):
    macro, _visit = _walker(monkeypatch)
    macro.stickerStackRetryAt = 0
    monkeypatch.setattr(collectibles.time, "time", lambda: 1000)
    collectibles.CollectiblesMixin.leaveUnreached(macro, "sticker_stack")
    assert macro.stickerStackRetryAt == 1000 + 30 * 60
    assert not collectibles.CollectiblesMixin.hasStickerStackRespawned(macro)
    macro.saveTiming.assert_not_called()  # the buff length was not read, so its cooldown is left alone


def test_an_active_sticker_stack_is_left_for_15_minutes(monkeypatch):
    """The saved time still said it was due, so the macro went back to it after every task."""
    macro, _visit = _walker(monkeypatch)
    macro.stickerStackRetryAt = 0
    macro.isBesideE.return_value = "your sticker stack is active"
    monkeypatch.setattr(collectibles.time, "time", lambda: 1000)
    monkeypatch.setattr(collectibles.time, "sleep", lambda _seconds: None)
    collectibles.CollectiblesMixin.collect(macro, "sticker_stack")
    macro.claimStickerStack.assert_not_called()
    assert macro.stickerStackRetryAt == 1000 + 15 * 60
    assert macro.collectBackedOff == "sticker_stack"


@pytest.mark.parametrize("found", [True, False])
def test_feeding_a_bee_closes_the_inventory(monkeypatch, found):
    """The next task isn't a reset, so it started with the panel over the left of the game."""
    macro = MagicMock()
    macro.findItemInInventory.return_value = (100, 200)
    macro.robloxWindow = MagicMock(mx=0, my=0, mw=800, mh=600, yOffset=0, multi=1)
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "mouse", MagicMock())
    monkeypatch.setattr(collectibles.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(collectibles, "locateImageOnScreen", lambda *_args: (1, (10, 10)) if found else None)
    collectibles.CollectiblesMixin.feedBee(macro, "strawberry", 5)
    macro.toggleInventory.assert_called_once_with("close")
    assert macro.keyboard.write.called is found


def test_an_unreached_sticker_printer_is_left_for_half_an_hour(monkeypatch):
    macro, _visit = _walker(monkeypatch)
    macro.collectCooldowns = {"sticker_printer": 60 * 60}
    macro.isBesideE.return_value = None
    macro.leaveUnreached = lambda objective: collectibles.CollectiblesMixin.leaveUnreached(macro, objective)
    collectibles.CollectiblesMixin.collectStickerPrinter(macro)
    macro.saveTiming.assert_called_once_with("sticker_printer", remaining=30 * 60)
    assert macro.collectBackedOff == "sticker_printer"


def test_a_summoned_honey_storm_clears_an_earlier_miss(monkeypatch):
    macro, _visit = _walker(monkeypatch)
    monkeypatch.setattr(collectibles.time, "sleep", lambda _seconds: None)
    macro.setdat = {}
    macro.collectBackedOff = "honeystorm"
    macro.isBesideE.return_value = "summon honey storm"
    collectibles.CollectiblesMixin.collect(macro, "honeystorm")
    macro.saveTiming.assert_called_once_with("honeystorm")
    assert macro.collectBackedOff is None


def test_a_stop_during_the_one_try_saves_no_wait(monkeypatch):
    macro, visit = _walker(monkeypatch)
    visit()
    macro.runPath.side_effect = lambda *_a, **_k: monkeypatch.setattr(collectibles, "is_stopped", lambda: True)
    assert visit() == (1, 0)
    macro.saveTiming.assert_not_called()


def test_a_failed_wreath_does_not_give_the_dispenser_three_tries_again(monkeypatch):
    macro, visit = _walker(monkeypatch)
    macro.collectCooldowns["wreath"] = 30 * 60
    visit()
    visit("wreath")
    assert macro.collectBackedOff == "wreath"
    assert visit() == (1, 0)


def _wind_shrine(monkeypatch, item, read, quest=False, stopped=lambda: False):
    """A macro at the open shrine. `read` returns the name of the offering on show."""
    macro = MagicMock(collectBackedOff=None, questItemShort={}, collectCooldowns={"wind_shrine": 3600}, questItemUses={})
    macro.getTiming.return_value = 0
    macro.setdat = {"wind_shrine_item": item, "wind_shrine_quantity": 1}
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, multi=1, yOffset=0)
    macro.pendingQuestObjectives.return_value = [{"id": "row", "action": "donate_5_treat"}] if quest else []
    macro.questItemsLeft.return_value = 5
    macro.convertCyrillic = lambda text: text
    macro.adjustImage.side_effect = FileNotFoundError
    monkeypatch.setattr(collectibles, "is_stopped", stopped)
    monkeypatch.setattr(collectibles.sys, "platform", "darwin")
    monkeypatch.setattr(collectibles, "mouse", MagicMock())
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(time=lambda: 100_000.0, sleep=lambda seconds: None))
    monkeypatch.setattr(collectibles, "mssScreenshot", MagicMock())
    monkeypatch.setattr(collectibles, "locateImageOnScreen", lambda *a, **k: None)
    monkeypatch.setattr(collectibles, "locateTransparentImageOnScreen", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(collectibles.ocr, "ocrRead", lambda *a, **k: [(None, (read(), 0.99))])
    return macro


@pytest.mark.parametrize("quest, stopAfter, waits", [(False, None, True), (True, None, False), (False, 3, False)],
                         ids=["used-up", "quest-item", "stopped"])
def test_a_missing_wind_shrine_offering_waits_before_the_next_trip(monkeypatch, quest, stopAfter, waits):
    """It saved no time, so every pass went back to the shrine for an item that had run out."""
    seen = []  # one entry for each item looked at in the list
    macro = _wind_shrine(monkeypatch, "field_dice", lambda: seen.append(1) or "Royal Jelly", quest,
                         lambda: stopAfter is not None and len(seen) >= stopAfter)

    assert collectibles.CollectiblesMixin.collectWindShrine(macro, "inspect the wind shrine") is None
    assert macro.saveTiming.call_args_list == ([call("wind_shrine", remaining=30 * 60)] if waits else [])
    assert macro.collectBackedOff == ("wind_shrine" if waits else None)
    assert list(macro.questItemShort) == (["row"] if quest else [])
    assert stopAfter is None or (len(seen) == stopAfter and not macro.logger.webhook.called)


def _wind_shrine_options():
    """The offerings the Collect tab lists, with the icon of each."""
    source = (SRC / "webapp/scripts/emojis.js").read_text(encoding="utf8")
    body = source[source.index("const windShrineIcons = {"):]
    return dict(re.findall(r'^    (\w+): "?([^",]+)', body[:body.index("\n}")], re.M))


def test_every_wind_shrine_option_is_an_offering_with_an_icon():
    options = _wind_shrine_options()
    plain = lambda name: name.replace("_", " ").replace("-", " ")
    known = {plain(name) for name in game_data.windShrineDonationItems}
    assert {plain(name) for name in options} <= known
    # what is left are plurals and other spellings
    assert {name for name in known - {plain(name) for name in options} if not re.search("s$|^boxes", name)} == {"honey bee egg"}
    assert not [icon for icon in options.values() if not (SRC / "webapp/assets/icons" / f"{icon}.png").is_file()]


@pytest.mark.parametrize("item", _wind_shrine_options())
def test_the_wind_shrine_only_donates_the_chosen_item(monkeypatch, item):
    """The list goes past every other offering first, also with a letter misread, and more than one of each."""
    shown = [name.replace("_", " ").title() for name in _wind_shrine_options()]
    chosen = item.replace("_", " ").title()
    misread = lambda name: name[:2] + "?" + name[3:]
    others = [text for name in shown if name != chosen for text in (name, name + " (12)", misread(name))]
    # "Oi?" is too short to be sure of
    for text in (chosen, chosen + " (12)", chosen + "s", misread(chosen) if len(chosen) > 3 else chosen):
        listed, looks = others[:70] + [text], []
        macro = _wind_shrine(monkeypatch, item, lambda: looks.append(1) or (listed + ["Nothing"] * 20)[len(looks) - 1])
        macro.adjustImage = MagicMock()
        assert collectibles.CollectiblesMixin.collectWindShrine(macro, "inspect the wind shrine") == 3600, text
        # the message box that follows is looked for three times
        assert len(looks) == len(listed) + 3, (text, listed[len(looks) - 4])
        others = others[70:] + others[:70]


def test_the_wind_shrine_walk_passes_every_reward(monkeypatch):
    """Also when the player starts a tile off. The rewards are where a recorded donation dropped them, in tiles from the player."""
    shown = iter(["Treat"])
    macro = _wind_shrine(monkeypatch, "treat", lambda: next(shown, ""))
    macro.adjustImage = MagicMock()
    path, length = [(0.0, 0.0)], []

    def walk(keys, tiles):
        x, y = (sum(axis.get(key, 0) for key in keys) for axis in ({"d": 1, "a": -1}, {"w": 1, "s": -1}))
        length.append(tiles)
        for _ in range(20):
            path.append((path[-1][0] + x * tiles / 20 / math.hypot(x, y), path[-1][1] + y * tiles / 20 / math.hypot(x, y)))

    macro.keyboard.tileWalk.side_effect = macro.keyboard.multiTileWalk.side_effect = walk
    assert collectibles.CollectiblesMixin.collectWindShrine(macro, "inspect the wind shrine") == 3600
    rewards = [(-3.6, -2.4), (-2.5, -3.9), (-0.8, -4.8), (1.1, -5.1), (3.0, -4.8), (4.7, -3.9), (6.5, -1.4)]
    for offX, offY in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)]:
        for x, y in rewards:
            assert min(math.dist((x + offX, y + offY), spot) for spot in path) < 1, (offX, offY, x, y)
    assert sum(length) < 90
    # The shrine's feet stand in the way further back, and the platform ends about 9 tiles to the left.
    assert max(y for _, y in path) < 3.5 and min(x for x, _ in path) > -7


@pytest.mark.parametrize("platform", ["darwin", "win32"])
@pytest.mark.parametrize("width, height", [(1920, 1080), (1440, 900), (1280, 800), (1179, 819), (1277, 686)])
def test_the_wind_shrine_clicks_land_on_the_pickers_buttons(monkeypatch, platform, width, height):
    """The picker keeps its size, so on a Mac with a window under about 1600 wide the clicks fell left of the arrow."""
    shown = iter(["Ticket", "Gumdrops", "Treat"])
    macro = _wind_shrine(monkeypatch, "treat", lambda: next(shown, ""))
    macro.robloxWindow.mw, macro.robloxWindow.mh = width, height
    macro.setdat["wind_shrine_quantity"] = 3
    macro.adjustImage = MagicMock()
    monkeypatch.setattr(collectibles.sys, "platform", platform)
    clicks, position = [], [None]
    monkeypatch.setattr(collectibles, "mouse", SimpleNamespace(
        moveTo=lambda x, y: position.__setitem__(0, (x, y)), click=lambda: clicks.append(position[0])))

    assert collectibles.CollectiblesMixin.collectWindShrine(macro, "inspect the wind shrine") == 3600
    # Buttons as measured on frames of three window sizes, from the middle of the 437 wide picker: x, y, width, height
    middleX, middleY = 0.516 * width, 0.535 * height - 23
    buttons = {"next": (154, -24, 46, 60), "more": (156, 63, 56, 50), "donate": (-72, 137, 128, 48)}

    def button(x, y):
        return next((name for name, (bx, by, w, h) in buttons.items()
                     if abs(x - middleX - bx) < w / 2 and abs(y - middleY - by) < h / 2), None)

    # the first click answers the shrine's question
    assert [button(*click) for click in clicks[1:]] == ["next", "next", "more", "more", "donate"]


@pytest.mark.parametrize("result", ["confirmed", "unconfirmed", "stopped"])
def test_memory_match_result_is_reported_unless_stopped(monkeypatch, result):
    macro = MagicMock(setdat={}, collectCooldowns={"extreme_memory_match": 3600})
    macro.isBesideE.return_value = "play extreme memory match"
    macro.memoryMatchRewards.return_value = ([], [])
    solve = macro.memoryMatch.solveMemoryMatch
    solve.return_value = result == "confirmed"
    monkeypatch.setattr(collectibles, "is_stopped", lambda: result == "stopped" and solve.called)
    monkeypatch.setattr(collectibles.time, "sleep", lambda seconds: None)
    collectibles.CollectiblesMixin.collect(macro, "extreme_memory_match")
    solve.assert_called_once_with("extreme", [], [])
    messages = [c.args[1] for c in macro.logger.webhook.call_args_list]
    assert ("Completed: Extreme Memory Match" in messages) == (result == "confirmed")
    assert ("Could not confirm completion of Extreme Memory Match" in messages) == (result == "unconfirmed")
    assert macro.saveTiming.called == (result != "stopped")
