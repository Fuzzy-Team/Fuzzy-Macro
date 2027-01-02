import contextlib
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
    tunnel.target_fps = 60
    tunnel._adjust_quality(10)
    tunnel._adjust_quality(10)
    assert tunnel.jpeg_quality == 55
    for fps in [10] * 20 + [60] * 40:
        clock[0] += 3
        tunnel._adjust_quality(fps)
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
        with urllib.request.urlopen(f"{base}/report?k={stream.reportKey}", timeout=5) as response:
            assert response.status == 200
            page = response.read().decode("utf-8")
        assert 'reportUrl("report/data")' in page
        with urllib.request.urlopen(f"{base}/report/statistics?k={stream.reportKey}", timeout=5) as response:
            assert {"today", "days", "session", "older"} <= set(json.load(response))
        for path in ("/", "/fps", "/cooldowns", "/video_feed", "/fps?k=wrong",
                     "/report", "/report/statistics", "/report?k=wrong",
                     # a report link must not open the screen, by any path
                     f"/?k={stream.reportKey}", f"/fps?k={stream.reportKey}", f"/video_feed?k={stream.reportKey}",
                     f"/cooldowns?k={stream.reportKey}", f"/reports?k={stream.reportKey}"):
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
def test_the_stream_draws_the_ai_detections_it_was_sent(monkeypatch, tmp_path, stream, sent):
    cv2, np = pytest.importorskip("cv2"), pytest.importorskip("numpy")
    from modules.screen import mss_session, overlay, screen_stream, virtual_display

    class Screen:
        monitors = [None, {"left": 0, "top": 0, "width": 400, "height": 300}]
        __enter__ = lambda self: self
        __exit__ = lambda self, *args: None
        grab = lambda self, monitor: np.zeros((600, 800, 4), np.uint8)  # Retina

    encode = stream._encode_jpeg

    def encode_once(screen, options):
        stream.streaming = False
        return encode(screen, options)

    monkeypatch.setattr(mss_session, "new_mss", lambda **options: Screen())
    for name in ("start", "stop", "grab", "grab_without_notifications"):
        monkeypatch.setattr(screen_stream, name, lambda *args: None)
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    monkeypatch.setattr(overlay, "STREAM_FILE", str(tmp_path / "stream_boxes.json"))
    overlay.publish_to_stream((0, 0), (400, 300), [(100, 100, 200, 200, "Haste", "target")], lambda: True)
    if sent == "old":
        monkeypatch.setattr(overlay, "HOLD", -1)
    elif sent == "broken":  # the stream goes on without the boxes
        (tmp_path / "stream_boxes.json").write_text("{}")
    monkeypatch.setattr(stream, "_encode_jpeg", encode_once)
    stream._capture_screen(stream.videoKey)
    jpeg = stream._frame_chunk.split(b"\r\n\r\n", 1)[1]
    frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert bool(frame[300, 198:203].max() > 150) is (sent == "fresh")
    assert frame[500, 700].max() < 20


@pytest.fixture
def stream(monkeypatch, stream_module):
    """A stream with a viewer, on a clock that only sleeping moves."""
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    stream = stream_module.cloudflaredStream()
    stream.streaming = True
    stream.viewers = 1
    stream.clock = [100.0]
    monkeypatch.setattr(stream_module, "time", types.SimpleNamespace(
        monotonic=lambda: stream.clock[0], time=lambda: stream.clock[0],
        sleep=lambda seconds: stream.clock.__setitem__(0, stream.clock[0] + seconds)))
    return stream


