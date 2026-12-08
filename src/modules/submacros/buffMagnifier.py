"""Buff bar magnifier tool: shows an enlarged live copy of the game's buff bar beside the play area.

The overlay lives in its own process because AppKit windows need a process's main thread, and the
GUI's main thread belongs to the web server. Stopping the tool terminates that process, which
removes the window.
"""
import multiprocessing
import os
import sys
import threading
import time

from modules.screen import virtual_display

POSITIONS = {
    "top-center": "Top Center",
    "top-right": "Top Right",
    "bottom-left": "Bottom Left",
    "bottom-right": "Bottom Right",
}
DEFAULT_ZOOM = 2.0
DEFAULT_WIDTH = 400  # points of the buff bar, counted from the left edge of the game
MIN_WIDTH = 100
MAX_ZOOM = 4.0
MARGIN = 12
REFRESH_SECONDS = 0.1
SETTINGS_SECONDS = 1.0
ROBLOX = "Roblox"

# Shared state codes, written by the overlay process and read by the GUI
STARTING, SHOWING, NO_ROBLOX, CAPTURE_FAILED = range(4)
MAC_ONLY_MESSAGE = "The buff magnifier is only available on macOS."

STATE_MESSAGES = {
    STARTING: "Starting the magnifier.",
    SHOWING: "Magnifying the buff bar. Stop it with the macro's configured stop hotkey.",
    NO_ROBLOX: "Waiting for Roblox to be in front.",
    CAPTURE_FAILED: "Cannot read the screen. Check Screen Recording permission for Terminal.",
}


def read_options(settings):
    """(zoom, crop width in points, position) from settings, clamped to values the tool supports."""
    try:
        zoom = float(settings.get("buff_magnifier_zoom", DEFAULT_ZOOM))
    except (TypeError, ValueError):
        zoom = DEFAULT_ZOOM
    try:
        width = int(float(settings.get("buff_magnifier_width", DEFAULT_WIDTH)))
    except (TypeError, ValueError):
        width = DEFAULT_WIDTH
    position = settings.get("buff_magnifier_position")
    if position not in POSITIONS:
        position = "top-center"
    return min(MAX_ZOOM, max(1.0, zoom)), max(MIN_WIDTH, width), position


def crop_width(options, game_width):
    return min(game_width, options[1])


def crop_buff_bar(strip, width_points, multi):
    """The left part of a buff bar strip. `multi` is 2 on Retina, where the strip has 2 pixels per point."""
    return strip[:, :int(round(width_points * multi))]


def overlay_rect(options, window, bar):
    """Where the magnifier goes, as (x, y, w, h) in screen points.

    `window` and `bar` are (x, y, w, h) rects of the game window and of the buff bar strip.
    The overlay is bar-sized times the zoom, stays inside the game window, and is moved below
    the bar if it would cover the strip being captured.
    """
    zoom, _, position = options
    width = crop_width(options, window[2])
    zoom = min(zoom, (window[2] - 2 * MARGIN) / width) #shrink both sides together so the picture is not stretched
    w, h = int(round(width * zoom)), int(round(bar[3] * zoom))
    right = window[0] + window[2] - MARGIN - w
    x = {"top-center": window[0] + (window[2] - w) // 2, "top-right": right, "bottom-right": right, "bottom-left": window[0] + MARGIN}[position]
    y = window[1] + MARGIN if position.startswith("top") else window[1] + window[3] - MARGIN - h
    covers_bar = x < bar[0] + width and x + w > bar[0] and y < bar[1] + bar[3] and y + h > bar[1]
    if covers_bar:
        y = bar[1] + bar[3] + MARGIN
    return x, y, w, h


class Overlay:
    """A borderless, click-through window above the game that can't be captured by screenshots."""

    def __init__(self):
        from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSBackingStoreBuffered,
                            NSColor, NSScreen, NSView, NSWindow)
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        self._screen_height = NSScreen.screens()[0].frame().size.height
        window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(((0, 0), (1, 1)), 0, NSBackingStoreBuffered, False)
        window.setBackgroundColor_(NSColor.blackColor())
        window.setLevel_(25)  # status window level, above a fullscreen game
        window.setIgnoresMouseEvents_(True)
        window.setSharingType_(0)  # NSWindowSharingNone: left out of screen captures, so the strip is never captured with its own copy
        window.setCollectionBehavior_(1 | 16 | 64 | 256)  # all spaces, stationary, not in the window cycle, fullscreen auxiliary
        window.setHasShadow_(False)
        window.setHidesOnDeactivate_(False)
        window.setReleasedWhenClosed_(False)
        view = NSView.alloc().initWithFrame_(((0, 0), (1, 1)))
        view.setWantsLayer_(True)
        view.layer().setContentsGravity_("resize")
        view.layer().setBorderWidth_(1)
        view.layer().setBorderColor_(self._cg_color(0.5))
        window.setContentView_(view)
        self._window, self._view = window, view

    @staticmethod
    def _cg_color(gray):
        import Quartz
        return Quartz.CGColorCreateGenericGray(gray, 1)

    def show(self, rect, bgra):
        """Place the window at rect (screen points, top-left origin) showing the BGRA array."""
        import Quartz
        from Foundation import NSData
        x, y, w, h = rect
        self._window.setFrame_display_(((x, self._screen_height - y - h), (w, h)), True)
        height, width = bgra.shape[:2]
        data = NSData.dataWithBytes_length_(bgra.tobytes(), width * height * 4)
        image = Quartz.CGImageCreate(
            width, height, 8, 32, width * 4, Quartz.CGColorSpaceCreateDeviceRGB(),
            Quartz.kCGBitmapByteOrder32Little | Quartz.kCGImageAlphaNoneSkipFirst,
            Quartz.CGDataProviderCreateWithCFData(data), None, False, Quartz.kCGRenderingIntentDefault)
        self._view.layer().setContents_(image)
        self._window.orderFrontRegardless()

    def hide(self):
        self._window.orderOut_(None)


