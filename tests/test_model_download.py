"""Model downloads over a connection that drops, against a local server."""
import hashlib
import io
import json
import os
import subprocess
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from modules.misc import modelManager, settingsManager

KB = 1024
MODEL = "vicious_bee.onnx"
CONTENT = bytes(range(256)) * 4000


class Server:
    """Serves CONTENT. Each entry in `cuts` ends one response after that many bytes."""

    def __init__(self):
        self.cuts = []
        self.ranges = True
        self.status = None
        self.requests = []
        self.sent = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                asked = self.headers.get("Range")
                outer.requests.append(asked)
                if outer.status:
                    self.send_error(outer.status)
                    return
                start = int(asked[len("bytes="):-1]) if asked and outer.ranges else 0
                body = CONTENT[start:]
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if outer.cuts:
                    body = body[:outer.cuts.pop(0)]
                outer.sent += len(body)
                self.wfile.write(body)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}/{MODEL}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def server():
    server = Server()
    yield server
    server.http.shutdown()
    server.http.server_close()


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    waits = []
    monkeypatch.setattr(modelManager.time, "sleep", waits.append)
    return waits


def test_a_dropped_download_continues_where_it_stopped(server, tmp_path):
    server.cuts = [320 * KB, 160 * KB]
    modelManager._download_file(server.url, str(tmp_path / MODEL))
    assert (tmp_path / MODEL).read_bytes() == CONTENT
    assert server.requests == [None, f"bytes={320 * KB}-", f"bytes={480 * KB}-"]
    assert server.sent == len(CONTENT)


def test_a_cut_off_download_is_noticed_without_an_error_from_urllib3(server, tmp_path, monkeypatch):
    """urllib3 1 ends a short response as if it were complete."""
    server.cuts = [320 * KB]
    get = requests.get

    def lenient(*args, **kwargs):
        response = get(*args, **kwargs)
        response.raw.enforce_content_length = False
        response.raw.length_remaining = None
        return response

    monkeypatch.setattr(modelManager.requests, "get", lenient)
    modelManager._download_file(server.url, str(tmp_path / MODEL))
    assert (tmp_path / MODEL).read_bytes() == CONTENT


def test_a_server_that_cannot_continue_sends_the_file_again(server, tmp_path):
    server.ranges = False
    server.cuts = [320 * KB]
    modelManager._download_file(server.url, str(tmp_path / MODEL))
    assert (tmp_path / MODEL).read_bytes() == CONTENT


def test_many_drops_are_fine_while_the_download_moves_forward(server, tmp_path):
    server.cuts = [96 * KB] * 9
    modelManager._download_file(server.url, str(tmp_path / MODEL))
    assert (tmp_path / MODEL).read_bytes() == CONTENT


@pytest.mark.parametrize("ranges", [True, False])
def test_a_download_that_gets_no_further_gives_up(server, tmp_path, waits, ranges):
    server.ranges = ranges
    server.cuts = [320 * KB] + [0 if ranges else 320 * KB] * 50
    with pytest.raises(requests.RequestException):
        modelManager._download_file(server.url, str(tmp_path / MODEL))
    assert len(server.requests) == 1 + modelManager.DOWNLOAD_TRIES
    assert waits == [1, 1, 2, 4, 8]


def test_a_refused_file_is_not_retried(server, tmp_path):
    server.status = 404
    with pytest.raises(requests.HTTPError):
        modelManager._download_file(server.url, str(tmp_path / MODEL))
    assert len(server.requests) == 1


