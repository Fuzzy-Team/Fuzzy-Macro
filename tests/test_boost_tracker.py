"""The Boost Tracker: reading saved buff bars, timing buffs, unreadable bars and stopping."""
import base64
import os
import re
import runpy
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")
pytest.importorskip("mss")
pytest.importorskip("pyautogui")

from modules.reports import buffs
from modules.screen import mini_window, robloxWindow
from modules.misc import appManager
from modules.submacros import boostTracker
from modules.submacros.boostTracker import BoostReader, BoostTimes, BoostTracker, Unreadable

TESTS = Path(__file__).parent


def reader(scale=2):
    return BoostReader(SimpleNamespace(multi=scale, isRetina=scale == 2,
                                       display_type="retina" if scale == 2 else "built-in"))


def capture(name, scale=2):
    image = cv2.imread(str(TESTS / f"{name}.png"))
    return image if scale == 2 else cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("name, expected", [
    ("buff-bar-retina", {"popstar": None, "focus": 10, "bomb_combo": 10, "balloon_aura": 6}),
    ("buff-bar-beesmas-retina", {"popstar": None, "focus": 10, "bomb_combo": 10}),
    ("buff-bar-puppy-retina", {"focus": 10, "bomb_combo": 8, "balloon_aura": 2}),
])
def test_saved_buff_bars(name, expected):
    assert reader().read(capture(name)) == expected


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
    assert key in found and found[key] is None


@pytest.mark.parametrize("scale", [1, 2])
def test_precision_is_found_by_its_colour(scale):
    """No saved capture has Precision; its fill is the colour of the repo's Precision crops."""
    strip = cv2.imread("images/buffs/precision_10x.png")
    tile = np.zeros((38, 38, 3), np.uint8)
    tile[:] = strip[18, 1]
    assert "precision" in reader(scale).read(barWith(tile, scale))


def test_precision_stacks_are_read_by_the_digit_reader():
    """A real x10 tile with its background recoloured to Precision's purple."""
    bar = capture("buff-bar-puppy-retina").copy()
    focus = next(left for left in range(0, bar.shape[1], 76)
                 if (np.abs(bar[-12:-10, left + 8:left + 20].astype(int) - (6, 255, 34)).max(axis=2) <= 10).all())
    tile = bar[-82:-6, focus:focus + 76]
    tile[np.abs(tile.astype(int) - 243).max(axis=2) > 1] = cv2.imread("images/buffs/precision_10x.png")[18, 1]
    assert reader().read(bar)["precision"] == 10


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
    times.update({"focus": 3}, 1)
    times.update({"focus": None}, 5)
    assert seconds(times, 5) == {"focus": 4}
    times.update({}, 6)
    times.update({}, 7)
    assert seconds(times, 7) == {}
    times.update({"focus": 1}, 8)
    assert seconds(times, 9) == {"focus": 1}


def test_one_missed_read_does_not_reset_the_time():
    times = BoostTimes()
    times.update({"popstar": None}, 0)
    times.update({}, 1)
    times.update({"popstar": None}, 2)
    times.update({}, 3)
    times.update({"popstar": None}, 4)
    assert seconds(times, 4) == {"popstar": 4}


def test_a_long_unreadable_stretch_forgets_the_old_time():
    times = BoostTimes()
    times.update({"popstar": None}, 0)
    times.update(None, 5)
    times.update({"popstar": None}, 8)
    assert seconds(times, 8) == {"popstar": 8}
    for now in range(9, 30):
        times.update(None, now)
    times.update({"popstar": None}, 30)
    assert seconds(times, 30) == {"popstar": 0}


class FakeReader:
    def __init__(self):
        self.result = {"focus": 4}

    def current(self):
        return True

    def capture(self):
        return np.zeros((1, 1, 3), np.uint8)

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


def test_every_tracked_buff_has_an_icon():
    icons = boostTracker.iconData()
    assert set(icons) == {key for key, _, _ in boostTracker.TRACKED_BUFFS}
    for url in icons.values():
        png = np.frombuffer(base64.b64decode(url.split(",", 1)[1]), np.uint8)
        assert cv2.imdecode(png, cv2.IMREAD_UNCHANGED) is not None


