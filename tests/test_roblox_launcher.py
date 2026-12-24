import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from modules.misc import roblox_launcher as launcher, settingsManager

WEBSITE = r"C:\Users\A B\AppData\Local\Roblox\Versions\version-1\RobloxPlayerBeta.exe"
STORE = r"C:\Program Files\WindowsApps\ROBLOXCorporation.RobloxGDK_2\RobloxPlayerBeta.exe"
LINK = "roblox://placeID=1"


@pytest.fixture
def opened(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(launcher, "website_player", lambda: WEBSITE)
    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(Popen=lambda args, **kwargs: calls.append(("website", args))))
    monkeypatch.setattr(launcher.os, "startfile", lambda link: calls.append(("default", link)), raising=False)
    return calls


@pytest.mark.parametrize("command, program", [
    (f'"{WEBSITE}" %1', WEBSITE),
    (r"C:\Apps\Bloxstrap.exe -player %1", r"C:\Apps\Bloxstrap.exe"),
    ("", None),
    (None, None),
])
def test_program_from_command(command, program):
    assert launcher.program_from_command(command) == program


def test_windows_picks_until_a_version_has_been_seen(opened):
    launcher.open_link(LINK)
    assert opened == [("default", LINK)]


@pytest.mark.parametrize("path, store", [
    (STORE, True),
    (WEBSITE, False),
    (r"C:\Program Files\WindowsApps\ROBLOXCORPORATION.ROBLOX_2\Windows10Universal.exe", True),
    (r"C:\Windows\System32\ApplicationFrameHost.exe", True),  # owns the older Store app's window
])
def test_store_paths(path, store):
    assert launcher.is_store_path(path) is store


def test_links_open_in_the_website_version(opened):
    launcher.note_open_player([WEBSITE])
    launcher.open_link(LINK)
    assert opened == [("website", [WEBSITE, LINK])]


def test_links_use_the_default_app_without_the_website_version(opened, monkeypatch):
    monkeypatch.setattr(launcher, "website_player", lambda: None)
    launcher.note_open_player([WEBSITE])
    launcher.open_link(LINK)
    assert opened == [("default", LINK)]


def test_store_players_stay_on_the_store_version(opened):
    launcher.note_open_player([STORE])
    launcher.note_open_player([])  # already closed: keep what was seen last
    launcher.open_link(LINK)
    assert opened == [("default", LINK)]
    launcher.note_open_player([WEBSITE])
    launcher.open_link(LINK)
    assert opened[-1] == ("website", [WEBSITE, LINK])


def test_another_process_remembers_the_store_version(opened, tmp_path):
    # the main process closes Roblox after a disconnect, and a new macro process opens the link
    code = ("import sys; from modules.misc import roblox_launcher, settingsManager; "
            "settingsManager.getUserDataPath = lambda name: sys.argv[1] + '/' + name; "
            "roblox_launcher.note_open_player([sys.argv[2]])")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    subprocess.run([sys.executable, "-c", code, str(tmp_path), STORE], check=True, env=env)
    launcher.open_link(LINK)
    assert opened == [("default", LINK)]


def test_a_failed_start_falls_back_to_the_default_app(opened, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("blocked")
    monkeypatch.setattr(launcher.subprocess, "Popen", fail)
    launcher.note_open_player([WEBSITE])
    launcher.open_link(LINK)
    assert opened == [("default", LINK)]


def test_performance_stats_reads_the_newest_settings_file(tmp_path):
    assert not launcher.performance_stats_visible(str(tmp_path))
    old, new = tmp_path / "GlobalBasicSettings_12.xml", tmp_path / "GlobalBasicSettings_13.xml"
    old.write_text('<bool name="PerformanceStatsVisible">false</bool>')
    new.write_text('<bool name="PerformanceStatsVisible">true</bool>')
    os.utime(old, (1, 1))
    assert launcher.performance_stats_visible(str(tmp_path))
    os.utime(new, (0, 0))
    assert not launcher.performance_stats_visible(str(tmp_path))
