"""The ScreenCaptureKit capture stream, against stubbed frameworks."""
import sys
import types

import numpy as np

from modules.screen import screen_stream


class _Recorder(types.ModuleType):
    """A framework module that notes every name read from it."""

    def __init__(self, name):
        super().__init__(name)
        self.read = set()

    def __getattr__(self, name):
        self.read.add(name)
        if name == "CVPixelBufferGetBaseAddress":
            return lambda _buffer: types.SimpleNamespace(as_buffer=bytes)
        sizes = {"CVPixelBufferGetWidth": 4, "CVPixelBufferGetHeight": 4, "CVPixelBufferGetBytesPerRow": 16}
        return lambda *_args: sizes.get(name, 0)


def test_a_new_stream_looks_up_every_quartz_name_crop_uses(monkeypatch):
    """PyObjC's first lookup of a name isn't thread safe, so no crop may be the one to make it."""
    quartz = _Recorder("Quartz")
    monkeypatch.setitem(sys.modules, "Quartz", quartz)
    monkeypatch.setitem(sys.modules, "CoreMedia", _Recorder("CoreMedia"))
    captureKit = types.ModuleType("ScreenCaptureKit")
    captureKit.SCStreamOutputTypeScreen = 0
    stream = types.SimpleNamespace(
        addStreamOutput_type_sampleHandlerQueue_error_=lambda *_: (True, None),
        startCaptureWithCompletionHandler_=None)
    anything = types.SimpleNamespace(setWidth_=lambda _: None, setHeight_=lambda _: None,
                                     setPixelFormat_=lambda _: None, setMinimumFrameInterval_=lambda _: None,
                                     setQueueDepth_=lambda _: None, setShowsCursor_=lambda _: None)
    captureKit.SCStreamConfiguration = types.SimpleNamespace(
        alloc=lambda: types.SimpleNamespace(init=lambda: anything))
    captureKit.SCContentFilter = types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
        initWithDisplay_excludingApplications_exceptingWindows_=lambda *_: None))
    captureKit.SCStream = types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
        initWithFilter_configuration_delegate_=lambda *_: stream))
    monkeypatch.setitem(sys.modules, "ScreenCaptureKit", captureKit)

    def output():
        made = types.SimpleNamespace()
        made.alloc = lambda: types.SimpleNamespace(init=types.SimpleNamespace)
        return made

    monkeypatch.setattr(screen_stream, "_output_class", output)
    monkeypatch.setattr(screen_stream, "_pixelScale", lambda *_: 1)

    def wait(_start):
        return (None,)

    monkeypatch.setattr(screen_stream, "_wait", wait)
    monkeypatch.setattr(screen_stream.threading, "Event", lambda: types.SimpleNamespace(wait=lambda _timeout: True))

    made = screen_stream._Stream(None, (0, 0, 4, 4))
    lookedUp = set(quartz.read)
    quartz.read.clear()
    made.latest = object()

    assert np.array_equal(made.crop(0, 0, 2, 2), np.zeros((2, 2, 4), dtype=np.uint8))
    assert quartz.read and quartz.read <= lookedUp


