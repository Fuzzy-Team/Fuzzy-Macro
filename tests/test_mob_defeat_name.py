import cv2
import numpy as np
import pytest

from modules.macro import mobs, screen
from modules.screen import imageSearch

LINE_HEIGHT = 120


@pytest.mark.parametrize("messages, status", [
    (["Defeated Rhino Beetle"], "timeout"),
    (["Defeated Rhino \u0432eetle"], "timeout"),  # a Cyrillic letter for the b
    (["Defeated a Werewolf"], "looting"),
    (["Defeated Rhino Beetle", "Defeated Werewolf"], "looting"),
    (["Defeated Rhino Beetle", "Defeated Spider"], "timeout"),
    (["Defeated"], "looting"),  # the name couldn't be read
    (["Deleafed Wcrewolf"], "looting"),  # misread letters
    ([""], "looting"),
    ([None], "looting"),  # text reading failed
    (["+4 Pineapples (from Festive Gift)"], "timeout"),  # looks like the picture, but isn't a defeat
    (["+235,648 Honey (from Festive Gift)", "Defeated Werewolf"], "looting"),
], ids=["other-bug", "other-bug-cyrillic", "target", "both", "two-others", "unreadable", "misread", "empty",
        "read-fails", "gift", "gift-and-target"])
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
        top, bottom = img.height // 4, img.height * 3 // 4  # the message sits in the middle of the crop
        return [[[[0, top], [500, top], [500, bottom], [0, bottom]], (messages[line - 1], 1.0)]]

    monkeypatch.setattr(mobs.ocr, "ocrRead", read)
    clock = [0.0]

    def pause(seconds):
        clock[0] += 30  # past the fight's time limit

    monkeypatch.setattr(mobs, "time", type("Time", (), {"time": staticmethod(lambda: clock[0]), "sleep": staticmethod(pause)}))
    host.mobRunStatus = "attacking"
    host.mobRunAttackingBackground("werewolf")
    assert host.mobRunStatus == status


@pytest.mark.parametrize("display, scale", [("built-in", 1), ("retina", 1), ("retina", 0.5)])
@pytest.mark.parametrize("gap", [1, 1.2, 1.45])
@pytest.mark.parametrize("messages, other", [
    (["+4 Pineapples (from Festive Gift)", "Deleafed Monclo Chick!"], False),
    (["Deleafed Monclo Chick!", "+4 Pineapples (from Festive Gift)"], False),
    ([None, "+4 Pineapples (from Festive Gift)"], False),  # the defeat couldn't be read at all
    (["+4 Pineapples (from Festive Gift)", "+235,648 Honey (from Festive Gift)"], True),
    (["+4 Pineapples (from Festive Gift)"], True),
], ids=["defeat-below", "defeat-above", "unread-above", "two-gifts", "gift"])
def test_a_gift_line_does_not_hide_a_misread_defeat_beside_it(monkeypatch, messages, other, gap, display, scale):
    host = type("Host", (mobs.MobMixin, screen.ScreenMixin), {})()
    host.robloxWindow = type("Window", (), {"display_type": display})()
    monkeypatch.setattr(imageSearch, "getScreenData", lambda: {"display_type": display})
    template = host.adjustImage("./images/blue", "defeated")[:, :, :3]
    template = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    height, width = template.shape[:2]
    frame = np.zeros((300, 600, 3), np.uint8)
    for i in range(len(messages)):
        top = 100 + int(i * gap * height)
        frame[top:top + height, 100:100 + width] = template
        frame[top:top + height, 590] = i + 1  # tells the fake reader which message each row belongs to

    def read(img, bgr):
        rows = np.asarray(img)[:, 590].max(axis=1)
        found = []
        for i, message in enumerate(messages):
            ys = np.flatnonzero(rows == i + 1)
            if len(ys) and message:
                top, bottom = int(ys[0]), int(ys[-1])
                found.append([[[0, top], [500, top], [500, bottom], [0, bottom]], (message, 1.0)])
        return found

    monkeypatch.setattr(mobs.ocr, "ocrRead", read)
    assert host.defeatNamesOtherMob("mondo", frame) is other
