'''
What the player plans for the three planter slots: when a slot may be used, when its planter is
harvested, and the nectar that is expected to follow. With nothing set, none of it changes anything.

Slots count from 0 here and from 1 in setting names.
'''
import datetime
import math
import re
import time

import modules.misc.settingsManager as settingsManager
from modules.macro.game_data import nectarFields, nectarNames, planterNectarPercent
from modules.misc.planter_clock import heldSeconds

# Rules: "always", "nectar" (only to protect a nectar) or "leftover" (only with spare time)
# Schedules: "default" (the harvest settings above it), "timer" (every X hours) or "clock" (times of day)
SCHEDULE_FILE = "planter_schedule.json"
NECTAR_FILE = "nectar_reading.json"
# A scheduled harvest sooner than this moves to the next one, so a planter isn't pulled straight back out
MIN_GROW_SECONDS = 30 * 60
# A full nectar (100%) lasts 24 hours
NECTAR_SECONDS_PER_PERCENT = 24 * 60 * 60 / 100

FIELD_NECTAR = {field: nectar for nectar, fields in nectarFields.items() for field in fields}


def _number(value, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def rule(setdat, slot):
    return setdat.get(f"planter_slot{slot+1}_rule", "always")


def nectarThreshold(setdat):
    return _number(setdat.get("planter_rule_nectar"), 70)


def clockTimes(text):
    '''(hour, minute) pairs from "8:00, 20:30", leaving out anything that isn't a time'''
    times = set()
    for match in re.finditer(r"(?<![\d:])(?<!(?<!\d)-)(\d{1,2}):(\d{2})(?![\d:])", str(text or "")):
        hour, minute = int(match.group(1)), int(match.group(2))
        if hour < 24 and minute < 60:
            times.add((hour, minute))
    return sorted(times)


def nextClockTime(times, after):
    '''The first of these local times of day at or after a wall time'''
    day = datetime.datetime.fromtimestamp(after).date()
    # not the first match in order: a time the spring clock change skips comes out an hour later
    candidates = []
    for offset in range(3):
        date = day + datetime.timedelta(days=offset)
        for hour, minute in times:
            candidates.append(time.mktime((date.year, date.month, date.day, hour, minute, 0, 0, 0, -1)))
    return min((when for when in candidates if when >= after), default=None)


def _loadSchedule():
    try:
        data = settingsManager.loadUserJson(SCHEDULE_FILE)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def scheduledHarvest(setdat, slot):
    '''
    Planter clock time to harvest what is being placed in this slot now, or None to leave it to the
    harvest settings. Call once per placement: it remembers the slot's rhythm.
    '''
    kind = setdat.get(f"planter_slot{slot+1}_schedule", "default")
    held = heldSeconds()
    now = time.time()
    schedule = _loadSchedule()
    setKey = _setKey(setdat, slot)
    forgotten = schedule.pop(setKey, None)
    if kind == "clock":
        times = clockTimes(setdat.get(f"planter_slot{slot+1}_times", ""))
        when = nextClockTime(times, now + MIN_GROW_SECONDS) if times else None
        if when is not None:
            # the time of day this planter is for, so holding can't move it (see keepSetTimes)
            schedule[setKey] = when
            settingsManager.saveUserJson(SCHEDULE_FILE, schedule)
            return when - held
    if forgotten is not None:
        settingsManager.saveUserJson(SCHEDULE_FILE, schedule)
    if kind != "timer":
        return None
    interval = _number(setdat.get(f"planter_slot{slot+1}_hours"), 0) * 60 * 60
    if interval <= 0:
        return None
    interval = max(interval, MIN_GROW_SECONDS)
    placed = now - held
    due = placed + interval
    if not setdat.get("planter_schedule_restart", True):
        # keep the rhythm of the last scheduled harvest, however late that harvest was
        previous = _number(schedule.get(str(slot)), 0)
        if previous > 0:
            steps = math.ceil((placed + MIN_GROW_SECONDS - previous) / interval)
            due = previous + max(0, steps) * interval
    schedule[str(slot)] = due
    settingsManager.saveUserJson(SCHEDULE_FILE, schedule)
    return due


def _setKey(setdat, slot):
    return f"set{int(_number(setdat.get('planters_mode'), 0))}_{slot}"


def _setTime(schedule, setdat, slot, held):
    '''Planter clock harvest time of a planter placed for a time of day, or None'''
    wall = _number(schedule.get(_setKey(setdat, slot)), 0)
    return wall - held if wall > 0 else None


def keepSetTimes(setdat):
    '''
    Holding timers moves the planter clock, which would drag a set time of day along with it. Put the
    saved harvest times of those planters back. It works from the time of day saved at placement, so
    running it again, or after an older copy was saved over the file, gives the same result.
    '''
    mode = int(_number(setdat.get("planters_mode"), 0))
    schedule = _loadSchedule()
    if not any(key.startswith(f"set{mode}_") for key in schedule):
        return
    held = heldSeconds()

    def moved(slot, planter, due):
        # 0 means collected or cleared
        when = _setTime(schedule, setdat, slot, held) if planter and _number(due, 0) > 0 else None
        return when if when is not None and abs(when - _number(due, 0)) >= 1 else None

    try:
        if mode == 1:
            data = settingsManager.loadUserLiteral("manualplanters.txt")
            changes = {i: moved(i, name, data["harvestTimes"][i]) for i, name in enumerate(data["planters"][:3])}
            for i, when in changes.items():
                if when is not None:
                    data["harvestTimes"][i] = when
            if any(when is not None for when in changes.values()):
                settingsManager.saveUserLiteral("manualplanters.txt", data)
        elif mode == 2:
            data = settingsManager.loadUserJson("auto_planters.json")
            changed = False
            for i, slot in enumerate(data["planters"][:3]):
                when = moved(i, slot.get("planter"), slot.get("harvest_time"))
                if when is not None:
                    slot["harvest_time"] = when
                    changed = True
            if changed:
                settingsManager.saveUserJson("auto_planters.json", data)
    except Exception as error:
        print(f"Could not keep planters on their set times: {error}")


def isScheduled(setdat, slot):
    kind = setdat.get(f"planter_slot{slot+1}_schedule", "default")
    if kind == "clock":
        return bool(clockTimes(setdat.get(f"planter_slot{slot+1}_times", "")))
    return kind == "timer" and _number(setdat.get(f"planter_slot{slot+1}_hours"), 0) > 0


def nectarAfter(percent, seconds):
    '''What is left of a nectar after some time'''
    return max(0.0, percent - max(0.0, seconds) / NECTAR_SECONDS_PER_PERCENT)


def readNectar(buffDetector):
    '''{nectar: percent} off the buff bar. getNectars looks again for icons it missed, so one miss
    isn't read as an empty nectar.'''
    return {name: float(value) for name, value in zip(buffDetector.nectars, buffDetector.getNectars())}


def saveNectarReading(values):
    settingsManager.saveUserJson(NECTAR_FILE, {"time": time.time(), "values": values})


def loadNectarReading():
    '''{"time": when the macro read it, "values": {nectar: percent}}, or None'''
    try:
        data = settingsManager.loadUserJson(NECTAR_FILE)
        return {"time": float(data["time"]),
                "values": {name: float(data["values"][name]) for name in nectarNames}}
    except Exception:
        return None


def forecast(reading, planters, now):
    '''
    Nectar percentages now and after each coming harvest. planters holds (name, field, seconds
    until harvest, expected nectar percent). Returns (now, [{planter, field, seconds, nectar}]).
    '''
    current = {name: nectarAfter(reading["values"][name], now - reading["time"]) for name in nectarNames}
    levels, elapsed, steps = dict(current), 0.0, []
    for planter, field, seconds, percent in sorted(planters, key=lambda row: row[2]):
        seconds = max(0.0, seconds)
        levels = {name: nectarAfter(level, seconds - elapsed) for name, level in levels.items()}
        elapsed = seconds
        nectar = FIELD_NECTAR.get(field)
        if nectar:
            levels[nectar] = min(100.0, levels[nectar] + percent)
        steps.append({"planter": planter, "field": field, "seconds": seconds, "nectar": dict(levels)})
    return current, steps


def placedPlanters(setdat):
    '''(name, field, planter clock harvest time, expected nectar percent) for each planted slot'''
    mode = int(setdat.get("planters_mode", 0) or 0)
    rows = []
    schedule, held = _loadSchedule(), heldSeconds()

    def dueAt(slot, saved):
        # right for a set time even before the saved value is put back after a stop
        when = _setTime(schedule, setdat, slot, held) if _number(saved, 0) > 0 else None
        return _number(saved, 0) if when is None else when
    if mode == 1:
        data = settingsManager.loadUserLiteral("manualplanters.txt")
        if not isinstance(data, dict):
            return rows
        gains = data.get("nectarEst", [])
        for i, name in enumerate(data.get("planters", [])[:3]):
            if not name:
                continue
            field, due = data["fields"][i], dueAt(i, data["harvestTimes"][i])
            gain = _number(gains[i] if i < len(gains) else 0, 0)
            if gain <= 0:
                # placed before estimates were saved: assume the usual grow time
                seconds = _number(setdat.get("manual_planters_collect_every"), 1) * 60 * 60
                if setdat.get("manual_planters_collect_full"):
                    seconds = float("inf")
                gain = planterNectarPercent(name, field, seconds)
            rows.append((name, field, due, gain))
    elif mode == 2:
        for i, slot in enumerate(settingsManager.loadUserJson("auto_planters.json").get("planters", [])[:3]):
            if slot.get("planter"):
                rows.append((slot["planter"], slot.get("field", ""), dueAt(i, slot.get("harvest_time")),
                             _number(slot.get("nectar_est_percent"), 0)))
    return rows
