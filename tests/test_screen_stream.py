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


def test_composite_windows_copies_directly_for_tight_and_padded_rows(monkeypatch):
    """_compositeWindows returns writable BGRA arrays for both tight and padded row strides."""
    import ctypes

    source = np.arange(2 * 3 * 4, dtype=np.uint8).reshape(2, 3, 4)
    padded_buf = np.zeros((2, 4 * 4), dtype=np.uint8)
    padded_buf[:, :12] = source.reshape(2, 12)

    for buf, row_bytes in ((np.ascontiguousarray(source), 12), (padded_buf, 16)):
        raw_bytes = buf.tobytes()
        backing = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
        ptr = ctypes.addressof(backing)
        fake_api = (
            ctypes,
            lambda x, y, w, h: (x, y, w, h),
            ctypes.c_void_p,
            lambda _obj: None,
            lambda _a, _b, _c, _d: 1,
            lambda _r, _ids, _f: 2,
            lambda _img: 3,
            lambda _prov: 4,
            lambda _data: ptr,
            lambda _data: len(raw_bytes),
            lambda _img: 3,
            lambda _img: 2,
            lambda _img: row_bytes,
        )
        monkeypatch.setattr(screen_stream, "_get_quartz_api", lambda api=fake_api: api)
        result = screen_stream._compositeWindows([10], 0, 0, 3, 2)
        assert result.shape == (2, 3, 4)
        assert result.dtype == np.uint8
        assert result.flags["WRITEABLE"]
        assert np.array_equal(result, source)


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
