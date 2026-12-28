"""A Sticker Sprout trip that ends in a stop must leave the sprout available."""
import types

import pytest

from modules.controls import sleep as sleepModule
from modules.macro import sprouts as sproutsModule
from modules.macro.core import macro as MacroCore


class FixedNoon:
    """A daytime clock, so the scheduled window (02:30 plus 3 hours) never covers a test."""

    @staticmethod
    def now():
        return types.SimpleNamespace(hour=12, minute=0, second=0)


class FakeLogger:
    """Records the travel message and reads readiness back at the moment it is sent."""

    def __init__(self, macro):
        self.calls = []
        self.macro = macro

    def webhook(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        self.macro.readyDuringMessage = self.macro.stickerSproutReady()
        if self.macro.raiseDuringMessage is not None:
            raise self.macro.raiseDuringMessage


class FakeMacro(sproutsModule.SproutMixin):
    hasRespawned = MacroCore.hasRespawned

    def __init__(self):
        self.setdat = {"sticker_sprout_watch": True, "sticker_sprout_gather_minutes": 8}
        self.collectCooldowns = {"sticker_sprout": 3 * 60 * 60}
        self.stickerSproutDetectedAt = 0.0
        self.stickerSproutInterruptRequested = False
        self.status = types.SimpleNamespace(value="idle")
        self.logger = FakeLogger(self)
        self.trips = []
        self.timingsSeenDuringTrip = []
        self.webhooksBeforeTrip = 0
        self.readyDuringTrip = None
        self.readyDuringNote = None
        self.readyDuringMessage = None
        self.readyDuringWrite = None
        self.interruptRequestedDuringTrip = None
        self.noted = []
        self.stopDuringTrip = False
        self.raiseDuringTrip = None
        self.raiseDuringMessage = None
        self.raiseDuringWrite = None

    def getTiming(self, name):
        return self.timings.get(name, 0)

    def noteWork(self, name):
        self.noted.append(name)
        self.readyDuringNote = self.stickerSproutReady()

    def gather(self, field, settings):
        self.trips.append((field, dict(settings)))
        self.timingsSeenDuringTrip = dict(self.timings)
        self.webhooksBeforeTrip = len(self.logger.calls)
        self.readyDuringTrip = self.stickerSproutReady()
        self.interruptRequestedDuringTrip = self.stickerSproutInterruptRequested
        if self.stopDuringTrip:
            self.runState.value = 0
        if self.raiseDuringTrip is not None:
            raise self.raiseDuringTrip

    def taskHeld(self, name):
        return False

    def readBlueText(self, includePopups=False):
        return ""


@pytest.fixture
def macro(tmp_path, monkeypatch):
    timings = {}
    instance = FakeMacro()
    instance.timings = timings
    instance.runState = types.SimpleNamespace(value=2)
    monkeypatch.setattr(sleepModule, "_run_state", instance.runState)
    monkeypatch.setattr(sproutsModule, "datetime", FixedNoon)
    monkeypatch.setattr(sproutsModule.settingsManager, "getUserDataPath", lambda filename: str(tmp_path / filename))

    def save(setting, value, path):
        # Read before the cooldown lands, so the test sees what a scan would have seen during the write.
        instance.readyDuringWrite = instance.stickerSproutReady()
        if instance.raiseDuringWrite is not None:
            raise instance.raiseDuringWrite
        timings[setting] = value
        return True

    monkeypatch.setattr(sproutsModule.settingsManager, "saveSettingFile", save)
    return instance


def test_finished_trip_starts_the_cooldown_and_notes_the_work(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    assert macro.collectStickerSprout() is True
    assert macro.timings["sticker_sprout"] == 1_000_000.0
    assert macro.stickerSproutDetectedAt == 0
    assert macro.noted == ["sticker_sprout"]


def test_work_is_noted_before_the_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.raiseDuringTrip = RuntimeError("rejoin to Hive Hub failed")

    with pytest.raises(RuntimeError):
        macro.collectStickerSprout()
    assert macro.noted == ["sticker_sprout"]


def test_cooldown_is_not_written_before_the_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    macro.collectStickerSprout()
    assert "sticker_sprout" not in macro.timingsSeenDuringTrip


def test_travel_message_is_sent_before_the_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    macro.collectStickerSprout()
    assert macro.trips
    assert macro.webhooksBeforeTrip >= 1
    assert macro.logger.calls[0][0][0] == "Sticker Sprout"


def test_anchor_is_the_detection_time_not_the_end_of_the_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_300.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    macro.collectStickerSprout()
    assert macro.timings["sticker_sprout"] == 1_000_000.0


def test_trip_settings_are_unchanged(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    macro.collectStickerSprout()
    assert macro.trips == [("hive hub", {"mins": 8, "infinite_gather": False, "backpack": 100, "return": "rejoin"})]


def test_a_trip_in_progress_is_not_ready_again(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    macro.collectStickerSprout()
    assert macro.readyDuringTrip is False


def test_the_setup_before_the_trip_is_not_ready_again(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    macro.collectStickerSprout()
    assert macro.readyDuringNote is False
    assert macro.readyDuringMessage is False


def test_the_cooldown_is_written_before_the_trip_is_released(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    macro.collectStickerSprout()
    assert macro.readyDuringWrite is False


def test_stop_during_the_trip_leaves_the_sprout_available(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.stopDuringTrip = True

    assert macro.collectStickerSprout() is False
    assert "sticker_sprout" not in macro.timings
    assert macro.stickerSproutReady() is True


def test_stop_during_the_trip_keeps_the_detection_time(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.stopDuringTrip = True

    macro.collectStickerSprout()
    assert macro.stickerSproutDetectedAt == 1_000_000.0


def test_a_raised_trip_still_starts_the_cooldown(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.raiseDuringTrip = RuntimeError("rejoin to Hive Hub failed")

    with pytest.raises(RuntimeError):
        macro.collectStickerSprout()
    assert macro.timings["sticker_sprout"] == 1_000_000.0
    assert macro.stickerSproutDetectedAt == 0
    assert macro.stickerSproutReady() is False


def test_a_stop_that_surfaces_as_an_exception_leaves_the_sprout_available(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.stopDuringTrip = True
    macro.raiseDuringTrip = RuntimeError("stop was requested during the trip")

    with pytest.raises(RuntimeError):
        macro.collectStickerSprout()
    assert "sticker_sprout" not in macro.timings
    assert macro.stickerSproutDetectedAt == 1_000_000.0
    assert macro.stickerSproutReady() is True


def test_a_failed_setup_still_starts_the_cooldown(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.raiseDuringMessage = RuntimeError("the message queue is full")

    with pytest.raises(RuntimeError):
        macro.collectStickerSprout()
    assert macro.trips == []
    assert macro.timings["sticker_sprout"] == 1_000_000.0
    assert getattr(macro, "stickerSproutTripActive", False) is False
    assert macro.stickerSproutReady() is False


def test_a_later_trip_starts_after_a_finished_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0

    macro.collectStickerSprout()
    assert getattr(macro, "stickerSproutTripActive", False) is False
    macro.timings.clear()
    macro.stickerSproutDetectedAt = 1_000_010.0

    assert macro.collectStickerSprout() is True
    assert len(macro.trips) == 2


def test_a_later_trip_starts_after_a_raised_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.raiseDuringTrip = RuntimeError("rejoin to Hive Hub failed")

    with pytest.raises(RuntimeError):
        macro.collectStickerSprout()
    assert getattr(macro, "stickerSproutTripActive", False) is False
    macro.timings.clear()
    macro.stickerSproutDetectedAt = 1_000_010.0
    macro.raiseDuringTrip = None

    assert macro.collectStickerSprout() is True
    assert len(macro.trips) == 2


def test_a_failed_cooldown_write_still_releases_the_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.raiseDuringWrite = PermissionError("timings.txt is read-only")

    with pytest.raises(PermissionError):
        macro.collectStickerSprout()
    assert macro.trips
    assert getattr(macro, "stickerSproutTripActive", False) is False
    assert macro.stickerSproutReady() is True


def test_the_interrupt_request_is_cleared_before_the_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.stickerSproutDetectedAt = 1_000_000.0
    macro.stickerSproutInterruptRequested = True

    macro.collectStickerSprout()
    assert macro.interruptRequestedDuringTrip is False


def test_not_ready_makes_no_trip(macro, monkeypatch):
    monkeypatch.setattr(sproutsModule.time, "time", lambda: 1_000_010.0)
    macro.setdat["sticker_sprout_watch"] = False

    assert macro.collectStickerSprout() is False
    assert macro.trips == []
    assert macro.timings == {}
