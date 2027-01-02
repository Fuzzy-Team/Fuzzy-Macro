import cv2
import re
import numpy as np
import traceback
from datetime import datetime
from functools import lru_cache
from PIL import Image
import modules.logging.log as logModule
import modules.misc.settingsManager as settingsManager
import modules.screen.ocr as ocr
from modules.logging import app_log, terminal
from modules.controls.sleep import is_paused, is_stopped, pause_aware_time as time
from modules.screen.imageSearch import captureRegionBGR, locateMaskedImage
from modules.screen import windows_scale
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP
from modules.macro.events import BUFF_BAND_HEIGHT
from modules.misc.formatting import millify
from modules.reports import statistics
from modules.reports.buffs import BUFF_RENDER_CONFIG, BUFF_TILE_WIDTH, FIELD_BOOST_BUFFS, ICON_UPTIME_BUFFS, TILE_FILL_COLORS
from modules.reports.live_gather import LiveGatherReport, LiveQuestProgressReport, LiveBadgeProgressReport

# The 70px field icons are about 38px on the buff bar. In a real buff bar the Pine Tree tile scored 0.03 against its icon, the other two icons scored 0.12 or more.
FIELD_BOOST_ICON_SCALES = (0.5, 0.55, 0.6)
FIELD_BOOST_ICON_MAX_DIFF = 0.06


@lru_cache(maxsize=None)
def fieldBoostIcon(key):
    return cv2.imread(f"hourly_report/assets/{BUFF_RENDER_CONFIG[key][3]}.png", cv2.IMREAD_UNCHANGED)


def hourStart(seconds):
    """When the clock hour of a time.time() value began."""
    return datetime.fromtimestamp(seconds).replace(minute=0, second=0, microsecond=0).timestamp()


