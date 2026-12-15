"""Data behind the interactive hourly and session report page.

Everything is read from the saved report data, so the page works while the
macro runs, after it stops, and without a screen capture.
"""

import os
import threading
import time
from datetime import datetime

from modules.misc import settingsManager
from modules.reports.buffs import (BUFF_RENDER_CONFIG, DEFAULT_UPTIME_BUFFS, expandUptimeBuffDataKeys,
                                   normalizeUptimeBuffSelection)
from modules.reports.theme import DEFAULT_THEME, THEMES, resolveReportTheme

ASSET_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "hourly_report", "assets"))

BUFF_NAMES = {
    "jb_share": "Jelly Bean Share",
    "reindeerfetch": "Reindeer Fetch",
    "pine_tree_boost": "Pine Tree Boost",
    "bamboo_boost": "Bamboo Boost",
    "blue_flower_boost": "Blue Flower Boost",
}

# Seconds between uptime samples; the macro records one every 6 seconds.
UPTIME_STEP = 6
HONEY_STEP = 60
CACHE_SECONDS = 2

_lock = threading.Lock()
_report = None
_cache = (0.0, None)


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb)


def _themeColors(setdat):
    name = resolveReportTheme(setdat.get("gui_theme", "Brown"), setdat)
    palette = THEMES.get(name) or THEMES[DEFAULT_THEME]
    keys = {
        "bg": "canvas", "panel": "panel", "outline": "panel_outline", "graph": "graph_bg",
        "grid": "graph_grid", "text": "text_primary", "dim": "text_secondary", "accent": "accent",
        "honey": "honey", "gather": "gather", "convert": "convert", "other": "other",
    }
    return {out: _hex(palette[key]) for out, key in keys.items() if key in palette}


def _loadSettings():
    try:
        return settingsManager.loadAllSettings()
    except Exception as error:
        print(f"Interactive report could not load settings: {error}")
        return {}


def _loadReport():
    # one HourlyReport is reused; every call replaces its fields from the saved file
    global _report
    from modules.reports.hourly import HourlyReport
    if _report is None:
        _report = HourlyReport()
    _report.loadHourlyReportData()
    return _report


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    if number != number or number in (float("inf"), float("-inf")):
        return 0
    return int(number) if number.is_integer() else round(number, 3)


def _honeySeries(raw, baseline):
    from modules.reports.final import FinalReport
    raw = [value for value in (raw or [])]
    if not raw:
        return []
    return FinalReport._normalizeCumulativeHoneySeries(raw, baseline=baseline or None)


