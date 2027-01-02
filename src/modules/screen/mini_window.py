"""Opens the mini window and keeps it on top, and minimizes or brings back the main window.

The windows are web pages, and a page can't change its own window, so this finds them by title.
Windows: both are Chromium app windows, handled with SetWindowPos and ShowWindow.
The mini window's position is saved to src/data/user/mini_window.json and restored if still on a screen.
macOS: another app's window can't be put on top, so the mini window is a WebKit window in a small
helper process (mini_window_mac.py), which remembers its own position. Without WebKit installed it opens in the browser and can't stay on top.
The main window is minimized and brought back through Accessibility.
"""
import json
import importlib.util
import os
import subprocess
import sys
import threading
import time
import webbrowser

from modules.logging import terminal
from modules.misc import settingsManager

MINI_TITLE = "Fuzzy Macro Mini"
TRACKER_TITLE = "Fuzzy Boost Tracker"  # the Boost Tracker's window (webapp/boost.html)
TRACKER_HEIGHT = 420
# The main window shows the page title, except in Little Ardia, which shows the address (see set_main_url)
_main_titles = ("Fuzzy Macro",)
WIDTH, HEIGHT = 340, 232  # CSS pixels: the width mini.html is laid out for, and its height until it reports one

_mac_helper = None
_tracker_helper = None
_tracker_opened = False
_tracker_on_top = False
_tracker_launched = None  # when a browser was asked for a window that hasn't been seen yet
TRACKER_LAUNCH_SECONDS = 10
_tracker_in_tab = False  # the default browser showed it, so its title can't be found on Windows
_tracker_pin_lock = threading.Lock()
_on_top = False
_height = HEIGHT  # the page's content height, from fit_height
_last_fit = (None, 0.0)  # the last measurements acted on, and when

