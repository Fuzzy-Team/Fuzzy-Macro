from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.screen import imageSearch

OCTO = Path(__file__).parents[1] / "settings/defaults/patterns/octo.py"


@pytest.mark.parametrize("spot", [(720, 90), (820, 150), (600, 60), None])
@pytest.mark.parametrize("scale", [1, 2])
def test_octo_walks_to_the_same_spot_on_a_retina_display(monkeypatch, scale, spot):
    """A Retina screenshot has twice the pixels, and the spot in it was read as a place in the window."""
    shot = np.zeros((900 * scale, 1440 * scale, 4), np.uint8)
    if spot is not None:
        x, y = spot[0] * scale, spot[1] * scale
        shot[y:y + 4 * scale, x:x + 4 * scale] = (255, 216, 1, 255)
    monkeypatch.setattr(imageSearch, "mssScreenshotNP", lambda *region: shot)
    walked, held = [0.0, 0.0], []
    steps = {"d": (0, 1), "a": (0, -1), "w": (1, 1), "s": (1, -1)}

    def tileWait(distance):
        for key in held:
            axis, sign = steps[key]
            walked[axis] += sign * distance / (1.414 if len(held) > 1 else 1)

    keyboard = SimpleNamespace(tileWait=tileWait, press=lambda key: None, keyDown=lambda key, _: held.append(key),
                               keyUp=lambda key, _: key in held and held.remove(key))
    macro = SimpleNamespace(keyboard=keyboard, robloxWindow=SimpleNamespace(mx=0, my=0, mw=1440, mh=900))
    source = OCTO.read_text(encoding="utf-8")
    walk = source[:source.index("for distance, *keys in octo_moves():")]  # without the fixed route after it
    exec(compile(walk, str(OCTO), "exec"), dict(self=macro, width=3, rotup="pageup", cv2=cv2, octo_started=True,
                                                mssScreenshotNP=lambda *region: shot))
    want = [0, 0] if spot is None else [(spot[0] - 720) / 900 * 17, -(spot[1] + 360 - 450) / 900 * 16]
    assert walked == pytest.approx(want, abs=0.02)
