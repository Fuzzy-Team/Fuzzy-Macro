"""Per-activity Hotbar timers and the rules for items used from the inventory."""
import math

# A slot with several matching timers takes the first one here.
ACTIVITIES = ("mondo", "converting", "full_bag", "returning", "travelling", "gathering")

# Opening the inventory stops the pattern, so short timers are stretched to this.
INVENTORY_MIN_SECS = 60
# A search that finds nothing scrolls the whole list, so wait this long before the next one.
INVENTORY_RETRY_SECS = 10 * 60


def inventoryItemName(item):
    """The slot's item if the inventory can be searched for it, else None. Sprinkler Builder places
    the sprinklers from the hotbar, and None and Other don't name an item."""
    item = str(item or "").strip().lower()
    return None if item in ("", "none", "other", "sprinkler builder") else item


def isSprinklerSlot(settings, slot):
    """Whether the sprinkler is in this hotbar slot. Gathering places it, so timers must never press it."""
    if str(settings.get(f"hotbar{slot}_item") or "").strip().lower() == "sprinkler builder":
        return True
    try:
        return int(settings.get("sprinkler_slot", 1)) == slot
    except (TypeError, ValueError):
        return False


def _isDoing(macro, activity):
    status = str(macro.status.value or "")
    if activity == "mondo":
        return getattr(macro, "atMondo", False)
    if activity == "converting":
        return status == "converting"
    if activity == "returning":
        return status == "travelling_hive"
    if activity == "travelling":
        return status.startswith("travelling_") and status != "travelling_hive"
    if activity == "gathering":
        return getattr(macro, "isGathering", False)
    if activity == "full_bag":
        # Only where the bag is on screen: in the field and on the way back
        if not (getattr(macro, "isGathering", False) or status == "travelling_hive"):
            return False
        try:
            return macro.getBackpack() >= 100
        except Exception:
            return False
    return False


def activitySeconds(macro, timers):
    """Seconds from the slot's timer for what the macro is doing now, or None to use its Use Every."""
    if not isinstance(timers, dict):
        return None
    for activity in ACTIVITIES:
        timer = timers.get(activity)
        if not isinstance(timer, dict):
            continue
        try:
            every = float(timer.get("every", 0))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(every) or every <= 0:
            continue
        if _isDoing(macro, activity):
            return every * 60 if str(timer.get("format", "secs")).lower() == "mins" else every
    return None
