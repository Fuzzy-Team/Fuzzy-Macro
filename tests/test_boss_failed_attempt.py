"""A boss attempt that ended without a kill must not start the boss's respawn cooldown.

The fights run the real MobMixin boss code (King Beetle, Tunnel Bear, Coconut Crab) and the real
core saveTiming/getTiming/hasRespawned/bossHeld. Only the clock, the screen reads, the keyboard, the
mouse, the travel and the logger are stand-ins, and the timings file is written under tmp_path.

A fight that really killed the boss but whose defeat message was not read is told apart by the
Keep Old / Replace popup, which only a kill opens, and which only the King Beetle fight reads.
"""
import json
import time as real_time
from types import SimpleNamespace

import numpy as np
import pytest

import modules.macro.core as core
import modules.macro.gather as gather
import modules.macro.mobs as mobs
import modules.macro_loop as macro_loop
import modules.misc.settingsManager as settingsManager
from modules.controls.sleep import INTERRUPT_NONE
from modules.macro.core import macro as MacroCore

# What src/modules/macro_loop.py asks before it queues a boss.
BOSS_COOLDOWNS = {"coconut_crab": 36 * 60 * 60, "king_beetle": 24 * 60 * 60, "tunnel_bear": 48 * 60 * 60}
START = 1_800_000_000.0
POPUP = (400, 300)


class FakeTime:
    """One clock for the fight under test, advanced by the fight's own waits."""

    def __init__(self, now=START):
        self.now = now
        self.settle = None

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        if self.settle is not None:
            # the stand-in for the fight lasting long enough for the detection worker to answer
            deadline = real_time.monotonic() + 5
            while real_time.monotonic() < deadline and not self.settle():
                real_time.sleep(0.005)


class Screen:
    """What the game's blue text says: a defeat message, and how many attempts end in a death."""

    def __init__(self, defeated=False, deaths=0, onRead=None):
        self.defeated = defeated
        self.deaths = deaths
        self.onRead = onRead
        self.reads = 0

    @property
    def pending(self):
        """Whether a message the fight is waiting for has not been read yet."""
        return self.defeated or self.deaths > 0

    def __call__(self):
        self.reads += 1
        if self.onRead is not None:
            self.onRead(self.reads)
        return None


class Fight(MacroCore):
    """The real macro class with its game, input and travel boundaries replaced."""

    def __init__(self, screen):
        self.screen = screen
        self.stopped = False
        self.onMouseDown = None
        self.died = False
        self.bossStatus = None
        self.popup = None
        self.otherMobDefeated = False
        self.popupChecks = 0
        self.setdat = {
            "king_beetle_amulet": "keep",
            "stump_snail_amulet": "keep",
            "gifted_vicious": False,
            "stick_bug_amulet": 0,
            "icicles_beequip": 0,
            "coconut_crab_max_kill_time": 1,
        }
        self.collectCooldowns = {}
        self.webhooks = []
        self.stats = []
        self.resets = []
        self.walks = []
        self.mouseCalls = []
        self.logger = SimpleNamespace(webhook=lambda *args, **kwargs: self.webhooks.append((args, kwargs)))
        self.hourlyReport = SimpleNamespace(addHourlyStat=lambda name, value: self.stats.append((name, value)))
        self.keyboard = SimpleNamespace(
            walk=self._walk,
            tileWalk=self._walk,
            press=lambda *args, **kwargs: None,
            releaseMovement=lambda: self.mouseCalls.append("releaseMovement"),
        )
        self.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600, multi=1)

    def _walk(self, key, seconds, *args, **kwargs):
        self.walks.append((key, seconds))
        self.clock.now += seconds

    # game and travel stand-ins
    def travelToField(self, field, label):
        return True

    def goToField(self, field_key):
        return None

    def runPath(self, path):
        return True

    def blueTextScreen(self):
        return self.screen()

    def blueTextImageSearch(self, text, *args, screen=None):
        if text in ("defeated", "coconutcrab_defeat"):
            return self.screen.defeated
        if text == "died" and self.screen.deaths > 0 and not self.died:
            # one death message per attempt: the next attempt starts from a fresh life
            self.screen.deaths -= 1
            return True
        return False

    def defeatNamesOtherMob(self, mob, screen):
        return self.otherMobDefeated

    def keepOldCheck(self):
        self.popupChecks += 1
        return self.popup

    def moveMouseToDefault(self):
        return None

    def adjustImage(self, *args):
        return None

    def reset(self, **kwargs):
        self.resets.append(kwargs)
        return True

    def set_task_status(self, status, **kwargs):
        pass

    def clear_task_status(self):
        pass


