"""Regression tests for the Glue Dispenser path alignment and gumdrop use."""
from pathlib import Path
from types import SimpleNamespace

import pytest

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


def _make_host(settings=None, inventory_coords=None, fail_on_lair_walk=False):
    events = []
    night_during_lair = []

    def walk(key, duration, *args, **kwargs):
        events.append(("walk", key, duration))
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
        pressHotbarSlot=lambda slot: events.append(("pressHotbarSlot", slot)),
        findItemInInventory=lambda name: (events.append(("findItem", name)), inventory_coords)[1],
        useItemInInventory=lambda name, x, y: events.append(("useItem", name, x, y)),
    )
    return host, events, night_during_lair


def _exec_path(host, events):
    # Match NavigationMixin.runPath(), which runs path scripts with separate globals and locals.
    fake_time = SimpleNamespace(sleep=lambda secs: events.append(("sleep", secs)))
    exec(
        PATH.read_text(encoding="utf-8"),
        {"sleep": fake_time.sleep, "time": fake_time},
        {"self": host},
    )


def test_glue_dispenser_centers_on_gummy_bee_without_north_drift():
    host, events, night_during_lair = _make_host({"glue_dispenser_use_gumdrop_slot": True})
    _exec_path(host, events)

    assert events[:len(CANNON_PREFIX)] == CANNON_PREFIX
    assert events[len(CANNON_PREFIX):] == [
        ("walk", "w", 2.45),
        ("walk", "a", 1.5),
        ("sleep", 0.3),
        ("pressHotbarSlot", 2),
        ("sleep", 3.5),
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
        ("walk", "a", 1.5),
        ("sleep", 0.3),
        ("useItem", "gumdrops", 120, 340),
        ("sleep", 3.5),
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
