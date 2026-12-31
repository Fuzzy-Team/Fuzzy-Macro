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


def _fake_app(bundle, pid):
    return types.SimpleNamespace(bundleIdentifier=lambda: bundle, processID=lambda: pid)


def _fake_window(app):
    return types.SimpleNamespace(owningApplication=lambda: app)


def test_is_macos_12_uses_darwin_kernel_major(monkeypatch):
    monkeypatch.setattr(screen_stream.sys, "platform", "darwin")
    monkeypatch.setattr(screen_stream.os, "uname", lambda: types.SimpleNamespace(release="21.6.0"), raising=False)
    assert screen_stream._is_macos_12() is True

    monkeypatch.setattr(screen_stream.os, "uname", lambda: types.SimpleNamespace(release="20.6.0"), raising=False)
    assert screen_stream._is_macos_12() is False

    monkeypatch.setattr(screen_stream.os, "uname", lambda: types.SimpleNamespace(release="22.1.0"), raising=False)
    assert screen_stream._is_macos_12() is False

    monkeypatch.setattr(screen_stream.sys, "platform", "win32")
    assert screen_stream._is_macos_12() is False


def test_pick_monterey_fallback_prefers_windowed_safe_apps_and_never_excludes_roblox(monkeypatch):
    monkeypatch.setattr(screen_stream.os, "getpid", lambda: 1001)
    monkeypatch.setattr(screen_stream.os, "getppid", lambda: 1000)

    roblox = _fake_app("com.roblox.RobloxPlayer", 2000)
    roblox_same_pid = _fake_app("com.roblox.RobloxPlayer", 1001)
    headless_worker = _fake_app("org.python.python", 1001)
    control_center = _fake_app("com.apple.controlcenter", 300)
    sys_ui = _fake_app("com.apple.systemuiserver", 350)
    dock = _fake_app("com.apple.dock", 400)
    other_app = _fake_app("com.example.browser", 500)

    # Headless worker has no window, so windowed Control Center wins over it.
    picked = screen_stream._pickMontereyFallbackApp(
        [roblox, headless_worker, dock, control_center, other_app],
        windows=[_fake_window(roblox), _fake_window(control_center), _fake_window(dock)],
    )
    assert picked is control_center

    # When our own parent GUI process owns a window, it is preferred first.
    gui_parent = _fake_app("org.python.python", 1000)
    picked_parent = screen_stream._pickMontereyFallbackApp(
        [roblox, gui_parent, control_center],
        windows=[_fake_window(gui_parent), _fake_window(control_center)],
    )
    assert picked_parent is gui_parent

    # Excluding control_center falls through to lowercase com.apple.systemuiserver, then dock.
    picked_sys_ui = screen_stream._pickMontereyFallbackApp(
        [roblox, control_center, sys_ui, dock, other_app],
        windows=[_fake_window(roblox), _fake_window(control_center), _fake_window(sys_ui), _fake_window(dock)],
        alreadyExcluded=[control_center],
    )
    assert picked_sys_ui is sys_ui

    # Roblox is rejected even if its PID somehow matched ownPids.
    assert screen_stream._pickMontereyFallbackApp([roblox_same_pid, other_app], windows=[_fake_window(roblox_same_pid)]) is None


