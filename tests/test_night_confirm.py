from pathlib import Path
from types import SimpleNamespace

import cv2
import pytest

from modules.macro import events

# Strips of a live Beesmas run: at night a hive balloon and stepping paths hide the floor in the
# middle of the view, and by day the same floor is lit.
NIGHT = "night-floor-balloon.png"
DAY = "day-floor.png"


@pytest.mark.parametrize("capture, night", [(NIGHT, True), (DAY, False)])
def test_confirms_night_from_floor_anywhere_across_the_view(monkeypatch, capture, night):
    view = cv2.cvtColor(cv2.imread(str(Path(__file__).with_name(capture))), cv2.COLOR_BGR2BGRA)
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
