"""Times screen captures while a diagnostics session asks for it (modules/misc/diagnostics.py).

Captures happen in several processes, so the session is announced in a control file. Each process
notices it on its next capture and writes its own totals to a part file that the session merges.
With no session running a capture costs one extra function call and a clock read, plus one file
check a second.
"""
import functools
import json
import math
import os
import threading
import time

from modules.misc.settingsManager import getUserDataPath

CHECK_SECONDS = 1.0
FLUSH_SECONDS = 0.5
# Durations are counted in steps 5% apart, so a session of any length stays the same size.
BUCKET_GROWTH = math.log(1.05)

_lock = threading.Lock()
_writeLock = threading.Lock()
_session = None
_nextCheck = 0.0
_flushAtExit = False


def folder():
    return getUserDataPath("diagnostics")


def controlPath():
    return os.path.join(folder(), "session.json")


def partsFolder():
    return os.path.join(folder(), "parts")


def retryWhileOpen(action, *args):
    """Windows can refuse to open, replace or delete a shared file for the moment someone else is using it."""
    for _ in range(20):
        try:
            return action(*args)
        except PermissionError:
            time.sleep(0.01)
    return action(*args)


def writeJson(path, data):
    """Replace path in one step, so another process never reads half a file."""
    temporary = f"{path}.{os.getpid()}.tmp"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(data, f)
    retryWhileOpen(os.replace, temporary, path)


def readJson(path):
    def load():
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    try:
        data = retryWhileOpen(load)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def timed(backend, capture):
    """capture, timed under backend while a session records captures. A None result isn't a capture."""
    @functools.wraps(capture)
    def timedCapture(*args, **kwargs):
        if _session is None and time.monotonic() < _nextCheck:
            return capture(*args, **kwargs)
        session = _activeSession()
        if session is None:
            return capture(*args, **kwargs)
        start = time.perf_counter()
        try:
            result = capture(*args, **kwargs)
        except Exception as error:
            _record(session, backend, error=type(error).__name__)
            raise
        if result is not None:
            _record(session, backend, milliseconds=(time.perf_counter() - start) * 1000)
        return result

    timedCapture.timesCaptures = True
    return timedCapture


def failed(backend, error):
    """Count a failure that a capture handles itself instead of raising."""
    session = _activeSession()
    if session is not None:
        _record(session, backend, error=type(error).__name__)


def addStats(total, stats):
    """Add one backend's stats into total."""
    total["count"] = total.get("count", 0) + stats.get("count", 0)
    total["max_ms"] = max(total.get("max_ms", 0), stats.get("max_ms", 0))
    for key in ("failures", "buckets"):
        merged = total.setdefault(key, {})
        for name, count in stats.get(key, {}).items():
            merged[name] = merged.get(name, 0) + count


def percentile(stats, fraction):
    """The duration in ms that this fraction of the successful captures stayed within, to about 5%."""
    buckets = sorted((int(index), count) for index, count in stats.get("buckets", {}).items())
    wanted = math.ceil(sum(count for _, count in buckets) * fraction)
    seen = 0
    for index, count in buckets:
        seen += count
        if seen >= wanted:
            return min(math.exp(index * BUCKET_GROWTH), stats.get("max_ms", math.inf))
    return 0.0


def _isRunning(control):
    if not isinstance(control, dict) or not control.get("capture") or not control.get("id"):
        return False
    try:
        return time.time() < float(control.get("deadline", 0))
    except (TypeError, ValueError):
        return False


def _activeSession():
    global _session, _nextCheck, _flushAtExit
    with _lock:
        if _session is None and time.monotonic() >= _nextCheck:
            _nextCheck = time.monotonic() + CHECK_SECONDS
            control = readJson(controlPath())
            if _isRunning(control):
                _session = {"id": control["id"], "backends": {}, "dirty": False, "deadline": control.get("deadline", 0)}
                if not _flushAtExit:
                    # Unlike atexit, this also runs when a multiprocessing child finishes.
                    from multiprocessing.util import Finalize
                    Finalize(None, _flushCurrent, exitpriority=10)
                    _flushAtExit = True
                threading.Thread(target=_flushUntilOver, args=(_session,), name="capture-timing", daemon=True).start()
        return _session


def _record(session, backend, milliseconds=None, error=None):
    with _lock:
        stats = session["backends"].setdefault(backend, {"count": 0, "max_ms": 0, "failures": {}, "buckets": {}})
        stats["count"] += 1
        if error is None:
            index = str(round(math.log(max(milliseconds, 0.001)) / BUCKET_GROWTH))
            stats["buckets"][index] = stats["buckets"].get(index, 0) + 1
            stats["max_ms"] = max(stats["max_ms"], round(milliseconds, 3))
        else:
            stats["failures"][error] = stats["failures"].get(error, 0) + 1
        session["dirty"] = True


def _flush(session):
    with _writeLock:
        with _lock:
            if not session["dirty"]:
                return
            data = json.loads(json.dumps(session["backends"]))
            session["dirty"] = False
        try:
            writeJson(os.path.join(partsFolder(), f"{session['id']}-{os.getpid()}.json"), data)
        except OSError:
            session["dirty"] = True  # try again, unless the session has removed the folder


def _flushCurrent():
    session = _session
    if session is not None:
        _flush(session)


def _flushUntilOver(session):
    global _session
    while True:
        time.sleep(FLUSH_SECONDS)
        try:
            deadline = float(session.get("deadline", 0))
        except (TypeError, ValueError):
            deadline = 0
        if time.time() >= deadline:
            with _lock:
                if _session is session:
                    _session = None
            _flush(session)
            return
        path = controlPath()
        control = readJson(path)
        if control is None:
            # A missing file means the session ended; a file that is still there but unreadable
            # (Windows sharing violation) is only a transient failure until the session deadline.
            try:
                running = os.path.exists(path)
            except OSError:
                running = False
        else:
            running = _isRunning(control) and control.get("id") == session["id"]
        if not running:
            with _lock:
                if _session is session:
                    _session = None
        _flush(session)
        if not running:
            return
