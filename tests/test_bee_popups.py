"""Vicious Bee and Windy Bee announcements: the old one-line chat messages and the new popups that wrap onto two lines."""
from types import SimpleNamespace

import numpy as np
import pytest

import modules.screen.ocr as ocr
from modules.macro.events import EventDetectionMixin
from modules.macro.screen import ScreenMixin
from modules.macro.sprouts import SproutMixin
from modules.macro.vicious import ViciousMixin

ALL_FIELDS = ["pepper", "mountain top", "rose", "cactus", "spider"]

ATTACK = "Vicious Bee is attacking"


def line(text, left, top, width=400, height=30):
    return [[[left, top], [left + width, top], [left + width, top + height], [left, top + height]], (text, 1.0)]


def fight(monkeypatch, lines, field="spider", popup=()):
    """Counts with these lines in chat and, for popup, in the strip at the right edge that is read first."""
    reads = [list(popup), lines] if popup else [lines]
    monkeypatch.setattr(ocr, "ocrRead", lambda image: reads.pop(0))
    macro = ViciousMixin()
    macro.viciousField = field
    return macro._viciousAnnouncementCounts(np.zeros((1080, 1920, 3), np.uint8), includePopup=bool(popup))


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
    # a long name pushes the field onto a third line
    ([line(ATTACK, 1500, 1100), line("Player1 in the", 1480, 1135, 440), line("Spider Field!", 1500, 1170)], 1),
    ([line(ATTACK, 1500, 1100), line("Player1 in the Rose", 1480, 1135, 440), line("Field!", 1500, 1170)], 0),
    ([line(ATTACK + " fieldfan", 1500, 1100), line("in the Spider Field!", 1480, 1135, 440)], 1),
    # the Windows reader drops spaces and takes "!" for a letter
    ([line(ATTACK, 1500, 1100), line("Player1 inthe SpiderFieldl", 1480, 1135, 440)], 1),
    # text far below is not the rest of the line
    ([line(ATTACK, 1500, 1100), line("Player1 in the Spider Field!", 1480, 1300, 440)], 0),
    ([[[""], ["", 0]]], 0),
])
def test_fight_check_counts_attacks(monkeypatch, lines, attacks):
    assert fight(monkeypatch, lines)["vicsummon"] == attacks


def test_fight_check_matches_a_field_name_wrapped_in_the_middle(monkeypatch):
    lines = [line(ATTACK, 1500, 1100), line("Player1 in the Mountain", 1480, 1135, 440), line("Top Field!", 1500, 1170)]
    assert fight(monkeypatch, lines, "mountain top")["vicsummon"] == 1


def test_fight_check_counts_the_popup(monkeypatch):
    popup = [line(ATTACK + " Player1", 40, 60), line("in the Spider Field!", 60, 95)]
    assert fight(monkeypatch, [], popup=popup)["vicsummon"] == 1
    assert fight(monkeypatch, [], "rose", popup=popup)["vicsummon"] == 0


def test_only_the_attack_check_reads_the_popup_strip(monkeypatch):
    """The strip has to cover the popup, from 48% to 67% of the height, and chat is still read from the top half."""
    sizes = []
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[int(1080 * 0.48):int(1080 * 0.67), 1690:] = 255
    monkeypatch.setattr(ocr, "ocrRead", lambda image: sizes.append((image.size, int((np.asarray(image)[..., 0] > 200).sum()))) or [])
    macro = ViciousMixin()
    macro._viciousAnnouncementBaseline = {}
    macro.viciousNotification("vicsummon", frame)
    (strip, popupPixels), (chat, _) = sizes
    assert chat == (1920, 1080) and strip[0] == 960
    assert popupPixels == pytest.approx((int(1080 * 0.67) - int(1080 * 0.48)) * 230 * 4, rel=0.02)
    sizes.clear()
    macro.viciousNotification("vicdead", frame)
    assert [size for size, _ in sizes] == [(1920, 1080)]