def test_query_displays_populates_non_empty_exclusion_on_macos_12_only(monkeypatch):
    import contextlib

    monkeypatch.setattr(screen_stream.os, "getpid", lambda: 1001)
    monkeypatch.setattr(screen_stream.os, "getppid", lambda: 1000)
    monkeypatch.setattr(screen_stream, "_hiddenApps", [])
    monkeypatch.setattr(screen_stream, "_montereyFallbackApp", None)

    control_center = _fake_app("com.apple.controlcenter", 300)
    dock = _fake_app("com.apple.dock", 400)
    notif = _fake_app("com.apple.notificationcenterui", 200)
    display = types.SimpleNamespace(displayID=lambda: 1)
    bounds = types.SimpleNamespace(
        origin=types.SimpleNamespace(x=0, y=0),
        size=types.SimpleNamespace(width=1920, height=1080),
    )

    objc_mod = types.ModuleType("objc")
    objc_mod.autorelease_pool = contextlib.nullcontext
    quartz_mod = types.ModuleType("Quartz")
    quartz_mod.CGDisplayBounds = lambda _did: bounds
    sck_mod = types.ModuleType("ScreenCaptureKit")
    sck_mod.SCShareableContent = types.SimpleNamespace(getShareableContentWithCompletionHandler_=object())
    monkeypatch.setitem(sys.modules, "objc", objc_mod)
    monkeypatch.setitem(sys.modules, "Quartz", quartz_mod)
    monkeypatch.setitem(sys.modules, "ScreenCaptureKit", sck_mod)

    # macOS 12 with no Notification Center app -> _hiddenApps gets control_center, fallback gets dock.
    content_no_notif = types.SimpleNamespace(
        applications=lambda: [control_center, dock],
        windows=lambda: [_fake_window(control_center), _fake_window(dock)],
        displays=lambda: [display],
    )
    monkeypatch.setattr(screen_stream, "_wait", lambda _fn: (content_no_notif, None))
    monkeypatch.setattr(screen_stream, "_is_macos_12", lambda: True)
    displays = screen_stream._queryDisplays()
    assert len(displays) == 1
    assert screen_stream._hiddenApps == [control_center]
    assert screen_stream._montereyFallbackApp is dock

    # macOS 12 with Notification Center present -> keeps [notif] first and stages control_center for retry.
    content_with_notif = types.SimpleNamespace(
        applications=lambda: [notif, control_center],
        windows=lambda: [_fake_window(control_center)],
        displays=lambda: [display],
    )
    monkeypatch.setattr(screen_stream, "_wait", lambda _fn: (content_with_notif, None))
    screen_stream._queryDisplays()
    assert screen_stream._hiddenApps == [notif]
    assert screen_stream._montereyFallbackApp is control_center

    # macOS 13+ -> unchanged behavior (empty _hiddenApps when Notification Center absent, no fallback).
    monkeypatch.setattr(screen_stream, "_wait", lambda _fn: (content_no_notif, None))
    monkeypatch.setattr(screen_stream, "_is_macos_12", lambda: False)
    screen_stream._queryDisplays()
    assert screen_stream._hiddenApps == []
    assert screen_stream._montereyFallbackApp is None


def test_stream_retries_once_with_monterey_fallback_when_no_frame_arrives(monkeypatch):
    notif = _fake_app("com.apple.notificationcenterui", 200)
    control_center = _fake_app("com.apple.controlcenter", 300)

    def _run_attempt(is_macos_12, wait_results, start_error=None, fail_on_first_wait=False):
        seen_exclusions = []
        stopped = []
        outputs = []

        monkeypatch.setitem(sys.modules, "Quartz", _Recorder("Quartz"))
        monkeypatch.setitem(sys.modules, "CoreMedia", _Recorder("CoreMedia"))
        captureKit = types.ModuleType("ScreenCaptureKit")
        captureKit.SCStreamOutputTypeScreen = 0

        anything = types.SimpleNamespace(setWidth_=lambda _: None, setHeight_=lambda _: None,
                                         setPixelFormat_=lambda _: None, setMinimumFrameInterval_=lambda _: None,
                                         setQueueDepth_=lambda _: None, setShowsCursor_=lambda _: None)
        captureKit.SCStreamConfiguration = types.SimpleNamespace(
            alloc=lambda: types.SimpleNamespace(init=lambda: anything))

        def make_filter(_display, excluded, _excepting):
            seen_exclusions.append(list(excluded))
            return ("filter", list(excluded))

        captureKit.SCContentFilter = types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
            initWithDisplay_excludingApplications_exceptingWindows_=make_filter))

        def make_stream(_filter, _config, _output):
            return types.SimpleNamespace(
                addStreamOutput_type_sampleHandlerQueue_error_=lambda *_: (True, None),
                startCaptureWithCompletionHandler_=object(),
                stopCaptureWithCompletionHandler_=lambda cb: stopped.append(cb),
            )

        captureKit.SCStream = types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
            initWithFilter_configuration_delegate_=make_stream))
        monkeypatch.setitem(sys.modules, "ScreenCaptureKit", captureKit)

        def make_output():
            obj = types.SimpleNamespace()
            outputs.append(obj)
            return obj

        monkeypatch.setattr(screen_stream, "_output_class", lambda: types.SimpleNamespace(
            alloc=lambda: types.SimpleNamespace(init=make_output)))
        monkeypatch.setattr(screen_stream, "_pixelScale", lambda *_: 1)
        monkeypatch.setattr(screen_stream, "_hiddenApps", [notif])
        monkeypatch.setattr(screen_stream, "_montereyFallbackApp", control_center)
        monkeypatch.setattr(screen_stream, "_is_macos_12", lambda: is_macos_12)
        monkeypatch.setattr(screen_stream.time, "sleep", lambda _s: None)

        if start_error is not None:
            def fake_wait(_fn):
                raise start_error
            monkeypatch.setattr(screen_stream, "_wait", fake_wait)
        else:
            monkeypatch.setattr(screen_stream, "_wait", lambda _fn: (None,))

        results = iter(wait_results)

        def fake_event_wait(_timeout):
            res = next(results)
            if not res and fail_on_first_wait and len(outputs) == 1:
                outputs[0].owner.failed = True
            return res

        monkeypatch.setattr(screen_stream.threading, "Event",
                            lambda: types.SimpleNamespace(wait=fake_event_wait))

        try:
            made = screen_stream._Stream(None, (0, 0, 4, 4))
        except Exception as err:
            return err, seen_exclusions, stopped, outputs
        return made, seen_exclusions, stopped, outputs

    # macOS 12: first attempt times out ("no frame arrived"), detaches output, stops stream, retries with fallback,
    # and promotes the working exclusion into _hiddenApps so later restarts skip the timeout.
    made, seen, stopped, outputs = _run_attempt(True, [False, True])
    assert isinstance(made, screen_stream._Stream)
    assert seen == [[notif], [notif, control_center]]
    assert len(stopped) == 1
    assert outputs[0].retired is True
    assert outputs[1].retired is False
    assert made.output is outputs[1]
    assert screen_stream._hiddenApps == [notif, control_center]

    # macOS 12: double timeout retries at most once, retires both outputs, stops both streams, and re-raises.
    err, seen, stopped, outputs = _run_attempt(True, [False, False])
    assert isinstance(err, TimeoutError) and str(err) == "no frame arrived"
    assert seen == [[notif], [notif, control_center]]
    assert len(stopped) == 2
    assert all(o.retired is True for o in outputs)

    # macOS 12: an explicit stream stop error during attempt 1 (owner.failed=True) does NOT retry.
    err, seen, stopped, _outputs = _run_attempt(True, [False], fail_on_first_wait=True)
    assert isinstance(err, TimeoutError) and str(err) == "no frame arrived"
    assert seen == [[notif]]
    assert len(stopped) == 1

    # macOS 12: a hung startCapture ("ScreenCaptureKit did not answer") does NOT retry.
    err, seen, stopped, _outputs = _run_attempt(True, [True], start_error=TimeoutError("ScreenCaptureKit did not answer"))
    assert isinstance(err, TimeoutError) and str(err) == "ScreenCaptureKit did not answer"
    assert seen == [[notif]]
    assert len(stopped) == 1

    # macOS 13+: "no frame arrived" does NOT retry.
    err, seen, stopped, _outputs = _run_attempt(False, [False])
    assert isinstance(err, TimeoutError) and str(err) == "no frame arrived"
    assert seen == [[notif]]
    assert len(stopped) == 1


