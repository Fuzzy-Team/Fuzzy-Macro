"""Fast screen capture: a ScreenCaptureKit stream on macOS 12.3+, desktop_duplication on Windows.

An mss screenshot waits about 14 ms for the window server however small the region is. A stream
keeps each display's newest frame in memory, so grab() is a copy out of it (microseconds).

The macro process calls start() once it is running. Until then, and whenever the stream can't
serve a region (older macOS, ScreenCaptureKit not installed, a region that isn't on one display,
the stream stopping), grab() returns None and the caller takes an mss screenshot instead.

The stream leaves out notification banners, so captures show the game behind them. Images that are
sent off the Mac use grab_without_notifications(), which doesn't need ScreenCaptureKit.
"""
import atexit
import os
import subprocess
import sys
import threading
import time

from modules.logging import terminal
from modules.screen import capture_timing

_lock = threading.Lock()
_enabled = False
_atexit_registered = False
_max_fps = 60
_hidden_pids = set()
_hidden_pids_at = 0.0
_HIDDEN_PIDS_TTL = 5.0
_quartz_api = None
_displays = None  # [(bounds, SCDisplay)] from one ScreenCaptureKit content query
_hiddenApps = []  # SCRunningApplications the streams leave out
# Apps whose windows the streams leave out: macOS notification banners.
HIDDEN_BUNDLE_IDS = {"com.apple.notificationcenterui"}
_streams = {}  # display id -> _Stream, or None once it failed for this process
_problem = None  # why captures use mss although this Mac has ScreenCaptureKit


def supported():
    """True on macOS 12.3+. Python 3.8 can report any newer macOS as 10.16, so look for the framework."""
    return (sys.platform == "darwin" and sys.version_info >= (3, 8)
            and os.path.isdir("/System/Library/Frameworks/ScreenCaptureKit.framework"))


def package_missing():
    """True when the only thing keeping captures slow is the Python package for ScreenCaptureKit."""
    import importlib.util
    return supported() and importlib.util.find_spec("ScreenCaptureKit") is None


def install_package():
    """Install the package into this Python. Returns None, or the error text."""
    try:
        import objc
        # The version of the installed pyobjc, so pip doesn't replace the packages the app has loaded.
        command = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                   f"pyobjc-framework-ScreenCaptureKit=={objc.__version__}"]
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)
    except (ImportError, OSError, subprocess.SubprocessError) as error:
        return str(error)
    if result.returncode:
        return (result.stderr or result.stdout).strip()[-600:] or f"pip exited with code {result.returncode}"
    return None


def problem():
    """Why this process fell back to slow captures on a Mac that has fast ones, or None."""
    return _problem if supported() else None


def start(max_fps=60):
    """Let grab() serve fast captures. Returns False where only mss is available."""
    global _enabled, _displays, _problem, _atexit_registered, _max_fps
    if sys.platform == "win32":
        from modules.screen import desktop_duplication
        return desktop_duplication.start()
    if sys.platform != "darwin":
        return False
    with _lock:
        _max_fps = max(1, int(max_fps))
        if _displays is None:
            try:
                _displays = _queryDisplays()
            except Exception as error:
                terminal.warn(f"ScreenCaptureKit is unavailable, using mss: {error}", "screen")
                _problem = str(error)
                _displays = []
        if _displays and not _atexit_registered:
            atexit.register(stop)
            _atexit_registered = True
        _enabled = bool(_displays)
        return _enabled


def stop():
    """Stop every stream. Runs at exit: a stream still delivering frames while Python shuts down
    calls back into a dead interpreter and crashes the process."""
    global _enabled
    with _lock:
        _enabled = False
        streams = [stream for stream in _streams.values() if stream is not None]
        _streams.clear()
    for stream in streams:
        try:
            stream.stream.stopCaptureWithCompletionHandler_(None)
        except Exception as error:
            terminal.warn(f"Could not stop a stream: {error}", "screen")
    if streams:
        # Let ScreenCaptureKit finish tearing down on its own queues before Python does.
        time.sleep(0.3)


def grab(x, y, w, h):
    """BGRA array of a global-coordinate region, the same shape and pixels an mss grab gives, or None."""
    if sys.platform == "win32":
        from modules.screen import desktop_duplication
        return desktop_duplication.grab(int(x), int(y), int(w), int(h))
    if not _enabled:
        return None
    x, y, w, h = int(x), int(y), int(w), int(h)
    stream = _streamFor(x, y, w, h)
    return stream.crop(x, y, w, h) if stream else None


