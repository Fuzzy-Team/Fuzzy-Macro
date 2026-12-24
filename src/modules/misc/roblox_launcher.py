"""Windows: open roblox:// join links in the Roblox the player uses.

Windows can hand roblox:// to the Microsoft Store version even when the website version is the one signed in.
Joins then stop at the Store version's sign-in page. The website version (or a bootstrapper such as Bloxstrap)
registers itself under roblox-player, so links go straight to that program when it was the last one open.
"""

import glob
import os
import re
import subprocess

STORE_MARKERS = ("\\windowsapps\\", "\\xboxgames\\")
# the older Store app, and the Windows program that owns its window
STORE_PROGRAMS = ("\\windows10universal.exe", "\\applicationframehost.exe")

# Remembered in a file: the process that closes Roblox after a disconnect isn't the one that opens the next link.
LAST_PLAYER_FILE = "last_roblox_player.txt"


def is_store_path(path):
    path = (path or "").replace("/", "\\").lower()
    return any(marker in path for marker in STORE_MARKERS) or path.endswith(STORE_PROGRAMS)


def note_open_player(paths):
    """Call with the paths of the running Roblox players, so later links open the same version."""
    paths = [path for path in paths if path]
    if not paths:
        return
    from modules.misc import settingsManager
    try:
        settingsManager.saveUserText(LAST_PLAYER_FILE, "store" if all(is_store_path(path) for path in paths) else "website")
    except OSError as exc:
        print(f"Could not remember which Roblox was open: {exc}")


def last_player():
    """'store', 'website', or None when no Roblox has been seen running yet."""
    from modules.misc import settingsManager
    try:
        with open(settingsManager.getUserDataPath(LAST_PLAYER_FILE), encoding="utf-8") as f:
            return f.read().strip() or None
    except (OSError, ValueError):
        return None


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


def open_link(link):
    # until a version has been seen, Windows picks: guessing the website one would be wrong for Store players
    program = website_player() if last_player() == "website" else None
    if program:
        try:
            subprocess.Popen([program, link], cwd=os.path.dirname(program), close_fds=True)
            return
        except OSError as exc:
            print(f"Could not start {program}: {exc}. Using the default Roblox app")
    os.startfile(link)
