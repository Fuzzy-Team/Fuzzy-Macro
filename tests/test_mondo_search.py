import math
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.macro import mondo


def search(monkeypatch, sprinkler=None, paused=0, minute=5):
    """The real mondoFight() with the health bar never on screen. Returns the result and what was walked."""
    clock = SimpleNamespace(now=0.0, paused=0.0)
    position, reached, returns = [0.0, 0.0], [], []

    def walk(keys, tiles):
        x, y = ("d" in keys) - ("a" in keys), ("w" in keys) - ("s" in keys)
        length = math.hypot(x, y)
        position[0] += x / length * tiles
        position[1] += y / length * tiles
        reached.append(math.hypot(*position))
        clock.now += tiles / 7
        if paused and len(reached) == 3:
            clock.now += paused
            clock.paused += paused

    monkeypatch.setattr(mondo, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(mondo, "paused_seconds", lambda: clock.paused)
    monkeypatch.setattr(mondo, "is_stopped", lambda: False)
    monkeypatch.setattr(mondo, "mouse", MagicMock())
    monkeypatch.setattr(mondo, "datetime",
                        SimpleNamespace(now=lambda zone: datetime(2026, 1, 1, 12, minute, tzinfo=timezone.utc)))

    class Host(mondo.MondoMixin):
        robloxWindow = SimpleNamespace(mx=0, my=0, mw=1440, mh=900)
        keyboard = SimpleNamespace(multiTileWalk=walk)
        placeSprinkler = lambda self: True
        checkPauseAndWait = lambda self: False
        blueTextScreen = lambda self: None
        blueTextImageSearch = lambda self, name, screen=None: False
        mondoFrame = lambda self: None
        mondoHealthBar = lambda self, frame, withGreen: None
        mondoSprinkler = lambda self: sprinkler
        mondoGoTo = lambda self, *point: returns.append(len(reached))

    return Host().mondoFight(), clock.now - clock.paused, reached, returns


@pytest.mark.parametrize("sprinkler", [None, (100, 100)], ids=["no-sprinkler-on-screen", "sprinkler-on-screen"])
def test_the_search_stays_close_and_lasts_a_minute(monkeypatch, sprinkler):
    """The legs grew to 12 seconds a side, far enough to leave the field while Mondo was just out of view."""
    result, seconds, reached, returns = search(monkeypatch, sprinkler)

    assert result == "lost" and 60 < seconds < 65
    assert max(reached) < 5.7
    assert all(distance < 0.01 for distance in reached[4::5])  # each search ends where it began
    assert returns == (list(range(5, len(reached) + 1, 5)) if sprinkler else [])


def test_a_pause_does_not_count_as_time_without_the_bar(monkeypatch):
    result, seconds, _, _ = search(monkeypatch, paused=600)
    assert result == "lost" and 60 < seconds < 65
