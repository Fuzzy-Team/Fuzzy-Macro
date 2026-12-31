"""What the core offers the official feature modules, and the places it asks them for something.
With no tests on, every question here is answered with nothing and the macro runs as it always does.

A feature keeps its settings in its own file inside the profile, so turning it off, or running a version without it,
leaves both its settings and the regular ones as they were."""
import json
import os
import re
from collections import namedtuple

from modules.logging import terminal
from modules.misc import settingsManager, testing_library

FOLDER = "features"
MAX_SETTINGS_LENGTH = 200000
_ID = re.compile(r"[a-z][a-z0-9_]{0,63}")

# A gather pattern a feature runs in place of the field's own one, for one gather.
# name: ends up in messages and in the pattern's state, as _{name}_state. path: the pattern file.
# settings: laid over the field's settings. variables: extra names the pattern file can read.
GatherPattern = namedtuple("GatherPattern", "name path settings variables")

_busyCheck = None


def _settingsPath(featureId, profilePath):
    if not isinstance(featureId, str) or not _ID.fullmatch(featureId):
        raise ValueError("Invalid feature")
    return os.path.join(profilePath, FOLDER, featureId + ".json")


def _read(path):
    """The saved settings, {} without a file. Raises ValueError when the file can't be understood."""
    try:
        with open(path, encoding="utf-8") as settingsFile:
            saved = json.load(settingsFile)
    except FileNotFoundError:
        return {}
    if not isinstance(saved, dict):
        raise ValueError("The saved feature settings are damaged")
    return saved


def currentProfile():
    """The selected profile, read again because another process may have switched it."""
    settingsManager.loadCurrentProfile()
    return settingsManager.getCurrentProfile()


def loadSettings(featureId):
    """A feature's settings in the current profile, as they were saved. The feature checks and defaults them."""
    path = _settingsPath(featureId, settingsManager.getProfilePath(currentProfile()))
    try:
        return _read(path)
    except (OSError, ValueError) as error:
        terminal.warn(f"Could not read the settings of {featureId}: {error}")
        return {}


def saveSettings(featureId, changes, profile=None):
    """Change some of a feature's settings and keep the rest. profile: the one the page was showing, so an edit that
    arrives after a profile switch is refused. Damaged settings are never overwritten."""
    current = currentProfile()
    if profile is not None and profile != current:
        raise ValueError("The profile changed. Reopen the settings and try again.")
    path = _settingsPath(featureId, settingsManager.getProfilePath(current))
    saved = {**_read(path), **changes}
    settingsManager._writeJsonFile(path, saved)
    return saved


def exportSettings(profilePath):
    """Every feature's settings in a profile by feature ID, also of features that are off."""
    folder = os.path.join(profilePath, FOLDER)
    exported = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        featureId, extension = os.path.splitext(name)
        if extension == ".json" and _ID.fullmatch(featureId):
            exported[featureId] = _read(os.path.join(folder, name))
    return exported


def importSettings(profilePath, features):
    """Write the features part of an imported profile. Returns the names of the ones left out."""
    skipped = []
    for featureId, saved in features.items() if isinstance(features, dict) else []:
        if (not isinstance(featureId, str) or not _ID.fullmatch(featureId) or not isinstance(saved, dict)
                or len(json.dumps(saved)) > MAX_SETTINGS_LENGTH):
            skipped.append(repr(featureId)[:40])
            continue
        settingsManager._writeJsonFile(_settingsPath(featureId, profilePath), saved)
    return skipped


def gatherPattern(field, fieldSetting):
    """The GatherPattern a feature wants for a gather in this field, or None for the field's own pattern.
    A feature that fails here is left out of the gather, not the other way around."""
    try:
        modules = testing_library.active()
    except Exception as error:
        terminal.warn(f"Could not load the tests, so this gather uses the field's own pattern: {error}")
        return None
    for featureId, module in modules.items():
        choose = getattr(module, "gatherPattern", None)
        if choose is None:
            continue
        try:
            chosen = choose(field, fieldSetting)
        except Exception:
            terminal.exception(f"{featureId} could not prepare this gather, so it uses the field's own pattern")
            continue
        if chosen is not None:
            return chosen
    return None


def setBusyCheck(check):
    """The GUI gives a function that says whether the macro or a tool is running."""
    global _busyCheck
    _busyCheck = check


def isBusy():
    """Whether the macro or a tool is using Roblox. Counts as busy until the GUI has said how to tell."""
    return True if _busyCheck is None else bool(_busyCheck())
