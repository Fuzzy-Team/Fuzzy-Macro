import pytest

from modules.screen import screen_stream


@pytest.mark.parametrize("missing, installs", [(True, 1), (False, 0)])
def test_fast_capture_is_installed_without_asking_when_missing(monkeypatch, missing, installs):
    from modules import app

    calls = []
    monkeypatch.setenv("FUZZY_AUTOSTART", "1")
    monkeypatch.setattr(screen_stream, "package_missing", lambda: missing)
    monkeypatch.setattr(screen_stream, "install_package", lambda: calls.append(1))
    monkeypatch.setattr(app.messageBox, "msgBoxOkCancel", lambda **kwargs: pytest.fail("should not ask"))
    monkeypatch.setattr(app.messageBox, "msgBox", lambda **kwargs: pytest.fail("should not show a dialog"))
    app.installFastCapture()
    assert len(calls) == installs
