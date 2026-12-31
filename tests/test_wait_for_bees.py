"""After an in-game death, wait at the hive for resting bees to wake up before fighting again."""
from types import SimpleNamespace

import pytest

import modules.macro.gather as gather
import modules.macro.mobs as mobs
from modules.macro.core import macro as MacroCore


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class DummyMacro(MacroCore):
    def __init__(self, bees=50):
        self.setdat = {"bees": bees}
        self.alreadyConverted = False
        self.beesRestingAfterDeath = False
        self.lastBeeRestTime = 0
        self.lastResetTime = 0
        self.mobRunStatus = None
        self.died = False
        self.bossStatus = None
        self.location = "spawn"
        self.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
        self.hourlyReport = SimpleNamespace(addHourlyStat=lambda *args, **kwargs: None)
        self.keyboard = SimpleNamespace(walk=lambda *args, **kwargs: None)
        self.status = SimpleNamespace(value="")

    def set_task_status(self, *args, **kwargs):
        pass

    def clear_task_status(self):
        pass


def _patch_clock(monkeypatch, stopped=False):
    clock = FakeClock()
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(gather, "is_stopped", lambda: stopped)
    return clock


def test_wait_for_bees_waits_full_rest_after_death_even_with_50_bees(monkeypatch):
    clock = _patch_clock(monkeypatch)
    host = DummyMacro(bees=50)

    host.notePlayerDied()
    clock.now += 8.0  # time spent respawning/resetting
    host.waitForBees()

    assert clock.sleeps == [pytest.approx(22.0)]
    assert host.beesRestingAfterDeath is False


def test_wait_for_bees_after_death_ignores_already_converted_and_skips_when_rest_elapsed(monkeypatch):
    clock = _patch_clock(monkeypatch)
    host = DummyMacro(bees=50)

    host.notePlayerDied()
    host.alreadyConverted = True
    clock.now += 10.0
    host.waitForBees()
    assert clock.sleeps == [pytest.approx(20.0)]
    assert host.beesRestingAfterDeath is False

    # If the full 30s already passed (for example during a long convert), wait 0s.
    host.notePlayerDied()
    clock.now += 35.0
    host.waitForBees()
    assert clock.sleeps == [pytest.approx(20.0)]
    assert host.beesRestingAfterDeath is False


def test_wait_for_bees_keeps_death_flag_if_stopped_mid_wait(monkeypatch):
    state = {"stopped": False}
    clock = FakeClock()

    def sleep_and_stop(seconds):
        clock.sleeps.append(seconds)
        state["stopped"] = True

    clock.sleep = sleep_and_stop
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(gather, "is_stopped", lambda: state["stopped"])

    host = DummyMacro(bees=50)
    host.notePlayerDied()
    host.waitForBees()

    assert clock.sleeps == [pytest.approx(30.0)]
    assert host.beesRestingAfterDeath is True


@pytest.mark.parametrize("bees, expected", [(50, 4), (45, 8), (40, 13), (35, 20)])
def test_wait_for_bees_normal_non_death_wait_respects_bee_count_and_elapsed_reset(monkeypatch, bees, expected):
    clock = _patch_clock(monkeypatch)
    host = DummyMacro(bees=bees)

    host.waitForBees()
    assert clock.sleeps == [expected]

    # When alreadyConverted is set and no death happened, skip the normal wait.
    host.alreadyConverted = True
    host.waitForBees()
    assert clock.sleeps == [expected]

    # When time has already elapsed since lastResetTime, only wait the remainder.
    host.alreadyConverted = False
    host.lastResetTime = clock.now - 2.0
    host.waitForBees()
    assert clock.sleeps == [expected, pytest.approx(expected - 2.0)]


