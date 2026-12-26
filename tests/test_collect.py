from unittest.mock import MagicMock

import pytest

from modules.macro import collectibles, game_data


@pytest.mark.parametrize("objective, prompt, maxed", [
    ("ant_pass_dispenser", "you already have 10 or moreant passes", True),
    ("robo_pass_dispenser", "you already have 10 or more robo passes", True),
    ("ant_pass_dispenser", "use free ant pass dispenser (1:20:00)", False),
])
def test_a_full_stock_of_passes_counts_as_arrived(objective, prompt, maxed, monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.setdat = {}
    macro.collectCooldowns = {objective: 100}
    macro.collectBackedOff = objective  # left by a failed try that a Reset cut short
    macro.cdTextToSecs.return_value = 4800
    macro.isBesideE.side_effect = lambda words, *_a, **_k: prompt if any(word in prompt for word in words) else False
    collectibles.CollectiblesMixin.collect(macro, objective)
    assert macro.runPath.call_count == 1  # no second trip
    assert macro.collectBackedOff is None
    macro.keyboard.walk.assert_not_called()
    # a cooldown read off the prompt is saved as the time left
    expected = {} if maxed else {"remaining": 4800}
    macro.saveTiming.assert_called_once_with(objective, **expected)
    said = " ".join(str(call.args[1]) for call in macro.logger.webhook.call_args_list)
    assert ("already have the most" in said) is maxed
    assert not any(call.args[:1] == ("e",) for call in macro.keyboard.press.call_args_list)


def test_another_prompt_saying_already_is_not_a_full_stock():
    words = game_data.collectData["ant_pass_dispenser"][0]
    assert not any(word in "you have already claimed this" for word in words)


def test_the_coconut_dispenser_waits_an_hour_after_three_failed_trips(monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    macro = MagicMock()
    macro.collectCooldowns = {"coconut_dispenser": 4 * 60 * 60}
    macro.isBesideE.return_value = False
    collectibles.CollectiblesMixin.collect(macro, "coconut_dispenser")
    assert macro.runPath.call_count == 3
    macro.saveTiming.assert_called_once_with("coconut_dispenser", remaining=60 * 60)
    assert macro.collectBackedOff == "coconut_dispenser"  # the retry rules count it as a failure
    macro.travelToField.return_value = False  # a Reset runs collect again, and the cannon can't be reached
    collectibles.CollectiblesMixin.collect(macro, "coconut_dispenser")
    assert macro.collectBackedOff == "coconut_dispenser"
    assert macro.collectCooldowns["coconut_dispenser"] == 4 * 60 * 60  # a later collect still waits the full time


@pytest.mark.parametrize("stickerFound", [True, False])
def test_sticker_stack_only_runs_out_of_tickets_when_it_used_one(monkeypatch, stickerFound):
    """With Sticker/Ticket, a sticker whose confirm box was missed turned Sticker Stack off with "No Tickets left"."""
    host = MagicMock()
    host.setdat = {"sticker_stack_item": "sticker/ticket", "sticker_stack": True, "sticker_stack_keep": ""}
    host.robloxWindow = MagicMock(mx=0, my=0, mw=1000, mh=800, multi=1)
    host.stickerOnKeepList.return_value = ""
    host.clickYes.return_value = False
    host.cdTextToSecs.return_value = 20 * 60
    saved = {}
    monkeypatch.setattr(collectibles, "mouse", MagicMock())
    monkeypatch.setattr(collectibles, "time", MagicMock(time=lambda: 0))
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "mssScreenshot", lambda *_args: None)
    monkeypatch.setattr(collectibles.ocr, "ocrRead", lambda _screen: [(None, ("(0:20:00)", 1))])
    monkeypatch.setattr(collectibles, "locateTransparentImagesOnScreen",
                        lambda *_args: [(1, (50, 50))] if stickerFound else [])
    monkeypatch.setattr(collectibles.settingsManager, "saveProfileSetting", saved.__setitem__)
    monkeypatch.setattr(collectibles.settingsManager, "saveUserText", lambda *_args: None)

    assert collectibles.CollectiblesMixin.claimStickerStack(host) is stickerFound
    assert saved == ({} if stickerFound else {"sticker_stack": False})
