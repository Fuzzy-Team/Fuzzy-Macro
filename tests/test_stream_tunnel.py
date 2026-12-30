import json
import os
import sys
import threading
import types

import pytest


@pytest.fixture
def stream_module(monkeypatch):
    """Import stream.py with screen packages stubbed when they are not installed."""
    for name in ("cv2", "numpy", "mss"):
        if name not in sys.modules:
            try:
                __import__(name)
            except ImportError:
                monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    from modules.submacros import stream
    return stream


def _bare_tunnel(stream_module):
    tunnel = stream_module.cloudflaredStream.__new__(stream_module.cloudflaredStream)
    tunnel.cloudflaredPath = "cloudflared"
    tunnel.streaming = True
    tunnel.cfToken = "launch-token"
    tunnel.cfProc = None
    tunnel.publicURL = None
    tunnel.videoKey = "video-key"
    tunnel._cfLock = threading.Lock()
    return tunnel


def test_quick_tunnel_uses_its_own_empty_config(monkeypatch, stream_module):
    """A user's cloudflared ingress config cannot route the quick stream to its own 404."""
    seen = {}

    class FakeProc:
        stdout = iter(())

        def poll(self):
            return 1

        def wait(self, timeout=None):
            return 1

        def terminate(self):
            pass

        def kill(self):
            pass

    def fake_popen(args, **kwargs):
        assert "--config" in args
        config_path = args[args.index("--config") + 1]
        with open(config_path, encoding="utf-8") as config_file:
            seen["args"] = list(args)
            seen["config"] = config_file.read()
            seen["config_path"] = config_path
        assert os.path.isabs(config_path)
        return FakeProc()

    monkeypatch.setattr(stream_module.subprocess, "Popen", fake_popen)
    tunnel = _bare_tunnel(stream_module)

    outcome, _ = tunnel._runCloudflaredAttempt("launch-token")

    assert outcome == "failed"
    assert seen["config"].strip() == "{}"
    assert seen["args"][:2] == ["cloudflared", "tunnel"]
    assert seen["args"][seen["args"].index("--url") + 1] == "http://127.0.0.1:8081"
    assert not os.path.exists(seen["config_path"])


def test_quick_tunnel_removes_config_when_launch_fails(monkeypatch, stream_module):
    """A failed process launch does not leave its temporary config behind."""
    paths = []

    def fake_popen(args, **kwargs):
        paths.append(args[args.index("--config") + 1])
        raise OSError("cloudflared unavailable")

    monkeypatch.setattr(stream_module.subprocess, "Popen", fake_popen)
    tunnel = _bare_tunnel(stream_module)

    with pytest.raises(OSError):
        tunnel._runCloudflaredAttempt("launch-token")

    assert len(paths) == 1
    assert not os.path.exists(paths[0])


def test_stream_quality_changes_slowly_and_stays_in_range(monkeypatch, stream_module):
    """Quality changed on every frame, fell under the floor and rose above the chosen resolution."""
    clock = [100.0]
    monkeypatch.setattr(stream_module.time, "monotonic", lambda: clock[0])
    tunnel = _bare_tunnel(stream_module)
    tunnel.resolution = tunnel.max_resolution = 0.75
    tunnel.last_quality_change = 0
    tunnel.jpeg_quality = 60
    tunnel.current_fps = 10
    tunnel._adjust_quality()
    tunnel._adjust_quality()
    assert tunnel.jpeg_quality == 55
    for fps in [10] * 20 + [60] * 40:
        clock[0] += 3
        tunnel.current_fps = fps
        tunnel._adjust_quality()
        assert 0.5 <= tunnel.resolution <= 0.75
    assert tunnel.resolution == 0.75


def test_stream_keeps_its_own_port_beside_another_account(monkeypatch, stream_module):
    """A second account on the same computer must not open the first account's stream or report."""
    import socket

    first, second = _bare_tunnel(stream_module), _bare_tunnel(stream_module)
    for tunnel in (first, second):
        tunnel.serverThread = tunnel._launch = None
    with socket.socket() as a, socket.socket() as b:
        a.bind(("127.0.0.1", 0))
        b.bind(("127.0.0.1", 0))
        ports = (a.getsockname()[1], b.getsockname()[1])
    monkeypatch.setattr(stream_module.cloudflaredStream, "PORTS", ports)
    assert first.ensureServer() and second.ensureServer()
    assert (first.port, second.port) == ports

    # creating a stream clears the real URL file, which a running macro may be using
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    third = stream_module.cloudflaredStream()
    third.streaming, third.cfToken = True, "launch-token"
    assert not third.ensureServer()  # every port answers, but none is its own
    assert not third.streaming and third.cfToken is None
    # start() also marks the launch done and failed immediately without spawning cloudflared when no port can be bound
    spawned = []
    monkeypatch.setattr(third, "_run_cloudflared", lambda *args: spawned.append(args))
    third.cloudflaredPath = "cloudflared"
    launch = third.start()
    assert launch.done.is_set() and launch.failed and not third.streaming and third.serverThread is None and spawned == []
    third.cloudflaredPath = None
    launch = third.start()
    assert launch.done.is_set() and launch.failed and not third.streaming and third.serverThread is None