@pytest.fixture
def fight(monkeypatch, tmp_path):
    """A fight instance with its own clock, its own input stand-ins and its own timings file."""
    instance = Fight(Screen())
    clock = FakeTime()
    instance.clock = clock
    clock.settle = lambda: instance.bossStatus is not None or instance.died or not instance.screen.pending or instance.otherMobDefeated
    monkeypatch.setattr(mobs, "time", clock)
    monkeypatch.setattr(core, "time", clock)
    monkeypatch.setattr(gather, "time", clock)
    monkeypatch.setattr(mobs, "sleep", clock.sleep)
    monkeypatch.setattr(mobs, "is_stopped", lambda: instance.stopped)
    monkeypatch.setattr(gather, "is_stopped", lambda: instance.stopped)
    monkeypatch.setattr(mobs, "is_paused", lambda: False)

    def mouseDown():
        instance.mouseCalls.append("down")
        if instance.onMouseDown is not None:
            instance.onMouseDown()

    monkeypatch.setattr(mobs, "mouse", SimpleNamespace(
        mouseDown=mouseDown,
        mouseUp=lambda: instance.mouseCalls.append("up"),
        moveTo=lambda x, y: instance.mouseCalls.append(("move", x, y)),
        click=lambda: instance.mouseCalls.append("click"),
    ))
    monkeypatch.setattr(mobs, "locateImageOnScreen", lambda *args, **kwargs: None)
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    instance.timingsPath = str(tmp_path / "timings.txt")
    # an unrelated entry, so a read of the file is never empty
    settingsManager.saveDict(instance.timingsPath, {"rejoin_every": 0})
    return instance


def saved(fight):
    return settingsManager.readSettingsFile(fight.timingsPath)


def messages(fight):
    return [args[1] for args, _kwargs in fight.webhooks]


def queue_ready(fight, mob):
    """The two questions src/modules/macro_loop.py asks before it runs a boss."""
    return not fight.bossHeld(mob) and fight.hasRespawned(mob, BOSS_COOLDOWNS[mob], applyMobRespawnBonus=True)


def run_time(fight):
    return sum(value for name, value in fight.stats if name == "bug_run_time")


BOSSES = [
    pytest.param("king_beetle", "King Beetle", lambda f: f.kingBeetle(), id="king_beetle"),
    pytest.param("tunnel_bear", "Tunnel Bear", lambda f: f.tunnelBear(), id="tunnel_bear"),
    pytest.param("coconut_crab", "Coconut Crab", lambda f: f.coconutCrab(), id="coconut_crab"),
]


# --- every way a fight can end -----------------------------------------------------------

@pytest.mark.parametrize("mob, label, runner", BOSSES)
def test_a_fight_that_runs_out_of_time_starts_no_cooldown(fight, mob, label, runner):
    fight.screen = Screen()

    runner(fight)

    assert mob not in saved(fight)
    assert "bosses" not in [name for name, _value in fight.stats]
    assert messages(fight)[-1] == f"Time Limit: {label}"
    assert fight.bossHeld(mob) is True
    assert fight.hasRespawned(mob, BOSS_COOLDOWNS[mob], applyMobRespawnBonus=True) is True


@pytest.mark.parametrize("mob, label, runner", BOSSES)
def test_dying_on_both_attempts_starts_no_cooldown(fight, mob, label, runner):
    fight.screen = Screen(deaths=2)

    runner(fight)

    assert mob not in saved(fight)
    assert "bosses" not in [name for name, _value in fight.stats]
    assert messages(fight).count(f"Died to {label}") == 2
    assert fight.bossHeld(mob) is True
    assert fight.hasRespawned(mob, BOSS_COOLDOWNS[mob], applyMobRespawnBonus=True) is True


@pytest.mark.parametrize("mob, label, runner", BOSSES)
def test_dying_once_then_running_out_of_time_starts_no_cooldown(fight, mob, label, runner):
    fight.screen = Screen(deaths=1)

    runner(fight)

    assert mob not in saved(fight)
    assert "bosses" not in [name for name, _value in fight.stats]
    assert messages(fight).count(f"Died to {label}") == 1
    assert messages(fight)[-1] == f"Time Limit: {label}"
    assert fight.bossHeld(mob) is True


