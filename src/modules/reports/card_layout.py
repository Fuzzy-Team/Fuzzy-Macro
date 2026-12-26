"""The card report layout: a big honey chart, a graph card for every buff and a stats sidebar."""
import math
from datetime import datetime
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from modules.misc.formatting import millify
from modules.misc.settingsManager import getCurrentProfile, getMacroVersion
from modules.reports.buffs import BUFF_LABELS, BUFF_RENDER_CONFIG, DEFAULT_HOURLY_BUFFS, HOURLY_BUFF_ASSETS, MAX_HOURLY_BUFF_OPTIONS, normalizeHourlyBuffSelection, uptimeChartMax

# Everything is laid out in units on a 1920-wide page and drawn SCALE pixels per unit.
SCALE = 3
PAGE_W = 1920
MARGIN = 24
GAP = 20
LEFT_W = 1360
CARD_W, CARD_H = 440, 256
# graph cards sit three to a row; two rows fit beside the sidebar, a third row grows the page
MAX_CARDS = 9
BASE_ROWS = 2
# the session split and honey graph under an hourly report's honey chart
SESSION_H = 200
SIDE_X = 1416
SIDE_W = 480
SIDE_TOP = 52
SIDE_BOTTOM = 40
SIDE_MAX_GAP = 90
BAD_COLOR = (240, 96, 88)
BACKPACK_RAMP = ((0.0, (58, 176, 74)), (0.6, (236, 190, 48)), (1.0, (218, 56, 46)))


@lru_cache(maxsize=96)
def _loadIcon(path, size):
    try:
        return Image.open(path).convert("RGBA").resize((size, size), Image.LANCZOS)
    except (FileNotFoundError, OSError):
        return None


def _mix(a, b, ratio):
    return tuple(int(round(x * (1 - ratio) + y * ratio)) for x, y in zip(a, b))


def _lighten(color):
    return _mix(color, (255, 255, 255), 0.35)


def _axisNumber(value):
    """Short axis label with three significant digits, like 88.2 M."""
    if value <= 0:
        return "0"
    idx = max(0, min(5, int(math.floor(math.log10(value) / 3))))
    scaled = value / 10 ** (3 * idx)
    text = f"{scaled:.3g}"
    return f"{text} {('', 'K', 'M', 'B', 'T', 'Qd')[idx]}".strip()


