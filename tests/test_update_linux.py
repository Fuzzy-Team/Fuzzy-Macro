import io
import zipfile
from pathlib import Path

import pytest

from modules.misc import update

NEWEST = "abc1234" + "0" * 33


@pytest.fixture
def linux(tmp_path, monkeypatch):
    """An install on Linux, the URLs it asks for, the messages it shows and the folders it would install."""
    webapp = tmp_path / "src" / "webapp"
    webapp.mkdir(parents=True)
    (webapp / "version.txt").write_text("1.5.0")
    seen = type("Seen", (), {"root": tmp_path, "marker": webapp / "updated_commit.txt", "urls": [], "messages": [],
                             "installed": [], "files": ["install_dependencies.sh"]})()

    class Response:
        headers = {}

        def __init__(self, url):
            self.url = url

        def raise_for_status(self):
            pass

        def json(self):
            assert self.url == update.LINUX_COMMITS_API
            return [{"sha": NEWEST}]

        def iter_content(self, chunk_size):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                archive.writestr("Fuzzy-Macro/README.md", "")
                for name in seen.files:
                    archive.writestr(f"Fuzzy-Macro/{name}", "")
                archive.comment = NEWEST.encode()
            return [data.getvalue()]

        def close(self):
            pass

    def get(url, **kwargs):
        seen.urls.append(url)
        return Response(url)

    def apply(destination, extracted, temp_dir, progress_callback, after_apply):
        seen.installed.append(Path(extracted))
        after_apply()
        return True

    monkeypatch.setattr(update.sys, "platform", "linux")
    monkeypatch.setattr(update, "_installation_root", lambda: str(tmp_path))
    monkeypatch.setattr(update, "_run_refreshed_updater", lambda *args, **kwargs: None)
    monkeypatch.setattr(update.requests, "get", get)
    monkeypatch.setattr(update, "_create_backup", lambda *args: None)
    monkeypatch.setattr(update, "_apply_downloaded_update", apply)
    monkeypatch.setattr(update, "msgBox", lambda title, text: seen.messages.append(title))
    monkeypatch.setattr(update, "msgBoxOkCancel", lambda title, text: True)
    return seen


@pytest.mark.parametrize("channel", ["stable", "beta"])
def test_update_installs_the_newest_commit_of_the_linux_branch(linux, channel):
    linux.marker.write_text("1111111")
    assert update.update(update_channel=channel) is True
    assert linux.urls == [update.LINUX_COMMITS_API, f"https://github.com/Fuzzy-Team/Fuzzy-Macro/archive/{NEWEST}.zip"]
    assert linux.marker.read_text() == "abc1234"


def test_the_installed_commit_is_not_installed_again(linux):
    linux.marker.write_text("abc1234")
    assert update.update() is False
    assert linux.messages == ["Up to date"] and not linux.installed
    assert update.check_for_updates_silent()["available"] is False


def test_latest_follows_the_linux_branch(linux):
    assert update.update_from_commit("latest") is True
    assert linux.urls == [f"https://github.com/Fuzzy-Team/Fuzzy-Macro/archive/refs/heads/{update.LINUX_BRANCH}.zip"]
    assert linux.marker.read_text() == "abc1234"


@pytest.mark.parametrize("start", [update.update, lambda: update.update_from_commit("1234567")])
def test_a_commit_without_linux_support_is_refused(linux, start):
    linux.files = []
    assert start() is False
    assert linux.messages == ["Update failed"] and not linux.installed and not linux.marker.exists()


def test_the_startup_check_offers_the_newest_commit(linux):
    assert update.check_for_updates_silent() == {"available": True, "current_version": "1.5.0", "latest_version": "abc1234"}
    linux.marker.write_text("1111111")
    assert update.check_for_updates_silent()["current_version"] == "1.5.0 - 1111111"


def test_the_startup_check_leaves_a_git_checkout_alone(linux):
    (linux.root / ".git").write_text("gitdir: elsewhere")
    assert update.check_for_updates_silent() is None
    assert linux.urls == []


@pytest.mark.parametrize("platform, branch", [("linux", update.LINUX_BRANCH), ("darwin", "main"), ("win32", "main")])
def test_the_updater_refreshes_itself_from_its_own_branch(tmp_path, monkeypatch, platform, branch):
    urls = []

    def get(url, **kwargs):
        urls.append(url)
        raise OSError("stop here")

    monkeypatch.setattr(update.sys, "platform", platform)
    monkeypatch.setattr(update.requests, "get", get)
    with pytest.raises(OSError):
        update._refresh_updater(str(tmp_path))
    assert urls == [f"https://raw.githubusercontent.com/Fuzzy-Team/Fuzzy-Macro/refs/heads/{branch}/src/modules/misc/update.py"]
