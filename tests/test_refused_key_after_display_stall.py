"""A key the display keeps from the game must not let the move that asked for it run out its own time."""
import itertools
import json
import threading
import time
from types import SimpleNamespace

import pytest

import modules.misc.ai_gather_common as agc
import modules.screen.virtual_display as virtual_display
from modules.controls import keyboard as keyboardModule
from modules.controls import sleep as sleepModule
from modules.misc import appManager, settingsManager

AREA = [2000, 100, 1920, 1080]  # where the status says the game is
ROUTE = "field_to_hive/rose"


def write(directory, age=0):
    status = {"protocol": 1, "updated": time.time() - age, "window_ready": True, "error": "", "content": AREA}
    temporary = directory / "status.json.next"  # renamed, so a reader never sees half a status
    temporary.write_text(json.dumps(status))
    temporary.replace(directory / "status.json")


@pytest.fixture
def session(monkeypatch, tmp_path):
    monkeypatch.setenv(virtual_display.ENV, str(tmp_path))
    monkeypatch.setattr(virtual_display, "_stalls", 0, raising=False)
    monkeypatch.setattr(virtual_display, "_confirmed", threading.local(), raising=False)
    monkeypatch.setattr(virtual_display, "_stallCheckedAt", 0.0, raising=False)
    write(tmp_path)
    (tmp_path / "size").write_text("1920x1080")  # a session directory always has one, and screen modules read it
    return tmp_path


@pytest.fixture
def inputs(monkeypatch, session):
    """The real keyboard helper and the real display checks, with the events they would send recorded."""
    fake = SimpleNamespace(sent=[], inFront=True, front=[], run=SimpleNamespace(value=2))
    monkeypatch.setattr(sleepModule, "_run_state", fake.run)
    monkeypatch.setattr(sleepModule, "walkCheck", None)
    monkeypatch.setattr(keyboardModule, "_held", [])
    monkeypatch.setattr(keyboardModule, "_withheld", [], raising=False)
    monkeypatch.setattr(keyboardModule, "keys", SimpleNamespace(
        keyDown=lambda key, **k: fake.sent.append("down " + key),
        keyUp=lambda key, **k: fake.sent.append("up " + key) if key != "fn" else None,
        press=lambda key: fake.sent.append("press " + key)))
    monkeypatch.setattr(appManager, "isRobloxPlayerFocusedMac",
                        lambda **k: fake.front.pop(0) if fake.front else fake.inFront, raising=False)
    # nothing in here may start a capture runtime
    monkeypatch.setattr(agc, "start_runtime", lambda *a, **k: pytest.fail("a test started a real runtime"))
    fake.keyboard = lambda haste=False: keyboardModule.keyboard(
        28, haste, SimpleNamespace(getHaste=lambda: 28) if haste else None)
    return fake


@pytest.fixture
def route(monkeypatch, session, inputs, tmp_path):
    """The real blocked-walk check, with a route it already learned from walks that stood still for a moment.
    By default its looks are made by hand, so a test decides what the player did on the screen."""
    walk_check = pytest.importorskip("modules.submacros.walk_check")
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    monkeypatch.setattr(walk_check, "POLL_SECONDS", 1000)  # the tests look by hand
    monkeypatch.setattr(walk_check, "is_paused", lambda: False)
    monkeypatch.setattr(walk_check.screenshot, "usePillow", False)
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    still = cv2.resize(np.random.RandomState(1).randint(0, 256, (56, 80), np.uint8), walk_check.VIEW_SIZE,
                       interpolation=cv2.INTER_CUBIC)
    wing = itertools.cycle([0, 50])

    def view(moved=0):
        """The scenery after the player moved some pixels. A bee moves in one corner, because two looks are never equal."""
        image = np.roll(still, moved, axis=1)
        image[0, 0] = next(wing)
        return image

    def scenery(walking):
        """A look for the watching thread: the view moves while walking() is true and stands still after."""
        rolled = itertools.count()

        def look():
            return view(100 * next(rolled)) if walking() else view()
        return look

    def learn(amount, times=2, looks=5):
        """Walks that arrived, standing still for a moment, so the check may call a longer stand still stuck."""
        for _ in range(times):
            keyboardModule._held.append("w")
            try:
                with walk_check.WalkCheck(ROUTE, None, look=view) as check:
                    check.begin(amount)
                    for i in range(looks):
                        check.look(i * 0.25)
                        check.check()
            finally:
                keyboardModule._held.remove("w")
            check.arrived()

    def stuck(check, amount, looks=40):
        """The player standing still on this step for much longer than the learned walks did."""
        check.begin(amount)
        for i in range(looks):
            check.look(i * 0.25)

    return SimpleNamespace(module=walk_check, view=view, scenery=scenery, learn=learn, stuck=stuck,
                           path=tmp_path / walk_check.FILENAME)


