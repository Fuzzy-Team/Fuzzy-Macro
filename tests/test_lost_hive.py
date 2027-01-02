from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PIL import Image

from modules.macro import hive, rejoin
from test_rejoin_offline import rejoining


@pytest.fixture
def macro(monkeypatch):
    """The real reset() and convert(), on a screen where nothing is found unless a test says so."""
    clock = [0.0]

    def sleep(seconds):
        clock[0] += seconds

    def now():
        clock[0] += 0.1
        return clock[0]

    monkeypatch.setattr(hive, "time", SimpleNamespace(time=now, sleep=sleep))
    monkeypatch.setattr(hive, "mouse", MagicMock())
    monkeypatch.setattr(hive, "is_stopped", lambda: False)
    monkeypatch.setattr(hive, "locateImageOnScreen", lambda *args, **kwargs: None)
    monkeypatch.setattr(hive, "mssScreenshot", lambda x, y, w, h: Image.new("RGB", (w, h)))

    class Macro(hive.HiveMixin):
        def __getattr__(self, name):
            value = MagicMock(name=name)
            setattr(self, name, value)
            return value

    host = Macro()
    host.setdat = {"hive_number": 3}
    host.robloxWindow = MagicMock(mx=0, my=0, mw=1440, mh=900, multi=2)
    host.startHoneyUnchecked = False
    host.spinToFaceHive = MagicMock(return_value=False)  # the respawn isn't at a hive
    host.isBesideEImage.return_value = False
    host.isMakeHoneyPrompt.return_value = False
    host._respawnButton = MagicMock(return_value=None)  # never read the real screen
    return host


def test_the_respawn_button_is_clicked_once_the_box_shows(macro):
    macro._respawnButton.side_effect = [None] * 12 + [(600, 450)]  # a slow Esc menu
    macro.reset(convert=False)
    macro._clickNoAt.assert_called_once_with((600, 450))
    pressed = [call.args[0] for call in macro.keyboard.press.call_args_list]
    assert pressed.count("r") > 1 and "enter" not in pressed


def test_a_box_that_cannot_be_read_is_answered_with_keys(macro, monkeypatch):
    monkeypatch.setattr(hive, "locateImageOnScreen", lambda image, x, y, w, h, threshold, **options:
                        (1, (0, 0)) if image == "empty health" and threshold == 0.8 else None)
    macro.adjustImage = lambda folder, name: "empty health" if name == "emptyhealth_new" else name
    macro.reset(convert=False)
    pressed = [call.args[0] for call in macro.keyboard.press.call_args_list]
    assert pressed.count("enter") == 2
    assert macro.respawnButtonUnreadable  # the reset worked, so don't wait for the box again
    macro._respawnButton.reset_mock()
    macro.reset(convert=False)
    assert not macro._respawnButton.called


@pytest.mark.parametrize("texts, found", [
    (["Are you sure you want to respawn your character?", "Respawn", "Don't Respawn"], True),
    # what the Windows reader made of the same box
    (["Are you sure you want to respawn your character?", "Rcspown", 'Don"t Rcspown'], True),
    (["Are you sure you want to leave the experience?", "Leave", "Don't Leave"], False),
    (["Respawn (R)", "Resume"], False),
    (["Respawn"], False),
])
def test_only_the_confirm_box_counts(macro, monkeypatch, texts, found):
    # each text sits 50px below the one before, so only the Respawn button's own position matches
    boxes = [[(100, y), (180, y), (180, y + 20), (100, y + 20)] for y in range(150, 150 + 50 * len(texts), 50)]
    monkeypatch.setattr(hive, "mssScreenshot", lambda *args: None)
    monkeypatch.setattr(hive.ocr, "ocrRead", lambda image: [[box, (text, 1.0)] for box, text in zip(boxes, texts)])
    position = hive.HiveMixin._respawnButton(macro)
    assert position == ((720 - 350 + 70, 450 - 220 + 105) if found else None)


@pytest.mark.parametrize("convert", [True, False])
def test_resets_that_keep_missing_the_hive_rejoin(macro, convert):
    """The game can move the player to another server with no disconnect message, where no hive is theirs."""
    results = [macro.reset(convert=convert) for _ in range(2)]
    assert not macro.rejoin.called
    macro.rejoin.return_value = True
    assert macro.reset(convert=convert) is True
    assert macro.rejoin.call_count == 1
    assert results == ([False, False] if convert else [True, True])
    macro.reset(convert=convert)
    assert macro.rejoin.call_count == 1  # counting starts again


def test_a_reset_that_ends_at_the_hive_starts_the_count_again(macro):
    for atHive in (False, False, True, False, False):
        macro.spinToFaceHive.return_value = atHive
        macro.reset(convert=False)
    assert not macro.rejoin.called


