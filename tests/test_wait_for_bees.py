"""After an in-game death, combat tasks wait 10s at the hive after reset finishes for bees to recover."""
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
        self.setdat = {"bees": bees, "wait_for_bees_after_death": True}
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


def test_combat_wait_after_death_waits_10s_after_reset_finishes(monkeypatch):
    clock = _patch_clock(monkeypatch)
    host = DummyMacro(bees=50)

    host.notePlayerDied()
    clock.now += 8.0  # time spent inside reset()
    host.lastResetTime = clock.now  # reset() just finished at the hive
    host.waitForBees(afterDeath=True)

    assert clock.sleeps == [pytest.approx(10.0)]
    assert host.beesRestingAfterDeath is False


def test_setting_off_keeps_the_normal_wait_after_a_death(monkeypatch):
    from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS

    assert DEFAULT_GENERAL_SETTINGS["wait_for_bees_after_death"] is False

    for setting in ({"wait_for_bees_after_death": False}, {}):  # {}: a profile from before the setting
        clock = _patch_clock(monkeypatch)
        host = DummyMacro(bees=50)
        del host.setdat["wait_for_bees_after_death"]
        host.setdat.update(setting)

        host.notePlayerDied()
        assert host.beesRestingAfterDeath is False
        host.lastResetTime = clock.now
        # Boss, Mondo and Ant Challenge trips only wait after a recorded death, so they leave at once.
        assert host.waitForBeesAtHive(onlyAfterDeath=True) is True
        assert clock.sleeps == []
        # A bug run still waits its normal 4s.
        assert host.waitForBeesAtHive() is True
        assert clock.sleeps == [pytest.approx(4.0)]


def test_turning_the_setting_off_cancels_a_pending_post_death_wait(monkeypatch):
    clock = _patch_clock(monkeypatch)
    host = DummyMacro(bees=50)
    host.notePlayerDied()
    host.lastResetTime = clock.now

    host.setdat["wait_for_bees_after_death"] = False
    assert host.waitForBeesAtHive(onlyAfterDeath=True) is True

    assert clock.sleeps == []
    assert host.beesRestingAfterDeath is False


def test_gather_default_wait_skips_post_death_delay(monkeypatch):
    clock = _patch_clock(monkeypatch)
    host = DummyMacro(bees=50)

    host.notePlayerDied()
    clock.now += 8.0
    host.lastResetTime = clock.now
    # Normal gather() calls waitForBees() with default afterDeath=False: uses normal 4s wait, not 10s.
    host.waitForBees()

    assert clock.sleeps == [pytest.approx(4.0)]
    assert host.beesRestingAfterDeath is True


def test_combat_wait_after_death_subtracts_post_reset_elapsed_and_respects_smaller_hive(monkeypatch):
    clock = _patch_clock(monkeypatch)
    host = DummyMacro(bees=50)

    host.notePlayerDied()
    host.alreadyConverted = True
    clock.now += 8.0
    host.lastResetTime = clock.now
    clock.now += 4.0  # 4s spent converting after reset finished
    host.waitForBees(afterDeath=True)
    assert clock.sleeps == [pytest.approx(6.0)]
    assert host.beesRestingAfterDeath is False

    # If 10s+ already passed after reset (e.g. long balloon convert), wait 0s.
    host.notePlayerDied()
    host.lastResetTime = clock.now
    clock.now += 15.0
    host.waitForBees(afterDeath=True)
    assert clock.sleeps == [pytest.approx(6.0)]
    assert host.beesRestingAfterDeath is False

    # Smaller hive (35 bees, normal wait 20s) never waits less than its normal 20s wait.
    small = DummyMacro(bees=35)
    small.notePlayerDied()
    small.lastResetTime = clock.now
    small.waitForBees(afterDeath=True)
    assert clock.sleeps[-1] == pytest.approx(20.0)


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
    host.lastResetTime = clock.now
    host.waitForBees(afterDeath=True)

    assert clock.sleeps == [pytest.approx(10.0)]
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


def test_kill_mob_death_waits_10s_after_reset_before_next_hunt(monkeypatch):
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

    # Simulate runTask calling reset(convert=False): 8s respawn, then lastResetTime stamped.
    clock.now += 8.0
    host.lastResetTime = clock.now
    host.location = "spawn"

    # Second hunt waits 10s at hive after reset finished before travelling.
    outcomes.pop(0)
    before_second_hunt = clock.now
    host.killMob("spider", "spider")

    assert host.beesRestingAfterDeath is False
    assert events[-1][0] == "travel"
    assert events[-1][1] - before_second_hunt == pytest.approx(10.0)


def test_boss_retry_after_death_waits_10s_after_reset_before_second_trip(monkeypatch):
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
        clock.now += 8.0
        host.lastResetTime = clock.now
        host.location = "spawn"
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
    # 8s reset + 10s post-reset hive wait = 18s+ before second trip.
    assert trips[1] - trips[0] >= 18.0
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
    assert order[1][2] - start == pytest.approx(18.0)  # 8s reset + 10s hive wait
    assert host.beesRestingAfterDeath is False


def test_mondo_retry_and_ant_challenge_wait_10s_after_death(monkeypatch):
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
        clock.now += 8.0
        host.lastResetTime = clock.now
        host.location = "spawn"
        return True

    host.reset = fake_reset
    host.collectMondoBuff()
    assert len(trips) == 2
    assert trips[1] - trips[0] >= 18.0
    assert host.beesRestingAfterDeath is False

    # Ant Challenge after a prior death + reset waits 10s minus elapsed time since reset.
    monkeypatch.setattr(collectibles, "time", clock)
    host.notePlayerDied()
    clock.now += 8.0
    host.lastResetTime = clock.now
    clock.now += 3.0
    ant_trips = []
    host.travelViaCannon = lambda ctx: (ant_trips.append(clock.now), False)[1]
    before_ant = clock.now
    assert host.antChallenge() is False
    assert ant_trips[0] - before_ant == pytest.approx(7.0)
    assert host.beesRestingAfterDeath is False


def test_vicious_death_records_bee_rest_and_small_remainder_logs_1s(monkeypatch):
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
    host.lastResetTime = clock.now
    clock.now += 9.8
    host.waitForBees(afterDeath=True)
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

    # Execute the exact hive.py reset snippet that clears stale beesRestingAfterDeath.
    source = Path(hive.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    reset_fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "reset")
    stmt = next(n for n in ast.walk(reset_fn) if isinstance(n, ast.If) and "beesRestingAfterDeath" in ast.unparse(n.test))
    ns = {"self": host, "time": clock}
    exec(compile(ast.Module(body=[stmt], type_ignores=[]), str(hive.__file__), "exec"), ns)

    assert host.beesRestingAfterDeath is False
    host.waitForBees(afterDeath=True)
    # Normal non-death wait for 50 bees (4s), not a stale 10s post-death wait.
    assert clock.sleeps == [4]
