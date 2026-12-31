from pathlib import Path

import numpy as np
import pytest

import modules.controls.sleep as sleepModule

ROUTE = Path(__file__).parents[1] / "paths/boss/tunnel_bear.py"
# The part of the 1920x1080 window at (100, 50) that the tunnel's left wall fills
WALL_AREA = (580, 309, 192, 507)
JUMPS = [("press", "space", 0.08), ("hold", 0.22), ("press", "space", 0.08)]
GLIDE = [("hold", 5), ("keyUp", "d"), ("walk", "s", 0.5)]


class Keyboard:
    def __init__(self):
        self.steps = []

    def __getattr__(self, name):
        return lambda *args: self.steps.append((name,) + args)


class Window:
    mx, my, mw, mh = 100, 50, 1920, 1080


class Macro:
    def __init__(self, died):
        self.keyboard = Keyboard()
        self.robloxWindow = Window()
        self.died = False
        self.blueTextImageSearch = lambda name: died


def view(red, green, blue):
    """A screen strip of one colour, in the BGRA order of a capture."""
    return np.full((507, 192, 4), (blue, green, red, 255), np.uint8)


# Colours measured in recordings of the route
INSIDE = view(152, 166, 167)
ROCK = view(45, 41, 42)
WHITE = view(255, 255, 255)
SNOW = view(225, 235, 240)
SHADED_SNOW = view(170, 172, 176)
SKY = view(106, 139, 158)
HEDGE = view(28, 94, 53)
BEE_IN_VIEW = INSIDE.copy()
BEE_IN_VIEW[:250] = view(240, 200, 60)[:250]


def run_route(views, stopped=False, died=False):
    """Runs the route with one view per try, returns the jump distances, the steps and the route's result."""
    macro, shots = Macro(died), iter(views)

    def capture(*area):
        assert area == WALL_AREA
        return next(shots)

    names = {"sleep": lambda seconds: None, "mssScreenshotNP": capture, "is_stopped": lambda: stopped}
    namespace = {"self": macro}
    exec(ROUTE.read_text(), names, namespace)
    assert macro.died == died
    steps = macro.keyboard.steps
    return [step[2] for step in steps if step[:2] == ("walk", "w")], steps, namespace["result"]


def test_glides_once_inside_the_tunnel():
    hops, steps, result = run_route([ROCK, INSIDE])
    assert len(hops) == 2 and result is True
    assert steps[-7:] == [("keyDown", "d")] + JUMPS + GLIDE


def test_holds_left_through_the_jump_over_the_wall():
    _, steps, _ = run_route([INSIDE])
    jump = max(i for i, step in enumerate(steps) if step == ("press", "space"))
    assert steps[jump + 1] == ("walk", "a", 2.5)


@pytest.mark.parametrize("outside", [ROCK, WHITE, SNOW, SHADED_SNOW, SKY, HEDGE, BEE_IN_VIEW])
def test_tries_five_distances_and_never_glides_outside(outside):
    hops, steps, result = run_route([outside] * 5)
    assert len(set(hops)) == 5
    assert ("keyDown", "d") not in steps
    assert result is False


def test_a_dimmer_tunnel_still_counts_as_inside():
    assert run_route([view(91, 100, 100)])[2] is True


def test_a_pause_between_the_glide_jumps_repeats_both(monkeypatch):
    readings = iter([0, 4, 4, 4])
    monkeypatch.setattr(sleepModule, "paused_seconds", lambda: next(readings))
    _, steps, _ = run_route([INSIDE])
    assert steps[-11:] == [("keyDown", "d")] + JUMPS + [("hold", 1)] + JUMPS + GLIDE


def test_stop_and_death_end_the_route_before_another_look_or_jump():
    for ending in ({"stopped": True}, {"died": True}):
        hops, steps, result = run_route([], **ending)
        assert len(hops) == 1 and result is False
        assert ("keyDown", "d") not in steps