@pytest.mark.parametrize("convert, prompt", [(True, "isBesideEImage"), (False, "isMakeHoneyPrompt")])
def test_no_rejoin_when_the_walk_back_finds_the_hive(macro, convert, prompt):
    """Missing the respawn pad alone isn't enough: a Make Honey prompt at the player's slot shows the hive is theirs."""
    if convert:  # stands in for a conversion: the real one reports the hive when it sees the prompt
        macro._tryConvert = lambda bypass=False, forced=None, honeyAtClaim=None: macro.noteHiveSeen() or True
    getattr(macro, prompt).return_value = True
    for _ in range(9):
        macro.reset(convert=convert)
    assert not macro.rejoin.called


def test_seeing_the_hive_prompt_starts_the_count_again(macro):
    macro.reset(convert=False)
    macro.reset(convert=False)
    macro.isBesideEImage.return_value = True
    macro.getTextBesideE.return_value = ""
    macro.getHoney.side_effect = StopIteration  # past the prompt check is enough
    with pytest.raises(StopIteration):
        macro.convert()
    macro.reset(convert=False)
    assert not macro.rejoin.called


def test_a_server_joined_without_a_claim_never_rejoins(macro):
    macro.resetsWithoutHive = None
    for _ in range(9):
        macro.reset(convert=False)
    assert not macro.rejoin.called and macro.resetsWithoutHive is None


@pytest.mark.parametrize("claimHive, count", [(True, 0), (False, None)])
def test_a_rejoin_says_whether_this_server_should_have_a_hive(monkeypatch, claimHive, count):
    macro, _ = rejoining(monkeypatch, online=lambda t: True)
    macro._rejoin = lambda *args: rejoin.RejoinMixin._rejoin(macro, *args)
    assert rejoin.RejoinMixin.rejoin(macro, claimHive=claimHive)
    assert macro.resetsWithoutHive == count


def test_the_text_check_stops_a_converting_reset_from_rejoining(macro):
    """convert() only looks for the Make Honey image, so the text check gets a say before the rejoin."""
    converted = []
    macro._tryConvert = lambda bypass=False, forced=None, honeyAtClaim=None: converted.append(bypass) or (True if bypass else None)
    macro.isMakeHoneyPrompt.return_value = True
    results = [macro.reset(convert=True) for _ in range(3)]
    assert not macro.rejoin.called and macro.resetsWithoutHive == 0
    assert results == [False, False, True] and converted == [False, False, False, True]


def test_a_resync_that_finds_the_hive_starts_the_count_again(macro, monkeypatch):
    monkeypatch.setattr(hive.settingsManager, "saveGeneralSetting", lambda *args: None)
    macro.resetsWithoutHive = 2
    macro.reset = lambda **kwargs: True
    macro.isMakeHoneyPrompt.return_value = True
    assert macro.resyncHiveSlotFromHive()
    assert macro.resetsWithoutHive == 0


