import itertools
import json
import threading
import types
from pathlib import Path
from time import sleep as real_sleep

import cv2
import numpy as np
import pytest

pytest.importorskip("mss")
pytest.importorskip("pyautogui")

from modules.controls import keyboard as keyboardModule
from modules.controls import sleep as sleepModule
from modules.misc import settingsManager
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS
from modules.screen import virtual_display
from modules.submacros import walk_check
from modules.submacros.walk_check import WalkBlocked, WalkCheck

# scenery with plenty of corners
STILL = cv2.resize(np.random.RandomState(1).randint(0, 256, (56, 80), np.uint8), walk_check.VIEW_SIZE,
                   interpolation=cv2.INTER_CUBIC)
_wing = itertools.cycle([0, 50])


def view(moved=0):
    """What the player sees after the scenery moved some pixels. A bee moves in one corner, because two looks at the game
    are never exactly the same."""
    image = np.roll(STILL, moved, axis=1)
    image[0, 0] = next(_wing)
    return image


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(walk_check, "POLL_SECONDS", 1000)  # the tests look by hand
    monkeypatch.setattr(walk_check, "is_paused", lambda: False)
    # no test may press a real key
    monkeypatch.setattr(keyboardModule, "keys", types.SimpleNamespace(
        PAUSE=0, keyDown=lambda key, _pause=True: None, keyUp=lambda key, _pause=True: None))
    monkeypatch.setattr(keyboardModule, "_held", [keyboardModule._Hold("w")])
    monkeypatch.setattr(sleepModule, "walkCheck", None)
    return tmp_path / walk_check.FILENAME


def walk(check, still, moving=0, amount=88):
    """One held step that moves for some seconds, then stands still. Looks every 0.25s."""
    check.begin(amount)
    now = check.clock = getattr(check, "clock", 0) + 100
    moves = [100 * i for i in range(int(moving * 4))] + [0] * (int(still * 4) + 2)
    for i, moved in enumerate(moves):
        check._look = lambda: view(moved)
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
        walk(check, 4)  # 2 + 3 = 5
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            walk(check, 5.5)
    assert sleepModule.walkCheck is None
    assert saved(setup)["stops"] == 1


def test_a_long_press_into_a_wall_is_learned():
    learn(2, still=8)
    with WalkCheck("field_to_hive/rose", None) as check:
        walk(check, 10)


def test_a_long_press_over_several_waits_is_learned():
    def route(stillWaits):
        with WalkCheck("field_to_hive/rose", None, look=view) as check:
            now = 0
            for _ in range(stillWaits):
                check.begin(2)
                for _ in range(8):
                    check.look(now)
                    check.check()
                    now += 0.25
        check.arrived()
    route(3)
    route(3)
    route(4)
    with pytest.raises(WalkBlocked):
        route(8)


def looks(check, views):
    """One held step with a look at each view, 0.25s apart."""
    check.begin(88)
    for i, image in enumerate(views):
        check._look = lambda: image
        check.look(i * 0.25)
        check.check()


def test_bees_flying_past_do_not_hide_a_stuck_player():
    learn(2, still=0)
    bees = STILL.copy()
    bees[:, :360] = 200  # 75% of the view changes a lot at every look
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            looks(check, [STILL, bees] * 10)


def test_a_jump_does_not_restart_the_count():
    learn(2, still=0)
    # still for 2s, then a jump that moves the view for 1s
    views = [view() for _ in range(9)] + [view(100 * i) for i in range(1, 5)]
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            looks(check, views + views)


