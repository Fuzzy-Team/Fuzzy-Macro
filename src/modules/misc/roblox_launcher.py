"""Windows: open roblox:// join links in the Roblox the player uses.

Windows can hand roblox:// to the Microsoft Store version even when the website version is the one signed in.
Joins then stop at the Store version's sign-in page. The website version (or a bootstrapper such as Bloxstrap)
registers itself under roblox-player, so links go straight to that program when it was the last one open.
"""

import glob
import os
import re
import subprocess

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


def open_link(link):
    # until a version has been seen, Windows picks: guessing the website one would be wrong for Store players
    program = website_player() if settingsManager.loadUserText("last_roblox_player.txt").strip() == "website" else None
    if program:
        try:
            subprocess.Popen([program, link], cwd=os.path.dirname(program), close_fds=True)
            return
        except OSError as exc:
            print(f"Could not start {program}: {exc}. Using the default Roblox app")
    os.startfile(link)