def test_a_missing_pad_prompt_does_not_walk_past_the_next_hive(monkeypatch):
    monkeypatch.setattr(hive, "sys", SimpleNamespace(platform="darwin"))
    host = MagicMock(hiveSlotTiles=9.75)
    host.anyHivePromptVisible.return_value = False
    host.hivePromptKind.return_value = None
    host.keyboard.tileWait.return_value = True
    ticks = iter(range(30))
    monkeypatch.setattr(hive.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(hive.time, "sleep", lambda seconds: None)
    assert hive.HiveMixin.moveToNextHiveSlot(host, 2, "a") == 0
    assert host.keyboard.tileWait.call_args.args == (9.75,)
    host.keyboard.keyUp.assert_any_call("a", False)


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_running_out_of_time_on_the_old_pad_does_not_claim_it_as_the_next_hive(monkeypatch, platform):
    """After a pause the walk can end before the player has left the pad it started on."""
    monkeypatch.setattr(hive, "sys", SimpleNamespace(platform=platform))
    host = MagicMock(hiveSlotTiles=9.75)
    host.anyHivePromptVisible.return_value = True
    host.hivePromptKind.return_value = "claim"
    host.keyboard.tileWait.side_effect = lambda tiles, until: any(until() for _ in range(30))
    ticks = iter(range(100))
    monkeypatch.setattr(hive.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(hive.time, "sleep", lambda seconds: None)
    assert hive.HiveMixin.moveToNextHiveSlot(host, 2, "a", {3}) == 0
    host.tryClaimHiveSlot.assert_not_called()


@pytest.mark.parametrize("frames, expected", [
    ([[1, 5], [5], [5]], [5]),
    ([[1, 4, 5], [4, 6], [4, 5, 6]], [4, 5, 6]),
    ([[], [6], [6]], [6]),
    ([[1], [1]], [1]),
])
def test_spawn_detection_requires_repeat_sightings(monkeypatch, frames, expected):
    host = hive.HiveMixin()
    host.detectOpenHiveSlotsFromSpawn = MagicMock(side_effect=frames)
    monkeypatch.setattr(hive.time, "sleep", lambda seconds: None)
    assert host.confirmOpenHiveSlots() == expected


YELLOW, SNOW = (200, 160, 20), (190, 215, 235)


@pytest.mark.parametrize("left, right, turns", [
    (YELLOW, YELLOW, []),
    (YELLOW, SNOW, [",", ","]),
    (SNOW, YELLOW, [".", "."]),
    (SNOW, SNOW, []),  # can't tell, such as at night, so the view stays
])
def test_a_sideways_respawn_turns_to_face_the_hive(macro, monkeypatch, left, right, turns):
    """The pad is at the bottom of the screen from every side, so it can't tell a sideways view from the right one."""
    monkeypatch.setattr(hive, "mssScreenshot", lambda x, y, w, h: Image.new("RGB", (w, h), left if x < 720 else right))
    macro.spinToFaceHive.return_value = True
    macro.reset(convert=False)
    pressed = [call.args[0] for call in macro.keyboard.press.call_args_list]
    assert [key for key in pressed if key in ",."] == turns
    assert pressed[-8:] == ["o"] * 8  # the walls are read before zooming out


@pytest.mark.parametrize("slot, left, right, turns", [
    (1, YELLOW, SNOW, []),  # facing hive 1 in a hive skin: hive 2 on the left, no hive on the right
    (1, SNOW, YELLOW, [".", "."]),
    (6, SNOW, YELLOW, []),
    (6, YELLOW, SNOW, [",", ","]),
])
def test_facing_an_end_hive_with_a_skin_is_not_taken_for_sideways(macro, monkeypatch, slot, left, right, turns):
    monkeypatch.setattr(hive, "mssScreenshot", lambda x, y, w, h: Image.new("RGB", (w, h), left if x < 720 else right))
    macro.setdat["hive_number"] = slot
    macro.turnFromHiveSide()
    assert [call.args[0] for call in macro.keyboard.press.call_args_list] == turns


def test_a_stop_while_reading_the_walls_presses_nothing(macro, monkeypatch):
    stopped = []

    def capture(x, y, w, h):
        stopped.append(True)
        return Image.new("RGB", (w, h), YELLOW if x < 720 else SNOW)

    monkeypatch.setattr(hive, "mssScreenshot", capture)
    monkeypatch.setattr(hive, "is_stopped", lambda: bool(stopped))
    macro.turnFromHiveSide()
    assert stopped and not macro.keyboard.press.called


def test_a_window_too_narrow_for_the_walls_is_not_judged(macro, monkeypatch):
    """Beside a narrow window is the desktop, which could be yellow on one side."""
    macro.robloxWindow.mw = 740
    capture = MagicMock()
    monkeypatch.setattr(hive, "mssScreenshot", capture)
    macro.turnFromHiveSide()
    assert not capture.called and not macro.keyboard.press.called


def test_a_stop_during_the_first_turn_skips_the_second(macro, monkeypatch):
    monkeypatch.setattr(hive, "mssScreenshot", lambda x, y, w, h: Image.new("RGB", (w, h), YELLOW if x < 720 else SNOW))
    monkeypatch.setattr(hive, "is_stopped", lambda: macro.keyboard.press.called)
    macro.turnFromHiveSide()
    assert macro.keyboard.press.call_count == 1


def test_a_wall_hidden_for_a_moment_does_not_turn_the_camera(macro, monkeypatch):
    views = iter([YELLOW, SNOW, YELLOW, YELLOW])
    monkeypatch.setattr(hive, "mssScreenshot", lambda x, y, w, h: Image.new("RGB", (w, h), next(views)))
    macro.turnFromHiveSide()
    assert next(views, None) is None and not macro.keyboard.press.called


def test_a_stop_between_the_two_looks_takes_no_more_screenshots(macro, monkeypatch):
    capture = MagicMock(side_effect=lambda x, y, w, h: Image.new("RGB", (w, h), YELLOW if x < 720 else SNOW))
    monkeypatch.setattr(hive, "mssScreenshot", capture)
    monkeypatch.setattr(hive, "is_stopped", lambda: capture.call_count >= 2)
    macro.turnFromHiveSide()
    assert capture.call_count == 2 and not macro.keyboard.press.called


@pytest.mark.parametrize("pad, covered, left, right, found", [
    (True, 0, SNOW, SNOW, True),
    (True, 200, YELLOW, YELLOW, True),  # a pet or tokens over the middle of the pad
    (True, 200, SNOW, SNOW, False),  # white beside the middle, but no hive around it
    (True, 200, YELLOW, SNOW, False),
    (False, 0, YELLOW, YELLOW, False),  # facing away from the hive there is no pad
])
def test_a_covered_respawn_pad_still_counts_between_the_hive_walls(macro, monkeypatch, pad, covered, left, right, found):
    window = Image.new("RGB", (1440, 900), left)
    window.paste(right, (720, 0, 1440, 900))
    window.paste((235, 235, 235) if pad else (200, 130, 10), (420, 600, 1020, 900))
    window.paste((40, 30, 25), (720 - covered//2, 600, 720 + covered//2, 900))
    monkeypatch.setattr(hive, "mssScreenshot", lambda x, y, w, h: window.crop((x, y, x+w, y+h)))
    del macro.spinToFaceHive  # the real one
    macro.noteHiveSeen = MagicMock()
    macro.reset(convert=False)
    assert macro.noteHiveSeen.called is found