def _fake_capture(monkeypatch, stream, grab):
    """Capture from grab() instead of the screen. Returns the screen_stream starts and stops."""
    import modules.screen as screen_pkg
    np = pytest.importorskip("numpy")
    calls = []
    fake = types.SimpleNamespace(start=calls.append, stop=lambda: calls.append("stop"), grab=grab)
    display = types.SimpleNamespace(active=lambda: False, DisplayError=RuntimeError)
    from modules.screen import mss_session as real_mss_session
    sct = types.SimpleNamespace(monitors=[{}, dict(left=0, top=0, width=200, height=100)])
    monkeypatch.setitem(sys.modules, "modules.screen.mss_session",
                        types.SimpleNamespace(new_mss=lambda **_: contextlib.nullcontext(sct),
                                              primary_monitor=real_mss_session.primary_monitor))
    for name, module in (("screen_stream", fake), ("virtual_display", display)):
        monkeypatch.setattr(screen_pkg, name, module, raising=False)
        monkeypatch.setitem(sys.modules, "modules.screen." + name, module)
    monkeypatch.setattr(stream, "_encode_jpeg", lambda screen, _: (True, np.zeros(7, np.uint8)))
    return calls


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_capture_sends_only_what_changed(monkeypatch, stream_module, stream, platform):
    """A still screen is sent once more, then only every 2 s; wide screens are capped and still shrink."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    monkeypatch.setattr(stream_module.sys, "platform", platform)
    still, moved = np.zeros((100, 200, 4), dtype=np.uint8), np.full((100, 200, 4), 9, dtype=np.uint8)
    frames = [still] * 25 + [moved]
    shapes, sent = [], []

    def grab(*_area):
        if len(frames) == 20:
            stream.target_fps = 5
        if len(frames) == 1:
            stream.streaming = False
            stream.resolution = 0.5  # what a slow viewer causes
        return frames.pop(0)

    calls = _fake_capture(monkeypatch, stream, grab)
    monkeypatch.setattr(stream, "_encode_jpeg", lambda screen, _: (shapes.append(screen.shape[:2]) or True, np.zeros(7, np.uint8)))
    monkeypatch.setattr(stream.frame_condition, "notify_all", lambda: sent.append(stream._frame_kind))
    stream.max_width = 100

    stream._run_capture(stream.videoKey)

    assert sent == ["changed", "repeat", "keepalive", "resumed"]
    assert shapes == [(50, 100), (50, 100), (25, 50)]
    assert b"Content-Length: 7\r\n\r\n" in stream._frame_chunk
    assert calls == ["stop", 15, "stop", 5] + ["stop"] * (platform == "darwin")


@pytest.mark.parametrize("fps", [15, 30, 60])
def test_late_wakeups_do_not_slow_the_capture(monkeypatch, stream, fps):
    """Windows can sleep in 15.6 ms steps; the rate must stay high enough for quality to recover."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    tick, grabs = 1 / 64, []

    def grab(*_area):
        stream.clock[0] += 0.005
        grabs.append(stream.clock[0])
        stream.streaming = len(grabs) < 200
        return np.full((10, 20, 4), len(grabs), dtype=np.uint8)

    def sleep(seconds):
        if seconds:
            stream.clock[0] = ((stream.clock[0] + seconds) // tick + 1) * tick

    _fake_capture(monkeypatch, stream, grab)
    monkeypatch.setattr(sys.modules[type(stream).__module__].time, "sleep", sleep)
    stream.target_fps = fps
    stream._run_capture(stream.videoKey)
    assert fps * 0.9 < (len(grabs) - 1) / (grabs[-1] - grabs[0]) < fps * 1.05


@pytest.mark.parametrize("kinds, target, shown, quality", [
    (["changed"] * 40 + ["repeat"] + ["keepalive"] * 12 + ["resumed"] + ["changed"] * 40, 15, 15, 60),
    (["changed", "repeat"] * 40, 60, 30, 60),  # a 30 FPS game
    (["changed"] * 40, 60, 15, 55),  # a viewer or encoder that can't keep up
])
def test_only_slow_delivery_lowers_quality(monkeypatch, stream, kinds, target, shown, quality):
    monkeypatch.setattr(stream, "start_capture_thread", lambda _key: None)
    stream.target_fps = target
    viewer = stream.generateFrames(stream.videoKey)
    for kind in kinds:
        stream.clock[0] += 2 if kind == "keepalive" else 1 / (60 if "repeat" in kinds[:2] else 15)
        stream._frame_chunk, stream._frame_kind = b"frame", kind
        stream._frame_id += 1
        next(viewer)
    assert round(stream.current_fps) == shown
    assert stream.jpeg_quality == quality


def test_settings_apply_without_undoing_the_adaptive_quality(stream):
    settings = dict(stream_fps=30, stream_max_width=0, stream_quality=80, stream_resolution=0.75)
    stream.configure(settings)
    assert (stream.target_fps, stream.max_width, stream.jpeg_quality, stream.resolution) == (30, 0, 80, 0.75)
    stream.jpeg_quality, stream.resolution = 40, 0.5
    stream.configure(settings)
    assert (stream.jpeg_quality, stream.resolution) == (40, 0.5)
