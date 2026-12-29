from pathlib import Path

ROUTE = Path(__file__).parents[1] / "paths/boss/tunnel_bear.py"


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


class Shot:
    def __init__(self, brightness, spread):
        self.brightness, self.spread = brightness, spread

    def __getitem__(self, key):
        return self

    def mean(self):
        return self.brightness

    def std(self):
        return self.spread


# The part of the 1920x1080 window at (100, 50) that shows the tunnel's far wall
WALL_AREA = (1549, 309, 192, 118)
GLIDE = [("keyDown", "d"), ("slowPress", "space"), ("slowPress", "space"), ("hold", 5), ("keyUp", "d")]


def run_route(walls, stopped=False, died=False):
    """Runs the route with one wall reading per try, returns the jumps, whether it glided and its result."""
    macro, shots = Macro(died), iter(walls)

    def capture(*area):
        assert area == WALL_AREA
        return Shot(*next(shots))

    names = {"sleep": lambda seconds: None, "mssScreenshotNP": capture, "is_stopped": lambda: stopped}
    namespace = {"self": macro}
    exec(ROUTE.read_text(), names, namespace)
    steps = macro.keyboard.steps
    assert macro.died == died
    return steps.count(("walk", "w", 0.6)), steps[-6:-1] == GLIDE, namespace["result"]


def test_jumps_again_until_inside_the_tunnel():
    inside, rock, bee_in_view = (160, 7), (55, 2), (170, 27)
    assert run_route([inside]) == (1, True, True)
    assert run_route([rock, bee_in_view, inside]) == (3, True, True)


def test_gives_up_without_gliding_after_five_misses():
    assert run_route([(55, 2)] * 5) == (5, False, False)


def test_stop_and_death_end_the_route_before_another_look_or_jump():
    assert run_route([], stopped=True) == (1, False, False)
    assert run_route([], died=True) == (1, False, False)
