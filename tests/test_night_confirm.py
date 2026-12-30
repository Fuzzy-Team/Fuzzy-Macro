from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.macro import events, sprouts, vicious

# Strips of a live Beesmas run: at night a hive balloon and stepping paths hide the floor in the
# middle of the view, and by day the same floor is lit.
NIGHT = "night-floor-balloon.png"
DAY = "day-floor.png"


def strip(capture):
    return cv2.imread(str(Path(__file__).with_name(capture)))


def day_floor_at_one_side(middle):
    """The middle column as given, with lit floor from the day strip to the left of it."""
    view = strip(NIGHT)
    view[:, 760:1160] = middle
    view[:, :400] = strip(DAY)[:, 390:790]
    return view


@pytest.mark.parametrize("view, night", [
    (lambda: strip(NIGHT), True),
    (lambda: strip(DAY), False),
    # Lit floor anywhere still rules out night floor found only at the sides
    (lambda: np.vstack([strip(NIGHT), strip(DAY)]), False),
    # but not night floor in the middle
    (lambda: day_floor_at_one_side(strip(NIGHT)[:, 240:640]), True),
], ids=["night-hidden-middle", "day", "lit-floor-vetoes-sides", "night-middle"])
def test_confirms_night_from_the_floor(monkeypatch, view, night):
    view = cv2.cvtColor(view(), cv2.COLOR_BGR2BGRA)
    height, width = view.shape[:2]
    monkeypatch.setattr(events.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(events, "mssScreenshotNP",
                        lambda x, y, w, h: view[y:y + h, x:x + w].copy())

    class Host(events.EventDetectionMixin):
        robloxWindow = SimpleNamespace(mx=0, my=0, mw=width, mh=height)
        keyboard = SimpleNamespace(press=lambda key: None)
        logger = SimpleNamespace(webhook=lambda *a, **k: None)

        def reset(self, convert):
            pass

        def _skyLooksNight(self):
            return False

    assert Host().confirmNight() is night


def night_host(monkeypatch, vicFields=("rose",), beansUsed=0):
    """The real night detector, Stinger Hunt and Moon Sprouts check, on a clock that only the test moves."""
    now = [1000.0]
    monkeypatch.setattr(events.time, "time", lambda: now[0])
    monkeypatch.setattr(events, "mssScreenshotNP", lambda x, y, w, h: np.zeros((h, w, 4), np.uint8))
    monkeypatch.setattr(vicious, "is_stopped", lambda: False)

    class Host(events.EventDetectionMixin, vicious.ViciousMixin, sprouts.SproutMixin):
        setdat = {"stinger_hunt": True, "sprouts_enable": True, "moon_sprouts_enable": True, "moon_sprouts_count": 2}
        robloxWindow = SimpleNamespace(mx=0, my=0, mw=600, mh=400, multi=1)
        canDetectNight = converting = True
        night = huntedThisNight = False
        nightEndsAt = nightDetectStreaks = 0
        location = "spawn"
        logger = SimpleNamespace(webhook=lambda *a, **k: None)
        hourlyReport = SimpleNamespace(addHourlyStat=lambda *a: None)
        hunts = 0

        def __getattr__(self, name):  # travel and status helpers
            return lambda *a, **k: True

        def viciousResetCamera(self):
            pass

        def viciousSearchRoute(self):
            self.hunts += 1

        def reset(self, **kwargs):
            return True

    host = Host()
    host.vicFields = list(vicFields)
    host.sproutBeansUsed = host.moonSproutsStart = beansUsed
    return host, now


def fall_night(host, now):
    """The detector needs five dark views in a row, after the last night has run out."""
    now[0] += 201
    for _ in range(5):
        host.detectNight()
        now[0] += 1


def test_moon_sprouts_are_planted_in_a_night_that_was_hunted(monkeypatch):
    host, now = night_host(monkeypatch)
    planted = []
    host.gather = lambda field, override: planted.append(override["sprout_max_beans_per_gather"])
    fall_night(host, now)
    assert host.stingerHuntDue()
    host.stingerHunt()
    assert host.hunts == 1 and not host.stingerHuntDue()  # one hunt a night
    assert host.collectSprouts() and planted == [2]


def test_each_night_gets_its_own_hunt(monkeypatch):
    host, now = night_host(monkeypatch)
    fall_night(host, now)
    host.stingerHunt()
    now[0] += 201
    host.canDetectNight = False
    host.detectNight()  # the night has run out
    assert not host.night and not host.stingerHuntDue()
    host.canDetectNight = True
    fall_night(host, now)
    assert host.stingerHuntDue()


def test_a_hunt_with_no_field_ticked_is_never_due(monkeypatch):
    host, now = night_host(monkeypatch, vicFields=())
    fall_night(host, now)
    assert host.night and not host.stingerHuntDue()
    assert not host.stingerHunt() and host.night  # the other night tasks still run
