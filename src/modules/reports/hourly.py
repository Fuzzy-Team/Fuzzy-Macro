"""Collect hourly and session stats and build the hourly report."""
import ast
import copy
import os
import pickle
import tempfile
import threading
import time
from datetime import datetime
from modules.logging import terminal
from modules.misc import settingsManager
from modules.misc.macro_profile import replaceFile
from modules.reports import statistics
from modules.misc.formatting import millify
from modules.misc.planter_clock import heldSeconds
from modules.macro.planter_plan import dueTimes
from modules.misc.settingsManager import loadFields
from modules.reports.buffs import (
    BuffDetector,
    UPTIME_BUFF_COLORS,
    UPTIME_BUFF_COLOR_VARIATIONS,
    capUptimeStacks,
    expandUptimeBuffDataKeys,
    normalizeHourlyBuffSelection,
    normalizeUptimeBuffSelection,
)
from modules.reports.drawer import HourlyReportDrawer
from modules.reports.theme import THEMES, resolveReportTheme

# session uptime history is halved in resolution whenever it grows past this many samples
MAX_SESSION_UPTIME_SAMPLES = 3600

# buffs read from the top of the screen for the report sidebar: key → [position, transform, stackable]
SIDE_BUFF_DETECTORS = {
    key: ["top", True, True]
    for key in ("tabby_love", "polar_power", "wealth_clock", "blessing", "bloat", "tide_blessing", "mondo", "science_enhancement")
}


def sideBuffDetectors(hourly_buffs):
    """The side buff detectors for the buffs the report shows."""
    return {k: list(v) for k, v in SIDE_BUFF_DETECTORS.items() if k in hourly_buffs}


def loadReportPlanterData(setdat):
    """Planters for the report sidebar, or "" when none are planted."""
    try:
        try:
            plantersMode = int(setdat.get("planters_mode", 0)) if isinstance(setdat, dict) else 0
        except (TypeError, ValueError):
            plantersMode = 0
        if plantersMode == 1:
            planterData = settingsManager.loadUserText("manualplanters.txt")
            if not planterData:
                return ""
            planterData = ast.literal_eval(planterData)
            held = heldSeconds()
            saved = planterData.get("harvestTimes", [])
            due = dueTimes(setdat, [(name, t, False) for name, t in zip(planterData.get("planters", []), saved)])
            planterData["harvestTimes"] = [t + held for t in due]
            return planterData
        if plantersMode == 2:
            planters = settingsManager.loadUserJson("auto_planters.json")["planters"]
            if all(not p["planter"] for p in planters):
                return ""
            held = heldSeconds()
            return {
                "planters": [p["planter"] for p in planters],
                "harvestTimes": [t + held for t in dueTimes(
                    setdat, [(p["planter"], p["harvest_time"], p.get("bonus")) for p in planters])],
                "fields": [p["field"] for p in planters],
            }
    except Exception as e:
        terminal.warn(f"Error loading planter data: {e}")
    return ""


def enabledFieldPatterns(setdat):
    """The enabled gather fields and the pattern each one uses, shown beneath the planters."""
    enabled_fields, field_patterns = [], {}
    try:
        profile_fields_settings = loadFields()
    except Exception:
        profile_fields_settings = {}
    fields_list = setdat.get("fields", []) if isinstance(setdat, dict) else []
    fields_enabled = list(setdat.get("fields_enabled", [])) if isinstance(setdat, dict) else []
    if len(fields_enabled) < len(fields_list):
        fields_enabled += [False] * (len(fields_list) - len(fields_enabled))
    for i, fname in enumerate(fields_list):
        try:
            if fields_enabled[i]:
                enabled_fields.append(fname)
                pattern = profile_fields_settings.get(fname, {}).get("shape") if isinstance(profile_fields_settings, dict) else None
                field_patterns[fname] = pattern or "unknown"
        except Exception:
            continue
    return enabled_fields, field_patterns


def saveReportCanvas(canvas, path):
    # Flatten to RGB so Discord/webhooks never composite leftover alpha.
    rgb = canvas.convert("RGB")
    try:
        rgb.save(path)
    finally:
        rgb.close()


