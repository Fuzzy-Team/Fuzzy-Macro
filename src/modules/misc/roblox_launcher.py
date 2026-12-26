"""Windows: open roblox:// join links in the Roblox the player uses.

Windows can hand roblox:// to a version the player isn't signed in to, and joins then stop at its sign-in page.
So links go straight to the version that was open last, or to the one chosen in Config. The website version (or a
bootstrapper such as Bloxstrap) registers itself under roblox-player, and the Store version in Windows' app list.
"""

import glob
import os
import re
import subprocess

from modules.logging import terminal
from modules.misc import settingsManager

# the last two are the older Store app and the Windows program that owns its window
STORE_MARKERS = ("\\windowsapps\\", "\\xboxgames\\", "\\windows10universal.exe", "\\applicationframehost.exe")


def is_store_path(path):
    path = path.replace("/", "\\").lower()
    return any(marker in path for marker in STORE_MARKERS)


def note_open_player(paths):
    """Call with the paths of the running Roblox players, so later links open the same version.
    Kept in a file: the process that closes Roblox after a disconnect isn't the one that opens the next link."""
    if paths:
        settingsManager.saveUserText("last_roblox_player.txt", "store" if all(map(is_store_path, paths)) else "website")


def program_from_command(command):
    """The program in a registered command such as '"C:\\...\\RobloxPlayerBeta.exe" %1', or None."""
    match = re.match(r'\s*(?:"([^"]+)"|(.+?\.exe)\b)', command or "", re.IGNORECASE)
    return (match.group(1) or match.group(2)) if match else None


def website_player():
    """Path of the installed website version or bootstrapper, or None."""
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            command = winreg.QueryValue(root, r"Software\Classes\roblox-player\shell\open\command")
        except OSError:
            continue
        program = program_from_command(command)
        if program and os.path.isfile(program) and not is_store_path(program):
            return program
    return None


def performance_stats_visible(folder=None):
    """True when Roblox's Performance Stats strip is on. It covers prompts at the top of the game, such as Claim Hive."""
    folder = folder or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Roblox")
    files = glob.glob(os.path.join(folder, "GlobalBasicSettings_*.xml"))
    try:
        # old versions leave their files behind, so only the last one written counts
        with open(max(files, key=os.path.getmtime), encoding="utf-8", errors="ignore") as f:
            return re.search(r'name="PerformanceStatsVisible">\s*true', f.read(), re.IGNORECASE) is not None
    except (OSError, ValueError):
        return False


def store_link_class():
    """The registered class that opens roblox:// in the Microsoft Store version, or None when it isn't installed."""
    import winreg
    packages = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    for package in _subkeys(winreg, packages):
        if not package.lower().startswith("robloxcorporation.roblox"):
            continue
        for app in _subkeys(winreg, f"{packages}\\{package}"):
            try:
                links = rf"{packages}\{package}\{app}\Capabilities\URLAssociations"
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, links) as key:
                    return winreg.QueryValueEx(key, "roblox")[0]
            except OSError:
                continue
    return None


def _subkeys(winreg, path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return [winreg.EnumKey(key, index) for index in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []


def _open_with_class(link, name):
    """Open a link with one registered class, whichever app is the Windows default for it."""
    import ctypes.wintypes
    wintypes = ctypes.wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
                    ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                    ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    SEE_MASK_CLASSNAME, SEE_MASK_NOASYNC, SEE_MASK_FLAG_NO_UI, SW_SHOWNORMAL = 0x1, 0x100, 0x400, 1
    info = ShellExecuteInfo(fMask=SEE_MASK_CLASSNAME | SEE_MASK_NOASYNC | SEE_MASK_FLAG_NO_UI, lpVerb="open", lpFile=link,
                            lpClass=name, nShow=SW_SHOWNORMAL)
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteExW(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())


def open_link(link):
    version = settingsManager.loadAllSettings().get("roblox_version", "auto")
    if version == "auto":
        # empty until a version has been seen. Windows picks then: guessing the website one would be wrong for Store players
        version = settingsManager.loadUserText("last_roblox_player.txt").strip()
    try:
        if version == "website":
            program = website_player()
            if program:
                subprocess.Popen([program, link], cwd=os.path.dirname(program), close_fds=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
        elif version == "store":
            name = store_link_class()
            if name:
                _open_with_class(link, name)
                return
        if version in ("website", "store"):
            terminal.warn(f"The {version} version of Roblox isn't installed. Using the Windows default")
    except OSError as exc:
        terminal.warn(f"Could not open the {version} version of Roblox: {exc}. Using the Windows default")
    os.startfile(link)
