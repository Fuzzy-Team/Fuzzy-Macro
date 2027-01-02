"""Lets the macro work at any Windows display scale.

At 125% Roblox draws its interface 1.25 times bigger, but every image, click spot and search area in the macro is made
for 100%. So the macro is given Roblox the way it would look at 100%: a smaller window, screenshots shrunk to match, and
mouse positions turned back into real ones. The rest of the macro doesn't need to know about the scale.

A position in this 100% view is measured from the window's top left corner, which stays where it really is.
On macOS and when Roblox draws at 100% the coordinates stay as they are.
"""
import sys
from threading import Lock

_view = None  # (scale, left, top) of the last Roblox window looked at
_tracked = None  # (window, physical bounds, display percent), independent of what Roblox draws
_lock = Lock()


def primary():
    if sys.platform != "win32":
        return 1.0
    from modules.misc.roblox_settings import windows_display_scale
    return max(1.0, (windows_display_scale(None) or 100) / 100)


def _setView(bounds, scale):
    global _view
    left, top, width, height = bounds
    _view = scale, left, top
    return left, top, int(width / scale), int(height / scale)


def track(window, bounds):
    """Remember the scale and corner of this window (None when there isn't one) and return its bounds in the 100% view."""
    global _tracked
    from modules.misc.roblox_settings import windows_display_scale
    percent = windows_display_scale(window)
    with _lock:
        scale = max(1.0, (percent or 100) / 100)
        if window and _tracked and _view and window == _tracked[0]:
            percent = percent or _tracked[2]
            if percent == _tracked[2]:
                scale = _view[0]
        _tracked = window, bounds, percent
        return _setView(bounds, scale)


def _promptScale(bounds, scale):
    import cv2
    from modules.misc.imageManipulation import adjustImage
    from modules.screen.screenshot import grabRealPixels

    # [E] sits about 145 pixels left of centre at 100%. Look only there for each
    # candidate, in real pixels: the current view can cut the key off altogether.
    left, top, width, height = bounds
    scales = {1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0, 3.5, 4.0, 4.5, 5.0, scale}
    scales = [s for s in scales if 360 * s <= width and 150 * s <= height]
    if not scales:
        return None
    reach = round(180 * max(scales))
    frame = grabRealPixels(left + width // 2 - reach, top, reach, round(150 * max(scales)))
    gray = cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
    key = cv2.cvtColor(adjustImage("./images/menu", "ebutton", "built-in"), cv2.COLOR_BGR2GRAY)
    scores = []
    for s in scales:
        region = gray[round(55*s):round(150*s), reach - round(180*s):reach - round(110*s)]
        sample = cv2.resize(region, (70, 95), interpolation=cv2.INTER_AREA)
        score = cv2.matchTemplate(sample, key, cv2.TM_CCOEFF_NORMED).max()
        scores.append((score, s))
    # This changes every subsequent click, so require a much clearer match than a normal prompt read.
    scores.sort(reverse=True)
    best, candidate = scores[0]
    if best >= 0.9 and (len(scores) == 1 or best - scores[1][0] >= 0.07):
        return candidate
    return None


def checkPrompt():
    """Roblox can keep drawing at its old scale after Windows changes DPI."""
    import cv2
    from mss.exception import ScreenShotError
    with _lock:
        tracked = _tracked
        view = _view
    if not tracked or not tracked[0] or not view:
        return None
    try:
        scale = _promptScale(tracked[1], view[0])
    except (cv2.error, OSError, RuntimeError, ValueError, ScreenShotError):
        return None
    with _lock:
        if scale and tracked == _tracked and view == _view:
            return _setView(tracked[1], scale)
    return None


def snapshot():
    if sys.platform != "win32":
        return 1.0, 0, 0
    if _view is None:
        from modules.misc.appManager import getWindowSize
        getWindowSize("roblox roblox")  # calls track()
    return _view or (1.0, 0, 0)


def current():
    """1.25 at 125%."""
    return snapshot()[0]


def _enlarge(x, y, view):
    scale, left, top = view
    if scale == 1.0:
        return x, y
    return round(left + (x - left) * scale), round(top + (y - top) * scale)


def toScreen(x, y):
    """Where a position in the 100% view really is on the screen."""
    return _enlarge(x, y, snapshot())


def toView(x, y):
    """Where a real screen position is in the 100% view."""
    scale, left, top = snapshot()
    if scale == 1.0:
        return x, y
    return left + (x - left) / scale, top + (y - top) / scale


def toScreenArea(x, y, w, h, view=None):
    """The real pixels behind an area of the 100% view, as x, y, w, h."""
    x, y, w, h = int(x), int(y), int(w), int(h)
    if view is None:
        view = snapshot()  # read once, as another thread can change it
    left, top = _enlarge(x, y, view)
    right, bottom = _enlarge(x + w, y + h, view)
    return left, top, right - left, bottom - top