def _bucket(values, n, share=False):
    """Average values into at most n points. share=True gives the fraction of samples that are on."""
    values = list(values or [])
    if len(values) <= n:
        out = [1.0 if v and v > 0 else 0.0 for v in values] if share else [float(v or 0) for v in values]
        return out if len(out) > 1 else (out or [0.0]) * 2
    out = []
    for i in range(n):
        a = i * len(values) // n
        seg = values[a:max(a + 1, (i + 1) * len(values) // n)]
        out.append(sum(1 for v in seg if v and v > 0) / len(seg) if share else sum(v or 0 for v in seg) / len(seg))
    return out


def _duration(seconds):
    seconds = max(0, int(seconds or 0))
    d, h, m = seconds // 86400, seconds % 86400 // 3600, seconds % 3600 // 60
    if d:
        return f"{d}d {h}h"
    return f"{h}h {m:02d}m" if h else f"{m}m"


class CardLayoutMixin:
    """Drawing for the card layout. Expects the host drawer's canvas, fonts and theme colours."""

    def releaseCanvas(self):
        canvas = getattr(self, "canvas", None)
        self.draw = None
        self.canvas = None
        if canvas is not None:
            try:
                canvas.close()
            except (AttributeError, OSError):
                pass

    # ---- drawing primitives (all coordinates in layout units) ----
    def _u(self, value):
        return int(round(value * SCALE))

    def _font(self, weight, size):
        return self.getFont(weight, max(1, int(round(size * SCALE))))

    def _text(self, x, y, text, size, weight="bold", color=None, anchor="l", stroke=0):
        self.draw.text((self._u(x), self._u(y)), str(text), font=self._font(weight, size), fill=color or self.bodyColor,
                       anchor=anchor + "s", stroke_width=self._u(stroke), stroke_fill=(0, 0, 0))

    def _fitSize(self, text, maxWidth, weight, size, minSize=12):
        while size > minSize and self._font(weight, size).getlength(str(text)) > self._u(maxWidth):
            size -= 1
        return size

    def _heading(self, x, y, text):
        font, cursor = self._font("bold", 15), self._u(x)
        for ch in text.upper():
            self.draw.text((cursor, self._u(y)), ch, font=font, fill=self.subtleColor, anchor="ls")
            cursor += font.getlength(ch) + self._u(2)

    def _rect(self, x, y, w, h, fill, radius=0, outline=None, width=0):
        self.draw.rounded_rectangle((self._u(x), self._u(y), self._u(x + w) - 1, self._u(y + h) - 1), radius=self._u(radius),
                                    fill=fill, outline=outline, width=self._u(width))

    def _panel(self, x, y, w, h, fill=None):
        self._rect(x, y, w, h, fill or self.panelColor, radius=14, outline=self.panelOutline, width=2)

    def _icon(self, path, x, y, size):
        img = _loadIcon(path, self._u(size))
        if img:
            self.canvas.paste(img, (self._u(x), self._u(y)), img)

    def _points(self, values, box, maxY):
        x, y, w, h = box
        n = max(len(values) - 1, 1)
        return [(self._u(x + i * w / n), self._u(y + h - min(max(v / maxY, 0), 1) * h)) for i, v in enumerate(values)]

    def _glowLine(self, pts, color, width, glow=0.55, blur=6):
        pad = self._u(blur * 3 + width)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        box = (max(0, min(xs) - pad), max(0, min(ys) - pad), min(self.canvas.width, max(xs) + pad), min(self.canvas.height, max(ys) + pad))
        layer = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
        ImageDraw.Draw(layer).line([(px - box[0], py - box[1]) for px, py in pts], fill=(*color, 255), width=self._u(width * 1.6), joint="curve")
        layer = layer.filter(ImageFilter.GaussianBlur(self._u(blur)))
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * glow)))
        self._compositeRGBA(layer, box)
        self.draw.line(pts, fill=color, width=self._u(width), joint="curve")

    def _gradientArea(self, pts, baseY, colorAt, alphaTop, alphaBottom, floor=None):
        """Fill under a line. colorAt(ratio) gives the colour at a row's height ratio (0 = base, 1 = floor)."""
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts) + 1
        y0 = max(0, min(p[1] for p in pts) - 1) if floor is None else floor
        h, w = baseY - y0, x1 - x0
        if h <= 0 or w <= 0:
            return
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).polygon([(px - x0, py - y0) for px, py in pts] + [(w, h), (0, h)], fill=255)
        ratios = np.linspace(1, 0, h)
        arr = np.zeros((h, w, 4), dtype=np.uint8)
        arr[..., :3] = np.array([colorAt(r) for r in ratios], dtype=np.uint8)[:, None, :]
        alpha = (alphaBottom + (alphaTop - alphaBottom) * ratios)[:, None]
        arr[..., 3] = (np.asarray(mask, dtype=np.float32) * alpha).astype(np.uint8)
        self._compositeRGBA(Image.fromarray(arr, "RGBA"), (x0, y0, x1, baseY))

    def _lineChart(self, values, box, maxY, color, alpha=0.6, width=3):
        """A filled line chart; values are drawn as given, scaled to maxY."""
        pts = self._points(values, box, maxY)
        base = self._u(box[1] + box[3])
        self._gradientArea(pts, base, lambda r: color, alpha, 0.03)
        self.draw.line(pts, fill=_lighten(color), width=self._u(width), joint="curve")

    # ---- shapes ----
    def _hexGauge(self, cx, cy, r, value, color, icon):
        corners = [(cx + r * math.cos(math.radians(60 * i + 30)), cy + r * math.sin(math.radians(60 * i + 30))) for i in range(6)]
        px = [(self._u(a), self._u(b)) for a, b in corners]
        x0, y0 = self._u(cx - r), self._u(cy - r)
        size = self._u(2 * r)
        local = [(a - x0, b - y0) for a, b in px]
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).polygon(local, fill=255)
        layer = Image.new("RGBA", (size, size), (*_mix(color, self.baseBackgroundColor, 0.82), 255))
        level = int(size * (1 - min(max(value, 0), 1)))
        if level < size:
            layer.paste(Image.new("RGBA", (size, size - level), (*color, 255)), (0, level))
        layer.putalpha(mask)
        self._compositeRGBA(layer, (x0, y0, x0 + size, y0 + size))
        self.draw.line(px + [px[0]], fill=color, width=self._u(3), joint="curve")
        if icon:
            self._icon(f"{self.iconPath}/{icon}.png", cx - r * 0.38, cy - r * 0.38, r * 0.76)

    def _donut(self, cx, cy, r, rows):
        size, ss = self._u(2 * r), 4
        big = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        total = sum(max(0, row["seconds"]) for row in rows)
        if total <= 0:
            d.ellipse((0, 0, size * ss - 1, size * ss - 1), fill=(*self.panelOutline, 255))
        angle = -90
        for row in rows:
            extent = max(0, row["seconds"]) / total * 360 if total else 0
            if extent > 0:
                d.pieslice((0, 0, size * ss - 1, size * ss - 1), angle, angle + extent, fill=(*row["color"], 255))
            angle += extent
        hole = int(size * ss * 0.275)
        mid = size * ss // 2
        d.ellipse((mid - hole, mid - hole, mid + hole, mid + hole), fill=(0, 0, 0, 0))
        small = big.resize((size, size), Image.LANCZOS)
        self._compositeRGBA(small, (self._u(cx - r), self._u(cy - r), self._u(cx - r) + size, self._u(cy - r) + size))

    def _backpackColor(self, ratio):
        for (r0, c0), (r1, c1) in zip(BACKPACK_RAMP, BACKPACK_RAMP[1:]):
            if ratio <= r1:
                return _mix(c0, c1, (ratio - r0) / (r1 - r0))
        return BACKPACK_RAMP[-1][1]

    # ---- time ----
    def _clock(self, moment):
        return moment.strftime("%I:%M %p" if self.time_format == 12 else "%H:%M")

    def _cardTimeInfo(self, isSession, sessionTime, startTime=0, endKnown=False):
        """Seven axis labels plus the range and date shown above the honey total."""
        if not isSession:
            labels = self._timeLabels()
            base = self._hourBase()
            return labels, f"{labels[0]} - {labels[-1]}", f"{base:%B} {base.day}, {base.year}"
        sessionTime = max(0, sessionTime)
        # clock labels run from the saved session start, so a report regenerated later keeps its real times
        # an estimated length could land on the wrong side of midnight, so without a stop time the date is the start's
        end = datetime.fromtimestamp(startTime + (sessionTime if endKnown else 0)) if startTime else datetime.now()
        if not startTime or sessionTime < 3600 or not endKnown:
            # Short sessions, ones without a saved start, and ones whose length was estimated from
            # samples (no saved stop time) use elapsed time like the legacy layout.
            labels = self._elapsedTimeLabels(sessionTime)
        else:
            # offsets are added to the timestamp, so a clock change mid-session keeps the labels right
            labels = [self._clock(datetime.fromtimestamp(startTime + sessionTime * i / 6)) for i in range(7)]
        return labels, f"{labels[0]} - {labels[-1]}", f"{end:%B} {end.day}, {end.year}"

    def _drawTimeAxis(self, x, w, y, labels):
        for i, label in enumerate(labels):
            anchor = "l" if i == 0 else "r" if i == len(labels) - 1 else "m"
            self._text(x + w * i / (len(labels) - 1), y, label, 18, "bold", self.bodyColor, anchor)

    # ---- the report ----
    def _drawCardReport(self, reportTitle, hourlyReportStats, sessionTime, honeyPerSec, sessionHoney, honeyThisHour,
                        onlyValidHourlyHoney, buffQuantity, nectarQuantity, planterData, uptimeBuffsValues,
                        buffGatherIntervals, configuredUptimeBuffs, configuredHourlyBuffs, sessionStats):
        isSession = reportTitle == "Session Report"
        source = sessionStats or {}
        labels, rangeText, dateText = self._cardTimeInfo(isSession, sessionTime, hourlyReportStats.get("start_time"), getattr(self, "sessionEndKnown", False))
        buffKeys = self.normalizeUptimeBuffList(configuredUptimeBuffs)[:MAX_CARDS]
        rows = (len(buffKeys) + 2) // 3
        # the honey chart keeps its two-row size; rows past that make the page taller
        baseRows = min(rows, BASE_ROWS)
        cardsH = baseRows * CARD_H + (baseRows - 1) * GAP
        # an hourly report also shows the whole session; a session report already is the session
        stripH = 0 if isSession else SESSION_H + GAP
        startHoney = source["start_honey"] if "start_honey" in source else hourlyReportStats.get("start_honey", 0)

        sidebar = self._sidebarSections(isSession, reportTitle, rangeText, dateText, hourlyReportStats, source, sessionTime, startHoney,
                                        honeyPerSec, sessionHoney, honeyThisHour, onlyValidHourlyHoney, buffQuantity,
                                        nectarQuantity, planterData, uptimeBuffsValues, configuredHourlyBuffs)
        sideNatural = sum(h for h, _ in sidebar)
        pageH = max(MARGIN * 2 + 640 + GAP + stripH + cardsH, SIDE_TOP + sideNatural + (len(sidebar) - 1) * 32 + SIDE_BOTTOM)
        honeyH = pageH - MARGIN * 2 - GAP - stripH - cardsH
        pageH += (rows - baseRows) * (CARD_H + GAP)

        self.canvasW, self.canvasMaxH = PAGE_W * SCALE, pageH * SCALE
        self.canvasSize = (self.canvasW, self.canvasMaxH)
        self.canvas = Image.new("RGBA", self.canvasSize, (*self.baseBackgroundColor, 255))
        try:
            self.draw = ImageDraw.Draw(self.canvas)
            self._drawHoneyPanel(honeyH, labels, honeyPerSec, hourlyReportStats, buffGatherIntervals)
            belowHoney = MARGIN + honeyH + GAP
            if stripH:
                honey, honeyLabels = self._sessionHoneySeries(source, startHoney, onlyValidHourlyHoney, sessionTime, labels)
                self._drawSessionStrip(belowHoney, self._activityRows(source, hourlyReportStats), honey, honeyLabels)
            gather = buffGatherIntervals or []
            for i, key in enumerate(buffKeys):
                self._drawBuffCard(key, MARGIN + (i % 3) * (CARD_W + GAP), belowHoney + stripH + (i // 3) * (CARD_H + GAP),
                                   uptimeBuffsValues or {}, gather, labels, 44 if isSession else 90)

            gap = min(SIDE_MAX_GAP, (pageH - SIDE_TOP - SIDE_BOTTOM - sideNatural) / (len(sidebar) - 1))
            y = SIDE_TOP
            for height, draw in sidebar:
                draw(y)
                y += height + gap
        except BaseException:
            self.releaseCanvas()
            raise
        return self.canvas

    def _drawHoneyPanel(self, panelH, labels, honeyPerSec, hourlyReportStats, buffGatherIntervals):
        self._panel(MARGIN, MARGIN, LEFT_W, panelH, fill=self.graphBgColor)
        gx, gw, gy = 150, 1190, 60
        # the rest of the panel holds the activity ribbon, backpack and time labels
        gh = panelH - 210
        graph = (gx, gy, gw, gh)
        data = list(honeyPerSec or [0])
        data = data if len(data) > 1 else data * 2
        maxHoney = max(max(data), 1)
        for i in range(7):
            gxi = gx + gw * i / 6
            self.draw.line((self._u(gxi), self._u(gy), self._u(gxi), self._u(gy + gh)), fill=self.graphGridColor, width=self._u(1.5))
        for i in range(5):
            gyi = gy + gh * i / 4
            self.draw.line((self._u(gx), self._u(gyi), self._u(gx + gw), self._u(gyi)), fill=self.graphGridColor, width=self._u(1.5))
            self._text(gx - 14, gyi + 6, _axisNumber(maxHoney * (4 - i) / 4), 18, "bold", self.bodyColor, "r")
        pts = self._points(data, graph, maxHoney)
        self._gradientArea(pts, self._u(gy + gh), lambda r: self.honeyColor, 0.5, 0.03)
        self._glowLine(pts, self.honeyColor, 4)
        peak = data.index(max(data))
        px, py = pts[peak][0] / SCALE, pts[peak][1] / SCALE
        pill = f"peak {millify(max(data), 'report')}/s"
        pillW = self._font("bold", 18).getlength(pill) / SCALE + 28
        pillX = px - 16 - pillW if px > gx + gw / 2 else px + 16
        self._rect(pillX, py - 14, pillW, 30, _mix(self.panelColor, self.bodyColor, 0.12), radius=15)
        self._text(pillX + pillW / 2, py + 7, pill, 18, "bold", self.bodyColor, "m")
        r = 7
        self.draw.ellipse((self._u(px - r), self._u(py - r), self._u(px + r), self._u(py + r)), fill=self.honeyColor, outline=self.graphBgColor, width=self._u(2))

        # gathering ribbon
        ry = gy + gh + 16
        self._rect(gx, ry, gw, 16, _mix(self.graphBgColor, self.bodyColor, 0.10), radius=2)
        flags = list(buffGatherIntervals or [])
        i = 0
        while i < len(flags):
            if flags[i]:
                j = i
                while j < len(flags) and flags[j]:
                    j += 1
                self._rect(gx + gw * i / len(flags), ry, max(gw * (j - i) / len(flags), 0.5), 16, self.gatherColor)
                i = j
            else:
                i += 1
        self._text(gx - 14, ry + 13, "gathering", 15, "bold", self.subtleColor, "r")

        # backpack
        by, bh = ry + 16 + 20, 70
        for i in range(7):
            gxi = gx + gw * i / 6
            self.draw.line((self._u(gxi), self._u(by), self._u(gxi), self._u(by + bh)), fill=self.graphGridColor, width=self._u(1.5))
        bp = list(hourlyReportStats.get("backpack_per_min") or [0])
        bp = bp if len(bp) > 1 else bp * 2
        self._gradientArea(self._points(bp, (gx, by, gw, bh), 100), self._u(by + bh), self._backpackColor, 0.95, 0.35, floor=self._u(by))
        self._text(gx - 52, by + bh / 2 + 6, "backpack", 15, "bold", self.subtleColor, "r")
        # colour guide: the strip is coloured by how full the backpack is, green when empty to red when full
        barX, barTop, barH = gx - 10, self._u(by), self._u(bh)
        for row in range(barH):
            self.draw.line((self._u(barX), barTop + row, self._u(barX + 6), barTop + row), fill=self._backpackColor(1 - row / (barH - 1)))
        for pct, tickY in ((100, by + 11), (60, by + bh * 0.4 + 5), (0, by + bh - 1)):
            self._text(gx - 16, tickY, f"{pct}%", 14, "bold", _lighten(self._backpackColor(pct / 100)), "r")
        self._drawTimeAxis(gx, gw, by + bh + 32, labels)

    def _drawSessionStrip(self, y, rows, honey, labels):
        """The whole session's time split and honey over time."""
        x = MARGIN
        self._panel(x, y, LEFT_W, SESSION_H)
        self._heading(x + 24, y + 34, "Session")
        r = 64
        self._donut(x + 24 + r, y + 108, r, rows)
        total = max(1, sum(row["seconds"] for row in rows))
        lx = x + 24 + 2 * r + 30
        for i, row in enumerate(rows):
            ly = y + 108 - 40 + 14 + i * 40
            self._rect(lx, ly - 15, 16, 16, row["color"], radius=3)
            self._text(lx + 28, ly, row["label"], 20, "bold", self.bodyColor)
            self._text(lx + 215, ly, _duration(row["seconds"]), 19, "medium", self.subtleColor, "r")
            self._text(lx + 275, ly, f"{round(row['seconds'] / total * 100)}%", 20, "bold", self.bodyColor, "r")

        gx, gy, gw, gh = x + 600, y + 56, LEFT_W - 600 - 28, 96
        self._text(gx, y + 34, "honey this session", 15, "bold", self.subtleColor)
        low = min(honey)
        span = max(max(honey) - low, 1)
        for i in range(7):
            gxi = gx + gw * i / 6
            self.draw.line((self._u(gxi), self._u(gy), self._u(gxi), self._u(gy + gh)), fill=self.graphGridColor, width=self._u(1.5))
        for i in range(3):
            gyi = gy + gh * i / 2
            self.draw.line((self._u(gx), self._u(gyi), self._u(gx + gw), self._u(gyi)), fill=self.graphGridColor, width=self._u(1.5))
            self._text(gx - 14, gyi + 6, millify(low + span * (2 - i) / 2, "report"), 18, "bold", self.bodyColor, "r")
        self._lineChart(_bucket([v - low for v in honey], 120), (gx, gy, gw, gh), span, self.gatherColor)
        self._drawTimeAxis(gx, gw, gy + gh + 28, labels[::2])

    def _drawBuffCard(self, key, x, y, values, gather, labels, points):
        chartType, _, colorInfo, asset = BUFF_RENDER_CONFIG[key]
        layers = [(values.get(k) or [], c) for k, c in colorInfo] if chartType == "multi" else [(values.get(key) or [], colorInfo)]
        maxY = uptimeChartMax(key, [series for series, _ in layers])
        length = max((len(s) for s, _ in layers), default=0)
        combined = [max((s[i] if i < len(s) else 0) or 0 for s, _ in layers) for i in range(length)]
        up = sum(1 for v in combined if v > 0) / max(length, 1)
        # a buff turned on mid-session has fewer samples than gather; its samples are the latest ones
        offset = max(0, len(gather) - length)
        gathering = [combined[i - offset] for i, g in enumerate(gather) if g and offset <= i < length + offset]
        color = layers[0][1]
        subtitle = (f"{round(sum(1 for v in gathering if v > 0) / len(gathering) * 100) if gathering else 0}% while gathering"
                    if chartType == "binary" else f"x{(sum(gathering) / len(gathering)) if gathering else 0:.1f} avg while gathering")

        self._panel(x, y, CARD_W, CARD_H)
        self._icon(f"{self.assetPath}/{asset}.png", x + 20, y + 20, 42)
        name = BUFF_LABELS.get(key, key.replace("_", " ").title())
        self._text(x + 74, y + 42, name, self._fitSize(name, 236, "bold", 24), "bold", self.bodyColor)
        self._text(x + 74, y + 66, subtitle, 16, "medium", self.subtleColor)
        self._text(x + CARD_W - 20, y + 58, f"{round(up * 100)}%", 44, "bold", _lighten(color), "r")
        cx, cy, cw, ch = x + 20, y + 86, CARD_W - 40, CARD_H - 122
        self._rect(cx, cy, cw, ch, self.graphBgColor, radius=8)
        plot = (cx + 8, cy + 12, cw - 16, ch - 18)
        for series, layerColor in layers:
            self._lineChart(_bucket(series, points, share=chartType == "binary"), plot, maxY, layerColor)
        self._text(cx, y + CARD_H - 12, labels[0], 15, "bold", self.subtleColor)
        self._text(cx + cw, y + CARD_H - 12, labels[-1], 15, "bold", self.subtleColor, "r")

    # ---- sidebar ----
    def _sidebarSections(self, isSession, reportTitle, rangeText, dateText, hourlyReportStats, source, sessionTime,
                         startHoney, honeyPerSec, sessionHoney, honeyThisHour, onlyValidHourlyHoney, buffQuantity, nectarQuantity,
                         planterData, uptimeBuffsValues, configuredHourlyBuffs):
        """(height, draw(y)) pairs for the sidebar, top to bottom."""
        x = SIDE_X
        currentHoney = hourlyReportStats.get("current_honey", onlyValidHourlyHoney[-1] if onlyValidHourlyHoney else 0)
        avgPerHour = max(0, sessionHoney / (max(sessionTime, 1) / 3600)) if sessionTime > 0 else 0
        peak = max(honeyPerSec or [0])
        stats = [
            ("Hourly average", millify(avgPerHour, "report")),
            ("Session honey" if not isSession else "Peak honey/sec", millify(sessionHoney if not isSession else peak, "report")),
            ("Current honey", millify(currentHoney, "report")),
            ("Starting honey", millify(startHoney, "report")),
            ("Runtime", _duration(sessionTime)),
            ("Peak honey/sec" if not isSession else "Avg honey/sec", millify(peak if not isSession else sessionHoney / max(sessionTime, 1), "report")),
        ]
        # A session report splits the whole session, like the legacy layout; the hourly
        # report splits the hour it covers.
        actRows = self._activityRows(source, hourlyReportStats) if isSession else self._activityRows(hourlyReportStats)
        st = self._statsRows(hourlyReportStats, source, planterData)
        counts = [("Bugs", st["bugs"]), ("Quests", st["quests_completed"]), ("Vicious", st["vicious_bees"]), ("Bosses", st["bosses"]), ("DCs", st["disconnects"])]
        counts = [(label, int(value or 0)) for label, value in counts]
        levels = self._nectarLevels(nectarQuantity)
        hourlyBuffs = configuredHourlyBuffs if configuredHourlyBuffs is not None else DEFAULT_HOURLY_BUFFS
        tileKeys = normalizeHourlyBuffSelection(hourlyBuffs)[:MAX_HOURLY_BUFF_OPTIONS]
        planters = self._activePlanters(planterData)
        previousHour = None if isSession else self._previousHourHoney()

        def header(y):
            self._heading(x, y + 14, reportTitle)
            self._text(x, y + 40, f"{rangeText} · {dateText}", 15, "bold", self.subtleColor)
            self._icon(f"{self.assetPath}/honey_icon.png", x - 4, y + 52, 80)
            self._text(x + 89, y + 120, millify(honeyThisHour, "report"), 64, "bold", self.bodyColor)
            if isSession:
                chip, color = f"{millify(avgPerHour, 'report')} per hour", self.honeyColor
            elif previousHour:
                delta = round((honeyThisHour / previousHour - 1) * 100)
                chip, color = f"{delta:+d}% vs last hour", self.gatherColor if delta >= 0 else BAD_COLOR
            else:
                # None means no history; 0 is a real hour with no honey, which has no percentage to show
                chip, color = ("no previous hour yet" if previousHour is None else "no honey last hour"), self.subtleColor
            chipW = self._font("bold", 17).getlength(chip) / SCALE + 44
            self._rect(x, y + 159, chipW, 32, _mix(self.baseBackgroundColor, color, 0.22), radius=16)
            if previousHour:
                tip = (y + 169, y + 181) if delta >= 0 else (y + 181, y + 169)
                self.draw.polygon([(self._u(x + 15), self._u(tip[0])), (self._u(x + 9), self._u(tip[1])), (self._u(x + 21), self._u(tip[1]))], fill=color)
            self._text(x + (30 if previousHour else 22), y + 181, chip, 17, "bold", color)

        def statGrid(y):
            for i, (label, value) in enumerate(stats):
                cx, cy = x + (i % 2) * 250, y + (i // 2) * 96
                self._text(cx, cy + 20, label, 20, "medium", self.subtleColor)
                self._text(cx, cy + 64, value, 40, "bold", self.bodyColor)

        def timeSplit(y):
            r = 64
            self._donut(x + r, y + r, r, actRows)
            total = max(1, sum(row["seconds"] for row in actRows))
            lx = x + 2 * r + 34
            for i, row in enumerate(actRows):
                ly = y + r - 40 + 14 + i * 40
                self._rect(lx, ly - 15, 16, 16, row["color"], radius=3)
                self._text(lx + 28, ly, row["label"], 20, "bold", self.bodyColor)
                self._text(lx + 215, ly, _duration(row["seconds"]), 19, "medium", self.subtleColor, "r")
                self._text(x + SIDE_W, ly, f"{round(row['seconds'] / total * 100)}%", 20, "bold", self.bodyColor, "r")

        def nectar(y):
            self._heading(x, y + 16, "Nectar")
            for i, (name, color, level) in enumerate(zip(self.nectarNames, self.nectarColors, levels)):
                cx = x + 44 + i * 98
                self._hexGauge(cx, y + 72, 42, level / 100, color, name)
                self._text(cx, y + 140, f"{level}%", 20, "bold", color, "m")

        def buffsNow(y):
            self._heading(x, y + 16, "Buffs now")
            size = 88
            step = (SIDE_W - size) / max(len(tileKeys) - 1, 1) if len(tileKeys) > 1 else 0
            for i, key in enumerate(tileKeys):
                tx = x + i * step
                self._icon(f"{self.assetPath}/{HOURLY_BUFF_ASSETS.get(key, key + '_buff')}.png", tx, y + 30, size)
                value = self._hourlyBuffValue(key, hourlyBuffs, buffQuantity, uptimeBuffsValues)
                self._text(tx + size - 4, y + 30 + size - 8, f"x{value}" if value else "x0", 23, "bold", self.bodyColor, "r", stroke=2)

        def planterRow(y):
            self._heading(x, y + 16, "Planters")
            if not planters:
                self._text(x, y + 80, "No planters placed", 20, "medium", self.subtleColor)
                return
            slot = SIDE_W / 3
            for i, (name, field, left) in enumerate(planters):
                cx = x + slot * i + slot / 2
                self._icon(f"{self.iconPath}/{name.replace(' ', '_')}_planter.png", cx - 36, y + 30, 72)
                self._text(cx, y + 124, field.title(), self._fitSize(field.title(), slot - 12, "bold", 19), "bold", self.bodyColor, "m")
                self._text(cx, y + 146, "Ready" if left <= 0 else _duration(left), 18, "bold", self.gatherColor if left <= 0 else self.subtleColor, "m")

        def countsRow(y):
            self._heading(x, y + 14, "Session totals")
            slot = SIDE_W / len(counts)
            for i, (label, value) in enumerate(counts):
                cx = x + slot * i + slot / 2
                self._text(cx, y + 62, value, 40, "bold", BAD_COLOR if label == "DCs" and value else self.bodyColor, "m")
                self._text(cx, y + 84, label, 17, "medium", self.subtleColor, "m")

        def footer(y):
            try:
                version = f"v{getMacroVersion()}"
            except Exception:
                version = ""
            try:
                profile = getCurrentProfile()
            except Exception:
                profile = "unknown"
            line = f"Fuzzy Macro {version} · Profile: {profile}".replace("  ", " ")
            self._text(x, y + 16, line, self._fitSize(line, SIDE_W, "medium", 17, 9), "medium", self.subtleColor)
            self._text(x, y + 40, "Made by Logan :)", 17, "medium", self.subtleColor)

        return [(192, header), (266, statGrid), (128, timeSplit), (148, nectar), (118, buffsNow), (150, planterRow), (94, countsRow), (44, footer)]
