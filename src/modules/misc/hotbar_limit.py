"""Each hotbar slot's optional Daily Limit (hotbar{slot}_daily_limit, 0 for none).

Uses are counted per slot while the slot has a limit, saved so a restart keeps them, and start again at local midnight.
The macro, the Discord command and the Hotbar Buff tool all count here, each in its own process, so a file lock guards
the count. A use that can't be counted is not allowed.
"""

import ast
import os
from contextlib import contextmanager
from datetime import date

from modules.logging import terminal
from modules.misc import settingsManager
from modules.misc.macro_profile import fileLock, readFile

FILE = "hotbar_uses.txt"
_warned = None


def daily_limit(settings, slot):
    try:
        return max(0, int(float(settings.get(f"hotbar{int(slot)}_daily_limit", 0))))
    except (TypeError, ValueError, OverflowError):
        return 0


def _uses(today):
    """{slot: uses} for today. Raises OSError when the file is there but can't be read."""
    try:
        data = ast.literal_eval(readFile(settingsManager.getUserDataPath(FILE), "r"))
        if data["day"] != today:
            return {}
        return {slot: used for slot, used in data["uses"].items() if isinstance(used, int)}
    except (FileNotFoundError, ValueError, SyntaxError, TypeError, KeyError, AttributeError):
        return {}


def _save(today, uses):
    settingsManager.saveUserLiteral(FILE, {"day": today, "uses": uses})


@contextmanager
def _locked():
    path = settingsManager.getUserDataPath(FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with fileLock(path + ".lock", timeout=5):
        yield


def _warn(error):
    """Say once why limited slots are being held back."""
    global _warned
    if str(error) != _warned:
        _warned = str(error)
        terminal.warn(f"Could not count hotbar uses, so slots with a Daily Limit are not pressed: {error}")


def available(settings, slot):
    """Whether the slot may be used again today. Always true for slot 0, the inventory."""
    limit = daily_limit(settings, slot)
    if not limit:
        return True
    try:
        return _uses(date.today().isoformat()).get(int(slot), 0) < limit
    except OSError as error:
        _warn(error)
        return False


def take(settings, slot):
    """Count one use just before making it. False, counting nothing, when it can't be used."""
    limit = daily_limit(settings, slot)
    if not limit:
        return True
    slot = int(slot)
    try:
        with _locked():
            today = date.today().isoformat()
            uses = _uses(today)
            used = uses.get(slot, 0)
            if used >= limit:
                return False
            uses[slot] = used + 1
            _save(today, uses)
    except OSError as error:
        _warn(error)
        return False
    if used + 1 == limit:
        terminal.info(f"Hotbar slot {slot} reached its daily limit of {limit}")
    return True


def press(settings, slot, send):
    """Send a slot's key with send(), counting it only if it goes down (send() returning False says it did not).

    False when a limited slot is used up or its key did not go down, so nothing must be recorded for it.
    A slot without a limit always gives True.
    """
    if not daily_limit(settings, slot):
        send()
        return True
    if not take(settings, slot):
        return False
    if send() is False:
        give_back(settings, slot)
        return False
    return True


def give_back(settings, slot):
    """Undo take() for a use that was not made."""
    if not daily_limit(settings, slot):
        return
    slot = int(slot)
    try:
        with _locked():
            today = date.today().isoformat()
            uses = _uses(today)
            if uses.get(slot, 0) > 0:
                uses[slot] -= 1
                _save(today, uses)
    except OSError as error:
        _warn(error)
