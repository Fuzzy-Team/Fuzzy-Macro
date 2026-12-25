import re
from pathlib import Path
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


@pytest.mark.parametrize("answer", ["true", OSError("offline"), "<html>"])
def test_beesmas_tasks_run_unless_it_is_known_to_be_off(monkeypatch, answer):
    assert not check(monkeypatch, answer, False).beesmasSkips("feast")


def test_force_beesmas_on_works_in_a_running_macro(monkeypatch):
    macro = check(monkeypatch, "false")
    assert macro.beesmasSkips("feast")
    macro.setdat = {"beesmas_override": True}
    assert not macro.beesmasSkips("feast")
    assert macro.beesmas  # the Vicious Bee fight reads this one
    macro.setdat = {"beesmas_override": False}
    assert macro.beesmasSkips("feast") and not macro.beesmas


def test_every_beesmas_task_is_covered():
    page = (Path(__file__).parents[1] / "src/webapp/htmlImports/tabs/collect.html").read_text(encoding="utf-8")
    section = page.split('buildStandardContainer(parentCollectSeasonal, "Beesmas', 1)[1].split("]);", 1)[0]
    shown = set(re.findall(r'(?:id: |settingCheckbox\()"(\w+)"', section)) & set(game_data.collectData)
    assert {"feast", "gummy_beacon"} <= shown
    # Winter Memory Match is listed with the other Memory Match boards
    assert game_data.BEESMAS_COLLECTS == shown | {"winter_memory_match"}


def test_a_running_macro_notices_beesmas_starting(monkeypatch):
    macro = check(monkeypatch, "false")
    get = MagicMock(return_value=MagicMock(text="true"))
    monkeypatch.setattr(events.requests, "get", get)
    assert macro.beesmasSkips("feast") and not get.called  # checked a moment ago
    macro.beesmasCheckedAt -= events.BEESMAS_RECHECK
    assert not macro.beesmasSkips("feast") and macro.beesmas


@pytest.mark.parametrize("reply", [{"side_effect": OSError("offline")}, {"return_value": MagicMock(text="<html>")}])
def test_a_failed_recheck_keeps_the_last_answer(monkeypatch, reply):
    macro = check(monkeypatch, "false")
    monkeypatch.setattr(events.requests, "get", MagicMock(**reply))
    macro.beesmasCheckedAt -= events.BEESMAS_RECHECK
    assert macro.beesmasSkips("feast")


@pytest.mark.parametrize("reply, shown", [
    ({"return_value": MagicMock(text="true\n")}, True),
    ({"return_value": MagicMock(text="false\n")}, False),
    ({"return_value": MagicMock(text="<html>")}, None),
    ({"side_effect": OSError("offline")}, None),
])
def test_the_window_shows_what_the_online_check_says(monkeypatch, reply, shown):
    import gui
    monkeypatch.setattr(events.requests, "get", MagicMock(**reply))
    assert gui.getBeesmasOnline() is shown


def test_cooldowns_leave_out_skipped_tasks(monkeypatch):
    settings = {"feast": True, "wealth_clock": True}
    check(monkeypatch, "false")
    assert [name for name, _ in cooldowns.get_cooldown_rows(settings)] == ["wealth_clock"]
    check(monkeypatch, "true")
    assert {name for name, _ in cooldowns.get_cooldown_rows(settings)} == {"feast", "wealth_clock"}


class NowThread:
    """Runs the background retry at once."""
    def __init__(self, target, daemon=None):
        self.start = target


def test_a_failed_check_is_retried_without_a_restart(monkeypatch):
    macro = check(monkeypatch, OSError("offline"))
    monkeypatch.setattr(events.threading, "Thread", NowThread)
    get = MagicMock(return_value=MagicMock(text="true"))
    monkeypatch.setattr(events.requests, "get", get)
    assert not macro.beesmasOn()  # too soon to try again
    get.assert_not_called()
    macro.beesmasCheckedAt -= events.BEESMAS_RETRY
    macro.beesmasOn()
    assert macro.beesmasOn() and macro.beesmas
    get.assert_called_once()


def test_force_beesmas_on_needs_no_check(monkeypatch):
    macro = check(monkeypatch, OSError("offline"))
    macro.setdat = {"beesmas_override": True}
    macro.beesmasCheckedAt = 0
    get = MagicMock()
    monkeypatch.setattr(events.requests, "get", get)
    assert macro.beesmasOn()
    get.assert_not_called()
