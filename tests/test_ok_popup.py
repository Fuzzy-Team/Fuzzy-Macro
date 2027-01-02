"""A message such as "The trade was canceled" has only an OK button, and stays through a reset."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.macro import screen

FRAME, PANEL, GREEN, RED = (255, 131, 50), (168, 87, 34), (43, 119, 27), (40, 40, 200)  # BGR, as in the game


def popup(multi=1, buttons=((0, 164, GREEN),), panel=PANEL, warmer=False):
    """The game with grass behind it and a message in the middle. buttons: distance from the middle, width, color."""
    game = np.full((900, 1440, 3), (60, 140, 70), np.uint8)
    cv2.rectangle(game, (500, 350), (939, 543), FRAME, -1)
    cv2.rectangle(game, (520, 370), (919, 467), panel, -1)
    cv2.putText(game, "The trade was canceled", (560, 425), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    for offset, width, color in buttons:
        cv2.rectangle(game, (720 + offset - width // 2, 482), (720 + offset + width // 2, 531), color, -1)
        cv2.putText(game, "OK", (700 + offset, 516), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    if warmer:  # how a wide color screen on a Mac shows it
        blue, green, red = [game[..., channel].astype(float) for channel in range(3)]
        game = np.stack([blue * .9 + green * .07, green * .97 + red * .03, red * .82 + green * .18], axis=2).astype(np.uint8)
    return cv2.resize(game, None, fx=multi, fy=multi, interpolation=cv2.INTER_NEAREST)


def player(monkeypatch, game, multi=1, reads="OK"):
    host = screen.ScreenMixin()
    host.run = None
    host.robloxWindow = SimpleNamespace(mx=100, my=50, mw=1440, mh=900, yOffset=0, multi=multi)
    host.events = []
    host.logger = SimpleNamespace(webhook=lambda title, desc, *args, **kwargs: host.events.append(desc))
    monkeypatch.setattr(screen, "captureRegionBGR", lambda x, y, w, h: game[int(y - 50) * multi:int(y - 50 + h) * multi, int(x - 100) * multi:int(x - 100 + w) * multi])
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda image: [(None, (reads, 1.0))] if reads else [])
    monkeypatch.setattr(screen, "is_stopped", lambda: False)
    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(screen, "mouse", SimpleNamespace(moveTo=lambda x, y: host.events.append((x, y)), moveBy=lambda *args: None,
                                                         click=lambda: host.events.append("click")))
    return host


@pytest.mark.parametrize("multi", [1, 2])
@pytest.mark.parametrize("warmer", [False, True])
@pytest.mark.parametrize("reads", ["OK", "0K", ""])
def test_the_ok_of_a_message_is_clicked(monkeypatch, multi, warmer, reads):
    host = player(monkeypatch, popup(multi, warmer=warmer), multi, reads)
    host._noButton = lambda: None
    host.clearBlockingPopups()
    note, (x, y), click = host.events
    assert "OK" in note and click == "click"
    assert abs(x - 820) <= 1 and abs(y - 556) <= 1


@pytest.mark.parametrize("game, reads", [
    (popup(buttons=((-90, 150, GREEN), (90, 150, RED))), "Yes"),
    (popup(buttons=((-90, 150, GREEN), (90, 150, GREEN))), ""),
    (popup(buttons=((0, 100, GREEN), (105, 100, RED))), ""),
    (popup(buttons=()), ""),
    (popup(buttons=((-90, 150, GREEN),)), ""),
    (popup(panel=FRAME), "OK"),
    (popup(), "Buy"),
    (np.full((900, 1440, 3), (60, 140, 70), np.uint8), ""),
])
def test_other_buttons_are_left_alone(monkeypatch, game, reads):
    host = player(monkeypatch, game, reads=reads)
    assert host.clickOK() is False
    assert host.events == []


def test_a_reader_that_fails_does_not_end_the_macro(monkeypatch):
    host = player(monkeypatch, popup())
    monkeypatch.setattr(screen.ocr, "ocrRead", lambda image: 1 / 0)
    assert host.clickOK() is True
