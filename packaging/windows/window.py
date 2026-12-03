"""The app's own window for the macro's GUI on Windows, used instead of Chrome.

gui.py starts this as a separate process with the GUI's address. It shows the page in Microsoft's
WebView2, the Chromium engine built into Windows 10 and 11, which handles alerts, file pickers and
downloads itself. The macro quits by itself once this window's page disconnects, and this window
closes when the macro process exits.
"""
import ctypes
import os
import sys
import threading
import webbrowser

URL = sys.argv[1]
TITLE = "Fuzzy Macro"
# Beside the macro's files, so tabs and the theme the page keeps in localStorage survive restarts
STORAGE = os.path.join(os.environ["LOCALAPPDATA"], "Fuzzy Macro", "WebView")

SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF


def wait_for_parent():
    # A handle opened now keeps pointing at the macro process even if Windows reuses its id later
    kernel32 = ctypes.windll.kernel32
    parent = kernel32.OpenProcess(SYNCHRONIZE, False, os.getppid())
    if parent:
        kernel32.WaitForSingleObject(parent, INFINITE)


def close_with_parent(window):
    wait_for_parent()
    window.destroy()


def main():
    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window(TITLE, URL, width=1200, height=800, min_size=(800, 560))
    threading.Thread(target=close_with_parent, args=(window,), daemon=True).start()
    webview.start(gui="edgechromium", private_mode=False, storage_path=STORAGE)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Without the WebView2 runtime (some older Windows 10 installs), use the default browser
        print(f"Could not open the app window: {exc}")
        webbrowser.open(URL)
        # The macro quits when this process ends, so stay until it quits by itself once the tab closes
        wait_for_parent()
