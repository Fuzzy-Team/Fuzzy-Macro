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
