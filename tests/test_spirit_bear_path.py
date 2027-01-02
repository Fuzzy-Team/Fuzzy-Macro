"""Regression tests for the Spirit Bear quest path's final ledge hops."""
from pathlib import Path
from types import SimpleNamespace


PATH_FILE = Path(__file__).resolve().parents[1] / "paths" / "quests" / "spirit bear.py"


def _run_spirit_bear_path(prompt_after=None, stop_before=None, stop_during_check=None):
    events = []
    checks = [0]
    stopped = [False]

    class FakeKeyboard:
        def press(self, key, delay=0.02):
            events.append(("press", key, delay))

        def slowPress(self, key):
            events.append(("slowPress", key))

        def keyDown(self, key):
            events.append(("keyDown", key))

        def keyUp(self, key):
            events.append(("keyUp", key))

        def walk(self, key, seconds):
            events.append(("walk", key, seconds))

        def tileWalk(self, key, tiles):
            events.append(("tileWalk", key, tiles))

    def is_beside_e(words):
        checks[0] += 1
        events.append(("isBesideE", tuple(words)))
        if stop_during_check is not None and checks[0] >= stop_during_check:
            stopped[0] = True
        return prompt_after is not None and checks[0] > prompt_after

    def is_stopped():
        if stop_before is not None and checks[0] >= stop_before:
            stopped[0] = True
        return stopped[0]

    owner = SimpleNamespace(keyboard=FakeKeyboard(), isBesideE=is_beside_e,
                            goSidewaysThroughGap=lambda: events.append(("gap",)))
    namespace = {
        "self": owner,
        "sleep": lambda seconds: events.append(("sleep", seconds)),
        "is_stopped": is_stopped,
    }
    exec(compile(PATH_FILE.read_text(encoding="utf-8"), str(PATH_FILE), "exec"), namespace)
    return events


def _ledge_events(events):
    first_check = next((i for i, ev in enumerate(events) if ev[0] == "isBesideE"), len(events))
    return events[first_check:]


def test_spirit_bear_hops_use_haste_compensated_tile_walk_and_stop_on_prompt():
    events = _run_spirit_bear_path(prompt_after=3)
    ledge = _ledge_events(events)

    # Never uses uncompensated keyDown("d") + sleep during the ledge search
    assert not any(ev == ("keyDown", "d") for ev in ledge)
    expected_hop = [
        ("isBesideE", ("talk", "spirit")),
        ("press", "space", 0.08),
        ("tileWalk", "d", 1.5),
        ("sleep", 0.55),
    ]
    assert ledge == expected_hop * 3 + [("isBesideE", ("talk", "spirit"))]


def test_spirit_bear_hops_break_immediately_when_prompt_already_visible():
    events = _run_spirit_bear_path(prompt_after=0)
    assert _ledge_events(events) == [("isBesideE", ("talk", "spirit"))]


def test_spirit_bear_hops_cap_at_24_iterations():
    events = _run_spirit_bear_path(prompt_after=None)
    tile_walks = [ev for ev in _ledge_events(events) if ev[0] == "tileWalk"]
    assert len(tile_walks) == 24


def test_spirit_bear_hops_stop_before_and_during_is_beside_e():
    # Stopped before the loop enters: never calls isBesideE or tileWalk
    events = _run_spirit_bear_path(stop_before=0)
    assert _ledge_events(events) == []
    assert not any(ev[0] == "tileWalk" for ev in events)

    # Stopped during the 2nd isBesideE OCR check: does not emit a 2nd hop after stop
    events = _run_spirit_bear_path(stop_during_check=2)
    ledge = _ledge_events(events)
    tile_walks = [ev for ev in ledge if ev[0] == "tileWalk"]
    assert len(tile_walks) == 1
    assert ledge[-1] == ("isBesideE", ("talk", "spirit"))