@pytest.mark.parametrize("macroStarts", [True, False])
def test_a_late_windows_window_is_pinned_only_if_still_wanted(monkeypatch, macroStarts):
    pins, looks, opening = [], [], []

    def find(title):
        if not opening:
            return []
        looks.append(title)
        if len(looks) == 1:
            if macroStarts:
                mini_window.set_tracker_on_top(False)  # what starting the macro does
            return []
        return [7]

    monkeypatch.setattr(mini_window.sys, "platform", "win32")
    monkeypatch.setattr(mini_window, "_find_windows", find, raising=False)
    monkeypatch.setattr(mini_window, "_set_topmost", lambda hwnd, on_top: pins.append(on_top), raising=False)
    monkeypatch.setattr(mini_window, "_set_content_size", lambda *args: None, raising=False)
    monkeypatch.setattr(mini_window, "_move_clear_of_buffs", lambda hwnd: None, raising=False)
    monkeypatch.setattr(mini_window.time, "sleep", lambda seconds: None)
    mini_window.set_tracker_on_top(True)
    opening.append(True)
    mini_window._pin_new_tracker()
    assert (True in pins) is not macroStarts


def test_the_virtual_display_turning_on_mid_read_never_places_the_window(monkeypatch):
    seen, placed = iter([False]), []
    monkeypatch.setattr(boostTracker.virtual_display, "active", lambda: next(seen, True))
    monkeypatch.setattr(boostTracker.virtual_display, "prepare_window",
                        lambda cancelled=None: placed.append(1) or {"window_ready": True})
    monkeypatch.setattr(boostTracker.virtual_display, "size", lambda: (1920, 1080))
    monkeypatch.setattr(boostTracker.appManager, "isAppFocused", lambda name: True)
    monkeypatch.setattr(boostTracker.appManager, "getWindowSize", lambda name: (0, 0, 800, 600))
    monkeypatch.setattr(boostTracker, "titleBarHeight", lambda: 28, raising=False)
    subject = reader()
    subject.robloxWindow = boostTracker.RobloxWindowBounds()
    monkeypatch.setattr(subject.detector, "screenshotBuffArea", lambda: np.zeros((90, 800, 4), np.uint8))
    subject.capture()
    assert not placed
    assert subject.robloxWindow.my == 0  # the display's bounds have no title bar


