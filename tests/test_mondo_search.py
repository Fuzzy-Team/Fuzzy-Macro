import math
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.controls.keyboard import keyboard
from modules.macro import mondo


def walked(tiles):
    """The tiles the real tileWait() covers when asked for this many."""
    return keyboard.tileWait(SimpleNamespace(_walkDistance=lambda studs, *args: studs), tiles) / 4


def search(monkeypatch, sprinkler=None, pauses=(), minute=5, stopAfter=None, seen=None, stall=None, texts=(), otherMob=False, keyTime=0):
    """The real mondoFight() with the health bar never on screen. Returns the result and what was walked.
    pauses are (leg number, seconds) pairs."""
    clock = SimpleNamespace(now=0.0, paused=0.0)
    position, reached, returns = [0.0, 0.0], [], []

    def walk(keys, tiles):
        x, y = ("d" in keys) - ("a" in keys), ("w" in keys) - ("s" in keys)
        length = math.hypot(x, y)
        position[0] += x / length * walked(tiles)
        position[1] += y / length * walked(tiles)
        # the first key goes down keyTime tiles of walking before the second
        position[0] += keyTime * (("d" == keys[0]) - ("a" == keys[0]))
        position[1] += keyTime * (("w" == keys[0]) - ("s" == keys[0]))
        reached.append(math.hypot(*position))
        clock.now += tiles / 7
        if stall and stall[0] == len(reached):
            clock.now += stall[1]
        paused = dict(pauses).get(len(reached), 0)
        clock.now += paused
        clock.paused += paused

    monkeypatch.setattr(mondo, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(mondo, "paused_seconds", lambda: clock.paused)
    monkeypatch.setattr(mondo, "is_stopped", lambda: stopAfter is not None and len(reached) >= stopAfter)
    monkeypatch.setattr(mondo, "mouse", MagicMock())
    monkeypatch.setattr(mondo, "datetime",
                        SimpleNamespace(now=lambda zone: datetime(2026, 1, 1, 12, minute, tzinfo=timezone.utc)))

    class Host(mondo.MondoMixin):
        robloxWindow = SimpleNamespace(mx=0, my=0, mw=1440, mh=900)
        keyboard = SimpleNamespace(multiTileWalk=walk)
        placeSprinkler = lambda self: True
        checkPauseAndWait = lambda self: False
        blueTextScreen = lambda self: None
        blueTextImageSearch = lambda self, name, screen=None: name in texts
        defeatNamesOtherMob = lambda self, mob, screen: otherMob
        mondoFrame = lambda self: None
        mondoHealthBar = lambda self, frame, withGreen: None
        mondoSprinkler = lambda self: seen.append(len(reached)) or sprinkler if seen is not None else sprinkler
        mondoGoTo = lambda self, *point: returns.append(len(reached))

    return Host().mondoFight(), clock.now - clock.paused, reached, returns


@pytest.mark.parametrize("sprinkler", [None, (100, 100)], ids=["no-sprinkler-on-screen", "sprinkler-on-screen"])
def test_the_search_stays_close_and_lasts_a_minute(monkeypatch, sprinkler):
    """The legs grew to 12 seconds a side, far enough to leave the field while Mondo was just out of view."""
    result, seconds, reached, returns = search(monkeypatch, sprinkler)

    assert result == "lost" and 60 < seconds < 65
    assert max(reached) < 5.7
    assert all(distance < 0.001 for distance in reached[7::8])  # each search ends where it began
    assert returns == (list(range(8, len(reached) + 1, 8)) if sprinkler else [])


@pytest.mark.parametrize("pauses", [[(3, 600)], [(leg, 30) for leg in range(3, 40, 3)]], ids=["one-long", "repeated"])
def test_only_paused_time_is_left_out_of_the_minute(monkeypatch, pauses):
    """Each resume started the minute again, so pausing often enough kept the search going."""
    result, seconds, _, _ = search(monkeypatch, pauses=pauses)
    assert result == "lost" and 60 < seconds < 65


@pytest.mark.parametrize("otherMob, expected", [(False, "defeated"), (True, "lost")])
def test_another_mobs_defeat_is_not_mondos(monkeypatch, otherMob, expected):
    result, *_ = search(monkeypatch, texts=("defeated", "mondo"), otherMob=otherMob)
    assert result == expected


def test_a_stop_on_the_last_leg_does_not_go_to_the_sprinkler(monkeypatch):
    seen = []
    result, _, reached, returns = search(monkeypatch, sprinkler=(100, 100), stopAfter=8, seen=seen)
    assert result == "stopped" and len(reached) == 8
    assert not seen and not returns


def test_late_keys_do_not_move_the_search(monkeypatch):
    """Each leg's first key is down before the walk is timed. The search drifted off the field at high speeds."""
    _, _, reached, _ = search(monkeypatch, keyTime=0.35)
    assert all(distance < 0.001 for distance in reached[7::8])
    assert max(reached) < 6.4


def test_a_pause_on_the_last_leg_keeps_the_walk_to_the_sprinkler(monkeypatch):
    _, _, _, returns = search(monkeypatch, sprinkler=(100, 100), pauses=[(8, 120)])
    assert returns[0] == 8


def test_no_sprinkler_walk_once_the_minute_is_up(monkeypatch):
    seen = []
    result, _, reached, returns = search(monkeypatch, sprinkler=(100, 100), seen=seen, stall=(8, 100))
    assert result == "lost" and len(reached) == 8
    assert not seen and not returns


def test_a_stop_partway_to_the_sprinkler_does_not_press_the_second_key(monkeypatch):
    pressed, stopped = [], []
    monkeypatch.setattr(mondo, "is_stopped", lambda: bool(stopped))
    host = mondo.MondoMixin()
    host.robloxWindow = SimpleNamespace(mw=1440, mh=900)
    host.keyboard = SimpleNamespace(keyDown=lambda key, *args: pressed.append(key), keyUp=lambda key, *args: None,
                                    tileWait=lambda tiles: stopped.append(True))
    host.mondoGoTo(1300, 500)  # far right and a little down: the straight part comes first
    assert pressed == ["d"]
