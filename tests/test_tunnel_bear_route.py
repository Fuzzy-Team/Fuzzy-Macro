import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

import modules.controls.sleep as sleepModule
from modules.screen import virtual_display  # noqa: F401

ROOT = Path(__file__).parents[1]
ROUTE = ROOT / "paths/boss/tunnel_bear.py"
# The part of the 1920x1080 window at (100, 50) that shows the tunnel's left wall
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
    def __init__(self, died=False, keyboard=None):
        self.keyboard = keyboard or Keyboard()
        self.robloxWindow = Window()
        self.died = False
        self.blueTextImageSearch = lambda name: died


def view(red, green, blue):
    """A part of the screen in one colour, in the BGRA order of a capture."""
    return np.full((500, 200, 4), (blue, green, red, 255), np.uint8)


# Colours measured in recordings and pictures of the route
INSIDE = view(152, 166, 167)
ROCK = view(45, 41, 42)
WHITE = view(255, 255, 255)
SNOW = view(225, 235, 240)
SHADED_SNOW = view(170, 172, 176)
SKY = view(106, 139, 158)
HEDGE = view(28, 94, 53)
BEE_IN_VIEW = INSIDE.copy()
BEE_IN_VIEW[:50] = view(240, 200, 60)[:50]
HALF_WALL = INSIDE.copy()
HALF_WALL[:250] = WHITE[:250]


def run_route(views, stopped=False, died=False, macro=None, sleep=lambda seconds: None):
    """Runs the route with these views of the wall, one per try, returns the steps and the route's result."""
    macro, views = macro or Macro(died), iter(views)

    def capture(*area):
        assert area == WALL_AREA
        return next(views)

    names = {"sleep": sleep, "mssScreenshotNP": capture, "is_stopped": lambda: stopped}
    namespace = {"self": macro}
    exec(ROUTE.read_text(), names, namespace)
    assert macro.died == died
    assert next(views, None) is None
    return getattr(macro.keyboard, "steps", None), namespace["result"]


def tries_in(steps):
    return steps.count(("walk", "w", 0.53))


def test_glides_once_inside_the_tunnel():
    steps, result = run_route([HEDGE, INSIDE])
    assert tries_in(steps) == 2 and result is True
    assert steps[-7:] == [("keyDown", "d")] + JUMPS + GLIDE


@pytest.mark.parametrize("wall", [ROCK, WHITE, SNOW, SHADED_SNOW, SKY, HEDGE, HALF_WALL])
def test_gives_up_after_three_misses(wall):
    steps, result = run_route([wall] * 3)
    assert tries_in(steps) == 3 and result is False
    assert ("keyDown", "d") not in steps


def test_a_bee_in_front_of_the_wall_still_counts_as_inside():
    assert run_route([BEE_IN_VIEW])[1] is True


def test_a_dimmer_tunnel_still_counts_as_inside():
    assert run_route([view(91, 100, 100)])[1] is True


def test_a_pause_between_the_glide_jumps_repeats_both(monkeypatch):
    readings = iter([0, 4, 4, 4])
    monkeypatch.setattr(sleepModule, "paused_seconds", lambda: next(readings))
    steps, _ = run_route([INSIDE])
    assert steps[-11:] == [("keyDown", "d")] + JUMPS + [("hold", 1)] + JUMPS + GLIDE


def test_stop_and_death_end_the_route_before_another_look_or_jump():
    for ending in ({"stopped": True}, {"died": True}):
        steps, result = run_route([], **ending)
        assert tries_in(steps) == 1 and result is False
        assert ("keyDown", "d") not in steps


def fly(monkeypatch, speed, system="darwin"):
    """Runs one try with the real keyboard code on a clock that only moves when it sleeps.
    Returns how long after Space each jump starts to move, and how far it goes, in studs."""
    now, events = [0], []

    def sleep(seconds):
        if seconds > 0:
            now[0] += seconds + 0.001

    def send(key, down, _pause=True):
        events.append((key, down, now[0]))
        # Only pyautogui waits after each event, keyboard.py adds its own wait on Windows
        sleep((0.01 if system == "darwin" else 0) + (0.1 if _pause else 0))

    backend = ModuleType("backend")
    backend.PAUSE = 0.1
    backend.keyDown = lambda key, _pause=True: send(key, True, _pause)
    backend.keyUp = lambda key, _pause=True: send(key, False, _pause)
    for name in ("pyautogui", "pydirectinput"):
        monkeypatch.setitem(sys.modules, name, backend)
    monkeypatch.setitem(sys.modules, "modules.misc.appManager",
                        SimpleNamespace(robloxWindowGone=lambda: False, robloxTakesText=lambda: True, useSessionEventTap=lambda: None))
    monkeypatch.setattr(sys, "platform", system)
    spec = importlib.util.spec_from_file_location("keyboard_under_test", ROOT / "src/modules/controls/keyboard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    clock = SimpleNamespace(sleep=sleep, time=lambda: now[0], perf_counter=lambda: now[0], monotonic=lambda: now[0])
    monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(module, "check_run_state", lambda: (False, False))
    monkeypatch.setattr(module, "is_stopped", lambda: False)
    keyboard = module.keyboard(speed, False, SimpleNamespace(getHaste=lambda: speed))
    run_route([INSIDE], macro=Macro(keyboard=keyboard), sleep=sleep)

    flights = []
    for i, (key, down, start) in enumerate(events):
        if key == "space" and down and len(flights) < 2:
            pressed, released = [event for event in events[i + 1:] if event[0] in "wa"][:2]
            assert pressed[:2] == (released[0], True) and not released[1]
            flights.append((released[0], pressed[2] - start, (released[2] - pressed[2]) * speed))
    return flights


@pytest.mark.parametrize("system", ["darwin", "win32"])
@pytest.mark.parametrize("speed", [28, 29, 36.68, 47.68, 58.69])
def test_every_movespeed_flies_the_same_jumps(monkeypatch, speed, system):
    if system == "win32" and sys.platform != "win32":
        import ctypes
        monkeypatch.setattr(ctypes, "windll", None, raising=False)
    onto, into = fly(monkeypatch, speed, system)
    # In the game it gets onto the ledge when it starts to move at most 0.18 s after the jump
    assert onto == ("w", pytest.approx(0.13, abs=0.05), pytest.approx(0.53 * 28, abs=1.3))
    assert into == ("a", pytest.approx(0.27, abs=0.04), pytest.approx(0.23 * 28, abs=1.3))
