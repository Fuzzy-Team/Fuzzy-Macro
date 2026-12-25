import time
import copy
import statistics
from modules.reports.hourly import HourlyReport, enabledFieldPatterns, loadReportPlanterData, saveReportCanvas, sideBuffDetectors
from modules.reports.drawer import HourlyReportDrawer
from modules.reports.buffs import BuffDetector
from modules.reports.theme import resolveReportTheme

# These never expire, so a "0" from the screen is a missed icon. For any other buff it can also mean the buff ended.
PERMANENT_BUFFS = ("tabby_love", "polar_power", "science_enhancement")

# Readings in a row, one a minute, that must agree before a lower honey level counts as spent honey
SPENT_HONEY_READS = 5
# A purchase can also leave what a misread that lost its first digits would (105B to 5B), so that takes a longer run
SHORT_SPENT_HONEY_READS = 15


class FinalReportDrawer(HourlyReportDrawer):
    """Drawer for final session reports, inherits from HourlyReportDrawer"""

    def __init__(self, time_format=24, theme="brown", cardLayout=True):
        super().__init__(time_format=time_format, theme=theme, cardLayout=cardLayout)

    def drawFinalReport(self, hourlyReportStats, sessionStats, honeyPerSec, sessionHoney, onlyValidHourlyHoney, buffQuantity, nectarQuantity, planterData, uptimeBuffsValues, buffGatherIntervals, configuredUptimeBuffs=None, configuredHourlyBuffs=None, enabled_fields=None, field_patterns=None):
        """Draw comprehensive final report with session statistics and trends"""
        from modules.reports.buffs import DEFAULT_UPTIME_BUFFS, DEFAULT_HOURLY_BUFFS
        uptimeBuff_list = configuredUptimeBuffs if configuredUptimeBuffs is not None else DEFAULT_UPTIME_BUFFS
        hourlyBuff_list = configuredHourlyBuffs if configuredHourlyBuffs is not None else DEFAULT_HOURLY_BUFFS

        sessionTime = sessionStats.get("total_session_time", 0)

        return self._drawStatMonitorReport(
            "Session Report", hourlyReportStats, sessionTime, honeyPerSec, sessionHoney,
            sessionStats.get("total_honey", sessionHoney), onlyValidHourlyHoney,
            buffQuantity, nectarQuantity, planterData, uptimeBuffsValues,
            buffGatherIntervals, configuredUptimeBuffs=uptimeBuff_list,
            configuredHourlyBuffs=hourlyBuff_list, sessionStats=sessionStats,
        )


