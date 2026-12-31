import types
import weakref

import pytest

from modules.controls.sleep import INTERRUPT_SKIP, InterruptRequested
from modules.macro import gather
from test_ai_gather_return import _make_walk_to_hive_harness


def walk_home(monkeypatch, tmp_path, hiveSide):
    """The real walkToHive(), with Make Honey showing only while the given key is held (None: never)."""
    walk, _, keyboard = _make_walk_to_hive_harness(pattern="e_lol", turn="none", monkeypatch=monkeypatch)
    clock = types.SimpleNamespace(now=0.0)

    def now():
        clock.now += 1
        return clock.now

    swept, distances = [], []

    keyboard.keyDown, keyboard.keyUp = lambda key, *args: swept.append(key), lambda key, *args: None
    keyboard.tileWalk = lambda key, tiles: None
    keyboard.tileWait = lambda tiles, until=None: distances.append(tiles) or until()
    owner = walk.__globals__["self"]
    owner.runPath = lambda path: None
    owner.checkPauseAndWait = lambda: False
    owner.isBesideEImage = lambda name: swept[-1:] == [hiveSide]  # still there once the key is up
    owner.noteHiveSeen = lambda: None
    owner.raiseIfInterrupted = lambda: None
    owner.hiveSlotTiles, owner.sweptTiles = 9.75, distances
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
    assert walk.__globals__["self"].sweptTiles == ([6 * 9.75] if missed else [])


@pytest.mark.parametrize("hiveSide, nudge", [("a", "d"), ("d", "a")])
def test_an_overrun_is_nudged_back_the_way_the_sweep_came(monkeypatch, tmp_path, hiveSide, nudge):
    walk, swept, _ = walk_home(monkeypatch, tmp_path, hiveSide)
    owner, nudges, converts = walk.__globals__["self"], [], [False, True]
    owner.keyboard.walk = lambda key, seconds: nudges.append(key)
    owner.convert = lambda **kwargs: converts.pop(0)

    assert walk() is True
    assert nudges == [nudge]


@pytest.mark.parametrize("hiveSide, sweeps, nudge", [("a", ["a"], "d"), ("d", ["a", "d"], "a")])
def test_a_prompt_seen_and_then_overrun_is_nudged_back_to(monkeypatch, tmp_path, hiveSide, sweeps, nudge):
    """An overrun on the left must not start the long sweep right, which would pass the hive again."""
    walk, swept, saved = walk_home(monkeypatch, tmp_path, hiveSide)
    owner, nudges, converts, sightings = walk.__globals__["self"], [], [False, True], [True]
    owner.isBesideEImage = lambda name: swept[-1:] == [hiveSide] and bool(sightings) and sightings.pop()
    owner.keyboard.walk = lambda key, seconds: nudges.append(key)
    owner.convert = lambda **kwargs: converts.pop(0)

    assert walk() is True
    assert swept == sweeps and nudges == [nudge]
    assert bool(saved) is (hiveSide == "d")


@pytest.mark.parametrize("during, sweeps", [("screenshot", []), ("webhook", ["a"])])
def test_no_key_is_pressed_after_a_stop(monkeypatch, tmp_path, during, sweeps):
    walk, swept, _ = walk_home(monkeypatch, tmp_path, None)
    owner, stopped = walk.__globals__["self"], []
    walk.__globals__["is_stopped"] = lambda: bool(stopped)
    if during == "screenshot":
        walk.__globals__["mssScreenshot"] = lambda *args, **kwargs: stopped.append(True)
    else:
        owner.logger.webhook = lambda title, message, *args, **kwargs: "sweeping" in message and stopped.append(True)

    assert walk() is False
    assert swept == sweeps


def test_a_stop_during_the_last_look_left_reports_no_missed_hive(monkeypatch, tmp_path):
    walk, swept, saved = walk_home(monkeypatch, tmp_path, None)
    owner, released, stopped, messages = walk.__globals__["self"], [], [], []
    walk.__globals__["is_stopped"] = lambda: bool(stopped)
    owner.keyboard.keyUp = lambda key, *args: released.append(key)
    owner.isBesideEImage = lambda name: released and stopped.append(True)
    owner.logger.webhook = lambda title, message, *args, **kwargs: messages.append(message)

    assert walk() is False
    assert swept == ["a"] and saved == []
    assert not any("sweeping" in message for message in messages)


@pytest.mark.parametrize("hiveSide", ["a", "d"])
def test_the_screenshot_is_dropped_before_converting(monkeypatch, tmp_path, hiveSide):
    walk, _, _ = walk_home(monkeypatch, tmp_path, hiveSide)
    images, held = [], []

    class Image:
        def save(self, path):
            pass

    def screenshot(*args, **kwargs):
        image = Image()
        images.append(weakref.ref(image))
        return image

    walk.__globals__["mssScreenshot"] = screenshot
    walk.__globals__["self"].convert = lambda **kwargs: held.append(images[0]() is not None) or True

    assert walk() is True
    assert held == [False]


@pytest.mark.parametrize("during", ["screenshot", "webhook"])
def test_no_key_is_pressed_while_paused(monkeypatch, tmp_path, during):
    walk, _, _ = walk_home(monkeypatch, tmp_path, None)
    owner, paused, pressedWhilePaused = walk.__globals__["self"], [], []
    owner.keyboard.keyDown = lambda key, *args: paused and pressedWhilePaused.append(key)
    owner.checkPauseAndWait = lambda: paused.clear()  # waits until resumed
    if during == "screenshot":
        walk.__globals__["mssScreenshot"] = lambda *args, **kwargs: paused.append(True)
    else:
        owner.logger.webhook = lambda title, message, *args, **kwargs: "sweeping" in message and paused.append(True)

    walk(convertAtHive=False)
    assert pressedWhilePaused == []


def test_a_skip_ends_the_sweep_right(monkeypatch, tmp_path):
    walk, swept, _ = walk_home(monkeypatch, tmp_path, None)
    owner, released = walk.__globals__["self"], []
    owner.keyboard.keyUp = lambda key, *args: released.append(key)

    def skip():
        if swept[-1:] == ["d"]:
            raise InterruptRequested(INTERRUPT_SKIP)

    owner.raiseIfInterrupted = skip
    with pytest.raises(InterruptRequested):
        walk()
    assert released == ["a", "d"]

def test_return_in_front_of_the_pads_moves_toward_them_before_reversing(monkeypatch, tmp_path):
    walk, swept, _ = walk_home(monkeypatch, tmp_path, None)
    owner = walk.__globals__["self"]
    moves = []
    owner.keyboard.tileWalk = lambda key, tiles: moves.append((key, tiles))
    owner.isBesideEImage = lambda name: moves == [("w", 1.7)] and swept[-1:] == ["d"]
    assert walk(convertAtHive=False)
    assert swept == ["a", "d"]
