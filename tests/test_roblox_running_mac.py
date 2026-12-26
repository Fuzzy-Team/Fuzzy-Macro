import subprocess
import sys
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="reads macOS processes and windows")

PLAYER = "/Applications/Roblox.app/Contents/MacOS/RobloxPlayer"
GAME = {"kCGWindowOwnerPID": 7, "kCGWindowLayer": 0, "kCGWindowAlpha": 1,
        "kCGWindowBounds": {"Width": 800, "Height": 600}}


@pytest.fixture
def mac(monkeypatch):
    import Quartz
    from modules.misc import appManager
    fake = SimpleNamespace(processes={}, windows=[], app=appManager)

    def run(command, **kwargs):
        if command[-1] == "pid=,comm=":
            listing = "".join("{:5} {}\n".format(pid, args.split(" -")[0]) for pid, args in fake.processes.items())
            return SimpleNamespace(stdout=listing, returncode=0)
        return SimpleNamespace(stdout=fake.processes.get(int(command[-1]), ""), returncode=0)

    monkeypatch.setattr(appManager.subprocess, "run", run)
    monkeypatch.setattr(Quartz, "CGWindowListCopyWindowInfo", lambda *args: fake.windows)
    return fake


@pytest.mark.parametrize("args, windows, running", [
    (PLAYER, [], True),
    (PLAYER + " -launchToTray", [], False),
    (PLAYER + " -launchToTray", [GAME], True),  # the game can keep the argument
    (PLAYER + " -launchToTray", [{**GAME, "kCGWindowOwnerPID": 8}], False),
    (PLAYER + " -launchToTray", [{**GAME, "kCGWindowLayer": 25}], False),  # a menu bar item
    (PLAYER + " -launchToTray", None, True),  # macOS won't list the windows
])
def test_a_background_player_counts_only_with_a_game_window(mac, args, windows, running):
    mac.processes, mac.windows = {7: args}, windows
    assert mac.app.isRobloxPlayerRunningMac() is running


def test_other_roblox_programs_and_an_exited_player_do_not_count(mac):
    mac.processes = {3: "/Applications/RobloxStudio.app/Contents/MacOS/RobloxStudio"}
    assert mac.app.isRobloxPlayerRunningMac() is False


def test_an_unreadable_process_list_counts_as_open(mac, monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.TimeoutExpired("ps", 10)

    monkeypatch.setattr(mac.app.subprocess, "run", fail)
    assert mac.app.isRobloxPlayerRunningMac() is True


def test_only_the_background_player_left_is_closed_not_covered(mac):
    mac.processes = {7: PLAYER + " -launchToTray"}
    assert mac.app.robloxInFrontMac() is None


@pytest.mark.parametrize("windows, closed", [([], True), ([GAME], False)])
def test_a_window_pid_without_a_game_window_is_not_an_open_roblox(mac, monkeypatch, tmp_path, windows, closed):
    """The helper can go on naming a player that has quit."""
    from modules.screen import virtual_display
    mac.windows = windows
    monkeypatch.setenv(virtual_display.ENV, str(tmp_path))
    monkeypatch.setattr(virtual_display, "prepare_window", lambda: {"window_ready": False, "window_pid": 7})
    assert virtual_display.roblox_closed(wait=0) is closed