def test_stream_sets_max_fps_interval_and_reports_latest_token(monkeypatch):
    """ScreenCaptureKit gets the requested max_fps interval and latest_token exposes frame identity."""
    intervals = []
    core_media = _Recorder("CoreMedia")
    core_media.CMTimeMake = lambda value, scale: intervals.append((value, scale)) or (value, scale)
    monkeypatch.setitem(sys.modules, "Quartz", _Recorder("Quartz"))
    monkeypatch.setitem(sys.modules, "CoreMedia", core_media)
    captureKit = types.ModuleType("ScreenCaptureKit")
    captureKit.SCStreamOutputTypeScreen = 0
    stream = types.SimpleNamespace(
        addStreamOutput_type_sampleHandlerQueue_error_=lambda *_: (True, None),
        startCaptureWithCompletionHandler_=None)
    anything = types.SimpleNamespace(setWidth_=lambda _: None, setHeight_=lambda _: None,
                                     setPixelFormat_=lambda _: None, setMinimumFrameInterval_=lambda _: None,
                                     setQueueDepth_=lambda _: None, setShowsCursor_=lambda _: None)
    captureKit.SCStreamConfiguration = types.SimpleNamespace(
        alloc=lambda: types.SimpleNamespace(init=lambda: anything))
    captureKit.SCContentFilter = types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
        initWithDisplay_excludingApplications_exceptingWindows_=lambda *_: None))
    captureKit.SCStream = types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
        initWithFilter_configuration_delegate_=lambda *_: stream))
    monkeypatch.setitem(sys.modules, "ScreenCaptureKit", captureKit)
    monkeypatch.setattr(screen_stream, "_output_class",
                        lambda: types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(init=types.SimpleNamespace)))
    monkeypatch.setattr(screen_stream, "_pixelScale", lambda *_: 1)
    monkeypatch.setattr(screen_stream, "_wait", lambda _start: (None,))
    monkeypatch.setattr(screen_stream.threading, "Event", lambda: types.SimpleNamespace(wait=lambda _timeout: True))

    made = screen_stream._Stream(None, (0, 0, 4, 4), max_fps=15)
    assert intervals == [(1, 15)]

    token = object()
    made.latest = token
    monkeypatch.setattr(screen_stream, "sys", types.SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(screen_stream, "_enabled", True)
    monkeypatch.setattr(screen_stream, "_streamFor", lambda *_a: made)
    assert screen_stream.latest_token(0, 0, 4, 4) is token


def test_stream_for_replaces_stream_when_max_fps_changes(monkeypatch):
    """Changing _max_fps replaces an existing display stream and stops the old one."""
    stopped = []
    created = []

    class FakeStream:
        def __init__(self, _display, _bounds, max_fps=60):
            self.max_fps = max_fps
            self.failed = False
            self.stream = types.SimpleNamespace(
                stopCaptureWithCompletionHandler_=lambda _cb: stopped.append(max_fps)
            )
            created.append(self)

    display = types.SimpleNamespace(displayID=lambda: 7)
    old = FakeStream(display, (0, 0, 10, 10), max_fps=60)
    monkeypatch.setattr(screen_stream, "_enabled", True)
    monkeypatch.setattr(screen_stream, "_displays", [((0, 0, 10, 10), display)])
    monkeypatch.setattr(screen_stream, "_streams", {7: old})
    monkeypatch.setattr(screen_stream, "_max_fps", 15)
    monkeypatch.setattr(screen_stream, "_Stream", FakeStream)

    current = screen_stream._streamFor(0, 0, 5, 5)
    assert current is not old
    assert current.max_fps == 15
    assert stopped == [60]

    # Raising back up replaces again.
    monkeypatch.setattr(screen_stream, "_max_fps", 30)
    newer = screen_stream._streamFor(0, 0, 5, 5)
    assert newer is not current
    assert newer.max_fps == 30
    assert stopped == [60, 15]


def test_failed_stream_cleanup_keeps_its_replacement(monkeypatch):
    """A reader still holding a failed stream must not drop the one that replaced it."""
    display = types.SimpleNamespace(displayID=lambda: 7)
    replacement = types.SimpleNamespace(failed=False, max_fps=15)
    streams = {}

    class Failed:
        max_fps = 15
        stream = types.SimpleNamespace(stopCaptureWithCompletionHandler_=lambda _cb: None)

        @property
        def failed(self):
            streams[7] = replacement  # the other thread stores its new stream at this moment
            return True

    streams[7] = Failed()
    monkeypatch.setattr(screen_stream, "_enabled", True)
    monkeypatch.setattr(screen_stream, "_displays", [((0, 0, 10, 10), display)])
    monkeypatch.setattr(screen_stream, "_streams", streams)
    monkeypatch.setattr(screen_stream, "_max_fps", 15)

    assert screen_stream._streamFor(0, 0, 5, 5) is None
    assert streams[7] is replacement
