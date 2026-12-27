'''
What the player plans for the three planter slots: when a slot may be used, when its planter is
harvested, and the nectar that is expected to follow. With nothing set, none of it changes anything.

Slots count from 0 here and from 1 in setting names.
'''
import datetime
import math
import re
import time

from modules.logging import terminal
import modules.misc.settingsManager as settingsManager
from modules.macro.game_data import autoPlanterRankings, nectarFields, nectarNames, planterNectarPercent
from modules.misc.planter_clock import heldSeconds

# Rules: "always", "nectar" (only to protect a nectar) or "leftover" (only with spare time)
# Schedules: "default" (the harvest settings above it), "timer" (every X hours) or "clock" (times of day)
SCHEDULE_FILE = "planter_schedule.json"
NECTAR_FILE = "nectar_reading.json"
# A scheduled harvest sooner than this moves to the next one, so a planter isn't pulled straight back out
MIN_GROW_SECONDS = 30 * 60
# how far under the minimum a kept rhythm may go, for the time harvesting and replanting take
REPLANT_GRACE_SECONDS = 5 * 60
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
    return min(100.0, max(0.0, _number(setdat.get("planter_rule_nectar"), 70)))


def readTimes(text):
    '''
    (times, unread) from "8:00, 8:30pm, 9 PM": the (hour, minute) pairs, and the parts that aren't a
    time. Each part has to be a whole time, so none is read with its AM or PM dropped.
    '''
    tidy = re.sub(r"(?<![a-z])([ap])(?:\.\s*|\s+)m(?![a-z])\.?", r"\1m", str(text or "").lower())
    tidy = re.sub(r"(\d)\s+([ap]m)(?![a-z])", r"\1\2", tidy)
    tidy = re.sub(r"([ap]m)(?=\d)", r"\1 ", tidy)  # "8pm10pm"
    tidy = re.sub(r"(?<=[\dm])\s*-\s*", " ", tidy)  # "8pm - 10pm", but not "-1:00"
    times, unread = set(), []
    for part in re.split(r"[\s,;/&]+", tidy):
        part = part.rstrip(".")
        if part in ("", "-", "and", "at", "to"):
            continue
        match = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?([ap]m)?", part)
        if match:
            hour, minute, half = int(match.group(1)), match.group(2), match.group(3)
            if half:
                hour = hour % 12 + (12 if half == "pm" else 0) if 1 <= hour <= 12 else 24
            minutes = int(minute or 0)
            # a number on its own isn't a time
            if (minute or half) and hour < 24 and minutes < 60:
                times.add((hour, minutes))
                continue
        unread.append(part)
    return sorted(times), unread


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


def _loadSchedule(forWrite=False):
    try:
        data = settingsManager.loadUserJson(SCHEDULE_FILE)
    except OSError:
        # not read is not empty: a writer has to know, or it saves over the other slots
        if forWrite:
            raise
        return {}
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def scheduledHarvest(setdat, slot, placedAt=None):
    '''
    Planter clock time to harvest what is being placed in this slot now, or None to leave it to the
    harvest settings. Call once per placement: it remembers the slot's rhythm. placedAt is the wall time
    of the placement, if it wasn't just now.
    '''
    kind = setdat.get(f"planter_slot{slot+1}_schedule", "default")
    held = heldSeconds()
    now = time.time() if placedAt is None else placedAt

    try:
        schedule, readable = _loadSchedule(forWrite=True), True
    except OSError:
        schedule, readable = {}, False

    def save():
        if readable:
            settingsManager.saveUserJson(SCHEDULE_FILE, schedule)

    setKey = _setKey(setdat, slot)
    forgotten = schedule.pop(setKey, None)
    if kind == "clock":
        times = readTimes(setdat.get(f"planter_slot{slot+1}_times", ""))[0]
        when = nextClockTime(times, now + MIN_GROW_SECONDS) if times else None
        if when is not None:
            # the time of day this planter is for, so holding can't move it (see keepSetTimes)
            schedule[setKey] = when
            save()
            return when - held
    if forgotten is not None:
        save()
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
            # a little grace, or replanting just after a half hour tick would skip the next one
            steps = math.ceil((placed + MIN_GROW_SECONDS - REPLANT_GRACE_SECONDS - previous) / interval)
            # negative after an early harvest and a shorter interval: take the earlier tick
            due = previous + steps * interval
    schedule[str(slot)] = due
    save()
    return due


def _setKey(setdat, slot):
    return f"set{int(_number(setdat.get('planters_mode'), 0))}_{slot}"


