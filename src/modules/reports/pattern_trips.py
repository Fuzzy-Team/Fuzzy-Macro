"""Compares gather patterns by the honey each one makes per minute.

One trip includes travel, gathering, conversion and configured waits, so a pattern that gathers fast but fills the bag
in a bad spot doesn't come out ahead. Trips are kept in pattern_trips.json in the user data.
"""
import json
import os
import random
import time
from statistics import median

from modules.logging import terminal
from modules.misc import settingsManager
from modules.misc.macro_profile import fileLock, readFile
from modules.misc.settings_defaults import PATTERN_SCRIPTS

FILENAME = "pattern_trips.json"
VERSION = 1
MAX_TRIPS = 2000
#a result uses this many of the latest trips, so old bees and gear stop counting
RECENT_TRIPS = 15
#trips every pattern gets before the best one is preferred
TRIAL_TRIPS = 3
#tries in one session before a pattern whose trips never count is passed over
MAX_TRIES = 6
#share of later trips that go to another pattern, so a change in boosts or gear is noticed
OTHER_SHARE = 0.2

#saved with a pattern's preset, but they belong to the gather, not to the pattern
GATHER_ONLY_SETTINGS = frozenset((
    "mins", "backpack", "infinite_gather", "return", "use_whirlwig_fallback", "low_backpack_reset", "low_backpack_reset_percentage", "goo", "goo_interval",
    "pattern_presets",
))


def _path():
    return settingsManager.getUserDataPath(FILENAME)


def _name(text):
    return str(text).replace("_", " ").strip().lower()


def _isTrip(trip):
    return (isinstance(trip, dict) and all(isinstance(trip.get(key), str) for key in ("field", "pattern"))
            and all(isinstance(trip.get(key), (int, float)) for key in ("honey", "seconds")) and trip["seconds"] > 0)


def _load():
    """Saved trips. Raises when the file can't be opened or a newer version wrote it, so it is left alone."""
    try:
        content = readFile(_path())
    except FileNotFoundError:
        return []
    try:
        data = json.loads(content.decode("utf-8"))
        version, trips = data["version"], data["trips"]
    except Exception as error:
        terminal.warn(f"Could not read {FILENAME}, starting over: {error}")
        return []
    if version != VERSION:
        raise ValueError(f"{FILENAME} has version {version}")
    return [trip for trip in trips if _isTrip(trip)]


def _change(edit):
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with fileLock(path + ".lock", timeout=2):
        trips = edit(_load())[-MAX_TRIPS:]
        settingsManager._writeAtomic(path, json.dumps({"version": VERSION, "trips": trips}, separators=(",", ":")))


def _key(pattern, settings):
    return (str(pattern).lower(), str(settings.get("size", "m")).lower(), str(settings.get("width", 1)))


def record(field, settings, honey, seconds):
    trip = dict(zip(("pattern", "size", "width"), _key(settings["shape"], settings)),
                field=_name(field), honey=int(honey), seconds=round(seconds, 1), at=int(time.time()))
    _change(lambda trips: trips + [trip])


def clear(field):
    _change(lambda trips: [trip for trip in trips if trip["field"] != _name(field)])


def results(field):
    """One row per pattern, size and width used in the field, best first."""
    groups = {}
    for trip in _load():
        if trip["field"] == _name(field):
            groups.setdefault(_key(trip["pattern"], trip), []).append(trip)
    rows = []
    for (pattern, size, width), trips in groups.items():
        recent = trips[-RECENT_TRIPS:]
        rows.append({
            "pattern": pattern, "size": size, "width": width, "trips": len(trips),
            #the middle trip, so one boosted gather doesn't decide it
            "honey_per_minute": round(median(trip["honey"] / trip["seconds"] * 60 for trip in recent)),
            "minutes": round(median(trip["seconds"] for trip in recent) / 60, 1),
        })
    return sorted(rows, key=lambda row: -row["honey_per_minute"])


def with_pattern(settings, pattern):
    """The gather's settings with another pattern, set up the way it was last used in this field."""
    if str(pattern).lower() == str(settings.get("shape", "")).lower():
        return settings
    presets = settings.get("pattern_presets") or {}
    preset = next((saved for name, saved in presets.items() if str(name).lower() == str(pattern).lower()), {})
    return {**settings, **{key: value for key, value in preset.items() if key not in GATHER_ONLY_SETTINGS}, "shape": pattern}


def choose(field, settings, others, tries, supported=lambda pattern: True, rng=random):
    """The settings for the next trip: the gather's own pattern or one of the others. tries counts this session's trips per pattern and is updated here."""
    candidates = {}
    for pattern in [settings["shape"], *others]:
        if supported(pattern) and os.path.isfile(os.path.join(settingsManager.getPatternsDir(), f"{PATTERN_SCRIPTS.get(pattern, pattern)}.py")):
            option = with_pattern(settings, pattern)
            candidates.setdefault(_key(pattern, option), option)
    if len(candidates) < 2:
        return settings
    rows = {(row["pattern"], row["size"], row["width"]): row for row in results(field)}

    def trips(key):
        return rows[key]["trips"] if key in rows else 0

    untested = [key for key in candidates if trips(key) < TRIAL_TRIPS and tries.get((field, key), 0) < MAX_TRIES]
    scored = [key for key in candidates if key in rows]
    if untested:
        #take turns, so every pattern is tried under similar conditions
        key = min(untested, key=lambda key: (trips(key), tries.get((field, key), 0)))
    elif not scored:
        return settings
    else:
        key = max(scored, key=lambda key: rows[key]["honey_per_minute"])
        rest = [other for other in scored if other != key]
        if rest and rng.random() < OTHER_SHARE:
            key = rng.choice(rest)
    tries[(field, key)] = tries.get((field, key), 0) + 1
    return candidates[key]
