"""What /runtask and /gather may ask the running macro for, checked before it leaves its current task."""
import re

from modules.macro.game_data import (
    BEESMAS_COLLECTS,
    BEESMAS_ON,
    bossRespawnTimes,
    collectData,
    fieldBoosterData,
    mobRespawnFactor,
    mobRespawnTimes,
    regularMobTypesInFields,
)
from modules.misc import settingsManager

MAX_GATHER_MINUTES = 180


def requestable_tasks(settings):
    """The task ids /runtask takes, whether their switch is on or not."""
    # The Honey Wreath needs a full backpack, which going back to the hive empties first.
    collects = [name for name in (*collectData, *fieldBoosterData, "sticker_stack", "sticker_printer") if name != "wreath"]
    if not (BEESMAS_ON or settings.get("beesmas_override")):
        collects = [name for name in collects if name not in BEESMAS_COLLECTS]
    return ["collect_" + name for name in collects] + ["kill_" + mob for mob in (*mobRespawnTimes, *bossRespawnTimes)] + ["ant_challenge"]


def find_task(text, settings):
    """The task id for a name such as "wealth clock" or "kill_ladybug", or None."""
    def plain(name):
        return re.sub(r"[\s:_]", "", name.lower())

    wanted = plain(text)
    return next((task for task in requestable_tasks(settings)
                 if wanted == plain(task) or wanted == plain(task.partition("_")[2]) and task != "ant_challenge"), None)


def mob_fields(mob, settings):
    """The fields the user has this bug killed in, or all of its fields."""
    fields = ["pumpkin"] if mob == "werewolf" else [field for field, mobs in regularMobTypesInFields.items() if mob in mobs]
    chosen = settings.get(f"{mob}_fields")
    return [field for field in fields if field in chosen] if isinstance(chosen, list) and chosen else fields


def mob_back_at(task, settings):
    """When the mob of a kill_ task is back in one of its fields, as unix time. 0 for the other tasks."""
    if not task.startswith("kill_"):
        return 0
    mob = task[5:]
    timings = settingsManager.readSettingsFile(settingsManager.getUserDataPath("timings.txt"))
    names = [mob] if mob in bossRespawnTimes or mob == "werewolf" else [f"{mob}_{field}" for field in mob_fields(mob, settings)]
    # the macro reads a time that is not a number as 0 too
    killedAt = min((time if isinstance(time, (int, float)) else 0 for time in map(timings.get, names)), default=0)
    return killedAt + {**mobRespawnTimes, **bossRespawnTimes}[mob] * mobRespawnFactor(settings)