def test_screen_key_stays_in_the_link(monkeypatch, stream_module):
    """A cookie would reach every port on this computer, including another account's."""
    import re
    import urllib.error
    import urllib.request

    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    monkeypatch.setattr(stream_module.cloudflaredStream, "PORTS", (0,))
    stream = stream_module.cloudflaredStream()
    page = stream.index("some-key")
    stream.streaming = True
    page += stream.index("some-key")
    links = re.findall(r"""["'](/(?:video_feed|fps|cooldowns)[^"']*)""", page)
    assert len(links) > 4 and all("?k=some-key" in link for link in links)
    assert "%%" not in page

    servers = []
    real_server = stream_module._StreamServer
    monkeypatch.setattr(stream_module, "_StreamServer", lambda *a: servers.append(real_server(*a)) or servers[-1])
    stream._startServerThread()
    try:
        base = f"http://127.0.0.1:{servers[0].server_address[1]}"
        with urllib.request.urlopen(f"{base}/?k={stream.videoKey}", timeout=5) as response:
            assert response.headers["Set-Cookie"] is None
        assert urllib.request.urlopen(f"{base}/fps?k={stream.videoKey}", timeout=5).status == 200
        assert urllib.request.urlopen(f"{base}/report", timeout=5).status == 200
        # like the rest of the report, the statistics open without the screen key
        with urllib.request.urlopen(f"{base}/report/statistics", timeout=5) as response:
            assert {"today", "days", "session", "older"} <= set(json.load(response))
        for path in ("/", "/fps", "/cooldowns", "/video_feed", "/fps?k=wrong"):
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(base + path, timeout=5)
            assert error.value.code == 403
    finally:
        servers[0].shutdown()
        servers[0].server_close()


def test_simultaneous_starts_take_one_port(monkeypatch, stream_module):
    """The GUI opening a report while the app starts sharing must not leave a second server running."""
    import time

    servers = []
    real_server = stream_module._StreamServer

    def slow_server(*args):
        time.sleep(0.1)  # long enough for the other caller to get here too
        servers.append(real_server(*args))
        return servers[-1]

    monkeypatch.setattr(stream_module, "_StreamServer", slow_server)
    monkeypatch.setattr(stream_module.cloudflaredStream, "PORTS", (0,))
    tunnel = _bare_tunnel(stream_module)
    tunnel.serverThread = tunnel._launch = None
    callers = [threading.Thread(target=tunnel._startServerThread) for _ in range(4)]
    for caller in callers:
        caller.start()
    for caller in callers:
        caller.join(5)
    try:
        assert len(servers) == 1 and tunnel.serverThread.is_alive()
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


@pytest.mark.parametrize("sent", ["fresh", "old", "broken"])
def test_the_stream_draws_the_ai_detections_it_was_sent(monkeypatch, tmp_path, stream_module, sent):
    cv2, np = pytest.importorskip("cv2"), pytest.importorskip("numpy")
    from modules.screen import mss_session, overlay, screen_stream, virtual_display

    class Screen:
        monitors = [None, {"left": 0, "top": 0, "width": 400, "height": 300}]
        __enter__ = lambda self: self
        __exit__ = lambda self, *args: None
        grab = lambda self, monitor: np.zeros((600, 800, 4), np.uint8)  # Retina

    tunnel = stream_module.cloudflaredStream()
    encode = tunnel._encode_jpeg

    def encode_once(screen, options):
        tunnel.streaming = False
        return encode(screen, options)

    monkeypatch.setattr(mss_session, "new_mss", lambda **options: Screen())
    monkeypatch.setattr(screen_stream, "grab_without_notifications", lambda *area: None)
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    monkeypatch.setattr(overlay, "STREAM_FILE", str(tmp_path / "stream_boxes.json"))
    overlay.publish_to_stream((0, 0), (400, 300), [(100, 100, 200, 200, "Haste", "target")], lambda: True)
    if sent == "old":
        monkeypatch.setattr(overlay, "HOLD", -1)
    elif sent == "broken":  # the stream goes on without the boxes
        (tmp_path / "stream_boxes.json").write_text("{}")
    monkeypatch.setattr(tunnel, "_encode_jpeg", encode_once)
    tunnel.streaming, tunnel.viewers = True, 1
    tunnel._capture_screen(tunnel.videoKey)
    jpeg = tunnel._frame_chunk.split(b"\r\n\r\n", 1)[1]
    frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert bool(frame[300, 198:203].max() > 150) is (sent == "fresh")
    assert frame[500, 700].max() < 20
