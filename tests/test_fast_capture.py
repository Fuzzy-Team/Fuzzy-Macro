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


@pytest.mark.parametrize("pressed, answer", [(1, True), (2, False), (0, None)])
def test_a_windows_dialog_that_fails_is_not_taken_as_cancel(monkeypatch, pressed, answer):
    monkeypatch.setattr(messageBox, "sys", types.SimpleNamespace(platform="win32"))
    for name, value in {"MB_OKCANCEL": 1, "IDOK": 1, "IDCANCEL": 2}.items():
        monkeypatch.setattr(messageBox, name, value, raising=False)
    monkeypatch.setattr(messageBox, "_windowsBox", lambda title, text, style: pressed, raising=False)
    assert messageBox.msgBoxOkCancel("Title", "Text") is answer


def test_install_package_reports_a_missing_objc(monkeypatch):
    original = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "objc":
            raise ImportError("no objc")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    assert "no objc" in screen_stream.install_package()


def test_a_stream_that_stops_after_its_first_frame_is_reported(monkeypatch):
    pytest.importorskip("ScreenCaptureKit")
    pytest.importorskip("CoreMedia")
    monkeypatch.setattr(screen_stream, "_problem", None)
    output = screen_stream._output_class().alloc().init()
    owner = types.SimpleNamespace(failed=False)
    output.owner = lambda: owner
    output.stream_didStopWithError_(None, "the display went away")
    assert owner.failed
    assert screen_stream.problem() == "the display went away"


@pytest.mark.parametrize("answer, stops", [(True, True), (False, False), (None, True)])
def test_only_cancel_rerolls_a_paused_bee(monkeypatch, answer, stops):
    pytest.importorskip("cv2")
    bee = pytest.importorskip("modules.submacros.autoGiftedBasicBee")
    monkeypatch.setattr(bee.messageBox, "msgBoxOkCancel", lambda title, body: answer)
    statuses = []
    tool = types.SimpleNamespace(_update_status=lambda **status: statuses.append(status))
    assert bee.AutoGiftedBasicBeeRunner._prompt_pause_decision(tool, "Title", "Text") is stops
    assert len(statuses) == stops
