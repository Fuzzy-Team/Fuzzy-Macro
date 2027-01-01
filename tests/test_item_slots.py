"""The macro only presses a slot for Gumdrops, Glitter, dice or Magic Beans when nothing else is known to be in it."""
import time
import types
from pathlib import Path

import cv2
import numpy as np
import pytest

from modules.macro import gather, inventory
from modules.macro.afb import AFBMixin
from modules.macro.sprouts import SproutMixin
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS, DEFAULT_PROFILE_SETTINGS, glitter_slot, gumdrop_slot, item_slot
from test_hotbar import _gatherHost

HOTBAR = cv2.imread(str(Path(__file__).with_name("hotbar-retina.png")), cv2.IMREAD_UNCHANGED)


def settings(**changes):
    return {**DEFAULT_GENERAL_SETTINGS, **DEFAULT_PROFILE_SETTINGS, **changes}


@pytest.mark.parametrize("changes, slot", [
    ({}, 0),  # slot 3 is only the default, so it can hold anything
    ({"hotbar3_item": "gumdrops"}, 3),
    ({"goo_slot": 5}, 5),
    ({"goo_slot": 5, "hotbar5_item": "enzymes"}, 0),
    ({"goo_slot": 5, "hotbar5_item": "other"}, 0),
    ({"goo_slot": 5, "hotbar5_item": "enzymes", "hotbar5_from_inventory": True}, 5),
    ({"goo_slot": 5, "sprinkler_slot": 5}, 0),
    ({"hotbar3_item": "enzymes", "hotbar6_item": "gumdrops"}, 6),  # the profile before this one had them in slot 3
    ({"goo_slot": "broken"}, 0),
])
def test_gumdrops_are_only_pressed_in_a_slot_they_are_set_in(changes, slot):
    assert gumdrop_slot(settings(**changes)) == slot


@pytest.mark.parametrize("changes, slot", [
    ({"glitter_slot": 4}, 4),
    ({"glitter_slot": 4, "hotbar4_item": "oil"}, 0),
    ({"glitter_slot": 0}, 0),
    ({}, 0),  # the sprinkler is in slot 1 by default
])
def test_glitter_in_another_items_slot_is_looked_for(changes, slot):
    assert glitter_slot(settings(**changes)) == slot


@pytest.mark.parametrize("item, there, slot", [
    ("smooth dice", "other", 2), ("smooth dice", "field dice", 0), ("field dice", "other", 0), ("magic beans", "none", 2),
])
def test_only_items_the_hotbar_tab_cannot_name_can_be_other(item, there, slot):
    assert item_slot(settings(hotbar2_item=there), 2, item) == slot


def test_auto_field_boost_does_not_roll_another_item():
    host = AFBMixin()
    host.setdat = settings(AFB_slotD=2, hotbar2_item="enzymes", AFB_dice="field dice")
    assert host._AFBSlot("AFB_slotD", "field dice") == 0
    host.setdat["hotbar6_item"] = "field dice"
    assert host._AFBSlot("AFB_slotD", "field dice") == 6


def test_sprouts_do_not_plant_another_item():
    host = SproutMixin()
    host.setdat = settings(sprouts_magic_bean_slot=2)
    assert host.magicBeanSlot() == 2
    host.setdat["hotbar2_item"] = "glue"
    assert host.magicBeanSlot() == 0


@pytest.mark.parametrize("shown, changes, used", [
    (4, {}, 4),  # slot 2 was never confirmed
    (None, {}, 2),
    (None, {"hotbar2_item": "glue"}, None),
    (4, {"sprinkler_slot": 4}, None),
])
def test_sprouts_plant_from_the_slot_that_shows_magic_beans(shown, changes, used):
    host = SproutMixin()
    host.setdat = settings(sprouts_enable=True, sprouts_magic_bean_slot=2, **changes)
    host.sproutBeansUsed, host.location, slots = 0, "clover", []
    host.logger = types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
    host.gather = lambda field, options: slots.append(options["sprout_magic_bean_slot"])
    host.findHotbarSlot = lambda item: shown
    host.collectSprouts()
    assert slots == ([used] if used else [])


