from pathlib import Path
from types import SimpleNamespace

import pytest

PATHS = Path(__file__).resolve().parents[1] / "paths"
ROUTES = sorted(path.stem for path in (PATHS / "field_to_hive").glob("*.py"))


def walks(route):
    keys = []

    class Keyboard:
        def walk(self, key, *args, **kwargs):
            keys.append(key)

        tileWalk = walk

        def multiWalk(self, held, *args, **kwargs):
            keys.append("".join(held))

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
    return keys


@pytest.mark.parametrize("route", ROUTES)
def test_the_walk_home_does_not_push_into_the_first_hive(route):
    """The player climbs some hive skins, so nothing may walk forward after the walk along the row to hive 1."""
    keys = walks(route)
    end = keys[len(keys) - keys[::-1].index("d"):]
    assert set(end) <= {"s", "a"}