grab = capture_timing.timed("screen stream", grab)


def latest_token(x, y, w, h):
    """Opaque token for the newest ScreenCaptureKit frame covering (x, y, w, h), or None."""
    if not _enabled or sys.platform != "darwin":
        return None
    stream = _streamFor(int(x), int(y), int(w), int(h))
    return stream.latest if stream is not None else None


def _hidden_banner_pids():
    """PIDs of notification banner apps, cached briefly to avoid per-frame AppKit queries."""
    global _hidden_pids, _hidden_pids_at
    now = time.monotonic()
    if _hidden_pids and now - _hidden_pids_at < _HIDDEN_PIDS_TTL:
        return _hidden_pids
    from AppKit import NSRunningApplication
    pids = {app.processIdentifier() for bundleId in HIDDEN_BUNDLE_IDS
            for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundleId)}
    _hidden_pids = pids
    _hidden_pids_at = now
    return pids


def grab_without_notifications(x, y, w, h):
    """BGRA array of a global-coordinate region with notification banners left out, or None.

    Composites every other on-screen window with Quartz, so it works in any process and on installs
    without ScreenCaptureKit. None off macOS or on failure, and the caller takes an mss screenshot.
    """
    if sys.platform != "darwin":
        return None
    try:
        import objc
        import Quartz
        with objc.autorelease_pool():
            hidden = _hidden_banner_pids()
            windows = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
            ids = [window[Quartz.kCGWindowNumber] for window in windows
                   if window[Quartz.kCGWindowOwnerPID] not in hidden]
        return _compositeWindows(ids, int(x), int(y), int(w), int(h))
    except Exception as error:
        terminal.warn(f"Could not leave notifications out of a capture: {error}", "screen")
        capture_timing.failed("no-banner", error)
        return None


grab_without_notifications = capture_timing.timed("no-banner", grab_without_notifications)


def _get_quartz_api():
    """Cached ctypes bindings for CoreFoundation/CoreGraphics window compositing."""
    global _quartz_api
    if _quartz_api is not None:
        return _quartz_api
    import ctypes

    class CGRect(ctypes.Structure):
        _fields_ = [(name, ctypes.c_double) for name in ("x", "y", "width", "height")]

    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    ref, size = ctypes.c_void_p, ctypes.c_size_t

    def function(library, name, result, *arguments):
        found = getattr(library, name)
        found.restype, found.argtypes = result, arguments
        return found

    _quartz_api = (
        ctypes,
        CGRect,
        ref,
        function(cf, "CFRelease", None, ref),
        function(cf, "CFArrayCreate", ref, ref, ctypes.POINTER(ref), ctypes.c_long, ref),
        function(cg, "CGWindowListCreateImageFromArray", ref, CGRect, ref, ctypes.c_uint32),
        function(cg, "CGImageGetDataProvider", ref, ref),
        function(cg, "CGDataProviderCopyData", ref, ref),
        function(cf, "CFDataGetBytePtr", ref, ref),
        function(cf, "CFDataGetLength", ctypes.c_long, ref),
        function(cg, "CGImageGetWidth", size, ref),
        function(cg, "CGImageGetHeight", size, ref),
        function(cg, "CGImageGetBytesPerRow", size, ref),
    )
    return _quartz_api


