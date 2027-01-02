from unittest import mock

import pytest
from hypothesis import example, given, strategies as st

from modules.macro.afb import AFBMixin
from modules.macro.game_data import startLocationDimensions

FIELDS = ["bamboo", "cactus", "clover", "dandelion", "mushroom", "pepper", "pumpkin", "rose", "spider", "stump",
          "sunflower", "coconut", "pine tree", "blue flower"]
LOOT_NAMES = ["Blueberry", "Honey", "Strawberry", "Pineapple", "Sunflower Seed"]


@given(boosted=st.sampled_from(FIELDS), loot_field=st.sampled_from(FIELDS), item=st.sampled_from(LOOT_NAMES),
       amount=st.sampled_from(["+1", "+25", "+1,250", "1", "12"]), suffix=st.sampled_from(["Field", "Forest"]),
       glued=st.booleans())


@example(boosted="bamboo", loot_field="pine tree", item="Blueberry", amount="+1", suffix="Forest", glued=True)
def test_loot_line_after_boost_message_never_adds_a_field(boosted, loot_field, item, amount, suffix, glued):
    """A loot line's source field (+1 Blueberry from Pine Tree Forest) must not be read as a boosted field."""
    text = f"The {boosted.title()} Field is now boosted!"
    loot = f"{amount} {item} (from {loot_field.title()} {suffix})"
    text = text + loot if glued else text + "\n" + loot
    assert AFBMixin()._extractAFBBoostedFields(text, list(startLocationDimensions.keys())) == [boosted]


@given(st.text(max_size=200))
def test_boost_field_extraction_never_crashes(text):
    """Any OCR feed text gives a list of known field names."""
    result = AFBMixin()._extractAFBBoostedFields(text, list(startLocationDimensions.keys()))
    assert set(result) <= set(startLocationDimensions.keys())


@pytest.mark.parametrize("converting", [False, True])
def test_missing_glitter_goes_back_to_dice(monkeypatch, converting):
    """Glitter that ran out was reported as used, or kept interrupting every gather.
    When it runs out during convert(), return to the hive so convert() resumes there."""
    monkeypatch.setattr("modules.macro.afb.is_stopped", lambda: False)
    host = mock.Mock(AFBglitter=True, cAFBglitter=True, converting=converting, inventorySearchCancelled=False)
    host.findItemInInventory.return_value = None
    host.useItemInInventory.return_value = False
    assert AFBMixin._AFBApplyGlitter(host, "rose", 0) is False
    assert host.AFBglitter is False
    assert host.cAFBglitter is False
    host.saveAFB.assert_not_called()
    host.reset.assert_called_once_with(convert=not converting)


def test_glitter_stays_due_after_a_search_without_roblox_in_front(monkeypatch):
    monkeypatch.setattr("modules.macro.afb.is_stopped", lambda: False)
    host = mock.Mock(AFBglitter=True, cAFBglitter=True, converting=False, inventorySearchCancelled=True)
    host.findItemInInventory.return_value = None
    host.useItemInInventory.return_value = False
    assert AFBMixin._AFBApplyGlitter(host, "rose", 0) is False
    assert host.AFBglitter is host.cAFBglitter is True


@pytest.mark.parametrize("cancelled", [False, True])
def test_only_missing_dice_start_the_cooldown(monkeypatch, cancelled):
    monkeypatch.setattr("modules.macro.afb.is_stopped", lambda: False)
    host = mock.Mock(AFBglitter=False, inventorySearchCancelled=cancelled,
                     setdat={"AFB_dice": "field dice", "Auto_Field_Boost": True, "AFB_attempts": 1})
    host._AFBTimeLimitReached.return_value = False
    host._getAFBTargetFields.return_value = ["rose"]
    host._AFBSlot.return_value = 0
    host.AFBGlitterReady.return_value = False
    host.findItemInInventory.return_value = None
    host._robloxInFront.return_value = False
    AFBMixin._AFBRun(host, False)
    assert host.saveAFB.called is not cancelled
    assert (mock.call("pagedown") in host.keyboard.press.call_args_list) is not cancelled


