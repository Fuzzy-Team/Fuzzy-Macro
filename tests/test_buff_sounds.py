import io
import wave
from array import array
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

pytest.importorskip("mss")
from modules.macro import events
from modules.misc import tones
from modules.reports.buffs import BuffDetector


@pytest.fixture
def scan(monkeypatch):
    """Runs one buff scan per (seconds, level) and returns when a sound played."""
    def run(settings, steps):
        now, played = [0], []
        monkeypatch.setattr(events, "time", SimpleNamespace(time=lambda: now[0]))
        monkeypatch.setattr(events, "playTone", lambda *args: played.append(now[0]))
        macro = events.EventDetectionMixin()
        macro.setdat, macro.status = settings, SimpleNamespace(value="")
        macro.tadAltSync = SimpleNamespace(buff_states_enabled=lambda: False)
        macro.gummyballLevel, macro.gummyballLastSeen, macro.gummyballSoundAt = None, 0, None
        macro.captureBuffBand = lambda: None
        for seconds, level in steps:
            now[0] = seconds
            macro.buffBarShown = lambda: level != "covered"
            macro.detectGummyballLevel = lambda _screen: None if level == "covered" else level
            macro.scanGummyballBuff()
        return played
    return run


@pytest.mark.parametrize("settings, steps, played", [
    ({"buff_sound": "off", "ping_gummyball": False}, [(1, "9x")], []),
    ({"buff_sound": "once"}, [(1, "8x"), (5, None), (9, "8x"), (20, "9x"), (30, "8x")], [1]),  # flicker and level changes
    ({"buff_sound": "once"}, [(1, "8x"), (18, None), (30, "8x")], [1, 30]),  # gone, then a new buff
    ({"buff_sound": "once"}, [(1, "8x"), (18, "covered"), (40, "covered"), (50, "8x")], [1]),
    ({"buff_sound": "once", "buff_sound_gummyball": "9x"}, [(1, "8x"), (9, "9x")], [9]),
    ({"buff_sound": "repeat"}, [(1, "8x"), (6, "8x"), (11, "8x"), (22, None), (25, "8x")], [1, 11, 25]),
])
def test_when_the_gummyball_sound_plays(scan, settings, steps, played):
    assert scan(settings, steps) == played


@pytest.mark.parametrize("image, scale", [("buff-bar-retina.png", 2)])
def test_a_covered_buff_bar_is_told_from_one_in_view(image, scale):
    strip = cv2.imread(str(Path(__file__).parent / image))[:45 * scale]
    band = np.zeros((events.BUFF_BAND_HEIGHT * scale, strip.shape[1], 3), np.uint8)
    macro = events.EventDetectionMixin()
    macro.robloxWindow, macro.buffDetector = SimpleNamespace(yOffset=0), BuffDetector(SimpleNamespace(isRetina=scale == 2))
    macro.captureBuffBand = lambda: band
    assert not macro.buffBarShown()
    band[33 * scale:33 * scale + len(strip)] = strip
    assert macro.buffBarShown()


def test_a_tone_is_a_playable_file_at_the_chosen_volume():
    def peak(name, volume):
        with wave.open(io.BytesIO(tones.toneWav(name, volume))) as file:
            assert file.getnframes() > 0
            return max(array("h", file.readframes(file.getnframes())))

    for name in tones.TONES:
        assert peak(name, 0) == 0 < peak(name, 100)
        assert peak(name, 25) == pytest.approx(peak(name, 100) / 4, rel=0.01)
    assert peak("missing", "x") == pytest.approx(peak("chime", 50), rel=0.01)