def _position_file():
    """Where the mini window's position is saved on Windows. 1.5.0 saved it relative to src/, the folder
    the macro runs from, so a position left there is moved across."""
    path = settingsManager.getUserDataPath("mini_window.json")
    old = os.path.join(settingsManager.getProjectRoot(), "src", "src", "data", "user", "mini_window.json")
    if os.path.exists(old):
        try:
            if not os.path.exists(path) or os.path.getmtime(old) > os.path.getmtime(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                os.replace(old, path)
            else:
                os.remove(old)
            os.removedirs(os.path.dirname(old))  # only the folders that are now empty
        except OSError:
            pass  # a folder with something else in it stays
    return path


if sys.platform == "win32":
    import ctypes
    import ctypes.wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _ENUM_PROC = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    # Without explicit argtypes/restype, ctypes defaults to 32-bit c_int, which truncates 64-bit handles
    # (HWND/HMONITOR) and passes -1 as 32 bits so 64-bit Windows rejects HWND_TOPMOST as invalid.
    _user32.EnumWindows.argtypes = [_ENUM_PROC, ctypes.wintypes.LPARAM]
    _user32.EnumWindows.restype = ctypes.wintypes.BOOL
    _user32.GetWindowTextLengthW.argtypes = [ctypes.wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.IsWindowVisible.argtypes = [ctypes.wintypes.HWND]
    _user32.IsWindowVisible.restype = ctypes.wintypes.BOOL
    _user32.IsWindow.argtypes = [ctypes.wintypes.HWND]
    _user32.IsWindow.restype = ctypes.wintypes.BOOL
    _user32.IsIconic.argtypes = [ctypes.wintypes.HWND]
    _user32.IsIconic.restype = ctypes.wintypes.BOOL
    _user32.GetWindowRect.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.RECT)]
    _user32.GetWindowRect.restype = ctypes.wintypes.BOOL
    _user32.GetClientRect.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.RECT)]
    _user32.GetClientRect.restype = ctypes.wintypes.BOOL
    _user32.MonitorFromPoint.argtypes = [ctypes.wintypes.POINT, ctypes.wintypes.DWORD]
    _user32.MonitorFromPoint.restype = ctypes.wintypes.HMONITOR
    _user32.ShowWindow.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = ctypes.wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = [ctypes.wintypes.HWND]
    _user32.SetForegroundWindow.restype = ctypes.wintypes.BOOL
    _user32.SetWindowPos.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, ctypes.wintypes.UINT]
    _user32.SetWindowPos.restype = ctypes.wintypes.BOOL
    if hasattr(_user32, "GetDpiForWindow"):  # Windows 10 1607 and later
        _user32.GetDpiForWindow.argtypes = [ctypes.wintypes.HWND]
        _user32.GetDpiForWindow.restype = ctypes.wintypes.UINT
    _HWND_TOPMOST, _HWND_NOTOPMOST = -1, -2
    _SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOZORDER, _SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
    _SW_MINIMIZE, _SW_RESTORE = 6, 9
    # Firefox, the default-browser fallback, adds its name to the page title (and "Private Browsing" in a
    # private window). Only the main window is matched with these: Firefox opens the mini page as a tab,
    # and a tab's window must not be sized, pinned or have its position saved as the mini window.
    _BROWSER_SUFFIXES = tuple(f" {dash} Mozilla Firefox{private}" for dash in ("\u2014", "-") for private in ("", " Private Browsing"))

    def _find_windows(*titles, browser_titles=False):
        found = []
        suffixes = _BROWSER_SUFFIXES if browser_titles else ()

        @_ENUM_PROC
        def check(hwnd, _):
            length = _user32.GetWindowTextLengthW(hwnd)
            if length and _user32.IsWindowVisible(hwnd):
                text = ctypes.create_unicode_buffer(length + 1)
                _user32.GetWindowTextW(hwnd, text, length + 1)
                if text.value in titles or text.value in {f"{t}{suffix}" for t in titles for suffix in suffixes}:
                    found.append(hwnd)
            return True

        _user32.EnumWindows(check, 0)
        return found

    def _set_topmost(hwnd, on_top):
        if not _user32.SetWindowPos(hwnd, _HWND_TOPMOST if on_top else _HWND_NOTOPMOST, 0, 0, 0, 0,
                                    _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE):
            terminal.warn(f"Could not change the mini window's Always on Top: {ctypes.WinError(ctypes.get_last_error())}")

    def _set_content_size(hwnd, width, height):
        """Size the window so its page area is width x height CSS pixels (None keeps the width)."""
        # The macro is per-monitor DPI aware, so window sizes are in physical pixels.
        scale = (_user32.GetDpiForWindow(hwnd) if hasattr(_user32, "GetDpiForWindow") else 96) / 96
        window, client = ctypes.wintypes.RECT(), ctypes.wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(window))
        _user32.GetClientRect(hwnd, ctypes.byref(client))
        frame_w = (window.right - window.left) - client.right
        frame_h = (window.bottom - window.top) - client.bottom
        new_w = round(width * scale) + frame_w if width else window.right - window.left
        _user32.SetWindowPos(hwnd, 0, 0, 0, new_w, round(height * scale) + frame_h,
                             _SWP_NOMOVE | _SWP_NOZORDER | _SWP_NOACTIVATE)

    def _saved_position():
        """Where the mini window was last left, or None if unknown or no longer on a screen."""
        try:
            with open(_position_file()) as f:
                x, y = json.load(f)["position"]
            point = ctypes.wintypes.POINT(int(x) + 20, int(y) + 20)  # MONITOR_DEFAULTTONULL
            return (int(x), int(y)) if _user32.MonitorFromPoint(point, 0) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _remember_position(hwnd):
        """Save the window's position every second until it closes."""
        last, path = None, _position_file()
        while _user32.IsWindow(hwnd):
            rect = ctypes.wintypes.RECT()
            if not _user32.IsIconic(hwnd) and _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                position = [rect.left, rect.top]
                if position != last:
                    try:
                        os.makedirs(os.path.dirname(path), exist_ok=True)
                        with open(path, "w") as f:
                            json.dump({"position": position}, f)
                        last = position
                    except OSError:
                        pass  # not worth interrupting the macro; it tries again next second
            time.sleep(1)

    def _resize_by(hwnd, delta, most):
        """Make the window delta CSS pixels taller, up to most CSS pixels in all."""
        scale = (_user32.GetDpiForWindow(hwnd) if hasattr(_user32, "GetDpiForWindow") else 96) / 96
        window = ctypes.wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(window))
        height = min(window.bottom - window.top + round(delta * scale), round(most * scale))
        _user32.SetWindowPos(hwnd, 0, 0, 0, window.right - window.left, height,
                             _SWP_NOMOVE | _SWP_NOZORDER | _SWP_NOACTIVATE)

    def _move_clear_of_buffs(hwnd):
        rect = ctypes.wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        scale = (_user32.GetDpiForWindow(hwnd) if hasattr(_user32, "GetDpiForWindow") else 96) / 96
        x, y = _tracker_spot(rect.right - rect.left, rect.bottom - rect.top, scale)
        _user32.SetWindowPos(hwnd, 0, x, y, 0, 0, _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE)

    def _fit_new_mini_window():
        # Chromium can hand the window to a browser that's already running, which ignores
        # --window-size, so wait for the window and size it here.
        for _ in range(100):
            windows = _find_windows(MINI_TITLE)
            if windows:
                position = _saved_position()
                for hwnd in windows:
                    _set_content_size(hwnd, WIDTH, _height)
                    if position:
                        _user32.SetWindowPos(hwnd, 0, position[0], position[1], 0, 0,
                                             _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE)
                    _set_topmost(hwnd, _on_top)
                    threading.Thread(target=_remember_position, args=(hwnd,), daemon=True).start()
                return
            time.sleep(0.1)

