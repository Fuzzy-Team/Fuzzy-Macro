from pathlib import Path

ROUTE = Path(__file__).parents[1] / "paths/boss/tunnel_bear.py"


class Keyboard:
    def __init__(self):
        self.steps = []

    def __getattr__(self, name):
        return lambda *args: self.steps.append((name,) + args)


class Window:
    mx, my, mw, mh = 0, 0, 1920, 1080


class Macro:
    def __init__(self):
        self.keyboard = Keyboard()
        self.robloxWindow = Window()


class Shot:
    def __init__(self, brightness, spread):
        self.brightness, self.spread = brightness, spread

    def __getitem__(self, key):
        return self

    def mean(self):
        return self.brightness

    def std(self):
        return self.spread


def jumps(walls):
    macro, shots = Macro(), iter(walls)
    names = {"sleep": lambda seconds: None, "mssScreenshotNP": lambda *area: Shot(*next(shots))}
    exec(ROUTE.read_text(), names, {"self": macro})
    assert macro.keyboard.steps[-5:-1] == [
        ("keyDown", "d"), ("slowPress", "space"), ("slowPress", "space"), ("keyUp", "d"),
    ]
    return macro.keyboard.steps.count(("walk", "w", 0.6))


def test_jumps_again_until_inside_the_tunnel():
    inside, rock, bee_in_view = (160, 7), (55, 2), (170, 27)
    assert jumps([inside]) == 1
    assert jumps([rock, bee_in_view, inside]) == 3


def test_stops_jumping_after_five_misses():
    assert jumps([(55, 2)] * 5) == 5
