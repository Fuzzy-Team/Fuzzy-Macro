from pathlib import Path

ROUTE = Path(__file__).parents[1] / "paths/cannon_to_field/pepper.py"


class Keyboard:
    def __init__(self):
        self.steps = []

    def __getattr__(self, name):
        return lambda *args: self.steps.append((name,) + args)


class Macro:
    def __init__(self, beesmas):
        self.keyboard = Keyboard()
        self.beesmas = beesmas

    def beesmasOn(self):
        return self.beesmas

    def goSidewaysThroughGap(self):
        self.keyboard.steps.append(("gap",))


def steps(beesmas):
    macro = Macro(beesmas)
    exec(ROUTE.read_text(), {"sleep": lambda seconds: None}, {"self": macro})
    return macro.keyboard.steps


def test_only_beesmas_adds_a_hop_over_the_present():
    ledge = ("walk", "w", 4)
    hop = [("walk", "w", 2), ("keyDown", "w"), ("slowPress", "space"), ("keyUp", "w")]
    normal, beesmas = steps(False), steps(True)
    at = normal.index(ledge)
    assert beesmas == normal[:at] + hop + normal[at:]