elif sys.platform == "darwin":
    def _main_window_elements():
        """Accessibility elements of every main window, with the owning app's pid."""
        import Quartz
        import ApplicationServices as AS

        infos = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll, Quartz.kCGNullWindowID) or []
        pids = {info.get("kCGWindowOwnerPID") for info in infos if info.get("kCGWindowName") in _main_titles}
        found = []
        for pid in pids:
            app = AS.AXUIElementCreateApplication(pid)
            err, windows = AS.AXUIElementCopyAttributeValue(app, AS.kAXWindowsAttribute, None)
            for window in (windows or []) if err == 0 else []:
                err, title = AS.AXUIElementCopyAttributeValue(window, AS.kAXTitleAttribute, None)
                if err == 0 and title in _main_titles:
                    found.append((pid, window))
        return found


def set_main_url(url):
    """The main window's address, so a window titled with it (Little Ardia) is found too."""
    global _main_titles
    _main_titles = ("Fuzzy Macro", url.split("//", 1)[-1].rstrip("/"))


def _open_in_browser(url, browser, command):
    if browser:
        try:
            subprocess.Popen(command(browser, url), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            pass  # the browser couldn't be launched, so use the default one below
    return "tab" if webbrowser.open(url, new=1) else False


def open_mini(url, on_top, browser=None, command=None):
    """Open the mini window at url. browser and command are the app browser and how to launch it (appBrowser)."""
    global _mac_helper, _on_top
    _on_top = bool(on_top)
    if sys.platform == "darwin":
        if _mac_helper and _mac_helper.poll() is None:
            _send_mac_helper("show")
            set_on_top(_on_top)
            return
        try:
            import WebKit  # noqa: F401 (only checks the helper can run)
        except ImportError:
            # Little Ardia titles its windows with the address, like the main window, so use a tab there
            _open_in_browser(url, None if os.path.basename(browser or "") == "Ardia" else browser, command)
            return
        helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mini_window_mac.py")
        _mac_helper = subprocess.Popen([sys.executable, helper, url, "1" if _on_top else "0", str(_height)],
                                       stdin=subprocess.PIPE)
    elif sys.platform == "win32":
        windows = _find_windows(MINI_TITLE)
        if windows:
            for hwnd in windows:
                _user32.ShowWindow(hwnd, _SW_RESTORE)
                _user32.SetForegroundWindow(hwnd)
            set_on_top(_on_top)
            return
        _open_in_browser(url, browser, lambda b, u: command(b, u) + [f"--window-size={WIDTH},{_height}"])
        threading.Thread(target=_fit_new_mini_window, daemon=True).start()
    elif sys.platform.startswith("linux"):
        _open_in_browser(url, browser, lambda b, u: command(b, u) + [f"--window-size={WIDTH},{_height}"])


def _send_mac_helper(line, helper=None):
    helper = helper or _mac_helper
    try:
        helper.stdin.write((line + "\n").encode())
        helper.stdin.flush()
    except (OSError, ValueError, AttributeError):
        pass  # the helper has exited


def _tracker_spot(width, height, scale=1):
    """Where the tracker window's top left goes: on screen, and clear of the buff bar it reads, which
    runs along the top of Roblox."""
    from modules.misc import appManager
    screen_width, screen_height = appManager.mw, appManager.mh
    try:
        left, top, roblox_width, _ = appManager.getWindowSize("roblox roblox")
    except Exception:
        left, top, roblox_width = 0, 0, screen_width  # as if Roblox filled the screen
    x = max(0, min(left + roblox_width - width - 10, screen_width - width))
    y = max(0, top + int(150 * scale))  # the bar ends about 100 down, or 130 under a title bar
    if y + height > screen_height:
        above = top - height
        y = above if above >= 0 else max(0, screen_height - height)
    return int(x), int(y)


def can_pin_tracker():
    """Whether Always on Top works here: a tab in an ordinary browser can't be pinned."""
    if sys.platform == "darwin":
        return importlib.util.find_spec("WebKit") is not None
    return sys.platform == "win32" and not _tracker_in_tab


def _tracker_launching():
    return _tracker_launched is not None and time.monotonic() - _tracker_launched < TRACKER_LAUNCH_SECONDS


def open_tracker(url, on_top, browser=None, command=None, page_open=False):
    """Open the Boost Tracker window, or bring it forward. page_open says a browser is already showing it.
    False if no window could be opened."""
    global _tracker_helper, _tracker_opened, _tracker_on_top, _tracker_launched, _tracker_in_tab
    _tracker_opened = True
    _tracker_on_top = on_top
    if sys.platform == "darwin":
        if _tracker_helper and _tracker_helper.poll() is None:
            _send_mac_helper("show", _tracker_helper)
            set_tracker_on_top(on_top)
            return True
        try:
            import WebKit  # noqa: F401 (only checks the helper can run)
        except ImportError:
            if page_open:
                _tracker_launched = None  # it has connected, so closing it allows another
            if page_open or _tracker_launching():
                return True
            if not _open_in_browser(url, None if os.path.basename(browser or "") == "Ardia" else browser, command):
                return False
            _tracker_launched = time.monotonic()
            return True
        helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mini_window_mac.py")
        spot = "%d,%d" % _tracker_spot(WIDTH, TRACKER_HEIGHT + 30)  # 30 for its title bar
        try:
            _tracker_helper = subprocess.Popen(
                [sys.executable, helper, url, "1" if on_top else "0", str(TRACKER_HEIGHT), TRACKER_TITLE, spot],
                stdin=subprocess.PIPE)
        except OSError:
            return False
    elif sys.platform == "win32":
        windows = _find_windows(TRACKER_TITLE)
        for hwnd in windows:
            _user32.ShowWindow(hwnd, _SW_RESTORE)
            _user32.SetForegroundWindow(hwnd)
            _set_topmost(hwnd, on_top)
        if windows:
            _tracker_launched = None
        # page_open only counts for a tab: a closed app window's page stays connected for a few seconds
        if page_open and _tracker_in_tab:
            _tracker_launched = None
            return True
        if windows or _tracker_launching():
            return True
        opened = _open_in_browser(url, browser, lambda b, u: command(b, u) + [f"--window-size={WIDTH},{TRACKER_HEIGHT}"])
        if not opened:
            return False
        _tracker_in_tab = opened == "tab"
        _tracker_launched = time.monotonic()
        threading.Thread(target=_pin_new_tracker, daemon=True).start()
    else:
        return bool(_open_in_browser(url, browser, command))
    return True


def _pin_new_tracker():
    global _tracker_launched
    for _ in range(100):
        windows = _find_windows(TRACKER_TITLE)
        if windows:
            _tracker_launched = None
            # a browser that was already running ignores --window-size
            for hwnd in windows:
                _set_content_size(hwnd, WIDTH, TRACKER_HEIGHT)
                _move_clear_of_buffs(hwnd)
            # asked now: the macro may have started while the window was opening
            with _tracker_pin_lock:
                if _tracker_on_top:
                    for hwnd in windows:
                        _set_topmost(hwnd, True)
            return
        time.sleep(0.1)


def tracker_opened():
    return _tracker_opened


def set_tracker_on_top(on_top):
    global _tracker_on_top
    with _tracker_pin_lock:
        _tracker_on_top = on_top
        if sys.platform == "darwin":
            if _tracker_helper:
                _send_mac_helper("top 1" if on_top else "top 0", _tracker_helper)
        elif sys.platform == "win32":
            for hwnd in _find_windows(TRACKER_TITLE):
                _set_topmost(hwnd, on_top)


def set_on_top(on_top):
    """Keep the open mini window above other windows, or stop doing so."""
    global _on_top
    _on_top = bool(on_top)
    if sys.platform == "darwin":
        _send_mac_helper("top 1" if _on_top else "top 0")
    elif sys.platform == "win32":
        for hwnd in _find_windows(MINI_TITLE):
            _set_topmost(hwnd, _on_top)


def fit_height(height, viewport=None):
    """Make the mini window as tall as its page content. height is the content's and viewport is how much
    the window shows now, both in CSS pixels."""
    global _height, _last_fit
    _height = max(120, min(900, int(height)))
    if sys.platform == "darwin":
        _send_mac_helper(f"height {_height}")
    elif sys.platform == "win32":
        # The page can report the same thing twice before it sees the resize, which would grow the window twice
        measured, now = (_height, viewport), time.monotonic()
        if viewport is not None and measured == _last_fit[0] and now - _last_fit[1] < 0.5:
            return
        _last_fit = (measured, now)
        for hwnd in _find_windows(MINI_TITLE):
            if _user32.IsIconic(hwnd):
                continue  # a minimized window has no page height to go by
            # A Chromium app window draws its title bar inside what Windows counts as the client
            # area, so go by what the page can see rather than by the window's own measurements.
            if viewport is None:
                _set_content_size(hwnd, None, _height)
            elif not 0 <= viewport - _height <= 1:  # 1 px is rounding at 125% and 150% scaling
                _resize_by(hwnd, _height - viewport, _height + 200)


def is_on_top():
    return _on_top


def close_mini():
    """Close the helper windows: the mini window and the Boost Tracker."""
    for helper in (_mac_helper, _tracker_helper):
        if sys.platform == "darwin" and helper and helper.poll() is None:
            helper.terminate()


def minimize_main():
    """Minimize the main window. Returns False when it couldn't be found or the OS refused."""
    try:
        if sys.platform == "win32":
            windows = _find_windows(*_main_titles, browser_titles=True)
            for hwnd in windows:
                _user32.ShowWindow(hwnd, _SW_MINIMIZE)
            return bool(windows)
        if sys.platform == "darwin":
            import ApplicationServices as AS
            windows = _main_window_elements()
            return any(AS.AXUIElementSetAttributeValue(w, AS.kAXMinimizedAttribute, True) == 0 for _, w in windows)
    except Exception as error:
        terminal.warn(f"Could not minimize the main window: {error!r}")
    return False


def restore_main():
    """Bring the main window back and to the front. Returns False when it couldn't be found."""
    try:
        if sys.platform == "win32":
            windows = _find_windows(*_main_titles, browser_titles=True)
            for hwnd in windows:
                _user32.ShowWindow(hwnd, _SW_RESTORE)
                _user32.SetForegroundWindow(hwnd)
            return bool(windows)
        if sys.platform == "darwin":
            import ApplicationServices as AS
            from AppKit import NSRunningApplication, NSApplicationActivateIgnoringOtherApps
            windows = _main_window_elements()
            for pid, window in windows:
                AS.AXUIElementSetAttributeValue(window, AS.kAXMinimizedAttribute, False)
                AS.AXUIElementPerformAction(window, AS.kAXRaiseAction)
                app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                if app:
                    app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
            return bool(windows)
    except Exception as error:
        terminal.warn(f"Could not bring back the main window: {error!r}")
    return False
