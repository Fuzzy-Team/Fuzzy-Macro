"""What the mini window and Discord show while a rejoin finishes up at the hive."""
import itertools
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.macro import rejoin


def rejoining(monkeypatch):
    for name in ("mouse", "keyboard", "ocr", "appManager", "settingsManager", "heartbeat"):
        monkeypatch.setattr(rejoin, name, MagicMock())
    clock = itertools.count()
    waits = []
    monkeypatch.setattr(rejoin, "time", SimpleNamespace(time=lambda: next(clock), sleep=waits.append))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: False)
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(active=lambda: False, DisplayError=OSError))
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: None)
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: (3, None))
    monkeypatch.setattr(rejoin, "robloxReachable", lambda: True, raising=False)

    macro = MagicMock(setdat={}, skipServer=None, hiveClaimMisses=0, offline=False, stuckPlayers=set())
    macro._getRejoinServerLinks.return_value = []
    macro._loadingScreenShowing.side_effect = itertools.chain([True], itertools.repeat(False))
    macro._robloxHomeShowing.return_value = False
    macro._detectJoinError.return_value = macro._joinErrorFromDialog.return_value = None
    macro._applyJoinError.side_effect = lambda *args: rejoin.RejoinMixin._applyJoinError(macro, *args)
    macro.checkPauseAndWait.return_value = False
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600)
    macro._finish_rejoin.side_effect = lambda result, **kwargs: result
    return macro, waits


def test_the_rejoin_status_says_at_the_hive_once_the_hive_is_claimed(monkeypatch):
    macro, _ = rejoining(monkeypatch)
    shown = []
    macro.set_task_status.side_effect = lambda key, **presence: shown.append((key, presence.get("state")))
    macro.convert.side_effect = lambda **kwargs: shown.append("convert")

    assert rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, True, False, False, True)
    assert shown[-2:] == [("rejoining", "At the hive"), "convert"]


# what the text reader made of a real kick after rejoining within 30 seconds
STILL_SAVING = ("Disconnected You have been kicked by this experience or its moderators. Moderation message: "
                "This file is still saving on the previous server. Please rejoin in a few minutes. (Error Code: 267) Leave")


def test_a_kick_while_the_last_server_saves_waits_and_rejoins(monkeypatch):
    waits = []
    monkeypatch.setattr(rejoin, "time", SimpleNamespace(sleep=waits.append))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: False)
    for name in ("mouse", "keyboard"):
        monkeypatch.setattr(rejoin, name, MagicMock())
    macro = MagicMock(run=SimpleNamespace(value=2))
    joinError = rejoin.RejoinMixin._joinErrorFromText(STILL_SAVING)
    assert rejoin.RejoinMixin._applyJoinError(macro, joinError, False, "", set()) is False
    assert macro.run.value == 2 and sum(waits) == 120


def test_any_other_kick_still_stops_the_macro():
    kicked = STILL_SAVING.replace("This file is still saving on the previous server. Please rejoin in a few minutes.", "Goodbye")
    assert rejoin.RejoinMixin._joinErrorFromText(kicked)["action"] == "abort"


def test_chat_about_saving_does_not_turn_a_ban_into_a_retry():
    text = "Player: is it still saving? You have been kicked by this experience or its moderators. (Error Code: 267) Leave"
    assert rejoin.RejoinMixin._joinErrorFromText(text)["action"] == "abort"


def test_a_kick_that_opens_after_the_error_read_is_read_before_retrying(monkeypatch):
    macro, waits = rejoining(monkeypatch)
    macro._loadingScreenShowing.side_effect = None
    macro._loadingScreenShowing.return_value = False
    macro.adjustImage.side_effect = lambda path, name: name
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda image, *a: image == "disconnect")
    saving = rejoin.RejoinMixin._joinErrorFromText(STILL_SAVING)
    macro._detectJoinError.side_effect = itertools.chain([None, saving], itertools.repeat(None))

    rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, True, False, False, True)
    assert 120 <= sum(waits) < 240
    assert rejoin.appManager.openDeeplink.call_count > 1


def test_a_skip_from_discord_ends_the_wait_and_drops_the_server(monkeypatch):
    skipServer = SimpleNamespace(value=-1)
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 5:
            skipServer.value = 1  # /skipserver, 5 seconds in

    monkeypatch.setattr(rejoin, "time", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: False)
    for name in ("mouse", "keyboard"):
        monkeypatch.setattr(rejoin, name, MagicMock())
    macro = MagicMock(run=SimpleNamespace(value=2), skipServer=skipServer)
    skipped = set()
    joinError = rejoin.RejoinMixin._joinErrorFromText(STILL_SAVING)
    assert rejoin.RejoinMixin._applyJoinError(macro, joinError, True, "link", skipped) is False
    assert skipped == {"link"} and skipServer.value == 0 and sum(waits) == 5


def test_a_kick_seen_only_after_the_hive_claim_fails_still_waits(monkeypatch):
    macro, waits = rejoining(monkeypatch)
    claims = iter([(None, "not found"), (3, None)])
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: next(claims))
    macro._loadingScreenShowing.side_effect = itertools.cycle([True, False, False])
    macro._joinErrorFromDialog.return_value = rejoin.RejoinMixin._joinErrorFromText(STILL_SAVING)
    assert rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, True, False, False, True)
    assert 120 <= sum(waits) < 240 and macro.hiveClaimMisses == 0


