from pathlib import Path

import pytest

from modules.macro import navigation
from modules.macro.navigation import NavigationMixin

PATHS = Path(__file__).parents[1] / "paths"


class Keyboard:
    def __init__(self):
        self.steps = []

    def __getattr__(self, name):
        return lambda *args: self.steps.append((name,) + args)


class Macro(NavigationMixin):
    def __init__(self):
        self.keyboard = Keyboard()

    def beesmasOn(self):
        return False

    def enableShiftLock(self):
        self.keyboard.steps.append(("shift lock", True))

    def disableShiftLock(self):
        self.keyboard.steps.append(("shift lock", False))

    def moveMouseToDefault(self):
        pass


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(navigation, "sleep", lambda seconds: None)


def steps(path):
    macro = Macro()
    exec((PATHS / f"{path}.py").read_text(), {"sleep": lambda seconds: None, "is_stopped": lambda: True}, {"self": macro})
    return macro.keyboard.steps


@pytest.mark.parametrize("path", [
    "cannon_to_field/pepper", "cannon_to_field/coconut", "collect/coconut_dispenser", "collect/extreme_memory_match", "quests/spirit bear",
])
def test_the_gap_is_jumped_sideways_with_shift_lock(path):
    route = steps(path)
    on, off = route.index(("shift lock", True)), route.index(("shift lock", False))
    assert route[on - 2:on] == [("slowPress", ",")] * 2
    assert route[on + 1:on + 3] == [("keyDown", "d"), ("keyDown", "space")]
    # The rest of the route needs the camera back where it was.
    assert route[on:off].count(("slowPress", ".")) == 2
    # Every route then walks up to the next ledge.
    assert route[off + 1] == ("walk", "w", 2)


def test_shift_lock_and_keys_are_released_when_the_gap_is_interrupted(monkeypatch):
    def stop(seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(navigation, "sleep", stop)
    macro = Macro()
    with pytest.raises(KeyboardInterrupt):
        macro.goSidewaysThroughGap()
    assert macro.keyboard.steps[-3:] == [("keyUp", "space"), ("keyUp", "d"), ("shift lock", False)]


def test_the_wind_shrine_jump_starts_away_from_its_wall():
    macro = Macro()
    macro.goToField = lambda field: None
    exec((PATHS / "collect/wind_shrine.py").read_text(), {"sleep": lambda seconds: None}, {"self": macro})
    route = macro.keyboard.steps
    jump = route.index(("slowPress", "space"))
    (_, back, away), (_, forward, distance) = route[jump - 1], route[jump + 1]
    assert (back, forward) == ("a", "d")
    assert away > 0
    assert distance - away == 12  # it still ends where the macro looks for the shrine
