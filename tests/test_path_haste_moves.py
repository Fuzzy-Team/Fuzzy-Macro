"""Haste must not carry the player further on a path step where the distance matters."""
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

# imported before the platform is faked
import modules.controls.sleep  # noqa: F401
from modules.screen import virtual_display  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]

# the path, and its key holds that have to cover the same distance at every speed (all of them, or the last few)
PATHS = [
    ("collect/wealth_clock", slice(-1, None)),
    ("collect/mega_memory_match", slice(-3, None)),  # the hold before these runs into a wall
    ("collect/samovar", slice(0, 5)),
    ("collect/robo_pass_dispenser", slice(-3, None)),
    ("collect/claim/stockings", slice(None)),
    ("field_to_hive/blue flower", slice(None)),
    ("field_to_hive/clover", slice(None)),
    ("field_to_hive/pine tree", slice(7, 8)),
    ("field_to_hive/pineapple", slice(0, 7)),  # with Haste its hop goes further on purpose
    ("field_to_hive/stump", slice(None)),
    ("planters/cactus", slice(None)),
    ("quests/riley bee", slice(-1, None)),
    ("quests/bucko bee", slice(-1, None)),
    ("vic/kill_vic/spider", slice(None)),
    ("vic/travel/spider_to_cactus", slice(None)),
    ("vic/travel/cactus_to_rose", slice(None)),
    ("vic/travel/pepper_to_mountain_top", slice(None)),
]

# key, studs run before Space, studs covered in all. This is how far these hops went without Haste before they handled it.
HOPS = [
    ("quests/riley bee", [("w", 5.9, 22.8)]),
    ("quests/bucko bee", [("a", 5.9, 22.8)]),
    ("collect/samovar", [("w", 3.1, 18.1)] * 3),
    ("field_to_hive/pineapple", [("s", 5.9, 18.6)]),
    ("field_to_hive/stump", [("d", 5.9, 18.6), ("s", 5.9, 18.6)]),
]


# Assumes a hop starts against the ledge, so the player only moves forward once above it. The default jump (power 50,
# gravity 196.2) reaches its top after this many seconds, and Haste doesn't change that.
RISE = 0.25


