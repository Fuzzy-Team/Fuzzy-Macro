import cv2
import numpy as np
import pytest

from modules.controls.sleep import InterruptRequested
from modules.macro import screen
from modules.screen import imageSearch

ENERGY = "Bumble Bee is out of energy! It's going to sleep."


@pytest.fixture
def host(monkeypatch):
    host = screen.ScreenMixin()
    host.robloxWindow = type("Window", (), {"display_type": "retina"})()
    monkeypatch.setattr(imageSearch, "getScreenData", lambda: {"display_type": "retina"})
    return host


def message(host, scale=1):
    """The picture with its last letters missing, so it matches about as well as another line with a yellow face."""
    picture = host.adjustImage("./images/blue", "died")[:, :, :3].copy()
    picture[:, 95:] = picture[2, 60]
    return cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("scale, gap", [(1, 36), (1, 60), (0.5, 20), (1.05, 38)])
@pytest.mark.parametrize("messages, died", [
    (["You died! Your bees need a rest."], True),
    ([ENERGY], False),
    ([ENERGY, "You died!"], True),
    (["You died!", ENERGY], True),
    ([ENERGY, "Shocked Bee is out of energy! It's going to sleep."], False),
    ([ENERGY] * 6 + ["You died!"], True),
    (["Yoldicd!"], True),  # misread letters
    (["\u0423\u043eu di\u0435d!"], True),  # Cyrillic letters that look the same
    (["l died"], True),
    (["You dour bees are resting."], True),  # letters missing in the middle
    ([""], True),  # the text couldn't be read
    ([None], True),  # text reading failed
], ids=["died", "energy", "energy-above", "energy-below", "two-energy", "many-energy", "misread", "cyrillic", "cut", "gap", "unreadable",
        "read-fails"])
def test_only_a_death_message_counts_as_a_death(monkeypatch, host, messages, died, scale, gap):
    """A bee that ran out of energy ended the gather as a death: that line starts with a yellow face too."""
    line = message(host, scale)
    height, width = line.shape[:2]
    frame = np.zeros((gap * len(messages) + 80, 600, 3), np.uint8)
    for i in range(len(messages)):
        top = 20 + i * gap
        frame[top:top + height, 100:100 + width] = line
        frame[top:top + height, 590] = i + 1  # tells the fake reader which message it was given
    original = frame.copy()

    def read(img, bgr):
        rows = np.bincount(np.asarray(img)[:, -10, 0], minlength=3)[1:]
        assert sorted(rows)[-2] <= 4 * scale + 1  # the edge can hold a sliver of the next message
        text = messages[rows.argmax()]
        if text is None:
            raise RuntimeError("no engine")
        return [[[[0, 0], [1, 0], [1, 1], [0, 1]], (text, 1.0)]] if text else []

    monkeypatch.setattr(screen.ocr, "ocrRead", read)
    assert bool(host.blueTextImageSearch("died", screen=frame)) is died
    assert (frame == original).all()  # other messages are looked for in the same frame

    host.blueTextScreen = lambda: frame
    assert bool(host.blueTextImageSearch("died")) is died


def test_a_clear_death_message_is_not_read(monkeypatch, host):
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda *args, **kwargs: pytest.fail("read"))
    picture = host.adjustImage("./images/blue", "died")[:, :, :3]
    assert host.blueTextImageSearch("died", screen=np.pad(picture, ((40, 40), (40, 40), (0, 0))))


def test_a_stop_while_the_line_is_read_still_stops(monkeypatch, host):
    def stop(*args, **kwargs):
        raise InterruptRequested("skip")

    monkeypatch.setattr(screen.ocr, "ocrRead", stop)
    with pytest.raises(InterruptRequested):
        host.blueTextImageSearch("died", screen=np.pad(message(host), ((40, 40), (40, 40), (0, 0))))
