"""Warns when Windows HDR is on, which can change the colours the macro looks for."""
import os

from modules.logging import terminal
from modules.misc import messageBox, settingsManager
from modules.screen import desktop_duplication

# One file for every profile, since HDR belongs to the PC.
OFF_FILE = "hdr_warning_off"


def warn_if_hdr_is_on():
    try:
        path = settingsManager.getUserDataPath(OFF_FILE)
        if os.path.exists(path) or not desktop_duplication.hdr_is_on():
            return
        if messageBox.msgBoxYesNo("Windows HDR is on", "Windows HDR can change the colours the macro sees, so "
                                  "detection can fail. If it does, turn HDR off in Settings > System > Display.\n\n"
                                  "Stop showing this warning?"):
            with open(path, "w"):
                pass
    except Exception as error:
        terminal.warn(f"Could not check for Windows HDR: {error}")
