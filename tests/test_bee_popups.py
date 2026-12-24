"""Vicious Bee and Windy Bee announcements: the old one-line chat messages and the new popups that wrap onto two lines."""
from types import SimpleNamespace

import numpy as np
import pytest

import modules.screen.ocr as ocr
from modules.macro.events import EventDetectionMixin
from modules.macro.screen import ScreenMixin
from modules.macro.vicious import ViciousMixin

ATTACK = "Vicious Bee is attacking"


def line(text, left, top, width=400, height=30):
    return [[[left, top], [left + width, top], [left + width, top + height], [left, top + height]], (text, 1.0)]


def fight(monkeypatch, lines, field="spider"):
    monkeypatch.setattr(ocr, "ocrRead", lambda image: lines)
    macro = ViciousMixin()
    macro.viciousField = field
    return macro._viciousAnnouncementCounts(np.zeros((1080, 1920, 3), np.uint8))


@pytest.mark.parametrize("lines, attacks", [
    # old: one line
    ([line("TA Vicious Bee is attacking Player1 in the Spider Field!", 100, 100, 800)], 1),
    ([line("Player2: Vicious Bee is attacking me in the Spider Field", 100, 100, 800)], 0),
    ([line("Vicious Bee is attacking Player1 in the Rose Field!", 100, 100, 800)], 0),
    # new: wrapped
    ([line(ATTACK, 1500, 1100), line("Player1 in the Spider Field!", 1480, 1135, 440)], 1),
    ([line("[A] " + ATTACK, 100, 100), line("Player1 in the Spider Field!", 100, 135)], 1),
    ([line(ATTACK, 1500, 1100), line("Player1 in the Rose Field!", 1480, 1135, 440)], 0),
    ([line("Player2: " + ATTACK, 100, 100), line("me in the Spider Field", 100, 135)], 0),
    # other text between the two lines by height, but beside them
    ([line(ATTACK, 1500, 1100), line("1:25", 900, 1110, 80), line("Player1 in the Spider Field!", 1480, 1135, 440)], 1),
    ([line(ATTACK, 1500, 1100), line("Player2: hi", 100, 1120), line("Player1 in the Spider Field!", 1480, 1135, 440)], 1),
    # text far below is not the rest of the line
    ([line(ATTACK, 1500, 1100), line("Player1 in the Spider Field!", 1480, 1300, 440)], 0),
    ([[[""], ["", 0]]], 0),
])
def test_fight_check_counts_attacks(monkeypatch, lines, attacks):
    assert fight(monkeypatch, lines)["vicsummon"] == attacks


@pytest.mark.parametrize("prefix", ("", "TA ", "[A] "))
def test_fight_check_counts_defeats_and_stingers(monkeypatch, prefix):
    counts = fight(monkeypatch, [line(prefix + "Vicious Bee has been defeated!", 100, 100), line("+12 Stingers (from Vicious Bee)", 100, 140)])
    assert (counts["vicdead"], counts["stingers"]) == (1, 12)


@pytest.mark.parametrize("text", (
    "vicious bee is attacking player1 in the spider field!",
    "vicious bee is attackingplayer1 in the spider field!",
))
def test_vicious_announcement(text):
    macro = ViciousMixin()
    macro.viciousSearchesAllFields = lambda: True
    macro.detectViciousAnnouncement(text, 5)
    assert macro._viciousAttackTarget == ("spider", 5)


@pytest.mark.parametrize("text", (
    "player1 found windy bee in the mountain top field!",
    "player1 found windy beein the mountain top field!",
))
def test_windy_announcement(text):
    alerts = []
    macro = EventDetectionMixin()
    macro.windyBeeLastAnnounced = {}
    macro.logger = SimpleNamespace(webhook=lambda title, message, *args, **kwargs: alerts.append(message))
    macro.detectWindyBeeAnnouncement(text, 10_000)
    assert alerts == ["Spawn detected in Mountain Top Field"]


def test_only_the_announcement_scan_reads_the_popup_area(monkeypatch):
    """The larger area takes longer to read, and a popup's field could be taken for a dice result."""
    areas = []
    monkeypatch.setattr(ocr, "mw", 1920)
    monkeypatch.setattr(ocr, "mh", 1080)
    monkeypatch.setattr(ocr, "mssScreenshot", lambda *area: areas.append(area))
    monkeypatch.setattr(ocr, "ocrFunc", lambda image: [])

    class Macro(ScreenMixin, EventDetectionMixin):
        serverGeneration = 0
        lastBlueTextScan = 0
        status = SimpleNamespace(value="")
        setdat = {"ping_windy_bee": True}

        def detectWindyBeeAnnouncement(self, text, now):
            pass

    ocr.readBlueText()
    Macro().readBlueText()
    Macro().scanBlueTextAnnouncements()
    assert areas == [(1440, 720, 480, 360)] * 2 + [(1440, 486, 480, 594)]
