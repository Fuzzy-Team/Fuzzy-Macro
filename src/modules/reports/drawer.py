"""Draw hourly, final, and item monitor report images."""
import time
from PIL import Image, ImageDraw, ImageFont
from datetime import datetime, timedelta
from modules.misc.formatting import formatHMS, millify
from modules.misc.settingsManager import getCurrentProfile, getMacroVersion, loadUserLiteral
from modules.reports.buffs import (
    BUFF_RENDER_CONFIG,
    DEFAULT_HOURLY_BUFFS,
    DEFAULT_UPTIME_BUFFS,
    HOURLY_BUFF_ASSETS,
    MAX_HOURLY_BUFF_OPTIONS,
    MAX_UPTIME_BUFF_OPTIONS,
    normalizeHourlyBuffSelection,
    uptimeChartMax,
)
from modules.reports.card_layout import CardLayoutMixin
from modules.reports.theme import DEFAULT_THEME, THEMES


# Static report icons, decoded and resized once per (path, size). Reports redraw the
# same handful of assets every time, so this keeps Pillow from re-decoding them.
_ICON_CACHE = {}


def _loadIcon(path, size, resample=None):
    key = (path, size, resample)
    if key not in _ICON_CACHE:
        try:
            _ICON_CACHE[key] = Image.open(path).convert("RGBA").resize(size, resample)
        except FileNotFoundError:
            _ICON_CACHE[key] = None
    icon = _ICON_CACHE[key]
    return icon.copy() if icon is not None else None