def run_overlay(state, parent_pid):
    """Process target: follow the game's buff bar and mirror it until the process is terminated."""
    import objc
    from AppKit import NSApplication, NSObject, NSTimer
    import modules.misc.settingsManager as settingsManager
    from modules.misc.appManager import isAppFocused
    from modules.reports.buffs import BuffDetector
    from modules.screen.robloxWindow import RobloxWindowBounds

    game = RobloxWindowBounds()
    game.setRobloxWindowBounds()  # like the macro, work from a fullscreen game
    detector = BuffDetector(game)
    overlay = Overlay()
    options = [read_options({}), 0]  # parsed options, time they were loaded

    def tick():
        if os.getppid() != parent_pid:  # the app is gone, so is this tool
            os._exit(0)
        if time.monotonic() - options[1] > SETTINGS_SECONDS:
            options[:] = [read_options(settingsManager.loadAllSettings()), time.monotonic()]
        if not isAppFocused(ROBLOX):
            overlay.hide()
            state.value = NO_ROBLOX
            return
        game.setRobloxWindowBounds(setYOffset=False)  # follows the game window as it moves or resizes
        try:
            strip = detector.screenshotBuffArea()
        except Exception as error:
            if state.value != CAPTURE_FAILED:
                print(f"Buff magnifier cannot capture the screen: {error}")
            overlay.hide()
            state.value = CAPTURE_FAILED
            return
        window = (game.mx, game.my, game.mw, game.mh)
        rect = overlay_rect(options[0], window, detector.buffAreaRegion())
        overlay.show(rect, crop_buff_bar(strip, crop_width(options[0], game.mw), game.multi))
        state.value = SHOWING

    class Ticker(NSObject):
        def tick_(self, timer):
            tick()

    ticker = Ticker.alloc().init()
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(REFRESH_SECONDS, ticker, objc.selector(ticker.tick_, signature=b"v@:@"), None, True)
    NSApplication.sharedApplication().run()


class BuffMagnifierRunner:
    def __init__(self):
        self._lock = threading.Lock()
        self._process = None
        self._state = None

    def is_active(self):
        with self._lock:
            return bool(self._process and self._process.is_alive())

    def get_status(self):
        with self._lock:
            process, state = self._process, self._state
            if process and process.is_alive():
                return {"running": True, "state": "running", "message": STATE_MESSAGES[state.value]}
            if process and process.exitcode:
                self._process = None
                return {"running": False, "state": "finished", "message": "The magnifier stopped unexpectedly. Check the macro log."}
            if sys.platform != "darwin":
                return {"running": False, "state": "idle", "message": MAC_ONLY_MESSAGE}
            return {"running": False, "state": "idle", "message": "Ready. Start it with its hotkey or the button."}

    def start(self, run_state=3):
        if sys.platform != "darwin":
            return {"ok": False, "message": MAC_ONLY_MESSAGE}
        if virtual_display.active():
            return {"ok": False, "message": "The magnifier is not available in 1080p display mode."}
        if run_state != 3:
            return {"ok": False, "message": "Stop the macro before starting this tool."}
        with self._lock:
            if self._process and self._process.is_alive():
                return {"ok": False, "message": "The tool is already running."}
            context = multiprocessing.get_context("spawn")
            self._state = context.Value("i", STARTING)
            self._process = context.Process(target=run_overlay, args=(self._state, os.getpid()), daemon=True)
            self._process.start()
        return {"ok": True, "message": "Buff magnifier started."}

    def stop(self):
        with self._lock:
            process, self._process = self._process, None
        if process and process.is_alive():
            process.terminate()
            process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
        return {"ok": True, "message": "Buff magnifier stopped."}