def test_live_attack_check_captures_down_past_the_popup(monkeypatch):
    areas = []

    def capture(x, y, width, height):
        areas.append((x, y, width, height))
        return np.zeros((height, width, 4), np.uint8)

    monkeypatch.setattr("modules.screen.screenshot.mssScreenshotNP", capture)
    monkeypatch.setattr(ocr, "ocrRead", lambda image: [])
    macro = ViciousMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=63, mw=1920, mh=1000)
    macro._viciousAnnouncementCounts(includePopup=True)
    macro._viciousAnnouncementCounts()
    assert areas == [(960, 63, 960, 700), (960, 63, 960, 500)]


def test_fight_check_counts_a_defeat_after_a_bracketed_icon(monkeypatch):
    assert fight(monkeypatch, [line("[A] Vicious Bee has been defeated!", 100, 100)])["vicdead"] == 1


@pytest.mark.parametrize("prefix", ("", "TA ", "[A] "))
def test_fight_check_counts_a_defeat_and_its_reward_once(monkeypatch, prefix):
    counts = fight(monkeypatch, [line(prefix + "Vicious Bee has been defeated!", 100, 100), line("+12 Stingers (from Vicious Bee)", 100, 140)])
    assert counts["vicdead"] == 1


@pytest.mark.parametrize("text, field", (
    ("vicious bee is attacking player1 in the spider field!", "spider"),
    ("vicious bee is attackingplayer1 in the spider field!", "spider"),
    ("vicious bee is attacking player1in the spider field!", "spider"),
    ("vicious bee is attackingplayer1 in thespider field!", "spider"),
    ("vicious bee is attackingplayer1 in the spider fieldl", "spider"),
    ("vicious bee is attackingplayer1 in the mountaintop field!", "mountain top"),
    ("vicious bee is attackingplayer1 in the mountain topfield!", "mountain top"),
    ("1:25vicious bee is attackingplayer1 in the rose fieldi+5 honey", "rose"),
    # numbers floating in the field are read between the lines
    ("vicious bee is attacking player1 20in the mountain 3top field!", "mountain top"),
))
def test_vicious_announcement(text, field):
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    macro.detectViciousAnnouncement(text, 5)
    assert macro._viciousAttackTarget == (field, 5)


def test_misread_popup_and_corner_message_are_one_attack():
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    corner = "vicious bee is attacking player1 in the spider field!"
    macro.detectViciousAnnouncement("vicious bee is attackingplayer1 in the splder fieldl" + corner, 5)
    assert macro._viciousAttackTarget == ("spider", 5)
    macro._viciousAttackTarget = None
    macro.detectViciousAnnouncement(corner, 6)
    assert macro._viciousAttackTarget is None


def test_the_same_attack_with_numbers_read_before_a_short_name():
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    macro.detectViciousAnnouncement("vicious bee is attacking bob in the spider field!", 5)
    macro._viciousAttackTarget = None
    macro.detectViciousAnnouncement("vicious bee is attacking20 23bob in the spider field!", 6)
    assert macro._viciousAttackTarget is None


@pytest.mark.parametrize("second, isNew", (
    ("vicious bee is attacking howsiang2212 in the spider field!", False),
    ("vicious bee is attacking builderman in the spider field!", True),
    ("vicious bee is attacking howsiang2212 in the rose field!", True),
))
def test_the_same_attack_with_the_player_misread(second, isNew):
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    macro.detectViciousAnnouncement("vicious bee is attackinghowsiang221z in the spider fieldl", 5)
    macro._viciousAttackTarget = None
    macro.detectViciousAnnouncement(second, 6)
    assert (macro._viciousAttackTarget is not None) == isNew


@pytest.mark.parametrize("popup", ("player1 in the splder fieldl", "player1", ""))
@pytest.mark.parametrize("corner", (
    "howsiang2212 found windy bee in the mountain top field!",
    "bob found windy bee in the rose field!",
    "a supreme sprout has appeared in the spider field!",
    "a sprout appeared in the spider field!",
    "bob planted a rare sprout in the rose field!",
    "bobfoundwindybeein therosefield!",
    "asprouthas appeared inthe spider field!",
    "bobplantedarare sproutin the rose field!",
    "+5 honey (from werewolf)bob found something in the rose field!",
))
def test_misread_popup_does_not_take_another_message_field(popup, corner):
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    macro.detectViciousAnnouncement("vicious bee is attacking" + popup + corner, 5)
    assert getattr(macro, "_viciousAttackTarget", None) is None


