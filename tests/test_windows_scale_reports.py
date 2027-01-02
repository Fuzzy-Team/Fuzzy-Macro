"""The counts visible in three recorded buff bars, not the OCR result at another resolution."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.reports import buffs, hourly
from modules.submacros.hasteCompensation import HasteCompensationRevamped
from test_report_reliability import HourlyLoop
from test_windows_scale import TESTS, show, windows


@pytest.mark.parametrize("percent", [125, 150, 175, 200, 225])
@pytest.mark.parametrize("shift", [(0, 0), (1, 1), (0, 2)])
@pytest.mark.parametrize("bar, polar, bloat, extra", [
    ("retina", 529, 5.94, {"blessing": 29}),
    ("beesmas-retina", 528, 1.34, {"red_boost": 2}),
    ("puppy-retina", 528, 1.57, {"inspire": 2}),
])
def test_scaled_hourly_stacks(monkeypatch, tmp_path, percent, shift, bar, polar, bloat, extra):
    loop = HourlyLoop(monkeypatch, tmp_path, "2026-12-26T13:00:06")
    host = loop.host
    windows(monkeypatch, percent)
    host.multi = 1
    host.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1000, multi=1, yOffset=21, isRetina=False, display_type="built-in")
    host.buffDetector = buffs.BuffDetector(host.robloxWindow)
    host.hasteCompensation = HasteCompensationRevamped(host.robloxWindow, 29)
    host.setdat["hourly_report_uptime_buffs"] = ["boost", "bloat", "blessing", "inspire", "haste"]
    image = cv2.imread(str(TESTS / f"buff-bar-{bar}.png"))
    frame = np.zeros((240, 2000, 3), np.uint8)
    frame[108:108+len(image), :image.shape[1]] = image
    frame = cv2.resize(frame, None, fx=percent/200, fy=percent/200,
                       interpolation=cv2.INTER_AREA if percent <= 200 else cv2.INTER_CUBIC)
    show(monkeypatch, cv2.cvtColor(np.roll(frame, shift, axis=(0, 1)), cv2.COLOR_BGR2BGRA))
    monkeypatch.setattr(buffs, "ocrRead", lambda image: [])
    host.hourlyReportBackgroundOnce()
    # Puppy has Melody's white bar, but no Haste runner.
    haste = {"retina": 1, "beesmas-retina": 8, "puppy-retina": 0}[bar]
    expected = {"haste": haste, "bloat": bloat, "blue_boost": 10, **extra}
    got = {key: loop.report.uptimeBuffsValues[key][1] for key in expected}
    side = hourly.sideBuffDetectors(["tabby_love", "polar_power", "bloat", "blessing"])
    screen = host.buffDetector.screenshotBuffArea()
    snapshot = host.buffDetector.getBuffsWithImage(side, screen=screen)
    assert (got, list(map(float, snapshot))) == (expected, [1000, polar, extra.get("blessing", 0), bloat])


@pytest.mark.parametrize("percent", [125, 150, 175, 200, 225])
def test_scaled_blessing_with_aura_neighbours_and_aura_alone(monkeypatch, percent):
    windows(monkeypatch, percent)
    detector = buffs.BuffDetector(SimpleNamespace(isRetina=False, multi=1, display_type="built-in"))
    bar = cv2.imread(str(TESTS / "buff-bar-retina.png"))[:90]
    monkeypatch.setattr(buffs, "ocrRead", lambda image: [])
    aura = bar[:, 9*77:9*77+76]
    blessing = bar[:, 4*77:4*77+76]
    for middle, expected in [(blessing, "29"), (aura, "0")]:
        strip = np.hstack([aura, middle, aura])
        raw = cv2.resize(strip, None, fx=percent/200, fy=percent/200, interpolation=cv2.INTER_AREA)
        screen = cv2.resize(raw, (114, 45), interpolation=cv2.INTER_AREA)
        assert detector.getBuffsWithImage({"blessing": ["top", True, True]}, screen=screen) == [expected]


@pytest.mark.parametrize("buff", ["blessing", "inspire", "bloat", "tabby_love"])
def test_unreadable_or_over_cap_scaled_count_uses_ocr(monkeypatch, buff):
    windows(monkeypatch, 150)
    detector = buffs.BuffDetector(SimpleNamespace(isRetina=False, multi=1, display_type="built-in"))
    bar = cv2.imread(str(TESTS / "buff-bar-retina.png"))[:90]
    polar = bar[:, :76]  # x529 exceeds Blessing and Inspire caps
    tabby = bar[:, 154:230]  # four digits, not a Bloat decimal
    empty = np.zeros_like(tabby)
    middle = {"blessing": polar, "inspire": polar, "bloat": tabby, "tabby_love": empty}[buff]
    screen = cv2.resize(np.hstack([tabby, middle, polar]), (114, 45), interpolation=cv2.INTER_AREA)
    monkeypatch.setattr(detector, "getBuffQuantityFromImgOcrRobust", lambda *a, **kw: "3")
    assert detector.getBuffQuantityFromDetectedRect(screen, (38, 30, 38, 10), buff=buff) == "3"
