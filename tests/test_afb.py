from unittest import mock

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


def test_missing_glitter_goes_back_to_dice(monkeypatch):
    """Glitter that ran out was reported as used, or kept interrupting every gather."""
    monkeypatch.setattr("modules.macro.afb.is_stopped", lambda: False)
    host = mock.Mock(AFBglitter=True, cAFBglitter=True, converting=False)
    host.findItemInInventory.return_value = None
    host.useItemInInventory.return_value = False
    assert AFBMixin._AFBApplyGlitter(host, "rose", 0) is False
    assert host.AFBglitter is False
    assert host.cAFBglitter is False
    host.saveAFB.assert_not_called()
    host.reset.assert_called_once_with(convert=True)


def test_missing_glitter_during_convert_returns_to_hive_without_nested_convert(monkeypatch):
    """When Glitter runs out during convert(), return to the hive so convert() resumes there."""
    monkeypatch.setattr("modules.macro.afb.is_stopped", lambda: False)
    host = mock.Mock(AFBglitter=True, cAFBglitter=True, converting=True)
    host.findItemInInventory.return_value = None
    host.useItemInInventory.return_value = False
    assert AFBMixin._AFBApplyGlitter(host, "rose", 0) is False
    assert host.AFBglitter is False
    assert host.cAFBglitter is False
    host.saveAFB.assert_not_called()
    host.reset.assert_called_once_with(convert=False)


def test_missing_glitter_when_stopped_does_not_reset(monkeypatch):
    stopped = [False]
    monkeypatch.setattr("modules.macro.afb.is_stopped", lambda: stopped[0])
    host = mock.Mock(AFBglitter=True, cAFBglitter=True, converting=True)
    host.findItemInInventory.return_value = None
    host.useItemInInventory.return_value = False

    def stop_on_webhook(*_args, **_kwargs):
        # Stop after the pre-existing post-join check so the guard before self.reset() is exercised.
        if len(_args) > 1 and "Not found" in str(_args[1]):
            stopped[0] = True

    host.logger.webhook.side_effect = stop_on_webhook
    assert AFBMixin._AFBApplyGlitter(host, "rose", 0) is False
    host.reset.assert_not_called()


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