@pytest.mark.parametrize("mob, label, runner", BOSSES)
def test_a_kill_starts_the_cooldown(fight, mob, label, runner):
    fight.screen = Screen(defeated=True)

    runner(fight)

    assert saved(fight)[mob] == pytest.approx(fight.clock.now, abs=2)
    assert ("bosses", 1) in fight.stats
    assert messages(fight)[-1] == f"Defeated: {label}"
    assert not getattr(fight, "bossRetryState", {})
    assert fight.hasRespawned(mob, BOSS_COOLDOWNS[mob], applyMobRespawnBonus=True) is False


@pytest.mark.parametrize("mob, label, runner", BOSSES[:2])
def test_another_mob_beaten_on_the_way_does_not_end_the_fight(fight, mob, label, runner):
    fight.screen = Screen(defeated=True)
    fight.otherMobDefeated = True

    runner(fight)

    assert mob not in saved(fight)
    assert ("bosses", 1) not in fight.stats
    assert messages(fight)[-1] == f"Time Limit: {label}"


@pytest.mark.parametrize("text, other", [
    ("Defeated Rhino Beetle!", True),
    ("Defeated King Beetle!", False),
    # two lines close enough to be read together
    ("Defeated Rhino Beetle! Defeated King Beetle!", False),
])
def test_a_defeat_message_is_matched_to_its_boss(monkeypatch, text, other):
    owner = mobs.MobMixin()
    owner.adjustImage = lambda *args: np.zeros((18, 60, 3), np.uint8)
    owner.convertCyrillic = lambda value: value
    # the message is found until its line has been blanked
    owner.blueTextImageSearch = lambda name, screen: (1, (0, 40)) if screen[40].any() else None
    monkeypatch.setattr(mobs.ocr, "ocrRead", lambda *args, **kwargs: [[None, (text, 1.0)]])

    assert owner.defeatNamesOtherMob("kingbeetle", np.full((100, 200, 3), 255, np.uint8)) is other


def test_a_defeat_read_together_with_a_death_survives_the_retry_it_forces(fight):
    """One scan of the Coconut Crab screen can read the death and the defeat message together, and the
    death is handled first, so the retry it starts must not lose the kill the first attempt confirmed."""
    screen = Screen(defeated=True, deaths=1)
    # The defeat message is on the screen with the death message: once the death has been read, every
    # later screen is a clean one, so the retry ends without a defeat.
    screen.onRead = lambda reads: setattr(screen, "defeated", screen.deaths > 0)
    fight.screen = screen

    fight.coconutCrab()

    # the kill counts for the timing and the hold, exactly as in test_a_kill_starts_the_cooldown
    assert saved(fight)["coconut_crab"] == pytest.approx(fight.clock.now, abs=2)
    assert not getattr(fight, "bossRetryState", {})
    assert fight.bossHeld("coconut_crab") is False
    assert fight.hasRespawned("coconut_crab", BOSS_COOLDOWNS["coconut_crab"], applyMobRespawnBonus=True) is False
    # the retry still ran, and the fight's own ending is the same as before
    assert fight.resets == [{"convert": False}, {}]
    assert messages(fight).count("Died to Coconut Crab") == 1
    assert messages(fight)[-1] == "Time Limit: Coconut Crab"
    assert ("bosses", 1) not in fight.stats


def test_the_king_beetle_popup_still_starts_the_cooldown_for_a_missed_defeat_message(fight):
    """The Kill's amulet popup is read in the same fight, and only a kill opens it."""
    fight.screen = Screen()
    fight.popup = POPUP

    fight.kingBeetle()

    assert saved(fight)["king_beetle"] == pytest.approx(fight.clock.now, abs=2)
    assert ("bosses", 1) not in fight.stats
    assert messages(fight)[-1] == "Time Limit: King Beetle"
    assert ("move",) + POPUP in fight.mouseCalls
    assert not getattr(fight, "bossRetryState", {})
    assert fight.hasRespawned("king_beetle", BOSS_COOLDOWNS["king_beetle"], applyMobRespawnBonus=True) is False


@pytest.mark.parametrize("mob, label, runner", BOSSES[1:])
def test_a_popup_on_screen_proves_nothing_for_a_boss_without_an_amulet(fight, mob, label, runner):
    """Tunnel Bear and Coconut Crab never read the popup, so a missed message stays a failed attempt."""
    fight.screen = Screen()
    fight.popup = POPUP

    runner(fight)

    assert fight.popupChecks == 0
    assert mob not in saved(fight)
    assert fight.bossHeld(mob) is True


