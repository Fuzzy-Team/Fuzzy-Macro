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
import contextlib
import hashlib
import os
import subprocess
import sys
import tempfile
import threading
import time

from modules.logging import terminal
from modules.screen import capture_timing

_lock = threading.Lock()
_enabled = False
_max_fps = 60
_displays = None  # [(bounds, SCDisplay)] from one ScreenCaptureKit content query
_hiddenApps = []  # SCRunningApplications the streams leave out
_montereyFallbackApp = None  # extra macOS 12 fallback exclusion if a stream yields no frames
# Apps whose windows the streams leave out: macOS notification banners.
HIDDEN_BUNDLE_IDS = {"com.apple.notificationcenterui"}
# Safe macOS system UI overlays that never belong to the game; used on macOS 12 so
# SCContentFilter's excludingApplications list is non-empty (macOS 12 drops all frames
# when both exclusion lists are empty). Lowercased for case-insensitive matching.
_MONTEREY_FALLBACK_BUNDLE_IDS = (
    "com.apple.controlcenter",
    "com.apple.spotlight",
    "com.apple.systemuiserver",
    "com.apple.dock",
)
_streams = {}  # display id -> _Stream, or None once it failed for this process
_problem = None  # why captures use mss although this Mac has ScreenCaptureKit
# Everything capture takes from these packages, so a half-written one fails
_IMPORT_CHECK = ("import objc, CoreMedia, Foundation, Quartz, ScreenCaptureKit; "
                 "ScreenCaptureKit.SCShareableContent, ScreenCaptureKit.SCContentFilter, ScreenCaptureKit.SCStream, "
                 "ScreenCaptureKit.SCStreamConfiguration, ScreenCaptureKit.SCStreamOutputTypeScreen, "
                 "CoreMedia.CMSampleBufferGetImageBuffer, CoreMedia.CMSampleBufferGetSampleAttachmentsArray, CoreMedia.CMTimeMake")


def _is_macos_12():
    """True on macOS 12 (Darwin 21.x). Uses kernel version because Python 3.8 can report 12+ as 10.16."""
    if sys.platform != "darwin":
        return False
    try:
        return int(os.uname().release.split(".", 1)[0]) == 21
    except (AttributeError, ValueError):
        return False


def _pickMontereyFallbackApp(applications, windows=(), alreadyExcluded=()):
    """Pick one safe non-game SCRunningApplication to exclude on macOS 12."""
    excludedIds = {id(app) for app in alreadyExcluded}
    excludedPids = set()
    for app in alreadyExcluded:
        pid = getattr(app, "processID", lambda: None)()
        if pid is not None:
            excludedPids.add(pid)

    windowedPids = set()
    for window in windows or ():
        owner = getattr(window, "owningApplication", lambda: None)()
        if owner is not None:
            pid = getattr(owner, "processID", lambda: None)()
            if pid is not None:
                windowedPids.add(pid)

    ownPids = {os.getpid(), os.getppid()}
    candidates = []
    for app in applications or ():
        pid = getattr(app, "processID", lambda: None)()
        if id(app) in excludedIds or (pid is not None and pid in excludedPids):
            continue
        bundle = (getattr(app, "bundleIdentifier", lambda: None)() or "").lower()
        if "roblox" in bundle:
            continue
        if pid in ownPids:
            rank = 0
        elif bundle in _MONTEREY_FALLBACK_BUNDLE_IDS:
            rank = 1 + _MONTEREY_FALLBACK_BUNDLE_IDS.index(bundle)
        else:
            continue
        hasWindow = 0 if (pid is not None and pid in windowedPids) else 1
        candidates.append((hasWindow, rank, app))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][2]


def supported():
    """True on macOS 12.3+. Python 3.8 can report any newer macOS as 10.16, so look for the framework."""
    return (sys.platform == "darwin" and sys.version_info >= (3, 8)
            and os.path.isdir("/System/Library/Frameworks/ScreenCaptureKit.framework"))


def package_missing():
    """True when this Mac has fast captures but the Python packages for them don't import. An install that was
    cut off can leave folders that look installed, so import what capture uses, in a fresh Python."""
    return supported() and _packageImports() is False


