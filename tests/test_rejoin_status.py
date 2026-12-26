"""What the mini window and Discord show while a rejoin finishes up at the hive."""
import itertools
from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.macro import rejoin


def test_the_rejoin_status_says_at_the_hive_once_the_hive_is_claimed(monkeypatch):
    for name in ("mouse", "keyboard", "ocr", "appManager", "settingsManager", "heartbeat"):
        monkeypatch.setattr(rejoin, name, MagicMock())
    clock = itertools.count()
    monkeypatch.setattr(rejoin, "time", SimpleNamespace(time=lambda: next(clock), sleep=lambda seconds: None))
    monkeypatch.setattr(rejoin, "is_stopped", lambda: False)
    monkeypatch.setattr(rejoin, "virtual_display", SimpleNamespace(active=lambda: False, DisplayError=OSError))
    monkeypatch.setattr(rejoin, "locateImageOnScreen", lambda *a, **k: None)
    monkeypatch.setattr(rejoin, "acquire_hive", lambda *a, **k: (3, None))

    macro = MagicMock(setdat={}, skipServer=None, hiveClaimMisses=0)
    macro._getRejoinServerLinks.return_value = []
    macro._loadingScreenShowing.side_effect = itertools.chain([True], itertools.repeat(False))
    macro._robloxHomeShowing.return_value = False
    macro._detectJoinError.return_value = macro._joinErrorFromDialog.return_value = None
    macro.checkPauseAndWait.return_value = False
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600)
    macro._finish_rejoin.side_effect = lambda result: result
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
    assert macro.run.value == 2 and waits == [120]


def test_any_other_kick_still_stops_the_macro():
    kicked = STILL_SAVING.replace("This file is still saving on the previous server. Please rejoin in a few minutes.", "Goodbye")
    assert rejoin.RejoinMixin._joinErrorFromText(kicked)["action"] == "abort"