def dueTimes(setdat, planters):
    '''
    The planter clock harvest time of each slot, from its (name, saved harvest time, bonus). A planter
    placed for a time of day keeps it while time is held, so this can differ from the saved time until
    keepSetTimes puts that back. Bonus Loot planters have no set time: they always grow fully.
    '''
    mode = int(_number(setdat.get("planters_mode"), 0))
    schedule, held, rows = _loadSchedule(), None, []
    for slot, (name, saved, bonus) in enumerate(planters):
        saved = _number(saved, 0)
        wall = _number(schedule.get(f"set{mode}_{slot}"), 0)
        # 0 means collected or cleared
        if name and saved > 0 and wall > 0 and not bonus:
            held = heldSeconds() if held is None else held
            saved = wall - held
        rows.append(saved)
    return rows


def _savedPlanters(mode):
    '''(file contents, (name, saved harvest time, bonus) for each slot)'''
    if mode == 1:
        data = settingsManager.loadUserLiteral("manualplanters.txt")
        if not isinstance(data, dict):
            return {}, []
        return data, [(name, data["harvestTimes"][i], False) for i, name in enumerate(data.get("planters", [])[:3])]
    data = settingsManager.loadUserJson("auto_planters.json")
    return data, [(slot.get("planter"), slot.get("harvest_time"), slot.get("bonus"))
                  for slot in data.get("planters", [])[:3]]


def savedDueTimes(setdat):
    '''dueTimes for the planters on file'''
    mode = int(_number(setdat.get("planters_mode"), 0))
    return dueTimes(setdat, _savedPlanters(mode)[1]) if mode in (1, 2) else []


def keepSetTimes(setdat):
    '''
    Holding timers moves the planter clock, which would drag a set time of day along with it. Put the
    saved harvest times of those planters back. It works from the time of day saved at placement, so
    running it again, or after an older copy was saved over the file, gives the same result.
    '''
    mode = int(_number(setdat.get("planters_mode"), 0))
    if mode not in (1, 2) or not any(key.startswith(f"set{mode}_") for key in _loadSchedule()):
        return
    try:
        data, planters = _savedPlanters(mode)
        changed = False
        for i, (due, (_, saved, _)) in enumerate(zip(dueTimes(setdat, planters), planters)):
            if abs(due - _number(saved, 0)) < 1:
                continue
            if mode == 1:
                data["harvestTimes"][i] = due
            else:
                data["planters"][i]["harvest_time"] = due
            changed = True
        if changed and mode == 1:
            settingsManager.saveUserLiteral("manualplanters.txt", data)
        elif changed:
            settingsManager.saveUserJson("auto_planters.json", data)
    except Exception as error:
        terminal.warn(f"Could not keep planters on their set times: {error}")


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


def estimateNectarGain(planter, growSeconds):
    return min(100.0, round(max(0, growSeconds) * planter["nectar_bonus"] * planter["grow_bonus"] / 864, 1))


def _autoForecastGain(slot, due, gain):
    if not slot.get("scheduled") or slot.get("bonus"):
        return gain
    placed = _number(slot.get("placed_time"), 0)
    duration = _number(slot.get("grow_duration"), 0)
    natural = _number(slot.get("natural_grow_duration"), 0)
    if placed <= 0 or duration <= 0 or natural <= 0 or due >= placed + duration:
        return gain
    # If the deadline passed without a harvest, the planter can outgrow its
    # original scheduled duration. Only the natural grow time caps this gain.
    seconds = max(due, time.time() - heldSeconds()) - placed
    field = str(slot.get("field") or "").replace("_", " ")
    ranking = next((row for row in autoPlanterRankings.get(field, ()) if row["name"] == slot["planter"]), None)
    return estimateNectarGain(ranking, min(seconds, natural)) if ranking else gain


def placedPlanters(setdat, *, projectGrowth=False):
    '''(name, field, planter clock harvest time, expected nectar percent) for each planted slot'''
    mode = int(setdat.get("planters_mode", 0) or 0)
    rows = []
    if mode == 1:
        data = settingsManager.loadUserLiteral("manualplanters.txt")
        if not isinstance(data, dict):
            return rows
        gains, due = data.get("nectarEst", []), savedDueTimes(setdat)
        for i, name in enumerate(data.get("planters", [])[:3]):
            if not name:
                continue
            field = data["fields"][i]
            gain = _number(gains[i] if i < len(gains) else 0, 0)
            if gain <= 0:
                # placed before estimates were saved: assume the usual grow time
                seconds = _number(setdat.get("manual_planters_collect_every"), 1) * 60 * 60
                if setdat.get("manual_planters_collect_full"):
                    seconds = float("inf")
                gain = planterNectarPercent(name, field, seconds)
            rows.append((name, field, due[i], gain))
    elif mode == 2:
        slots, due = settingsManager.loadUserJson("auto_planters.json").get("planters", [])[:3], savedDueTimes(setdat)
        for i, slot in enumerate(slots):
            if slot.get("planter"):
                gain = _number(slot.get("nectar_est_percent"), 0)
                if projectGrowth:
                    gain = _autoForecastGain(slot, due[i], gain)
                rows.append((slot["planter"], slot.get("field", ""), due[i], gain))
    return rows
