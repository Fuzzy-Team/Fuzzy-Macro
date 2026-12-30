"""Data behind the interactive hourly and session report page.

Everything is read from the saved report data, so the page works while the
macro runs, after it stops, and without a screen capture.
"""

import json
import os
import re
import tempfile
import threading
import time
from datetime import datetime

from modules.logging import terminal
from modules.misc import settingsManager
from modules.misc.macro_profile import readFile, replaceFile
from modules.reports.buffs import (BUFF_LABELS, BUFF_RENDER_CONFIG, DEFAULT_UPTIME_BUFFS, expandUptimeBuffDataKeys,
                                   normalizeUptimeBuffSelection, uptimeChartMax)
from modules.reports.theme import THEMES, resolveReportTheme

ASSET_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "hourly_report", "assets"))

BUFF_NAMES = {key: BUFF_LABELS[key] for key in ("jb_share", "reindeerfetch", "pine_tree_boost", "bamboo_boost", "blue_flower_boost")}

# Seconds between uptime samples; the macro records one every 6 seconds.
UPTIME_STEP = 6
HONEY_STEP = 60
CACHE_SECONDS = 2
# A gather this short with a full bag went home early; one this long had time to fill the bag.
OVERFILL_SECONDS = 6 * 60
UNDERFILL_SECONDS = 8 * 60

_lock = threading.Lock()
_report = None
_cache = (0.0, None)
_summaryCache = (None, None)


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb)


def _themeColors(setdat):
    name = resolveReportTheme(setdat.get("gui_theme", "Brown"), setdat)
    palette = THEMES[name]
    keys = {
        "bg": "canvas", "panel": "panel", "outline": "panel_outline", "graph": "graph_bg",
        "grid": "graph_grid", "text": "text_primary", "dim": "text_secondary", "accent": "accent",
        "honey": "honey", "gather": "gather", "convert": "convert", "bug": "bug_run", "other": "other",
    }
    return {out: _hex(palette[key]) for out, key in keys.items() if key in palette}


def _loadSettings():
    try:
        return settingsManager.loadAllSettings()
    except Exception as error:
        terminal.warn(f"Interactive report could not load settings: {error}")
        return {}


