from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.macro import core, mobs
from modules.macro.linked import LinkMixin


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

    class Host(LinkMixin, mobs.MobMixin):
        hasRespawned = core.macro.hasRespawned
        setdat = {"mondo_buff_damage": False, "mondo_buff_loot": True, "mondo_loot_times": 1, "mondo_buff_hop": False,
                  "mondo_prep_time": 0, "gifted_vicious": False, "stick_bug_amulet": 0, "icicles_beequip": 0}
        logger = MagicMock()
        keyboard = MagicMock()
        hourlyReport = MagicMock()
        travelViaCannon = MagicMock(return_value=True)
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
    assert host.travelViaCannon.call_count == trips
    assert host.hasMondoRespawned() is not done
    now[0] += 20 * 60 + 1
    assert host.hasMondoRespawned()
