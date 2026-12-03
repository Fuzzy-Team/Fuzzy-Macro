"""The app's own window for the macro's GUI, used instead of Chrome.

gui.py starts this as a separate process with the GUI's address. The macro process keeps its
main thread for gevent and the keyboard listener, and quits by itself once this window's page
disconnects. This process quits when its window closes, or when the macro process exits.
"""
import os
import sys

from AppKit import (
    NSAlert,
    NSAlertFirstButtonReturn,
    NSApp,
    NSApplication,
    NSApplicationActivationPolicyRegular,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSMenu,
    NSMenuItem,
    NSModalResponseOK,
    NSOpenPanel,
    NSScreen,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
)
from Foundation import NSURL, NSObject, NSTimer, NSURLRequest
from WebKit import WKWebView, WKWebViewConfiguration

URL = sys.argv[1]
PARENT = os.getppid()
TITLE = "Fuzzy Macro"
DOWNLOAD_POLICY = 2  # WKNavigationActionPolicyDownload, macOS 11.3+


def unique_download_path(name):
    folder = os.path.expanduser("~/Downloads")
    stem, ext = os.path.splitext(os.path.basename(name) or "download")
    path = os.path.join(folder, stem + ext)
    n = 1
    while os.path.exists(path):
        path = os.path.join(folder, f"{stem} ({n}){ext}")
        n += 1
    return path


class Delegate(NSObject):
    # App: closing the window quits, and quit once the macro process is gone
    def applicationShouldTerminateAfterLastWindowClosed_(self, app):
        return True

    def watchParent_(self, timer):
        if os.getppid() != PARENT:
            NSApp.terminate_(None)

    # Page: alert() and confirm() as sheets on the window
    def webView_runJavaScriptAlertPanelWithMessage_initiatedByFrame_completionHandler_(self, webView, message, frame, done):
        alert = NSAlert.alloc().init()
        alert.setMessageText_(TITLE)
        alert.setInformativeText_(message)
        alert.beginSheetModalForWindow_completionHandler_(webView.window(), lambda response: done())

    def webView_runJavaScriptConfirmPanelWithMessage_initiatedByFrame_completionHandler_(self, webView, message, frame, done):
        alert = NSAlert.alloc().init()
        alert.setMessageText_(TITLE)
        alert.setInformativeText_(message)
        alert.addButtonWithTitle_("OK")
        alert.addButtonWithTitle_("Cancel")
        alert.beginSheetModalForWindow_completionHandler_(webView.window(), lambda response: done(response == NSAlertFirstButtonReturn))

    # Page: <input type="file">
    def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(self, webView, parameters, frame, done):
        panel = NSOpenPanel.openPanel()
        panel.setAllowsMultipleSelection_(parameters.allowsMultipleSelection())
        panel.beginSheetModalForWindow_completionHandler_(
            webView.window(), lambda response: done(panel.URLs() if response == NSModalResponseOK else None)
        )

    # Page: window.close(), which the updater uses before restarting
    def webViewDidClose_(self, webView):
        webView.window().close()

    # Page: links with a download attribute save to Downloads, like a browser
    def webView_decidePolicyForNavigationAction_decisionHandler_(self, webView, action, decide):
        decide(DOWNLOAD_POLICY if action.shouldPerformDownload() else 1)

    def webView_navigationAction_didBecomeDownload_(self, webView, action, download):
        download.setDelegate_(self)

    def download_decideDestinationUsingResponse_suggestedFilename_completionHandler_(self, download, response, name, done):
        done(NSURL.fileURLWithPath_(unique_download_path(name)))


def menu_item(title, action, key):
    return NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, key)


def build_menu():
    # Without an Edit menu, copy and paste shortcuts do nothing in the page's text fields
    bar = NSMenu.alloc().init()
    menus = (
        ("", (("Hide Fuzzy Macro", "hide:", "h"), ("Quit Fuzzy Macro", "terminate:", "q"))),
        ("Edit", (("Undo", "undo:", "z"), ("Redo", "redo:", "Z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"),
                  ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a"))),
        ("Window", (("Minimize", "performMiniaturize:", "m"), ("Close", "performClose:", "w"))),
    )
    for title, items in menus:
        menu = NSMenu.alloc().initWithTitle_(title)
        for item in items:
            menu.addItem_(menu_item(*item))
        holder = NSMenuItem.alloc().init()
        holder.setSubmenu_(menu)
        bar.addItem_(holder)
    return bar


def main():
    app = NSApplication.sharedApplication()
    # The app hides itself from the Dock (the macro process has no window), so this window brings it back
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    delegate = Delegate.alloc().init()
    app.setDelegate_(delegate)
    app.setMainMenu_(build_menu())

    screen = NSScreen.mainScreen().visibleFrame()
    width, height = min(1200, screen.size.width * 0.9), min(800, screen.size.height * 0.9)
    style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, width, height), style, NSBackingStoreBuffered, False)
    window.setTitle_(TITLE)
    window.setReleasedWhenClosed_(False)
    window.center()
    window.setFrameAutosaveName_("MainWindow")

    webView = WKWebView.alloc().initWithFrame_configuration_(window.contentView().bounds(), WKWebViewConfiguration.alloc().init())
    webView.setAutoresizingMask_(18)  # width and height follow the window
    webView.setUIDelegate_(delegate)
    webView.setNavigationDelegate_(delegate)
    webView.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(URL)))
    window.setContentView_(webView)

    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1.0, delegate, "watchParent:", None, True)
    window.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)
    app.run()


if __name__ == "__main__":
    main()
