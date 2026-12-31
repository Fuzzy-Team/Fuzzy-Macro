import cv2
import numpy as np
import pytest

from modules.macro import mobs, screen

LINE_HEIGHT = 120


@pytest.mark.parametrize("messages, status", [
    (["Defeated Rhino Beetle"], "timeout"),
    (["Defeated Rhino \u0432eetle"], "timeout"),  # a Cyrillic letter for the b
    (["Defeated a Werewolf"], "looting"),
    (["Defeated Rhino Beetle", "Defeated Werewolf"], "looting"),
    (["Defeated Rhino Beetle", "Defeated Spider"], "timeout"),
    (["Defeated"], "looting"),  # the name couldn't be read
    (["Defcatcd"], "looting"),  # misread letters
    ([""], "looting"),
    ([None], "looting"),  # text reading failed
    (["+1 Feather (from Festive Gift)"], "timeout"),
    (["+4 Pineapples (from Festive Gift)"], "timeout"),  # looks like the picture, but isn't a defeat
    (["+235,648 Honey (from Festive Gift)", "Defeated Werewolf"], "looting"),
], ids=["other-bug", "other-bug-cyrillic", "target", "both", "two-others", "unreadable", "misread", "empty",
        "read-fails", "feather", "gift", "gift-and-target"])
def test_defeated_counts_only_when_it_can_be_the_target(monkeypatch, messages, status):
    """A rhino beetle beaten on the way to a werewolf was logged as the werewolf's kill."""
    host = type("Host", (mobs.MobMixin, screen.ScreenMixin), {})()
    host.robloxWindow = type("Window", (), {"display_type": "retina"})()
    host.setdat = {"bees": 50}
    template = host.adjustImage("./images/blue", "defeated")[:, :, :3]
    height, width = template.shape[:2]
    frame = np.zeros((LINE_HEIGHT * 3, 600, 3), np.uint8)
    for i in range(len(messages)):
        top = 40 + i * LINE_HEIGHT
        frame[top:top + height, 100:100 + width] = template
        frame[top, 590] = i + 1  # tells the fake reader which line it was given
    host.blueTextScreen = lambda: frame

    def read(img, bgr):
        line = int(np.asarray(img)[:, 590].max())
        assert line and img.height < LINE_HEIGHT  # one message's line only
        if messages[line - 1] is None:
            raise RuntimeError("no engine")
        return [[None, (messages[line - 1], 1.0)]]

    monkeypatch.setattr(mobs.ocr, "ocrRead", read)
    clock = [0.0]

    def pause(seconds):
        clock[0] += 30  # past the fight's time limit

    monkeypatch.setattr(mobs, "time", type("Time", (), {"time": staticmethod(lambda: clock[0]), "sleep": staticmethod(pause)}))
    host.mobRunStatus = "attacking"
    host.mobRunAttackingBackground("werewolf")
    assert host.mobRunStatus == status
