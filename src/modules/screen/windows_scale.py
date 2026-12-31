"""Lets the macro work at any Windows display scale.

At 125% Roblox draws its interface 1.25 times bigger, but every image, click spot and search area in the macro is made
for 100%. So the macro is given Roblox the way it would look at 100%: a smaller window, screenshots shrunk to match, and
mouse positions turned back into real ones. The rest of the macro doesn't need to know about the scale.

A position in this 100% view is measured from the window's top left corner, which stays where it really is.
On macOS and at 100% every function here gives back what it was given.
"""
import math
import sys

_view = None  # (scale, left, top) of the last Roblox window looked at


def track(window, bounds):
    """Remember the scale and corner of this window (None when there isn't one) and return its bounds in the 100% view."""
    global _view
    from modules.misc.roblox_settings import windows_display_scale
    left, top, width, height = bounds
    scale = max(1.0, (windows_display_scale(window) or 100) / 100)
    _view = scale, left, top
    return left, top, int(width / scale), int(height / scale)


def _current():
    if sys.platform != "win32":
        return 1.0, 0, 0
    if _view is None:
        from modules.misc.appManager import getWindowSize
        getWindowSize("roblox roblox")  # calls track()
    return _view or (1.0, 0, 0)


def current():
    """1.25 at 125%."""
    return _current()[0]


def _enlarge(x, y, view):
    scale, left, top = view
    if scale == 1.0:
        return x, y
    return round(left + (x - left) * scale), round(top + (y - top) * scale)


def toScreen(x, y):
    """Where a position in the 100% view really is on the screen."""
    return _enlarge(x, y, _current())


def toView(x, y):
    """Where a real screen position is in the 100% view."""
    scale, left, top = _current()
    if scale == 1.0:
        return x, y
    return left + (x - left) / scale, top + (y - top) / scale


def wholeScreen(width, height):
    """A display of this real size, from its corner at 0, 0, as x, y, w, h in the 100% view."""
    left, top = map(math.ceil, toView(0, 0))
    right, bottom = map(math.floor, toView(width, height))
    return left, top, right - left, bottom - top


def toScreenArea(x, y, w, h):
    """The real pixels behind an area of the 100% view, as x, y, w, h."""
    x, y, w, h = int(x), int(y), int(w), int(h)
    view = _current()  # read once, as another thread can change it
    left, top = _enlarge(x, y, view)
    right, bottom = _enlarge(x + w, y + h, view)
    return left, top, right - left, bottom - top
