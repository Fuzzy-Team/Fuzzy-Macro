import gc
import json
import os
import sys
import threading
import types
import weakref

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
    tunnel.target_fps = 30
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


def test_fast_capture_stops_with_the_last_capture_thread(monkeypatch, stream_module):
    """A new viewer's thread can start before the previous one has ended."""
    from modules.screen import screen_stream, virtual_display
    calls = []
    monkeypatch.setattr(stream_module.sys, "platform", "darwin")
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    monkeypatch.setattr(screen_stream, "start", lambda: calls.append("start"))
    monkeypatch.setattr(screen_stream, "stop", lambda: calls.append("stop"))
    tunnel = _bare_tunnel(stream_module)
    tunnel._startFastCapture()
    tunnel._startFastCapture()
    tunnel._stopFastCapture()
    assert calls == ["start", "start"]
    tunnel._stopFastCapture()
    assert calls == ["start", "start", "stop"]


def test_a_new_session_captures_the_display_that_is_there_now(monkeypatch, stream_module):
    """Two displays can swap places while nobody watches, so the same area is then on the other one."""
    from modules.screen import screen_stream, virtual_display
    arrangement = []

    class Stream:
        failed = False

        def __init__(self, display, bounds):
            self.crop = lambda *area: display.displayID()
            self.stream = types.SimpleNamespace(stopCaptureWithCompletionHandler_=lambda _: None)

    def queryDisplays():
        return [((x, 0, 1920, 1080), types.SimpleNamespace(displayID=lambda name=name: name))
                for x, name in zip((0, 1920), arrangement)]

    monkeypatch.setattr(stream_module.sys, "platform", "darwin")
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    monkeypatch.setattr(screen_stream, "_queryDisplays", queryDisplays)
    monkeypatch.setattr(screen_stream, "_Stream", Stream)
    monkeypatch.setattr(screen_stream, "_displays", None)
    monkeypatch.setattr(screen_stream, "_enabled", False)
    monkeypatch.setattr(screen_stream, "_streams", {})
    monkeypatch.setattr(screen_stream.atexit, "register", lambda _: None)
    monkeypatch.setattr(screen_stream.time, "sleep", lambda _: None)
    tunnel = _bare_tunnel(stream_module)
    for arrangement in (["A", "B"], ["B", "A"]):
        tunnel._startFastCapture()
        assert [screen_stream.grab(x, 0, 1920, 1080) for x in (0, 1920)] == arrangement
        tunnel._stopFastCapture()


@pytest.mark.skipif(sys.platform != "darwin", reason="ScreenCaptureKit is macOS only")
def test_reconnecting_frees_the_frames_of_closed_streams(monkeypatch, stream_module):
    """Real _Stream objects, callbacks and pixel buffers. Only the native capture is a stand-in."""
    ScreenCaptureKit = pytest.importorskip("ScreenCaptureKit")
    import CoreMedia
    import Quartz
    from modules.screen import screen_stream, virtual_display
    outputs, streams = [], []
    screenType = ScreenCaptureKit.SCStreamOutputTypeScreen

    def pixelBuffer():
        return Quartz.CVPixelBufferCreate(None, 64, 32, Quartz.kCVPixelFormatType_32BGRA, None, None)[1]

    class NativeStream:
        @classmethod
        def alloc(cls):
            return cls()

        def initWithFilter_configuration_delegate_(self, contentFilter, config, output):
            self.output = output
            outputs.append(output)
            return self

        def addStreamOutput_type_sampleHandlerQueue_error_(self, output, kind, queue, error):
            return True, None

        def startCaptureWithCompletionHandler_(self, handler):
            self.output.stream_didOutputSampleBuffer_ofType_(None, pixelBuffer(), screenType)
            handler(None)

        def stopCaptureWithCompletionHandler_(self, handler):
            pass

    class RecordedStream(screen_stream._Stream):
        def __init__(self, *args):
            super().__init__(*args)
            streams.append(weakref.ref(self))

    contentFilter = types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
        initWithDisplay_excludingApplications_exceptingWindows_=lambda *_: None))
    monkeypatch.setattr(ScreenCaptureKit, "SCStream", NativeStream)
    monkeypatch.setattr(ScreenCaptureKit, "SCContentFilter", contentFilter)
    monkeypatch.setattr(CoreMedia, "CMSampleBufferGetSampleAttachmentsArray", lambda sample, create: None)
    monkeypatch.setattr(CoreMedia, "CMSampleBufferGetImageBuffer", lambda sample: sample)
    monkeypatch.setattr(virtual_display, "active", lambda: False)
    monkeypatch.setattr(screen_stream, "_queryDisplays",
                        lambda: [((0, 0, 64, 32), types.SimpleNamespace(displayID=lambda: 1))])
    monkeypatch.setattr(screen_stream, "_pixelScale", lambda left, top: 1)
    monkeypatch.setattr(screen_stream, "_Stream", RecordedStream)
    monkeypatch.setattr(screen_stream, "_displays", None)
    monkeypatch.setattr(screen_stream, "_enabled", False)
    monkeypatch.setattr(screen_stream, "_streams", {})
    monkeypatch.setattr(screen_stream.atexit, "register", lambda _: None)
    monkeypatch.setattr(screen_stream.time, "sleep", lambda _: None)
    tunnel = _bare_tunnel(stream_module)
    for _ in range(3):
        tunnel._startFastCapture()
        assert screen_stream.grab(0, 0, 64, 32).shape == (32, 64, 4)
        tunnel._stopFastCapture()
    gc.collect()
    assert len(streams) == 3
    assert [stream() for stream in streams] == [None] * 3
    # macOS can still deliver a callback after the stream is gone.
    for output in outputs:
        output.stream_didOutputSampleBuffer_ofType_(None, pixelBuffer(), screenType)
        output.stream_didStopWithError_(None, "late")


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
