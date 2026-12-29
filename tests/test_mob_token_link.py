"""The loot walk ends on a Token Link message that arrives during it, not on one already on screen."""

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.macro import mobs, screen
from modules.screen import imageSearch

SPACING = 60  # between two messages of the feed
BOTTOM = 200  # where a new message appears


def looted_early(monkeypatch, frames):
    """Run the loot watcher over `frames`, each a list of (height, strength) messages; the last one stays on screen.
    Returns the number of looks it took to report a Token Link, or None if it never did."""
    host = type("Host", (mobs.MobMixin, screen.ScreenMixin), {})()
    host.robloxWindow = SimpleNamespace(display_type="retina")
    template = host.adjustImage("./images/blue", "tokenlink")[:, :, :3]
    height, width = template.shape[:2]
    noise = np.random.RandomState(1).randint(0, 256, template.shape).astype(np.float32)
    clock, looks, logged = [0.0], [0], []

    def capture():
        image = np.zeros((300, 400, 3), np.uint8)
        for y, strength in frames[min(looks[0], len(frames) - 1)]:
            faded = template * strength + noise * (1 - strength)
            image[y:y + height, 100:100 + width] = faded.astype(np.uint8)
        looks[0] += 1
        return image

    def pause(seconds):
        clock[0] += 1

    host.blueTextScreen = capture
    host.logger = SimpleNamespace(webhook=lambda title, message, *a, **k: logged.append(looks[0]))
    monkeypatch.setattr(mobs, "time", SimpleNamespace(time=lambda: clock[0], sleep=pause))
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs, "wait_while_paused", lambda: False)
    monkeypatch.setattr(mobs, "paused_seconds", lambda: 0)
    host.mobRunStatus = "looting"
    host.mobRunLootingBackground()
    assert host.mobRunStatus == "done"
    return logged[0] if logged else None


def one(y, strength=1.0):
    return [(y, strength)]


@pytest.mark.parametrize("frames, look", [
    ([one(BOTTOM)], None),
    ([one(BOTTOM), one(BOTTOM - SPACING), one(BOTTOM - 2 * SPACING), []], None),
    ([one(BOTTOM), one(BOTTOM), [(BOTTOM - SPACING, 1.0), (BOTTOM, 1.0)]], 3),
    ([one(BOTTOM - 2 * SPACING), [(BOTTOM - 2 * SPACING, 1.0), (BOTTOM, 1.0)]], 2),
    ([one(BOTTOM), [], one(BOTTOM)], 3),
    ([one(BOTTOM - SPACING), one(BOTTOM)], 2),  # the old one went as the new one came, lower down
    ([[]], None),
    ([[], one(BOTTOM)], 2),
], ids=["only-old", "old-scrolls-away", "new-while-old-shows", "new-after-old-scrolled-up", "new-after-old-gone",
        "new-as-old-goes", "none", "first-one"])
def test_only_a_token_link_that_arrives_while_looting_ends_the_walk(monkeypatch, frames, look):
    assert looted_early(monkeypatch, frames) == look


def test_an_old_message_flickering_around_the_threshold_is_not_new(monkeypatch):
    faint = 0.55  # scores between the two thresholds
    frames = [one(BOTTOM), one(BOTTOM, faint), one(BOTTOM), one(BOTTOM, faint), one(BOTTOM)]
    assert looted_early(monkeypatch, frames) is None
    assert looted_early(monkeypatch, [[], one(BOTTOM, faint), one(BOTTOM)]) == 3  # fading in counts once it is clear


@pytest.mark.parametrize("scale", [1.05, 1.9, 2.0, 2.1])
def test_a_message_matched_at_another_size_is_one_line(monkeypatch, scale):
    monkeypatch.setattr(imageSearch, "getScreenData", lambda: {"display_type": "retina"})  # tries the 2x sizes
    host = type("Host", (mobs.MobMixin, screen.ScreenMixin), {})()
    host.robloxWindow = SimpleNamespace(display_type="retina")
    template = host.adjustImage("./images/blue", "tokenlink")[:, :, :3]
    size = (int(round(template.shape[1] * scale)), int(round(template.shape[0] * scale)))
    image = np.zeros((300, 400, 3), np.uint8)
    image[100:100 + size[1], 100:100 + size[0]] = cv2.resize(template, size, interpolation=cv2.INTER_AREA)
    host.blueTextScreen = lambda: image
    assert len(host.tokenLinkLines()) == 1
