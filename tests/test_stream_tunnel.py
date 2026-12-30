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


def _bounded_sleep(stream, limit=20):
    """A no-wait sleep that ends a stuck capture loop. The loop catches exceptions, so raising would not."""
    calls = [0]

    def sleep(_seconds):
        calls[0] += 1
        if calls[0] >= limit:
            stream.streaming = False
    return sleep


def test_stream_configure_clamps_and_scales_quality_thresholds(monkeypatch, stream_module):
    """Low FPS targets keep adaptive quality scaled to target_fps and skip idle screens."""
    clock = [100.0]
    monkeypatch.setattr(stream_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    stream = stream_module.cloudflaredStream()
    assert stream.target_fps == 15
    assert stream._configured_max_width == 1280

    stream.configure(resolution=0.35, target_fps=10, jpeg_quality=50, max_width=960)
    assert (stream.target_fps, stream.max_resolution, stream.resolution, stream.jpeg_quality, stream._configured_max_width) == (10, 0.35, 0.35, 50, 960)

    # At 10 FPS target, 9.5 FPS is above the high threshold (9.17) and must not exceed configured quality/resolution.
    stream.current_fps = 9.5
    stream._adjust_quality()
    assert stream.jpeg_quality == 50 and stream.resolution == 0.35

    # Below half of target FPS (5.0) steps quality down; static frames skip degradation.
    clock[0] += 3
    stream.current_fps = 3.0
    stream._adjust_quality()
    assert stream.jpeg_quality == 45

    stream._frames_unchanged = True
    clock[0] += 3
    stream.update_fps(stream_module.deque([0.0] * 30, maxlen=60))
    assert stream.jpeg_quality == 45

    # Out-of-range values clamp safely.
    stream.configure(resolution=5.0, target_fps=500, jpeg_quality=1, max_width=-10)
    assert (stream.target_fps, stream.max_resolution, stream.jpeg_quality, stream._configured_max_width) == (60, 1.0, 20, 0)


def test_stream_cooldowns_cache_reuses_recent_read(monkeypatch, stream_module):
    """Repeated /cooldowns polls within the TTL reuse one disk read and count ready_in down."""
    mono = [10.0]
    epoch = [100.0]
    calls = []
    monkeypatch.setattr(stream_module.time, "monotonic", lambda: mono[0])
    monkeypatch.setattr(stream_module.time, "time", lambda: epoch[0])
    monkeypatch.setattr(stream_module, "get_cooldown_rows", lambda: calls.append(1) or [("wealth_clock", 130.0)])
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    stream = stream_module.cloudflaredStream()

    first = stream.cooldowns()
    mono[0] += 2.0
    epoch[0] += 2.0
    second = stream.cooldowns()
    mono[0] += 4.0
    epoch[0] += 4.0
    third = stream.cooldowns()

    assert len(calls) == 2
    assert first == [{"name": "Wealth Clock", "ready_in": 30.0}]
    assert second == [{"name": "Wealth Clock", "ready_in": 28.0}]
    assert third == [{"name": "Wealth Clock", "ready_in": 24.0}]


def test_stream_html_pauses_when_hidden_and_parses_as_js(monkeypatch, stream_module):
    """The viewer page pauses capture/polling when hidden, starts paused in background tabs, and parses as JS."""
    import shutil
    import subprocess

    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    stream = stream_module.cloudflaredStream()
    stream.streaming = True
    page = stream.index("test-key")
    assert "visibilitychange" in page
    assert "removeAttribute('src')" in page
    assert '<img src="' not in page
    assert "if (!paused)" in page
    assert "%%" not in page

    node = shutil.which("node")
    if node:
        script = page.split("<script>", 1)[1].split("</script>", 1)[0]
        result = subprocess.run([node, "--check"], input=script, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr


def test_capture_screen_skips_unchanged_and_caps_width(monkeypatch, stream_module):
    """Changed frames flush once for Chromium, then skip re-encoding; wider frames cap to max_width."""
    import types
    import modules.screen as screen_pkg

    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    stream = stream_module.cloudflaredStream()
    stream.streaming = True
    stream.videoEnabled = True
    stream.viewers = 1
    stream.configure(resolution=1.0, target_fps=60, jpeg_quality=60, max_width=100)

    raw_frame = np.zeros((100, 200, 4), dtype=np.uint8)
    raw_frame[:, :, 3] = 255
    encode_shapes = []
    published = []
    orig_notify = stream.frame_condition.notify_all

    def record_notify():
        if stream._frame_chunk is not None:
            published.append((stream._frame_id, stream._frame_kind))
        orig_notify()

    monkeypatch.setattr(stream.frame_condition, "notify_all", record_notify)

    def fake_encode(screen, _param):
        encode_shapes.append(screen.shape)
        if len(encode_shapes) >= 2:
            stream.streaming = False
        return True, np.frombuffer(b"fakejpg", dtype=np.uint8)

    grabs = [0]

    class FakeMss:
        monitors = [{}, {"left": 0, "top": 0, "width": 200, "height": 100}]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def grab(self, _monitor):
            grabs[0] += 1
            if grabs[0] == 4:
                # Mutate a pixel on the 4th frame after flush (2) and skip (3).
                stream.resolution = 0.5  # what a slow viewer causes: half of the capped size
                changed = raw_frame.copy()
                changed[0, 0, 0] = 255
                return changed
            return raw_frame

    fake_ss = types.SimpleNamespace(
        start=lambda max_fps=60: False,
        stop=lambda: None,
        latest_token=lambda *_a: None,
        grab=lambda *_a: None,
        grab_without_notifications=lambda *_a: None,
    )
    fake_vd = types.SimpleNamespace(active=lambda: False, DisplayError=RuntimeError)
    fake_mss_mod = types.SimpleNamespace(new_mss=lambda **_kw: FakeMss())

    monkeypatch.setattr(stream, "_encode_jpeg", fake_encode)
    monkeypatch.setattr(screen_pkg, "screen_stream", fake_ss, raising=False)
    monkeypatch.setattr(screen_pkg, "virtual_display", fake_vd, raising=False)
    monkeypatch.setitem(sys.modules, "modules.screen.screen_stream", fake_ss)
    monkeypatch.setitem(sys.modules, "modules.screen.virtual_display", fake_vd)
    monkeypatch.setitem(sys.modules, "modules.screen.mss_session", fake_mss_mod)
    monkeypatch.setattr(stream_module.time, "sleep", _bounded_sleep(stream))

    stream._capture_screen(stream.videoKey)

    # Frame 1 changed, frame 2 flushed (no re-encode), frame 3 skipped, frame 4 changed_after_idle.
    assert grabs[0] == 4
    assert encode_shapes == [(50, 100, 4), (25, 50, 4)]
    assert published == [(1, "changed"), (2, "flush"), (3, "changed_after_idle")]
    assert stream._frame_id == 3
    assert b"Content-Length: 7\r\n\r\nfakejpg\r\n" in stream._frame_chunk


def test_static_screen_keepalives_do_not_lower_quality(monkeypatch, stream_module):
    """Flush and 2s keepalive frames during an idle stretch must not lower JPEG quality or resolution."""
    mono = [100.0]
    epoch = [1000.0]
    monkeypatch.setattr(stream_module.time, "monotonic", lambda: mono[0])
    monkeypatch.setattr(stream_module.time, "time", lambda: epoch[0])
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    stream = stream_module.cloudflaredStream()
    stream.streaming = True
    stream.videoEnabled = True
    stream.configure(resolution=0.75, target_fps=15, jpeg_quality=60, max_width=1280)
    monkeypatch.setattr(stream, "start_capture_thread", lambda _key: None)

    gen = stream.generateFrames(stream.videoKey)

    def publish(kind, dt):
        mono[0] += dt
        epoch[0] += dt
        with stream.frame_condition:
            stream._frame_chunk = b"frame"
            stream._frame_id += 1
            stream._frame_kind = kind
        return next(gen)

    # 35 moving frames at ~15 FPS
    for _ in range(35):
        publish("changed", 1.0 / 15.0)
    # 1 flush + 12 keepalives spanning 24 seconds of static screen
    publish("flush", 1.0 / 15.0)
    for _ in range(12):
        publish("keepalive", 2.0)
    # Resume motion: history resets so the 24s idle gap does not trigger degradation
    for _ in range(5):
        publish("changed_after_idle" if _ == 0 else "changed", 1.0 / 15.0)

    assert stream.jpeg_quality == 60
    assert stream.resolution == 0.75
    assert stream.current_fps > 14  # the still stretch is not averaged in


def test_windows_probes_desktop_duplication_once_and_keeps_calling_grab(monkeypatch, stream_module):
    """On Windows, start() runs once per instance even across reconnects and grab() keeps getting called."""
    import types
    import modules.screen as screen_pkg

    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    monkeypatch.setattr(stream_module.sys, "platform", "win32")
    stream = stream_module.cloudflaredStream()

    start_calls = []
    grab_calls = []
    raw_frame = np.zeros((20, 20, 4), dtype=np.uint8)

    class FakeMss:
        monitors = [{}, {"left": 0, "top": 0, "width": 20, "height": 20}]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def grab(self, _monitor):
            return raw_frame

    fake_ss = types.SimpleNamespace(
        start=lambda max_fps=60: start_calls.append(max_fps) or False,
        stop=lambda: None,
        latest_token=lambda *_a: None,
        grab=lambda *a: grab_calls.append(a) or None,
        grab_without_notifications=lambda *_a: None,
    )
    fake_vd = types.SimpleNamespace(active=lambda: False, DisplayError=RuntimeError)
    fake_mss_mod = types.SimpleNamespace(new_mss=lambda **_kw: FakeMss())

    def fake_encode(_screen, _param):
        stream.streaming = False
        return True, np.frombuffer(b"jpg", dtype=np.uint8)

    monkeypatch.setattr(stream, "_encode_jpeg", fake_encode)
    monkeypatch.setattr(screen_pkg, "screen_stream", fake_ss, raising=False)
    monkeypatch.setattr(screen_pkg, "virtual_display", fake_vd, raising=False)
    monkeypatch.setitem(sys.modules, "modules.screen.screen_stream", fake_ss)
    monkeypatch.setitem(sys.modules, "modules.screen.virtual_display", fake_vd)
    monkeypatch.setitem(sys.modules, "modules.screen.mss_session", fake_mss_mod)
    monkeypatch.setattr(stream_module.time, "sleep", _bounded_sleep(stream))

    for _ in range(2):
        stream.streaming = True
        stream.videoEnabled = True
        stream.viewers = 1
        stream._capture_screen(stream.videoKey)

    assert len(start_calls) == 1
    assert len(grab_calls) == 2


def test_macos_stream_updates_fps_both_ways_skips_vd_and_stops_on_exit_race(monkeypatch, stream_module):
    """macOS restarts stream FPS up and down, skips screen_stream on virtual display, and stops cleanly."""
    import types
    import modules.screen as screen_pkg

    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    monkeypatch.setattr(stream_module.sys, "platform", "darwin")
    stream = stream_module.cloudflaredStream()
    stream.streaming = True
    stream.videoEnabled = True
    stream.viewers = 1
    stream.configure(resolution=1.0, target_fps=60, jpeg_quality=60, max_width=100)

    start_calls = []
    stop_calls = []
    token_calls = []
    grab_calls = []
    vd_active = [False]
    mono = [10.0]
    raw_frame = np.zeros((20, 40, 4), dtype=np.uint8)
    tokens = [object(), object()]
    step = [0]

    class FakeMss:
        monitors = [{}, {"left": 0, "top": 0, "width": 40, "height": 20}]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def grab(self, _monitor):
            return raw_frame

    def fake_latest_token(*_a):
        token_calls.append(mono[0])
        if step[0] == 0:
            return tokens[0]
        if step[0] in (1, 2, 3):
            return tokens[0]
        return tokens[1]

    def fake_grab(*_a):
        grab_calls.append(step[0])
        return raw_frame

    def fake_encode(_screen, _param):
        encode_calls[0] += 1
        if encode_calls[0] == 1:
            # Lower FPS while running (M1)
            stream.configure(target_fps=15)
        elif encode_calls[0] >= 2:
            # Stop race: streaming cleared while capture_thread still points to this thread (M3)
            vd_active[0] = False
            stream.viewers = 0
            stream.streaming = False
        return True, np.frombuffer(b"jpg", dtype=np.uint8)

    fake_ss = types.SimpleNamespace(
        start=lambda max_fps=60: start_calls.append(max_fps) or True,
        stop=lambda: stop_calls.append(1),
        latest_token=fake_latest_token,
        grab=fake_grab,
        grab_without_notifications=lambda *_a: None,
    )
    fake_vd = types.SimpleNamespace(
        active=lambda: vd_active[0],
        origin=lambda: (0, 0),
        size=lambda: (40, 20),
        DisplayError=RuntimeError,
    )
    fake_mss_mod = types.SimpleNamespace(new_mss=lambda **_kw: FakeMss())

    encode_calls = [0]
    bounded_sleep = _bounded_sleep(stream)
    published = []
    orig_notify = stream.frame_condition.notify_all

    def record_notify():
        if stream._frame_chunk is not None:
            published.append(stream._frame_kind)
        orig_notify()
        # Tick 1=changed -> tick 2=flush -> tick 3=skip -> tick 4=keepalive -> tick 5=changed_after_idle
        if len(published) == 1:
            step[0] = 1
        elif len(published) == 2:
            step[0] = 2
            mono[0] += 0.1
        elif len(published) == 3:
            step[0] = 4

    def fake_sleep(_s):
        bounded_sleep(_s)
        if step[0] == 2:
            step[0] = 3
            mono[0] += 2.5

    monkeypatch.setattr(stream.frame_condition, "notify_all", record_notify)
    monkeypatch.setattr(stream, "_encode_jpeg", fake_encode)
    monkeypatch.setattr(screen_pkg, "screen_stream", fake_ss, raising=False)
    monkeypatch.setattr(screen_pkg, "virtual_display", fake_vd, raising=False)
    monkeypatch.setitem(sys.modules, "modules.screen.screen_stream", fake_ss)
    monkeypatch.setitem(sys.modules, "modules.screen.virtual_display", fake_vd)
    monkeypatch.setitem(sys.modules, "modules.screen.mss_session", fake_mss_mod)
    monkeypatch.setattr(stream_module.time, "monotonic", lambda: mono[0])
    monkeypatch.setattr(stream_module.time, "sleep", fake_sleep)

    stream.capture_thread = threading.current_thread()
    stream._capture_screen(stream.videoKey)

    assert start_calls == [60, 15]
    assert len(grab_calls) == 2  # flush, skip, and keepalive never called grab()
    assert published == ["changed", "flush", "keepalive", "changed_after_idle"]
    assert len(stop_calls) == 1
    assert stream.capture_thread is None

    # Virtual display skips both latest_token and grab (M5)
    token_calls.clear()
    grab_calls.clear()
    vd_active[0] = True
    stream.streaming = True
    stream.viewers = 1
    stream.configure(target_fps=30)
    monkeypatch.setattr(stream.frame_condition, "notify_all", orig_notify)
    monkeypatch.setattr(stream, "_encode_jpeg", lambda *_a: (setattr(stream, "streaming", False) or (True, np.frombuffer(b"jpg", dtype=np.uint8))))
    stream._capture_screen(stream.videoKey)
    assert token_calls == []
    assert grab_calls == []


def test_slow_steady_motion_keeps_quality_and_reports_content_fps(monkeypatch, stream_module):
    """Slow games keep full quality (flush counts toward delivery) and report true content FPS."""
    mono = [100.0]
    epoch = [1000.0]
    monkeypatch.setattr(stream_module.time, "monotonic", lambda: mono[0])
    monkeypatch.setattr(stream_module.time, "time", lambda: epoch[0])
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    stream = stream_module.cloudflaredStream()
    stream.streaming = True
    stream.videoEnabled = True
    stream.configure(resolution=0.75, target_fps=60, jpeg_quality=60, max_width=1280)
    monkeypatch.setattr(stream, "start_capture_thread", lambda _key: None)

    gen = stream.generateFrames(stream.videoKey)

    def publish(kind, dt):
        mono[0] += dt
        epoch[0] += dt
        with stream.frame_condition:
            stream._frame_chunk = b"frame"
            stream._frame_id += 1
            stream._frame_kind = kind
        return next(gen)

    # Alternate changed and flush frames simulating a 29 FPS game on a 60 FPS target (N1).
    for _ in range(40):
        publish("changed", 1.0 / 60.0)
        publish("flush", 1.0 / 60.0)

    assert stream.jpeg_quality == 60
    assert stream.resolution == 0.75
    assert 27.0 <= stream.current_fps <= 32.0

    # Slow 4 FPS content with idle skips between changes still reports ~4 FPS instead of 0.0 (N3).
    slow = stream_module.cloudflaredStream()
    slow.streaming = True
    slow.videoEnabled = True
    slow.configure(resolution=0.75, target_fps=15, jpeg_quality=60, max_width=1280)
    monkeypatch.setattr(slow, "start_capture_thread", lambda _key: None)
    slow_gen = slow.generateFrames(slow.videoKey)

    def publish_slow(kind, dt):
        mono[0] += dt
        epoch[0] += dt
        with slow.frame_condition:
            slow._frame_chunk = b"frame"
            slow._frame_id += 1
            slow._frame_kind = kind
        return next(slow_gen)

    for _ in range(10):
        publish_slow("changed_after_idle", 0.25)
        publish_slow("flush", 0.067)

    assert slow.jpeg_quality == 60
    assert slow.resolution == 0.75
    assert 2.5 <= slow.current_fps <= 4.0


def test_quality_change_reencodes_still_screen_and_stop_clears_stream(monkeypatch, stream_module):
    """Changing quality re-encodes a still screen on both paths, and stop race still stops SCK."""
    import types
    import modules.screen as screen_pkg

    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    monkeypatch.setattr(stream_module.cloudflaredStream, "_clearStreamURLFile", lambda self: None)
    monkeypatch.setattr(stream_module.sys, "platform", "darwin")
    stream = stream_module.cloudflaredStream()
    stream.streaming = True
    stream.videoEnabled = True
    stream.viewers = 1  # simulate _stop() clearing streaming before resetting viewers (N4)
    stream.configure(resolution=1.0, target_fps=15, jpeg_quality=60, max_width=1280)

    token = object()
    raw_frame = np.zeros((20, 20, 4), dtype=np.uint8)
    qualities = []
    stop_calls = []

    class FakeMss:
        monitors = [{}, {"left": 0, "top": 0, "width": 20, "height": 20}]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def grab(self, _monitor):
            return raw_frame

    def fake_encode(_screen, param):
        qualities.append(param[1])
        if len(qualities) == 1:
            stream.configure(jpeg_quality=80)
        else:
            stream.streaming = False
        return True, np.frombuffer(b"jpg", dtype=np.uint8)

    fake_ss = types.SimpleNamespace(
        start=lambda max_fps=60: True,
        stop=lambda: stop_calls.append(1),
        latest_token=lambda *_a: token,
        grab=lambda *_a: raw_frame,
        grab_without_notifications=lambda *_a: None,
    )
    fake_vd = types.SimpleNamespace(active=lambda: False, DisplayError=RuntimeError)
    fake_mss_mod = types.SimpleNamespace(new_mss=lambda **_kw: FakeMss())

    monkeypatch.setattr(stream, "_encode_jpeg", fake_encode)
    monkeypatch.setattr(screen_pkg, "screen_stream", fake_ss, raising=False)
    monkeypatch.setattr(screen_pkg, "virtual_display", fake_vd, raising=False)
    monkeypatch.setitem(sys.modules, "modules.screen.screen_stream", fake_ss)
    monkeypatch.setitem(sys.modules, "modules.screen.virtual_display", fake_vd)
    monkeypatch.setitem(sys.modules, "modules.screen.mss_session", fake_mss_mod)
    monkeypatch.setattr(stream_module.time, "sleep", _bounded_sleep(stream))

    stream.capture_thread = threading.current_thread()
    stream._capture_screen(stream.videoKey)

    assert qualities == [60, 80]
    assert len(stop_calls) == 1
    assert stream.capture_thread is None

    # mss / Windows path also re-encodes when only jpeg_quality changes on an identical frame.
    qualities.clear()
    stream.streaming = True
    stream.viewers = 1
    stream.configure(jpeg_quality=60)
    monkeypatch.setattr(stream_module.sys, "platform", "linux")
    stream._capture_screen(stream.videoKey)
    assert qualities == [60, 80]
