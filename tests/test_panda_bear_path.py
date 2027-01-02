from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "paths" / "quests" / "panda bear.py"


@pytest.mark.parametrize("prompt_after, expected", [
    (0, []),
    (2, ["s"] * 2),
    (8, ["s"] * 3 + ["d", "d", "s"] + ["d"] * 2),
    (None, ["s"] * 3 + ["d", "d", "s"] * 2 + ["d"] * 3 + ["s"] * 2),
])
def test_stops_walking_once_the_prompt_shows(prompt_after, expected):
    assert approach(prompt_after=prompt_after) == (expected, len(expected) + (prompt_after is not None))


def test_stop_during_a_prompt_check_ends_the_approach():
    assert approach(stop_after=2) == (["s"] * 2, 3)


def approach(prompt_after=None, stop_after=None):
    walks = []
    hops = []
    scans = []

    class Keyboard:
        def tileWalk(self, key, tiles):
            walks.append((key, tiles))

        def keyDown(self, key):
            hops.append(len(walks))

        def slowPress(self, key):
            pass

        keyUp = slowPress

    class Macro:
        keyboard = Keyboard()

        def runPath(self, name):
            pass

        def isBesideE(self, words):
            scans.append(words)
            return len(walks) - 2 == prompt_after

    exec(PATH.read_text(encoding="utf-8"), {
        "self": Macro(),
        "sleep": lambda seconds: None,
        # Stop is pressed while the prompt is being read
        "is_stopped": lambda: stop_after is not None and len(scans) > stop_after,
    })

    # the walks to the platform and past the leaderboard come before the hops: its support blocks the way south behind it
    assert walks[:2] == [("d", 14), ("s", 6)]
    assert hops == [2, 2]
    assert all(tiles == 1 for _, tiles in walks[2:])
    return [key for key, _ in walks[2:]], len(scans)
