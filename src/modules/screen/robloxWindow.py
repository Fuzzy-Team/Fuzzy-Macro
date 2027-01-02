import sys
import time

from modules.screen import screenData, virtual_display
from operator import itemgetter
from modules.misc.appManager import getWindowSize, enterRobloxFullscreen, robloxWindowVisible

def titleBarHeight():
    """Points of title bar at the top of the bounds getWindowSize gives for Roblox."""
    # Windows bounds are the client area, which never includes it
    return titleBarHeightMac() if sys.platform == "darwin" else 0

def titleBarHeightMac():
    """0 when Roblox is fullscreen or can't be asked. Only reads; the window is left as it is."""
    import Quartz
    try:
        import HIServices as AX
    except ImportError:
        try:
            import ApplicationServices as AX
        except ImportError:
            return 0

    def attribute(element, name):
        err, value = AX.AXUIElementCopyAttributeValue(element, name, None)
        return value if err == 0 else None

    def unpack(element, name, kind):
        value = attribute(element, name)
        if value is None:
            return None
        ok, result = AX.AXValueGetValue(value, kind, None)
        return result if ok else None

    for win in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListExcludeDesktopElements | Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID):
        if f'{win.get(Quartz.kCGWindowOwnerName, "")} {win.get(Quartz.kCGWindowName, "")}'.strip() != "Roblox Roblox":
            continue
        windows = attribute(AX.AXUIElementCreateApplication(win[Quartz.kCGWindowOwnerPID]), "AXWindows")
        if not windows or attribute(windows[0], "AXFullScreen") is not False:
            return 0
        closeButton = attribute(windows[0], "AXCloseButton")
        if closeButton is None:
            return 0
        window = unpack(windows[0], "AXPosition", AX.kAXValueCGPointType)
        button = unpack(closeButton, "AXPosition", AX.kAXValueCGPointType)
        size = unpack(closeButton, "AXSize", AX.kAXValueCGSizeType)
        if window is None or button is None or size is None:
            return 0
        # the close button sits centred in the title bar
        return int(round(2 * (button.y - window.y) + size.height))
    return 0

class RobloxWindowBounds:
    '''
    Class to handle roblox window info and bss y offset
    '''

    def __init__(self):
        self.screenw, self.screenh = virtual_display.screen_size()
        self.mx = 0
        self.my = 0
        self.mw = self.screenw
        self.mh = self.screenh
        self.bounds = (self.mx, self.my, self.mw, self.mh)
        self.boundsReady = False
        self.yOffset = 21 #bss offset due to the new ui

        screenInfo = screenData.getScreenData()
        self.display_type, self.ww, self.wh, self.ysm, self.xsm, self.ylm, self.xlm = itemgetter("display_type", "screen_width","screen_height", "y_multiplier", "x_multiplier", "y_length_multiplier", "x_length_multiplier")(screenInfo)
        self.isRetina = self.display_type == "retina"
        self.multi = 2 if self.isRetina else 1 #used for pixel calculation compatibility between retina and non-retina displays

    def checkDrawingScale(self):
        if sys.platform != "win32" or not self.boundsReady:
            return
        from modules.screen import windows_scale
        now = time.monotonic()
        if now < self._nextScaleCheck:
            return
        # Walking past hives can check several prompts per frame. Recheck less often once the key is clear.
        self._nextScaleCheck = now + 0.1
        bounds = windows_scale.checkPrompt()
        if bounds:
            self._nextScaleCheck = now + 5
            self.bounds = bounds
            self.mx, self.my, self.mw, self.mh = bounds

    def setRobloxWindowBounds(self, setYOffset = True, cancelled = None):
        self._nextScaleCheck = 0
        if virtual_display.active():
            result = virtual_display.prepare_window(cancelled)
            if not result.get("window_ready"):
                self.boundsReady = False
                if setYOffset:
                    raise virtual_display.DisplayError("Roblox has no window on Fuzzy Display.")
                return
            mw, mh = virtual_display.size()
            self.mx, self.my, self.mw, self.mh = 0, 0, mw, mh
            self.bounds = (0, 0, mw, mh)
            self.boundsReady = mw > 0 and mh > 0
            return
        # A windowed Roblox includes its title bar in the window bounds. Fullscreen removes it.
        if setYOffset:
            enterRobloxFullscreen()
        visible = robloxWindowVisible()
        mx, my, mw, mh = getWindowSize("roblox roblox")
        self.mx, self.my, self.mw, self.mh = mx, my, mw, mh
        self.bounds = (mx, my, mw, mh)
        self.boundsReady = bool(visible) and mw > 0 and mh > 0
