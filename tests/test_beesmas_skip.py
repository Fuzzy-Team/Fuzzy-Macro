from unittest.mock import MagicMock

import pytest

from modules.macro import events, game_data


def check(monkeypatch, answer, override=False):
    macro = events.EventDetectionMixin()
    macro.setdat = {"beesmas_override": override}
    macro.logger = MagicMock()
    macro.beesmasSkipNoted = False
    get = MagicMock(side_effect=answer) if isinstance(answer, Exception) else MagicMock(return_value=MagicMock(text=answer))
    monkeypatch.setattr(events.requests, "get", get)
    macro.checkBeesmas()
    return macro


def test_beesmas_tasks_are_skipped_out_of_season(monkeypatch):
    macro = check(monkeypatch, "false\n")
    assert all(macro.beesmasSkips(item) for item in events.BEESMAS_COLLECTS)
    assert not macro.beesmasSkips("blueberry_dispenser")
    assert not macro.beesmasSkips("mega_memory_match")
    macro.logger.webhook.assert_called_once()


@pytest.mark.parametrize("answer, override", [("true", False), ("false", True), (OSError("offline"), False), ("<html>", False)])
def test_beesmas_tasks_run_unless_it_is_known_to_be_off(monkeypatch, answer, override):
    assert not check(monkeypatch, answer, override).beesmasSkips("feast")


def test_every_beesmas_task_is_a_collect_task():
    assert events.BEESMAS_COLLECTS <= set(game_data.collectData)