def _loadReport():
    # one HourlyReport is reused; every call replaces its fields from the saved file
    global _report
    from modules.reports.hourly import HourlyReport
    if _report is None:
        _report = HourlyReport()
    _report.loadHourlyReportData(quarantine=False)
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
    if not raw:
        return [], 0
    return FinalReport._normalizeHoney(raw, baseline=baseline or None)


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
        chartType, _, colorInfo, asset = BUFF_RENDER_CONFIG[key]
        if chartType == "multi":
            parts = [(dataKey.replace("_", " ").title(), dataKey, rgb) for dataKey, rgb in colorInfo]
        else:
            parts = [(None, key, colorInfo)]
        series = [{"name": name, "color": _hex(rgb), "data": valuesByKey(dataKey)} for name, dataKey, rgb in parts]
        rows.append({
            "key": key,
            "name": BUFF_NAMES.get(key) or key.replace("_", " ").title(),
            "icon": asset,
            "max": uptimeChartMax(key, [part["data"] for part in series]),
            "binary": chartType == "binary",
            "series": series,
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


def _buffGrid(selection, valuesByKey, gather, endTime, step, floor):
    """All buff rows on one shared time grid that ends at endTime."""
    length = max([len(gather)] + [len(valuesByKey(key) or []) for key in expandUptimeBuffDataKeys(selection)])
    if length == 0:
        return {"t0": 0, "step": step, "gather": [], "rows": []}
    t0 = endTime - (length - 1) * step
    drop = 0
    if t0 < floor:
        drop = min(length - 1, int(-(-(floor - t0) // step)))

    def series(key):
        values = [None if v is None else _number(v) for v in _pad(valuesByKey(key) or [], length)]
        return values[drop:]

    rows = _buffRows(selection, series)
    gatherPadded = [None if v is None else (1 if v else 0) for v in _pad(gather, length)][drop:]
    return {"t0": t0 + drop * step, "step": step, "gather": gatherPadded, "rows": rows}


def _fillHint(backpack, buffs):
    """A line saying the bag usually fills too fast or stays too empty, or None. The hourly report guide shows both:
    a full bag that ends gathers early, and long gathers that never reach 60% before the Pop Star at the end."""
    gathers, start = [], None
    for index, gathering in enumerate(buffs["gather"] + [None]):
        at = buffs["t0"] + index * buffs["step"]
        if gathering and start is None:
            start = at
        elif not gathering and start is not None:
            # the first and last samples can cut a gather short, so its real length isn't known
            if start > buffs["t0"] and gathering is not None:
                gathers.append((start, at))
            start = None

    readings = [(backpack["t0"] + index * backpack["step"], value) for index, value in enumerate(backpack["values"])]
    judged = over = under = 0
    for start, end in gathers:
        ending = [value for at, value in readings if end - 60 <= at <= end + 60]
        before = [value for at, value in readings if start <= at <= end - 90]
        if end - start < 120 or not ending or not before:
            continue
        judged += 1
        over += end - start < OVERFILL_SECONDS and max(ending) >= 90
        under += end - start >= UNDERFILL_SECONDS and 0 < max(before) < 50  # 0 is a bag that couldn't be read
    if judged >= 3 and over >= judged * 2 / 3:
        return f"Likely overfilling: the bag was full in under {OVERFILL_SECONDS // 60} minutes in {over} of {judged} gathers"
    if judged >= 3 and under >= judged * 2 / 3:
        return f"Likely underfilling: the bag was still under 50% near the end of {under} of {judged} gathers"
    return None


def _hourly(report, savedAt, selection):
    stats = report.hourlyReportStats
    hourStart = datetime.fromtimestamp(savedAt).replace(minute=0, second=0, microsecond=0).timestamp()
    elapsed = max(0, savedAt - hourStart)
    minuteEnd = (int(savedAt // 60) * 60) - hourStart

    rawHoney = stats.get("honey_per_min") or []
    startHoney = _number(stats.get("start_honey", 0))
    honey, spent = _honeySeries(rawHoney, next((v for v in rawHoney if v), 0) or startHoney)
    # the list can start with the last reading of the hour before, a minute early, so its gain is counted
    honeyValues, honeyT0 = _tail(honey, minuteEnd + HONEY_STEP, HONEY_STEP)
    honeyT0 -= HONEY_STEP
    backpack, backpackT0 = _tail(stats.get("backpack_per_min") or [], minuteEnd, HONEY_STEP)

    lastSlot = min(599, int(elapsed // UPTIME_STEP))
    uptime = report.uptimeBuffsValues or {}
    gather = (report.buffGatherIntervals or [])[:lastSlot + 1]
    floor = max(0, min([t for t, v in ((honeyT0, honeyValues), (backpackT0, backpack)) if v] or [0]))
    buffs = _buffGrid(selection, lambda k: (uptime.get(k) or [])[:lastSlot + 1], gather,
                      lastSlot * UPTIME_STEP, UPTIME_STEP, floor=floor)

    earned = max(0, honeyValues[-1] - honeyValues[0]) if len(honeyValues) > 1 else 0
    end = max([elapsed] + [buffs["t0"] + max(0, len(buffs["gather"]) - 1) * UPTIME_STEP])
    return {
        "origin": hourStart, "from": floor if (honeyValues or backpack) else 0, "to": max(end, minuteEnd),
        "clock": True, "honey": {"t0": honeyT0, "step": HONEY_STEP, "total": honeyValues},
        "backpack": {"t0": backpackT0, "step": HONEY_STEP, "values": backpack},
        "buffs": buffs, "split": _split(stats), "counts": _counts(stats), "earned": earned,
        "current": honey[-1] - spent if honey else 0,
    }


def _session(report, savedAt, selection):
    hourly = report.hourlyReportStats
    stats = report.sessionReportStats if report.sessionReportStats.get("honey_per_min") else hourly
    startTime = _number(hourly.get("start_time", 0))
    startHoney = _number(hourly.get("start_honey", 0))

    rawHoney = stats.get("honey_per_min") or []
    honey, spent = _honeySeries(rawHoney, startHoney)
    count = max(len(rawHoney), len(stats.get("backpack_per_min") or []))
    duration = max(0, savedAt - startTime) if startTime else max(0, (count - 1) * HONEY_STEP)
    origin = startTime or (savedAt - duration)

    honeyValues, honeyT0 = _tail(honey, duration, HONEY_STEP)
    # Read at the start of a minute, so the last reading stays put while the report is saved again within it
    backpack, backpackT0 = _tail(stats.get("backpack_per_min") or [], savedAt // 60 * 60 - origin, HONEY_STEP)

    stride = max(1, int(report.sessionUptimeStride or 1))
    sessionUptime = report.sessionUptimeBuffsValues or {}
    gather = list(report.sessionBuffGatherIntervals or [])
    uptime = sessionUptime
    if not gather or not any(sessionUptime.values()):
        # older saves have no session history, so the last hour stands in for it
        uptime, gather, stride = report.uptimeBuffsValues or {}, list(report.buffGatherIntervals or []), 1
    # A long session keeps one sample in every few, so the last one kept can be older than the save
    unkept = (_number(getattr(report, "sessionUptimeSampleCount", 0)) - 1) % stride * UPTIME_STEP
    buffs = _buffGrid(selection, lambda k: uptime.get(k) or [], gather, max(0, duration - unkept), UPTIME_STEP * stride, floor=0)

    earned = max(0, honeyValues[-1] - startHoney) if honeyValues and startHoney else 0
    return {
        "origin": origin, "from": 0, "to": max(duration, 1), "clock": False,
        "honey": {"t0": honeyT0, "step": HONEY_STEP, "total": honeyValues},
        "backpack": {"t0": backpackT0, "step": HONEY_STEP, "values": backpack},
        "buffs": buffs, "split": _split(stats), "counts": _counts(stats), "earned": earned,
        "duration": duration, "startHoney": startHoney, "current": honey[-1] - spent if honey else 0,
    }


def _finish(kind, data, session):
    """Add the figures both reports share."""
    data["kind"] = kind
    data["title"] = "Hourly Report" if kind == "hourly" else "Session Report"
    data["fillHint"] = _fillHint(data["backpack"], data["buffs"])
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
                session = _session(report, savedAt, selection)
                hourly = _hourly(report, savedAt, selection)
                payload["reports"] = {
                    "hourly": _finish("hourly", hourly, session),
                    "session": _finish("session", session, session),
                }
                payload["hasData"] = bool(report.hourlyReportStats.get("honey_per_min") or session["honey"]["total"])
            except Exception:
                terminal.exception("Interactive report could not read the saved data")
        _cache = (time.monotonic(), payload)
        return payload


def _modified(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


def sessionSummary():
    """The last session's totals for the Home page, or {} before the first one is saved.
    A total that is still 0 is one the session didn't have or couldn't read, so the page leaves it out."""
    global _summaryCache
    from modules.reports import statistics
    reportPath = settingsManager.getUserDataPath("hourly_report_stats.pkl")
    with _lock:
        stamp = (reportPath, _modified(reportPath), _modified(statistics._path()))
        if _summaryCache[0] == stamp:
            return _summaryCache[1]
        summary = {}
        if stamp[1]:
            try:
                report = _loadReport()
                if report.snapshotSavedAt and report.hourlyReportStats.get("start_time"):
                    session = _session(report, report.snapshotSavedAt, [])
                    counts = session["counts"]
                    summary = {
                        "duration": session["duration"],
                        "honey": session["earned"],
                        "perHour": session["earned"] / (session["duration"] / 3600) if session["duration"] else 0,
                        "mobs": counts["bugs"] + counts["bosses"],
                        "vicious": counts["vicious"],
                        "quests": counts["quests"],
                        "planters": statistics.load()["session"]["totals"].get("planter_harvests", 0),
                    }
            except Exception:
                terminal.exception("The session summary could not read the saved data")
        _summaryCache = (stamp, summary)
        return summary


# ---------- saved history ----------
# The newest sessions and hours are kept as finished report pages so they can be
# compared later. Sessions are written by the app, hours by the macro process,
# so each kind has its own index file.

HISTORY_SETTINGS = {"session": "report_history_sessions", "hourly": "report_history_hours"}
MIN_SESSION_SECONDS = 300
ENTRY_ID = re.compile(r"^(session|hourly)-\d+$")
_historyLock = threading.Lock()


def _historyDir():
    return os.path.join(settingsManager.getUserDataDir(), "report_history")


def historyLimit(kind):
    """How many past reports to keep, or None to keep them all.

    Every profile adds to the same history, so the highest limit of any profile counts: switching to a
    profile with a lower one must not delete reports another profile keeps.
    """
    setting = HISTORY_SETTINGS[kind]
    default = settingsManager.getDefaultGeneralSettings()[setting]
    limits = []
    try:
        for profile in settingsManager.listProfiles():
            path = os.path.join(settingsManager.getProfilePath(profile), "generalsettings.txt")
            limit = settingsManager.readSettingsFile(path).get(setting, default)
            if type(limit) is not int:  # an edited or imported True would count as 1
                raise ValueError(f"{setting} is {limit!r} in profile {profile}")
            limits.append(limit)
    except Exception as error:
        terminal.warn(f"Could not read how many past reports to keep, so none are removed: {error}")
        return None
    if not limits:
        return default
    return None if min(limits) <= 0 else max(limits)


def _writeJson(path, value):
    handle, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(handle, "w") as f:
            json.dump(value, f, separators=(",", ":"))
        replaceFile(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _readIndex(kind):
    try:
        index = json.loads(readFile(os.path.join(_historyDir(), f"{kind}.index.json"), "rb"))
        return index if isinstance(index, list) else []
    except (OSError, ValueError):
        return []


def _summary(entry):
    honey = entry["honey"]["total"]
    if entry["kind"] == "hourly":
        duration = max(0, (len(honey) - 1) * HONEY_STEP)
        perHour = entry["earned"] / (duration / 3600) if duration else 0
    else:
        duration, perHour = entry["sessionTime"], entry["perHour"]
    return {"id": entry["id"], "kind": entry["kind"], "start": entry["origin"], "duration": duration,
            "earned": entry["earned"], "perHour": perHour, "counts": entry["counts"]}


def _saveEntry(kind, entry):
    entry["id"] = f"{kind}-{int(entry['origin'])}"
    with _historyLock:
        os.makedirs(_historyDir(), exist_ok=True)
        _writeJson(os.path.join(_historyDir(), entry["id"] + ".json"), entry)
        index = [item for item in _readIndex(kind) if item.get("id") != entry["id"]] + [_summary(entry)]
        index.sort(key=lambda item: item.get("start", 0), reverse=True)
        limit = historyLimit(kind)
        _writeJson(os.path.join(_historyDir(), f"{kind}.index.json"), index[:limit])
        for old in index[limit:] if limit else []:
            try:
                os.remove(os.path.join(_historyDir(), old["id"] + ".json"))
            except OSError:
                pass


def _selectionFor(setdat):
    return normalizeUptimeBuffSelection(setdat.get("hourly_report_uptime_buffs", ""), DEFAULT_UPTIME_BUFFS)


def archiveSession(report, setdat=None):
    """Keep the session in the report data as a past session; call before it is reset."""
    try:
        setdat = setdat if isinstance(setdat, dict) else _loadSettings()
        path = settingsManager.getUserDataPath("hourly_report_stats.pkl")
        try:
            savedAt = os.path.getmtime(path)
        except FileNotFoundError:
            return  # nothing has been recorded yet, as on a new install
        session = _session(report, savedAt, _selectionFor(setdat))
        if session["duration"] < MIN_SESSION_SECONDS or len(session["honey"]["total"]) < 5:
            return
        entry = _finish("session", session, session)
        entry["end"] = savedAt
        _saveEntry("session", entry)
    except Exception as error:
        terminal.warn(f"Could not save the session to the report history: {error}")


def archiveHour(report, setdat=None, hourStart=None):
    """Keep the hour that just ended, or the one from hourStart; call before the hourly stats reset."""
    try:
        setdat = setdat if isinstance(setdat, dict) else _loadSettings()
        selection = _selectionFor(setdat)
        hourEnd = hourStart + 3600 if hourStart else datetime.fromtimestamp(time.time()).replace(minute=0, second=0, microsecond=0).timestamp()
        hourly = _hourly(report, hourEnd - 1, selection)
        if len(hourly["honey"]["total"]) < 2:
            return
        entry = _finish("hourly", hourly, _session(report, time.time(), selection))
        entry["end"] = hourEnd
        _saveEntry("hourly", entry)
    except Exception as error:
        terminal.warn(f"Could not save the hour to the report history: {error}")


def listHistory():
    return {"sessions": _readIndex("session"), "hours": _readIndex("hourly"),
            "limits": {"sessions": historyLimit("session"), "hours": historyLimit("hourly")}}


def loadEntry(entryId):
    if not ENTRY_ID.fullmatch(entryId or ""):
        return None
    try:
        # Open the name the folder lists, never one built from the request.
        for name in os.listdir(_historyDir()):
            if name == entryId + ".json":
                return json.loads(readFile(os.path.join(_historyDir(), name), "rb"))
    except (OSError, ValueError):
        return None
    return None


def iconPath(name):
    """Absolute path of a buff icon, or None when the name is not a known asset."""
    if not name.endswith(".png") or not name[:-4].replace("_", "").isalnum():
        return None
    try:
        # Return the name the folder lists, never one built from the request.
        for asset in os.listdir(ASSET_DIR):
            if asset == name:
                path = os.path.join(ASSET_DIR, asset)
                return path if os.path.isfile(path) else None
    except OSError:
        return None
    return None