def test_a_route_that_misses_the_tunnel_is_tried_once_more_without_waiting(fight):
    fight.runPath = lambda path: False

    fight.tunnelBear()

    assert fight.resets == [{"convert": False}, {}]
    assert messages(fight).count("Failed to reach Tunnel Bear") == 2
    assert fight.screen.reads == 0
    assert fight.bossHeld("tunnel_bear")


def test_a_death_on_the_way_in_is_reported_as_a_death(fight):
    def runPath(path):
        fight.died = True
        return False
    fight.runPath = runPath

    fight.tunnelBear()

    assert "Failed to reach Tunnel Bear" not in messages(fight)
    assert messages(fight).count("Died to Tunnel Bear") == 2


@pytest.mark.parametrize("mob, label, runner", BOSSES)
def test_a_travel_failure_starts_no_cooldown_and_no_hold(fight, mob, label, runner):
    fight.travelToField = lambda *args: False

    runner(fight)

    assert mob not in saved(fight)
    assert not getattr(fight, "bossRetryState", {})
    assert fight.resets == []


def tripBackFails(fight):
    """A trip that reaches the boss and a trip back that fails."""
    trips = {"count": 0}

    def travelToField(field, context):
        trips["count"] += 1
        return trips["count"] == 1

    fight.travelToField = travelToField
    return trips


@pytest.mark.parametrize("mob, label, runner", BOSSES)
def test_a_failed_trip_back_after_a_death_still_holds_the_boss(fight, mob, label, runner):
    """The first attempt already fought, so it counts as a failed attempt whether or not the retry is reached."""
    fight.screen = Screen(deaths=1)
    trips = tripBackFails(fight)

    runner(fight)

    assert trips["count"] == 2
    assert messages(fight).count(f"Travelling: {label}") == 1
    assert messages(fight).count(f"Died to {label}") == 1
    assert mob not in saved(fight)
    assert fight.bossRetryState[mob][0] == 1
    assert fight.bossHeld(mob) is True
    assert queue_ready(fight, mob) is False
    assert fight.resets == [{"convert": False}, {}]


def test_failed_trip_back_does_not_answer_an_unrelated_popup(fight):
    fight.screen = Screen(deaths=1)
    fight.popup = POPUP
    fight.setdat["king_beetle_amulet"] = "replace"
    trips = tripBackFails(fight)

    fight.kingBeetle()

    assert trips["count"] == 2
    assert fight.popupChecks == 0
    assert "click" not in fight.mouseCalls
    assert "king_beetle" not in saved(fight)
    assert fight.bossHeld("king_beetle")


def test_coconut_crab_loots_after_reaching_the_field(fight):
    fight.screen = Screen(defeated=True)

    fight.coconutCrab()

    assert ("a", 2) in fight.walks
    assert fight.walks.count(("w", 9)) == 24


def test_a_defeat_read_together_with_a_death_survives_a_failed_trip_back(fight):
    """The kill the first attempt confirmed is saved even when the trip back to the boss fails."""
    fight.screen = Screen(defeated=True, deaths=1)
    # the fight must not look at its own ending until the worker has read both messages
    fight.clock.settle = lambda: fight.bossStatus is not None and fight.died
    fight.bossRetryState = {"coconut_crab": (1, START + 1800)}
    trips = tripBackFails(fight)

    fight.coconutCrab()

    assert trips["count"] == 2
    assert fight.stats.count(("bosses", 1)) == 1
    assert ("a", 2) not in fight.walks
    assert ("w", 9) not in fight.walks
    assert messages(fight).count("Travelling: Coconut Crab") == 1
    assert messages(fight).count("Died to Coconut Crab") == 1
    assert saved(fight)["coconut_crab"] == pytest.approx(fight.clock.now, abs=2)
    assert not getattr(fight, "bossRetryState", {})
    assert fight.bossHeld("coconut_crab") is False
    assert fight.hasRespawned("coconut_crab", BOSS_COOLDOWNS["coconut_crab"], applyMobRespawnBonus=True) is False


