from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.macro import events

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
