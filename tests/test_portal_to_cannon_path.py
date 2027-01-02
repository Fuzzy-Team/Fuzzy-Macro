from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "paths" / "to_cannon" / "blueberry dispenser.py"


def test_goes_through_the_portal_and_faces_south_at_the_cannon():
    result, log = run(portal_after=2, cannon_after=3)
    assert result is True
    assert log.count("e") == 1
    assert log[-2:] == [".", "."]
    # two more steps onto the portal after the first one, three to the cannon
    assert log[:log.index("e")].count(("a", 1)) == 3
    assert log.count(("w", 1)) == 3


@pytest.mark.parametrize("portal_after, cannon_after", [(None, 0), (0, None)])
def test_gives_up_when_a_prompt_never_shows(portal_after, cannon_after):
    result, log = run(portal_after, cannon_after)
    assert result is False
    # the search for the missing prompt is bounded
    assert log.count(("a", 1) if portal_after is None else ("w", 1)) == (6 if portal_after is None else 8)
    assert "." not in log
    # the portal is only used when its prompt showed
    assert ("e" in log) == (portal_after is not None)


@pytest.mark.parametrize("steps, first", [(0, ("a", 6)), (2, ("a", 3.2)), (6, ("s", 2.4))])
def test_the_steps_collect_already_took_are_not_walked_again(steps, first):
    key, tiles = run(portal_after=0, cannon_after=0, steps=steps)[1][0]
    assert (key, round(tiles, 2)) == first


def test_stop_ends_the_walk_without_using_the_portal():
    result, log = run(portal_after=0, cannon_after=0, stopped=True)
    assert result is False
    assert "e" not in log


def run(portal_after, cannon_after, stopped=False, steps=0):
    """portal_after and cannon_after: single steps walked before that prompt shows, None for never."""
    log = []

    def shows(after, step):
        # single steps since the last longer walk
        count = 0
        for entry in reversed(log):
            if entry != step:
                break
            count += 1
        return after is not None and count >= after

    class Keyboard:
        def tileWalk(self, key, tiles):
            log.append((key, tiles))

        def press(self, key):
            log.append(key)

        slowPress = press

    class Macro:
        keyboard = Keyboard()
        collectSteps = steps

        def isBesideE(self, words):
            # the first single step is part of the approach
            return log.count("e") == 0 and shows(None if portal_after is None else portal_after + 1, ("a", 1))

        def isBesideEImage(self, name):
            return shows(cannon_after, ("w", 1))

    namespace = {"self": Macro(), "sleep": lambda seconds: None, "is_stopped": lambda: stopped}
    exec(PATH.read_text(encoding="utf-8"), namespace)
    return namespace["result"], log
