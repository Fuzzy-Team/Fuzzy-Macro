"""The macOS mini window: a small WebKit window showing mini.html, run as its own process.

    python mini_window_mac.py URL ON_TOP HEIGHT [TITLE X,Y]

TITLE and X,Y are for the Boost Tracker's window: where its top left opens, measured from the screen's top left.

It reads one command per line on stdin: "top 1", "top 0", "height N" or "show". It quits when stdin
closes, so it never outlives the macro. mini_window.py starts it.
"""
import os
import select
import sys
import threading

if sys.platform != "darwin":
    sys.exit("The mini window helper only runs on macOS.")

import AppKit
import WebKit
from Foundation import NSObject, NSURL, NSURLRequest
from PyObjCTools import AppHelper

TITLE = "Fuzzy Macro Mini"
WIDTH = 340  # matches mini_window.py
STYLE = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
         | AppKit.NSWindowStyleMaskMiniaturizable | AppKit.NSWindowStyleMaskResizable)


class Controller(NSObject):
    def windowWillClose_(self, notification):
        AppKit.NSApp.terminate_(None)

    def applyCommand_(self, line):
        if line == "show":
            self.window.makeKeyAndOrderFront_(None)
            AppKit.NSApp.activateIgnoringOtherApps_(True)
        elif line.startswith("top "):
            self.setOnTop_(line == "top 1")
        elif line.startswith("height "):
            self.setContentHeight_(int(line.split()[1]))

    def setContentHeight_(self, height):
        # Grow or shrink downward, keeping the title bar where it is
        frame = self.window.frame()
        content = self.window.contentRectForFrameRect_(frame)
        delta = height - content.size.height
        if abs(delta) < 1:
            return
        frame.origin.y -= delta
        frame.size.height += delta
        self.window.setFrame_display_animate_(frame, True, False)

    def setOnTop_(self, on_top):
        self.window.setLevel_(AppKit.NSFloatingWindowLevel if on_top else AppKit.NSNormalWindowLevel)


def read_commands(controller):
    for line in sys.stdin:
        controller.performSelectorOnMainThread_withObject_waitUntilDone_("applyCommand:", line.strip(), False)
    AppHelper.callAfter(AppKit.NSApp.terminate_, None)


def waiting_commands():
    """The commands sent while the window was still being set up."""
    received = b""
    while select.select([sys.stdin.fileno()], [], [], 0)[0]:
        chunk = os.read(sys.stdin.fileno(), 1024)  # not sys.stdin, which would buffer later lines too
        if not chunk:
            break
        received += chunk
    return received.decode().splitlines()


def main():
    url, on_top, height = sys.argv[1], sys.argv[2] == "1", int(sys.argv[3])
    app = AppKit.NSApplication.sharedApplication()
    # No Dock icon of its own: the macro already has one in Terminal.
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)

    visible = AppKit.NSScreen.mainScreen().visibleFrame()
    frame = AppKit.NSMakeRect(visible.origin.x + visible.size.width - WIDTH - 24,
                              visible.origin.y + visible.size.height - height - 24, WIDTH, height)
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        frame, STYLE, AppKit.NSBackingStoreBuffered, False)
    title = sys.argv[4] if len(sys.argv) > 4 else TITLE
    window.setTitle_(title)
    window.setReleasedWhenClosed_(False)
    window.setContentMinSize_(AppKit.NSMakeSize(280, 120))
    window.setFrameAutosaveName_("FuzzyMacroMiniWindow" if title == TITLE else title.replace(" ", ""))  # reopens where it was left
    if len(sys.argv) > 5:  # over the remembered place, which may cover the buff bar
        x, y = map(int, sys.argv[5].split(","))
        top = AppKit.NSScreen.screens()[0].frame().size.height - y  # AppKit counts up from the bottom
        window.setFrameTopLeftPoint_(AppKit.NSMakePoint(x, top))
    # Stay visible on every Space and next to a fullscreen Roblox, like a utility panel
    window.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                  | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)

    webview = WebKit.WKWebView.alloc().initWithFrame_configuration_(
        window.contentView().bounds(), WebKit.WKWebViewConfiguration.alloc().init())
    webview.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
    window.contentView().addSubview_(webview)
    webview.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(url)))

    controller = Controller.alloc().init()
    controller.window = window
    # The tracker is unpinned when the macro starts. If that happened while this was opening, taking
    # focus now would take it from Roblox.
    unpinned = False
    if len(sys.argv) > 5:
        for line in waiting_commands():
            if line.startswith("top "):
                on_top, unpinned = line == "top 1", line == "top 0"
    controller.setOnTop_(on_top)
    window.setDelegate_(controller)
    if unpinned:
        window.orderFrontRegardless()
    else:
        window.makeKeyAndOrderFront_(None)
        app.activateIgnoringOtherApps_(True)

    threading.Thread(target=read_commands, args=(controller,), daemon=True).start()
    AppHelper.runEventLoop()


if __name__ == "__main__":
    main()
