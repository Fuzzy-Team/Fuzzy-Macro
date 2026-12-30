"""Model downloads over a connection that drops, against a local server."""
import hashlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from modules.misc import modelManager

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


def test_one_drop_does_not_download_every_model(server, tmp_path, monkeypatch):
    """Any failed file used to fetch the zip of the whole model repository."""
    server.cuts = [320 * KB]
    sha = hashlib.sha1(b"blob %d\0" % len(CONTENT) + CONTENT).hexdigest()
    monkeypatch.setattr(modelManager, "MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(modelManager, "_remote_tree", lambda url: [
        {"path": MODEL, "sha": sha, "download_url": server.url}])
    monkeypatch.setattr(modelManager, "_open_repo_zip", lambda: pytest.fail("downloaded every model"))
    result = modelManager.ensure_missing_models([MODEL])
    assert result["downloaded"] == [MODEL]
    assert (tmp_path / MODEL).read_bytes() == CONTENT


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
