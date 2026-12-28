"""Each hotbar slot's optional Daily Limit (hotbar{slot}_daily_limit, 0 for none).

Uses are counted per slot while the slot has a limit, saved so a restart keeps them, and start again at local midnight.
The macro, the Discord command and the Hotbar Buff tool all count here.
"""

import ast
import threading
from datetime import date

from modules.logging import terminal
from modules.misc import settingsManager

FILE = "hotbar_uses.txt"
_lock = threading.Lock()


def daily_limit(settings, slot):
    try:
        return max(0, int(float(settings.get(f"hotbar{int(slot)}_daily_limit", 0))))
    except (TypeError, ValueError, OverflowError):
        return 0


def _uses():
    """{slot: uses} for today."""
    try:
        with open(settingsManager.getUserDataPath(FILE), encoding="utf-8") as f:
            data = ast.literal_eval(f.read())
        return dict(data["uses"]) if data["day"] == date.today().isoformat() else {}
    except (OSError, ValueError, SyntaxError, TypeError, KeyError):
        return {}


def _save(uses):
    settingsManager.saveUserLiteral(FILE, {"day": date.today().isoformat(), "uses": uses})


def available(settings, slot):
    """Whether the slot may be used again today. Always true for slot 0, the inventory."""
    limit = daily_limit(settings, slot)
    return not limit or _uses().get(int(slot), 0) < limit


def take(settings, slot):
    """Count one use just before making it. False, counting nothing, when today's limit is used up."""
    limit = daily_limit(settings, slot)
    if not limit:
        return True
    slot = int(slot)
    with _lock:
        uses = _uses()
        used = uses.get(slot, 0)
        if used >= limit:
            return False
        uses[slot] = used + 1
        _save(uses)
    if used + 1 == limit:
        terminal.info(f"Hotbar slot {slot} reached its daily limit of {limit}")
    return True


def give_back(settings, slot):
    """Undo take() for a press that was not sent."""
    if not daily_limit(settings, slot):
        return
    slot = int(slot)
    with _lock:
        uses = _uses()
        if uses.get(slot, 0) > 0:
            uses[slot] -= 1
            _save(uses)
