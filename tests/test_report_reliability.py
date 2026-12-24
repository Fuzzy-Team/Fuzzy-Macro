"""Reports keep counting through spent honey, large conversions and misreads, and only read buffs from the buff bar."""
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from modules.reports import buffs, interactive
from modules.reports.buffs import BuffDetector, TILE_FILL_COLORS
from modules.reports.final import FinalReport

B = 10 ** 9
START = 200 * B
STEADY = [START + minute * B for minute in range(60)]


def earned(series):
    return (FinalReport._normalizeCumulativeHoneySeries(series, baseline=START)[-1] - START) / B


def test_spent_honey_does_not_hide_what_was_earned_after_it():
    series = [honey - (50 * B if minute >= 30 else 0) for minute, honey in enumerate(STEADY)]
    assert earned(series) == pytest.approx(59, abs=1)
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    assert values[-1] - spent == series[-1]


def test_a_large_conversion_is_counted_in_full():
    series = [START + minute * B // 10 + minute // 20 * 20 * B for minute in range(60)]
    assert earned(series) == pytest.approx(45.9)


@pytest.mark.parametrize("misread", [
    lambda honey: honey % (100 * B),
    lambda honey: honey // 10,
], ids=["first digit lost", "last digit lost"])
@pytest.mark.parametrize("minutes", [1, 3, 8])
def test_misread_honey_is_neither_spent_nor_earned(misread, minutes):
    series = [misread(honey) if 30 <= minute < 30 + minutes else honey for minute, honey in enumerate(STEADY)]
    values, spent = FinalReport._normalizeHoney(series, baseline=START)
    assert (values[-1], spent) == (STEADY[-1], 0)
    assert values == sorted(values) and values[45] == STEADY[45]


def test_interactive_report_shows_the_honey_held_after_spending():
    series = [honey - (50 * B if minute >= 30 else 0) for minute, honey in enumerate(STEADY)]
    honey, spent = interactive._honeySeries(series, START)
    assert honey[-1] - spent == series[-1]


def test_honey_needs_two_matching_reads():
    pytest.importorskip("mss")
    from modules.macro.reports import ReportMixin
    reads = iter([22219405142, 222194051427, 222194051427, 1])
    assert ReportMixin.getSettledHoney(SimpleNamespace(getHoney=lambda: next(reads))) == 222194051427
    assert ReportMixin.getSettledHoney(SimpleNamespace(getHoney=lambda: 0)) == 0


def detector():
    return BuffDetector(SimpleNamespace(multi=2, isRetina=True, display_type="retina"))


def bar(name):
    return cv2.imread(str(Path(__file__).with_name(f"{name}.png")))


@pytest.mark.parametrize("name, width, found", [
    ("buff-bar-beesmas-retina", 16, {"bomb_combo": 9, "festive_blessing": 13, "beesmas_cheer": 15, "science_enhancement": 2}),
    ("buff-bar-puppy-retina", 15, {"puppy_love": 11, "science_enhancement": 2}),
])
def test_buffs_are_found_on_their_own_tile(name, width, found):
    screen = bar(name)
    assert detector().buffBarWidth(screen) == width * 76
    tiles = {key: detector().findFillTile(screen, key) for key in TILE_FILL_COLORS if key != "bomb_combo" or key in found}
    assert {key: tile[0] // 76 for key, tile in tiles.items() if tile} == found


def test_scenery_without_tiles_has_no_buff_bar():
    screen = np.full((90, 1672, 3), (45, 181, 23), np.uint8)
    assert detector().buffBarWidth(screen) == 0
    assert detector().getFillTileStacks(screen, "festive_blessing") == "0"


def test_a_nectar_missed_once_is_looked_for_again(monkeypatch):
    monkeypatch.setattr(buffs.time, "sleep", lambda _: None)
    reader = detector()
    reader.screenshotBuffArea = lambda: None
    reads = {name: iter([40, 90]) for name in reader.nectars}
    reads["satisfying"] = iter([0, 25, 90])
    reader.getNectar = lambda nectar, screen: next(reads[nectar])
    assert reader.getNectars() == [40, 40, 40, 40, 25]
