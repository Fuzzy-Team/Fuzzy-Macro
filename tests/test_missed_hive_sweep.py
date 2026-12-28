import types

import pytest

from modules.macro import gather
from test_ai_gather_return import _make_walk_to_hive_harness


def walk_home(monkeypatch, tmp_path, hiveSide):
    """The real walkToHive(), with Make Honey showing only while the given key is held (None: never)."""
    walk, _, keyboard = _make_walk_to_hive_harness(pattern="e_lol", turn="none", monkeypatch=monkeypatch)
    clock = types.SimpleNamespace(now=0.0)

    def now():
        clock.now += 1
        return clock.now

    swept = []

    keyboard.keyDown, keyboard.keyUp = lambda key, *args: swept.append(key), lambda key, *args: None
    owner = walk.__globals__["self"]
    owner.runPath = lambda path: None
    owner.checkPauseAndWait = lambda: False
    owner.isBesideEImage = lambda name: swept[-1:] == [hiveSide]  # still there once the key is up
    owner.noteHiveSeen = lambda: None
    owner.robloxWindow = types.SimpleNamespace(mx=0, my=0, mw=100, mh=80)
    owner.reset = lambda **kwargs: swept.append("reset") or True
    shot = types.SimpleNamespace(save=lambda path: saved.append(path))
    saved = []
    walk.__globals__.update(time=types.SimpleNamespace(time=now, sleep=lambda seconds: None),
                            mssScreenshot=lambda *args, **kwargs: shot,
                            settingsManager=types.SimpleNamespace(getUserDataPath=lambda name: str(tmp_path / name)))
    return walk, swept, saved


@pytest.mark.parametrize("hiveSide, sweeps, missed", [("a", ["a"], False), ("d", ["a", "d"], True), (None, ["a", "d", "reset"], True)],
                         ids=["left", "right", "neither"])
def test_a_missed_hive_is_swept_for_on_both_sides_before_resetting(monkeypatch, tmp_path, hiveSide, sweeps, missed):
    walk, swept, saved = walk_home(monkeypatch, tmp_path, hiveSide)

    assert walk(convertAtHive=False) is (hiveSide is not None)
    assert swept == sweeps
    assert saved == ([str(tmp_path / "missed_walk_home_pine tree.png")] if missed else [])


@pytest.mark.parametrize("hiveSide, nudge", [("a", "d"), ("d", "a")])
def test_an_overrun_is_nudged_back_the_way_the_sweep_came(monkeypatch, tmp_path, hiveSide, nudge):
    walk, swept, _ = walk_home(monkeypatch, tmp_path, hiveSide)
    owner, nudges, converts = walk.__globals__["self"], [], [False, True]
    owner.keyboard.walk = lambda key, seconds: nudges.append(key)
    owner.convert = lambda **kwargs: converts.pop(0)

    assert walk() is True
    assert nudges == [nudge]