def stall(monkeypatch, session):
    """A status the helper wrote 5 s ago, refreshed while state() waits it out: a real stall."""
    write(session, age=5)
    monkeypatch.setattr(virtual_display, "time", SimpleNamespace(
        time=time.time, monotonic=time.monotonic, sleep=lambda seconds: write(session)))


def heldBack(monkeypatch, session, inputs):
    """A stall with another app in front, so the display holds back every key."""
    inputs.inFront = False
    stall(monkeypatch, session)


def stall_mid_move(monkeypatch, session, inputs, after=0.1):
    """The same stall, but it starts while a move is already under way and another app is in front
    when the status recovers."""
    def go():
        monkeypatch.setattr(virtual_display, "time", SimpleNamespace(
            time=time.time, monotonic=time.monotonic, sleep=lambda seconds: write(session)))
        inputs.inFront = False
        write(session, age=5)
    timer = threading.Timer(after, go)
    timer.start()
    return timer


def helper_stalls_then_recovers(session, inputs, after=0.1, stuck=0.4):
    """The helper stops writing while a move is under way, then recovers and keeps writing like the real one.
    Another app is in front when it recovers, so the keys the pause point let go of cannot be pressed again.
    Returns the event that ends the helper."""
    stop = threading.Event()

    def go():
        inputs.inFront = False
        write(session, age=5)
        def refresh():
            stop.wait(stuck)
            for _ in range(400):  # 20 s, longer than any move here, so the helper always ends
                if stop.is_set():
                    return
                write(session)
                stop.wait(0.05)
        threading.Thread(target=refresh, daemon=True).start()
    threading.Timer(after, go).start()
    return stop


def downs(inputs):
    return [event for event in inputs.sent if event.startswith("down ")]


