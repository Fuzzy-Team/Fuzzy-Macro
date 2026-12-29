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
    monkeypatch.setattr(keyboardModule, "_withheld", keyboardModule._Withheld())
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
            keyboardModule._held.append(keyboardModule._Hold("w"))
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
    assert keyboardModule._withheld.keys == set()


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
    assert keyboardModule._withheld.keys == set()


def test_a_multi_key_walk_is_charged_nothing_when_every_key_is_held_back(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    started = time.perf_counter()
    inputs.keyboard().multiWalk(["w", "d"], 0.5)
    assert downs(inputs) == []
    assert time.perf_counter() - started < 0.4
    assert keyboardModule._withheld.keys == set()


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
        assert keyboardModule._withheld.keys == set()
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
    assert 0.1 <= elapsed < 1.2  # the stall starts 0.1 s in, so the move was under way
    assert keyboardModule._held == []
    assert keyboardModule._withheld.keys == set()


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
    assert 1 < kbd.walkLeft < 6 * 4 - 1 / 8 - 1  # the stall starts 0.1 s in, so part of it was walked
    assert downs(inputs) == ["down w"]
    assert keyboardModule._held == []
    assert keyboardModule._withheld.keys == set()


def test_a_stop_at_a_pause_point_ends_the_move_at_once(session, inputs):
    try:
        keyboardModule.keyboard.keyDown("w", False)  # a healthy press, so the key really is down
        assert downs(inputs) == ["down w"]
        inputs.run.value = 0
        keyboardModule._pausePoint()
        assert keyboardModule._held == []
        assert keyboardModule._withheld.keys == {"w"}
        started = time.perf_counter()
        keyboardModule._holdFor(5)
        assert time.perf_counter() - started < 0.1
        assert downs(inputs) == ["down w"]
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert keyboardModule._withheld.keys == set()


def test_a_two_key_move_with_one_key_held_back_ends_early(monkeypatch, session, inputs):
    stall(monkeypatch, session)
    inputs.front = [False, True]  # another app is in front for the first key only
    started = time.perf_counter()
    inputs.keyboard().multiWalk(["w", "d"], 1.0)
    assert downs(inputs) == ["down d"]
    assert time.perf_counter() - started < 0.7
    assert keyboardModule._held == []
    assert keyboardModule._withheld.keys == set()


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
    assert keyboardModule._withheld.keys == set()


def test_the_gather_walk_reports_a_move_with_a_key_held_back_as_interrupted(monkeypatch, session, inputs):
    stall(monkeypatch, session)
    inputs.front = [False, True]
    kbd = inputs.keyboard()
    tiles, interrupted = agc.interruptible_tile_walk(kbd, ["w", "d"], 2)
    assert interrupted is True
    assert tiles == 0  # the head start isn't progress when the walk never started
    assert downs(inputs) == ["down d"]
    assert keyboardModule._held == []
    assert keyboardModule._withheld.keys == set()


def test_a_finished_move_leaves_no_key_recorded(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    inputs.keyboard().walk("w", 0.3)
    assert keyboardModule._held == []
    assert keyboardModule._withheld.keys == set()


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
            assert keyboardModule._withheld.keys == set()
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


@pytest.mark.parametrize("wait", ["time", "distance"])
def test_a_blocked_walk_is_reported_before_a_key_held_back(monkeypatch, session, inputs, route, wait):
    """The route was already stuck, so its recovery has to run even if the display then keeps the next key."""
    amount = 1.0 if wait == "time" else 1 * 4 - 1 / 8
    route.learn(amount)
    kbd = inputs.keyboard()
    with route.module.WalkCheck(ROUTE, None, look=route.view) as check:
        try:
            keyboardModule.keyboard.keyDown("w", False)
            route.stuck(check, amount)
            assert check._stuckFor is not None
            heldBack(monkeypatch, session, inputs)
            keyboardModule.keyboard.keyDown("d", False)  # a second key of the move, which the display keeps
            assert keyboardModule._withheld.keys == {"d"}
            with pytest.raises(route.module.WalkBlocked):
                keyboardModule._holdFor(1.0) if wait == "time" else kbd.tileWait(1)
        finally:
            keyboardModule.keyboard.keyUp("w", False)
            keyboardModule.keyboard.keyUp("d", False)
        assert keyboardModule._held == []
        assert keyboardModule._withheld.keys == set()


def test_a_key_held_back_before_is_not_recorded_once_it_reaches_the_game(monkeypatch, session, inputs):
    """Only the move the display kept the key from is charged nothing, so the record goes when the key does."""
    heldBack(monkeypatch, session, inputs)
    try:
        keyboardModule.keyboard.keyDown("w", False)
        assert keyboardModule._withheld.keys == {"w"}
        write(session)  # the helper answered again
        inputs.inFront = True  # and Roblox is in front
        keyboardModule.keyboard.keyDown("w", False)
        assert keyboardModule._withheld.keys == set()
        assert downs(inputs) == ["down w"]
        started = time.perf_counter()
        keyboardModule._holdFor(0.3)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert 0.29 <= time.perf_counter() - started < 0.5
    assert keyboardModule._held == []
    assert keyboardModule._withheld.keys == set()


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


def on_thread(work):
    """Run work on its own thread and hand back what it returned."""
    result = []
    thread = threading.Thread(target=lambda: result.append(work()), daemon=True)
    thread.start()
    return thread, result


def wait_for(inputs, event):
    deadline = time.perf_counter() + 5
    while event not in inputs.sent:
        assert time.perf_counter() < deadline, event
        time.sleep(0.001)


def test_another_threads_refused_key_does_not_end_this_threads_move(monkeypatch, session, inputs):
    refused, walked = threading.Event(), threading.Event()

    def goo():
        try:
            keyboardModule.keyboard.keyDown("3", False)
            refused.set()
            walked.wait(5)
            return set(keyboardModule._withheld.keys)
        finally:
            keyboardModule.keyboard.keyUp("3", False)

    try:
        keyboardModule.keyboard.keyDown("w", False)
        heldBack(monkeypatch, session, inputs)
        thread, withheld = on_thread(goo)
        assert refused.wait(5)
        write(session)
        assert keyboardModule._holdFor(0.05)
        walked.set()
        thread.join(5)
        assert withheld == [{"3"}]  # the other thread's refusal was there all along
    finally:
        walked.set()
        keyboardModule.keyboard.keyUp("w", False)
    assert inputs.sent == ["down w", "up 3", "up w"]


@pytest.mark.parametrize("walking", [True, False])
def test_a_late_refusal_of_another_threads_press_leaves_this_threads_keys_alone(monkeypatch, session, inputs, walking):
    """The goo timer's press and the walk both ask to go on after a pause. The timer's answer is older and says no,
    but comes after the walk already got a yes and pressed its key."""
    asked, walked = threading.Event(), threading.Event()
    main = threading.current_thread()

    def input_allowed(kind):
        if threading.current_thread() is not main and "up 3" in inputs.sent:
            asked.set()
            assert walked.wait(5)
            return False
        return True

    monkeypatch.setattr(virtual_display, "input_allowed", input_allowed)
    monkeypatch.setattr(virtual_display, "stalled", lambda: False)
    try:
        if walking:
            keyboardModule.keyboard.keyDown("d", False)
        goo, pressed = on_thread(lambda: inputs.keyboard().press("3", 0.3))
        wait_for(inputs, "down 3")
        inputs.run.value = 6
        wait_for(inputs, "up 3")
        assert "up d" not in inputs.sent  # the walk lets go of its own key, once it gets to its next tick
        if walking:
            threading.Timer(0.1, lambda: setattr(inputs.run, "value", 2)).start()
        else:
            inputs.run.value = 2
            keyboardModule.keyboard.keyDown("d", False)
        assert keyboardModule._holdFor(0.05)
        assert asked.wait(5)
        walked.set()
        goo.join(5)
        assert pressed == [False]
        assert keyboardModule._holdFor(0.05)
        assert [event for event in inputs.sent if event.endswith("d")] == (["down d", "up d"] if walking else []) + ["down d"]
        assert downs(inputs).count("down 3") == 1
    finally:
        walked.set()
        keyboardModule.keyboard.keyUp("d", False)
    assert keyboardModule._held == []


def test_another_threads_pause_does_not_let_go_of_a_walks_key_between_its_ticks(monkeypatch, session, inputs):
    """The walk would be charged for the time its key was up, because it never saw the pause."""
    paused = threading.Event()

    def slow_tick():
        if not paused.is_set():
            goo, _ = on_thread(lambda: inputs.keyboard().press("3", 0.02))
            wait_for(inputs, "down 3")
            inputs.run.value = 6
            wait_for(inputs, "up 3")
            inputs.run.value = 2
            goo.join(5)
            paused.set()
        return False

    try:
        keyboardModule.keyboard.keyDown("w", False)
        assert keyboardModule._holdFor(0.05, slow_tick)
        assert "up w" not in inputs.sent
    finally:
        keyboardModule.keyboard.keyUp("w", False)


@pytest.mark.parametrize("wait", [
    lambda kbd: keyboardModule._holdFor(0.05), lambda kbd: kbd.tileWait(0.3), lambda kbd: kbd.timeWait(0.05)])
def test_a_key_asked_for_during_a_pause_goes_down_before_its_wait_starts(session, inputs, wait):
    try:
        inputs.run.value = 6
        keyboardModule.keyboard.keyDown("w", False)
        inputs.run.value = 2
        assert inputs.sent == []
        assert wait(inputs.keyboard(haste=True))
        assert downs(inputs) == ["down w"]
    finally:
        keyboardModule.keyboard.keyUp("w", False)


def test_a_refused_repeat_of_a_key_that_is_down_does_not_end_the_move(monkeypatch, session, inputs):
    try:
        keyboardModule.keyboard.keyDown("w", False)
        heldBack(monkeypatch, session, inputs)
        keyboardModule.keyboard.keyDown("w", False)
        write(session)
        assert keyboardModule._holdFor(0.05)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert inputs.sent == ["down w", "up w"]


def test_a_refused_press_in_the_middle_of_a_walk_does_not_end_the_walk(monkeypatch, session, inputs):
    try:
        keyboardModule.keyboard.keyDown("w", False)
        heldBack(monkeypatch, session, inputs)
        assert inputs.keyboard().press("space") is False
        write(session)
        assert keyboardModule._holdFor(0.05)
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert inputs.sent == ["down w", "up space", "up w"]


def test_the_accepted_key_of_a_refused_move_is_let_go_of_before_the_settle(monkeypatch, session, inputs):
    kbd = inputs.keyboard()
    stall(monkeypatch, session)
    inputs.front = [False, True]
    settling = []
    sleep = time.sleep
    monkeypatch.setattr(keyboardModule, "time", SimpleNamespace(
        perf_counter=time.perf_counter, monotonic=time.monotonic,
        sleep=lambda seconds: (settling.append(list(inputs.sent)), sleep(seconds))))
    try:
        keyboardModule.keyboard.keyDown("w", False)
        keyboardModule.keyboard.keyDown("d", False)
        keyboardModule.keyboard.keyDown("shift", False)
        assert kbd.tileWait(4) is False
        assert settling[0] == ["down d", "down shift", "up d"]  # only what walks is let go of
        assert kbd.press("space") is True  # a key of its own, which reached the game
        # nothing is down, so the next leg of the same move isn't walked either
        assert kbd.tileWait(2) is False
        assert kbd.walkLeft == pytest.approx(2 * 4 - 1 / 8)
        keyboardModule.keyboard.releaseMovement()
        write(session)
        keyboardModule.keyboard.keyDown("w", False)
        assert kbd.tileWait(0.2) is True
    finally:
        keyboardModule.keyboard.releaseMovement()
        keyboardModule.keyboard.keyUp("shift", False)


def test_a_short_refused_press_settles_no_longer_than_the_press(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    try:
        keyboardModule.keyboard.keyDown("e", False)
        started = time.perf_counter()
        assert keyboardModule._holdFor(0.02, walkStep=False, key="e") is False
        assert time.perf_counter() - started < 0.2
    finally:
        keyboardModule.keyboard.keyUp("e", False)


def test_stop_ends_the_settle(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    monkeypatch.setattr(keyboardModule, "REFUSED_SETTLE_SECONDS", 5)
    try:
        keyboardModule.keyboard.keyDown("w", False)
        threading.Timer(0.1, lambda: setattr(inputs.run, "value", 0)).start()
        started = time.perf_counter()
        assert keyboardModule._holdFor(10) is False
        assert 0.1 <= time.perf_counter() - started < 2
    finally:
        keyboardModule.keyboard.keyUp("w", False)


def test_a_second_pause_while_the_keys_go_back_down_does_not_end_the_move(monkeypatch, session, inputs):
    answers = iter([True, False])

    def input_allowed(kind):
        if next(answers, True):
            return True
        inputs.run.value = 6  # paused again just before the press
        return False

    monkeypatch.setattr(virtual_display, "input_allowed", input_allowed)
    try:
        keyboardModule.keyboard.keyDown("w", False)
        keyboardModule._pausePoint()
        assert downs(inputs) == ["down w"]
        inputs.run.value = 2  # resumed before the move looks again
        assert keyboardModule._holdFor(0.1) is True
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert inputs.sent == ["down w", "up w", "up w", "down w", "up w"]


@pytest.mark.parametrize("haste", [True, False])
@pytest.mark.parametrize("walk", [
    lambda kbd, haste: kbd.walk("w", 0.1, applyHaste=haste),
    lambda kbd, haste: kbd.walk("w", 0.1, applyHaste=haste, method="original"),
    lambda kbd, haste: kbd.multiWalk(["w", "d"], 0.1, applyHaste=haste),
    lambda kbd, haste: kbd.tileWalk("w", 0.5, applyHaste=haste),
    lambda kbd, haste: kbd.multiTileWalk(["w", "d"], 0.5, applyHaste=haste),
])
def test_a_walk_says_whether_it_finished(monkeypatch, session, inputs, walk, haste):
    kbd = inputs.keyboard(haste=True)
    assert walk(kbd, haste) is True
    heldBack(monkeypatch, session, inputs)
    assert walk(kbd, haste) is False


def test_a_stop_just_before_the_keys_go_back_down_keeps_them_up(monkeypatch, session, inputs):
    monkeypatch.setattr(virtual_display, "input_allowed", lambda kind: True)
    try:
        keyboardModule.keyboard.keyDown("w", False)
        keyboardModule._pausePoint(lambda: setattr(inputs.run, "value", 0))
        assert inputs.sent == ["down w", "up w"]
    finally:
        keyboardModule.keyboard.keyUp("w", False)


def test_a_release_during_a_pause_point_is_not_pressed_again(session, inputs):
    try:
        keyboardModule.keyboard.keyDown("w", False)
        keyboardModule._pausePoint(lambda: keyboardModule.keyboard.releaseMovement())
    finally:
        keyboardModule.keyboard.keyUp("w", False)
    assert downs(inputs) == ["down w"]
    assert keyboardModule._held == []


def test_a_key_another_thread_releases_while_keys_go_back_down_ends_up_released(monkeypatch, session, inputs):
    """Stop's cleanup can run on another thread. Its release must not land before the press it undoes."""
    releases = []

    def key_down(key, **_):
        if downs(inputs).count("down w") == 1 and key == "w":  # the press after the pause
            releases.append(on_thread(lambda: keyboardModule.keyboard.keyUp("d", False))[0])
            time.sleep(0.05)
        inputs.sent.append("down " + key)

    monkeypatch.setattr(keyboardModule.keys, "keyDown", key_down)
    try:
        keyboardModule.keyboard.keyDown("w", False)
        keyboardModule.keyboard.keyDown("d", False)
        keyboardModule._pausePoint()
        releases[0].join(5)
        assert [event for event in inputs.sent if event.endswith(" d")][-1] == "up d"
        assert "d" not in keyboardModule._held
    finally:
        keyboardModule.keyboard.releaseMovement()


def test_no_patrol_step_is_counted_for_a_walk_that_never_started(monkeypatch, session, inputs):
    heldBack(monkeypatch, session, inputs)
    move = agc.interruptible_movement(inputs.keyboard(), 2.0, 1.0, "w", "s", "a", "d")
    assert move[0] == move[1] == 0 and move[2] is True
    assert downs(inputs) == []