def _compositeWindows(ids, x, y, w, h):
    """Writable BGRA (height, width, 4) uint8 array of the listed windows. pyobjc can't pass the
    CFArray of raw window ids that CGWindowListCreateImageFromArray takes, so this uses ctypes."""
    import numpy as np
    (ctypes, CGRect, ref, release, createArray, createImage,
     getDataProvider, copyData, getBytePtr, getLength,
     getWidth, getHeight, getBytesPerRow) = _get_quartz_api()

    array = createArray(None, (ref * len(ids))(*ids), len(ids), None)
    try:
        image = createImage(CGRect(x, y, w, h), array, 0)  # kCGWindowImageDefault, as mss captures
    finally:
        release(array)
    if not image:
        raise RuntimeError("Quartz returned no image")
    try:
        data = copyData(getDataProvider(image))
        if not data:
            raise RuntimeError("Quartz returned no pixels")
        try:
            width = int(getWidth(image))
            height = int(getHeight(image))
            rowBytes = int(getBytesPerRow(image))
            ptr = getBytePtr(data)
            length = int(getLength(data))
            needed = rowBytes * height
            if not ptr or width <= 0 or height <= 0 or rowBytes < width * 4 or rowBytes % 4 or length < needed:
                raise RuntimeError("Quartz returned invalid pixel buffer")
            if rowBytes == width * 4:
                out = np.empty((height, width, 4), dtype=np.uint8)
                ctypes.memmove(out.ctypes.data, ptr, needed)
                return out
            raw = (ctypes.c_uint8 * needed).from_address(ptr)
            return np.frombuffer(raw, dtype=np.uint8).reshape(height, rowBytes // 4, 4)[:, :width].copy()
        finally:
            release(data)
    finally:
        release(image)


def _streamFor(x, y, w, h):
    global _problem
    for (left, top, width, height), display in _displays:
        if left <= x and top <= y and x + w <= left + width and y + h <= top + height:
            break
    else:
        return None
    key = display.displayID()
    stream = _streams.get(key, False)
    if stream is False:
        with _lock:
            stream = _streams.get(key, False)
            if stream is False:
                if not _enabled:
                    return None  # stop() ran since grab() checked, and would never stop this stream
                try:
                    stream = _Stream(display, (left, top, width, height), max_fps=_max_fps)
                except Exception as error:
                    terminal.warn(f"Could not stream display {key}, using mss: {error}", "screen")
                    _problem = str(error)
                    stream = None
                _streams[key] = stream
    if stream is not None and stream.failed:
        _streams[key] = None
        # Mid-run, so unlike stop() at exit a completion handler is safe here.
        stream.stream.stopCaptureWithCompletionHandler_(
            lambda error: terminal.warn(f"Could not stop the failed stream: {error}", "screen") if error else None)
        return None
    old_stream = None
    if stream is not None and getattr(stream, "max_fps", _max_fps) != _max_fps:
        with _lock:
            if not _enabled:
                return None
            current = _streams.get(key, False)
            if current is stream and not stream.failed and getattr(stream, "max_fps", _max_fps) != _max_fps:
                old_stream = stream
                try:
                    stream = _Stream(display, (left, top, width, height), max_fps=_max_fps)
                except Exception as error:
                    terminal.warn(f"Could not restart stream for display {key}, using mss: {error}", "screen")
                    _problem = str(error)
                    stream = None
                _streams[key] = stream
            else:
                stream = current if current is not False else None
    if old_stream is not None:
        old_stream.stream.stopCaptureWithCompletionHandler_(
            lambda error: terminal.warn(f"Could not stop the replaced stream: {error}", "screen") if error else None)
    return stream


def _wait(start):
    """Run an async ScreenCaptureKit call and return its completion handler's arguments."""
    done = threading.Event()
    result = []

    def handler(*args):
        result.extend(args)
        done.set()

    start(handler)
    if not done.wait(5):
        raise TimeoutError("ScreenCaptureKit did not answer")
    return result


def _queryDisplays():
    global _hiddenApps
    import objc
    import Quartz
    import ScreenCaptureKit
    with objc.autorelease_pool():
        content, error = _wait(ScreenCaptureKit.SCShareableContent.getShareableContentWithCompletionHandler_)
        if content is None:
            raise RuntimeError(error)
        _hiddenApps = [app for app in content.applications() if app.bundleIdentifier() in HIDDEN_BUNDLE_IDS]
        displays = []
        for display in content.displays():
            bounds = Quartz.CGDisplayBounds(display.displayID())
            displays.append(((int(bounds.origin.x), int(bounds.origin.y), int(bounds.size.width), int(bounds.size.height)), display))
        return displays


def _pixelScale(left, top):
    """Pixels per point in an mss capture of this display, so stream crops match mss in size."""
    from modules.screen.mss_session import get_mss
    sct = get_mss()
    return sct.grab({"left": left, "top": top, "width": 8, "height": 8}).width // 8


_outputClass = None


def _output_class():
    """The SCStreamOutput/SCStreamDelegate class, defined once (Objective-C classes can't be redefined)."""
    global _outputClass
    if _outputClass is None:
        import objc
        import CoreMedia
        import Foundation
        import ScreenCaptureKit

        class FuzzyScreenStreamOutput(Foundation.NSObject, protocols=[objc.protocolNamed("SCStreamOutput"), objc.protocolNamed("SCStreamDelegate")]):
            def stream_didOutputSampleBuffer_ofType_(self, stream, sample, kind):
                if kind != ScreenCaptureKit.SCStreamOutputTypeScreen:
                    return
                # Idle frames (nothing on screen changed) carry no image, so the last one still holds.
                # Any other status (a blank or suspended display) means it no longer shows the screen.
                attachments = CoreMedia.CMSampleBufferGetSampleAttachmentsArray(sample, False)
                if attachments:
                    status = attachments[0].get(ScreenCaptureKit.SCStreamFrameInfoStatus)
                    if status is not None and int(status) != ScreenCaptureKit.SCFrameStatusComplete:
                        if int(status) != ScreenCaptureKit.SCFrameStatusIdle:
                            self.owner.latest = None
                        return
                buffer = CoreMedia.CMSampleBufferGetImageBuffer(sample)
                if buffer is not None:
                    self.owner.latest = buffer
                    self.owner.firstFrame.set()

            def stream_didStopWithError_(self, stream, error):
                global _problem
                terminal.warn(f"Stream stopped, using mss: {error}", "screen")
                _problem = str(error)
                self.owner.failed = True

        _outputClass = FuzzyScreenStreamOutput
    return _outputClass


# The Quartz names crop() uses
_CROP_QUARTZ = ("CVPixelBufferGetWidth", "CVPixelBufferGetHeight", "CVPixelBufferLockBaseAddress",
                "CVPixelBufferGetBytesPerRow", "CVPixelBufferGetBaseAddress",
                "CVPixelBufferUnlockBaseAddress", "kCVPixelBufferLock_ReadOnly")


class _Stream:
    def __init__(self, display, bounds, max_fps=60):
        import CoreMedia
        import Quartz
        import ScreenCaptureKit
        # PyObjC looks a name up on first use, and two threads making that first use together raise
        # KeyError. Look them up here, while _streamFor holds _lock and no thread can crop yet.
        for name in _CROP_QUARTZ:
            getattr(Quartz, name)
        left, top, width, height = bounds
        self.left, self.top = left, top
        self.max_fps = max(1, int(max_fps))
        self.scale = _pixelScale(left, top)
        self.width, self.height = width * self.scale, height * self.scale
        self.latest = None
        self.failed = False
        self.firstFrame = threading.Event()

        config = ScreenCaptureKit.SCStreamConfiguration.alloc().init()
        config.setWidth_(self.width)
        config.setHeight_(self.height)
        config.setPixelFormat_(Quartz.kCVPixelFormatType_32BGRA)
        config.setMinimumFrameInterval_(CoreMedia.CMTimeMake(1, self.max_fps))
        config.setQueueDepth_(4)
        config.setShowsCursor_(False)
        contentFilter = ScreenCaptureKit.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(
            display, _hiddenApps, [])
        self.output = _output_class().alloc().init()
        self.output.owner = self
        self.stream = ScreenCaptureKit.SCStream.alloc().initWithFilter_configuration_delegate_(contentFilter, config, self.output)
        added, error = self.stream.addStreamOutput_type_sampleHandlerQueue_error_(
            self.output, ScreenCaptureKit.SCStreamOutputTypeScreen, None, None)
        if not added:
            raise RuntimeError(error)
        try:
            error, = _wait(self.stream.startCaptureWithCompletionHandler_)
            if error is not None:
                raise RuntimeError(error)
            if not self.firstFrame.wait(2):
                raise TimeoutError("no frame arrived")
        except BaseException:
            # A stream that may have started must not keep delivering frames once nothing holds it.
            self.stream.stopCaptureWithCompletionHandler_(None)
            raise

    def crop(self, x, y, w, h):
        import numpy as np
        import Quartz
        buffer = self.latest
        if buffer is None:
            return None
        if Quartz.CVPixelBufferGetWidth(buffer) != self.width or Quartz.CVPixelBufferGetHeight(buffer) != self.height:
            # The display mode changed under the stream.
            self.failed = True
            return None
        s = self.scale
        Quartz.CVPixelBufferLockBaseAddress(buffer, Quartz.kCVPixelBufferLock_ReadOnly)
        try:
            rowBytes = Quartz.CVPixelBufferGetBytesPerRow(buffer)
            pixels = Quartz.CVPixelBufferGetBaseAddress(buffer).as_buffer(rowBytes * self.height)
            frame = np.frombuffer(pixels, dtype=np.uint8).reshape(self.height, rowBytes // 4, 4)
            top, left = (y - self.top) * s, (x - self.left) * s
            return frame[top:top + h * s, left:left + w * s].copy()
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(buffer, Quartz.kCVPixelBufferLock_ReadOnly)