@pytest.mark.parametrize("titleBar", [0, 22, 28])
def test_a_windowed_roblox_is_read_below_its_title_bar(monkeypatch, titleBar):
    bar = cv2.cvtColor(capture("buff-bar-puppy-retina"), cv2.COLOR_BGR2BGRA)
    screen = np.zeros((1200, bar.shape[1], 4), np.uint8)
    top = (25 + titleBar + 21 + 33) * 2
    screen[top:top + bar.shape[0]] = bar

    def grab(x, y, w, h):
        return screen[y * 2:(y + h) * 2, x * 2:(x + w) * 2]

    monkeypatch.setattr(buffs, "mssScreenshotNP", grab)
    monkeypatch.setattr(boostTracker.virtual_display, "active", lambda: False)
    monkeypatch.setattr(boostTracker.appManager, "isAppFocused", lambda name: True)
    monkeypatch.setattr(boostTracker.appManager, "getWindowSize", lambda name: (0, 25, bar.shape[1] // 2, 500))
    monkeypatch.setattr(boostTracker, "titleBarHeight", lambda: titleBar, raising=False)
    monkeypatch.setattr(boostTracker.RobloxWindowBounds, "setRobloxWindowBounds",
                        lambda self, **kw: (setattr(self, "my", 25), setattr(self, "mw", bar.shape[1] // 2)))
    window = boostTracker.RobloxWindowBounds()
    window.multi, window.isRetina, window.display_type, window.yOffset = 2, True, "retina", 21
    subject = BoostReader(window)
    assert subject.read(subject.capture())["bomb_combo"] == 8


@pytest.mark.skipif(sys.platform == "win32", reason="Accessibility is macOS only")
@pytest.mark.parametrize("fullscreen, buttonTop, expected", [(False, 6, 28), (False, 3, 22), (True, 6, 0)])
def test_the_title_bar_height_is_measured_without_moving_the_window(monkeypatch, fullscreen, buttonTop, expected):
    quartz = SimpleNamespace(
        kCGWindowListExcludeDesktopElements=0, kCGWindowListOptionOnScreenOnly=0, kCGNullWindowID=0,
        kCGWindowOwnerName="owner", kCGWindowName="name", kCGWindowOwnerPID="pid",
        CGWindowListCopyWindowInfo=lambda *a: [{"owner": "Roblox", "name": "Roblox", "pid": 1}])
    values = {("app", "AXWindows"): ["window"], ("window", "AXFullScreen"): fullscreen,
              ("window", "AXCloseButton"): "button",
              ("window", "AXPosition"): SimpleNamespace(x=0, y=100),
              ("button", "AXPosition"): SimpleNamespace(x=8, y=100 + buttonTop),
              ("button", "AXSize"): SimpleNamespace(width=14, height=16)}
    ax = SimpleNamespace(
        AXUIElementCreateApplication=lambda pid: "app",
        AXUIElementCopyAttributeValue=lambda element, name, _: (0, values[(element, name)]),
        AXValueGetValue=lambda value, kind, _: (True, value), kAXValueCGPointType=1, kAXValueCGSizeType=2)
    monkeypatch.setitem(sys.modules, "Quartz", quartz)
    monkeypatch.setitem(sys.modules, "HIServices", ax)
    assert robloxWindow.titleBarHeightMac() == expected


def test_the_reader_is_rebuilt_when_the_screen_scale_changes(monkeypatch):
    subject = reader()
    monkeypatch.setattr(boostTracker, "getScreenData", lambda: {"display_type": "retina"}, raising=False)
    assert subject.current()
    monkeypatch.setattr(boostTracker, "getScreenData", lambda: {"display_type": "built-in"})
    assert not subject.current()

    built, rebuilt = [], threading.Event()

    class OldReader(FakeReader):
        def current(self):
            return False

    def make():
        built.append(1)
        if len(built) > 1:
            rebuilt.set()
        return OldReader()

    monkeypatch.setattr(boostTracker, "READ_SECONDS", 0.01)
    tracker = BoostTracker(makeReader=make)
    tracker.start()
    try:
        assert rebuilt.wait(3)
    finally:
        tracker.stop()


def test_a_reader_that_cannot_start_is_reported_and_start_works_again():
    attempts = []

    def make():
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("missing bitmap")
        return FakeReader()

    tracker = BoostTracker(makeReader=make)
    tracker.start()
    tracker._thread.join(5)
    status = tracker.status()
    assert not status["running"] and "missing bitmap" in status["reason"]
    assert tracker.start()["message"] == "Boost Tracker started."
    tracker.stop()


def webFile(name):
    return (TESTS.parent / "src" / "webapp" / name).read_text(encoding="utf-8")


def test_the_window_can_reopen_the_main_one():
    assert 'id="boost-full"' in webFile("boost.html")
    assert "eel.openFullWindow()" in webFile("scripts/boost.js")


def test_the_window_script_runs_on_old_safari():
    script = webFile("scripts/boost.js")
    for script in (script, webFile("scripts/themes.js")):
        for newer in ("replaceChildren", "?.", "??", "replaceAll", ".at("):
            assert newer not in script, newer
        assert not re.search(r"\{[^{}()\[\]]*\.\.\.", script), "object spread"


def test_the_window_opens_once_while_a_browser_is_still_starting(monkeypatch):
    launches = []
    monkeypatch.setattr(mini_window.sys, "platform", "win32")
    monkeypatch.setattr(mini_window, "_find_windows", lambda title: [], raising=False)
    monkeypatch.setattr(mini_window, "_open_in_browser", lambda *args: launches.append(1) or True)
    monkeypatch.setattr(mini_window.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(mini_window, "_tracker_launched", None, raising=False)
    assert mini_window.open_tracker("u", True) and mini_window.open_tracker("u", True)
    assert len(launches) == 1


def test_a_browser_that_will_not_open_is_reported(monkeypatch):
    monkeypatch.setattr(mini_window.sys, "platform", "win32")
    monkeypatch.setattr(mini_window, "_find_windows", lambda title: [], raising=False)
    monkeypatch.setattr(mini_window.webbrowser, "open", lambda *args, **kw: False)
    monkeypatch.setattr(mini_window, "_tracker_launched", None, raising=False)
    assert mini_window.open_tracker("u", False) is False
    assert mini_window.open_tracker("u", False) is False  # and can be tried again


def test_a_reader_error_is_not_blamed_on_screen_capture():
    fake = FakeReader()
    fake.result = ValueError("bad template")
    tracker = BoostTracker()
    tracker.readOnce(fake, threading.Event())
    assert "bad template" in tracker.status()["reason"]


def windows(monkeypatch, found):
    monkeypatch.setattr(mini_window.sys, "platform", "win32")
    monkeypatch.setattr(mini_window, "_find_windows", lambda title: found, raising=False)
    monkeypatch.setattr(mini_window, "_tracker_launched", None)
    monkeypatch.setattr(mini_window, "_tracker_in_tab", False, raising=False)


def test_a_window_just_closed_opens_again_while_its_page_is_still_connected(monkeypatch):
    launches = []
    windows(monkeypatch, [])
    monkeypatch.setattr(mini_window, "_open_in_browser", lambda *args: launches.append(1) or True)
    monkeypatch.setattr(mini_window.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    assert mini_window.open_tracker("u", True, page_open=True)
    assert launches


def test_a_new_windows_window_is_sized_as_the_browser_may_ignore_the_request(monkeypatch):
    sizes = []
    windows(monkeypatch, [7])
    monkeypatch.setattr(mini_window, "_set_content_size", lambda *args: sizes.append(args), raising=False)
    monkeypatch.setattr(mini_window, "_set_topmost", lambda *args: None, raising=False)
    moved = []
    monkeypatch.setattr(mini_window, "_move_clear_of_buffs", moved.append, raising=False)
    mini_window._pin_new_tracker()
    assert sizes == [(7, mini_window.WIDTH, mini_window.TRACKER_HEIGHT)]
    assert moved == [7]  # once, so a window the user moves stays where they put it


@pytest.mark.parametrize("scale", [1, 2])
def test_a_tile_with_no_number_is_one_stack(scale):
    blank = np.zeros((45 * scale, 38 * scale, 3), np.uint8)
    assert reader(scale).haste.readStackCount(blank, 0, unmarked=1) == 1
    assert reader(scale).haste.readStackCount(blank, 0) is None  # other callers keep their reading


def test_a_count_that_cannot_be_read_is_not_replaced_by_an_old_one():
    times = BoostTimes()
    times.update({"balloon_aura": 3}, 0)
    times.update({"balloon_aura": None}, 1)
    assert times.listed(1)[0]["stacks"] is None


def test_a_buff_missed_on_the_last_read_is_not_listed_as_up():
    times = BoostTimes()
    times.update({"balloon_aura": 3}, 0)
    times.update({}, 1)
    assert times.listed(1) == []
    times.update({"balloon_aura": 3}, 2)
    assert seconds(times, 2) == {"balloon_aura": 2}


def gameTile(name):
    """A buff tile cut from a 1x Windows recording of the game."""
    return reader(1).read(barWith(cv2.imread(str(TESTS / f"boost-tile-{name}.png")), 1))


def test_a_scorching_star_from_the_game_is_found():
    assert "scorching_star" in gameTile("scorching-star")


def test_x_flame_is_not_taken_for_a_scorching_star():
    assert "scorching_star" not in gameTile("x-flame")


def test_a_single_balloon_aura_from_the_game_reads_one_stack():
    strip = np.zeros((45, 38, 3), np.uint8)
    strip[4:42] = cv2.imread(str(TESTS / "boost-tile-balloon-aura-single.png"))
    assert reader(1).haste.readStackCount(strip, 0, unmarked=1) == 1


def test_two_clicks_after_closing_the_window_launch_one(monkeypatch):
    launches = []
    windows(monkeypatch, [])
    monkeypatch.setattr(mini_window, "_open_in_browser", lambda *args: launches.append(1) or True)
    monkeypatch.setattr(mini_window.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    for _ in range(2):  # the closed window's page is still connected for both
        assert mini_window.open_tracker("u", True, page_open=True)
    assert len(launches) == 1


def test_a_tab_in_the_default_browser_is_not_opened_again_while_connected(monkeypatch):
    launches = []
    windows(monkeypatch, [])  # its title has the browser's name added, so it isn't found
    monkeypatch.setattr(mini_window.webbrowser, "open", lambda *args, **kw: launches.append(1) or True)
    monkeypatch.setattr(mini_window.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    assert mini_window.open_tracker("u", True)
    assert mini_window.open_tracker("u", True, page_open=True)
    assert len(launches) == 1
    assert mini_window.open_tracker("u", True)  # the tab has been closed
    assert len(launches) == 2


@pytest.mark.parametrize("dimmed", [2, 10])
def test_a_slightly_darker_bar_never_turns_a_count_into_one(dimmed):
    bar = np.clip(capture("buff-bar-puppy-retina").astype(int) - dimmed, 0, 255).astype(np.uint8)
    found = reader().read(bar)
    assert found.get("focus") in (10, None) and found.get("balloon_aura") in (2, None)


@pytest.mark.parametrize("roblox", [(0, 0, 1920, 1080), (100, 300, 1280, 720), (0, 700, 1920, 380),
                                    (-1920, 0, 1920, 1080), None],
                         ids=["full screen", "windowed", "low on the screen", "left monitor", "unreadable"])
def test_the_window_opens_on_screen_and_clear_of_the_buff_bar(monkeypatch, roblox):
    def bounds(name):
        if roblox is None:
            raise RuntimeError("no window list")
        return roblox

    monkeypatch.setattr(appManager, "getWindowSize", bounds)
    monkeypatch.setattr(appManager, "mw", 1920)
    monkeypatch.setattr(appManager, "mh", 1080)
    x, y = mini_window._tracker_spot(360, 460)
    assert 0 <= x <= 1920 - 360 and 0 <= y <= 1080 - 460
    left, top, width, _ = roblox or (0, 0, 1920, 1080)
    # the buff bar is 54 to 99 below the top of Roblox, plus up to 30 for a title bar
    assert x + 360 <= left or x >= left + width or y + 460 <= top + 54 or y >= top + 130


@pytest.mark.parametrize("scale", [1, 1.5, 2])
def test_above_the_bar_never_reaches_into_roblox(monkeypatch, scale):
    monkeypatch.setattr(appManager, "getWindowSize", lambda name: (0, 700, 1920, 380))
    monkeypatch.setattr(appManager, "mw", 1920)
    monkeypatch.setattr(appManager, "mh", 1080)
    _, y = mini_window._tracker_spot(360, 460, scale)
    assert y + 460 <= 700


def test_a_tab_cannot_be_pinned_on_windows(monkeypatch):
    windows(monkeypatch, [])
    monkeypatch.setattr(mini_window.webbrowser, "open", lambda *args, **kw: True)
    monkeypatch.setattr(mini_window.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    assert mini_window.can_pin_tracker()
    assert mini_window.open_tracker("u", True)
    assert not mini_window.can_pin_tracker()


def run_mac_helper(monkeypatch, queued):
    """Run the macOS helper with stand-in frameworks and the given commands already waiting. Returns its window."""
    class NSObject:
        @classmethod
        def alloc(cls):
            return SimpleNamespace(init=cls)

        def performSelectorOnMainThread_withObject_waitUntilDone_(self, *args):
            pass

    appKit = MagicMock()
    for name, module in (("AppKit", appKit), ("WebKit", MagicMock()), ("PyObjCTools", MagicMock()),
                         ("Foundation", SimpleNamespace(NSObject=NSObject, NSURL=MagicMock(),
                                                        NSURLRequest=MagicMock()))):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(sys, "platform", "darwin")
    read, write = os.pipe()
    os.write(write, queued)
    os.close(write)
    with open(read) as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        monkeypatch.setattr(sys, "argv", ["mini_window_mac.py", "u", "1", "420", "Fuzzy Boost Tracker", "1,2"])
        helper = runpy.run_path(str(Path(mini_window.__file__).with_name("mini_window_mac.py")))
        monkeypatch.setattr(helper["threading"], "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
        helper["main"]()
    window = appKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_()
    return window, appKit.NSApplication.sharedApplication(), appKit


@pytest.mark.skipif(sys.platform == "win32", reason="select only takes sockets on Windows")
@pytest.mark.parametrize("queued, focus", [(b"", True), (b"top 0\n", False), (b"top 0\ntop 1\n", True)],
                         ids=["stopped", "macro started while opening", "started and stopped again"])
def test_the_mac_helper_leaves_focus_alone_once_the_macro_has_started(monkeypatch, queued, focus):
    window, app, appKit = run_mac_helper(monkeypatch, queued)
    assert app.activateIgnoringOtherApps_.called == focus
    assert window.makeKeyAndOrderFront_.called == focus
    assert window.orderFrontRegardless.called != focus
    level = appKit.NSFloatingWindowLevel if focus else appKit.NSNormalWindowLevel
    window.setLevel_.assert_called_with(level)