@pytest.mark.parametrize("player", ("sprout123", "abcdefghij_klmnopqrs", "implanted_", "windybee123", "sprouthaswings", "viciousbeefan", "foundwindy", "planted_a_sprout"))
def test_player_names_that_look_like_messages(player):
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    macro.detectViciousAnnouncement(f"vicious bee is attacking{player}in the spider field!", 5)
    assert macro._viciousAttackTarget == ("spider", 5)
    # The corner message is one line with spaces, and it is still the same attack.
    macro._viciousAttackTarget = None
    macro.detectViciousAnnouncement(f"vicious bee is attacking {player} in the spider field!", 6)
    assert macro._viciousAttackTarget is None


def test_popup_and_corner_message_are_one_attack():
    """The corner message can stay after the popup closes, and it must not send the macro back to the same bee."""
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    macro.detectViciousAnnouncement("vicious bee is attackingplayer1 in the spider field!", 5)
    macro._viciousAttackTarget = None
    macro.detectViciousAnnouncement("vicious bee is attacking player1 20in the spider field!", 6)
    assert macro._viciousAttackTarget is None


@pytest.mark.parametrize("text, field", (
    ("player1 found windy bee in the mountain top field!", "Mountain Top"),
    ("player1 found windy beein the mountain top field!", "Mountain Top"),
    ("player1found windy bee in the mountaintop fieldl", "Mountain Top"),
    ("player1 found windy bee inthe blue flowerfieldi", "Blue Flower"),
    ("player1 found windy bee in the pumpkin patch!", "Pumpkin"),
    ("player1 found windy bee20in the spider 3field!", "Spider"),
    ("player1 found windy bee in the pine tree forest!", "Pine Tree"),
    # the popup is misread and the corner message below it is not
    ("player1 found windy beein the kountain top fieldi82player1 found windy bee in the mountain top field?", "Mountain Top"),
    ("player1 found windy beein the mountain top fie1dplayer1 found windy bee in the mountain top field!", "Mountain Top"),
    ("player1 found windy beein the mountain top field!player1 found windy bee in the mountain top field!", "Mountain Top"),
))
def test_windy_announcement(text, field):
    alerts = []
    macro = EventDetectionMixin()
    macro.windyBeeLastAnnounced = {}
    macro.logger = SimpleNamespace(webhook=lambda title, message, *args, **kwargs: alerts.append(message))
    macro.detectWindyBeeAnnouncement(text, 10_000)
    assert alerts == [f"Spawn detected in {field} Field"]


@pytest.mark.parametrize("left,top", [(0, 0), (1920, -200)], ids=["main-monitor", "second-monitor"])
def test_only_the_announcement_scan_reads_the_popup_area(monkeypatch, left, top):
    """The larger area takes longer to read, and a popup's field could be taken for a dice result.
    Both areas follow the Roblox window, which can be on another monitor."""
    areas = []
    window = SimpleNamespace(mx=left, my=top, mw=1920, mh=1080)
    monkeypatch.setattr(ocr, "mssScreenshot", lambda *area: areas.append(area))
    monkeypatch.setattr(ocr, "ocrFunc", lambda image: [])

    class Macro(ScreenMixin, EventDetectionMixin):
        serverGeneration = 0
        lastBlueTextScan = 0
        status = SimpleNamespace(value="")
        setdat = {"ping_windy_bee": True}
        robloxWindow = window

        def detectWindyBeeAnnouncement(self, text, now):
            pass

        def stingerHuntOn(self):
            return False

    ocr.readBlueText(window)
    Macro().readBlueText()
    Macro().scanBlueTextAnnouncements()
    assert areas == [(left + 1440, top + 720, 480, 360)] * 2 + [(left + 1440, top + 486, 480, 594)]


