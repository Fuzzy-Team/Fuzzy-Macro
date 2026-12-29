from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "paths" / "quests" / "panda bear.py"


@pytest.mark.parametrize("prompt_after, expected", [
    (0, []),
    (2, ["d"] * 2),
    (8, ["d"] * 6 + ["s"] * 2),
    (None, ["d"] * 6 + ["s"] * 5),
])
def test_stops_walking_once_the_prompt_shows(prompt_after, expected):
    walks = []

    class Keyboard:
        def tileWalk(self, key, tiles):
            walks.append((key, tiles))

        def keyDown(self, key):
            pass

        keyUp = slowPress = keyDown

    class Macro:
        keyboard = Keyboard()

        def runPath(self, name):
            pass

        def isBesideE(self, words):
            return len(walks) - 2 == prompt_after

    exec(PATH.read_text(encoding="utf-8"), {"self": Macro(), "sleep": lambda seconds: None})

    # the walks into the platform and past the leaderboard post come first
    assert walks[:2] == [("d", 14), ("s", 6)]
    assert walks[2:] == [(key, 1) for key in expected]
