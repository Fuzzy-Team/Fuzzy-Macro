"""Local statistics for the in-app Statistics view.

HourlyReport.recordStat feeds every counter here, and the report counters come from the
same addHourlyStat calls, so the view and the reports count the same events. The counters
are saved inside hourly_report_stats.pkl with the report stats, in one atomic write, so a
crash loses the same unsaved events from both and nothing is counted twice.

history = {"since": <unix time tracking began>, "days": {"YYYY-MM-DD": counts}, "older": counts}
session = {"since": <unix time of the last Start>, "counts": counts}
counts maps "stat" or "stat:detail" to a number. Days are the local date when the event
was recorded; days past the last RECENT_DAYS fold into "older", which only lifetime reads.
"""
import time
from datetime import date, timedelta

RECENT_DAYS = 31
RANGES = {"today": 1, "7d": 7, "30d": 30}
TRACKED = frozenset((
    "bug_encounters", "bosses", "vicious_bees", "quests_completed", "planter_harvests",
    "sessions", "disconnects", "gathering_time", "converting_time", "bug_run_time", "misc_time",
))


def newHistory(now=None):
    return {"since": time.time() if now is None else now, "days": {}, "older": {}}


def newSession(now=None):
    return {"since": time.time() if now is None else now, "counts": {}}


def _add(counts, key, value):
    counts[key] = counts.get(key, 0) + value


def record(history, session, stat, value, detail=None, now=None):
    """Count one event in today's bucket and the session; untracked stats are ignored."""
    if stat not in TRACKED or not value:
        return
    now = time.time() if now is None else now
    day = date.fromtimestamp(now)
    days = history["days"]
    key = day.isoformat()
    if key not in days:
        cutoff = (day - timedelta(days=RECENT_DAYS - 1)).isoformat()
        for old in [k for k in days if k < cutoff]:
            for name, amount in days.pop(old).items():
                _add(history["older"], name, amount)
        days[key] = {}
    keys = [stat] + ([f"{stat}:{detail}"] if detail else [])
    for name in keys:
        _add(days[key], name, value)
        _add(session["counts"], name, value)


def summarize(history, session, rangeName, today=None):
    """Counts for one range, and whether tracking began after the range started.

    None means nothing was ever tracked, so the view shows unknown rather than zero."""
    if rangeName == "session":
        if not session:
            return None
        return {"counts": dict(session["counts"]), "since": session["since"], "partial": False}
    if not history:
        return None
    today = today or date.today()
    counts = {}
    if rangeName == "lifetime":
        buckets = [history["older"], *history["days"].values()]
        partial = False
    else:
        start = today - timedelta(days=RANGES[rangeName] - 1)
        buckets = [v for k, v in history["days"].items() if start.isoformat() <= k <= today.isoformat()]
        partial = date.fromtimestamp(history["since"]) > start
    for bucket in buckets:
        for name, amount in bucket.items():
            _add(counts, name, amount)
    return {"counts": counts, "since": history["since"], "partial": partial}


def saved(rangeName):
    """Summarize one range from the saved report stats (read by the GUI process)."""
    import pickle
    from modules.misc import settingsManager
    try:
        with open(settingsManager.getUserDataPath("hourly_report_stats.pkl"), "rb") as source:
            data = pickle.load(source)
    except (OSError, EOFError, pickle.UnpicklingError, AttributeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return summarize(data.get("statHistory"), data.get("statSession"), rangeName)
