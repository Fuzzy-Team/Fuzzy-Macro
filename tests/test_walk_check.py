import json
import threading
import types

import numpy as np
import pytest

pytest.importorskip("mss")
pytest.importorskip("pyautogui")

from modules.controls import keyboard as keyboardModule
from modules.misc import settingsManager
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS
from modules.submacros import walk_check
from modules.submacros.walk_check import WalkBlocked, WalkCheck

STILL = np.zeros((36, 64), np.uint8)


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(walk_check, "POLL_SECONDS", 1000)  # the tests look by hand
    monkeypatch.setattr(walk_check, "is_paused", lambda: False)
    monkeypatch.setattr(keyboardModule, "_held", ["w"])
    monkeypatch.setattr(keyboardModule, "walkCheck", None)
    return tmp_path / walk_check.FILENAME


def walk(check, still, moving=0, amount=88):
    """One held step that moves for some seconds, then stands still. Looks every 0.25s."""
    check.begin(amount)
    now = check.clock = getattr(check, "clock", 0) + 100
    shades = [100 * (i % 2) for i in range(int(moving * 4))] + [0] * (int(still * 4) + 2)
    for i, shade in enumerate(shades):
        check._look = lambda: STILL + np.uint8(shade)
        check.look(now + i * 0.25)
        check.check()


def learn(times, still=1, **kwargs):
    for _ in range(times):
        with WalkCheck("field_to_hive/rose", None) as check:
            walk(check, still, **kwargs)
        check.arrived()


def saved(path):
    return json.loads(path.read_text())["routes"]["field_to_hive/rose"]


def test_off_by_default():
    assert DEFAULT_GENERAL_SETTINGS["blocked_walk_check"] is False


def test_nothing_stops_before_two_walks_arrived():
    learn(1)
    with WalkCheck("field_to_hive/rose", None) as check:
        walk(check, 30)


def test_stands_still_much_longer_than_usual(setup):
    learn(2, still=2)
    with WalkCheck("field_to_hive/rose", None) as check:
        walk(check, 5)  # 2 * 1.5 + 2.5 = 5.5
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            walk(check, 6.5)
    assert keyboardModule.walkCheck is None
    assert saved(setup)["stops"] == 1


def test_a_long_press_into_a_wall_is_learned():
    learn(2, still=8)
    with WalkCheck("field_to_hive/rose", None) as check:
        walk(check, 12)


def test_moving_restarts_the_count():
    learn(2, still=0)
    with WalkCheck("field_to_hive/rose", None) as check:
        check.begin(88)
        for i in range(80):  # still for 2s, then one change
            check._look = lambda: STILL + np.uint8(100 if i // 8 % 2 else 0)
            check.look(i * 0.25)
            check.check()


def test_a_step_that_was_never_walked_does_not_stop():
    learn(2)
    with WalkCheck("field_to_hive/rose", None) as check:
        walk(check, 30, amount=40)


def test_two_stops_in_a_row_let_the_next_walk_finish(setup):
    learn(2)
    for _ in range(2):
        with pytest.raises(WalkBlocked):
            with WalkCheck("field_to_hive/rose", None) as check:
                walk(check, 20)
    with WalkCheck("field_to_hive/rose", None) as check:
        walk(check, 20)
    check.arrived()
    assert saved(setup)["stops"] == 0
    assert max(saved(setup)["steps"]["w:88.0"]) >= 20


def test_a_pause_is_not_standing_still(monkeypatch):
    learn(2)
    with WalkCheck("field_to_hive/rose", None) as check:
        check.begin(88)
        check._look = lambda: STILL
        for i in range(12):
            check.look(i * 0.25)
        monkeypatch.setattr(walk_check, "is_paused", lambda: True)
        check.look(3)
        monkeypatch.setattr(walk_check, "is_paused", lambda: False)
        check.look(60)
        check.look(61)
        check.check()


def test_only_the_walking_thread_is_stopped():
    learn(2)
    with WalkCheck("field_to_hive/rose", None) as check:
        check._stuckFor = 9.0
        errors = []

        def other():
            try:
                keyboardModule._holdFor(0)
            except WalkBlocked as error:
                errors.append(error)
        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
        assert not errors
        with pytest.raises(WalkBlocked):
            keyboardModule._holdFor(1)


def test_a_stopped_walk_lets_go_of_its_key(monkeypatch):
    sent = []
    monkeypatch.setattr(keyboardModule, "_held", [])
    monkeypatch.setattr(keyboardModule, "keys", types.SimpleNamespace(
        keyDown=lambda key, _pause=True: sent.append(("down", key)), keyUp=lambda key, _pause=True: sent.append(("up", key))))
    board = keyboardModule.keyboard(28, False, None)
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            check._stuckFor = 9.0
            board.tileWalk("w", 10)
    assert sent[-1] == ("up", "w") and keyboardModule._held == []


def test_a_damaged_file_starts_over(setup):
    setup.write_text("{")
    learn(1)
    assert saved(setup)["stops"] == 0


def test_a_cancelled_check_does_nothing_more():
    with WalkCheck("field_to_hive/rose", None) as check:
        check.cancel()
        assert keyboardModule.walkCheck is None