def _packageImports():
    """True or False, or None when the check itself could not run."""
    try:
        return subprocess.run([sys.executable, "-c", _IMPORT_CHECK], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None


@contextlib.contextmanager
def install_lock():
    """Yields False while another copy of the macro is installing into this Python."""
    import fcntl
    # In the temp folder, as the system Python's own folder can't be written to
    name = "fuzzy-fast-capture-" + hashlib.sha1(os.fsencode(sys.prefix)).hexdigest()[:16] + ".lock"
    with open(os.path.join(tempfile.gettempdir(), name), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def _pipInstall(arguments):
    """Returns None, or the error text. Closing the app stops pip, as nothing would time it out after that."""
    command = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input"] + arguments
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True) as process:
        def stop():
            process.kill()  # does nothing once pip has exited
            try:
                process.wait(timeout=5)  # so a quick relaunch doesn't run beside it
            except subprocess.TimeoutExpired:
                pass

        atexit.register(stop)
        try:
            stdout, stderr = process.communicate(timeout=600)
        finally:
            stop()
            atexit.unregister(stop)
    if process.returncode:
        return (stderr or stdout).strip()[-600:] or f"pip exited with code {process.returncode}"
    return None


def install_package():
    """Install the package into this Python. Returns None, or the error text."""
    try:
        import objc
        # The version of the installed pyobjc, so pip doesn't replace the packages the app has loaded.
        package = f"pyobjc-framework-ScreenCaptureKit=={objc.__version__}"
        error = _pipInstall([package])
        if error:
            return error
        imports = _packageImports()
        if imports is False:
            # pip takes a damaged install for a complete one, so write these two over it. Uninstalling
            # first, as --force-reinstall does, fails when the install has no record of its files.
            error = _pipInstall(["--ignore-installed", "--no-deps", package, f"pyobjc-framework-CoreMedia=={objc.__version__}"])
            if error:
                return error
            imports = _packageImports()
        if imports is None:
            return "It installed, but checking that it imports failed"
        if not imports:
            return "It installed but still does not import"
    except (ImportError, OSError, subprocess.SubprocessError) as error:
        return str(error)
    return error


def problem():
    """Why this process fell back to slow captures on a Mac that has fast ones, or None."""
    return _problem if supported() else None


def start(max_fps=60):
    """Let grab() serve fast captures. Returns False where only mss is available."""
    global _enabled, _displays, _problem, _max_fps
    if sys.platform == "win32":
        from modules.screen import desktop_duplication
        return desktop_duplication.start()
    if sys.platform != "darwin":
        return False
    with _lock:
        _max_fps = max_fps
        if _displays is None:
            try:
                _displays = _queryDisplays()
            except Exception as error:
                terminal.warn(f"ScreenCaptureKit is unavailable, using mss: {error}", "screen")
                _problem = str(error)
                _displays = []
        if _displays and not _enabled:
            atexit.register(stop)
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


def grab_without_notifications(x, y, w, h):
    """BGRA array of a global-coordinate region with notification banners left out, or None.

    Composites every other on-screen window with Quartz, so it works in any process and on installs
    without ScreenCaptureKit. None off macOS or on failure, and the caller takes an mss screenshot.
    """
    if sys.platform != "darwin":
        return None
    try:
        import numpy as np
        import objc
        import Quartz
        from AppKit import NSRunningApplication
        with objc.autorelease_pool():
            hidden = {app.processIdentifier() for bundleId in HIDDEN_BUNDLE_IDS
                      for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundleId)}
            windows = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
            ids = [window[Quartz.kCGWindowNumber] for window in windows
                   if window[Quartz.kCGWindowOwnerPID] not in hidden]
        pixels, width, height, rowBytes = _compositeWindows(ids, int(x), int(y), int(w), int(h))
        return np.frombuffer(pixels, dtype=np.uint8).reshape(height, rowBytes // 4, 4)[:, :width].copy()
    except Exception as error:
        terminal.warn(f"Could not leave notifications out of a capture: {error}", "screen")
        capture_timing.failed("no-banner", error)
        return None


grab_without_notifications = capture_timing.timed("no-banner", grab_without_notifications)


def _compositeWindows(ids, x, y, w, h):
    """(bytes, width, height, bytes per row) of the listed windows. pyobjc can't pass the
    CFArray of raw window ids that CGWindowListCreateImageFromArray takes, so this uses ctypes."""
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

    release = function(cf, "CFRelease", None, ref)
    createArray = function(cf, "CFArrayCreate", ref, ref, ctypes.POINTER(ref), ctypes.c_long, ref)
    createImage = function(cg, "CGWindowListCreateImageFromArray", ref, CGRect, ref, ctypes.c_uint32)
    copyData = function(cg, "CGDataProviderCopyData", ref, ref)

    array = createArray(None, (ref * len(ids))(*ids), len(ids), None)
    try:
        image = createImage(CGRect(x, y, w, h), array, 0)  # kCGWindowImageDefault, as mss captures
    finally:
        release(array)
    if not image:
        raise RuntimeError("Quartz returned no image")
    try:
        data = copyData(function(cg, "CGImageGetDataProvider", ref, ref)(image))
        if not data:
            raise RuntimeError("Quartz returned no pixels")
        try:
            pixels = ctypes.string_at(function(cf, "CFDataGetBytePtr", ref, ref)(data),
                                      function(cf, "CFDataGetLength", ctypes.c_long, ref)(data))
        finally:
            release(data)
        width, height, rowBytes = (function(cg, name, size, ref)(image) for name in
                                   ("CGImageGetWidth", "CGImageGetHeight", "CGImageGetBytesPerRow"))
        return pixels[:rowBytes * height], width, height, rowBytes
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
                    stream = _Stream(display, (left, top, width, height))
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
    global _hiddenApps, _montereyFallbackApp
    import objc
    import Quartz
    import ScreenCaptureKit
    with objc.autorelease_pool():
        content, error = _wait(ScreenCaptureKit.SCShareableContent.getShareableContentWithCompletionHandler_)
        if content is None:
            raise RuntimeError(error)
        applications = list(content.applications() or ())
        _hiddenApps = [app for app in applications if app.bundleIdentifier() in HIDDEN_BUNDLE_IDS]
        _montereyFallbackApp = None
        if _is_macos_12():
            windows = list(getattr(content, "windows", lambda: ())() or ())
            if not _hiddenApps:
                fallback = _pickMontereyFallbackApp(applications, windows)
                if fallback is not None:
                    _hiddenApps = [fallback]
            _montereyFallbackApp = _pickMontereyFallbackApp(applications, windows, alreadyExcluded=_hiddenApps)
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
                if getattr(self, "retired", False) or getattr(self.owner, "output", self) is not self:
                    return
                if kind != ScreenCaptureKit.SCStreamOutputTypeScreen:
                    return
                # Idle frames (nothing on screen changed) carry no image, so the last one still holds.
                # Any other status (a blank or suspended display) means it no longer shows the screen.
                attachments = CoreMedia.CMSampleBufferGetSampleAttachmentsArray(sample, False)
                if attachments:
                    status = attachments[0].get(ScreenCaptureKit.SCStreamFrameInfoStatus)
                    if status is not None and int(status) != ScreenCaptureKit.SCFrameStatusComplete:
                        if int(status) != ScreenCaptureKit.SCFrameStatusIdle:
                            if not getattr(self, "retired", False) and getattr(self.owner, "output", self) is self:
                                self.latest = None
                        return
                buffer = CoreMedia.CMSampleBufferGetImageBuffer(sample)
                if buffer is not None:
                    if getattr(self, "retired", False) or getattr(self.owner, "output", self) is not self:
                        return
                    self.latest = buffer
                    event = getattr(self, "firstFrame", None) or self.owner.firstFrame
                    event.set()

            def stream_didStopWithError_(self, stream, error):
                global _problem
                owner = getattr(self, "owner", None)
                lock = getattr(owner, "_stateLock", None)
                if lock is not None:
                    with lock:
                        if getattr(self, "retired", False) or getattr(owner, "output", self) is not self:
                            return
                        self.failed = True
                        _problem = str(error)
                else:
                    if getattr(self, "retired", False) or getattr(owner, "output", self) is not self:
                        return
                    self.failed = True
                    if owner is not None:
                        owner.failed = True
                    _problem = str(error)
                terminal.warn(f"Stream stopped, using mss: {error}", "screen")

        _outputClass = FuzzyScreenStreamOutput
    return _outputClass


# The Quartz names crop() uses
_CROP_QUARTZ = ("CVPixelBufferGetWidth", "CVPixelBufferGetHeight", "CVPixelBufferLockBaseAddress",
                "CVPixelBufferGetBytesPerRow", "CVPixelBufferGetBaseAddress",
                "CVPixelBufferUnlockBaseAddress", "kCVPixelBufferLock_ReadOnly")


class _Stream:
    def __init__(self, display, bounds):
        import CoreMedia
        import Quartz
        import ScreenCaptureKit
        # PyObjC looks a name up on first use, and two threads making that first use together raise
        # KeyError. Look them up here, while _streamFor holds _lock and no thread can crop yet.
        for name in _CROP_QUARTZ:
            getattr(Quartz, name)
        left, top, width, height = bounds
        self.left, self.top = left, top
        self.scale = _pixelScale(left, top)
        self.width, self.height = width * self.scale, height * self.scale
        self._stateLock = threading.Lock()
        self.output = None

        config = ScreenCaptureKit.SCStreamConfiguration.alloc().init()
        config.setWidth_(self.width)
        config.setHeight_(self.height)
        config.setPixelFormat_(Quartz.kCVPixelFormatType_32BGRA)
        config.setMinimumFrameInterval_(CoreMedia.CMTimeMake(1, _max_fps))
        config.setQueueDepth_(4)
        config.setShowsCursor_(False)
        excluded = list(_hiddenApps)
        try:
            self._startStream(display, config, excluded)
        except TimeoutError as error:
            if not (str(error) == "no frame arrived"
                    and not self.failed
                    and _is_macos_12()
                    and _montereyFallbackApp is not None
                    and _montereyFallbackApp not in excluded):
                raise
            terminal.info("ScreenCaptureKit delivered no frame on macOS 12; retrying with a fallback app exclusion", "screen")
            time.sleep(0.1)
            self._startStream(display, config, excluded + [_montereyFallbackApp])
            # Remember the working exclusion so later stream restarts don't incur the 2s timeout again.
            if _montereyFallbackApp not in _hiddenApps:
                _hiddenApps.append(_montereyFallbackApp)

    @property
    def latest(self):
        output = self.output
        return None if output is None else getattr(output, "latest", None)

    @latest.setter
    def latest(self, value):
        output = self.output
        if output is not None:
            output.latest = value

    @property
    def failed(self):
        output = self.output
        return False if output is None else bool(getattr(output, "failed", False))

    @failed.setter
    def failed(self, value):
        output = self.output
        if output is not None:
            output.failed = bool(value)

    def _startStream(self, display, config, excluded):
        import ScreenCaptureKit
        firstFrame = threading.Event()
        self.firstFrame = firstFrame
        contentFilter = ScreenCaptureKit.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(
            display, excluded, [])
        output = _output_class().alloc().init()
        output.owner = self
        output.latest = None
        output.failed = False
        output.firstFrame = firstFrame
        output.retired = False
        with self._stateLock:
            self.output = output
        self.stream = ScreenCaptureKit.SCStream.alloc().initWithFilter_configuration_delegate_(contentFilter, config, output)
        added, error = self.stream.addStreamOutput_type_sampleHandlerQueue_error_(
            output, ScreenCaptureKit.SCStreamOutputTypeScreen, None, None)
        if not added:
            with self._stateLock:
                output.retired = True
            raise RuntimeError(error)
        try:
            error, = _wait(self.stream.startCaptureWithCompletionHandler_)
            if error is not None:
                raise RuntimeError(error)
            if not firstFrame.wait(2):
                raise TimeoutError("no frame arrived")
        except BaseException:
            # Detach under _stateLock before stopping so late teardown callbacks can't poison a retry stream.
            with self._stateLock:
                output.retired = True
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