def test_a_held_back_key_does_not_spend_the_walk_time(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    started = time.perf_counter()
    inputs.keyboard().walk("w", 0.5)
    assert downs(inputs) == []
    assert time.perf_counter() - started < 0.4


def test_a_held_back_key_is_still_released(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    inputs.keyboard().walk("w", 0.5)
    assert inputs.sent == ["up w"]
    assert keyboardModule._withheld == []


def test_the_distance_walk_reports_the_move_that_never_started(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    kbd = inputs.keyboard()
    try:
        keyboardModule.keyboard.keyDown("w", False)
        finished = kbd.tileWait(4)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert finished is False
    assert kbd.walkLeft == pytest.approx(4 * 4 - 1 / 8)
    assert keyboardModule._withheld == []


def test_a_multi_key_walk_is_charged_nothing_when_every_key_is_held_back(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    started = time.perf_counter()
    inputs.keyboard().multiWalk(["w", "d"], 0.5)
    assert downs(inputs) == []
    assert time.perf_counter() - started < 0.4
    assert keyboardModule._withheld == []


def test_the_original_time_wait_is_charged_nothing_for_held_back_keys(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    started = time.perf_counter()
    inputs.keyboard(haste=True).walk("w", 0.5, method="original")
    assert downs(inputs) == []
    assert time.perf_counter() - started < 0.4


def test_a_tap_whose_key_is_held_back_is_not_held(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    started = time.perf_counter()
    inputs.keyboard().press("space", 0.5)
    assert downs(inputs) == []
    assert time.perf_counter() - started < 0.4


def test_a_held_back_move_settles_before_a_caller_repeats_it(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    kbd = inputs.keyboard()
    started = time.perf_counter()
    for _ in range(4):
        kbd.walk("w", 0.5)
    assert 0.8 <= time.perf_counter() - started < 1.6


def test_a_key_held_back_by_a_pause_is_pressed_on_the_resume(session, inputs):
    inputs.run.value = 6  # no stall pending: only the pause holds the key back
    threading.Timer(0.3, lambda: setattr(inputs.run, "value", 2)).start()
    started = time.perf_counter()
    inputs.keyboard().walk("w", 0.3)
    assert downs(inputs) == ["down w"]
    assert 0.3 <= time.perf_counter() - started < 1.0


def test_a_held_back_move_does_not_wait_out_a_pause(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    resume = threading.Timer(3, lambda: setattr(inputs.run, "value", 2))
    resume.start()
    try:
        keyboardModule.keyboard.keyDown("w", False)  # held back while the macro is still running
        inputs.run.value = 6
        started = time.perf_counter()
        keyboardModule._holdFor(1)
    finally:
        resume.cancel()
        keyboardModule.keyboard.keyUp("w", False)
    assert downs(inputs) == []
    assert time.perf_counter() - started < 0.6


def test_stop_ends_a_held_back_move_at_once(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    try:
        keyboardModule.keyboard.keyDown("w", False)  # held back while the macro is still running
        inputs.run.value = 0
        started = time.perf_counter()
        keyboardModule._holdFor(5)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert downs(inputs) == []
    assert time.perf_counter() - started < 0.1


def test_a_key_refused_while_stopped_is_not_recorded(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    inputs.run.value = 0
    try:
        keyboardModule.keyboard.keyDown("w", False)
        assert inputs.sent == []
        assert keyboardModule._held == []
        assert keyboardModule._withheld == []
    finally:
        keyboardModule.keyboard.keyUp("w", False)


def test_a_move_cut_off_at_a_pause_point_ends_early(monkeypatch, session, inputs):
    timer = stall_mid_move(monkeypatch, session, inputs)
    try:
        started = time.perf_counter()
        inputs.keyboard().walk("w", 1.5)
        elapsed = time.perf_counter() - started
    finally:
        timer.cancel()
    assert downs(inputs) == ["down w"]  # let go at the pause point and never pressed again
    assert elapsed < 1.2
    assert keyboardModule._held == []
    assert keyboardModule._withheld == []


def test_a_distance_walk_cut_off_at_a_pause_point_reports_what_it_still_had(monkeypatch, session, inputs):
    timer = stall_mid_move(monkeypatch, session, inputs)
    kbd = inputs.keyboard()
    try:
        keyboardModule.keyboard.keyDown("w", False)
        finished = kbd.tileWait(6)
    finally:
        timer.cancel()
        keyboardModule.keyboard.keyUp("w", False)
    assert finished is False
    assert kbd.walkLeft > 1
    assert downs(inputs) == ["down w"]
    assert keyboardModule._held == []
    assert keyboardModule._withheld == []


def test_a_stop_at_a_pause_point_ends_the_move_at_once(session, inputs):
    try:
        keyboardModule.keyboard.keyDown("w", False)  # a healthy press, so the key really is down
        assert downs(inputs) == ["down w"]
        inputs.run.value = 0
        keyboardModule._pausePoint()
        assert keyboardModule._held == []
        assert keyboardModule._withheld == ["w"]
        started = time.perf_counter()
        keyboardModule._holdFor(5)
        assert time.perf_counter() - started < 0.1
        assert downs(inputs) == ["down w"]
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert keyboardModule._withheld == []


def test_a_two_key_move_with_one_key_held_back_ends_early(monkeypatch, session, inputs):
    stall(monkeypatch, session)
    inputs.front = [False, True]  # another app is in front for the first key only
    started = time.perf_counter()
    inputs.keyboard().multiWalk(["w", "d"], 1.0)
    assert downs(inputs) == ["down d"]
    assert time.perf_counter() - started < 0.7
    assert keyboardModule._held == []
    assert keyboardModule._withheld == []


def test_a_tile_walk_with_one_key_held_back_reports_what_it_still_had(monkeypatch, session, inputs):
    stall(monkeypatch, session)
    inputs.front = [False, True]
    kbd = inputs.keyboard()
    try:
        keyboardModule.keyboard.keyDown("w", False)
        keyboardModule.keyboard.keyDown("d", False)
        finished = kbd.tileWait(4)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
        keyboardModule.keyboard.keyUp("d", False)
    assert downs(inputs) == ["down d"]
    assert finished is False
    assert kbd.walkLeft == pytest.approx(4 * 4 - 1 / 8)
    assert keyboardModule._held == []
    assert keyboardModule._withheld == []


def test_the_gather_walk_reports_a_move_with_a_key_held_back_as_interrupted(monkeypatch, session, inputs):
    stall(monkeypatch, session)
    inputs.front = [False, True]
    kbd = inputs.keyboard()
    tiles, interrupted = agc.interruptible_tile_walk(kbd, ["w", "d"], 2)
    assert interrupted is True
    assert tiles == pytest.approx(1 / 32)  # the head start of a walk that never covered a tile
    assert downs(inputs) == ["down d"]
    assert keyboardModule._held == []
    assert keyboardModule._withheld == []


def test_a_finished_move_leaves_no_key_recorded(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    inputs.keyboard().walk("w", 0.3)
    assert keyboardModule._held == []
    assert keyboardModule._withheld == []


def test_a_walk_without_a_stall_is_unchanged(session, inputs):
    started = time.perf_counter()
    inputs.keyboard().walk("w", 0.3)
    assert inputs.sent == ["down w", "up w"]
    assert 0.29 <= time.perf_counter() - started < 0.5


def test_a_two_key_walk_without_a_stall_is_unchanged(session, inputs):
    started = time.perf_counter()
    inputs.keyboard().multiWalk(["w", "d"], 0.3)
    assert inputs.sent == ["down w", "down d", "up w", "up d"]
    assert 0.29 <= time.perf_counter() - started < 0.5


def test_a_distance_walk_without_a_stall_is_unchanged(session, inputs):
    kbd = inputs.keyboard()
    started = time.perf_counter()
    try:
        keyboardModule.keyboard.keyDown("w", False)
        finished = kbd.tileWait(1)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert finished is True
    assert kbd.walkLeft <= 0
    assert inputs.sent == ["down w", "up w"]
    assert time.perf_counter() - started < 0.4


def test_a_move_cut_off_at_a_pause_point_is_not_seen_as_a_stuck_walk(monkeypatch, session, inputs, route):
    """The blocked-walk check goes by the keys it believes are down, so a key the display dropped must not be
    one of them: nothing on the screen moves because nothing was walked, which is not a stuck route."""
    route.learn(6.0, looks=2)
    monkeypatch.setattr(route.module, "POLL_SECONDS", 0.25)  # this one watches by itself
    check = route.module.WalkCheck(ROUTE, None, look=route.scenery(lambda: "up w" not in inputs.sent))
    stop = helper_stalls_then_recovers(session, inputs)
    try:
        with check:
            started = time.perf_counter()
            inputs.keyboard().walk("w", 6.0)
            elapsed = time.perf_counter() - started
            assert downs(inputs) == ["down w"]  # let go at the pause point and never pressed again
            assert elapsed < 2.5
            assert keyboardModule._held == []
            assert keyboardModule._withheld == []
            assert check._stuckFor is None
    finally:
        stop.set()


def test_a_blocked_walk_still_raises_out_of_the_time_wait(session, inputs, route):
    route.learn(1.0)
    with route.module.WalkCheck(ROUTE, None, look=route.view) as check:
        try:
            keyboardModule.keyboard.keyDown("w", False)
            route.stuck(check, 1.0)
            assert check._stuckFor is not None
            with pytest.raises(route.module.WalkBlocked):
                keyboardModule._holdFor(1.0)
        finally:
            keyboardModule.keyboard.keyUp("w", False)
    assert sleepModule.walkCheck is None


def test_a_blocked_walk_still_raises_out_of_the_distance_walk(session, inputs, route):
    route.learn(1 * 4 - 1 / 8)
    kbd = inputs.keyboard()
    with route.module.WalkCheck(ROUTE, None, look=route.view) as check:
        try:
            keyboardModule.keyboard.keyDown("w", False)
            route.stuck(check, 1 * 4 - 1 / 8)
            assert check._stuckFor is not None
            with pytest.raises(route.module.WalkBlocked):
                kbd.tileWait(1)
        finally:
            keyboardModule.keyboard.keyUp("w", False)
    assert sleepModule.walkCheck is None


def test_a_move_with_a_key_held_back_does_not_raise_a_blocked_walk(monkeypatch, session, inputs, route):
    """The check's answer belongs to the move it watched, so a move that lost a key to the display ends
    without it. The move's own release then clears the answer."""
    route.learn(1.0)
    with route.module.WalkCheck(ROUTE, None, look=route.view) as check:
        try:
            keyboardModule.keyboard.keyDown("w", False)
            route.stuck(check, 1.0)
            assert check._stuckFor is not None
            heldBack(monkeypatch, session, inputs)
            keyboardModule.keyboard.keyDown("d", False)  # a second key of the move, which the display keeps
            assert keyboardModule._withheld == ["d"]
            started = time.perf_counter()
            keyboardModule._holdFor(1.0)
            assert time.perf_counter() - started < 0.4
            assert downs(inputs) == ["down w"]
        finally:
            keyboardModule.keyboard.keyUp("w", False)
            keyboardModule.keyboard.keyUp("d", False)
        assert keyboardModule._held == []
        assert keyboardModule._withheld == []
        assert check._stuckFor is None


def test_a_distance_walk_with_a_key_held_back_does_not_raise_a_blocked_walk(monkeypatch, session, inputs, route):
    route.learn(1 * 4 - 1 / 8)
    kbd = inputs.keyboard()
    with route.module.WalkCheck(ROUTE, None, look=route.view) as check:
        try:
            keyboardModule.keyboard.keyDown("w", False)
            route.stuck(check, 1 * 4 - 1 / 8)
            assert check._stuckFor is not None
            heldBack(monkeypatch, session, inputs)
            keyboardModule.keyboard.keyDown("d", False)  # a second key of the move, which the display keeps
            assert keyboardModule._withheld == ["d"]
            started = time.perf_counter()
            finished = kbd.tileWait(1)
            assert finished is False
            assert time.perf_counter() - started < 0.4
            assert kbd.walkLeft == pytest.approx(1 * 4 - 1 / 8)
            assert downs(inputs) == ["down w"]
        finally:
            keyboardModule.keyboard.keyUp("w", False)
            keyboardModule.keyboard.keyUp("d", False)
        assert keyboardModule._held == []
        assert keyboardModule._withheld == []
        assert check._stuckFor is None


def test_a_key_held_back_before_is_not_recorded_once_it_reaches_the_game(monkeypatch, session, inputs):
    """Only the move the display kept the key from is charged nothing, so the record goes when the key does."""
    heldBack(monkeypatch, session, inputs)
    try:
        keyboardModule.keyboard.keyDown("w", False)
        assert keyboardModule._withheld == ["w"]
        write(session)  # the helper answered again
        inputs.inFront = True  # and Roblox is in front
        keyboardModule.keyboard.keyDown("w", False)
        assert keyboardModule._withheld == []
        assert downs(inputs) == ["down w"]
        started = time.perf_counter()
        keyboardModule._holdFor(0.3)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert 0.29 <= time.perf_counter() - started < 0.5
    assert keyboardModule._held == []
    assert keyboardModule._withheld == []


def test_a_held_back_move_reports_no_progress_to_its_caller(monkeypatch, session, inputs):
    """on_progress() is what a caller watches, so it must not be told the move went anywhere."""
    heldBack(monkeypatch, session, inputs)
    kbd = inputs.keyboard()
    seen = []
    try:
        keyboardModule.keyboard.keyDown("w", False)
        kbd.tileWait(2, on_progress=seen.append)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert seen == []
    assert kbd.walkLeft == pytest.approx(2 * 4 - 1 / 8)