def test_kill_mob_death_waits_for_bees_before_next_hunt(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(mobs, "time", clock)
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)

    host = DummyMacro(bees=50)
    events = []
    outcomes = ["died", "defeated"]

    host.travelToField = lambda field, label: (events.append(("travel", clock.now)), True)[1]
    host.goToField = lambda *args, **kwargs: None
    host.setMobTimer = lambda *args, **kwargs: None
    host.runPath = lambda *args, **kwargs: None
    host.checkPauseAndWait = lambda: False
    host.blueTextScreen = lambda: None
    host.defeatNamesOtherMob = lambda *args, **kwargs: False
    host.setdat["spider_loot"] = False

    def blue_search(kind, screen=None):
        return kind == outcomes[0]

    host.blueTextImageSearch = blue_search

    # First hunt ends in player death.
    host.killMob("spider", "spider")
    assert host.beesRestingAfterDeath is True

    # Simulate runTask calling reset(convert=False): Esc+R+Enter restarts bee rest, then 8s respawn.
    host.lastBeeRestTime = clock.now
    clock.now += 8.0
    host.lastResetTime = clock.now
    host.location = "spawn"

    # Second hunt waits at hive for the remaining ~22s before travelling.
    outcomes.pop(0)
    before_second_hunt = clock.now
    host.killMob("spider", "spider")

    assert host.beesRestingAfterDeath is False
    assert events[-1][0] == "travel"
    assert events[-1][1] - before_second_hunt == pytest.approx(22.0)


def test_boss_retry_after_death_waits_for_bees_before_second_trip(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(mobs, "time", clock)
    monkeypatch.setattr(mobs, "sleep", clock.sleep)
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)

    host = DummyMacro(bees=50)
    trips = []
    outcomes = ["died", "defeated"]

    host.travelToField = lambda field, label: (trips.append(clock.now), True)[1]
    host.goToField = lambda *args, **kwargs: None
    host.runPath = lambda *args, **kwargs: None
    host.blueTextScreen = lambda: None
    host.defeatNamesOtherMob = lambda *args, **kwargs: False
    host.saveTiming = lambda *args, **kwargs: None
    host.keepOldCheck = lambda: None

    def fake_reset(convert=True, **kwargs):
        host.lastBeeRestTime = clock.now
        clock.now += 8.0
        host.lastResetTime = clock.now
        return True

    host.reset = fake_reset

    def blue_search(kind, screen=None):
        if kind == outcomes[0]:
            if len(outcomes) > 1:
                outcomes.pop(0)
            return True
        return False

    host.blueTextImageSearch = blue_search
    host.tunnelBear()

    assert len(trips) == 2
    # Between death/reset and the second trip, 8s reset + 22s waitForBees = 30s elapsed.
    assert trips[1] - trips[0] >= 30.0
    assert host.beesRestingAfterDeath is False


def test_kill_mob_away_from_spawn_resets_before_waiting_for_bees(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(mobs, "time", clock)
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)

    host = DummyMacro(bees=50)
    host.setdat["ladybug_loot"] = False
    host.location = "strawberry"  # e.g. previous quest mob died without resetting
    host.notePlayerDied()

    order = []

    def fake_reset(convert=True, **kwargs):
        order.append(("reset", host.location))
        host.lastBeeRestTime = clock.now
        clock.now += 8.0
        host.lastResetTime = clock.now
        host.location = "spawn"
        return True

    def fake_travel(field, label):
        order.append(("travel", host.location, clock.now))
        return True

    host.reset = fake_reset
    host.travelToField = fake_travel
    host.goToField = lambda *args, **kwargs: None
    host.setMobTimer = lambda *args, **kwargs: None
    host.runPath = lambda *args, **kwargs: None
    host.checkPauseAndWait = lambda: False
    host.blueTextScreen = lambda: None
    host.defeatNamesOtherMob = lambda *args, **kwargs: False
    host.blueTextImageSearch = lambda kind, screen=None: kind == "defeated"

    start = clock.now
    host.killMob("ladybug", "clover")

    assert order[0] == ("reset", "strawberry")
    assert order[1][0] == "travel"
    assert order[1][1] == "spawn"
    assert order[1][2] - start == pytest.approx(30.0)
    assert host.beesRestingAfterDeath is False