def test_a_few_odd_looks_on_a_clear_walk_do_not_stop_it():
    learn(2, still=0)
    # one look in eight sees no change, over 15s
    moves = [100 * (i - i // 8) for i in range(60)]
    with WalkCheck("field_to_hive/rose", None) as check:
        looks(check, [view(moved) for moved in moves])


def jumps(landed):
    """Looks 0.25s apart: still for 1s, then a jump of 1.5s, four times. landed is how far each jump gets the player."""
    views = []
    for i in range(4):
        views += [view(i * landed) for _ in range(5)] + [view(i * landed + 50 + 30 * j) for j in range(5)]
    return views


def test_time_in_a_jump_on_the_spot_counts():
    learn(2, still=0)
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            looks(check, jumps(0)[:16])  # 3.75s, of which 2s with the scenery in the same place as at the look before


def test_time_in_a_jump_that_gets_further_does_not_count(setup):
    with WalkCheck("field_to_hive/rose", None) as check:
        looks(check, jumps(200)[:16])
    check.arrived()
    assert max(saved(setup)["steps"]["w:88.0"]) <= 2


def test_a_frozen_picture_during_a_jump_does_not_count(setup):
    jump = view(50)
    with WalkCheck("field_to_hive/rose", None) as check:
        looks(check, [view() for _ in range(5)] + [jump] * 40 + [view() for _ in range(3)])
    check.arrived()
    assert max(saved(setup)["steps"]["w:88.0"]) <= 1.5


def test_getting_past_something_restarts_the_count():
    learn(2, still=0)
    # still for 2s, then a clear walk for 3s
    views = [view() for _ in range(9)] + [view(100 * i) for i in range(1, 13)]
    with WalkCheck("field_to_hive/rose", None) as check:
        looks(check, views * 4)


def test_time_from_the_step_before_does_not_stop_a_walk_that_moves_again():
    learn(2, still=0)
    with WalkCheck("field_to_hive/rose", None) as check:
        walk(check, 8, amount=40)  # never learned, so it may stand still
        check.begin(88)
        for i in range(1, 5):
            check._look = lambda: view(100 * i)
            check.look(check.clock + 8.25 + i * 0.25)
            check.check()


def test_a_change_of_light_does_not_hide_a_stuck_player():
    learn(2, still=0)
    dark = (STILL // 2).astype(np.uint8)
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            looks(check, [STILL, dark] * 10)


def test_a_plain_wall_is_not_standing_still():
    learn(2, still=0)
    wall = np.full_like(STILL, 90)
    with WalkCheck("field_to_hive/rose", None) as check:
        looks(check, [wall, wall + 1] * 30)


def test_other_keys_restart_the_count():
    learn(2, still=0)
    with WalkCheck("field_to_hive/rose", None) as check:
        for _ in range(5):
            walk(check, 1.5)
            check.keysChanged("w")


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
        check._look = view
        for i in range(16):
            check.look(i * 0.25)
        monkeypatch.setattr(walk_check, "is_paused", lambda: True)
        check.look(4)
        monkeypatch.setattr(walk_check, "is_paused", lambda: False)
        check.look(60)
        check.look(61)
        check.check()


def test_a_display_stall_is_not_standing_still(monkeypatch):
    learn(2)
    monkeypatch.setattr(virtual_display, "_stalls", 0)
    with WalkCheck("field_to_hive/rose", None) as check:
        check.begin(88)
        check._look = view
        for i in range(12):
            check.look(i * 0.25)

        def look():
            virtual_display._stalls += 1  # this look only came back once the display recovered
            return view()
        check._look = look
        check.look(3)
        check._look = view
        for i in range(12):
            check.look(13 + i * 0.25)
            check.check()


def test_a_jump_at_a_wall_is_not_a_step_of_its_own(monkeypatch):
    board = keyboardModule.keyboard(28, False, None)

    def route(lookWhileJumping):
        with WalkCheck("field_to_hive/rose", None, look=view) as check:
            check.begin(7)
            for i in range(13):  # 3s at the wall
                check.look(i * 0.25)
            if lookWhileJumping:
                monkeypatch.setattr(keyboardModule.keys, "keyUp",
                                    lambda key, _pause=True: check.look(3.25) if key == "space" else None)
            board.press("space")
            check.check()
        check.arrived()
    route(False)
    route(False)
    route(True)


def test_a_wait_too_short_for_a_look_learns_the_time_before_it(setup):
    with WalkCheck("field_to_hive/rose", None, look=view) as check:
        check.begin(7)
        for i in range(13):
            check.look(i * 0.25)
        check.begin(0.1)
    check.arrived()
    assert saved(setup)["steps"]["w:0.1"] == [2.75]


def test_a_long_gap_between_two_looks_is_not_standing_still():
    learn(2, still=0)
    with WalkCheck("field_to_hive/rose", None, look=view) as check:
        check.begin(88)
        for now in (0, 0.25, 0.5, 4, 4.25, 9):
            check.look(now)
            check.check()


def test_a_frozen_picture_is_not_standing_still():
    learn(2, still=0)
    with WalkCheck("field_to_hive/rose", None) as check:
        looks(check, [STILL] * 80)


@pytest.fixture
def run(monkeypatch):
    state = types.SimpleNamespace(value=2)
    monkeypatch.setattr(sleepModule, "_run_state", state)
    monkeypatch.setattr(sleepModule, "_resume_callback", None)
    monkeypatch.setattr(walk_check, "is_paused", sleepModule.is_paused)
    return state


def test_a_pause_during_one_slow_look_is_not_standing_still(monkeypatch, setup, run):
    """With the real watching thread. The view only stays the same from the slow look to the one after it."""
    setup.write_text(json.dumps({"version": walk_check.VERSION, "routes": {
        "field_to_hive/rose": {"stops": 0, "steps": {"w:1.2": [0, 0]}}}}))
    monkeypatch.setattr(walk_check, "POLL_SECONDS", 0.02)
    monkeypatch.setattr(walk_check, "EXTRA_SECONDS", 0.3)
    count = itertools.count()
    done = []

    def look():
        i = next(count)
        if i == 5:
            run.value = 6
            real_sleep(0.5)
            run.value = 2
            real_sleep(0.02)
        if i == 7:
            done.append(True)
        return view(0 if i in (5, 6) else 100 * i)

    with WalkCheck("field_to_hive/rose", None, look=look):
        sleepModule.sleep(1.2)
    assert done


def test_a_pause_clears_a_stop_that_was_about_to_happen(run):
    with WalkCheck("field_to_hive/rose", None) as check:
        sleepModule.sleep(0.01)
        check._stuckFor = 9.0
        run.value = 6
        threading.Timer(0.15, setattr, (run, "value", 2)).start()
        keyboardModule._holdFor(0.01)


def test_a_display_stall_clears_a_stop_that_was_about_to_happen(monkeypatch, run):
    stalls = iter([True])
    monkeypatch.setattr(virtual_display, "stalled", lambda: next(stalls, False))
    monkeypatch.setattr(virtual_display, "input_allowed", lambda kind: True)
    with WalkCheck("field_to_hive/rose", None) as check:
        check._stuckFor = 9.0
        keyboardModule._holdFor(0.01)


def test_a_slow_resume_is_not_learned(monkeypatch, run):
    """The keys stay up while the resume callback and the speed reading run."""
    monkeypatch.setattr(virtual_display, "input_allowed", lambda kind: True)
    with WalkCheck("field_to_hive/rose", None, look=view) as check:
        check.begin(7)
        clock = itertools.count()

        def slowly():
            for _ in range(8):
                check.look(next(clock) * 0.25)

        monkeypatch.setattr(sleepModule, "_resume_callback", slowly)
        run.value = 6
        threading.Timer(0.05, setattr, (run, "value", 2)).start()
        keyboardModule._pausePoint(slowly)
        assert check._longest == {"w:7.0": 0.0}
        slowly()  # with the keys down again it counts
        assert check._longest["w:7.0"] > 1


def test_a_walk_that_ended_during_a_slow_look_does_not_warn(monkeypatch, capsys):
    monkeypatch.setattr(walk_check, "POLL_SECONDS", 0)
    monkeypatch.setattr(walk_check, "SLOW_SECONDS", -1)
    monkeypatch.setattr(walk_check, "MAX_SLOW_LOOKS", 1)
    monkeypatch.setattr(walk_check, "_warnedSlow", False)
    check = WalkCheck("field_to_hive/rose", None)
    check.look = lambda now: check._ended.set()
    check._loop()
    assert check._canLearn and not capsys.readouterr().out


def test_a_tile_walk_without_haste_is_a_step(monkeypatch):
    monkeypatch.setattr(keyboardModule, "_held", [])
    with WalkCheck("field_to_hive/rose", None) as check:
        keyboardModule.keyboard(2800, False, None).tileWalk("w", 8.3 * 10, applyHaste=False)
    assert check._longest == {"w:0.1": 0.0}


def test_slow_captures_end_the_check_and_teach_nothing(monkeypatch, setup, capsys):
    monkeypatch.setattr(walk_check, "POLL_SECONDS", 0)
    monkeypatch.setattr(walk_check, "SLOW_SECONDS", 0.001)
    monkeypatch.setattr(walk_check, "_warnedSlow", False)

    def look():
        real_sleep(0.005)
        return view()

    for _ in range(2):
        with WalkCheck("field_to_hive/rose", None, look=look) as check:
            check.begin(88)
            assert check._ended.wait(5)
            real_sleep(0.02)
            assert sleepModule.walkCheck is None
        check.arrived()
    assert not setup.exists()
    assert capsys.readouterr().out.count("needs fast screen capture") == 1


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

    def press(key, _pause=True):
        sent.append(("down", key))
        check._stuckFor = 9.0

    monkeypatch.setattr(keyboardModule, "_held", [])
    monkeypatch.setattr(keyboardModule, "keys", types.SimpleNamespace(
        keyDown=press, keyUp=lambda key, _pause=True: sent.append(("up", key))))
    board = keyboardModule.keyboard(28, False, None)
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            board.tileWalk("w", 10)
    assert sent[-1] == ("up", "w") and keyboardModule._held == []


def test_a_damaged_file_starts_over(setup):
    setup.write_text("{")
    learn(1)
    assert saved(setup)["stops"] == 0


def test_a_cancelled_check_does_nothing_more():
    with WalkCheck("field_to_hive/rose", None) as check:
        check.cancel()
        assert sleepModule.walkCheck is None


# A route that holds its keys over waits and jumps in between.
HELD_KEYS = """
self.keyboard.walk("s", 4)
self.keyboard.walk("d", 7.8, False)
self.keyboard.keyDown("w")
self.keyboard.keyDown("a")
time.sleep(5)
self.keyboard.keyUp("w")
self.keyboard.keyUp("a")
self.keyboard.keyDown("d")
time.sleep(3.5)
self.keyboard.press("space")
time.sleep(8)
self.keyboard.keyUp("d")
self.keyboard.keyDown("w")
time.sleep(5.5)
self.keyboard.keyUp("w")
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
time.sleep(1)
"""


class Route:
    """Walks a shipped path file, or HELD_KEYS, with the real keyboard, sleep and check. Only the clock, keys and screen are pretend.
    The view changes while a movement key is held, until stuckAt seconds into the route."""

    def __init__(self, monkeypatch, name, stuckAt=None):
        self.name, self.stuckAt = name, stuckAt
        self.owner = threading.get_ident()
        self.now = self.nextLook = 0.0
        self.moved = 0
        self.run = types.SimpleNamespace(value=2)
        clock = types.SimpleNamespace(
            time=lambda: self.now, perf_counter=lambda: self.now, monotonic=lambda: self.now, sleep=self.pass_time)
        keys = types.SimpleNamespace(PAUSE=0, keyDown=lambda key, _pause=True: None, keyUp=lambda key, _pause=True: None)
        monkeypatch.setattr(keyboardModule, "time", clock)
        monkeypatch.setattr(keyboardModule, "keys", keys)
        monkeypatch.setattr(keyboardModule, "_held", [])
        monkeypatch.setattr(sleepModule, "time", clock)
        monkeypatch.setattr(sleepModule.sleep, "__defaults__", (clock.perf_counter,))
        monkeypatch.setattr(sleepModule.pause_aware_time, "_time", clock)
        monkeypatch.setattr(sleepModule, "_run_state", self.run)

    def pass_time(self, seconds):
        if threading.get_ident() != self.owner:
            return real_sleep(seconds)  # a thread another test left running must not move this clock
        self.now += max(seconds, 1e-6)  # a real sleep always takes a moment, which ends a timed walk
        check = sleepModule.walkCheck
        while check and self.nextLook <= self.now:
            if self.stuckAt is None or self.nextLook < self.stuckAt:
                self.moved += 100
            check.look(self.nextLook)
            self.nextLook += 0.25

    def walk(self):
        from modules.controls.sleep import pause_aware_time, sleep
        source = HELD_KEYS
        if self.name != "held keys":
            source = (Path(__file__).parents[1] / "paths" / f"{self.name}.py").read_text(encoding="utf-8")
        owner = types.SimpleNamespace(keyboard=keyboardModule.keyboard(28, False, None))
        with WalkCheck(self.name, None, look=lambda: view(self.moved)) as check:
            exec(source, {"self": owner, "time": pause_aware_time, "sleep": sleep})
        check.arrived()


@pytest.mark.parametrize("name, stuckAt", [
    ("field_to_hive/dandelion", 6.5),  # in tileWalk("d", 30)
    ("field_to_hive/dandelion", 11.5),  # in tileWalk("w", 45)
    ("held keys", 13.0),  # in time.sleep(5) with W and A held
    ("held keys", 22.0),  # in time.sleep(8) with D held
])
def test_a_route_stops_soon_after_it_gets_stuck(monkeypatch, name, stuckAt):
    for _ in range(2):
        Route(monkeypatch, name).walk()
    route = Route(monkeypatch, name, stuckAt)
    with pytest.raises(WalkBlocked):
        route.walk()
    # the still time a step may have, two looks to see it and one sleep chunk to deliver it
    assert route.now - stuckAt <= walk_check.EXTRA_SECONDS + 1.1


def test_route_steps_are_named_after_the_keys_that_were_held(monkeypatch, setup):
    Route(monkeypatch, "held keys").walk()
    steps = json.loads(setup.read_text())["routes"]["held keys"]["steps"]
    assert {"s:4.0", "d:7.8", "aw:5.0", "d:3.5", "d:8.0", "w:5.5"} <= set(steps)
    assert all(max(times) < 0.5 for times in steps.values())
    assert not [step for step in steps if step.endswith(":0.0")]  # the jumps in between are not steps


@pytest.mark.parametrize("name", ["field_to_hive/dandelion", "field_to_hive/blue flower", "held keys"])
def test_a_clear_route_runs_to_its_end(monkeypatch, name):
    for _ in range(4):
        Route(monkeypatch, name).walk()


@pytest.mark.parametrize("asked", [0.5, 2.0, 7.0, 12.0])
def test_skipping_the_task_ends_the_dandelion_walk_after_the_current_step(monkeypatch, asked):
    route = Route(monkeypatch, "field_to_hive/dandelion")
    action = property(lambda slot: sleepModule.INTERRUPT_SKIP if route.now >= asked else sleepModule.INTERRUPT_NONE)
    monkeypatch.setattr(sleepModule, "_interrupt_action", type("Slot", (), {"value": action})())
    monkeypatch.setattr(sleepModule, "_interruptDepth", 1)
    with pytest.raises(sleepModule.InterruptRequested):
        route.walk()
    assert route.now - asked < 7


def test_another_key_ends_the_step():
    with WalkCheck("field_to_hive/rose", None) as check:
        check.begin(88)
        keyboardModule.keyboard.keyUp("w")
        assert check._step is None


def test_stop_comes_before_a_blocked_walk(monkeypatch):
    monkeypatch.setattr(sleepModule, "_run_state", types.SimpleNamespace(value=0))
    with WalkCheck("field_to_hive/rose", None) as check:
        check._stuckFor = 9.0
        keyboardModule._holdFor(1)
        sleepModule.sleep(1)
        assert keyboardModule.keyboard(28, False, None).tileWait(5) is False


def test_the_way_out_can_still_sleep():
    with pytest.raises(WalkBlocked):
        with WalkCheck("field_to_hive/rose", None) as check:
            check._stuckFor = 9.0
            try:
                sleepModule.sleep(1)
            finally:
                sleepModule.sleep(0.01)


def test_a_file_that_cannot_be_opened_is_not_replaced(setup, monkeypatch):
    learn(1)
    before = setup.read_text()

    def refuse(path):
        raise PermissionError(path)

    monkeypatch.setattr(walk_check, "readFile", refuse)
    learn(1)
    assert setup.read_text() == before
    with WalkCheck("field_to_hive/rose", None):
        assert sleepModule.walkCheck is None  # nothing to compare with, so the screen isn't read either


@pytest.mark.parametrize("failures, watching", [(4, True), (5, False)])
def test_a_few_failed_looks_do_not_end_the_check(monkeypatch, failures, watching):
    check = WalkCheck("field_to_hive/rose", None)
    looks = iter([OSError("no screen")] * failures + [None])
    seen = []

    def look(now):
        result = next(looks)
        if result:
            raise result
        seen.append(now)
        check._ended.set()

    monkeypatch.setattr(walk_check, "POLL_SECONDS", 0)
    check.look = look
    check._loop()
    assert bool(seen) == watching