def _trimLeading(values, t0, step):
    """Drop samples that fall before time zero and return the new start time."""
    if t0 >= 0:
        return values, t0
    drop = int(-t0 // step) + (0 if (-t0) % step == 0 else 1)
    return values[drop:], t0 + drop * step


def _tail(values, endTime, step):
    """Place a series so its last sample sits at endTime; returns (values, t0)."""
    values = [_number(v) for v in values]
    if not values:
        return [], 0
    return _trimLeading(values, endTime - (len(values) - 1) * step, step)


def _split(stats):
    return {
        "gather": _number(stats.get("gathering_time", 0)),
        "convert": _number(stats.get("converting_time", 0)),
        "other": _number(stats.get("bug_run_time", 0)) + _number(stats.get("misc_time", 0)),
    }


def _counts(stats):
    return {
        "bosses": _number(stats.get("bosses", 0)),
        "bugs": _number(stats.get("bugs", 0)),
        "vicious": _number(stats.get("vicious_bees", 0)),
        "quests": _number(stats.get("quests_completed", 0)),
        "disconnects": _number(stats.get("disconnects", 0)),
    }


def _buffRows(selection, valuesByKey):
    """One row per selected buff; a combined row (boost) carries several series."""
    rows = []
    for key in selection:
        chartType, maxY, colorInfo, asset = BUFF_RENDER_CONFIG[key]
        if chartType == "multi":
            parts = [(dataKey.replace("_", " ").title(), dataKey, rgb) for dataKey, rgb in colorInfo]
        else:
            parts = [(None, key, colorInfo)]
        rows.append({
            "key": key,
            "name": BUFF_NAMES.get(key) or key.replace("_", " ").title(),
            "icon": asset,
            "max": maxY,
            "binary": chartType == "binary",
            "series": [{"name": name, "color": _hex(rgb), "data": valuesByKey(dataKey)}
                       for name, dataKey, rgb in parts],
        })
    return rows


def _previousHourHoney():
    try:
        history = settingsManager.loadUserLiteral("hourly_report_history.txt")
        value = float(history[0]["honey"])
        return value if value > 0 else None
    except (SyntaxError, ValueError, IndexError, KeyError, TypeError, OSError):
        return None


def _pad(values, length):
    return [None] * (length - len(values)) + list(values)


def _buffGrid(selection, valuesByKey, gather, endTime, step, floor=None):
    """All buff rows on one shared time grid that ends at endTime."""
    length = max([len(gather)] + [len(valuesByKey(key) or []) for key in expandUptimeBuffDataKeys(selection)])
    if length == 0:
        return {"t0": 0, "step": step, "gather": [], "rows": []}
    t0 = endTime - (length - 1) * step
    drop = 0
    if floor is not None and t0 < floor:
        drop = min(length - 1, int(-(-(floor - t0) // step)))
    elif t0 < 0:
        drop = min(length - 1, int(-(-(0 - t0) // step)))

    def series(key):
        values = [None if v is None else _number(v) for v in _pad(valuesByKey(key) or [], length)]
        return values[drop:]

    rows = _buffRows(selection, series)
    gatherPadded = [None if v is None else (1 if v else 0) for v in _pad(gather, length)][drop:]
    return {"t0": t0 + drop * step, "step": step, "gather": gatherPadded, "rows": rows}


def _hourly(report, setdat, savedAt, selection):
    stats = report.hourlyReportStats
    hourStart = datetime.fromtimestamp(savedAt).replace(minute=0, second=0, microsecond=0).timestamp()
    elapsed = max(0, savedAt - hourStart)
    minuteEnd = (int(savedAt // 60) * 60) - hourStart

    rawHoney = stats.get("honey_per_min") or []
    startHoney = _number(stats.get("start_honey", 0))
    honey = _honeySeries(rawHoney, next((v for v in rawHoney if v), 0) or startHoney)
    honeyValues, honeyT0 = _tail(honey, minuteEnd, HONEY_STEP)
    backpack, backpackT0 = _tail(stats.get("backpack_per_min") or [], minuteEnd, HONEY_STEP)

    lastSlot = min(599, int(elapsed // UPTIME_STEP))
    uptime = report.uptimeBuffsValues or {}
    gather = (report.buffGatherIntervals or [])[:lastSlot + 1]
    floor = min([t for t, v in ((honeyT0, honeyValues), (backpackT0, backpack)) if v] or [0])
    buffs = _buffGrid(selection, lambda k: (uptime.get(k) or [])[:lastSlot + 1], gather,
                      lastSlot * UPTIME_STEP, UPTIME_STEP, floor=floor)

    earned = max(0, honeyValues[-1] - honeyValues[0]) if len(honeyValues) > 1 else 0
    end = max([elapsed] + [buffs["t0"] + max(0, len(buffs["gather"]) - 1) * UPTIME_STEP])
    return {
        "origin": hourStart, "from": floor if (honeyValues or backpack) else 0, "to": max(end, minuteEnd),
        "clock": True, "honey": {"t0": honeyT0, "step": HONEY_STEP, "total": honeyValues},
        "backpack": {"t0": backpackT0, "step": HONEY_STEP, "values": backpack},
        "buffs": buffs, "split": _split(stats), "counts": _counts(stats), "earned": earned,
    }


def _session(report, setdat, savedAt, selection):
    hourly = report.hourlyReportStats
    stats = report.sessionReportStats if report.sessionReportStats.get("honey_per_min") else hourly
    startTime = _number(hourly.get("start_time", 0))
    startHoney = _number(hourly.get("start_honey", 0))

    rawHoney = stats.get("honey_per_min") or []
    honey = _honeySeries(rawHoney, startHoney)
    count = max(len(rawHoney), len(stats.get("backpack_per_min") or []))
    duration = max(0, savedAt - startTime) if startTime else max(0, (count - 1) * HONEY_STEP)
    origin = startTime or (savedAt - duration)

    honeyValues, honeyT0 = _tail(honey, duration, HONEY_STEP)
    backpack, backpackT0 = _tail(stats.get("backpack_per_min") or [], duration, HONEY_STEP)

    stride = max(1, int(report.sessionUptimeStride or 1))
    sessionUptime = report.sessionUptimeBuffsValues or {}
    gather = list(report.sessionBuffGatherIntervals or [])
    uptime = sessionUptime
    if not gather or not any(sessionUptime.values()):
        # older saves have no session history, so the last hour stands in for it
        uptime, gather, stride = report.uptimeBuffsValues or {}, list(report.buffGatherIntervals or []), 1
    buffs = _buffGrid(selection, lambda k: uptime.get(k) or [], gather, duration, UPTIME_STEP * stride, floor=0)

    earned = max(0, honeyValues[-1] - startHoney) if honeyValues and startHoney else 0
    return {
        "origin": origin, "from": 0, "to": max(duration, 1), "clock": False,
        "honey": {"t0": honeyT0, "step": HONEY_STEP, "total": honeyValues},
        "backpack": {"t0": backpackT0, "step": HONEY_STEP, "values": backpack},
        "buffs": buffs, "split": _split(stats), "counts": _counts(stats), "earned": earned,
        "duration": duration, "startHoney": startHoney,
    }


def _finish(kind, data, session):
    """Add the figures both reports share."""
    total = data["honey"]["total"]
    data["kind"] = kind
    data["title"] = "Hourly Report" if kind == "hourly" else "Session Report"
    data["current"] = total[-1] if total else 0
    data["sessionHoney"] = session["earned"]
    data["sessionTime"] = session["duration"]
    data["startHoney"] = session["startHoney"]
    data["perHour"] = session["earned"] / (session["duration"] / 3600) if session["duration"] > 0 else 0
    if kind == "hourly":
        previous = _previousHourHoney()
        data["vsLast"] = round((data["earned"] - previous) / previous * 100) if previous else None
    else:
        data["vsLast"] = None
    return data


def buildReportPayload(setdat=None):
    """The JSON the page draws from: both reports, the theme and when the data was saved."""
    global _cache
    with _lock:
        if time.monotonic() - _cache[0] < CACHE_SECONDS and _cache[1] is not None:
            return _cache[1]
        setdat = setdat if isinstance(setdat, dict) else _loadSettings()
        path = settingsManager.getUserDataPath("hourly_report_stats.pkl")
        try:
            savedAt = os.path.getmtime(path)
        except OSError:
            savedAt = 0
        payload = {
            "theme": _themeColors(setdat),
            "timeFormat": 12 if str(setdat.get("hourly_report_time_format", 24)) == "12" else 24,
            "updated": savedAt,
            "now": time.time(),
            "hasData": False,
            "reports": {},
        }
        if savedAt:
            try:
                report = _loadReport()
                selection = normalizeUptimeBuffSelection(setdat.get("hourly_report_uptime_buffs", ""), DEFAULT_UPTIME_BUFFS)
                session = _session(report, setdat, savedAt, selection)
                hourly = _hourly(report, setdat, savedAt, selection)
                payload["reports"] = {
                    "hourly": _finish("hourly", hourly, session),
                    "session": _finish("session", session, session),
                }
                payload["hasData"] = bool(report.hourlyReportStats.get("honey_per_min") or session["honey"]["total"])
            except Exception as error:
                import traceback
                traceback.print_exc()
                print(f"Interactive report could not read the saved data: {error}")
        _cache = (time.monotonic(), payload)
        return payload


def iconPath(name):
    """Absolute path of a buff icon, or None when the name is not a known asset."""
    if not name.endswith(".png") or not name[:-4].replace("_", "").isalnum():
        return None
    path = os.path.join(ASSET_DIR, name)
    return path if os.path.isfile(path) else None