def test_a_stop_on_the_trip_back_announces_and_loots_nothing(fight):
    """The first attempt confirmed a defeat, and a Stop on the trip back must not turn it into a loot run."""
    trips = {"count": 0}

    def travelToField(field, context):
        trips["count"] += 1
        if trips["count"] == 2:
            fight.stopped = True
            return False
        return True

    fight.screen = Screen(defeated=True, deaths=1)
    fight.clock.settle = lambda: fight.bossStatus is not None and fight.died
    fight.travelToField = travelToField

    fight.coconutCrab()

    assert trips["count"] == 2
    assert messages(fight) == ["Travelling: Coconut Crab", "Died to Coconut Crab"]
    assert ("a", 2) not in fight.walks
    assert ("bosses", 1) not in fight.stats
    assert "coconut_crab" not in saved(fight)
    assert not getattr(fight, "bossRetryState", {})


def test_a_stop_during_the_fight_writes_no_cooldown_and_no_hold(fight):
    fight.screen = Screen(onRead=lambda reads: setattr(fight, "stopped", reads >= 3))

    fight.tunnelBear()

    assert "tunnel_bear" not in saved(fight)
    assert not getattr(fight, "bossRetryState", {})
    assert fight.resets == []
    assert fight.screen.reads == 3


def test_a_stop_during_the_coconut_crab_fight_leaves_no_mouse_button_down(fight):
    fight.screen = Screen()
    fight.onMouseDown = lambda: setattr(fight, "stopped", True)

    fight.coconutCrab()

    assert fight.mouseCalls[-1] == "up"
    assert "coconut_crab" not in saved(fight)
    assert not getattr(fight, "bossRetryState", {})


def test_an_exception_in_the_fight_writes_no_cooldown_and_no_hold(fight):
    def boom(path):
        raise RuntimeError("the walk path failed")

    fight.runPath = boom

    with pytest.raises(RuntimeError):
        fight.tunnelBear()

    assert "tunnel_bear" not in saved(fight)
    assert not getattr(fight, "bossRetryState", {})
    assert fight.resets == []


def test_an_exception_in_the_coconut_crab_fight_leaves_no_mouse_button_down(fight):
    walks = {"count": 0}

    def boom(key, seconds, *args, **kwargs):
        walks["count"] += 1
        if walks["count"] == 4:
            # the third and fourth walks are inside the pattern, with the mouse button down
            raise RuntimeError("the walk failed")
        fight._walk(key, seconds, *args, **kwargs)

    fight.keyboard.walk = boom

    with pytest.raises(RuntimeError):
        fight.coconutCrab()

    assert fight.mouseCalls.count("down") == 1
    assert fight.mouseCalls[-1] == "up"
    assert "coconut_crab" not in saved(fight)
    assert not getattr(fight, "bossRetryState", {})


# --- the hold ------------------------------------------------------------------------------

def test_the_retry_wait_doubles_and_stops_at_the_maximum(fight):
    waits = []
    for _ in range(5):
        fight.clock.now = START
        fight.screen = Screen()
        fight.tunnelBear()
        waits.append(fight.bossRetryState["tunnel_bear"][1] - fight.clock.now)

    first, maximum = mobs.MobMixin.BOSS_RETRY_FIRST_WAIT, mobs.MobMixin.BOSS_RETRY_MAX_WAIT
    assert waits == [first, 2 * first, 4 * first, maximum, maximum]


def test_a_kill_releases_the_hold_after_a_failed_attempt(fight):
    fight.screen = Screen()
    fight.kingBeetle()
    assert fight.bossHeld("king_beetle") is True

    # still inside the hold the failed attempt left, so only the kill can release it
    fight.screen = Screen(defeated=True)
    fight.kingBeetle()

    assert fight.bossHeld("king_beetle") is False
    assert not getattr(fight, "bossRetryState", {})
    assert saved(fight)["king_beetle"] == pytest.approx(fight.clock.now, abs=2)


def test_a_kill_whose_message_was_missed_releases_the_hold_after_a_failed_attempt(fight):
    fight.screen = Screen()
    fight.kingBeetle()
    assert fight.bossHeld("king_beetle") is True

    fight.screen = Screen()
    fight.popup = POPUP
    fight.kingBeetle()

    assert fight.bossHeld("king_beetle") is False
    assert not getattr(fight, "bossRetryState", {})
    assert saved(fight)["king_beetle"] == pytest.approx(fight.clock.now, abs=2)


