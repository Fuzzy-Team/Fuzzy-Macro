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
            return lambda _buffer: types.SimpleNamespace(as_buffer=lambda size: bytes(size))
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
        made.alloc = lambda: types.SimpleNamespace(init=lambda: types.SimpleNamespace())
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