@pytest.fixture
def hotbar(monkeypatch):
    """A real hotbar: sprinkler, Gumdrops, Magic Beans and planters, three of them used up."""
    host = inventory.InventoryMixin()
    host.robloxWindow = types.SimpleNamespace(mx=0, my=0, mw=1440, mh=900)
    monkeypatch.setattr(inventory, "mssScreenshotNP", lambda *args: HOTBAR)
    return host


def test_items_are_found_on_a_real_hotbar(hotbar):
    assert hotbar.findHotbarSlot("gumdrops") == 2
    assert hotbar.findHotbarSlot("magic bean") == 3
    assert hotbar.findHotbarSlot("glitter") is None


def test_the_hotbar_on_screen_wins_over_an_old_setting(hotbar, monkeypatch):
    hotbar.setdat = settings(goo_slot=3, hotbar3_item="gumdrops")
    assert hotbar.gumdropSlot() == 2
    monkeypatch.setattr(inventory, "mssScreenshotNP", lambda *args: np.zeros((100, 525, 4), np.uint8))
    assert hotbar.gumdropSlot() == 3


@pytest.mark.parametrize("slot", [0, 2])
def test_goo_presses_the_gumdrops_slot_or_nothing(monkeypatch, slot):
    sent, messages = [], []
    host = _gatherHost(monkeypatch, [])
    host.setdat.update(goo_slot=3)
    host.gumdropSlot = lambda: slot
    host.gumdropsMissingLogged = False
    host.keyboard.press = lambda key, *args: sent.append(key)
    host.logger.webhook = lambda title, text, *args, **kwargs: messages.append(text)
    cycles = []
    monkeypatch.setattr(gather.GatherSession, "run_cycle", lambda *args, **kwargs: cycles.append(1) or time.sleep(0.02) or "e_lol")
    for _ in range(2):
        cycles.clear()
        gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True, "goo": True}, stopWhen=lambda: len(cycles) > 4)
    assert set(sent) - {"1"} == ({"2"} if slot else set())
    assert sum("without goo" in str(text) for text in messages) == (0 if slot else 1)


def test_detected_gumdrops_in_sprinkler_slot_are_not_pressed(hotbar):
    hotbar.setdat = settings(sprinkler_slot=2, goo_slot=4)
    assert hotbar.gumdropSlot() == 0


def test_sprouts_use_available_detected_beans_even_when_configured_slot_is_exhausted(monkeypatch):
    from modules.misc import hotbar_limit
    host = SproutMixin()
    host.setdat = settings(sprouts_enable=True, sprouts_magic_bean_slot=2, hotbar2_daily_limit=1)
    host.sproutBeansUsed, host.location, slots = 0, "clover", []
    host.logger = types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
    host.gather = lambda field, options: slots.append(options["sprout_magic_bean_slot"])
    monkeypatch.setattr(hotbar_limit, "available", lambda cfg, slot: int(slot) != 2)
    host.findHotbarSlot = lambda item: 4
    assert host.sproutBeansReady() > 0
    assert host.collectSprouts()
    assert slots == [4]
    # When the detected slot itself is exhausted, sprouts are not ready
    monkeypatch.setattr(hotbar_limit, "available", lambda cfg, slot: int(slot) != 4)
    assert host.sproutBeansReady() == 0


def test_glue_dispenser_cooldown_checks_the_detected_gumdrop_slot(monkeypatch):
    from modules.misc import hotbar_limit
    from test_hotbar import makeMacro
    host = makeMacro(glue_dispenser_use_gumdrop_slot=True, goo_slot=4, hotbar4_daily_limit=1, hotbar2_daily_limit=1)
    host.findHotbarSlot = lambda item: 2
    monkeypatch.setattr(hotbar_limit, "available", lambda cfg, slot: int(slot) != 4)
    assert host.hasRespawned("glue_dispenser", 10, timing=0)
    monkeypatch.setattr(hotbar_limit, "available", lambda cfg, slot: int(slot) != 2)
    assert not host.hasRespawned("glue_dispenser", 10, timing=0)
