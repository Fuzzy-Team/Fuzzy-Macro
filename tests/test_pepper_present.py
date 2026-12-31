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

    def enableShiftLock(self):
        self.keyboard.steps.append(("shift lock", True))

    def disableShiftLock(self):
        self.keyboard.steps.append(("shift lock", False))

    def moveMouseToDefault(self):
        pass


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


def test_the_gap_is_jumped_sideways_with_shift_lock():
    route = steps(False)
    on, off = route.index(("shift lock", True)), route.index(("shift lock", False))
    jump = route.index(("keyDown", "space", False))
    assert on < jump < off and ("keyDown", "d", False) in route[on:jump]
    assert route[on:jump].count(("press", ",")) == 2
    # The rest of the route needs the camera back where it was.
    assert route[off + 1:off + 3] == [("press", ".")] * 2
