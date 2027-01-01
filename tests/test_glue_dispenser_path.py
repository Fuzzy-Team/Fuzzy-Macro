"""Regression tests for the Glue Dispenser path alignment and gumdrop use."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import modules.macro.screen as screen

PATH = Path(__file__).resolve().parents[1] / "paths" / "collect" / "glue_dispenser.py"

CANNON_PREFIX = [
    ("slowPress", "e"),
    ("sleep", 0.52),
    ("keyDown", "w"),
    ("slowPress", "space"),
    ("slowPress", "space"),
    ("sleep", 5.35),
    ("keyUp", "w"),
    ("sleep", 2.2),
]


def _make_host(settings=None, inventory_coords=None, fail_on_lair_walk=False, touching=(True,)):
    """touching is whether the character is on Gummy Bee after each walk towards it."""
    events = []
    night_during_lair = []
    touching = iter(touching)

    def walk(key, duration, *args, until=None, **kwargs):
        events.append(("walk", key, duration) + (("until",) if until is host.gummyBeeWantsGumdrops else ()))
        if key == "w" and duration == 2.5:
            night_during_lair.append(host.canDetectNight)
            if fail_on_lair_walk:
                raise RuntimeError("stopped in lair")

    host = SimpleNamespace(
        setdat=dict(settings or {}),
        canDetectNight=True,
        keyboard=SimpleNamespace(
            slowPress=lambda key: events.append(("slowPress", key)),
            keyDown=lambda key: events.append(("keyDown", key)),
            keyUp=lambda key: events.append(("keyUp", key)),
            walk=walk,
        ),
        gumdropSlot=lambda: 2,
        pressHotbarSlot=lambda slot: events.append(("pressHotbarSlot", slot)),
        findItemInInventory=lambda name: (events.append(("findItem", name)), inventory_coords)[1],
        toggleInventory=lambda state: events.append(("toggleInventory", state)),
        useItemInInventory=lambda name, x, y: events.append(("useItem", name, x, y)),
        gummyBeeWantsGumdrops=lambda: False,
        touchingGummyBee=lambda: next(touching),
        logger=SimpleNamespace(webhook=lambda title, text, *args: events.append(("webhook", text))),
    )
    return host, events, night_during_lair


def _exec_path(host, events, stopped=False):
    # Match NavigationMixin.runPath(), which runs path scripts with separate globals and locals.
    fake_time = SimpleNamespace(sleep=lambda secs: events.append(("sleep", secs)))
    exec(
        PATH.read_text(encoding="utf-8"),
        {"sleep": fake_time.sleep, "time": fake_time, "is_stopped": lambda: stopped},
        {"self": host},
    )


def test_glue_dispenser_stops_on_gummy_bee():
    host, events, night_during_lair = _make_host({"glue_dispenser_use_gumdrop_slot": True})
    _exec_path(host, events)

    assert events[:len(CANNON_PREFIX)] == CANNON_PREFIX
    assert events[len(CANNON_PREFIX):] == [
        ("walk", "w", 2.45),
        ("walk", "a", 1.5, "until"),
        ("sleep", 0.3),
        ("pressHotbarSlot", 2),
        ("sleep", 2),
        ("walk", "w", 2.5),
        ("sleep", 0.5),
    ]
    assert night_during_lair == [False]
    assert host.canDetectNight is True


def test_glue_dispenser_inventory_fallback_and_missing_gumdrops():
    host, events, night_during_lair = _make_host({}, inventory_coords=(120, 340))
    _exec_path(host, events)

    assert events[:len(CANNON_PREFIX)] == CANNON_PREFIX
    assert events[len(CANNON_PREFIX):] == [
        ("walk", "w", 2.45),
        ("findItem", "gumdrops"),
        ("walk", "a", 1.5, "until"),
        ("sleep", 0.3),
        ("useItem", "gumdrops", 120, 340),
        ("sleep", 2),
        ("walk", "w", 2.5),
        ("sleep", 0.5),
    ]
    assert night_during_lair == [False]
    assert host.canDetectNight is True

    missing_host, missing_events, missing_night = _make_host({}, inventory_coords=None)
    _exec_path(missing_host, missing_events)

    assert missing_events[:len(CANNON_PREFIX)] == CANNON_PREFIX
    assert missing_events[len(CANNON_PREFIX):] == [
        ("walk", "w", 2.45),
        ("findItem", "gumdrops"),
    ]
    assert missing_night == []
    assert missing_host.canDetectNight is True


def test_glue_dispenser_restores_night_detection_if_interrupted():
    host, events, night_during_lair = _make_host({"hotbar4_item": "gumdrops"}, fail_on_lair_walk=True)
    with pytest.raises(RuntimeError, match="stopped in lair"):
        _exec_path(host, events)

    assert ("pressHotbarSlot", 4) in events
    assert night_during_lair == [False]
    assert host.canDetectNight is True


SEARCH = [("walk", "a", 1.5, "until"), ("walk", "w", 0.5, "until"), ("walk", "a", 0.5, "until"), ("walk", "s", 1.5, "until")]


@pytest.mark.parametrize("walks", [2, 3, 4])
def test_glue_dispenser_looks_for_gummy_bee_before_using_gumdrops(walks):
    host, events, _ = _make_host({"hotbar4_item": "gumdrops"}, touching=[False] * (walks - 1) + [True])
    _exec_path(host, events)

    approach = events[len(CANNON_PREFIX) + 1:]
    assert approach[:walks] == SEARCH[:walks]
    assert approach[walks:walks + 2] == [("sleep", 0.3), ("pressHotbarSlot", 4)]


@pytest.mark.parametrize("settings, closed", [
    ({"hotbar4_item": "gumdrops"}, []),
    ({}, [("toggleInventory", "close")]), # looking for Gumdrops opened the inventory
])
def test_glue_dispenser_keeps_gumdrops_when_gummy_bee_is_missed(settings, closed):
    host, events, night_during_lair = _make_host(settings, inventory_coords=(120, 340), touching=[False] * 4)
    _exec_path(host, events)

    after_search = events.index(SEARCH[-1]) + 1
    assert events[after_search - 4:after_search] == SEARCH
    assert events[after_search:] == closed + [("webhook", "Missed Gummy Bee, keeping the Gumdrops")]
    assert night_during_lair == []


def test_glue_dispenser_says_nothing_about_a_miss_when_stopped():
    host, events, _ = _make_host({"hotbar4_item": "gumdrops"}, touching=[False] * 4)
    _exec_path(host, events, stopped=True)

    assert events[-1] == SEARCH[-1]


MINT = (162, 254, 30)
BLUE = (165, 85, 35)


def _screen(monkeypatch, image, text="", stopped=False, multi=1):
    macro = screen.ScreenMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, multi=multi)
    macro.readBlueText = lambda: text
    monkeypatch.setattr(screen, "mssScreenshotNP", lambda x, y, w, h: image)
    monkeypatch.setattr(screen, "is_stopped", lambda: stopped)
    return macro


def _feed(color=None, top=395, bottom=415, background=(150, 131, 94), size=(480, 432), bar=339):
    width, height = size
    image = np.full((height, width, 4), 255, np.uint8)
    image[:, :, :3] = background
    if color:
        left = (width - bar) // 2
        image[top:bottom, left:left + bar, :3] = color
        image[top + 3:bottom, left + bar // 7:left + bar * 6 // 7:3, :3] = 10 # text, with letters that reach the bottom
    return image


@pytest.mark.parametrize("image, seen", [
    (_feed(MINT), True),
    (_feed(BLUE), False),
    (_feed(), False),
    (_feed(MINT, top=100, bottom=430), False), # something mint filling the corner
    (_feed(background=MINT), False),
    (_feed((228, 255, 92)), False), # the cyan ornaments beside Gummy Bee
])
def test_gummy_bee_message_is_found_by_its_mint_bar(monkeypatch, image, seen):
    assert _screen(monkeypatch, image).gummyBeeWantsGumdrops() is seen


def test_gummy_bee_message_is_found_below_mint_scenery(monkeypatch):
    image = _feed(MINT)
    image[200:203, 100:300, :3] = MINT
    assert _screen(monkeypatch, image).gummyBeeWantsGumdrops()


@pytest.mark.parametrize("size, bar, multi", [
    ((480, 432), 339, 1), # 1920x1080 on Windows
    ((640, 576), 339, 1),
    ((960, 864), 339, 1),
    ((1280, 576), 339, 1),
    ((720, 720), 698, 2), # 1440x900 on a Retina Mac
    ((300, 270), 280, 1),
])
def test_gummy_bee_message_is_the_same_width_in_every_window(monkeypatch, size, bar, multi):
    top = size[1] - 40 * multi
    assert _screen(monkeypatch, _feed(MINT, top, top + 20 * multi, size=size, bar=bar), multi=multi).gummyBeeWantsGumdrops()
    # half as wide is something else
    assert not _screen(monkeypatch, _feed(MINT, top, top + 20 * multi, size=size, bar=bar // 2), multi=multi).gummyBeeWantsGumdrops()


@pytest.mark.parametrize("image, text, stopped, touching", [
    (_feed(MINT), "", False, True),
    (_feed(), "the gummy bee wants 1 gumdrops", False, True),
    (_feed(), "+1 gumdrops (from sprout)", False, False),
    (_feed(), "+3 gumdrops (from gummy bee)", False, False),
    (_feed(), "only goo hotshots can hear gummy bee...", False, False),
    (_feed(MINT), "the gummy bee wants gumdrops", True, False),
])
def test_touching_gummy_bee(monkeypatch, image, text, stopped, touching):
    assert _screen(monkeypatch, image, text, stopped).touchingGummyBee(timeout=0) is touching