class FinalReport:
    """Handles final session report generation"""
    
    def __init__(self, hourlyReport: HourlyReport = None):
        self.hourlyReport = hourlyReport if hourlyReport else HourlyReport()
        self.drawer = FinalReportDrawer()
        self.lastEmbedFields = None
        self.lastItemReportPath = None
        self.lastItemEmbedFields = None

    @staticmethod
    def _session_item_timeline(snapshot):
        """Return the timeline to graph and whether its keys are elapsed session minutes."""
        snapshot = snapshot or {}
        session_timeline = snapshot.get("session_item_timeline") or {}
        if session_timeline:
            return session_timeline, True
        return snapshot.get("item_timeline") or {}, False

    @staticmethod
    def _lostLastDigits(value, level):
        """Whether value is level with digits missing from its end (228.4T read as 22.8T)."""
        missing = len(str(int(level))) - len(str(int(value)))
        return missing > 0 and abs(value * 10 ** missing - level) <= level * 0.01

    @staticmethod
    def _isShortRead(value, level):
        """Whether value is level with digits missing from its start (228.4T read as 8.4T) or its end."""
        digits, levelDigits = len(str(int(value))), len(str(int(level)))
        if digits >= levelDigits:
            return False
        margin = level * 0.01
        return FinalReport._lostLastDigits(value, level) or any(
            min((value - level) % 10 ** kept, (level - value) % 10 ** kept) <= min(margin, 10 ** kept * 0.05)
            for kept in range(digits, levelDigits))

    @staticmethod
    def _isSpentHoney(following, level, deltaCap):
        """Whether the drop from level to following[0] is honey that was spent. A misread jumps back up within a few
        readings. following holds the successful readings from the drop on."""
        value = following[0]
        if FinalReport._isShortRead(value, level):
            run = following[:SHORT_SPENT_HONEY_READS]
            if FinalReport._lostLastDigits(value, level) or len(run) < SHORT_SPENT_HONEY_READS or max(run) > (level + value) / 2:
                return False
        reads = following[:SPENT_HONEY_READS]
        if len(reads) < SPENT_HONEY_READS:
            return False
        limit = (level - value) / 2
        if deltaCap is not None:
            limit = min(limit, deltaCap)
        return all(0 <= after - before <= limit for before, after in zip(reads, reads[1:]))

    @staticmethod
    def _normalizeCumulativeHoneySeries(values, baseline=None):
        """Return a stable cumulative honey series while preserving sample count."""
        return FinalReport._normalizeHoney(values, baseline)[0]

    @staticmethod
    def _normalizeHoney(values, baseline=None):
        """The stable cumulative series and the honey spent during it. The series carries on through spending, so
        its last value minus the spent honey is the honey held now."""
        if not values:
            return [0], 0

        numericValues = []
        for value in values:
            try:
                numericValues.append(max(0, float(value)))
            except (TypeError, ValueError):
                numericValues.append(0.0)

        # Without spending honey only goes up, so one or two first readings above the middle of the hour
        # are bad. They would otherwise become the floor, flatten every real reading after them and
        # report 0 honey earned. Treat them as failed reads. A longer run is the level before honey was spent.
        positives = [value for value in numericValues if value > 0]
        if len(positives) >= 3:
            median = statistics.median(positives)
            leading = []
            for i, value in enumerate(numericValues):
                if value <= 0:
                    continue
                if value <= median:
                    break
                leading.append(i)
            if len(leading) < 3:
                for i in leading:
                    numericValues[i] = 0.0
                if baseline is not None and float(baseline or 0.0) > median:
                    baseline = None

            # A read that lost its leading digits sits far below the level the hour opens at. It
            # would become the floor for the hour and report the missing honey as earned, so treat
            # the opening run of short reads as failed. Start at the first positive sample:
            # leading zeroes are failed reads, not a level to compare against.
            firstIndex = next((i for i, value in enumerate(numericValues) if value > 0), None)
            if firstIndex is not None:
                earlyLevel = statistics.median_low([value for value in numericValues if value > 0][:5])
                openingRead = numericValues[firstIndex]
                # Two digits of difference is a failed read, not a cheap first minute. Never lift
                # the floor above the hour's own median: an early cluster of spikes above the level
                # the hour actually sustains must not become the opening balance.
                if (len(str(int(earlyLevel))) - len(str(int(openingRead))) >= 2
                        and earlyLevel <= median):
                    for i in range(firstIndex, len(numericValues)):
                        value = numericValues[i]
                        if value <= 0 or len(str(int(earlyLevel))) - len(str(int(value))) < 2:
                            break
                        numericValues[i] = earlyLevel
                    if baseline is not None and float(baseline or 0.0) < earlyLevel:
                        baseline = earlyLevel

        firstNonZero = next((value for value in numericValues if value > 0), 0.0)
        if baseline is None:
            baseline = firstNonZero
        baseline = max(0.0, float(baseline or 0.0))

        # Replace placeholder leading zeroes so the first real reading does not look like session gain.
        if baseline > 0:
            seenPositive = False
            for i, value in enumerate(numericValues):
                if value > 0:
                    seenPositive = True
                    break
                if not seenPositive:
                    numericValues[i] = baseline

        positiveDeltas = []
        prevValue = numericValues[0]
        for value in numericValues[1:]:
            delta = value - prevValue
            if delta > 0:
                positiveDeltas.append(delta)
            if value > 0:
                prevValue = value

        deltaCap = None
        if len(positiveDeltas) >= 5:
            sortedDeltas = sorted(positiveDeltas)
            trimmedCount = max(1, int(len(sortedDeltas) * 0.9))
            trimmedDeltas = sortedDeltas[:trimmedCount]
            medianDelta = statistics.median(trimmedDeltas)
            mad = statistics.median([abs(delta - medianDelta) for delta in trimmedDeltas]) if trimmedDeltas else 0
            p95Trimmed = trimmedDeltas[min(len(trimmedDeltas) - 1, int((len(trimmedDeltas) - 1) * 0.95))]
            deltaCap = max(1.0, medianDelta * 8.0, medianDelta + mad * 10.0, p95Trimmed * 1.5)

        stabilized = [numericValues[0]]
        spent = 0
        shortDrops = []  # (honey that undoes the drop, amount) for drops to fewer digits, which can still be misreads
        # Look ahead by slicing these: searching the rest of the session at every reading grows with its square
        positiveReads = [value for value in numericValues if value > 0]
        nextIndex = 1 if numericValues[0] > 0 else 0  # where the reading after the current one is in positiveReads
        for value in numericValues[1:]:
            prev = stabilized[-1]

            if value <= 0:
                stabilized.append(prev)
                continue
            nextIndex += 1

            # Honey that lost digits for many readings looked spent until a reading put it all back. The next readings
            # must not drop back, or it is a misread. The newest one has none, so it has to carry on from the series.
            nextReads = positiveReads[nextIndex:nextIndex + 2]
            while shortDrops:
                lowest, amount = shortDrops[-1]
                if value < lowest or value + spent - prev < amount * 0.9 or any(read < value - amount / 2 for read in nextReads):
                    break
                if not nextReads and deltaCap is not None and not 0 <= value + spent - amount - prev <= deltaCap:
                    break
                spent -= shortDrops.pop()[1]
            value += spent
            if value < prev:
                held = prev - spent
                following = positiveReads[nextIndex - 1:nextIndex - 1 + SHORT_SPENT_HONEY_READS]
                if FinalReport._isSpentHoney(following, held, deltaCap):
                    # Losing first digits always takes more than half of the number, give or take what the series missed
                    if value - spent < held * 0.6 and len(str(int(value - spent))) < len(str(int(held))):
                        # A purchase during a long misread leaves less than before it once the digits are back
                        lowest = held * 0.9 if FinalReport._isShortRead(value - spent, held) else held
                        shortDrops.append((lowest, prev - value))
                    spent += prev - value
                stabilized.append(prev)
                continue

            delta = value - prev
            if deltaCap is not None and delta > deltaCap:
                nextValues = [read + spent for read in nextReads]

                # Ignore OCR spikes that collapse back to the normal range within two readings.
                if any(nextValue < value - deltaCap for nextValue in nextValues):
                    stabilized.append(prev)
                    continue

                # Later readings that stay up confirm a large conversion. The newest reading has none yet.
                if not nextValues:
                    value = prev + deltaCap

            stabilized.append(value)

        return stabilized, spent

    @staticmethod
    def _buildHoneyPerSec(cumulativeHoney):
        if not cumulativeHoney:
            return [0]

        honeyPerSec = [0]
        prevHoney = cumulativeHoney[0]
        for currentHoney in cumulativeHoney[1:]:
            honeyPerSec.append(max(0.0, currentHoney - prevHoney) / 60.0)
            prevHoney = currentHoney
        return honeyPerSec

    def _buildSessionTimeBreakdown(self, sourceStats, sessionTime):
        gatherTime = max(0, float(sourceStats.get("gathering_time", 0) or 0))
        convertTime = max(0, float(sourceStats.get("converting_time", 0) or 0))
        bugRunTime = max(0, float(sourceStats.get("bug_run_time", 0) or 0))
        miscTime = max(0, float(sourceStats.get("misc_time", 0) or 0))

        trackedWithoutOther = gatherTime + convertTime + bugRunTime
        totalCategorized = trackedWithoutOther + miscTime

        if sessionTime > totalCategorized:
            miscTime += sessionTime - totalCategorized
        elif sessionTime > trackedWithoutOther:
            miscTime = min(miscTime, sessionTime - trackedWithoutOther)
        elif sessionTime > 0:
            scale = sessionTime / max(trackedWithoutOther, 1)
            gatherTime *= scale
            convertTime *= scale
            bugRunTime *= scale
            miscTime = 0

        return {
            "gathering_time": gatherTime,
            "converting_time": convertTime,
            "bug_run_time": bugRunTime,
            "misc_time": miscTime,
        }

    def _deriveSessionTime(self, sourceStats, normalizedHoneyPerMin, originalHoneySampleCount=None, stop_time=None):
        """Use stop_time - start_time when available (live stop); fall back to sample count for historical reports."""
        startTime = self.hourlyReport.hourlyReportStats.get("start_time", 0)
        if startTime and stop_time:
            return max(0, stop_time - startTime)

        sampleCount = max(
            originalHoneySampleCount if originalHoneySampleCount is not None else len(normalizedHoneyPerMin or []),
            len(sourceStats.get("backpack_per_min", []) or []),
        )
        if sampleCount > 1:
            return (sampleCount - 1) * 60

        if startTime:
            return max(0, time.time() - startTime)

        return 0

    def generateFinalReport(self, setdat, stop_time=None):
        """Generate a comprehensive final report covering the entire macro session"""
        try:
            self.hourlyReport.loadHourlyReportData()
        except Exception as e:
            print(f"Error loading hourly report data: {e}")
            # Try to create a minimal report if data load fails
            try:
                self.hourlyReport.hourlyReportStats = {
                    "honey_per_min": [0],
                    "backpack_per_min": [0],
                    "bugs": 0,
                    "quests_completed": 0,
                    "vicious_bees": 0,
                    "bosses": 0,
                    "disconnects": 0,
                    "gathering_time": 0,
                    "converting_time": 0,
                    "bug_run_time": 0,
                    "misc_time": 0,
                    "start_time": 0,
                    "start_honey": 0
                }
                self.hourlyReport.sessionReportStats = {
                    "honey_per_min": [0],
                    "backpack_per_min": [0],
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
                self.hourlyReport.uptimeBuffsValues = {}
                self.hourlyReport.buffGatherIntervals = [0]
            except:
                return None

        sessionReportStats = getattr(self.hourlyReport, "sessionReportStats", {})
        if sessionReportStats.get("honey_per_min"):
            sourceStats = copy.deepcopy(sessionReportStats)
        else:
            # Backward compatibility for old saved data that predates sessionReportStats.
            sourceStats = copy.deepcopy(self.hourlyReport.hourlyReportStats)
        
        raw_uptime = setdat.get("hourly_report_uptime_buffs", "") if isinstance(setdat, dict) else ""
        raw_hourly = setdat.get("hourly_report_hourly_buffs", "") if isinstance(setdat, dict) else ""
        from modules.reports.buffs import DEFAULT_UPTIME_BUFFS, DEFAULT_HOURLY_BUFFS, normalizeHourlyBuffSelection, normalizeUptimeBuffSelection
        uptime_buffs = normalizeUptimeBuffSelection(raw_uptime, DEFAULT_UPTIME_BUFFS)
        hourly_buffs = normalizeHourlyBuffSelection(raw_hourly, DEFAULT_HOURLY_BUFFS)
        sideBuffDetectorMap = sideBuffDetectors(hourly_buffs)
        self.hourlyReport.hourBuffs = sideBuffDetectorMap

        # Always try to capture fresh buff values from the current screen.
        # The discord /hourlyreport command reads buffs but never saves them to disk,
        # so saved snapshot values may be stale or empty. Fall back to saved values
        # only if the screen read fails (e.g. historical/offline report generation)
        # or misses the icon of a permanent buff.
        # Nectar is intentionally left on the latest saved hourly-report snapshot:
        # one missed icon match at report time should not turn the sidebar to 0%.
        try:
            detector = getattr(self.hourlyReport, "buffDetector", None)
            if not detector:
                try:
                    from modules.screen.robloxWindow import RobloxWindowBounds
                    robloxWindow = RobloxWindowBounds()
                    robloxWindow.setRobloxWindowBounds()
                    detector = BuffDetector(robloxWindow)
                except Exception as de:
                    print(f"Could not create BuffDetector for screen read: {de}")
            if detector:
                try:
                    liveBuffs = dict(zip(sideBuffDetectorMap, detector.getBuffsWithImage(sideBuffDetectorMap)))
                    savedBuffs = dict(zip(self.hourlyReport.latestBuffKeys, self.hourlyReport.latestBuffQuantity))
                    for key in PERMANENT_BUFFS:
                        if liveBuffs.get(key) == "0":
                            liveBuffs[key] = savedBuffs.get(key, "0")
                    self.hourlyReport.latestBuffQuantity = list(liveBuffs.values())
                    self.hourlyReport.latestBuffKeys = list(liveBuffs)
                except Exception as se:
                    print(f"Could not read buffs from screen: {se}")
        except Exception as e:
            print(f"Error refreshing final report buff snapshot: {e}")

        # The saved values are positional, so keep the saved detector keys with them and
        # remap into the current display order before drawing.
        savedBuffQuantity = list(getattr(self.hourlyReport, "latestBuffQuantity", []))
        savedBuffKeys = list(getattr(self.hourlyReport, "latestBuffKeys", []))
        if not savedBuffKeys:
            savedBuffKeys = list(sideBuffDetectorMap.keys())
        buffByKey = {
            key: savedBuffQuantity[i] if i < len(savedBuffQuantity) else 0
            for i, key in enumerate(savedBuffKeys)
        }
        buffQuantity = [buffByKey.get(key, 0) for key in hourly_buffs]

        nectarQuantity = list(getattr(self.hourlyReport, "latestNectarQuantity", []))
        if len(nectarQuantity) < 5:
            nectarQuantity += [0] * (5 - len(nectarQuantity))
        else:
            nectarQuantity = nectarQuantity[:5]

        planterData = loadReportPlanterData(setdat)

        # Ensure we have valid honey data and keep one point per minute.
        rawHoneyPerMin = sourceStats.get("honey_per_min", [])
        if not rawHoneyPerMin:
            rawHoneyPerMin = [0]
        originalHoneySampleCount = len(rawHoneyPerMin)

        startHoney = self.hourlyReport.hourlyReportStats.get("start_honey", 0)
        normalizedHoneyPerMin, spentHoney = self._normalizeHoney(rawHoneyPerMin, baseline=startHoney)
        sourceStats["honey_per_min"] = normalizedHoneyPerMin
        sourceStats["current_honey"] = normalizedHoneyPerMin[-1] - spentHoney

        honeyPerSec = self._buildHoneyPerSec(normalizedHoneyPerMin)
        
        # Calculate session statistics
        onlyValidHourlyHoney = [x for x in normalizedHoneyPerMin if x > 0] or normalizedHoneyPerMin.copy()
        
        sessionHoney = 0
        sessionTime = 0
        if onlyValidHourlyHoney and startHoney:
            sessionHoney = max(0, onlyValidHourlyHoney[-1] - startHoney)
        
        sessionTime = self._deriveSessionTime(sourceStats, normalizedHoneyPerMin, originalHoneySampleCount, stop_time)
        
        avgHoneyPerHour = max(0, (sessionHoney / (sessionTime / 3600)) if sessionTime > 0 else 0)
        
        # Calculate peak honey rate (filter out zeros for more accurate peak)
        validHoneyPerSec = [x for x in honeyPerSec if x > 0]
        peakHoneyRate = max(validHoneyPerSec) if validHoneyPerSec else 0
        
        # Use session-wide stats for final report cards and charts.
        hourlyReportStats = copy.deepcopy(sourceStats)
        # sessionReportStats carries no start_time; the saved start is in the hourly stats
        if not hourlyReportStats.get("start_time"):
            hourlyReportStats["start_time"] = self.hourlyReport.hourlyReportStats.get("start_time", 0)
        timeBreakdown = self._buildSessionTimeBreakdown(sourceStats, sessionTime)
        
        sessionStats = {
            "total_session_time": sessionTime,
            "total_honey": sessionHoney,
            "avg_honey_per_hour": avgHoneyPerHour,
            "peak_honey_rate": peakHoneyRate,
            "total_bugs": sourceStats.get("bugs", 0),
            "total_quests": sourceStats.get("quests_completed", 0),
            "total_vicious_bees": sourceStats.get("vicious_bees", 0),
            "total_bosses": sourceStats.get("bosses", 0),
            "total_disconnects": sourceStats.get("disconnects", 0),
            "start_honey": startHoney,
            "gathering_time": timeBreakdown["gathering_time"],
            "converting_time": timeBreakdown["converting_time"],
            "bug_run_time": timeBreakdown["bug_run_time"],
            "misc_time": timeBreakdown["misc_time"]
        }

        # Prefer full-session buff history when available.
        if not hasattr(self.hourlyReport, 'sessionUptimeBuffsValues') or not self.hourlyReport.sessionUptimeBuffsValues:
            self.hourlyReport.sessionUptimeBuffsValues = copy.deepcopy(getattr(self.hourlyReport, "uptimeBuffsValues", {}))
        if not hasattr(self.hourlyReport, 'sessionBuffGatherIntervals') or not self.hourlyReport.sessionBuffGatherIntervals:
            self.hourlyReport.sessionBuffGatherIntervals = list(getattr(self.hourlyReport, "buffGatherIntervals", []))

        if not self.hourlyReport.sessionUptimeBuffsValues:
            self.hourlyReport.sessionUptimeBuffsValues = {k:[0]*600 for k in self.hourlyReport.uptimeBuffsColors.keys()}
            self.hourlyReport.sessionUptimeBuffsValues["bear"] = [0]*600
            self.hourlyReport.sessionUptimeBuffsValues["white_boost"] = [0]*600
        
        if not self.hourlyReport.sessionBuffGatherIntervals:
            self.hourlyReport.sessionBuffGatherIntervals = [0] * max(
                max((len(values) for values in self.hourlyReport.sessionUptimeBuffsValues.values()), default=0),
                600
            )

        # the report theme (colors and accent) follows the macro's GUI theme
        gui_theme = setdat.get("gui_theme", "Brown") if isinstance(setdat, dict) else "Brown"
        theme  = resolveReportTheme(gui_theme, setdat)
        send_embed_text = setdat.get("hourly_report_embed_text", True) if isinstance(setdat, dict) else True

        enabled_fields, field_patterns = enabledFieldPatterns(setdat)

        if self.drawer is not None:
            self.drawer.releaseCanvas()
        self.drawer = FinalReportDrawer(
            setdat.get("hourly_report_time_format", 24) if isinstance(setdat, dict) else 24, theme=theme,
            cardLayout=setdat.get("hourly_report_card_layout", True) if isinstance(setdat, dict) else True)
        # Only a saved stop time makes the session length exact; otherwise it is estimated from samples.
        self.drawer.sessionEndKnown = bool(stop_time)

        try:
            canvas = self.drawer.drawFinalReport(
                hourlyReportStats, sessionStats, honeyPerSec,
                sessionHoney, onlyValidHourlyHoney,
                buffQuantity, nectarQuantity, planterData,
                self.hourlyReport.sessionUptimeBuffsValues, self.hourlyReport.sessionBuffGatherIntervals,
                configuredUptimeBuffs=uptime_buffs,
                configuredHourlyBuffs=hourly_buffs,
                enabled_fields=enabled_fields,
                field_patterns=field_patterns,
            )
            try:
                saveReportCanvas(canvas, "finalReport.png")
            finally:
                canvas = None
                self.drawer.releaseCanvas()
            print("Final report saved successfully to finalReport.png")

            if send_embed_text:
                self.lastEmbedFields = self.hourlyReport.generateEmbedFields(
                    hourlyReportStats, sessionTime, sessionHoney,
                    sessionHoney,  # honeyThisHour = total for session report
                    onlyValidHourlyHoney, buffQuantity, nectarQuantity, planterData,
                    reportType="session")
            else:
                self.lastEmbedFields = None

            # Standalone item monitor report (separate Discord message)
            self.lastItemReportPath = None
            self.lastItemEmbedFields = None
            if isinstance(setdat, dict) and setdat.get("item_monitor", True):
                snapshot = getattr(self.hourlyReport, "itemMonitorSnapshot", None) or {}
                session_items = snapshot.get("session_collected_items") or snapshot.get("collected_items") or {}
                if session_items:
                    from modules.reports.item_monitor import generate_item_report
                    # item_timeline is cleared by the hourly rollover, so graph the
                    # session copy; older snapshots only have clock-minute keys.
                    session_timeline, timeline_is_session = self._session_item_timeline(snapshot)
                    item_snapshot = {
                        "collected_items": dict(session_items),
                        "session_collected_items": dict(session_items),
                        "item_timeline": session_timeline,
                        "timeline_is_session": timeline_is_session,
                        "session_duration": sessionTime,
                        "total_items_detected": snapshot.get("total_items_detected", 0),
                        "query_total": snapshot.get("query_total", 0),
                        "start_time": snapshot.get("start_time"),
                    }
                    path, fields = generate_item_report(item_snapshot, setdat, report_type="session")
                    self.lastItemReportPath = path
                    self.lastItemEmbedFields = fields

            return sessionStats
        except Exception as e:
            print(f"Error drawing final report: {e}")
            import traceback
            traceback.print_exc()
            return None
