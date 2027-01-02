"""Read Roblox's settings file and the Windows display scale, to warn about what is known to break the macro.

Everything here is read only. A missing file, setting or unexpected value gives no warning.
"""

import glob
import os
import re
import sys

from modules.gather_session import gather_entries
from modules.misc.settings_defaults import DEFAULT_AI_PATTERN_PRESETS
from modules.quest_planning import quest_giver_order


def _settings_folders():
    if sys.platform == "darwin":
        return [os.path.expanduser("~/Library/Roblox")]
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        local = os.environ["LOCALAPPDATA"]
        # the Microsoft Store version can keep its own copy inside its package folder
        return [os.path.join(local, "Roblox")] + glob.glob(os.path.join(glob.escape(local), "Packages", "ROBLOXCORPORATION.ROBLOX_*", "LocalState"))
    return []


def read_settings(folders=None):
    """The saved settings as {name: text}, empty when they can't be read."""
    files = [path for folder in (_settings_folders() if folders is None else folders)
             for path in glob.glob(os.path.join(glob.escape(folder), "GlobalBasicSettings_*.xml"))
             if not path.lower().endswith("_studio.xml")]
    try:
        # old versions leave their files behind, so only the last one written counts
        with open(max(files, key=os.path.getmtime), encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except (OSError, ValueError):
        return {}
    return {name: value.strip().lower() for name, value in re.findall(r'<\w+ name="(\w+)">([^<]*)</', text)}


def windows_display_scale(window=None):
    """Scale in percent of the display Roblox is on (the main one without a window), or None if unreadable.
    main.py makes the process per-monitor DPI aware; without that Windows reports 100%, which warns about nothing."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32")
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        get_dpi = ctypes.WinDLL("shcore").GetDpiForMonitor
        get_dpi.argtypes = [wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT)]
        monitor = user32.MonitorFromWindow(window, 1) #MONITOR_DEFAULTTOPRIMARY
        x, y = wintypes.UINT(), wintypes.UINT()
        if get_dpi(monitor, 0, ctypes.byref(x), ctypes.byref(y)) != 0 or not x.value: #MDT_EFFECTIVE_DPI
            return None
        return round(x.value * 100 / 96)
    except (AttributeError, OSError):
        return None


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _goes_through_gap(setdat, field_settings, mode, quests):
    """Whether something switched on takes a cannon route past Coconut, which needs Shift Lock for a narrow gap.
    Fields picked while running aren't counted."""
    # Beesmas quests can use the crab and this Memory Match for their drops, when those are switched on
    drops = mode == "quest" and setdat.get("quest_beesmas", True)
    if mode in ("normal", "resources") and setdat.get("coconut_dispenser"):
        return True
    if (mode in ("normal", "resources") or drops) and setdat.get("extreme_memory_match"):
        return True
    if quests and (setdat.get("quest_play_memory_match") or "spirit bear" in quest_giver_order(setdat)):
        return True
    if setdat.get("walk_to_fields"):
        return False
    fields = []
    if mode in ("normal", "field", "boost"):
        fields += [name for name, _ in gather_entries(setdat, field_settings)]
    if mode == "alt" and setdat.get("alt_mode_field_pending"):
        fields.append(str(setdat.get("alt_mode_field") or "").strip().lower())
    if mode != "alt":
        fields.append(setdat.get("cooldown_field"))
    if (mode == "normal" or quests) and setdat.get("planters_mode") == 1:
        fields += [setdat.get(f"cycle{cycle}_{slot}_field") for cycle in range(1, 6) for slot in range(1, 4)
                   if setdat.get(f"cycle{cycle}_{slot}_planter", "none") != "none"]
    shrine = ((mode in ("normal", "resources") and setdat.get("wind_shrine"))
              or (quests and setdat.get("quest_donate_wind_shrine")))
    crab = (mode in ("normal", "bug", "resources") or drops) and setdat.get("coconut_crab")
    return "pepper" in fields or "coconut" in fields or bool(shrine or crab)


def _camera_features(setdat, field_settings, hop_only):
    """Whether this run can hunt Vicious Bees, and whether it can use Shift Lock."""
    mode = str(setdat.get("macro_mode", "normal") or "normal").strip().lower()
    if hop_only or mode == "night": #Night Hop and Server Hop only join servers
        return False, False
    quests = mode == "quest" or (mode == "normal" and bool(quest_giver_order(setdat)))
    vic = mode not in ("quest", "alt", "boost") and bool(setdat.get("stinger_hunt"))
    if quests and setdat.get("quest_stinger_hunt", True):
        # the givers whose quests ask for Vicious Bees
        vic = vic or not {"panda bear", "science bear"}.isdisjoint(quest_giver_order(setdat))
    fields = []
    if mode in ("normal", "field", "boost"):
        fields += [field for _, field in gather_entries(setdat, field_settings)]
    if mode == "alt" and setdat.get("alt_mode_field_pending"):
        fields.append(field_settings.get(str(setdat.get("alt_mode_field") or "").strip().lower(), {}))
    if mode != "alt":
        fields.append(field_settings.get(setdat.get("cooldown_field"), {}))
    shift_lock = (vic or any(field.get("shift_lock") for field in fields)
                  or _goes_through_gap(setdat, field_settings, mode, quests))
    if quests and not shift_lock:
        # the quest log picks the field later; AI patterns gather without Shift Lock
        shift_lock = (any(field.get("shift_lock") and field.get("shape") not in DEFAULT_AI_PATTERN_PRESETS
                          for field in field_settings.values())
                      or any(key.startswith("quest_objective_") and key.endswith("_shift_lock") and value == "on"
                             for key, value in setdat.items()))
    return vic, shift_lock


def setting_problems(setdat, field_settings, hop_only=False, settings=None, scale=None):
    """One sentence for each setting that will break this run, saying how to fix it."""
    settings = read_settings() if settings is None else settings
    vic, shift_lock = _camera_features(setdat, field_settings, hop_only)
    problems = []

    if scale is not None and scale != 100:
        problems.append(f"Windows display scale is {scale}%, so the macro can't recognise what is on screen. Set it to 100% in Windows Settings > System > Display > Scale, then restart Roblox.")
    if settings.get("PerformanceStatsVisible") == "true":
        shortcut = " or press Ctrl+Alt+F7" if sys.platform == "win32" else ""
        problems.append(f"Performance Stats is on and covers the Claim Hive prompt. Turn it off in Roblox's settings menu{shortcut}.")
    if settings.get("OnScreenProfilerEnabled") == "true":
        problems.append("Micro Profiler is on and covers part of the game. Turn it off in Roblox's settings menu.")
    # ComputerCameraMovementMode: 0 Default (Classic), 1 Classic, 2 Follow, 3 Orbital, 4 CameraToggle
    if settings.get("ComputerCameraMovementMode") in ("2", "3", "4"):
        problems.append("Camera Mode is not Classic, so the camera turns by itself or handles the mouse differently. Set Camera Mode to Classic in Roblox's settings menu.")
    # ComputerMovementMode: 0 Default, 1 KeyboardMouse, 2 ClickToMove
    if settings.get("ComputerMovementMode") == "2":
        problems.append("Movement Mode is Click to Move, so the macro's clicks move your character. Set it to Default (Keyboard) in Roblox's settings menu.")
    if settings.get("CameraYInverted") == "true":
        problems.append("Camera Inverted is on, so the camera tilts the wrong way. Turn it off in Roblox's settings menu.")
    # ControlMode: 0 Classic (Shift Lock Switch off), 1 MouseLockSwitch
    if shift_lock and settings.get("ControlMode") == "0":
        problems.append("Shift Lock Switch is off, but this profile uses Shift Lock. Turn it on in Roblox's settings menu.")
    if vic:
        sensitivity = _number(settings.get("MouseSensitivity"))
        wanted = _number(setdat.get("vicious_camera_sensitivity", 1))
        if wanted is not None and wanted <= 0:
            problems.append(f"vicious_camera_sensitivity in this profile is {wanted:g}, so Stinger Hunt can't turn the camera. Set it to your Roblox Camera Sensitivity, normally 1.")
        elif sensitivity is not None and wanted is not None and abs(sensitivity - wanted) > 0.005:
            problems.append(f"Camera Sensitivity is {sensitivity:g}, so Stinger Hunt turns the camera too far or not far enough. Set it to {wanted:g} in Roblox's settings menu.")
    return problems