def test_retired_output_ignores_late_callbacks(monkeypatch):
    import pytest

    sck = pytest.importorskip("ScreenCaptureKit")
    pytest.importorskip("CoreMedia")
    monkeypatch.setattr(screen_stream, "_problem", None)

    active = screen_stream._output_class().alloc().init()
    retired = screen_stream._output_class().alloc().init()
    event = screen_stream.threading.Event()
    owner = types.SimpleNamespace(_stateLock=screen_stream.threading.Lock(), output=active, firstFrame=event)

    sentinel = object()
    active.owner = owner
    active.latest = sentinel
    active.failed = False
    active.firstFrame = event
    active.retired = False

    retired.owner = owner
    retired.latest = None
    retired.failed = False
    retired.firstFrame = event
    retired.retired = True

    # Retired output from attempt 1 cannot mark attempt 2 failed, clear latest, set firstFrame, or overwrite _problem.
    retired.stream_didStopWithError_(None, "late teardown error")
    retired.stream_didOutputSampleBuffer_ofType_(None, None, sck.SCStreamOutputTypeScreen)
    assert retired.failed is False
    assert active.failed is False
    assert active.latest is sentinel
    assert not event.is_set()
    assert screen_stream._problem is None

    # Even if retired flag were False, a superseded output (owner.output is active) cannot mutate active or _problem.
    retired.retired = False
    retired.stream_didStopWithError_(None, "superseded error")
    retired.stream_didOutputSampleBuffer_ofType_(None, None, sck.SCStreamOutputTypeScreen)
    assert retired.failed is False
    assert active.failed is False
    assert active.latest is sentinel
    assert not event.is_set()
    assert screen_stream._problem is None

    # The active output itself DOES record failure on itself and updates _problem.
    active.stream_didStopWithError_(None, "active stream error")
    assert active.failed is True
    assert screen_stream._problem == "active stream error"