def test_mondo_retry_and_ant_challenge_wait_for_bees_after_death(monkeypatch):
    import modules.macro.collectibles as collectibles

    clock = FakeClock()
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(mobs, "time", clock)
    monkeypatch.setattr(mobs, "sleep", clock.sleep)
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)

    host = DummyMacro(bees=50)
    host.setdat.update({
        "mondo_buff_damage": False,
        "mondo_buff_loot": True,
        "mondo_loot_times": 1,
        "mondo_buff_hop": False,
        "mondo_prep_time": 0,
    })
    host.keyboard = SimpleNamespace(press=lambda *a, **kw: None, walk=lambda *a, **kw: None)
    host.enableShiftLock = lambda: None
    host.releaseShiftLock = lambda: None
    host.isMondoPrepWindow = lambda: False
    host.saveTiming = lambda *a, **kw: None

    trips = []
    outcomes = ["died", "defeated"]
    host.travelViaCannon = lambda ctx: (trips.append(clock.now), True)[1]
    host.mondoFight = lambda *a, **kw: outcomes.pop(0)

    def fake_reset(convert=True, **kwargs):
        host.lastBeeRestTime = clock.now
        clock.now += 8.0
        host.lastResetTime = clock.now
        host.location = "spawn"
        return True

    host.reset = fake_reset
    host.collectMondoBuff()
    assert len(trips) == 2
    assert trips[1] - trips[0] >= 30.0
    assert host.beesRestingAfterDeath is False

    # Ant Challenge after a prior death also waits before travelling.
    monkeypatch.setattr(collectibles, "time", clock)
    host.notePlayerDied()
    clock.now += 5.0
    ant_trips = []
    host.travelViaCannon = lambda ctx: (ant_trips.append(clock.now), False)[1]
    before_ant = clock.now
    assert host.antChallenge() is False
    assert ant_trips[0] - before_ant == pytest.approx(25.0)
    assert host.beesRestingAfterDeath is False


def test_vicious_death_records_bee_rest_and_small_remainder_logs_1s(monkeypatch):
    import modules.macro.vicious as vicious

    clock = FakeClock()
    logged = []
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    monkeypatch.setattr(gather.terminal, "info", lambda msg: logged.append(msg))

    host = DummyMacro(bees=50)
    host.viciousField = "rose"
    host.keyboard = SimpleNamespace(releaseMovement=lambda: None)
    host.checkPauseAndWait = lambda: True  # return immediately after recording death
    host.viciousReturnToField()
    assert host.beesRestingAfterDeath is True

    # A tiny positive remaining wait (0.2s) logs 1s rather than 0s.
    clock.now += 29.8
    host.waitForBees()
    assert any("Waiting 1s" in msg for msg in logged)
    assert host.beesRestingAfterDeath is False


def test_unrelated_reset_after_rest_elapsed_clears_stale_death_flag(monkeypatch):
    import ast
    from pathlib import Path
    import modules.macro.hive as hive

    clock = FakeClock()
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(gather, "is_stopped", lambda: False)

    host = DummyMacro(bees=50)
    host.notePlayerDied()
    clock.now += 45.0  # long after the 30s rest finished (e.g. a non-combat task ran)

    # Execute the exact hive.py reset snippet that updates beesRestingAfterDeath / lastBeeRestTime.
    source = Path(hive.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    reset_fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "reset")
    stmts = []
    for node in ast.walk(reset_fn):
        if isinstance(node, ast.If) and "beesRestingAfterDeath" in ast.unparse(node.test):
            stmts.append(node)
        elif (isinstance(node, ast.Assign)
              and len(node.targets) == 1
              and isinstance(node.targets[0], ast.Attribute)
              and node.targets[0].attr == "lastBeeRestTime"):
            stmts.append(node)
    assert len(stmts) >= 2
    ns = {"self": host, "time": clock}
    exec(compile(ast.Module(body=stmts[:2], type_ignores=[]), str(hive.__file__), "exec"), ns)

    assert host.beesRestingAfterDeath is False
    assert host.lastBeeRestTime == clock.now
    host.waitForBees()
    # Normal non-death wait for 50 bees (4s), not a stale 30s wait.
    assert clock.sleeps == [4]