def test_popup_text_never_reaches_the_sprout_check(monkeypatch):
    """The sprout check reuses a read for 0.35 s. A player's name in a popup must not look like a finished sprout."""
    clock = [100.0]
    corner = [""]
    monkeypatch.setattr("modules.macro.screen.time", SimpleNamespace(monotonic=lambda: clock[0], time=lambda: clock[0]))
    monkeypatch.setattr("modules.macro.sprouts.time", SimpleNamespace(monotonic=lambda: clock[0], time=lambda: clock[0]))
    monkeypatch.setattr(ocr, "readBlueText", lambda window, popups=False: ("Vicious Bee is attackingSprout123 in the Rose Field!" if popups else "") + corner[0])

    class Macro(ScreenMixin, SproutMixin):
        serverGeneration = 0
        robloxWindow = None

    macro = Macro()
    assert "sprout123" in macro.readBlueText(includePopups=True)
    clock[0] += 0.05
    assert macro.blueSproutMessageInfo() is None
    # A popup read doesn't replace the corner read either, before or after that one expires.
    corner[0] = "+5 Honey (from Sprout)"
    clock[0] += 0.4
    assert macro.blueSproutMessageInfo()["text"] == "+5 honey (from sprout)"
    corner[0] = ""
    macro.readBlueText(includePopups=True)
    clock[0] += 0.05
    assert macro.blueSproutMessageInfo()["text"] == "+5 honey (from sprout)"
    clock[0] += 0.4
    assert macro.blueSproutMessageInfo() is None


def test_a_defeated_bee_is_not_travelled_to():
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    # Both strings are the popup area as read in a live game, 32 seconds apart.
    macro.detectViciousAnnouncement("65:09:38:17es₴a vicious bee is attacking luckyduckling56 in the pepper patch! a", 5)
    assert macro._viciousAttackTarget == ("pepper", 5)
    macro.detectViciousAnnouncement("65:09:37:46the hive balloon granted balloon blessing x21!• vicious bee has been defeated!", 37)
    assert macro._viciousAttackTarget is None


def test_only_a_defeat_after_the_attack_cancels_it():
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    attack = "vicious bee is attacking bob in the rose field!"
    macro.detectViciousAnnouncement("vicious bee has been defeated!" + attack, 5)
    assert macro._viciousAttackTarget == ("rose", 5)
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    macro.detectViciousAnnouncement(attack + "vicious bee has been defeated!", 5)
    assert getattr(macro, "_viciousAttackTarget", None) is None


def test_a_new_attack_above_an_old_defeat_is_kept():
    macro = ViciousMixin()
    macro.vicFields = ALL_FIELDS
    defeat = "vicious bee has been defeated!"
    macro.detectViciousAnnouncement(defeat, 5)
    macro.detectViciousAnnouncement("vicious bee is attacking bob in the rose field!" + defeat, 9)
    assert macro._viciousAttackTarget == ("rose", 9)


STINGERS = "+4 Stingers (from Vicious Bee)"


@pytest.mark.parametrize("lines, records", (
    ([line("Vicious Bee has been defeated!", 100, 100), line(STINGERS, 100, 140)], 1),
    # someone else killed it before we arrived
    ([line("Vicious Bee has been defeated!", 100, 100)], 0),
    # a Gifted bee has its own daily bonus
    ([line("Gifted Vicious Bee has been defeated!", 100, 100), line(STINGERS, 100, 140)], 0),
))
def test_only_our_own_stingers_start_the_daily_bonus_wait(monkeypatch, lines, records):
    monkeypatch.setattr(ocr, "ocrRead", lambda image: lines)
    macro = ViciousMixin()
    macro._viciousAnnouncementBaseline = {}
    saved = []
    macro.hasRespawned = lambda *_args: True
    macro.saveTiming = saved.append
    macro.hourlyReport = SimpleNamespace(addHourlyStat=lambda *_args: None)
    assert macro.viciousNotification("vicdead", np.zeros((1080, 1920, 3), np.uint8))
    macro.viciousRecordDefeat()
    assert len(saved) == records