class HourlyReport():
    def __init__(self, buffDetector: BuffDetector = None, time_format=24, theme="brown", configuredUptimeBuffs=None, configuredHourlyBuffs=None):
        self.configuredUptimeBuffs = normalizeUptimeBuffSelection(configuredUptimeBuffs)
        self.configuredHourlyBuffs = normalizeHourlyBuffSelection(configuredHourlyBuffs)

        # hourly snapshot buff detection config (template-based)
        # key → [position, transform, stackable]
        self.hourBuffs = sideBuffDetectors(self.configuredHourlyBuffs)

        self.uptimeBearBuffs = {
            "bearmorph1": ["top", True, False],
            "bearmorph2": ["top", True, False],
            "bearmorph3": ["top", True, False],
            "bearmorph4": ["top", True, False],
            "bearmorph5": ["top", True, False],
            "bearmorph6": ["top", True, False],
        }

        self.uptimeBuffsColors = UPTIME_BUFF_COLORS
        self.uptimeBuffsColorVariations = UPTIME_BUFF_COLOR_VARIATIONS

        self.buffDetector = buffDetector
        self.hourlyReportDrawer = HourlyReportDrawer(time_format, theme=theme)

        # store theme for re-applying when settings change
        self._theme = theme
        self._palette = THEMES.get(theme)

        # setup stats; loadHourlyReportData replaces these when saved stats exist
        self._resetStats()
        self.lastEmbedFields = None
        self._saveLock = threading.RLock()
        self._dirty = False
        self._lastSave = 0.0

    def _resetStats(self):
        self.hourlyReportStats = {**self._defaultSessionReportStats(), "start_time": 0, "start_honey": 0}
        self.sampleRanges = {}
        self.sessionReportStats = self._defaultSessionReportStats()
        self.reportHour = 0  # start of the clock hour the hourly stats belong to
        self.uptimeBuffsValues = self._defaultHourlyUptimeBuffs()
        self.buffGatherIntervals = [0]*600
        self.sessionUptimeBuffsValues = self._defaultSessionUptimeBuffs()
        self.sessionBuffGatherIntervals = []
        self.sessionUptimeStride = 1
        self.sessionUptimeSampleCount = 0
        self.latestBuffQuantity = []
        self.latestBuffKeys = []
        self.latestNectarQuantity = []
        self.itemMonitorSnapshot = None

    def _defaultSessionReportStats(self):
        return {
            "honey_per_min": [],
            "backpack_per_min": [],
            "bugs": 0,
            "quests_completed": 0,
            "vicious_bees": 0,
            "bosses": 0,
            "disconnects": 0,
            "gathering_time": 0,
            "converting_time": 0,
            "bug_run_time": 0,
            "misc_time": 0,
        }

    def _defaultHourlyUptimeBuffs(self):
        uptimeBuffs = {k:[0]*600 for k in self.uptimeBuffsColors.keys()}
        for k in ["bear", "white_boost"]:
            uptimeBuffs[k] = [0]*600
        return uptimeBuffs

    def _defaultSessionUptimeBuffs(self):
        sessionUptimeBuffs = {k:[] for k in self.uptimeBuffsColors.keys()}
        for k in ["bear", "white_boost"]:
            sessionUptimeBuffs[k] = []
        return sessionUptimeBuffs

    def configuredUptimeBuffDataKeys(self, settings=None):
        rawBuffs = None
        if isinstance(settings, dict):
            rawBuffs = settings.get("hourly_report_uptime_buffs")
        selectedBuffs = normalizeUptimeBuffSelection(rawBuffs, self.configuredUptimeBuffs)
        self.configuredUptimeBuffs = selectedBuffs
        return expandUptimeBuffDataKeys(selectedBuffs)

    def recordUptimeSample(self, index, sampleValues, isGathering=False, monitoredBuffs=None):
        monitored = set(monitoredBuffs or self._defaultSessionUptimeBuffs().keys())
        # the session history keeps one sample per stride so long sessions stay bounded
        recordSession = self.sessionUptimeSampleCount % self.sessionUptimeStride == 0
        self.sessionUptimeSampleCount += 1
        for buffName in monitored:
            try:
                value = float(sampleValues.get(buffName, 0) or 0)
            except (TypeError, ValueError):
                value = 0.0
            value = float(capUptimeStacks(buffName, value))
            if value.is_integer():
                value = int(value)
            if buffName not in self.uptimeBuffsValues:
                self.uptimeBuffsValues[buffName] = [0] * 600
            if 0 <= index < len(self.uptimeBuffsValues[buffName]):
                self.uptimeBuffsValues[buffName][index] = value

            if not recordSession:
                continue
            if buffName not in self.sessionUptimeBuffsValues:
                self.sessionUptimeBuffsValues[buffName] = []
            self.sessionUptimeBuffsValues[buffName].append(value)

        if 0 <= index < len(self.buffGatherIntervals):
            self.buffGatherIntervals[index] = 1 if isGathering else 0

        if not recordSession:
            return
        self.sessionBuffGatherIntervals.append(1 if isGathering else 0)

        if len(self.sessionBuffGatherIntervals) > MAX_SESSION_UPTIME_SAMPLES:
            self.sessionBuffGatherIntervals = self.sessionBuffGatherIntervals[::2]
            for buffName, values in self.sessionUptimeBuffsValues.items():
                self.sessionUptimeBuffsValues[buffName] = values[::2]
            self.sessionUptimeStride *= 2

    def generateEmbedFields(self, hourlyReportStats, sessionTime, sessionHoney, honeyThisHour, onlyValidHourlyHoney, buffQuantity, nectarQuantity, planterData, reportType="hourly", itemMonitorData=None):
        """Text sections for the report's Discord message. Discord puts three inline sections on a row, or stacks them on a phone."""
        def fmt(n):
            return millify(n, "compact")
        def fmtTime(s):
            # a column is narrow, so seconds only show under an hour
            return self.hourlyReportDrawer.displayTime(s, ['h', 'm'] if s >= 3600 else ['m', 's']).replace(" ", "")
        def fieldEmoji(fieldName):
            field_emojis = {
                "sunflower": "🌻",
                "dandelion": "🌼",
                "mushroom": "🍄",
                "blue flower": "🔷",
                "clover": "🍀",
                "strawberry": "🍓",
                "spider": "🕷️",
                "bamboo": "🐼",
                "pineapple": "🍍",
                "stump": "🐌",
                "cactus": "🌵",
                "pumpkin": "🎃",
                "pine tree": "🌲",
                "rose": "🌹",
                "mountain top": "⛰️",
                "pepper": "🌶️",
                "coconut": "🥥",
                "hive hub": "🏠",
            }
            normalized_name = fieldName.replace("_", " ").strip().lower()
            return field_emojis.get(normalized_name, "🌼" if normalized_name else "")
        def nectarEmoji(nectarName):
            return {
                "comforting": "🌙",
                "motivating": "🍄",
                "satisfying": "💜",
                "refreshing": "💧",
                "invigorating": "🔥",
            }.get(nectarName, "✨")

        avgHoney = max(0, sessionHoney / (sessionTime / 3600)) if sessionTime > 0 else 0
        currentHoney = hourlyReportStats.get("current_honey", onlyValidHourlyHoney[-1] if onlyValidHourlyHoney else 0)

        fields = []

        if reportType == "session":
            session_lines = [
                f"🍯 Current: {fmt(currentHoney)}",
                f"🍯 Earned: {fmt(honeyThisHour)}",
                f"🍯 Per Hour{' (est.)' if sessionTime < 3600 else ''}: {fmt(avgHoney)}",
                f"🕓 Duration: {fmtTime(sessionTime)}",
            ]
            fields.append({"name": "Session", "value": "\n".join(session_lines), "inline": True})
        else:
            honeyLines = [
                f"🍯 Earned: {fmt(honeyThisHour)}",
                f"🍯 Per Hour: {fmt(avgHoney)}",
            ]
            fields.append({"name": "Hourly", "value": "\n".join(honeyLines), "inline": True})

            session_lines = [
                f"🍯 Starting: {fmt(hourlyReportStats.get('start_honey', 0))}",
                f"🍯 Current: {fmt(currentHoney)}",
                f"🍯 Session: {fmt(sessionHoney)}",
                f"🕓 Duration: {fmtTime(sessionTime)}",
            ]
            fields.append({"name": "Session", "value": "\n".join(session_lines), "inline": True})

        # Activity breakdown
        gath = hourlyReportStats.get("gathering_time", 0)
        conv = hourlyReportStats.get("converting_time", 0)
        bug  = hourlyReportStats.get("bug_run_time", 0)
        misc = hourlyReportStats.get("misc_time", 0)
        activity_lines = [
            f"🟢 Gathering: {fmtTime(gath)}",
            f"🟠 Converting: {fmtTime(conv)}",
        ]
        if bug > 0:
            activity_lines.append(f"🔴 Bug Run: {fmtTime(bug)}")
        activity_lines.append(f"🔵 Travelling: {fmtTime(misc)}")
        fields.append({"name": "Activity", "value": "\n".join(activity_lines), "inline": True})

        # Nectars (non-zero)
        nectar_parts = []
        for name, level in zip(self.hourlyReportDrawer.nectarNames, self.hourlyReportDrawer._nectarLevels(nectarQuantity)):
            if level > 0:
                nectar_parts.append(f"{nectarEmoji(name)} {name.title()}: {level}%")
        if nectar_parts:
            fields.append({"name": "Nectar", "value": "\n".join(nectar_parts), "inline": True})

        # Planters
        if planterData:
            planter_parts = []
            for i in range(len(planterData.get("planters", []))):
                pname = planterData["planters"][i]
                if not pname:
                    continue
                field = planterData.get("fields", [])[i] if i < len(planterData.get("fields", [])) else ""
                harvest = planterData.get("harvestTimes", [])[i] if i < len(planterData.get("harvestTimes", [])) else 0
                remaining = harvest - time.time()
                timeStr = self.hourlyReportDrawer.displayTime(max(0, remaining), ['h', 'm']).replace(" ", "") if remaining > 0 else "Ready!"
                planter_parts.append(f"{fieldEmoji(field) or '🪴'} {pname.title()}: {timeStr}")
            if planter_parts:
                fields.append({"name": "Planters", "value": "\n".join(planter_parts), "inline": True})

        # Bugs / quests / vicious bees
        stats_parts = []
        if hourlyReportStats.get("bugs", 0):
            stats_parts.append(f"🐛 Bugs: {hourlyReportStats['bugs']}")
        if hourlyReportStats.get("quests_completed", 0):
            stats_parts.append(f"📜 Quests: {hourlyReportStats['quests_completed']}")
        if hourlyReportStats.get("vicious_bees", 0):
            stats_parts.append(f"🐝 Vicious: {hourlyReportStats['vicious_bees']}")
        if stats_parts:
            fields.append({"name": "Stats", "value": "\n".join(stats_parts), "inline": True})

        return fields

    def generateHourlyReport(self, setdat, itemMonitorData=None, hourStart=None, endedAt=None):
        raw_hourly = setdat.get("hourly_report_hourly_buffs", "") if isinstance(setdat, dict) else ""
        hourly_buffs = normalizeHourlyBuffSelection(raw_hourly, self.configuredHourlyBuffs)
        self.configuredHourlyBuffs = hourly_buffs
        self.hourBuffs = sideBuffDetectors(hourly_buffs)
        buffQuantity = self.buffDetector.getBuffsWithImage(self.hourBuffs)
        nectarQuantity = self.buffDetector.getNectars()
        self.latestBuffQuantity = list(buffQuantity)
        self.latestBuffKeys = list(self.hourBuffs.keys())
        self.latestNectarQuantity = list(nectarQuantity)


        planterData = loadReportPlanterData(setdat)

        # The saved readings stay as they were read: the interactive report repairs them itself
        rawHoneyPerMin = self.hourlyReportStats["honey_per_min"]
        if len(rawHoneyPerMin) < 3:
            rawHoneyPerMin = [0]*3 + rawHoneyPerMin
        #failed reads (0) repeat the previous value so they cannot create a gain spike
        from modules.reports.final import FinalReport  # lazy: final imports this module
        # Heal a failed read at the start of the hour with this hour's first real reading:
        # the session start can be hours behind, and that jump would also feed the spike cap.
        hourHoneyBaseline = next((value for value in rawHoneyPerMin if value), 0)
        hourHoneyBaseline = hourHoneyBaseline or self.hourlyReportStats["start_honey"] or None
        cumulativeHoney, spentHoney = FinalReport._normalizeHoney(rawHoneyPerMin, baseline=hourHoneyBaseline)
        # Keep the normalized cumulative series intact: it must remain one sample per
        # minute. Filtering cumulative levels drops legitimate samples and breaks rates.
        # one point per minute; minutes with no gain count as 0 so the chart keeps its time axis
        honeyPerMin = FinalReport._buildHoneyPerSec(cumulativeHoney)
        
        onlyValidHourlyHoney = [x for x in cumulativeHoney if x] or cumulativeHoney.copy()
        startHoney = self.hourlyReportStats["start_honey"]
        sessionHoney = self.sessionHoney(onlyValidHourlyHoney[-1])
        startTime = self.hourlyReportStats["start_time"]
        sessionTime = (endedAt or time.time())-startTime if startTime else 0
        honeyThisHour = max(0, onlyValidHourlyHoney[-1] - onlyValidHourlyHoney[0])

        hourlyReportStats = copy.deepcopy(self.hourlyReportStats)
        hourlyReportStats["honey_per_min"] = cumulativeHoney
        hourlyReportStats["current_honey"] = cumulativeHoney[-1] - spentHoney
        if self.sessionReportStats.get("honey_per_min"):
            sessionStats = copy.deepcopy(self.sessionReportStats)
            sessionStats["start_honey"] = startHoney
        else:
            # Older saves can contain zero-filled session defaults; let the drawer
            # fall back to hourlyReportStats and its hourly time labels.
            sessionStats = None

        enabled_fields, field_patterns = enabledFieldPatterns(setdat)

        # the report theme (colors and accent) follows the macro's GUI theme
        gui_theme = setdat.get("gui_theme", "Brown") if isinstance(setdat, dict) else "Brown"
        theme  = resolveReportTheme(gui_theme, setdat)
        send_embed_text = setdat.get("hourly_report_embed_text", True) if isinstance(setdat, dict) else True

        # parse configurable buff lists from settings (comma-separated strings)
        raw_uptime = setdat.get("hourly_report_uptime_buffs", "") if isinstance(setdat, dict) else ""
        uptime_buffs = normalizeUptimeBuffSelection(raw_uptime, self.configuredUptimeBuffs)
        detectedBuffByKey = dict(zip(self.latestBuffKeys, buffQuantity))
        displayBuffQuantity = [detectedBuffByKey.get(key, 0) for key in hourly_buffs]

        time_format = setdat.get("hourly_report_time_format", self.hourlyReportDrawer.time_format) if isinstance(setdat, dict) else self.hourlyReportDrawer.time_format
        card_layout = setdat.get("hourly_report_card_layout", True) if isinstance(setdat, dict) else True
        hourStart = hourStart or self.reportHour or None
        # the Custom theme keeps its name while its colours change, so compare the colours too
        if theme != self._theme or THEMES.get(theme) != self._palette or time_format != self.hourlyReportDrawer.time_format or card_layout != self.hourlyReportDrawer.cardLayout:
            self.hourlyReportDrawer.releaseCanvas()
            self.hourlyReportDrawer = HourlyReportDrawer(time_format, theme=theme, cardLayout=card_layout)
            self._theme = theme
            self._palette = THEMES.get(theme)
        self.hourlyReportDrawer.hourStart = hourStart

        self.hourlyReportDrawer.sampleRanges = self.sampleRanges
        canvas = self.hourlyReportDrawer.drawHourlyReport(hourlyReportStats, sessionTime, honeyPerMin,
                                                          sessionHoney, honeyThisHour, onlyValidHourlyHoney,
                                                          displayBuffQuantity, nectarQuantity, planterData,
                                                          self.uptimeBuffsValues, self.buffGatherIntervals,
                                                          enabled_fields, field_patterns,
                                                          configuredUptimeBuffs=uptime_buffs,
                                                          configuredHourlyBuffs=hourly_buffs,
                                                          sessionStats=sessionStats)
        try:
            saveReportCanvas(canvas, "hourlyReport.png")
        finally:
            canvas = None
            self.hourlyReportDrawer.releaseCanvas()

        # generate embed text fields (stored as attribute for caller to use)
        if send_embed_text:
            self.lastEmbedFields = self.generateEmbedFields(
                hourlyReportStats, sessionTime, sessionHoney, honeyThisHour,
                    onlyValidHourlyHoney, displayBuffQuantity, nectarQuantity, planterData,
                    reportType="hourly")
        else:
            self.lastEmbedFields = None

        return hourlyReportStats

    def recordHourSlot(self, hour, count, index):
        # Minute readings and six-second buff samples need not start or stop together. A session can take
        # its first reading in the hour before it starts, and that reading must not widen this hour's range.
        # When reportHour is still the old hour, its report hasn't been sent yet and needs its ranges.
        if not self.sampleRanges or (self.sampleRanges.setdefault("hour", self.reportHour) != hour and hour == self.reportHour):
            self.sampleRanges = {"hour": hour}
            self.reportHour = hour
        first, end = self.sampleRanges.get(count, (index, index + 1))
        self.sampleRanges[count] = min(first, index), max(end, index + 1)

    def resetHourlyStats(self):
        self.sampleRanges = {}
        self.hourlyReportStats.update(self._defaultSessionReportStats())

        self.uptimeBuffsValues = self._defaultHourlyUptimeBuffs()
        self.buffGatherIntervals = [0]*600
        if self.itemMonitorSnapshot is not None:
            self.itemMonitorSnapshot = {
                **self.itemMonitorSnapshot,
                "collected_items": {},
                "item_timeline": {},
                "session_collected_items": dict(self.itemMonitorSnapshot.get("session_collected_items") or {}),
            }

        self.saveHourlyReportData()
    
    def resetAllStats(self):
        try:
            self.loadHourlyReportData()
        except Exception as exc:
            terminal.warn(f"Could not load previous report statistics: {exc}")
        from modules.reports.interactive import archiveSession
        archiveSession(self)
        self.hourlyReportStats["start_time"] = 0
        self.hourlyReportStats["start_honey"] = 0
        self.sessionReportStats = self._defaultSessionReportStats()
        self.sessionUptimeBuffsValues = self._defaultSessionUptimeBuffs()
        self.sessionBuffGatherIntervals = []
        self.sessionUptimeStride = 1
        self.sessionUptimeSampleCount = 0
        self.latestBuffQuantity = []
        self.latestBuffKeys = []
        self.latestNectarQuantity = []
        self.itemMonitorSnapshot = None
        self.reportHour = 0
        self.resetHourlyStats()
        # the Honey Earned arrow compares with the last hour of this run only
        settingsManager.saveUserLiteral("hourly_report_history.txt", [])

    def addHourlyStat(self, stat, value, save=True):
        # a duration leaves out pauses and time another stat already counted, as on the Statistics page
        counted = statistics.record(stat, value)
        if counted is not None:
            value = counted
        if isinstance(self.hourlyReportStats[stat], list):
            self.hourlyReportStats[stat].append(value)
        else:
            self.hourlyReportStats[stat] += value

        # Keep session totals independent from hourly resets.
        if stat in self.sessionReportStats:
            if isinstance(self.sessionReportStats[stat], list):
                self.sessionReportStats[stat].append(value)
            else:
                self.sessionReportStats[stat] += value
        if save:
            # Stat bumps are batched; saveHourlyReportData() writes immediately.
            self._dirty = True
            if time.time() - self._lastSave >= 30:
                self.saveHourlyReportData()
    
    def checkStartHoney(self, honey):
        """Compare the start with a second read taken before any pollen is converted. If that is the same number with
        more digits in front or at the end, the start lost them, so it is corrected. Small and round starts are left
        alone, because real honey could add up to the same thing. A start that couldn't be read becomes this read."""
        start = self.hourlyReportStats["start_honey"]
        if honey > start and (not start or start >= 10 ** 9 and start % 1000 and (
                str(honey).endswith(str(start)) or str(honey).startswith(str(start)))):
            self.setSessionStats(honey, self.hourlyReportStats["start_time"])

    def sessionHoney(self, latest=0):
        """Honey made since the start. latest: the last reading, for when the session has none of its own."""
        # a start honey of 0 means the first read failed, so there is no session total to report
        startHoney = self.hourlyReportStats["start_honey"]
        if not startHoney:
            return 0
        # honey spent in an earlier hour is only visible in the session's own readings
        sessionReads = self.sessionReportStats.get("honey_per_min")
        if sessionReads:
            from modules.reports.final import FinalReport  # lazy: final imports this module
            latest = FinalReport._normalizeCumulativeHoneySeries(sessionReads, baseline=startHoney)[-1]
        return max(0, latest - startHoney)

    def sessionProgress(self):
        """How the session is going, in one line for the app's log. Empty until there is honey to show."""
        honey, startTime = self.sessionHoney(), self.hourlyReportStats["start_time"]
        seconds = time.time() - startTime if startTime else 0
        if not honey or seconds < 300:
            return ""
        return f"{millify(honey)} honey in {terminal.duration(seconds)}, about {millify(honey * 3600 / seconds)} an hour"

    def setSessionStats(self, start_honey, start_time):
        self.hourlyReportStats["start_honey"] = start_honey
        self.hourlyReportStats["start_time"] = start_time
        self.saveHourlyReportData()
    
    def saveHourlyReportData(self):
        with self._saveLock:
            started = time.time()
            # A stat bump during fsync must stay dirty for the next checkpoint.
            self._dirty = False
            try:
                self._writeHourlySnapshot()
            except BaseException:
                self._dirty = True
                raise
            self._lastSave = started

    def _writeHourlySnapshot(self):
        path = settingsManager.getUserDataPath("hourly_report_stats.pkl")
        # dumps snapshots the stats in one pass; no separate deep copy needed
        data = pickle.dumps({
            "hourlyReportStats": self.hourlyReportStats,
            "sessionReportStats": self.sessionReportStats,
            "uptimeBuffsValues": self.uptimeBuffsValues,
            "buffGatherIntervals": self.buffGatherIntervals,
            "sessionUptimeBuffsValues": self.sessionUptimeBuffsValues,
            "sessionBuffGatherIntervals": self.sessionBuffGatherIntervals,
            "sessionUptimeStride": self.sessionUptimeStride,
            "sessionUptimeSampleCount": self.sessionUptimeSampleCount,
            "sampleRanges": self.sampleRanges,
            "latestBuffQuantity": self.latestBuffQuantity,
            "latestBuffKeys": self.latestBuffKeys,
            "latestNectarQuantity": self.latestNectarQuantity,
            "itemMonitorSnapshot": self.itemMonitorSnapshot,
            "reportHour": self.reportHour,
        })
        # The interactive report uses mtime for session duration, even for identical snapshots.
        directory = os.path.dirname(path)
        options = dict(dir=directory, prefix="hourly-report-", suffix=".tmp", delete=False)
        try:
            tmp = tempfile.NamedTemporaryFile("wb", **options)
        except FileNotFoundError:
            os.makedirs(directory, exist_ok=True)
            tmp = tempfile.NamedTemporaryFile("wb", **options)
        try:
            with tmp:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            replaceFile(tmp.name, path)
        except BaseException:
            try:
                os.unlink(tmp.name)
            except FileNotFoundError:
                pass
            raise

    def loadHourlyReportData(self, quarantine=True):
        with self._saveLock:
            self._loadHourlyReportData(quarantine)

    def _loadHourlyReportData(self, quarantine):
        self.snapshotSavedAt = 0
        # Unsaved stat bumps would be lost when the file replaces memory.
        if self._dirty:
            self.saveHourlyReportData()
        path = settingsManager.getUserDataPath("hourly_report_stats.pkl")
        if not os.path.exists(path):
            return
        try:
            for attempt in range(20):
                try:
                    with open(path, "rb") as f:
                        data = pickle.load(f)
                        # The writer replaces the path, so take the time from the file we read.
                        try:
                            savedAt = os.fstat(f.fileno()).st_mtime
                        except OSError:
                            savedAt = 0
                    break
                except PermissionError:
                    if os.name != "nt" or attempt == 19:
                        raise
                    time.sleep(0.01)
            if not isinstance(data, dict):
                raise ValueError("expected a dictionary")
            self.hourlyReportStats = data["hourlyReportStats"]
            self.sessionReportStats = data["sessionReportStats"] if "sessionReportStats" in data else self._defaultSessionReportStats()
            # Backfill stats added after older saves were written.
            for key, value in self._defaultSessionReportStats().items():
                if key not in self.hourlyReportStats:
                    self.hourlyReportStats[key] = copy.deepcopy(value)
                if key not in self.sessionReportStats:
                    self.sessionReportStats[key] = copy.deepcopy(value)
            self.uptimeBuffsValues = data["uptimeBuffsValues"] if "uptimeBuffsValues" in data else self._defaultHourlyUptimeBuffs()
            self.buffGatherIntervals = data["buffGatherIntervals"] if "buffGatherIntervals" in data else [0]*600
            self.sessionUptimeBuffsValues = data["sessionUptimeBuffsValues"] if "sessionUptimeBuffsValues" in data else self._defaultSessionUptimeBuffs()
            self.sessionBuffGatherIntervals = data.get("sessionBuffGatherIntervals", [])
            self.sessionUptimeStride = data.get("sessionUptimeStride", 1)
            self.sessionUptimeSampleCount = data.get("sessionUptimeSampleCount", len(self.sessionBuffGatherIntervals))
            self.latestBuffQuantity = data.get("latestBuffQuantity", [])
            self.latestBuffKeys = data.get("latestBuffKeys", [])
            self.latestNectarQuantity = data.get("latestNectarQuantity", [])
            self.itemMonitorSnapshot = data.get("itemMonitorSnapshot")
            self.reportHour = data.get("reportHour", 0)
            # older saves kept misread stacks above a buff's cap
            for series in (self.uptimeBuffsValues, self.sessionUptimeBuffsValues):
                for key, values in series.items():
                    series[key] = [capUptimeStacks(key, value) for value in values]
            self.sampleRanges = data.get("sampleRanges", {})
            if "sampleRanges" not in data and (self.hourlyReportStats["honey_per_min"] or self.hourlyReportStats["backpack_per_min"]):
                # Older snapshots have only the file time as an estimate. Keep it across later saves.
                if not self.reportHour and savedAt:
                    self.reportHour = datetime.fromtimestamp(savedAt).replace(minute=0, second=0, microsecond=0).timestamp()
                if self.reportHour:
                    start = self.hourlyReportStats.get("start_time")
                    end = savedAt if savedAt >= self.reportHour else self.reportHour + 3600
                    for count in (60, 600):
                        self.sampleRanges[count] = HourlyReportDrawer.estimateHourSlots(self.reportHour, start, end, count)
                else:
                    self.sampleRanges = {60: (0, 60), 600: (0, 600)}
            self.snapshotSavedAt = savedAt
        except PermissionError as exc:
            # Exhausted lock retries on Windows mean another process still holds the file, not corruption.
            terminal.warn(f"Could not load hourly report data: {exc}")
            self._resetStats()
        except Exception as exc:
            terminal.warn(f"Could not load hourly report data: {exc}")
            corruptPath = f"{path}.corrupt"
            try:
                # a reader that is not the writer must not move a file the macro may just have replaced;
                # keep quarantine best-effort with a single replace so a retry cannot move a newly published snapshot
                if quarantine:
                    os.replace(path, corruptPath)
                    terminal.info(f"Moved corrupt hourly report data to {corruptPath}")
            except OSError as moveError:
                terminal.warn(f"Could not quarantine hourly report data: {moveError}")
            self._resetStats()