class ReportMixin:
    def liveGatherReportEnabled(self):
        return (
            (logModule.delivery_uses_webhook(self.setdat) or logModule.delivery_uses_bot_messages(self.setdat))
            and self.setdat.get("live_gather_report", False)
            and not self.setdat.get("only_send_hourly_report", False)
        )

    def liveQuestProgressReportEnabled(self):
        # Quest watching is not a Live Gather Report: its panel screenshots follow Only Send Reports alone.
        return not self.setdat.get("only_send_hourly_report", False)

    def _live_report_args(self, route_category):
        return (
            logModule.get_default_delivery_route(self.setdat),
            self.robloxWindow,
            self.setdat.get("live_gather_report_interval", 10),
            self.setdat.get("webhook_time_format", 24),
            logModule.build_route_settings(self.setdat),
            self.setdat.get("discord_bot_token", ""),
            None,
            logModule.get_delivery_mode(self.setdat),
            route_category,
        )

    def createLiveGatherReport(self, route_category="gathering"):
        return LiveGatherReport(*self._live_report_args(route_category))

    def createLiveQuestProgressReport(self):
        return LiveQuestProgressReport(
            *self._live_report_args("quests"),
            capture_quest_screen=self.captureQuestWatchScreen,
        )

    def createLiveBadgeProgressReport(self):
        return LiveBadgeProgressReport(
            *self._live_report_args("badges"),
            capture_badge_screen=self.captureBadgeWatchScreen,
        )

    def getHoney(self):
        """The honey in the bar, or 0 when it can't be read."""
        return self.readHoney() or 0

    def readHoney(self):
        """The honey in the bar, which can be 0, or None when it can't be read."""
        # the bar starts about 270 points left of centre and the Pollen bar begins to the right of centre;
        # a 14-digit number is ~145 points wide in the new font, so a narrow crop cuts off the leading digits
        cap = mssScreenshot(self.robloxWindow.mx+(self.robloxWindow.mw//2-275), self.robloxWindow.my+self.robloxWindow.yOffset+5, 245, 36)
        # the same picture at another size usually reads right
        first = self._readHoneyNumber(cap)
        if first:
            return first
        second = self._readHoneyNumber(cap.resize((cap.width*2, cap.height*2), Image.BICUBIC))
        return first if second is None else second

    @staticmethod
    def _readHoneyNumber(cap):
        """The honey number in the picture, or None when it can't be read or a comma group is short of digits.
        macOS can read the last digit as letters ("5,038,974,954,12îš"), which made the number ten times too small."""
        try:
            honeyText = ReportMixin._readHoneyText(cap)
            if honeyText and not ReportMixin._hasEveryComma(honeyText):
                # the black outline around the digits can make a comma read as one ("349,315" as "3495315")
                clean = ReportMixin._readHoneyText(ReportMixin._withoutOutline(cap))
                if "," in clean and ReportMixin._hasEveryComma(clean) and ReportMixin._dropsOnlyCommas(honeyText, clean):
                    honeyText = clean
            # some text readers miss commas, so a group can also hold six or more digits
            if honeyText and all(group and len(group) % 3 == 0 for group in honeyText.split(",")[1:]):
                return int(honeyText.replace(",", ""))
        except Exception:
            pass
        return None

    @staticmethod
    def _hasEveryComma(honeyText):
        digits = honeyText.replace(",", "")
        return bool(digits) and f"{int(digits):,}" == honeyText

    @staticmethod
    def _dropsOnlyCommas(honeyText, clean):
        """Whether clean is honeyText with only its comma misreads undone. A missing comma may have been read as a 5,
        and a comma that was read can have a stray digit beside it. Any other difference is another misread, such as
        a popup over the number."""
        return re.fullmatch(clean.replace(",", r"(?:,\d?|\d,|5)?"), honeyText) is not None

    @staticmethod
    def _withoutOutline(cap):
        """The picture's yellow text in black on white, which leaves out the black outline around it."""
        red, green, blue = np.moveaxis(np.asarray(cap.convert("RGB"), dtype=np.int16), 2, 0)
        yellow = np.clip((np.minimum(red, green) - blue - 20) * 3, 0, 255)
        return Image.fromarray((255 - yellow).astype(np.uint8)).convert("RGB")

    @staticmethod
    def _readHoneyText(cap):
        """The digits and commas of the honey number in the picture."""
        boxes = []
        for corners, (text, *_) in ocr.ocrFunc(cap) or []:
            xs, ys = zip(*corners)
            boxes.append((min(ys), max(ys), min(xs), max(xs), text))
        lines = []
        for box in sorted(boxes, key=lambda box: box[0]):
            if lines and box[0] - lines[-1][0][0] < (lines[-1][0][1] - lines[-1][0][0]) * 0.4:
                lines[-1].append(box)
            else:
                lines.append([box])
        result = ""
        for line in lines:
            previous = None
            for top, bottom, left, right, text in sorted(line, key=lambda box: box[2]):
                # the reader can box the end of a number twice
                if previous and left >= previous[2] and right < previous[3] + (previous[1] - previous[0]) / 4:
                    continue
                # one number can be split over two boxes that touch, while the rate is further off
                split = previous and any(c.isdigit() for c in previous[4]) and left - previous[3] < (previous[1] - previous[0]) / 4
                if result and not split:
                    result += " "
                result += text
                previous = (top, bottom, left, right, text)
        # the read stops at the first gap after the number, so a rate box ("(+533,110/sec)") that lost its "(+"
        # cannot have its digits glued on
        honeyText = ""
        for i in result:
            if i == "(" or i == "+" or i == "/" or (i.isspace() and honeyText):
                break
            elif i.isdigit() or (i == "," and honeyText):
                honeyText += i
        return honeyText

    def getAgreedHoney(self):
        """Honey that two reads in a row agree on, which can be 0, or None without agreement in four reads."""
        last = None
        for _ in range(4):
            honey = self.readHoney()
            if None not in (honey, last) and abs(honey - last) <= honey * 0.005:
                return honey
            if is_stopped():
                return None
            last = honey
        return None

    def getSettledHoney(self, agreedOnly=False):
        """Honey that two reads in a row agree on, so one misread digit is not recorded. Without agreement in
        four reads it is the last one that worked. Two failed reads in a row or a stopped macro end it early.
        With agreedOnly it is 0 when no two reads agreed."""
        last = 0
        failed = False
        for _ in range(4):
            honey = self.getHoney()
            if honey and abs(honey - last) <= honey * 0.005:
                return honey
            if is_stopped() or (failed and not honey):
                return 0 if agreedOnly else honey or last
            failed = not honey
            last = honey or last
        return 0 if agreedOnly else last

    def hourlyReportBackgroundOnce(self):
        from modules.screen import virtual_display
        try:
            sample = datetime.now()
            currMin = sample.minute
            currSec = sample.second

            #check if its time to send hourly report. A pause can cover the start of the hour, so compare hours, not minutes
            hour = hourStart(time.time())
            stats = self.hourlyReport.hourlyReportStats
            if not stats["start_time"]:
                # the session is still starting, so the hour before has nothing to report
                self.hourlyReport.reportHour = hour
            elif hour != self.hourlyReport.reportHour and time.time() - self.lastHourlyReport > 120:
                # mark first so a failing report is not retried every second
                self.lastHourlyReport = time.time()
                endedHour = self.hourlyReport.reportHour
                lastHoney = 0
                try:
                    itemSnapshot = self.itemMonitor.get_snapshot() if self.setdat.get("item_monitor", True) else None
                    hourlyReportData = self.hourlyReport.generateHourlyReport(self.setdat, hourStart=endedHour)
                    if any(self.hourlyReport.hourlyReportStats["honey_per_min"]):
                        lastHoney = hourlyReportData["current_honey"]
                    self.logger.hourlyReport("Hourly Report", "", "purple", fields=getattr(self.hourlyReport, "lastEmbedFields", None))
                    hourHoney = max(0, hourlyReportData["honey_per_min"][-1] - hourlyReportData["honey_per_min"][0])
                    app_log.tell("Hourly report", f"{millify(hourHoney)} honey this hour", "purple")

                    if itemSnapshot and itemSnapshot.get("collected_items"):
                        try:
                            from modules.reports.item_monitor import generate_item_report
                            path, fields = generate_item_report({**itemSnapshot, "hour_start": endedHour}, self.setdat, report_type="hourly")
                            if path:
                                self.logger.itemReport("Item Monitor", "", "purple", fields=fields, imagePath=path)
                        except Exception:
                            self.logger.webhook("Item Monitor Error", traceback.format_exc(), "red", ping_category="ping_critical_errors",
                                                appLog=("Item Monitor report", f"It could not be made. The macro keeps running. The reason is in {app_log.detailsPlace()}."))

                    from modules.reports.interactive import archiveHour
                    archiveHour(self.hourlyReport, self.setdat, endedHour)

                    #add to history
                    try:
                        history = settingsManager.loadUserLiteral("hourly_report_history.txt")
                    except (SyntaxError, ValueError):
                        history = []
                    if not isinstance(history, list):
                        history = []

                    historyObj = {
                        "endHour": datetime.now().hour,
                        "date": str(datetime.today().date()),
                        "honey": hourlyReportData["honey_per_min"][-1] - hourlyReportData["honey_per_min"][0]
                    }
                    #max 5 objs
                    if len(history) > 4:
                        history.pop(-1)
                    history.insert(0,historyObj)

                    settingsManager.saveUserLiteral("hourly_report_history.txt", history)
                finally:
                    #reset stats even if the report failed, so this hour's data is not carried forward
                    self.hourlyReport.reportHour = hour
                    self.hourlyReport.resetHourlyStats()
                    self.itemMonitor.reset_hourly()
                    # the next hour starts from this reading, or the honey made before its first one is in no hour
                    if lastHoney:
                        self.hourlyReport.hourlyReportStats["honey_per_min"].append(lastHoney)

            if virtual_display.active():
                try:
                    if self.status.value == "rejoining" or not virtual_display.state().get("window_ready"):
                        return
                except virtual_display.DisplayError:
                    return

            #Hourly report
            if self.status.value != "rejoining":
                #instead of using time.sleep, we want to run the code at the start of the min
                if currMin != self.prevMin:
                    honey = self.getSettledHoney()
                    terminal.debug(f"Honey reads: {honey}")
                    backpack = self.getBackpack()

                    self.prevMin = currMin
                    self.hourlyReport.recordHourSlot(hourStart(sample.timestamp()), 60, currMin)
                    self.hourlyReport.addHourlyStat("honey_per_min", honey, save=False)
                    self.hourlyReport.addHourlyStat("backpack_per_min", backpack)
                    if currMin in (15, 30, 45):
                        progress = self.hourlyReport.sessionProgress()
                        if progress:
                            app_log.tell("Progress", progress, "purple")

            # Item monitor: loot toast detection. The sticker ping reads the same pop-ups, so it runs for either setting
            counting = self.setdat.get("item_monitor", True)
            pinging = self.setdat.get("ping_sticker_pickup", False)
            if (
                (counting or pinging)
                and self.status.value != "rejoining"
                and currSec != getattr(self, "prevItemMonitorSec", -1)
            ):
                self.prevItemMonitorSec = currSec

                def atCapture():
                    # A pick-up while paused is the player's own, and there is no point reading what can't be sent
                    ping = (pinging and getattr(self, "isGathering", False) and not is_paused() and not is_stopped()
                            and self.logger.can_send("Sticker Picked Up", "ping_sticker_pickup"))
                    return counting, self.location if ping else None

                try:
                    self.itemMonitor.detect_once(atCapture)
                    if counting:
                        self.hourlyReport.itemMonitorSnapshot = self.itemMonitor.get_snapshot()
                    self.sendStickerPings()
                except Exception:
                    pass

            if self.status.value != "rejoining" and not currSec%6 and currSec != self.prevSec:
                i = (60*currMin + currSec)//6
                uptimeBuffsColors = self.hourlyReport.uptimeBuffsColors
                uptimeBuffsColorVariations = getattr(self.hourlyReport, "uptimeBuffsColorVariations", {})
                uptimeBearBuffs = self.hourlyReport.uptimeBearBuffs
                monitoredBuffs = set(self.hourlyReport.configuredUptimeBuffDataKeys(self.setdat))
                selectedUptimeRows = set(self.hourlyReport.configuredUptimeBuffs)
                monitoredFieldBoosts = [key for key in FIELD_BOOST_BUFFS if key in monitoredBuffs]
                buffBand = None
                buffTopLogical = self.robloxWindow.yOffset + 33
                if monitoredFieldBoosts and buffTopLogical >= 0:
                    unionHeight = max(BUFF_BAND_HEIGHT, buffTopLogical + 45)
                    unionRaw = mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my, self.robloxWindow.mw, unionHeight)
                    # The game can be on a different display from the primary used for self.multi.
                    scale = int(unionRaw.shape[0] // unionHeight)
                    if scale in (1, 2) and unionRaw.shape[:2] == (unionHeight * scale, self.robloxWindow.mw * scale):
                        unionBGR = cv2.cvtColor(unionRaw, cv2.COLOR_BGRA2BGR)
                        buffStart = int(buffTopLogical * scale)
                        buffEnd = buffStart + 45 * scale
                        buffBand = unionBGR[:BUFF_BAND_HEIGHT * scale]
                        rawScreen = unionRaw[buffStart:buffEnd]
                        screen = unionBGR[buffStart:buffEnd]
                if buffBand is None:
                    rawScreen = self.buffDetector.screenshotBuffArea()
                    screen = cv2.cvtColor(rawScreen, cv2.COLOR_BGRA2BGR)
                # The hive and the field behind the bar have the same colours as some buffs
                barWidth = self.buffDetector.buffBarWidth(screen)
                rawScreen, screen = rawScreen.copy(), screen.copy()
                rawScreen[:, barWidth:] = 0
                screen[:, barWidth:] = 0

                sampleValues = {}
                def parseOcrBuffValue(value, default=1):
                    try:
                        parsed = float(value)
                        return parsed if parsed > 0 else default
                    except (TypeError, ValueError):
                        return default

                if "baby_love" in monitoredBuffs:
                    j = "baby_love"
                    if self.buffDetector.detectBuffColorInImage(screen, uptimeBuffsColors[j][0], uptimeBuffsColors[j][1], y1=30*self.multi, variation=uptimeBuffsColorVariations.get(j, 0), searchDirection=7):
                        sampleValues[j] = 1

                if "bear" in monitoredBuffs:
                    bearBuffRes = [int(x) for x in self.buffDetector.getBuffsWithImage(uptimeBearBuffs, screen=screen, threshold=0.78)]
                    if any(bearBuffRes):
                        sampleValues["bear"] = 1

                # Their colours also match the hive and the field, so these are found by their icons.
                iconBuffs = {key: ["top", True, True] for key in ICON_UPTIME_BUFFS if key in selectedUptimeRows}
                if iconBuffs:
                    for j, value in zip(iconBuffs, self.buffDetector.getBuffsWithImage(iconBuffs, screen=rawScreen)):
                        value = parseOcrBuffValue(value, default=0)
                        if value:
                            sampleValues[j] = min(BUFF_RENDER_CONFIG[j][1], value)

                for j in [key for key in selectedUptimeRows if key in uptimeBuffsColors and key not in {"baby_love", "haste", "melody", "boost", "bear", *ICON_UPTIME_BUFFS, *TILE_FILL_COLORS}]:
                    res = self.buffDetector.detectBuffColorInImage(screen, uptimeBuffsColors[j][0], uptimeBuffsColors[j][1], y1=30*self.multi, y2=50*self.multi, variation=uptimeBuffsColorVariations.get(j, 0), searchDirection=7)
                    if not res and j == "popstar":
                        res = self.buffDetector.findDrainedPopStar(screen, barWidth=barWidth)
                    if not res and j == "blessing":
                        # The drained yellow is darker. Confirm the blue balloon above it.
                        candidate = self.buffDetector.detectBuffColorInImage(screen, 0xb6bd2a, (12, 2), y1=30*self.multi, variation=6)
                        if candidate:
                            x = candidate[0]
                            if self.buffDetector.detectBuffColorInImage(screen, 0x3052e3, (4, 3), x, 0, x+38*self.multi, 30*self.multi, variation=8):
                                res = candidate
                    if not res and j == "blessing" and self.robloxWindow.display_type == "built-in":
                        # The tile is see-through, so scenery can shift both colours; the icon's shape stays the same.
                        iconX = self.buffDetector.findBlessingIcon(screen)
                        if iconX is not None:
                            res = (iconX, 0, 38, screen.shape[0])
                    if res and j == "balloon_aura" and self.buffDetector.balloonAuraShare(screen, res[0] + res[2] // 2) < 0.04:
                        continue
                    if res:
                        chartType = BUFF_RENDER_CONFIG.get(j, ("binary",))[0]
                        if chartType == "binary":
                            sampleValues[j] = 1
                        elif j == "blessing":
                            sampleValues[j] = min(100, parseOcrBuffValue(
                                self.buffDetector.getBuffQuantityFromDetectedRect(screen, res, buff=j)
                            ))
                        else:
                            sampleValues[j] = parseOcrBuffValue(
                                self.buffDetector.getBuffQuantityFromDetectedRect(screen, res, buff=j)
                            )

                for j in [key for key in selectedUptimeRows if key in TILE_FILL_COLORS]:
                    if BUFF_RENDER_CONFIG[j][0] == "binary":
                        if self.buffDetector.findFillTile(screen, j, barWidth=barWidth):
                            sampleValues[j] = 1
                    else:
                        value = parseOcrBuffValue(self.buffDetector.getFillTileStacks(screen, j, barWidth=barWidth), default=0)
                        if value:
                            sampleValues[j] = value

                # A nearly drained Bloat can leave less than two rows of blue after shrinking.
                if "bloat" in selectedUptimeRows and "bloat" not in sampleValues and windows_scale.current() > 1:
                    value, = self.buffDetector.getBuffsWithImage({"bloat": ["top", True, True]}, screen=rawScreen)
                    if float(value) > 0:
                        sampleValues["bloat"] = float(value)

                readHasteByColour = "haste" in monitoredBuffs and windows_scale.current() == 1
                if "haste" in monitoredBuffs and not readHasteByColour:
                    # Resampling breaks the white strip and Melody has the same background.
                    # Use the same runner and stack detections as movement compensation.
                    haste = self.hasteCompensation
                    for left in haste.findHasteIcons(screen):
                        count = haste.readScaledCount(screen, left, maxCount=12)
                        sampleValues["haste"] = max(count, sampleValues.get("haste", 0))
                if readHasteByColour or "melody" in monitoredBuffs:
                    x = 0
                    for _ in range(3):
                        res = self.buffDetector.detectBuffColorInImage(screen, uptimeBuffsColors["haste"][0], uptimeBuffsColors["haste"][1],x, 30*self.multi, variation=uptimeBuffsColorVariations.get("haste", 0), searchDirection=6)
                        if not res:
                            break
                        x = res[0]
                        # Enlarged white Bomb Combo digits can span the width of a Haste bar.
                        bomb = self.buffDetector.findFillTile(screen, "bomb_combo", barWidth=barWidth) if 20*self.multi < res[2] < 38*self.multi else None
                        if bomb and bomb[0] <= x < bomb[0] + bomb[2]:
                            x = bomb[0] + bomb[2]
                            continue
                        if "melody" in monitoredBuffs and self.buffDetector.detectBuffColorInImage(screen, uptimeBuffsColors["melody"][0], uptimeBuffsColors["melody"][1], x+2*self.multi, 30*self.multi, x+34*self.multi, 40*self.multi, max(12, uptimeBuffsColorVariations.get("melody", 0))):
                            sampleValues["melody"] = 1
                        elif readHasteByColour:
                            # Coconut Haste has the same bar and no number, so keep the highest count
                            count = self.hasteCompensation.readHasteCount(
                                Image.fromarray(cv2.cvtColor(rawScreen, cv2.COLOR_BGRA2RGBA)), x
                            )
                            sampleValues["haste"] = max(count, sampleValues.get("haste", 0))
                        x += 44*self.multi

                if any(buff in monitoredBuffs for buff in ("blue_boost", "red_boost", "white_boost")):
                    x = screen.shape[1]
                    for _ in range(3):
                        res = self.buffDetector.detectBuffColorInImage(screen, uptimeBuffsColors["boost"][0], uptimeBuffsColors["boost"][1], y1=30*self.multi, x2=x, variation=uptimeBuffsColorVariations.get("boost", 0), searchDirection=7)
                        if not res:
                            break
                        x = res[0]+res[2]

                        if len(self.buffDetector.detectBuffColorInImage(screen, uptimeBuffsColors["red_boost"][0], uptimeBuffsColors["red_boost"][1], x-30*self.multi, 15*self.multi, x-4*self.multi, 34*self.multi, max(20, uptimeBuffsColorVariations.get("red_boost", 0)))):
                            buffType = "red_boost"
                        elif len(self.buffDetector.detectBuffColorInImage(screen, uptimeBuffsColors["blue_boost"][0], uptimeBuffsColors["blue_boost"][1], x-30*self.multi, 15*self.multi, x-4*self.multi, 34*self.multi, max(20, uptimeBuffsColorVariations.get("blue_boost", 0)))):
                            buffType = "blue_boost"
                        else:
                            buffType = "white_boost"

                        if buffType in monitoredBuffs:
                            if windows_scale.current() > 1:
                                # The green strip can be split by the number, but still ends at the right edge.
                                sampleValues[buffType] = self.hasteCompensation.readScaledCount(screen, x - BUFF_TILE_WIDTH, 16)
                            else:
                                x1 = max(0, int(x-25*self.multi))
                                y1 = int(15*self.multi)
                                y2 = int(50*self.multi)
                                buffImg = screen[y1:y2, x1: int(x)]
                                sampleValues[buffType] = parseOcrBuffValue(
                                    self.buffDetector.getBuffQuantityFromImgTight(buffImg)
                                )

                        x -= 40*self.multi
                
                # Field boost tiles: find each field's icon in the buff band, then read the stack count on that tile.
                # A tile with no number is one stack.
                if monitoredFieldBoosts:
                    band = buffBand if buffBand is not None else captureRegionBGR(self.robloxWindow.mx, self.robloxWindow.my, self.robloxWindow.mw, BUFF_BAND_HEIGHT)
                    if barWidth:
                        stripScale = self.buffDetector._stripScale(screen) if hasattr(self.buffDetector, "_stripScale") else max(1, screen.shape[0] // 45)
                        bandScale = max(1, band.shape[0] // BUFF_BAND_HEIGHT)
                        scaledBarWidth = int(barWidth * bandScale / stripScale) if bandScale != stripScale else barWidth
                        maxBandWidth = scaledBarWidth + BUFF_TILE_WIDTH * bandScale
                        if maxBandWidth < band.shape[1]:
                            band = band[:, :maxBandWidth]
                    for key in monitoredFieldBoosts:
                        tile = locateMaskedImage(fieldBoostIcon(key), band, [s*self.multi for s in FIELD_BOOST_ICON_SCALES], FIELD_BOOST_ICON_MAX_DIFF)
                        if tile:
                            x, y, w, h = tile
                            if windows_scale.current() > 1:
                                sampleValues[key] = self.hasteCompensation.readScaledCount(screen, x + w // 2 - BUFF_TILE_WIDTH // 2, 5)
                            else:
                                sampleValues[key] = parseOcrBuffValue(
                                    self.buffDetector.getBuffQuantityFromImgTight(band[y:y+h, max(0, x+w-25*self.multi):x+w])
                                )

                self.prevSec = currSec

                isGathering = "gather_" in self.status.value
                self.hourlyReport.recordUptimeSample(i, sampleValues, isGathering=isGathering, monitoredBuffs=monitoredBuffs)
                self.hourlyReport.recordHourSlot(hourStart(sample.timestamp()), 600, i)
                self.hourlyReport.saveHourlyReportData()
        except virtual_display.DisplayError:
            # The macro's display-error handler reports the failure and stops input.
            return
        except Exception:
            self.logger.webhook("Hourly Report Error", traceback.format_exc(), "red", ping_category="ping_critical_errors",
                                appLog=("Hourly report", f"It could not be made. The macro keeps running. The reason is in {app_log.detailsPlace()}."))

    def sendStickerPings(self):
        for name, amount, field in self.itemMonitor.take_stickers():
            count = f" (x{amount})" if amount > 1 else ""
            desc = f"{name}{count} while gathering in {str(field).title()}"
            # One failure must not lose the other stickers. A failed screenshot still sends the text.
            for screenshot in ("screen", None):
                try:
                    self.logger.webhook("Sticker Picked Up", desc, "purple", screenshot, ping_category="ping_sticker_pickup")
                    break
                except Exception:
                    terminal.warn(f"Sticker ping failed for {name}:\n{traceback.format_exc()}")

    def hourlyReportBackground(self):
        while True:
            self.hourlyReportBackgroundOnce()
            # Stop ends this process within a second, so write what is waiting now
            if is_stopped():
                statistics.flush()
            else:
                statistics.flushDue()
            time.sleep(1)
