import atexit
import contextlib
import sys
import types

import pytest

from modules.screen import screen_stream


@pytest.mark.parametrize("locked, missing, installs", [(True, True, 1), (True, False, 0), (False, True, 0)])
def test_fast_capture_is_installed_only_when_missing_and_not_already_being_installed(monkeypatch, locked, missing, installs):
    from modules import app

    calls = []

    @contextlib.contextmanager
    def lock():
        yield locked

    monkeypatch.setattr(screen_stream, "supported", lambda: True)
    monkeypatch.setattr(screen_stream, "install_lock", lock)
    monkeypatch.setattr(screen_stream, "package_missing", lambda: missing)
    monkeypatch.setattr(screen_stream, "install_package", lambda: calls.append(1))
    monkeypatch.setattr(app.messageBox, "msgBoxOkCancel", lambda **kwargs: pytest.fail("should not ask"))
    app.installFastCapture()
    assert len(calls) == installs


def test_only_one_copy_holds_the_install_lock(monkeypatch, tmp_path):
    pytest.importorskip("fcntl")
    monkeypatch.setattr(screen_stream.sys, "prefix", str(tmp_path))
    with screen_stream.install_lock() as first:
        with screen_stream.install_lock() as second:
            assert (first, second) == (True, False)
    with screen_stream.install_lock() as third:
        assert third


def test_a_package_that_does_not_import_counts_as_missing(monkeypatch):
    monkeypatch.setattr(screen_stream, "supported", lambda: True)
    monkeypatch.setattr(screen_stream, "_IMPORT_CHECK", "raise ImportError('half written')")
    assert screen_stream.package_missing()
    monkeypatch.setattr(screen_stream, "_IMPORT_CHECK", "pass")
    assert not screen_stream.package_missing()


def test_a_damaged_install_is_written_again(monkeypatch):
    calls = []
    missing = iter([True, False])
    monkeypatch.setitem(sys.modules, "objc", types.SimpleNamespace(__version__="1.0"))
    monkeypatch.setattr(screen_stream, "_pipInstall", lambda arguments: calls.append(arguments))
    monkeypatch.setattr(screen_stream, "package_missing", lambda: next(missing))
    assert screen_stream.install_package() is None
    assert "--force-reinstall" not in calls[0]
    assert calls[1][:2] == ["--force-reinstall", "--no-deps"]


def test_pip_cannot_ask_for_input_and_is_stopped_when_the_app_closes(monkeypatch):
    events = []

    class Pip:
        returncode = 0

        def __init__(self, command, **kwargs):
            events.append(("start", "--no-input" in command, kwargs["stdin"] == screen_stream.subprocess.DEVNULL))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def communicate(self, timeout):
            events.append("running")
            return "", ""

        def kill(self):
            pass

    monkeypatch.setattr(screen_stream.subprocess, "Popen", Pip)
    monkeypatch.setattr(atexit, "register", lambda function: events.append("register"))
    monkeypatch.setattr(atexit, "unregister", lambda function: events.append("unregister"))
    assert screen_stream._pipInstall(["package"]) is None
    assert events == [("start", True, True), "register", "running", "unregister"]
