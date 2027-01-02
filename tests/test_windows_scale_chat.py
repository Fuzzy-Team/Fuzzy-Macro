"""Only click the outlined (closed) chat button, not its filled counterpart or the menu."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.macro import vicious
from test_windows_scale import windows, show


@pytest.mark.parametrize("percent", [125, 150, 175, 200, 225])
@pytest.mark.parametrize("shift", [(0, 0), (1, 1), (1, 2)])
@pytest.mark.parametrize("state", ["closed", "open", "missing"])
def test_chat_button(monkeypatch, percent, shift, state):
    windows(monkeypatch, percent, (-1920, 40, 1920, 1080))
    bar = np.full((200, 400, 4), (18, 18, 18, 255), np.uint8)
    white, dark = (246, 246, 246, 255), (18, 18, 18, 255)
    for y in (58, 66, 74):
        cv2.line(bar, (166, y), (196, y), white, 3)
    if state != "missing":
        cv2.rectangle(bar, (250, 46), (290, 86), white, 2 if state == "closed" else -1)
        for y, end in ((59, 282), (66, 282), (73, 270)):
            cv2.line(bar, (258, y), (end, y), white if state == "closed" else dark, 2)
    frame = cv2.resize(bar, (2 * percent, percent), interpolation=cv2.INTER_AREA)
    show(monkeypatch, np.roll(frame, shift, axis=(0, 1)), -1920, 40)
    host = vicious.ViciousMixin()
    host.robloxWindow = SimpleNamespace(mx=-1920, my=40, mw=1280, mh=720)
    clicks = []
    monkeypatch.setattr(vicious, "sleep", lambda _: None)
    monkeypatch.setattr(vicious.mouse, "moveTo", lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(vicious.mouse, "mouseDown", lambda: clicks.append(moves[-1]))
    monkeypatch.setattr(vicious.mouse, "mouseUp", lambda: None)
    monkeypatch.setattr(vicious.mouse, "click", lambda: None)
    moves = []
    host.viciousActivateChat()
    if state == "closed":
        assert len(clicks) == 1
        assert clicks[0] == pytest.approx((-1920 + 135, 40 + 33), abs=3)
    else:
        assert clicks == []
