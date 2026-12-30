"""Collect cooldown ready times, shared by the Discord cooldown commands and the stream page."""
import time
from typing import Dict, List, Optional, Tuple

from modules.misc import settingsManager


def get_cooldown_rows(settings: Optional[Dict] = None) -> List[Tuple[str, float]]:
    """(name, ready-at unix time) for each enabled item the macro tracks in timings.txt, soonest first."""
    from modules.macro.game_data import BEESMAS_COLLECTS, BEESMAS_ON, collectData, fieldBoosterData

    if settings is None:
        settings = settingsManager.loadAllSettings()
    timings = settingsManager.readSettingsFile(settingsManager.getUserDataPath("timings.txt"))

    cooldowns = {name: data[2] for name, data in {**collectData, **fieldBoosterData}.items() if data[2]}
    cooldowns["sticker_printer"] = 60 * 60  # same value as Macro._applySettingsState
    cooldowns["sticker_stack"] = int(settingsManager.loadUserText("sticker_stack.txt"))
    cooldowns["sticker_sprout"] = 3 * 60 * 60

    beesmasOff = not BEESMAS_ON and not settings.get("beesmas_override")
    rows = []
    for name, cooldown in cooldowns.items():
        setting_name = "sticker_sprout_watch" if name == "sticker_sprout" else name
        if not settings.get(setting_name) or (beesmasOff and name in BEESMAS_COLLECTS):
            continue
        ready_at = timings.get(name, 0) + cooldown
        if name in fieldBoosterData:
            ready_at = max(ready_at, timings.get("last_booster", 0) + settings.get("boost_seperate", 0) * 60)
        rows.append((name, ready_at))
    return sorted(rows, key=lambda row: row[1])


def reset_cooldown(item: str, settings: Optional[Dict] = None) -> Tuple[bool, str]:
    """Forget when an enabled item was last used, so the macro tries it on its next pass.

    The game's own cooldown can't be changed. If it is still running, the macro reads it there and waits again.
    """
    name = "_".join(item.lower().replace("_", " ").split())
    display = name.replace("_", " ").title()
    ready = dict(get_cooldown_rows(settings))
    if name not in ready:
        return False, f"❌ {display} isn't an enabled item with a cooldown. `/cooldowns` lists them."
    if ready[name] <= time.time():
        return False, f"{display} is already ready."
    settingsManager.saveSettingFile(name, 0, settingsManager.getUserDataPath("timings.txt"))
    ready_at = dict(get_cooldown_rows(settings)).get(name, 0)
    if ready_at > time.time():  # field boosters also wait for each other
        return True, f"✅ Reset {display}. The time between boosters still holds it until <t:{int(ready_at)}:t>."
    return True, f"✅ Reset {display}. The macro tries it again on its next pass. If it is still on cooldown in the game, it waits that out."
