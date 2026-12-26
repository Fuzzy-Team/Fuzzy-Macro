import subprocess
from types import SimpleNamespace

import pytest

import modules.misc.appManager as app_manager


def _macos27(value, asn="0x0-0x1af1af"):
    """`lsappinfo info -only bundleid` as macOS 27.2.1 prints it."""
    return (f'[ NULL ]  ASN:{asn}: \n    bundleID={value}\n    bundle path=[ NULL ] \n'
            '    executable path=[ NULL ] \n !cgsConnection !signalled type=[ NULL ]  flavor=[ NULL ]  '
            'Version=[ NULL ]  Arch=!!none \n\n')


def _older(value):
    return f'"CFBundleIdentifier"={value}\n'


def _lsappinfo(monkeypatch, info="", front="ASN:0x0-0x1af1af:\n", fail=None, error=None):
    calls = []

    def run(command, **options):
        calls.append((command, options))
        if command[1] == fail:
            raise error
        return SimpleNamespace(stdout=front if command[1] == "front" else info)

    monkeypatch.setattr(app_manager, "subprocess", SimpleNamespace(run=run))
    return calls


@pytest.mark.parametrize("info", [
    _macos27('"com.roblox.RobloxPlayer"'),
    _older('"com.roblox.RobloxPlayer"'),
], ids=["macos27", "older"])
def test_player_in_front(monkeypatch, info):
    _lsappinfo(monkeypatch, info)
    assert app_manager.isRobloxPlayerFocusedMac() is True


@pytest.mark.parametrize("info", [
    _macos27('"com.hnc.Discord"'),
    _macos27('"com.roblox.RobloxStudio"'),
    _macos27('"com.roblox.RobloxPlayer.MenuBar"'),
    _macos27("[ NULL ] "),
    _older('"com.apple.Safari"'),
    _older("[ NULL ] "),
], ids=["discord", "studio", "menu_bar", "no_bundle", "older_safari", "older_no_bundle"])
def test_another_app_in_front(monkeypatch, info):
    _lsappinfo(monkeypatch, info)
    assert app_manager.isRobloxPlayerFocusedMac() is False


@pytest.mark.parametrize("info", ["", "lsappinfo: something new\n"], ids=["empty", "unknown_format"])
def test_unreadable_answer_allows_the_click(monkeypatch, info):
    _lsappinfo(monkeypatch, info)
    assert app_manager.isRobloxPlayerFocusedMac() is True


@pytest.mark.parametrize("command", ["front", "info"])
@pytest.mark.parametrize("error", [
    FileNotFoundError("lsappinfo"),
    subprocess.TimeoutExpired("lsappinfo", 2),
    subprocess.CalledProcessError(1, "lsappinfo"),
], ids=["missing", "timeout", "exit_status"])
def test_failed_command_allows_the_click(monkeypatch, command, error):
    _lsappinfo(monkeypatch, _macos27('"com.hnc.Discord"'), fail=command, error=error)
    assert app_manager.isRobloxPlayerFocusedMac() is True


@pytest.mark.parametrize("printed", ["ASN:0x0-0x1af1af:", "ASN:0x0-1af1af:"])
def test_info_asks_about_the_front_app_with_bounded_commands(monkeypatch, printed):
    calls = _lsappinfo(monkeypatch, _older('"com.apple.Safari"'), front=printed + "\n")
    app_manager.isRobloxPlayerFocusedMac()
    assert [command for command, _options in calls] == [
        ["lsappinfo", "front"],
        ["lsappinfo", "info", "-only", "bundleid", "ASN:0x0-0x1af1af:"],
    ]
    assert all(options["timeout"] == 2 and options["check"] for _command, options in calls)


def test_every_call_asks_again_and_ignores_nsworkspace(monkeypatch):
    stale = SimpleNamespace(bundleIdentifier=lambda: "com.roblox.RobloxPlayer", localizedName=lambda: "Roblox")
    workspace = SimpleNamespace(frontmostApplication=lambda: stale)
    monkeypatch.setattr(app_manager, "NSWorkspace",
                        SimpleNamespace(sharedWorkspace=lambda: workspace), raising=False)
    _lsappinfo(monkeypatch, _macos27('"com.hnc.Discord"'))
    assert app_manager.isRobloxPlayerFocusedMac() is False
    _lsappinfo(monkeypatch, _macos27('"com.roblox.RobloxPlayer"'))
    assert app_manager.isRobloxPlayerFocusedMac() is True


def test_platform_helper_is_selected():
    expected = app_manager.isAppFocusedWin if app_manager.IS_WINDOWS else app_manager.isRobloxPlayerFocusedMac
    assert app_manager.isRobloxPlayerFocused is expected
