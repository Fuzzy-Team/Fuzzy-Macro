import builtins
import subprocess
import types

import pytest

from modules.misc import messageBox
from modules.screen import screen_stream


def test_a_failed_dialog_is_not_taken_as_cancel(monkeypatch):
    monkeypatch.setattr(messageBox, "sys", types.SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(messageBox, "pause_hang_watchdog", lambda: None)
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "osascript")
    monkeypatch.setattr(messageBox.subprocess, "run", fail)
    assert messageBox.msgBoxOkCancel("Title", "Text") is None


def test_cancel_is_still_cancel(monkeypatch):
    monkeypatch.setattr(messageBox, "sys", types.SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(messageBox, "pause_hang_watchdog", lambda: None)
    monkeypatch.setattr(messageBox.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout="Cancel\n"))
    assert messageBox.msgBoxOkCancel("Title", "Text") is False


def test_install_package_reports_a_missing_objc(monkeypatch):
    original = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "objc":
            raise ImportError("no objc")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    assert "no objc" in screen_stream.install_package()
