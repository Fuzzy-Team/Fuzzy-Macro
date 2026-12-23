"""Windows: open roblox:// join links in the Roblox the player uses.

Windows can hand roblox:// to the Microsoft Store version even when the website version is the one signed in.
Joins then stop at the Store version's sign-in page. The website version (or a bootstrapper such as Bloxstrap)
registers itself under roblox-player, so links go straight to that program when it is installed.
"""

import glob
import os
import re
import subprocess

STORE_MARKERS = ("\\windowsapps\\", "\\xboxgames\\")

_store_was_open = False


def is_store_path(path):
    path = (path or "").replace("/", "\\").lower()
    return any(marker in path for marker in STORE_MARKERS) or path.endswith("\\windows10universal.exe")


def note_open_player(paths):
    """Call with the paths of the running Roblox players before closing them, so the same version is reopened."""
    global _store_was_open
    paths = [path for path in paths if path]
    if paths:
        _store_was_open = all(is_store_path(path) for path in paths)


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
    program = None if _store_was_open else website_player()
    if program:
        try:
            subprocess.Popen([program, link], cwd=os.path.dirname(program), close_fds=True)
            return
        except OSError as exc:
            print(f"Could not start {program}: {exc}. Using the default Roblox app")
    os.startfile(link)
