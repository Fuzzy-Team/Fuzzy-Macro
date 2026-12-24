from types import SimpleNamespace

import pytest
from hypothesis import given, example, strategies as st
from PIL import Image

from modules.macro import badges
from modules.macro.badges import BADGE_TIERS, BadgeMixin


class _Badge(BadgeMixin):
    def convertCyrillic(self, text):
        return text


@given(st.sampled_from(BADGE_TIERS), st.sampled_from(BADGE_TIERS))
@example("ace", "grandmaster")
def test_tier_comes_from_the_row_title_not_the_next_row(title_tier, next_tier):
    """The next badge row's tier word in the OCR text overrode the current badge's tier."""
    title = f"pine tree {title_tier} badge"
    body = f"{title} 12/50 {next_tier} badge"
    status, tier = _Badge()._parseBadgeStatus(body, title)
    assert tier == title_tier


@given(st.text(max_size=40))
@example("grandmaster total")
@example("grandmast4r total")
@example("grand master total")
def test_complete_text_is_claimable_unless_grandmaster_shows_its_total(text):
    """Only a Grandmaster section with a total is done, and parsing never crashes."""
    status, _ = _Badge()._parseBadgeStatus(text + " complete!", "title")
    finished = "grandmast" in text.lower().replace(" ", "") and "total" in text.lower()
    assert status == ("done" if finished else "claimable")


def _box(x, y, text, width=60, height=14):
    return [(x, y), (x + width, y), (x + width, y + height), (x, y + height)], (text, 1.0)


class _Menu(_Badge):
    robloxWindow = SimpleNamespace(multi=1, mx=0, my=0, mh=1059)


def _find(monkeypatch, badge, rows):
    """Run findBadge over OCR boxes laid out like the badge list."""
    monkeypatch.setattr(badges.ocr, "ocrRead", lambda image: [
        ([(x, y - image.info["top"]) for x, y in bbox], line) for bbox, line in rows
        if image.info["top"] <= bbox[0][1] < image.info["top"] + image.height])
    screen = Image.new("RGBA", (300, 909))
    screen.info["top"] = 0
    crop = screen.crop

    def cropWithTop(area):
        part = crop(area)
        part.info["top"] = area[1]
        return part

    screen.crop = cropWithTop
    return _Menu().findBadge(badge, badgeScreens=[screen], logDetection=False)


CARDS = [
    _box(87, 41, "Dandelion"), _box(179, 43, "Grandmaster"), _box(89, 62, "Badge Bonus: Honey At Hive"),
    _box(99, 113, "Complete! (Total: 501,576,656,573)", 188),
    _box(89, 149, "Rose"), _box(141, 151, "Grandmaster"), _box(89, 170, "Badge Bonus: Red Field Capacity"),
    _box(95, 221, "Complete! (Total: 66,036,003,700)", 196),
    _box(89, 257, "Coconut"), _box(165, 259, "Ace"), _box(89, 278, "Badge Bonus: White Pollen"),
    _box(107, 327, "20.4B / 50B Pollen"),
    _box(87, 365, "Pepper"), _box(159, 367, "Master"), _box(89, 386, "Badge Bonus: Flame Pollen"),
    _box(110, 435, "Complete!", 100),
]


@pytest.mark.parametrize("badge, status, tier", [
    ("rose", "done", "grandmaster"),
    ("coconut", "incomplete", "ace"),
    ("pepper", "claimable", "master"),
])
def test_name_and_tier_in_separate_labels(monkeypatch, badge, status, tier):
    """The badge name and tier became separate labels, so every badge was reported as not found."""
    result = _find(monkeypatch, badge, CARDS)
    assert (result["status"], result["tier"]) == (status, tier)


def test_claim_clicks_the_complete_bar(monkeypatch):
    """The click used the centre of everything green in the row, which now includes the icon and tier."""
    result = _find(monkeypatch, "pepper", CARDS)
    assert (result["click_x"], result["click_y"]) == (160, 442)


def test_name_and_tier_in_one_line(monkeypatch):
    result = _find(monkeypatch, "rose", [_box(80, 40, "Rose Ace Badge", 150), _box(100, 120, "12 / 50 Pollen")])
    assert (result["status"], result["tier"]) == ("incomplete", "ace")


def test_dropped_or_garbled_tiers_are_still_found(monkeypatch):
    """Fast OCR dropped "Ace" and misread "Grandmaster", so those badges were reported as not found."""
    cards = [(bbox, ("Grandmast4r" if text == "Grandmaster" else text, conf))
             for bbox, (text, conf) in CARDS if text != "Ace"]
    assert _find(monkeypatch, "coconut", cards)["status"] == "incomplete"
    result = _find(monkeypatch, "rose", cards)
    assert (result["status"], result["tier"]) == ("done", "grandmaster")


def test_fast_ocr_reads_an_enlarged_image_and_scales_the_boxes_back(monkeypatch):
    sizes = []

    def read(image):
        sizes.append(image.size)
        return [_box(270, 1095, "Pepper", 180, 42), [[""], ["", 0]]]

    monkeypatch.setattr(badges.ocr, "ocrRead", read)
    monkeypatch.setattr(badges.ocr, "visionLevel", "fast")
    (bbox, line), failed = badges._readBadgeText(Image.new("RGB", (300, 100)), 1)
    assert sizes == [(900, 300)]
    assert (bbox[0], bbox[2], line[0]) == ([90, 365], [150, 379], "Pepper")
    assert failed[0] == [""]


def test_collect_bar_is_claimable_and_clicked(monkeypatch):
    """The redesigned menu's finished bar reads "Collect", so ready badges were gathered for instead of claimed."""
    cards = [(bbox, ("Collect" if text == "Complete!" else text, conf)) for bbox, (text, conf) in CARDS]
    result = _find(monkeypatch, "pepper", cards)
    assert (result["status"], result["click_x"], result["click_y"]) == ("claimable", 160, 442)
    assert _find(monkeypatch, "coconut", cards)["status"] == "incomplete"


@pytest.mark.parametrize("reads, clicks, message", [
    ([("incomplete", "master")], [(168, 857)], "Claimed Pepper reward"),
    ([("claimable", "ace"), ("incomplete", "master")], [(168, 857), (170, 860)], "Claimed Pepper reward"),
    ([("claimable", "ace")] * 2, [(168, 857), (170, 860)], "Couldn't claim Pepper reward"),
])
def test_claim_checks_the_badge_and_retries_a_missed_click(monkeypatch, reads, clicks, message):
    """A click that missed the bar was still reported as claimed."""
    moves, logs, pending = [], [], list(reads)
    monkeypatch.setattr(badges, "mouse", SimpleNamespace(
        moveTo=lambda x, y: moves.append((x, y)), moveBy=lambda x, y: None, click=lambda: None))
    monkeypatch.setattr(badges, "time", SimpleNamespace(sleep=lambda seconds: None))
    menu = _Menu()
    menu.logger = SimpleNamespace(webhook=lambda title, text, *args, **kwargs: logs.append(text))
    menu.captureBadgeWatchScreen = lambda: None

    def find(name, **kwargs):
        status, tier = pending.pop(0)
        return {"status": status, "tier": tier, "click_x": 170, "click_y": 710, "display_name": "Pepper"}

    menu.findBadge = find
    result = menu.claimBadgeReward("pepper", {"status": "claimable", "tier": "ace", "click_x": 168, "click_y": 707, "display_name": "Pepper"})
    assert moves == clicks
    assert logs == [message]
    assert (result["status"], result["tier"]) == reads[-1]