def test_the_wait_starts_again_at_the_first_wait_after_a_kill(fight):
    fight.screen = Screen()
    fight.tunnelBear()
    fight.screen = Screen()
    fight.tunnelBear()
    assert fight.bossRetryState["tunnel_bear"][0] == 2

    fight.screen = Screen(defeated=True)
    fight.tunnelBear()
    assert not getattr(fight, "bossRetryState", {})

    fight.clock.now += 60
    fight.screen = Screen()
    fight.tunnelBear()

    first = mobs.MobMixin.BOSS_RETRY_FIRST_WAIT
    assert fight.bossRetryState["tunnel_bear"] == (1, fight.clock.now + first)


def test_a_failed_attempt_is_retried_once_the_wait_is_over(fight):
    fight.screen = Screen()
    fight.tunnelBear()

    deadline = fight.bossRetryState["tunnel_bear"][1]
    assert queue_ready(fight, "tunnel_bear") is False
    fight.clock.now = deadline - 1
    assert queue_ready(fight, "tunnel_bear") is False
    fight.clock.now = deadline
    assert queue_ready(fight, "tunnel_bear") is True


def test_a_boss_that_never_dies_costs_five_attempts_in_ten_hours(fight):
    """A hive that can never beat the boss must not turn the queue into a fight loop."""
    fight.screen = Screen()
    fights = 0
    for _ in range(600):  # one pass a minute for ten hours
        if queue_ready(fight, "king_beetle"):
            fights += 1
            fight.bossStatus = None
            fight.died = False
            fight.kingBeetle()
        fight.clock.now += 60
    assert fights == 5


def test_a_boss_that_never_dies_stops_costing_time_at_the_maximum_wait(fight):
    """Past the fourth failure the wait stops growing, so the count per day is bounded."""
    fight.screen = Screen()
    fights = 0
    for _ in range(1440):  # one pass a minute for a day
        if queue_ready(fight, "tunnel_bear"):
            fights += 1
            fight.bossStatus = None
            fight.died = False
            fight.tunnelBear()
        fight.clock.now += 60
    assert fights == 9


# --- the queue itself ----------------------------------------------------------------------

class StopPasses(Exception):
    pass


class QueueBosses(mobs.MobMixin):
    """What the real task dispatcher runs, with everything but the boss gate replaced."""

    def __init__(self, settings, hold, calls):
        self.setdat = settings
        self.fieldSettings = {}
        self.collectCooldowns = {}
        self.location = "spawn"
        self.night = False
        self.mondoHopped = False
        self.questObservations = {}
        self.questGatherInterruptMobs = {}
        self.questTaskWatchers = {}
        self.deferredQuestObjectives = set()
        self.completedQuestWatchTasks = set()
        self.completedQuestWatchObjectives = set()
        self.keyboard = SimpleNamespace(releaseMovement=lambda: None)
        self.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
        self.status = SimpleNamespace(value="idle")
        self.AFBLIMIT = True
        self._loadedProfile = "test"
        self.bossRetryState = dict(hold)
        self.calls = calls

    def start(self):
        pass

    def applySavedSettings(self):
        return False, False

    def checkAndReloadSettings(self):
        return False

    def clear_task_status(self):
        pass

    def set_task_status(self, *_args, **_kwargs):
        pass

    def clearBlockingPopups(self):
        pass

    def reset(self, convert=True):
        pass

    def gather(self, *_args, **_kwargs):
        return True

    def killMob(self, mob, field):
        self.calls.append(("killMob", mob, field))

    def antChallenge(self):
        self.calls.append(("antChallenge",))

    def stingerHuntDue(self):
        return False

    def stingerHunt(self):
        self.calls.append(("stingerHunt",))

    def hasRespawned(self, *_args, **_kwargs):
        return True

    def hasMobRespawned(self, *_args, **_kwargs):
        return True

    def bugRunAllows(self, *_args, **_kwargs):
        return True

    def pineTapDue(self):
        return False

    def stumpTapDue(self):
        return False

    def hasScheduledRejoinArrived(self):
        return False

    def startQuestTaskWatch(self, *_args, **_kwargs):
        return None

    def placePlanter(self, *_args, **_kwargs):
        return None

    def hasMondoRespawned(self):
        return False

    def closeQuestMenu(self):
        pass

    def tapField(self, *_args, **_kwargs):
        pass

    def rejoin(self, *_args, **_kwargs):
        return False

    def saveTiming(self, *_args, **_kwargs):
        pass

    def kingBeetle(self):
        self.calls.append(("kingBeetle",))

    def tunnelBear(self):
        self.calls.append(("tunnelBear",))

    def coconutCrab(self):
        self.calls.append(("coconutCrab",))


