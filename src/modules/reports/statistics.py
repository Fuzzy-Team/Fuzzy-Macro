"""Daily totals behind the Statistics page, kept in statistics.json beside the report stats.

The macro records a stat where the hourly report counts it. Durations are held in memory and
written at most every few seconds; counts are rare and written straight away. Every write merges
into the file under a lock, so several processes can record at once.
"""

import json
import os
import tempfile
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta

from modules.controls.sleep import is_stopped, pauses_since
from modules.logging import terminal
from modules.misc import settingsManager
from modules.misc.macro_profile import fileLock, readFile, replaceFile

FILENAME = "statistics.json"
VERSION = 1
# days kept one by one; older ones are added into a single total so the file stays small
MAX_DAYS = 400
FLUSH_SECONDS = 10
# one duration with more unpaused time than this comes from a clock change, not from the macro
MAX_EVENT_SECONDS = 6 * 3600

DURATIONS = ("gathering_time", "converting_time", "bug_run_time", "misc_time")
COUNTS = ("bosses", "vicious_bees", "bug_fights_won", "quests_completed", "planter_harvests", "disconnects")
STATS = DURATIONS + COUNTS

_lock = threading.RLock()
_pending = {}  # (day, stat) -> amount not yet in the file
_counted = deque(maxlen=64)  # monotonic spans already recorded as a duration
_lastFlush = 0.0


def _path():
    return settingsManager.getUserDataPath(FILENAME)


def _pendingTotal(stat):
    return sum(amount for (_, name), amount in _pending.items() if name == stat)


def record(stat, amount):
    """Add to today's total. A duration is the seconds that have just ended. Never raises.
    Returns the seconds counted for a duration, or None when nothing was measured."""
    if stat not in STATS:
        return
    counted = None
    try:
        with _lock:
            amount = float(amount)
            if not 0 < amount < float("inf") or (stat in COUNTS and amount > 10000):
                return
            if stat in DURATIONS:
                before = _pendingTotal(stat)
                _addDuration(stat, amount)
                counted = round(_pendingTotal(stat) - before, 2)
            else:
                _add(date.today().isoformat(), stat, amount)
            # Stop ends the macro process within a second, so nothing can wait then
            if stat in COUNTS or is_stopped() or time.monotonic() - _lastFlush >= FLUSH_SECONDS:
                flush()
    except Exception as error:
        terminal.warn(f"Could not record statistics: {error}")
    return counted


def _add(day, stat, amount):
    _pending[(day, stat)] = _pending.get((day, stat), 0) + amount


def _addDuration(stat, seconds):
    """Leave out time spent paused or already counted (a convert inside a longer task), and
    split what is left at midnight."""
    end = time.monotonic()
    start = end - seconds
    pauses = pauses_since(start)
    paused = sum(max(0, min(end, b) - max(start, a)) for a, b in pauses)
    if seconds - paused > MAX_EVENT_SECONDS:
        return
    spans = [(start, end)]
    for cutStart, cutEnd in list(_counted) + pauses:
        spans = [piece for a, b in spans
                 for piece in ((a, min(b, cutStart)), (max(a, cutEnd), b))
                 if piece[1] > piece[0]]
    _counted.append((start, end))
    offset = time.time() - end  # monotonic to wall clock
    for a, b in spans:
        a, b = a + offset, b + offset
        while a < b:
            day = datetime.fromtimestamp(a).date()
            midnight = datetime.combine(day + timedelta(days=1), datetime.min.time()).timestamp()
            upTo = min(b, midnight) if midnight > a else b
            _add(day.isoformat(), stat, upTo - a)
            a = upTo


def _numbers(totals):
    if not isinstance(totals, dict):
        return {}
    return {key: value for key, value in totals.items()
            if key in STATS and isinstance(value, (int, float)) and 0 <= value < float("inf")}


def _empty():
    return {"version": VERSION, "days": {}, "older": {}, "session": {"started": 0, "totals": {}}}


def _isDay(text):
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return True
    except (TypeError, ValueError):
        return False


def _parse(raw):
    """The saved data, or ValueError when the file is not statistics."""
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("days"), dict):
        raise ValueError("not a statistics file")
    version = data.get("version")
    if isinstance(version, int) and version > VERSION:
        raise NewerVersion(version)
    if version != VERSION:
        raise ValueError(f"unknown version {version!r}")
    session = data.get("session") if isinstance(data.get("session"), dict) else {}
    started = session.get("started")
    return {
        "version": VERSION,
        "days": {day: _numbers(totals) for day, totals in data["days"].items() if _isDay(day)},
        "older": _numbers(data.get("older")),
        "session": {"started": started if isinstance(started, (int, float)) else 0,
                    "totals": _numbers(session.get("totals"))},
    }


class NewerVersion(Exception):
    """A later macro version wrote the file, so it is left alone."""


def _read(path, quarantine):
    try:
        return _parse(readFile(path))
    except FileNotFoundError:
        return _empty()
    except ValueError as error:
        terminal.warn(f"Statistics file is damaged: {error}")
        if quarantine:
            replaceFile(path, path + ".corrupt")
        return _empty()


def _write(path, data):
    handle, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="statistics-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        replaceFile(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _merge(totals, stat, amount):
    totals[stat] = round(totals.get(stat, 0) + amount, 2)


def _prune(data):
    days = data["days"]
    for day in sorted(days)[:max(0, len(days) - MAX_DAYS)]:
        for stat, amount in days.pop(day).items():
            _merge(data["older"], stat, amount)


def _update(change):
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with fileLock(path + ".lock", timeout=2):
        data = _read(path, quarantine=True)
        change(data)
        _prune(data)
        _write(path, data)


def _addPending(data):
    for (day, stat), amount in _pending.items():
        _merge(data["days"].setdefault(day, {}), stat, amount)
        _merge(data["session"]["totals"], stat, amount)


def flush():
    """Write what is waiting. It stays in memory when the file can't be written. Never raises."""
    global _lastFlush
    with _lock:
        if not _pending:
            return
        _lastFlush = time.monotonic()
        try:
            _update(_addPending)
        except Exception as error:
            terminal.warn(f"Could not save statistics: {error}")
            return
        _pending.clear()


def flushDue():
    """flush(), but not more often than FLUSH_SECONDS; a long task records nothing until it ends."""
    if time.monotonic() - _lastFlush >= FLUSH_SECONDS:
        flush()


def startSession():
    """Begin the totals shown as This session; called when the macro is started."""
    def change(data):
        data["session"] = {"started": time.time(), "totals": {}}
    with _lock:
        flush()
        try:
            _update(change)
        except Exception as error:
            terminal.warn(f"Could not start a statistics session: {error}")


def load():
    """The saved totals for the page, without changing the file."""
    try:
        return _read(_path(), quarantine=False)
    except NewerVersion:
        return {**_empty(), "newer": True}
    except OSError as error:
        terminal.warn(f"Could not read statistics: {error}")
        return {**_empty(), "unreadable": True}


def payload():
    """What the Statistics page draws from."""
    data = load()
    data["today"] = date.today().isoformat()
    return data