@pytest.fixture
def models(server, tmp_path, monkeypatch):
    """The model folder, with MODEL on the server."""
    sha = hashlib.sha1(b"blob %d\0" % len(CONTENT) + CONTENT).hexdigest()
    monkeypatch.setattr(modelManager, "MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(modelManager, "_supported_model_names", lambda: (MODEL,))
    monkeypatch.setattr(modelManager, "_remote_tree", lambda url: [
        {"path": MODEL, "sha": sha, "download_url": server.url}])
    monkeypatch.setattr(modelManager, "_open_repo_zip", lambda: pytest.fail("downloaded every model"))
    return tmp_path


def test_one_drop_does_not_download_every_model(server, models):
    """Any failed file used to fetch the zip of the whole model repository."""
    server.cuts = [320 * KB]
    result = modelManager.ensure_missing_models([MODEL])
    assert result["downloaded"] == [MODEL]
    assert (models / MODEL).read_bytes() == CONTENT


def lockOut(path):
    """Leave the file in place without the right to open it."""
    if sys.platform == "win32":
        subprocess.run(["icacls", str(path), "/deny", "*S-1-1-0:F"], check=True, capture_output=True)
    else:
        os.chmod(path, 0)
    with pytest.raises(PermissionError):
        open(path, "rb")


def refuse(monkeypatch, path, *names):
    """Deny these os functions when the last path they get is this one."""
    def deny(function):
        def denied(*args, **kwargs):
            if str(args[-1]) == str(path):
                raise PermissionError(13, "Permission denied", str(path))
            return function(*args, **kwargs)
        return denied

    for name in names:
        monkeypatch.setattr(modelManager.os, name, deny(getattr(os, name)))


DOWNLOADS = [lambda: modelManager.ensure_missing_models([MODEL]), lambda: modelManager.ensure_missing_supported_models()]


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can open every file")
@pytest.mark.parametrize("download", DOWNLOADS)
def test_a_model_that_cannot_be_opened_is_downloaded_again(server, models, download):
    (models / MODEL).write_bytes(b"from an administrator")
    lockOut(models / MODEL)
    assert download()["downloaded"] == [MODEL]
    assert (models / MODEL).read_bytes() == CONTENT
    server.requests.clear()
    assert download()["skipped"] == [MODEL] and server.requests == []


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can open every file")
@pytest.mark.parametrize("downloads", [DOWNLOADS, DOWNLOADS[::-1]])
def test_a_model_that_cannot_be_replaced_says_what_to_do(server, models, monkeypatch, downloads):
    (models / MODEL).write_bytes(b"from an administrator")
    lockOut(models / MODEL)

    refuse(monkeypatch, models / MODEL, "remove", "replace")
    for download in downloads:
        result = download()
        assert result["downloaded"] == result["skipped"] == [] and "as administrator" in result["failures"][MODEL]
        assert len(server.requests) == 1  # downloaded once to find out, and not again
    assert [path.name for path in models.iterdir() if path.name != modelManager.DOWNLOAD_LOCK_NAME] == [MODEL]


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can open every file")
def test_a_model_the_user_deleted_is_not_called_locked_again(server, models, monkeypatch):
    with monkeypatch.context() as denied:
        (models / MODEL).write_bytes(b"from an administrator")
        lockOut(models / MODEL)
        refuse(denied, models / MODEL, "remove", "replace")
        assert MODEL in modelManager.ensure_missing_models([MODEL])["failures"]
    os.remove(models / MODEL)
    for content in (CONTENT, b"from an administrator"):
        assert modelManager.ensure_missing_models([MODEL])["downloaded"] == [MODEL]
        assert (models / MODEL).read_bytes() == CONTENT
        (models / MODEL).write_bytes(content)
        lockOut(models / MODEL)


def test_a_model_that_opens_is_kept_when_it_cannot_be_replaced(models, monkeypatch):
    (models / MODEL).write_bytes(b"older")
    (models / "new").write_bytes(CONTENT)
    refuse(monkeypatch, models / MODEL, "replace")
    with pytest.raises(PermissionError):
        modelManager._replaceModel(str(models / "new"), str(models / MODEL))
    assert (models / MODEL).read_bytes() == b"older"


@pytest.mark.parametrize("error", [PermissionError(13, "Permission denied"), OSError(24, "Too many open files")])
def test_a_model_that_did_not_open_survives_being_offline(server, models, monkeypatch, error):
    (models / MODEL).write_bytes(CONTENT)
    opened = open

    def cannotOpen(path, *args, **kwargs):
        if str(path) == str(models / MODEL):
            raise error
        return opened(path, *args, **kwargs)

    def offline(*args):
        raise OSError("offline")

    monkeypatch.setattr(modelManager, "open", cannotOpen, raising=False)
    monkeypatch.setattr(modelManager, "_remote_tree", offline)
    monkeypatch.setattr(modelManager, "_open_repo_zip", offline)
    modelManager.ensure_missing_models([MODEL])
    assert (models / MODEL).read_bytes() == CONTENT
    assert [path.name for path in models.iterdir() if path.name != modelManager.DOWNLOAD_LOCK_NAME] == [MODEL]


def test_a_model_an_antivirus_is_still_checking_is_kept(server, models, monkeypatch):
    (models / MODEL).write_bytes(CONTENT)
    answers = iter([PermissionError(13, "Permission denied")])

    def openOnceRefused(path, *args, **kwargs):
        for error in answers:
            raise error
        return open(path, *args, **kwargs)

    monkeypatch.setattr(modelManager, "open", openOnceRefused, raising=False)
    assert modelManager.ensure_missing_models([MODEL])["skipped"] == [MODEL]
    assert server.requests == []


def importProfile(folder, monkeypatch):
    for name, made in (("getPresetsDir", "presets"), ("getAccountsDir", "accounts")):
        monkeypatch.setattr(settingsManager, name, lambda path=str(folder / made): path)
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    data = {"profile_name": "shared", "settings": {}, "fields": {}, "generalsettings": {}}
    ok, message = settingsManager.importProfileContent(json.dumps(data), "shared")
    assert ok, message
    return folder / "presets" / "shared.json"


def downloadModel(folder, monkeypatch):
    modelManager.ensure_missing_models([MODEL])
    return folder / MODEL


def unzipModel(folder, monkeypatch):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(f"models-main/{MODEL}", CONTENT)
    with zipfile.ZipFile(data) as archive:
        modelManager._extract_model_from_archive(archive, MODEL, str(folder / MODEL))
    return folder / MODEL


@pytest.mark.skipif(sys.platform != "win32", reason="Windows permissions")
@pytest.mark.parametrize("make", [downloadModel, unzipModel, importProfile])
def test_moved_files_get_the_permissions_of_their_folder(models, monkeypatch, make):
    """A model saved while the macro ran as administrator could not be opened in a normal run."""
    everyUser = "*S-1-5-11:(OI)(CI)F"
    subprocess.run(["icacls", str(models), "/grant", everyUser], check=True, capture_output=True)

    def permissions(path):
        listed = subprocess.run(["icacls", str(path)], check=True, capture_output=True, text=True).stdout
        return sorted(listed.replace(str(path), "").split("\n\n")[0].split())

    made = make(models, monkeypatch)
    beside = models / "beside"
    beside.mkdir() if made.is_dir() else beside.write_bytes(b"")
    assert permissions(made) == permissions(beside)


def test_a_mac_that_cannot_be_checked_counts_as_intel(monkeypatch):
    def run(*_args, **_kwargs):
        raise FileNotFoundError("sysctl")

    monkeypatch.setattr(modelManager.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(modelManager.subprocess, "run", run)
    assert modelManager._intel_mac() is True


@pytest.mark.parametrize("intel, suffix", [(True, ".onnx"), (False, ".mlmodelc")])
def test_intel_macs_use_the_onnx_models(monkeypatch, intel, suffix):
    """Core ML can abort or segfault the whole process on Intel Macs."""
    monkeypatch.setattr(modelManager, "_coreml", False)
    monkeypatch.setattr(modelManager, "_macos_version", lambda: (14, 8))
    monkeypatch.setattr(modelManager, "_intel_mac", lambda: intel)
    monkeypatch.setattr(modelManager, "onnx_text_reading", lambda: False)
    monkeypatch.setitem(sys.modules, "CoreML", object())

    names = modelManager._supported_model_names()

    assert "token_detection_standard" + suffix in names