class Player:
    """What a path uses of the macro, with the real keyboard on a clock that only moves when it sleeps."""

    def __init__(self, monkeypatch, moveSpeed, haste):
        self.now, self.events, self.speed = 0, [], moveSpeed * haste
        self.setdat = {"movespeed": moveSpeed, "hive_number": 3, "vicious_key_delay_ms": 20, "vicious_camera_sensitivity": 1}
        backend = ModuleType("pyautogui")
        backend.PAUSE = 0.1
        backend.keyDown = lambda key, _pause=True: self.send(key, True, _pause)
        backend.keyUp = lambda key, _pause=True: self.send(key, False, _pause)
        monkeypatch.setitem(sys.modules, "pyautogui", backend)
        monkeypatch.setitem(sys.modules, "modules.misc.appManager",
                            SimpleNamespace(robloxWindowGone=lambda: False, robloxTakesText=lambda: True, useSessionEventTap=lambda: None))
        monkeypatch.setattr(sys, "platform", "darwin")
        spec = importlib.util.spec_from_file_location("keyboard_under_test", ROOT / "src/modules/controls/keyboard.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.clock = SimpleNamespace(sleep=self.sleep, time=lambda: self.now, perf_counter=lambda: self.now, monotonic=lambda: self.now)
        monkeypatch.setattr(module, "time", self.clock)
        monkeypatch.setattr(module, "check_run_state", lambda: (False, False))
        monkeypatch.setattr(module, "is_stopped", lambda: False)
        monkeypatch.setattr(module, "begin_walk_step", lambda *args, **kwargs: None)
        monkeypatch.setattr(module, "raise_if_walk_blocked", lambda: None)
        monkeypatch.setattr(module, "virtual_display", SimpleNamespace(input_allowed=lambda *args: True, stalled=lambda: False))
        self.keyboard = module.keyboard(moveSpeed, True, SimpleNamespace(getHaste=lambda: self.speed))
        monkeypatch.setattr(self.keyboard, "currentSpeed", lambda: self.speed, raising=False)

    def sleep(self, seconds):
        if seconds > 0:
            self.now += seconds + 0.001  # a real sleep always ends a little late

    def send(self, key, down, pause):
        self.events.append((key, down, self.now))
        self.sleep(0.11 if pause else 0.01)

    def runPath(self, *args):
        pass

    goToField = enableShiftLock = disableShiftLock = viciousRotateCamera = runPath

    def isBesideE(self, *args):
        return False

    checkIfVicSummoned = isBesideE

    def viciousRecoverCannon(self):
        return True

    def viciousWalk(self, keys, tiles):
        for key in keys:
            self.keyboard.keyDown(key, False)
        self.keyboard.tileWait(tiles)
        for key in keys:
            self.keyboard.keyUp(key, False)

    def viciousJump(self):
        self.keyboard.press("space", 0.05)

    viciousActivateGlider = viciousJump

    def holds(self, name):
        """The movement keys a path holds down, with the studs each hold covers, without the climb in a hop."""
        exec(
            (ROOT / "paths" / (name + ".py")).read_text(encoding="utf-8"),
            {"time": self.clock, "sleep": self.sleep, "is_stopped": lambda: False},
            {"self": self, "ws": self.setdat["movespeed"]},
        )
        held, holds = {}, []
        for key, down, at in self.events:
            if key in "wasd" and down:
                held.setdefault(key, at)
            elif key == "space" and down:
                held = {name: start + RISE for name, start in held.items()}
            elif key in held:
                holds.append((key, (at - held.pop(key)) * self.speed))
        assert not held
        return holds

    def hops(self):
        """The movement keys held over a jump: key, seconds before Space, seconds after it."""
        held, space, hops = {}, None, []
        for key, down, at in self.events:
            if key == "space" and down:
                space = at
            elif key in "wasd" and down:
                held[key], space = at, None
            elif key in held:
                start = held.pop(key)
                if space:
                    hops.append((key, space - start, at - space))
        return hops


@pytest.mark.parametrize("moveSpeed, haste", [(28, 2), (28, 4), (40, 1), (40, 2)])
@pytest.mark.parametrize("name, steps", PATHS, ids=[name for name, _ in PATHS])
def test_a_faster_player_walks_as_far(monkeypatch, name, steps, moveSpeed, haste):
    normal = Player(monkeypatch, 28, 1).holds(name)[steps]
    fast = Player(monkeypatch, moveSpeed, haste).holds(name)[steps]

    assert normal and [key for key, _ in fast] == [key for key, _ in normal]
    # sending a key takes a faster player a little further
    assert [studs for _, studs in fast] == pytest.approx([studs for _, studs in normal], abs=4 if name in dict(HOPS) else 3)


@pytest.mark.parametrize("name, hops", HOPS, ids=[name for name, _ in HOPS])
def test_hops_leave_the_ground_where_they_always_have(monkeypatch, name, hops):
    """A hop that starts later or goes further can miss the ledge, or what is on it, even without Haste."""
    player = Player(monkeypatch, 28, 1)
    player.holds(name)
    done = [(key, before * 28, (before + after) * 28) for key, before, after in player.hops()[-len(hops):]]
    assert [key for key, _, _ in done] == [key for key, _, _ in hops]
    assert [studs for hop in done for studs in hop[1:]] == pytest.approx([studs for hop in hops for studs in hop[1:]], abs=1)


@pytest.mark.parametrize("moveSpeed, haste", [(28, 2), (28, 4), (40, 1), (40, 2)])
@pytest.mark.parametrize("name, hops", HOPS, ids=[name for name, _ in HOPS])
def test_a_faster_player_still_gets_onto_the_ledge(monkeypatch, name, hops, moveSpeed, haste):
    """The key has to stay down until the player is above the ledge, and then carry them about as far onto it."""
    def held(player):
        player.holds(name)
        return [after for _, _, after in player.hops()[-len(hops):]]

    normal, fast = held(Player(monkeypatch, 28, 1)), held(Player(monkeypatch, moveSpeed, haste))
    speed = moveSpeed * haste
    assert [(after - RISE) * speed for after in fast] == pytest.approx([(after - RISE) * 28 for after in normal], abs=4)
    # a hop that isn't blocked by the ledge goes further than usual, so never hold longer than without Haste
    assert all(RISE < after < usual for after, usual in zip(fast, normal))


@pytest.mark.parametrize("moveSpeed", [28, 36.68])
def test_pineapple_hop_reaches_the_cannon_prompt(monkeypatch, moveSpeed):
    """With Haste it goes 8 to 9.5 studs past the ledge. Live runs stopped short at 6 and went past the prompt at 12."""
    def after(haste, read):
        player = Player(monkeypatch, moveSpeed, haste)
        monkeypatch.setattr(player.keyboard, "currentSpeed", lambda: moveSpeed * read)
        player.holds("field_to_hive/pineapple")
        return player.hops()[-1][2]

    assert 8 < (after(2, 2) - RISE) * moveSpeed * 2 < 9.5
    # a Haste that isn't read doesn't hold the key longer than the path did before it handled Haste
    assert after(2, 1) < 0.31 + 0.15 * 28 / moveSpeed


def test_pineapple_hop_cap_ignores_paused_time(monkeypatch):
    """A pause right before or during the bounded hop must not eat its active movement cap."""
    player = Player(monkeypatch, 28, 2)
    paused = [0.0]
    monkeypatch.setattr(modules.controls.sleep, "paused_seconds", lambda: paused[0])
    real_tile_wait = player.keyboard.tileWait
    seen = [0]

    def tile_wait_with_pause(tiles, until=None):
        seen[0] += 1
        if seen[0] == 2:
            # Simulate a 2-second pause right as the capped hop begins: clock and paused_seconds advance together.
            player.now += 2.0
            paused[0] += 2.0
        return real_tile_wait(tiles, until=until)

    monkeypatch.setattr(player.keyboard, "tileWait", tile_wait_with_pause)
    player.holds("field_to_hive/pineapple")
    after_active = player.hops()[-1][2] - 2.0
    assert 8 < (after_active - RISE) * 56 < 9.5


@pytest.mark.parametrize("name", [
    "collect/samovar", "field_to_hive/pineapple", "field_to_hive/stump", "quests/riley bee", "quests/bucko bee",
])
def test_hops_release_their_movement_key_when_tileWait_raises(monkeypatch, name):
    player = Player(monkeypatch, 28, 1)
    monkeypatch.setattr(player.keyboard, "tileWait", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        player.holds(name)
    held = set()
    for key, down, _ in player.events:
        if key in "wasd":
            (held.add if down else held.discard)(key)
    assert not held


def test_robo_pass_walk_lines_up_with_the_machine(monkeypatch):
    # without the step right, the walk goes past the machine and off the edge
    walks = Player(monkeypatch, 29, 1).holds("collect/robo_pass_dispenser")[-3:]
    assert [key for key, _ in walks] == ["w", "d", "w"]
    assert [studs / 4 for _, studs in walks] == pytest.approx([12, 1.5, 12], abs=0.1)


# the field's depth in tiles, from the edge the gather can end at to the wall behind the field
@pytest.mark.parametrize("field, depth", [("clover", 29), ("blue flower", 17)])
def test_walk_home_crosses_the_field_to_the_wall_behind_it(monkeypatch, field, depth):
    key, studs = Player(monkeypatch, 29, 1).holds(f"field_to_hive/{field}")[0]
    assert key == "w" and studs / 4 > depth


@pytest.mark.parametrize("field", ["clover", "blue flower"])
def test_skip_leaves_the_walk_home_before_the_next_step(monkeypatch, field):
    class Skipped(Exception):
        pass

    def skip(seconds):
        raise Skipped

    player = Player(monkeypatch, 29, 1)
    player.clock = SimpleNamespace(sleep=skip)  # a waiting Skip or Reset is raised where a path sleeps
    with pytest.raises(Skipped):
        player.holds(f"field_to_hive/{field}")
    assert {key for key, _, _ in player.events} & set("wasd") == {"w"}