class HourlyReportDrawer(CardLayoutMixin):
    nectarNames = ["comforting", "motivating", "satisfying", "refreshing", "invigorating"]
    # position of each nectar (in display order) in the nectar levels the buff detector reads
    nectarOrder = [0, 2, 4, 3, 1]
    nectarColors = [(126, 158, 179), (147, 125, 179), (179, 152, 167), (120, 179, 117), (179, 89, 81)]

    def __init__(self, time_format=24, theme=DEFAULT_THEME, cardLayout=True):
        self.cardLayout = cardLayout
        t = THEMES.get(theme, THEMES[DEFAULT_THEME])
        self.backgroundColor = t["bg"]
        self.sideBarBackground = t["sidebar_bg"]
        self.cardBackground = t["card_bg"]
        self.bodyColor = t["text_primary"]
        self.subtleColor = t["text_secondary"]
        self.gridColor = t["grid"]
        self.gatherColor = t["gather"]
        self.convertColor = t["convert"]
        self.otherColor = t["other"]
        self.honeyColor = t["honey"]
        self.accentColor = t["accent"]
        self.accentColorDim = tuple(max(0, int(c * 0.35)) for c in self.accentColor)
        self.baseBackgroundColor = t["canvas"]
        self.panelColor     = t["panel"]
        self.panelOutline   = t["panel_outline"]
        self.graphBgColor   = t["graph_bg"]
        self.graphGridColor = t["graph_grid"]
        self.graphTickColor = t["graph_tick"]
        self.itemCardColor = t["item_card"]
        self.itemCardTopColor = t["item_card_top"]

        # initial width; each layout sets its own canvas size (card layout sizes the height to its content up front)
        self.canvasW = 5800
        self.sidebarWidth = 1650
        self.leftPadding = 150
        self.sidebarPadding = 110
        self.availableSpace = self.canvasW - self.sidebarWidth - self.leftPadding*2
        self.time_format = time_format
        self.hour = datetime.now().hour
        if self.hour == 0:
            self.hour = 23
        else:
            self.hour -= 1
        self.assetPath = "hourly_report/assets"
        #planter and nectar icons are the web app's copies
        self.iconPath = "webapp/assets/icons"
        self.canvas = None
        self.draw = None

    def normalizeUptimeBuffList(self, buffList):
        seen = set()
        normalized = []
        for buff in buffList or []:
            key = str(buff).strip().lower().replace(" ", "_")
            if key in BUFF_RENDER_CONFIG and key not in seen:
                normalized.append(key)
                seen.add(key)
            if len(normalized) >= MAX_UPTIME_BUFF_OPTIONS:
                break
        return normalized or DEFAULT_UPTIME_BUFFS[:MAX_UPTIME_BUFF_OPTIONS]

    def _fitText(self, text, maxWidth, weight="semibold", size=60, minSize=28):
        size = int(size)
        while size > minSize:
            font = self.getFont(weight, size)
            bbox = self.draw.textbbox((0, 0), str(text), font=font)
            if bbox[2] - bbox[0] <= maxWidth:
                return font
            size -= 4
        return self.getFont(weight, minSize)

    def _drawPanelTitle(self, box, title, titleSize=64):
        x, y, w, _ = box
        font = self.getFont("bold", titleSize)
        bbox = self.draw.textbbox((0, 0), title, font=font)
        self.draw.text((x + (w - (bbox[2] - bbox[0])) / 2, y + 16), title, font=font, fill=self.bodyColor)

    def _drawPanel(self, box, title=None, titleSize=64):
        x, y, w, h = box
        self.draw.rounded_rectangle((x, y, x + w, y + h), radius=20, fill=self.panelColor, outline=self.panelOutline, width=10)
        if title:
            self._drawPanelTitle(box, title, titleSize)

    def _compositeRGBA(self, overlay, box):
        """Alpha-composite an RGBA overlay onto the canvas at `box` (x0, y0, x1, y1).

        Pillow's ImageDraw writes alpha into destination pixels instead of blending,
        so translucent fills must be drawn on a temp layer and composited here.
        Otherwise the saved PNG keeps partial alpha and Discord (etc.) blends the
        report against its own background — the muddy grey chart look.
        """
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return
        if overlay.mode != "RGBA":
            overlay = overlay.convert("RGBA")
        if self.canvas.mode == "RGBA":
            # Composite onto the canvas region directly instead of copying it out and back.
            self.canvas.alpha_composite(overlay, (x0, y0))
            return
        region = self.canvas.crop((x0, y0, x1, y1))
        if region.mode != "RGBA":
            region = region.convert("RGBA")
        self.canvas.paste(Image.alpha_composite(region, overlay), (x0, y0))

    def _drawGraphGrid(self, graph, xTicks=6, yTicks=4, timelineTicks=True):
        x, y, w, h = graph
        # Opaque fill — ImageDraw alpha would punch holes through the panel.
        self.draw.rectangle((x - 60, y, x + w + 60, y + h), fill=self.graphBgColor)
        for i in range(xTicks + 1):
            gx = x + w * i / xTicks
            self.draw.line((gx, y, gx, y + h), fill=self.graphGridColor, width=3)
        for i in range(1, yTicks):
            gy = y + h * i / yTicks
            self.draw.line((x - 60, gy, x + w + 60, gy), fill=self.graphGridColor, width=3)
        if timelineTicks:
            for i in range(61):
                gx = x + w * i / 60
                tick = 45 if i % 10 == 0 else 25
                self.draw.line((gx, y + h + 20, gx, y + h + 20 + tick), fill=self.graphTickColor, width=3)

    def _hourBase(self):
        now = datetime.now()
        # a report sent in the first minute of an hour covers the hour that just ended
        if now.minute == 0:
            now -= timedelta(hours=1)
        return now.replace(minute=0, second=0, microsecond=0)

    def _timeLabels(self, count=7):
        labels = []
        base = self._hourBase()
        for i in range(count):
            minute = i * 10
            t = base.replace(hour=(base.hour + (minute // 60)) % 24, minute=minute % 60)
            if self.time_format == 12:
                labels.append(t.strftime("%I:%M %p"))
            else:
                labels.append(t.strftime("%H:%M"))
        return labels

    def _elapsedTimeLabels(self, duration, count=7):
        duration = max(0, int(duration or 0))
        labels = []
        for i in range(count):
            seconds = round(duration * i / max(count - 1, 1))
            if duration >= 3600:
                labels.append(formatHMS(seconds))
            else:
                labels.append(f"{seconds // 60:02d}:{seconds % 60:02d}")
        return labels

    def _drawTimeLabels(self, graph, y, labels=None):
        x, _, w, _ = graph
        font = self.getFont("bold", 44)
        labels = labels or self._timeLabels()
        for i, label in enumerate(labels):
            bbox = self.draw.textbbox((0, 0), label, font=font)
            self.draw.text((x + w * i / max(len(labels) - 1, 1) - (bbox[2] - bbox[0]) / 2, y), label, font=font, fill=self.bodyColor)

    def _drawAreaSeries(self, graph, data, color, maxY=None, minY=0, width=6, alpha=115, smooth=False):
        x, y, w, h = graph
        values = [float(v or 0) for v in (data or [0])]
        if len(values) == 1:
            values = values * 2
        if maxY is None:
            maxY = max(max(values), minY + 1)
        maxY = max(maxY, minY + 1)
        interval = w / max(len(values) - 1, 1)
        pts = []
        for i, val in enumerate(values):
            val = max(minY, min(maxY, val))
            pts.append((x + i * interval, y + h - ((val - minY) / (maxY - minY)) * h))
        poly = [(x, y + h)] + pts + [(x + w, y + h)]
        fill = (*color[:3], alpha) if len(color) >= 3 else color
        # Composite translucent fill so gridlines show through without leaving
        # partial-alpha holes in the exported PNG.
        pad = max(2, int(width) + 2)
        x0 = max(0, int(min(p[0] for p in poly)) - pad)
        y0 = max(0, int(min(p[1] for p in poly)) - pad)
        x1 = min(self.canvas.size[0], int(max(p[0] for p in poly)) + pad + 1)
        y1 = min(self.canvas.size[1], int(max(p[1] for p in poly)) + pad + 1)
        if x1 > x0 and y1 > y0:
            overlay = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
            ImageDraw.Draw(overlay).polygon(
                [(px - x0, py - y0) for px, py in poly], fill=fill
            )
            self._compositeRGBA(overlay, (x0, y0, x1, y1))
        if len(pts) > 1:
            line_color = color[:3]
            if smooth:
                self.draw.line(pts, fill=line_color, width=width, joint="curve")
            else:
                self.draw.line(pts, fill=line_color, width=width)

    def _drawYAxisLabels(self, graph, values, fontSize=40, rightGap=120, maxWidth=None):
        x, y, _, h = graph
        for i, text in enumerate(values):
            if maxWidth:
                font = self._fitText(text, maxWidth, "bold", fontSize, 22)
            else:
                font = self.getFont("bold", fontSize)
            bbox = self.draw.textbbox((0, 0), text, font=font)
            self.draw.text((x - rightGap - (bbox[2] - bbox[0]), y + h * i / max(len(values) - 1, 1) - 28), text, font=font, fill=self.bodyColor)

    def _drawActivityCard(self, region, title, rows, honeyGraphData=None, honeyGraphLabels=None):
        self._drawPanel(region, title)
        x, y, w, h = region
        total = max(1, sum(max(0, r["seconds"]) for r in rows))
        angle = -90
        legendTop = y + (432 if title == "SESSION" else 348)
        pieSize = 280
        pieCenterY = legendTop + 110
        pieTop = pieCenterY - pieSize / 2
        pieLeft = x + 95
        pie = (pieLeft, pieTop, pieLeft + pieSize, pieTop + pieSize)
        for row in rows:
            extent = row["seconds"] / total * 360
            self.draw.pieslice(pie, angle, angle + extent, fill=row["color"])
            angle += extent
        font = self.getFont("bold", 48)
        for i, row in enumerate(rows):
            ly = legendTop + i * 88
            self.draw.rounded_rectangle((x + 650, ly, x + 694, ly + 44), radius=4, fill=row["color"])
            labelFont = self._fitText(row["label"], 200, "bold", 48, 34)
            bbox = self.draw.textbbox((0, 0), row["label"], font=labelFont)
            self.draw.text((x + 620 - (bbox[2] - bbox[0]), ly - 13), row["label"], font=labelFont, fill=self.bodyColor)
            self.draw.text((x + 735, ly - 13), formatHMS(row["seconds"]), font=font, fill=self.bodyColor)
            pct = f"{round(row['seconds'] / total * 100)}%"
            bbox = self.draw.textbbox((0, 0), pct, font=font)
            self.draw.text((x + w - 140 - (bbox[2] - bbox[0]), ly - 13), pct, font=font, fill=self.bodyColor)
        if honeyGraphData:
            graph = (x + 200, y + h - 560, w - 280, 480)
            self._drawGraphGrid(graph, xTicks=6, yTicks=4, timelineTicks=False)
            minY = min(honeyGraphData)
            maxY = max(max(honeyGraphData), minY + 1)
            span = maxY - minY
            labels = [millify(maxY - span * i / 4, "report") for i in range(5)]
            # The card leaves only 200px of gutter, so the default 120px inset let wide
            # labels ("850.00 M" is 134px) spill left across the card's border.
            self._drawYAxisLabels(graph, labels, 28, rightGap=40, maxWidth=140)
            self._drawAreaSeries(graph, honeyGraphData, self.gatherColor, maxY=maxY, minY=minY, alpha=120)
            if honeyGraphLabels:
                small = self.getFont("bold", 30)
                for i, label in enumerate(honeyGraphLabels):
                    bbox = self.draw.textbbox((0, 0), label, font=small)
                    self.draw.text((graph[0] + graph[2] * i / max(len(honeyGraphLabels) - 1, 1) - (bbox[2] - bbox[0]) / 2, graph[1] + graph[3] + 14), label, font=small, fill=self.bodyColor)

    def _currentBuffValue(self, values, key):
        data = values.get(key, []) if isinstance(values, dict) else []
        for val in reversed(data):
            if val:
                return val
        return 0

    def _hourlyBuffValue(self, key, hourlyBuffList, buffQuantity, uptimeBuffsValues):
        idx = hourlyBuffList.index(key) if key in hourlyBuffList else -1
        value = buffQuantity[idx] if 0 <= idx < len(buffQuantity) else 0
        # The detector returns the stack as text, and "0" (buff not found) is truthy as text.
        try:
            found = float(value) > 0
        except (TypeError, ValueError):
            found = False
        return value if found else self._currentBuffValue(uptimeBuffsValues, key)

    def _nectarLevels(self, nectarQuantity):
        return [int(nectarQuantity[i] if i < len(nectarQuantity) and nectarQuantity[i] else 0) for i in self.nectarOrder]

    def _activePlanters(self, planterData):
        """(planter, field, seconds until harvest) for each placed planter."""
        planters = []
        if planterData:
            for i, name in enumerate(planterData.get("planters", [])[:3]):
                if name:
                    fields = planterData.get("fields", [])
                    harvestTimes = planterData.get("harvestTimes", [])
                    planters.append((name, fields[i] if i < len(fields) else "", (harvestTimes[i] if i < len(harvestTimes) else 0) - time.time()))
        return planters

    def _sessionHoneySeries(self, sessionSource, startHoney, onlyValidHourlyHoney, sessionTime, timeLabels):
        """Session honey over time with its axis labels; this hour's honey when no session samples were saved."""
        raw = sessionSource.get("honey_per_min") or []
        if not raw:
            return onlyValidHourlyHoney or [0], timeLabels
        # Match the hourly/final pipeline: repair failed reads, cap OCR spikes,
        # then drop placeholder zeroes unless the whole series is flat.
        # FinalReport imports this module, so keep this import local.
        from modules.reports.final import FinalReport
        series = FinalReport._normalizeCumulativeHoneySeries(raw, baseline=startHoney or None)
        if len(set(series)) > 1:
            series = [value for value in series if value]
        return series or [0], self._elapsedTimeLabels(sessionTime)

    def _previousHourHoney(self):
        """Honey earned the hour before this report (history is newest first, saved after the report), or None."""
        try:
            return loadUserLiteral("hourly_report_history.txt")[0]["honey"]
        except (SyntaxError, ValueError, IndexError, KeyError, TypeError):
            return None

    def _activityRows(self, source, fallback=None):
        fallback = source if fallback is None else fallback
        get = lambda key: source.get(key, fallback.get(key, 0))
        return [
            {"label": "Gather", "seconds": get("gathering_time"), "color": self.gatherColor},
            {"label": "Convert", "seconds": get("converting_time"), "color": self.convertColor},
            {"label": "Other", "seconds": get("bug_run_time") + get("misc_time"), "color": self.otherColor},
        ]

    def _statsRows(self, hourlyReportStats, sessionSource, planterData):
        return {
            "bosses": sessionSource.get("total_bosses", sessionSource.get("bosses", hourlyReportStats.get("bosses", 0))),
            "bugs": sessionSource.get("total_bugs", sessionSource.get("bugs", hourlyReportStats.get("bugs", 0))),
            "vicious_bees": sessionSource.get("total_vicious_bees", sessionSource.get("vicious_bees", hourlyReportStats.get("vicious_bees", 0))),
            "quests_completed": sessionSource.get("total_quests", sessionSource.get("quests_completed", hourlyReportStats.get("quests_completed", 0))),
            "planters": len([p for p in planterData.get("planters", []) if p]) if planterData else 0,
            "disconnects": sessionSource.get("total_disconnects", sessionSource.get("disconnects", hourlyReportStats.get("disconnects", 0))),
        }

    def _drawLegacyBuffsCard(self, region, buffQuantity, hourlyBuffList, nectarQuantity, uptimeBuffsValues):
        self._drawPanel(region, "BUFFS")
        x, y, w, _ = region
        iconKeys = normalizeHourlyBuffSelection(hourlyBuffList)
        iconCount = max(1, min(MAX_HOURLY_BUFF_OPTIONS, len(iconKeys)))
        iconSize = 220
        for i, key in enumerate(iconKeys):
            iconX = x + 48 + i * ((w - 96 - iconSize) / max(iconCount - 1, 1))
            iconY = y + 124
            asset = HOURLY_BUFF_ASSETS.get(key, key + "_buff")
            img = _loadIcon(f"{self.assetPath}/{asset}.png", (iconSize, iconSize))
            if img is not None:
                self.canvas.paste(img, (int(iconX), iconY), img)
            value = self._hourlyBuffValue(key, iconKeys, buffQuantity, uptimeBuffsValues)
            txt = f"x{value}" if value else "x0"
            font = self.getFont("bold", 72)
            bbox = self.draw.textbbox((0, 0), txt, font=font, stroke_width=5)
            self.draw.text((iconX + iconSize - 10 - (bbox[2] - bbox[0]), iconY + int(iconSize * 0.6)), txt, font=font, fill=self.bodyColor, stroke_width=5, stroke_fill=(0, 0, 0))

        nectarLevels = self._nectarLevels(nectarQuantity)
        for i, name in enumerate(self.nectarNames):
            value = nectarLevels[i]
            cx = int(x + 150 + i * ((w - 100 - 200) / 4))
            cy = y + 510
            color = self.nectarColors[i]
            self.draw.arc((cx - 100, cy - 100, cx + 100, cy + 100), -90, -90 + value / 100 * 360, fill=color, width=32)
            self.draw.arc((cx - 100, cy - 100, cx + 100, cy + 100), -90 + value / 100 * 360, 270, fill=tuple(int(c * .3) for c in color), width=32)
            font = self.getFont("bold", 54)
            pct = f"{value}%"
            bbox = self.draw.textbbox((0, 0), pct, font=font)
            self.draw.text((cx - (bbox[2] - bbox[0]) / 2, cy - 28), pct, font=font, fill=color)
            label = name[:3].upper()
            labelFont = self.getFont("bold", 48)
            bbox = self.draw.textbbox((0, 0), label, font=labelFont)
            self.draw.text((cx - (bbox[2] - bbox[0]) / 2, y + 630), label, font=labelFont, fill=color)

    def _drawLegacyPlantersCard(self, region, planterData):
        self._drawPanel(region, "PLANTERS")
        x, y, w, _ = region
        names, fields, times = ([list(col) for col in zip(*self._activePlanters(planterData))] or [[], [], []])
        if not names:
            names, fields, times = ["unknown", "unknown", "unknown"], ["None", "None", "None"], [0, 0, 0]
        slot = w / 3
        for i, name in enumerate(names[:3]):
            cx = x + slot * i + slot / 2
            asset = name.replace(" ", "_") + "_planter"
            img = _loadIcon(f"{self.iconPath}/{asset}.png", (220, 220))
            if img is not None:
                self.canvas.paste(img, (int(cx - 110), y + 110), img)
            field = str(fields[i]).title()
            font = self._fitText(field, slot - 60, "bold", 52, 34)
            bbox = self.draw.textbbox((0, 0), field, font=font)
            self.draw.text((cx - (bbox[2] - bbox[0]) / 2, y + 340), field, font=font, fill=self.bodyColor)
            duration = "Ready" if times[i] <= 0 else self.displayTime(times[i], ["h", "m"])
            font = self._fitText(duration, slot - 60, "bold", 46, 32)
            bbox = self.draw.textbbox((0, 0), duration, font=font)
            self.draw.text((cx - (bbox[2] - bbox[0]) / 2, y + 406), duration, font=font, fill=(230, 230, 230))

    def _drawLegacyStatsCard(self, region, statsRows):
        self._drawPanel(region, "STATS")
        x, y, w, _ = region
        rows = [
            ("Total Boss Kills", statsRows.get("bosses", 0)),
            ("Total Vic Kills", statsRows.get("vicious_bees", 0)),
            ("Total Bug Kills", statsRows.get("bugs", 0)),
            ("Total Planters", statsRows.get("planters", 0)),
            ("Quests Done", statsRows.get("quests_completed", 0)),
            ("Disconnects", statsRows.get("disconnects", 0)),
        ]
        rowFont = self.getFont("bold", 60)
        y2 = y + 122
        for label, value in rows:
            self.draw.text((x + 170, y2), label, font=rowFont, fill=self.bodyColor)
            self.draw.text((x + w // 2 + 130, y2), str(int(value or 0)), font=rowFont, fill=self.bodyColor)
            self.draw.rounded_rectangle((x + w // 2 + 470, y2 + 36, x + w // 2 + 520, y2 + 48), radius=6, fill=(102, 102, 102))
            y2 += 78

    def _drawLegacyInfoCard(self, region, reportTitle, sessionTime):
        self._drawPanel(region)
        x, y, w, _ = region
        cx = x + w / 2
        try:
            versionText = f"v{getMacroVersion()}"
        except Exception:
            versionText = "version"
        try:
            profileText = getCurrentProfile()
        except Exception:
            profileText = "unknown"
        lines = [
            (reportTitle, (255, 218, 61), 56),
            (f"Fuzzy Macro - {versionText}", (255, 255, 255), 56),
            (f"Runtime: {formatHMS(sessionTime)}", (79, 223, 38), 56),
            (f"Profile: {profileText}", self.accentColor, 56),
            ("Made by Logan :)", (4, 180, 228), 56),
        ]
        yy = y + 34
        for text, color, size in lines:
            font = self._fitText(text, w - 140, "bold", size, 34)
            bbox = self.draw.textbbox((0, 0), text, font=font)
            self.draw.text((cx - (bbox[2] - bbox[0]) / 2, yy), text, font=font, fill=color)
            yy += 74

    def _drawUptimeRows(self, region, uptimeBuffList, uptimeBuffsValues, buffGatherIntervals, reportKind, timeLabels=None):
        self._drawPanel(region, "BUFF UPTIME")
        x, y, w, h = region
        graphX = x + 320
        graphW = 3600
        top = y + 135
        bottomSpace = 130
        rowH = max(95, (h - 235 - bottomSpace) / max(len(uptimeBuffList), 1))
        for idx, key in enumerate(uptimeBuffList):
            cfg = BUFF_RENDER_CONFIG[key]
            chartType, _, colorInfo, asset = cfg
            dataKeys = [dataKey for dataKey, _ in colorInfo] if chartType == "multi" else [key]
            maxY = uptimeChartMax(key, [uptimeBuffsValues.get(dataKey) for dataKey in dataKeys])
            gy = int(top + idx * rowH)
            gh = int(rowH - 8)
            graph = (graphX, gy, graphW, gh)
            self._drawGraphGrid(graph, xTicks=6, yTicks=2, timelineTicks=False)
            img = _loadIcon(f"{self.assetPath}/{asset}.png", (110, 110))
            if img is not None:
                self.canvas.paste(img, (x + 75, gy + max(0, (gh - 110) // 2)), img)
            labelFont = self.getFont("bold", 36 if len(uptimeBuffList) > 12 else 44)
            if chartType == "multi":
                colors = colorInfo
                for dataKey, rgb in colors:
                    data = uptimeBuffsValues.get(dataKey, [0] * 600)
                    self._drawAreaSeries(graph, data, rgb, maxY=maxY, width=4, alpha=80)
            else:
                rgb = colorInfo
                data = uptimeBuffsValues.get(key, [0] * 600)
                self._drawAreaSeries(graph, data, rgb, maxY=maxY, width=4, alpha=115)
            label = f"x0-{maxY}" if chartType != "binary" else "x0-1"
            self.draw.text((x + 74, gy + gh - 38), label, font=labelFont, fill=self.bodyColor)
        self._drawTimeLabels((graphX, top, graphW, h - 260), y + h - 85, timeLabels)

    def _drawStatMonitorReport(self, reportTitle, hourlyReportStats, sessionTime, honeyPerSec, sessionHoney,
                               honeyThisHour, onlyValidHourlyHoney, buffQuantity, nectarQuantity, planterData,
                               uptimeBuffsValues, buffGatherIntervals, configuredUptimeBuffs=None,
                               configuredHourlyBuffs=None, sessionStats=None, itemMonitorData=None):
        if self.cardLayout:
            return self._drawCardReport(reportTitle, hourlyReportStats, sessionTime, honeyPerSec, sessionHoney,
                                        honeyThisHour, onlyValidHourlyHoney, buffQuantity, nectarQuantity, planterData,
                                        uptimeBuffsValues, buffGatherIntervals, configuredUptimeBuffs,
                                        configuredHourlyBuffs, sessionStats)
        self.canvasW = 6000
        self.canvasSize = (6000, 5800)
        regions = {
            "honey/sec": (120, 120, 4080, 1080),
            "stats": (4320, 120, 1560, 5560),
            "backpack": (120, 1320, 4080, 1140),
            "buffs": (120, 2580, 4080, 3100),
        }
        statRegions = {
            "lasthour": (4420, 220, 1360, 1206),
            "session": (4420, 1626, 1360, 1289),
            "buffs": (4420, 3015, 1360, 720),
            "planters": (4420, 3835, 1360, 495),
            "stats": (4420, 4440, 1360, 620),
            "info": (4420, 5160, 1360, 420),
        }
        self.canvas = Image.new("RGBA", self.canvasSize, (*self.baseBackgroundColor, 255))
        try:
            self.draw = ImageDraw.Draw(self.canvas)
            # Each card draws its own panel background, so only the backdrop behind the
            # sidebar cards is painted here instead of layering the same panels twice.
            self._drawPanel(regions["stats"], None)
            timeLabels = self._elapsedTimeLabels(sessionTime) if reportTitle == "Session Report" else self._timeLabels()

            self._drawPanel(regions["honey/sec"], "HONEY/SEC")
            honeyGraph = (440, 250, 3600, 800)
            self._drawGraphGrid(honeyGraph, xTicks=6, yTicks=4)
            honeyData = honeyPerSec or [0]
            maxHoney = max(max(honeyData), 1)
            self._drawYAxisLabels(honeyGraph, [millify(maxHoney - maxHoney * i / 4, "report") for i in range(5)], 40)
            self._drawAreaSeries(honeyGraph, honeyData, (254, 202, 64), maxY=maxHoney, alpha=125)
            self._drawTimeLabels(honeyGraph, regions["honey/sec"][1] + regions["honey/sec"][3] - 85, timeLabels)

            self._drawPanel(regions["backpack"], "BACKPACK")
            backpackGraph = (440, 1450, 3600, 860)
            self._drawGraphGrid(backpackGraph, xTicks=6, yTicks=2)
            self._drawYAxisLabels(backpackGraph, ["100%", "50%", "0%"], 40)
            self._drawAreaSeries(backpackGraph, hourlyReportStats.get("backpack_per_min", [0]), (65, 255, 128), maxY=100, alpha=130)
            self._drawTimeLabels(backpackGraph, regions["backpack"][1] + regions["backpack"][3] - 85, timeLabels)

            uptimeList = self.normalizeUptimeBuffList(configuredUptimeBuffs)
            self._drawUptimeRows(regions["buffs"], uptimeList, uptimeBuffsValues, buffGatherIntervals, reportTitle, timeLabels)

            totalBreakdown = max(1, sessionTime)
            hourRows = self._activityRows(hourlyReportStats)
            sessionSource = sessionStats or {}
            sessionRows = self._activityRows(sessionSource, hourlyReportStats)
            startHoney = sessionSource["start_honey"] if "start_honey" in sessionSource else hourlyReportStats.get("start_honey", 0)
            sessionHoneyGraphData, sessionHoneyGraphLabels = self._sessionHoneySeries(sessionSource, startHoney, onlyValidHourlyHoney, sessionTime, timeLabels)

            firstCardTitle = "SESSION TOTAL" if reportTitle == "Session Report" else "LAST HOUR"
            self._drawActivityCard(statRegions["lasthour"], firstCardTitle, hourRows, honeyData, timeLabels)
            x, y, w, _ = statRegions["lasthour"]
            topFont = self.getFont("bold", 60)
            self.draw.text((x + 200, y + 96), "Honey Earned", font=topFont, fill=self.bodyColor)
            # The trend arrow starts at x+995, so a wide amount ("850.00 B" is 268px at size 60)
            # ran straight through it. Shrink only when the value actually needs the room.
            hourHoney = millify(honeyThisHour, "report")
            hourFont = self._fitText(hourHoney, 255, "bold", 60, 36)
            self.draw.text((x + 720, y + 96), hourHoney, font=hourFont, fill=self.bodyColor)
            # Compare with the hour before; history is newest first and this hour is saved after the report.
            previousHourHoney = self._previousHourHoney() if reportTitle != "Session Report" else None
            honeyUp = previousHourHoney is None or honeyThisHour >= previousHourHoney
            if honeyUp:
                self.draw.polygon([(x + 1020, y + 119), (x + 995, y + 161), (x + 1045, y + 161)], fill=(0, 255, 0))
            else:
                self.draw.polygon([(x + 995, y + 119), (x + 1045, y + 119), (x + 1020, y + 161)], fill=(255, 60, 60))
            avg = max(0, sessionHoney / (totalBreakdown / 3600)) if totalBreakdown else 0
            self.draw.text((x + 170, y + 180), "Hourly Average", font=topFont, fill=self.bodyColor)
            self.draw.text((x + 720, y + 180), millify(avg, "report"), font=topFont, fill=self.bodyColor)

            self._drawActivityCard(statRegions["session"], "SESSION", sessionRows, sessionHoneyGraphData, sessionHoneyGraphLabels)
            x, y, w, _ = statRegions["session"]
            currentHoney = onlyValidHourlyHoney[-1] if onlyValidHourlyHoney else 0
            sessionLines = [
                ("Starting Honey", millify(startHoney, "report")),
                ("Current Honey", millify(currentHoney, "report")),
                ("Session Honey", millify(sessionHoney, "report")),
                ("Session Time", formatHMS(sessionTime)),
            ]
            for i, (label, value) in enumerate(sessionLines):
                yy = y + 96 + i * 84
                self.draw.text((x + 210, yy), label, font=topFont, fill=self.bodyColor)
                self.draw.text((x + 720, yy), value, font=topFont, fill=self.bodyColor)

            hourlyBuffList = configuredHourlyBuffs if configuredHourlyBuffs is not None else DEFAULT_HOURLY_BUFFS
            self._drawLegacyBuffsCard(statRegions["buffs"], buffQuantity, hourlyBuffList, nectarQuantity, uptimeBuffsValues)
            self._drawLegacyPlantersCard(statRegions["planters"], planterData)
            self._drawLegacyStatsCard(statRegions["stats"], self._statsRows(hourlyReportStats, sessionSource, planterData))
            self._drawLegacyInfoCard(statRegions["info"], reportTitle, sessionTime)
        except BaseException:
            self.releaseCanvas()
            raise
        return self.canvas


    def displayTime(self, seconds, units = ['w','d','h','m','s']):
        intervals = (
            ('w', 604800),  # 60 * 60 * 24 * 7
            ('d', 86400),    # 60 * 60 * 24
            ('h', 3600),    # 60 * 60
            ('m', 60),
            ('s', 1),
        )
        result = []

        for name, count in intervals:
            if name not in units:
                continue
            value = seconds // count
            if value:
                seconds -= value * count
                value = int(value)
                if value < 10:
                    value = "0"+str(value)
                result.append("{}{}".format(value, name))
        if not result:
            return "0s"
        return ' '.join(result)
        
    def getFont(self, weight, fontSize):
        cache = self.__dict__.setdefault("_fontCache", {})
        key = (weight, fontSize)
        if key not in cache:
            fileWeight = {"bold": "Bold", "medium": "Medium", "semibold": "SemiBold"}[weight]
            cache[key] = ImageFont.truetype(f"hourly_report/Inter/static/Inter_18pt-{fileWeight}.ttf", fontSize)
        return cache[key]

    def drawHourlyReport(self, hourlyReportStats, sessionTime, honeyPerMin, sessionHoney, honeyThisHour, onlyValidHourlyHoney, buffQuantity, nectarQuantity, planterData, uptimeBuffsValues, buffGatherIntervals, enabled_fields=None, field_patterns=None, configuredUptimeBuffs=None, configuredHourlyBuffs=None, sessionStats=None):
        uptimeBuff_list = configuredUptimeBuffs if configuredUptimeBuffs is not None else DEFAULT_UPTIME_BUFFS
        hourlyBuff_list = configuredHourlyBuffs if configuredHourlyBuffs is not None else DEFAULT_HOURLY_BUFFS

        return self._drawStatMonitorReport(
            "Hourly Report", hourlyReportStats, sessionTime, honeyPerMin, sessionHoney,
            honeyThisHour, onlyValidHourlyHoney, buffQuantity, nectarQuantity, planterData,
            uptimeBuffsValues, buffGatherIntervals,
            configuredUptimeBuffs=uptimeBuff_list,
            configuredHourlyBuffs=hourlyBuff_list,
            sessionStats=sessionStats,
        )
