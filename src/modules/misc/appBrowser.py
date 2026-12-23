"""Finds a Chromium-based browser that can show the macro's window as a standalone app (`--app=URL`)."""
import os
import platform
import plistlib
import shlex
import subprocess
import sys
from shutil import which

# macOS bundle ids, with Chrome first and the default browser next if supported
_MAC_BUNDLES = [
    "com.google.Chrome",
    "org.chromium.Chromium",
    "com.ardia.browser",
    "com.brave.Browser",
    "com.microsoft.edgemac",
    "company.thebrowser.Browser",
    "com.vivaldi.Vivaldi",
    "com.operasoftware.Opera",
]
_WINDOWS_EXES = ["chrome.exe", "msedge.exe", "brave.exe", "vivaldi.exe", "opera.exe"]
_LINUX_COMMANDS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "microsoft-edge", "vivaldi"]


def _mac_default_bundle():
    path = os.path.expanduser("~/Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist")
    try:
        with open(path, "rb") as f:
            handlers = plistlib.load(f).get("LSHandlers", [])
    except Exception:
        return None
    return next((h.get("LSHandlerRoleAll") for h in handlers if h.get("LSHandlerURLScheme") == "https"), None)


def _mac_executable(bundle_id):
    """Path of the browser's executable, or None if it isn't installed or needs a newer macOS."""
    try:
        found = subprocess.check_output(["mdfind", f"kMDItemCFBundleIdentifier == '{bundle_id}'"], text=True).split("\n")
        app = next(p for p in found if p.endswith(".app"))
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except Exception:
        return None
    # A browser that needs a newer macOS crashes on launch, so skip it
    version = lambda s: tuple(int(part) for part in s.split(".")[:2] if part.isdigit())
    if version(platform.mac_ver()[0]) < version(info.get("LSMinimumSystemVersion", "0")):
        return None
    # Leftover app folders turn up in Spotlight too, so only count one whose executable can run
    executable = os.path.join(app, "Contents", "MacOS", info["CFBundleExecutable"])
    return executable if os.access(executable, os.X_OK) else None


def _windows_executable(exe):
    import winreg
    for hive in winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE:
        try:
            with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                path = winreg.QueryValue(key, None)
        except OSError:
            continue
        if os.path.isfile(path):
            return path
    return None


def command(browser, url):
    """The command that opens url as a standalone app window in the browser find() returned."""
    if os.path.basename(browser) != "Ardia":
        return [browser, "--incognito", f"--app={url}"]
    # Ardia refuses a second launch and ignores --app, so use its Little Ardia window. That needs the
    # ardia command to be allowed to control Ardia; without it, hand the link to Ardia like any other app would.
    ardia = which("ardia") or os.path.expanduser("~/.local/bin/ardia")
    return ["sh", "-c", f"{shlex.quote(ardia)} call littleArdia.open -p url={shlex.quote(url)} || open -a Ardia {shlex.quote(url)}"]


def find():
    """Chrome, then the default Chromium browser on macOS, then another installed browser. None if none is found."""
    if sys.platform == "darwin":
        default = _mac_default_bundle()
        bundles = _MAC_BUNDLES.copy()
        if default in bundles[1:]:
            bundles.remove(default)
            bundles.insert(1, default)
        candidates = (_mac_executable(b) for b in bundles)
    elif sys.platform.startswith("win"):
        candidates = (_windows_executable(e) for e in _WINDOWS_EXES)
    else:
        candidates = (which(c) for c in _LINUX_COMMANDS)
    return next((p for p in candidates if p), None)