def bugModePass(monkeypatch, tmp_path, mob, hold, fight=None):
    """Run one pass of the real bug-mode queue and return the boss tasks it started."""
    import modules.macro as macroModule

    calls = []
    settings = {
        "macro_mode": "bug",
        "task_list": [f"kill_{mob}"],
        mob: True,
        "stinger_hunt": False,
        "mondo_buff": False,
        "Auto_Field_Boost": False,
        "bees": 50,
    }
    instance = QueueBosses(settings, hold, calls)
    clock = FakeTime() if fight is None else fight.clock
    if fight is not None:
        settings["task_rules"] = {f"kill_{mob}": {"per_hour": 1}}
        instance.kingBeetle = fight.kingBeetle
        fight.noteWork = lambda name: instance.noteWork(name)
    monkeypatch.setattr(macroModule, "macro", lambda *_args, **_kwargs: instance)
    monkeypatch.setattr(macroModule, "regularMobTypesInFields", {})
    monkeypatch.setattr(macroModule, "fieldBoosterData", {})
    monkeypatch.setattr(macroModule, "collectData", {})
    monkeypatch.setattr(mobs, "time", clock)
    monkeypatch.setattr(macro_loop, "startPlanterClock", lambda _run: None)
    monkeypatch.setattr(macro_loop, "start_hang_watchdog", lambda _path: None)
    monkeypatch.setattr(macro_loop, "is_stopped", lambda: fight is not None and fight.stopped)
    monkeypatch.setattr(macro_loop, "paused_seconds", lambda: 0.0)
    monkeypatch.setattr(macro_loop, "arm_interrupts", lambda: None)
    monkeypatch.setattr(macro_loop, "disarm_interrupts", lambda: None)
    monkeypatch.setattr(macro_loop.mouse, "mouseUp", lambda: None)
    monkeypatch.setattr(macro_loop.mouse, "click", lambda *_a, **_k: None)
    monkeypatch.setattr(macro_loop, "time", SimpleNamespace(time=clock.time, sleep=clock.sleep, localtime=real_time.localtime))
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))

    passes = {"count": 0}

    def onPass():
        passes["count"] += 1
        if passes["count"] > 1:
            raise StopPasses()

    monkeypatch.setattr(macro_loop, "wait_while_paused", onPass)
    try:
        macro_loop._run_macro(SimpleNamespace(value="idle"), None, SimpleNamespace(value=0),
                              SimpleNamespace(value=2), SimpleNamespace(value=INTERRUPT_NONE))
    except StopPasses:
        pass
    return [call[0] for call in calls]


@pytest.mark.parametrize("stop", [True, False])
def test_king_beetle_attempt_counts_once_even_if_stopped_during_popup_check(monkeypatch, tmp_path, fight, stop):
    history = tmp_path / "task_rule_history.json"
    at_poll = []

    def check_popup():
        if not at_poll:
            at_poll.append(json.loads(history.read_text()) if history.exists() else {})
        fight.stopped = stop
        return None if stop else POPUP

    fight.keepOldCheck = check_popup
    bugModePass(monkeypatch, tmp_path, "king_beetle", {}, fight)

    after = json.loads(history.read_text()) if history.exists() else {}
    assert [len(data.get("kill_king_beetle", [])) for data in (at_poll[0], after)] == [1, 1]
    assert ("king_beetle" in saved(fight)) is not stop
    assert fight.bossHeld("king_beetle") is stop


QUEUE_BOSSES = [
    pytest.param("king_beetle", "kingBeetle", id="king_beetle"),
    pytest.param("tunnel_bear", "tunnelBear", id="tunnel_bear"),
    pytest.param("coconut_crab", "coconutCrab", id="coconut_crab"),
]


@pytest.mark.parametrize("mob, task", QUEUE_BOSSES)
def test_the_queue_holds_a_boss_after_a_failed_attempt(monkeypatch, tmp_path, mob, task):
    assert bugModePass(monkeypatch, tmp_path, mob, {mob: (1, START + 1800)}) == []


@pytest.mark.parametrize("mob, task", QUEUE_BOSSES)
def test_the_queue_runs_a_boss_once_the_hold_is_over(monkeypatch, tmp_path, mob, task):
    assert bugModePass(monkeypatch, tmp_path, mob, {mob: (1, START - 1)}) == [task]
