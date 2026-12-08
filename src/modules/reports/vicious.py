"""Vic Hop counters shared by the live table and report attachments."""
import time
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
from modules.misc.formatting import formatHMS

FONT_PATH = Path(__file__).resolve().parents[2] / "hourly_report/Inter/static/Inter_18pt-Medium.ttf"

METRICS = (
    ("vic_servers", "Servers joined"),
    ("vic_nights", "Nights detected"),
    ("vic_sightings", "Vicious Bee sightings"),
    ("vic_defeats", "Confirmed defeats"),
    ("vic_stingers", "Stingers earned"),
    ("vic_deaths", "Deaths during combat"),
    ("vic_returns", "Successful returns after death"),
)


def rows(first, second):
    return [(label, first.get(key, 0), second.get(key, 0)) for key, label in METRICS]


def send_report(logger, report, session=False):
    hour = report.hourlyReportStats
    total = report.sessionReportStats
    if not total.get("vic_servers", 0):
        return
    if session:
        report.vicLastSession = {key: total.get(key, 0) for key, _ in METRICS}
        report.saveHourlyReportData()
    title = "Vic Hop Session Report" if session else "Vic Hop Hourly Report"
    data = rows(hour, total)
    canvas = Image.new("RGB", (700, 100 + len(data) * 42), "#191923")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype(str(FONT_PATH), 18)
    start = hour.get("start_time", 0)
    seconds = max(0, int(time.time() - start)) if start else 0
    elapsed = formatHMS(seconds)
    draw.text((24, 20), title, fill="white", font=font)
    draw.text((455, 20), f"Time elapsed: {elapsed}", fill="white", font=font)
    draw.text((455, 60), "This hour", fill="white", font=font)
    draw.text((580, 60), "Session", fill="white", font=font)
    fields = [{"name": "Time elapsed", "value": elapsed, "inline": True}]
    for i, (label, current, cumulative) in enumerate(data):
        y = 90 + i * 42
        draw.text((24, y), label, fill="white", font=font)
        draw.text((455, y), str(current), fill="white", font=font)
        draw.text((580, y), str(cumulative), fill="white", font=font)
        fields.append({"name": label, "value": str(cumulative if session else current), "inline": True})
    path = "vicSessionReport.png" if session else "vicHourlyReport.png"
    canvas.save(path)
    logger.itemReport(title, "Stinger totals include only rewards successfully read by OCR.", "purple", fields=fields, imagePath=path)


def saved_stats():
    """Return current, last session and lifetime counters from the atomic snapshot."""
    import pickle
    from modules.misc import settingsManager
    path = Path(settingsManager.getUserDataPath("hourly_report_stats.pkl"))
    if not path.exists():
        return {}, {}, {}
    try:
        with path.open("rb") as source:
            data = pickle.load(source)
    except (OSError, EOFError, pickle.UnpicklingError):
        return {}, {}, {}
    if not isinstance(data, dict):
        return {}, {}, {}
    current = data.get("sessionReportStats", {})
    completed = data.get("vicCompletedTotals", {})
    last = data.get("vicLastSession", {})
    # A single bad section should not blank out the counters that still load.
    if not isinstance(current, dict):
        current = {}
    if not isinstance(completed, dict):
        completed = {}
    if not isinstance(last, dict):
        last = {}
    # Callers read entries with .get(key, 0); a stored None must not leak through as None.
    current = {key: (0 if value is None else value) for key, value in current.items()}
    last = {key: (0 if value is None else value) for key, value in last.items()}
    total = {key: (completed.get(key) or 0) + (current.get(key) or 0) for key, _ in METRICS}
    return current, last, total
