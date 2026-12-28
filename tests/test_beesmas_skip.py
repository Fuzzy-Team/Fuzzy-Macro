import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from modules.macro import events, game_data
from modules.misc import cooldowns, settingsManager

ROOT = Path(__file__).parents[1]


@pytest.fixture
def makeMacro(monkeypatch):
    def make(on, override=False):
        monkeypatch.setattr(game_data, "BEESMAS_ON", on)
        macro = events.EventDetectionMixin()
        macro.setdat = {"beesmas_override": override}
        macro.logger = MagicMock()
        macro.beesmasSkipNoted = False
        return macro
    return make


def test_beesmas_tasks_are_skipped_out_of_season(makeMacro):
    macro = makeMacro(False)
    assert all(macro.beesmasSkips(item) for item in game_data.BEESMAS_COLLECTS)
    assert not macro.beesmasSkips("blueberry_dispenser")
    assert not macro.beesmasSkips("mega_memory_match")
    macro.logger.webhook.assert_called_once()


def test_beesmas_tasks_run_in_season(makeMacro):
    macro = makeMacro(True)
    assert macro.beesmasOn() and not macro.beesmasSkips("feast")


def test_force_beesmas_on_works_in_a_running_macro(makeMacro):
    macro = makeMacro(False)
    assert macro.beesmasSkips("feast")
    macro.setdat = {"beesmas_override": True}
    assert macro.beesmasOn() and not macro.beesmasSkips("feast")
    macro.setdat = {"beesmas_override": False}
    assert macro.beesmasSkips("feast") and not macro.beesmasOn()


@pytest.mark.parametrize("on, override", [(True, False), (False, True), (False, False)])
def test_target_sense_can_still_read_beesmas(makeMacro, on, override):
    assert "self.macro.beesmas)" in (ROOT / "settings/defaults/patterns/target_sense.py").read_text(encoding="utf-8")
    assert makeMacro(on, override).beesmas is (on or override)


def test_every_beesmas_task_is_covered():
    page = (Path(__file__).parents[1] / "src/webapp/htmlImports/tabs/collect.html").read_text(encoding="utf-8")
    section = page.split('buildStandardContainer(parentCollectSeasonal, "Beesmas', 1)[1].split("]);", 1)[0]
    shown = set(re.findall(r'(?:id: |settingCheckbox\()"(\w+)"', section)) & set(game_data.collectData)
    assert {"feast", "gummy_beacon"} <= shown
    # Winter Memory Match is listed with the other Memory Match boards
    assert game_data.BEESMAS_COLLECTS == shown | {"winter_memory_match"}


def test_the_value_comes_from_the_file_that_ships_with_the_release(monkeypatch, tmp_path):
    assert (ROOT / "beesmas.txt").read_text(encoding="utf-8").strip() in ("true", "false")
    assert "beesmas.txt" not in (ROOT / ".fuzzignore").read_text(encoding="utf-8")
    monkeypatch.setattr(game_data, "__file__", str(tmp_path / "src/modules/macro/game_data.py"))
    assert game_data.readBeesmasFile() is False  # no file
    for text, on in (("true\n", True), ("false\n", False)):
        (tmp_path / "beesmas.txt").write_text(text)
        assert game_data.readBeesmasFile() is on


def test_cooldowns_leave_out_skipped_tasks(monkeypatch, tmp_path):
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(settingsManager, "loadUserText", lambda name: "3600")
    monkeypatch.setattr(settingsManager, "readSettingsFile", lambda path: {})
    settings = {"feast": True, "wealth_clock": True}
    monkeypatch.setattr(game_data, "BEESMAS_ON", False)
    assert [name for name, _ in cooldowns.get_cooldown_rows(settings)] == ["wealth_clock"]
    forced = {"feast", "wealth_clock"}
    assert {name for name, _ in cooldowns.get_cooldown_rows({**settings, "beesmas_override": True})} == forced
    monkeypatch.setattr(game_data, "BEESMAS_ON", True)
    assert {name for name, _ in cooldowns.get_cooldown_rows(settings)} == forced
