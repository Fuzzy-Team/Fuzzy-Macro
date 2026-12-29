"""The Boost Tracker: reading saved buff bars, timing buffs, unreadable bars and stopping."""
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")
pytest.importorskip("mss")
pytest.importorskip("pyautogui")

from modules.submacros import boostTracker
from modules.submacros.boostTracker import BoostReader, BoostTimes, BoostTracker, Unreadable

TESTS = Path(__file__).parent


def reader(scale=2):
    return BoostReader(SimpleNamespace(multi=scale, isRetina=scale == 2,
                                       display_type="retina" if scale == 2 else "built-in"))


def capture(name, scale=2):
    image = cv2.imread(str(TESTS / f"{name}.png"))
    return image if scale == 2 else cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


def stacks(found):
    return {key: count for key, (count, _) in found.items()}


@pytest.mark.parametrize("name, expected", [
    ("buff-bar-retina", {"popstar": None, "focus": 10, "bomb_combo": 10, "balloon_aura": 6}),
    ("buff-bar-beesmas-retina", {"popstar": None, "focus": 10, "bomb_combo": 10}),
    ("buff-bar-puppy-retina", {"focus": 10, "bomb_combo": 8, "balloon_aura": 2}),
])
def test_saved_buff_bars(name, expected):
    assert stacks(reader().read(capture(name))) == expected


def barWith(tile, scale):
    """A saved buff bar with its first tile painted over by `tile` (38x38 at 1x)."""
    bar = capture("buff-bar-puppy-retina", scale).copy()
    top = bar.shape[0] - 41 * scale
    size = 38 * scale
    bar[top:top + size, :size] = cv2.resize(tile, (size, size), interpolation=cv2.INTER_NEAREST)
    return bar


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("key, bgr", [("scorching_star", (0, 52, 255)), ("gummy_star", (255, 145, 241))])
def test_colour_buffs(key, bgr, scale):
    """No saved capture has these, so their reader colour is painted onto a real bar."""
    tile = np.zeros((38, 38, 3), np.uint8)
    tile[10:] = bgr
    tile[14:24, 12:26] = (255, 255, 255)
    found = reader(scale).read(barWith(tile, scale))
    assert key in found and found[key] == (None, None)


@pytest.mark.parametrize("scale", [1, 2])
def test_precision_is_found_with_its_own_tile(scale):
    """No saved capture has Precision; its fill is the colour of the repo's Precision crops."""
    strip = cv2.imread("images/buffs/precision_10x.png")
    tile = np.zeros((38, 38, 3), np.uint8)
    tile[:] = strip[18, 1]
    count, image = reader(scale).read(barWith(tile, scale))["precision"]
    assert image.shape == (38 * scale, 38 * scale, 3)


def test_precision_stacks_are_read_by_the_digit_reader():
    """A real x10 tile with its background recoloured to Precision's purple."""
    bar = capture("buff-bar-puppy-retina").copy()
    focus = next(left for left in range(0, bar.shape[1], 76)
                 if (np.abs(bar[-12:-10, left + 8:left + 20].astype(int) - (6, 255, 34)).max(axis=2) <= 10).all())
    tile = bar[-82:-6, focus:focus + 76]
    tile[np.abs(tile.astype(int) - 243).max(axis=2) > 1] = cv2.imread("images/buffs/precision_10x.png")[18, 1]
    assert stacks(reader().read(bar))["precision"] == 10


def test_super_smoothie_uses_the_speed_readers_bitmap():
    pytest.importorskip("PIL")
    subject = reader()
    bitmap = np.array(subject.haste.smoothieBitmap.convert("RGBA"))
    bar = capture("buff-bar-puppy-retina").copy()
    height, width = bitmap.shape[:2]
    patch = cv2.cvtColor(bitmap, cv2.COLOR_RGBA2BGR)
    visible = bitmap[:, :, 3] > 0
    bar[40:40 + height, 10:10 + width][visible] = patch[visible]
    assert "super_smoothie" in subject.read(bar)
    assert "super_smoothie" not in subject.read(capture("buff-bar-puppy-retina"))


@pytest.mark.parametrize("image", [np.zeros((90, 800, 3), np.uint8), np.zeros((45, 400, 3), np.uint8)],
                         ids=["no tiles", "other scale"])
def test_a_bar_that_cannot_be_read_is_not_guessed(image):
    with pytest.raises(Unreadable):
        reader().read(image)


def test_roblox_not_in_front_is_unreadable(monkeypatch):
    monkeypatch.setattr(boostTracker.virtual_display, "active", lambda: False)
    monkeypatch.setattr(boostTracker.appManager, "isAppFocused", lambda name: False)
    with pytest.raises(Unreadable, match="Roblox"):
        reader().capture()


def seconds(times, now):
    return {buff["key"]: buff["seconds"] for buff in times.listed(now)}


def test_time_starts_when_a_buff_appears_and_ends_when_it_goes():
    times = BoostTimes()
    times.update({}, 0)
    times.update({"focus": (3, None)}, 1)
    times.update({"focus": (None, None)}, 5)
    assert seconds(times, 5) == {"focus": 4}
    assert times.listed(5)[0]["stacks"] == 3  # an unsettled count keeps the last one read
    times.update({}, 6)
    times.update({}, 7)
    assert seconds(times, 7) == {}
    times.update({"focus": (1, None)}, 8)
    assert seconds(times, 9) == {"focus": 1}


def test_one_missed_read_does_not_reset_the_time():
    times = BoostTimes()
    times.update({"popstar": (None, None)}, 0)
    times.update({}, 1)
    times.update({"popstar": (None, None)}, 2)
    times.update({}, 3)
    assert seconds(times, 3) == {"popstar": 3}


def test_a_long_unreadable_stretch_forgets_the_old_time():
    times = BoostTimes()
    times.update({"popstar": (None, None)}, 0)
    times.update(None, 5)
    times.update({"popstar": (None, None)}, 8)
    assert seconds(times, 8) == {"popstar": 8}
    for now in range(9, 30):
        times.update(None, now)
    times.update({"popstar": (None, None)}, 30)
    assert seconds(times, 30) == {"popstar": 0}


class FakeReader:
    def __init__(self):
        self.result = {"focus": (4, None)}

    def capture(self):
        return None

    def read(self, screen):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_unreadable_is_shown_and_lists_no_buffs():
    clock = iter(range(100))
    tracker = BoostTracker(clock=lambda: next(clock))
    fake, stop = FakeReader(), threading.Event()
    tracker.readOnce(fake, stop)
    assert tracker.status()["state"] == "reading" and tracker.status()["buffs"][0]["stacks"] == 4
    for error in (Unreadable("Click into Roblox."), OSError("capture failed")):
        fake.result = error
        tracker.readOnce(fake, stop)
        status = tracker.status()
        assert status["state"] == "unreadable" and status["reason"] and status["buffs"] == []


def test_stop_ends_the_thread_and_a_late_read_changes_nothing():
    reading, release = threading.Event(), threading.Event()

    class SlowReader(FakeReader):
        def read(self, screen):
            reading.set()
            release.wait(5)
            return self.result

    tracker = BoostTracker(makeReader=SlowReader)
    tracker.start()
    assert reading.wait(5)
    thread = tracker._thread
    threading.Timer(0.1, release.set).start()
    tracker.stop()
    assert not thread.is_alive()
    assert tracker.status() == {"running": False, "state": "off", "reason": "", "buffs": []}


def test_every_tracked_buff_but_precision_has_an_icon():
    icons = boostTracker.iconData()
    assert set(icons) == {key for key, _, _ in boostTracker.TRACKED_BUFFS} - {"precision"}
