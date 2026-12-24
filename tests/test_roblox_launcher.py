import os
import subprocess
import sys
import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.misc import roblox_launcher as launcher, settingsManager

WEBSITE = r"C:\Users\A B\AppData\Local\Roblox\Versions\version-1\RobloxPlayerBeta.exe"
STORE = r"C:\Program Files\WindowsApps\ROBLOXCorporation.RobloxGDK_2\RobloxPlayerBeta.exe"
LINK = "roblox://placeID=1"


@pytest.fixture
def opened(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {})
    monkeypatch.setattr(launcher, "website_player", lambda: WEBSITE)
    monkeypatch.setattr(launcher, "store_link_class", lambda: "AppXstore")
    monkeypatch.setattr(launcher, "_open_with_class", lambda link, name: calls.append(("store", [name, link])))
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


def test_links_open_in_the_version_seen_last(opened):
    launcher.note_open_player([STORE])
    launcher.note_open_player([])  # already closed: keep what was seen last
    launcher.open_link(LINK)
    assert opened == [("store", ["AppXstore", LINK])]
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
    assert opened == [("store", ["AppXstore", LINK])]


def test_performance_stats_reads_the_newest_settings_file(tmp_path):
    assert not launcher.performance_stats_visible(str(tmp_path))
    old, new = tmp_path / "GlobalBasicSettings_12.xml", tmp_path / "GlobalBasicSettings_13.xml"
    old.write_text('<bool name="PerformanceStatsVisible">false</bool>')
    new.write_text('<bool name="PerformanceStatsVisible">true</bool>')
    os.utime(old, (1, 1))
    assert launcher.performance_stats_visible(str(tmp_path))
    os.utime(new, (0, 0))
    assert not launcher.performance_stats_visible(str(tmp_path))


@pytest.mark.parametrize("seen, chosen, used", [
    (WEBSITE, "store", "store"),
    (STORE, "website", "website"),
    (WEBSITE, "windows", "default"),  # the Windows default changed while Roblox was closed
    (STORE, "windows", "default"),
])
def test_the_chosen_version_wins_over_the_one_seen_last(opened, monkeypatch, seen, chosen, used):
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {"roblox_version": chosen})
    launcher.note_open_player([seen])
    launcher.open_link(LINK)
    assert [call[0] for call in opened] == [used]


@pytest.mark.parametrize("packages, found", [
    (["Microsoft.Paint_1_x64__a", "ROBLOXCORPORATION.ROBLOX_2.6_x64__b"], "AppXroblox"),
    (["Microsoft.Paint_1_x64__a"], None),
])
def test_the_store_version_is_found_in_windows_app_list(monkeypatch, packages, found):
    root = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    keys = {root: packages, **{rf"{root}\{name}": ["App"] for name in packages}}
    links = {rf"{root}\{name}\App\Capabilities\URLAssociations": "AppXroblox" for name in packages if "ROBLOX" in name}

    @contextmanager
    def open_key(_hive, path):
        if path not in keys and path not in links:
            raise FileNotFoundError(path)
        yield path

    monkeypatch.setitem(sys.modules, "winreg", SimpleNamespace(
        HKEY_CURRENT_USER=0, OpenKey=open_key, QueryInfoKey=lambda path: (len(keys[path]), 0, 0),
        EnumKey=lambda path, index: keys[path][index], QueryValueEx=lambda path, _name: (links[path], 1)))
    assert launcher.store_link_class() == found


@pytest.mark.parametrize("problem", ["missing", "blocked"])
def test_the_store_version_falls_back_to_the_default_app(opened, monkeypatch, problem):
    if problem == "missing":
        monkeypatch.setattr(launcher, "store_link_class", lambda: None)
    else:
        monkeypatch.setattr(launcher, "_open_with_class", MagicMock(side_effect=OSError("blocked")))
    launcher.note_open_player([STORE])
    launcher.open_link(LINK)
    assert opened == [("default", LINK)]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shell call")
def test_windows_refuses_an_unknown_class_with_an_error():
    with pytest.raises(OSError):
        launcher._open_with_class(LINK, "FuzzyMacroNoSuchClass")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shell call")
def test_windows_opens_a_link_with_the_class_it_is_given(tmp_path):
    import winreg
    got, script = tmp_path / "got.txt", tmp_path / "write.py"
    script.write_text(f"import sys; open({str(got)!r}, 'w').write(sys.argv[1])")
    base = r"Software\Classes\FuzzyMacroTestLink"
    keys = [base + tail for tail in ("", r"\shell", r"\shell\open", r"\shell\open\command")]
    try:
        for key in keys:
            winreg.CreateKey(winreg.HKEY_CURRENT_USER, key).Close()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, keys[0], 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        winreg.SetValue(winreg.HKEY_CURRENT_USER, keys[-1], winreg.REG_SZ, f'"{sys.executable}" "{script}" "%1"')
        launcher._open_with_class(LINK, "FuzzyMacroTestLink")
        deadline = time.monotonic() + 20
        while not (got.exists() and got.read_text()) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert got.read_text().startswith("roblox://")
    finally:
        for key in reversed(keys):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


@pytest.mark.parametrize("installed", [WEBSITE, None])  # the website version can't start, or isn't installed
def test_links_fall_back_to_the_default_app(opened, monkeypatch, installed):
    monkeypatch.setattr(launcher.subprocess, "Popen", MagicMock(side_effect=OSError("blocked")))
    monkeypatch.setattr(launcher, "website_player", lambda: installed)
    launcher.note_open_player([WEBSITE])
    launcher.open_link(LINK)
    assert opened == [("default", LINK)]
