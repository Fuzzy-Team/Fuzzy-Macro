from pathlib import Path
from types import SimpleNamespace

import pytest

PATHS = Path(__file__).resolve().parents[1] / "paths"
# Rose still lines up against hive 1: without that step it missed the hive 10 times out of 10 in the game
ROUTES = sorted(path.stem for path in (PATHS / "field_to_hive").glob("*.py") if path.stem != "rose")


def walks(route):
    steps = []

    class Keyboard:
        def walk(self, key, amount, *args, **kwargs):
            steps.append((key, amount))

        tileWalk = walk

        def multiWalk(self, held, amount, *args, **kwargs):
            steps.append(("".join(held), amount))

        multiTileWalk = multiWalk

        def press(self, *args, **kwargs):
            pass

        slowPress = keyDown = keyUp = press

    def runPath(name):
        clock = SimpleNamespace(sleep=lambda seconds: None)
        exec((PATHS / f"{name}.py").read_text(encoding="utf-8"),
             {"self": macro, "time": clock, "sleep": clock.sleep, "ws": 28, "is_stopped": lambda: False})

    macro = SimpleNamespace(keyboard=Keyboard(), runPath=runPath, setdat={})
    runPath(f"field_to_hive/{route}")
    return steps


@pytest.mark.parametrize("route", ROUTES)
def test_the_walk_home_does_not_push_into_the_first_hive(route):
    """The player climbs some hive skins, so nothing may walk forward after the walk along the row to hive 1."""
    steps = walks(route)
    # a shorter walk right is only a correction after reaching hive 1
    along_row = max(i for i, (key, amount) in enumerate(steps) if key == "d" and amount >= 1)
    assert {key for key, amount in steps[along_row + 1:]} <= {"s", "a"}
