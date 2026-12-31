import subprocess
import sys
from pathlib import Path

import pytest

from modules.misc import messageBox, update

ROOT = Path(__file__).parents[1]


@pytest.fixture
def updater(tmp_path, monkeypatch):
    """An installed 1.0.0 with 1.0.1 available, and a record of how far the update gets."""
    version = tmp_path / "src" / "webapp" / "version.txt"
    version.parent.mkdir(parents=True)
    version.write_text("1.0.0")
    steps = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"tag_name": "1.0.1", "prerelease": False}]

    def backup(*args):
        steps.append("backup")
        raise OSError("stop here")

    monkeypatch.setattr(update, "_installation_root", lambda: str(tmp_path))
    monkeypatch.setattr(update, "_release_zip_link", lambda release: "unused")
    monkeypatch.setattr(update.requests, "get", lambda *args, **kwargs: Response())
    monkeypatch.setattr(update, "_create_backup", backup)
    monkeypatch.setattr(update, "_download_update_zip", lambda *args: steps.append("download"))
    monkeypatch.setattr(update, "msgBox", lambda title, text: steps.append(title))
    return steps


@pytest.mark.parametrize("start", [update.update, lambda: update.update_from_commit("abc1234")])
def test_cancelling_the_update_changes_nothing(updater, monkeypatch, start):
    monkeypatch.setattr(update, "msgBoxOkCancel", lambda title, text: False)
    assert start() is False
    assert updater == []


@pytest.mark.parametrize("start", [update.update, lambda: update.update_from_commit("abc1234")])
def test_accepting_the_update_starts_it(updater, monkeypatch, start):
    monkeypatch.setattr(update, "msgBoxOkCancel", lambda title, text: True)
    start()
    assert updater[0] == "backup"


@pytest.mark.parametrize("start", [update.update, lambda: update.update_from_commit("abc1234")])
def test_the_updater_does_not_fetch_update_py_from_github(tmp_path, monkeypatch, start):
    """The installed updater must run as shipped; fetching raw main would replace it unsigned."""
    version = tmp_path / "src" / "webapp" / "version.txt"
    version.parent.mkdir(parents=True)
    version.write_text("1.0.0")
    fetched = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"tag_name": "1.0.1", "prerelease": False}]

        @property
        def text(self):
            return ""

    def get(url, *args, **kwargs):
        fetched.append(url)
        return Response()

    monkeypatch.setattr(update, "_installation_root", lambda: str(tmp_path))
    monkeypatch.setattr(update, "_release_zip_link", lambda release: "unused")
    monkeypatch.setattr(update.requests, "get", get)
    monkeypatch.setattr(update, "msgBox", lambda title, text: None)
    monkeypatch.setattr(update, "msgBoxOkCancel", lambda title, text: False)
    monkeypatch.setattr(update, "_create_backup", lambda *args: (_ for _ in ()).throw(OSError("stop here")))

    start()
    assert not any("update.py" in str(url) for url in fetched)
    source = (ROOT / "src" / "modules" / "misc" / "update.py").read_text(encoding="utf-8")
    assert "refs/heads/main/src/modules/misc/update.py" not in source
    assert "Refreshing updater" not in source


@pytest.mark.skipif(sys.platform != "darwin", reason="AppleScript dialog")
def test_message_boxes_only_offer_ok(monkeypatch):
    commands = []
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: commands.append(command))
    messageBox.msgBox("Title", "Text")
    assert 'buttons {"OK"}' in commands[0][-1]


def test_installer_keeps_the_package_fuzzy_remote_needs():
    script = (ROOT / "install_dependencies.command").read_text(encoding="utf-8").replace("\\\n", " ")
    removed = [line for line in script.splitlines() if "pip uninstall" in line]
    assert removed and not any("websocket-client" in line for line in removed)