def test_convert_finished_after_a_midway_reset_still_counts_as_converted(monkeypatch):
    """Glitter running out during convert() sends the player back with reset(convert=False), which cleared
    alreadyConverted; the next gather then waited for the bees again although the bag had just been converted."""
    import time as real_time
    from types import SimpleNamespace

    from modules.macro.hive import HiveMixin

    monkeypatch.setattr("modules.macro.hive.time", SimpleNamespace(time=real_time.time, sleep=lambda _seconds: None))

    class Host(HiveMixin):
        pass

    host = Host()
    host.setdat = {"convert_balloon": "never", "convert_wait": 0, "Auto_Field_Boost": False, "inactive_honey_reset": False}
    host.keyboard = mock.Mock()
    host.logger = mock.Mock()
    host.hourlyReport = mock.Mock()
    host.enableNightDetection = False
    host.stingerHuntOn = lambda: False
    host.isBesideEImage = lambda name, screen=None: True
    host.isBesideE = lambda *args, **kwargs: True
    host.set_task_status = lambda *args, **kwargs: None
    host.clear_task_status = lambda: None
    host.liveGatherReportEnabled = lambda: False
    host.useQuestItems = lambda *args: None
    host.convertSecsToMinsAndSecs = lambda seconds: "0:00"
    host.checkPauseAndWait = lambda: False
    host.getTextBesideE = lambda: "pollen"  # the first check after starting sees the conversion finished

    def get_honey():
        host.alreadyConverted = False  # what reset(convert=False) did to the conversion AFB interrupted
        return 0

    host.getHoney = get_honey

    assert host.convert() is True
    assert host.alreadyConverted is True


@pytest.mark.parametrize("glitter, saved", [(True, {"AFB_dice_cd", "AFB_glitter_cd"}), (False, {"AFB_dice_cd"})])
def test_a_dice_timeout_waits_for_the_rebuff_time(monkeypatch, glitter, saved):
    """With Glitter on, its cooldown stayed due after a timeout, so AFB was called again after every task."""
    from types import SimpleNamespace

    now = [1000.0]
    clock = SimpleNamespace(time=lambda: now[0], monotonic=lambda: now[0],
                            sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))
    monkeypatch.setattr("modules.macro.afb.time", clock)
    monkeypatch.setattr("modules.macro.afb.is_stopped", lambda: False)

    class Host(AFBMixin):
        AFBglitter = cAFBglitter = cAFBDice = failed = AFBLIMIT = False
        setdat = {"Auto_Field_Boost": True, "AFB_rebuff": 15, "AFB_glitter": glitter, "AFB_dice": "Field Dice",
                  "AFB_field": "rose", "AFB_slotD": 1, "AFB_slotG": 2, "AFB_attempts": 1, "AFB_limit_on": False,
                  "AFB_limit": 0, "AFB_wait": 0}
        keyboard = pressHotbarSlot = mock.Mock()
        logger = mock.Mock()
        clear_task_status = lambda self: None

        def __init__(self):
            self.timings = {}

        def saveAFB(self, name):
            self.timings[name] = now[0]

        def hasAFBRespawned(self, name, cooldown):
            return now[0] - self.timings.get(name, 0) >= cooldown

        def blueTextImageSearch(self, _text):
            return False  # the boost message never shows

    host = Host()
    host.AFB()
    assert "Auto Field Boost: Timeout" in [call.args[1] for call in host.logger.webhook.call_args_list]
    assert set(host.timings) == saved


@pytest.mark.parametrize("rebuff, minutes", [(0, 15), ("", 15), (None, 15), (10, 10), (0.5, 0.5)])
def test_dice_wait_out_the_boost_when_the_rebuff_time_is_zero(rebuff, minutes):
    """At 0 the dice were always ready, so the macro rolled at the hive and hardly gathered."""
    class Host(AFBMixin):
        setdat = {"AFB_rebuff": rebuff, "AFB_dice": "field dice", "AFB_slotD": 1}
        hasAFBRespawned = lambda self, name, cooldown: since >= cooldown

    since = minutes * 60 - 1
    assert not Host().AFBDiceReady()
    since += 1
    assert Host().AFBDiceReady()


@pytest.mark.parametrize("rebuff, extra, minutes", [(15, 0, 13), (15, 30, 13), (0, 0, 13), (20, 0, 13), (10, 0, 10), (10, 30, 10.5)])
def test_glitter_is_used_while_the_dice_boost_is_still_active(rebuff, extra, minutes):
    """At 15 minutes the boost had already ended when the macro set off with the Glitter, so it extended nothing."""
    class Host(AFBMixin):
        AFBglitter = True
        setdat = {"AFB_rebuff": rebuff, "AFB_glitter": True, "AFB_slotG": 1}
        hasAFBRespawned = lambda self, name, cooldown: since >= cooldown

    since = minutes * 60 - 1
    assert not Host().AFBGlitterReady(extra)
    since += 1
    assert Host().AFBGlitterReady(extra)


def test_glitter_is_not_due_without_a_dice_boost_to_extend():
    """After a failed roll or a used Glitter the dice are next, so AFB isn't called for Glitter after every task."""
    class Host(AFBMixin):
        AFBglitter = False
        setdat = {"AFB_rebuff": 15, "AFB_glitter": True, "AFB_slotG": 1}
        hasAFBRespawned = lambda self, name, cooldown: True

    assert not Host().AFBGlitterReady()
