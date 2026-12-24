from unittest.mock import MagicMock

import pytest

from modules.macro import events, game_data
from modules.misc import cooldowns, settingsManager


@pytest.fixture(autouse=True)
def userData(monkeypatch, tmp_path):
    (tmp_path / "sticker_stack.txt").write_text("3600")
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(settingsManager, "loadUserText", lambda name: (tmp_path / name).read_text())
    monkeypatch.setattr(settingsManager, "readSettingsFile", lambda path: {})


def check(monkeypatch, answer, override=False):
    macro = events.EventDetectionMixin()
    macro.setdat = {"beesmas_override": override}
    macro.logger = MagicMock()
    macro.beesmasSkipNoted = macro.beesmasKnownOff = False
    get = MagicMock(side_effect=answer) if isinstance(answer, Exception) else MagicMock(return_value=MagicMock(text=answer))
    monkeypatch.setattr(events.requests, "get", get)
    macro.checkBeesmas()
    return macro


def test_beesmas_tasks_are_skipped_out_of_season(monkeypatch):
    macro = check(monkeypatch, "false\n")
    assert all(macro.beesmasSkips(item) for item in game_data.BEESMAS_COLLECTS)
    assert not macro.beesmasSkips("blueberry_dispenser")
    assert not macro.beesmasSkips("mega_memory_match")
    macro.logger.webhook.assert_called_once()


@pytest.mark.parametrize("answer, override", [("true", False), ("false", True), (OSError("offline"), False), ("<html>", False)])
def test_beesmas_tasks_run_unless_it_is_known_to_be_off(monkeypatch, answer, override):
    assert not check(monkeypatch, answer, override).beesmasSkips("feast")


def test_every_beesmas_task_is_a_collect_task():
    assert game_data.BEESMAS_COLLECTS <= set(game_data.collectData)


def test_a_running_macro_notices_beesmas_starting(monkeypatch):
    macro = check(monkeypatch, "false")
    get = MagicMock(return_value=MagicMock(text="true"))
    monkeypatch.setattr(events.requests, "get", get)
    assert macro.beesmasSkips("feast") and not get.called  # checked a moment ago
    macro.beesmasCheckedAt -= events.BEESMAS_RECHECK
    assert not macro.beesmasSkips("feast") and macro.beesmas


def test_a_failed_recheck_keeps_the_last_answer(monkeypatch):
    macro = check(monkeypatch, "false")
    monkeypatch.setattr(events.requests, "get", MagicMock(side_effect=OSError("offline")))
    macro.beesmasCheckedAt -= events.BEESMAS_RECHECK
    assert macro.beesmasSkips("feast")


def test_cooldowns_leave_out_skipped_tasks(monkeypatch):
    settings = {"feast": True, "wealth_clock": True}
    check(monkeypatch, "false")
    assert [name for name, _ in cooldowns.get_cooldown_rows(settings)] == ["wealth_clock"]
    check(monkeypatch, "true")
    assert {name for name, _ in cooldowns.get_cooldown_rows(settings)} == {"feast", "wealth_clock"}