def test_a_kick_that_opens_after_the_last_read_without_a_hive_claim_still_waits(monkeypatch):
    macro, waits = rejoining(monkeypatch)
    waitedBefore = []
    rejoin.appManager.openDeeplink.side_effect = lambda *a, **k: waitedBefore.append(sum(waits))
    macro.adjustImage.side_effect = lambda path, name: name
    macro._loadingScreenShowing.side_effect = itertools.cycle([True, False, False])
    saving = rejoin.RejoinMixin._joinErrorFromText(STILL_SAVING)
    # Nothing in the first read, then the picture check finds the dialog and its message is read.
    macro._joinErrorFromDialog.side_effect = itertools.chain([None, saving], itertools.repeat(None))
    monkeypatch.setattr(rejoin, "locateImageOnScreen",
                        lambda image, *a: image == "disconnect" and macro._joinErrorFromDialog.call_count == 1)

    assert rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, False, False, False, True)
    # The wait belongs to the first join, so it is over before the second one starts.
    assert len(waitedBefore) == 2 and 120 <= waitedBefore[1] < 240 and macro.joinWasSaving


def test_a_kick_on_a_vic_hop_is_not_taken_for_daytime(monkeypatch):
    macro, waits = rejoining(monkeypatch)
    macro._loadingScreenShowing.side_effect = itertools.cycle([True, False, False])
    saving = rejoin.RejoinMixin._joinErrorFromText(STILL_SAVING)
    macro._joinErrorFromDialog.side_effect = itertools.chain([saving], itertools.repeat(None))
    macro.viciousSkyIsNight.side_effect = lambda: sum(waits) >= 120  # the first join only shows the dialog

    assert rejoin.RejoinMixin._rejoin(macro, "Vic Hop", rejoin.MAIN_GAME_PLACE_ID, True, False, True, True)
    assert macro.viciousSkyIsNight.call_count == 1


@pytest.mark.parametrize("claimHive", [True, False])
def test_skipserver_works_when_the_kick_is_only_seen_after_loading(monkeypatch, claimHive):
    macro, waits = rejoining(monkeypatch)
    macro.skipServer = SimpleNamespace(value=0)
    macro._getRejoinServerLinks.return_value = [("private_server_link", "link")]
    macro._loadingScreenShowing.side_effect = itertools.cycle([True, False, False])
    claims = iter([(None, "not found"), (3, None)])
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: next(claims))
    saving = rejoin.RejoinMixin._joinErrorFromText(STILL_SAVING)
    macro._joinErrorFromDialog.side_effect = itertools.chain([saving], itertools.repeat(None))
    apply, skipped = macro._applyJoinError.side_effect, []

    def applyThenSkip(joinError, joinPS, psLink, invalidServerLinks):
        def sleep(seconds):
            waits.append(seconds)
            if macro.skipServer.value == -1:  # what Discord needs to accept /skipserver
                macro.skipServer.value = 1

        monkeypatch.setattr(rejoin.time, "sleep", sleep)
        before = len(waits)
        result = apply(joinError, joinPS, psLink, invalidServerLinks)
        skipped.append((len(waits) - before, set(invalidServerLinks)))
        monkeypatch.setattr(rejoin.time, "sleep", waits.append)
        return result

    macro._applyJoinError.side_effect = applyThenSkip
    assert rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, claimHive, True, False, True)
    assert skipped == [(1, {"link"})]


@pytest.mark.parametrize("serverId, status", [("server0", "rejoining"), (None, "")])
def test_a_failed_server_hop_join_leaves_its_popup_to_the_next_join(monkeypatch, serverId, status):
    macro, _ = rejoining(monkeypatch)
    macro.status = SimpleNamespace(value="")
    macro.set_task_status.side_effect = lambda key, **presence: setattr(macro.status, "value", key)
    macro.clear_task_status.side_effect = lambda: setattr(macro.status, "value", "")
    macro._finish_rejoin.side_effect = lambda *args, **kwargs: rejoin.RejoinMixin._finish_rejoin(macro, *args, **kwargs)
    macro._detectJoinError.return_value = rejoin.RejoinMixin._joinErrorFromText(STILL_SAVING)

    assert not rejoin.RejoinMixin._rejoin(macro, "Server Hop", rejoin.MAIN_GAME_PLACE_ID, False, False, False, True, serverId)
    assert macro.status.value == status and macro.canDetectNight


def test_a_roblox_that_keeps_quitting_mid_join_only_fails_the_attempts(monkeypatch, tmp_path):
    """The helper keeps its error from the closing window until the next command."""
    from modules.screen import virtual_display
    macro, _ = rejoining(monkeypatch)
    monkeypatch.setattr(rejoin, "virtual_display", virtual_display)
    monkeypatch.setenv(virtual_display.ENV, str(tmp_path))
    status = {"protocol": 1, "window_ready": False, "error": "Cannot read Roblox window geometry."}

    def state(**kwargs):
        raise virtual_display.DisplayError(status["error"])

    monkeypatch.setattr(virtual_display, "state", state)
    monkeypatch.setattr(virtual_display, "roblox_closed", lambda: True)
    rejoin.appManager.isAppOpen.return_value = False

    assert rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, True, False, False, True) is False
    assert rejoin.appManager.openDeeplink.call_count == 10
    monkeypatch.setattr(virtual_display, "roblox_closed", lambda: False)  # a real display failure
    with pytest.raises(virtual_display.DisplayError):
        rejoin.RejoinMixin._rejoin(macro, "Rejoining", rejoin.MAIN_GAME_PLACE_ID, True, False, False, True)
