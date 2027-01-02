from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.controls.sleep import InterruptRequested
from modules.macro import core, mobs


@pytest.mark.parametrize("fights, trips, done", [
    (["died"] * 9, 4, True),
    (["died", "defeated"], 2, True),
    (["died"], 2, False),  # stopped on the second trip
], ids=["gives-up", "second-try", "stopped"])
def test_mondo_is_left_alone_after_three_more_deaths(monkeypatch, fights, trips, done):
    """Giving up saved no time, so Mondo was still due and the macro set off again for the rest of the 10 minutes."""
    now, stopped, timings, fights = [100_000.0], [False], {}, list(fights)
    monkeypatch.setattr(mobs, "is_stopped", lambda: stopped[0])
    monkeypatch.setattr(mobs, "sleep", lambda seconds: None)
    monkeypatch.setattr(mobs, "time", SimpleNamespace(sleep=lambda seconds: None))
    monkeypatch.setattr(core, "time", SimpleNamespace(time=lambda: now[0]))

    class Host(mobs.MobMixin):
        hasRespawned = core.macro.hasRespawned
        setdat = {"mondo_buff_damage": False, "mondo_buff_loot": True, "mondo_loot_times": 1, "mondo_buff_hop": False,
                  "mondo_prep_time": 0, "gifted_vicious": False, "stick_bug_amulet": 0, "icicles_beequip": 0}
        logger = MagicMock()
        keyboard = MagicMock()
        hourlyReport = MagicMock()
        travelToField = MagicMock(return_value=True)
        walkPath = lambda self, folder, place: None
        getCurrentMinute = lambda self: 5
        getTiming = lambda self, name: timings.get(name, 0)
        saveTiming = lambda self, name: timings.__setitem__(name, now[0])

        def __getattr__(self, name):  # shift lock, status and reset
            return lambda *args, **kwargs: True

        def mondoFight(self):
            if not fights:
                stopped[0] = True
                return "stopped"
            return fights.pop(0)

    host = Host()
    assert host.hasMondoRespawned()
    host.collectMondoBuff()
    assert host.travelToField.call_count == trips
    assert host.hasMondoRespawned() is not done
    now[0] += 20 * 60 + 1
    assert host.hasMondoRespawned()


def test_a_skip_while_collecting_mondo_tokens_turns_shift_lock_off(monkeypatch):
    """Nothing after it turned Shift Lock off, so the camera and the next walks were wrong."""
    held = [False]

    def sleep(seconds):
        if seconds == 3:
            raise InterruptRequested("skip")
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs, "sleep", lambda seconds: None)
    monkeypatch.setattr(mobs, "time", SimpleNamespace(sleep=sleep, perf_counter=lambda: 0))

    class Host(mobs.MobMixin):
        setdat = {"mondo_buff_damage": False, "mondo_buff_loot": False, "mondo_buff_wait": 5, "mondo_collect_token": True,
                  "mondo_buff_hop": False, "mondo_prep_time": 0}
        logger = MagicMock()
        keyboard = MagicMock()
        travelViaCannon = MagicMock(return_value=True)
        enableShiftLock = lambda self: held.__setitem__(0, True)
        releaseShiftLock = disableShiftLock = lambda self: held.__setitem__(0, False)

        def __getattr__(self, name):
            return lambda *args, **kwargs: True

    with pytest.raises(InterruptRequested):
        Host().collectMondoBuff()
    assert held == [False]
