import pytest

from modules.misc import settingsManager
from modules.screen import screen_stream


def test_a_dialog_failure_does_not_decline_fast_capture(tmp_path, monkeypatch):
    from modules import app

    marker = tmp_path / "fast_capture_declined.txt"
    monkeypatch.delenv("FUZZY_AUTOSTART", raising=False)
    monkeypatch.setattr(screen_stream, "package_missing", lambda: True)
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(marker))
    monkeypatch.setattr(app.messageBox, "msgBoxOkCancel", lambda **kwargs: None)
    monkeypatch.setattr(screen_stream, "install_package", lambda: pytest.fail("should not install"))
    app.offerFastCapture()
    assert not marker.exists()


def test_an_explicit_cancel_declines_fast_capture(tmp_path, monkeypatch):
    from modules import app

    marker = tmp_path / "fast_capture_declined.txt"
    monkeypatch.delenv("FUZZY_AUTOSTART", raising=False)
    monkeypatch.setattr(screen_stream, "package_missing", lambda: True)
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(marker))
    monkeypatch.setattr(app.messageBox, "msgBoxOkCancel", lambda **kwargs: False)
    app.offerFastCapture()
    assert marker.exists()
