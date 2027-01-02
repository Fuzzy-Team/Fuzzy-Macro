"""Screen capture from DXGI Desktop Duplication on Windows, called through ctypes.

An mss screenshot copies the screen through GDI. Desktop Duplication hands over the desktop image
the graphics card already has, so only the requested region is copied to memory.

screen_stream uses this module on Windows. It covers the primary display. grab() returns None
whenever it can't serve a region, and the caller takes an mss screenshot instead.

A display is only used after its frame matched an mss screenshot, small areas were faster to take and
the full screen was not slower. HDR, colour management and some virtual machines change one or the other.
"""
import ctypes
import statistics
import threading
import time
import uuid

import numpy as np
from modules.logging import terminal

RETRY_SECONDS = (1, 2, 5, 15, 60)
STABLE_SECONDS = 60  # a display that worked this long starts the retry times over
FIRST_FRAME_SECONDS = 0.5
# Pixels that two mss screenshots agree on have to match the frame taken between them.
MATCH_ATTEMPTS = 5
MIN_STILL_SHARE = 0.1
MIN_MATCH_SHARE = 0.98
SPEED_SAMPLES = 5
SMALL_AREA = (100, 40)  # about the size of most of the macro's captures
FULL_SCREEN_MARGIN = 1.1  # full screen times this close to mss are a tie

DXGI_ERROR_NOT_FOUND = 0x887A0002
DXGI_ERROR_UNSUPPORTED = 0x887A0004
DXGI_ERROR_WAIT_TIMEOUT = 0x887A0027
DXGI_FORMAT_B8G8R8A8_UNORM = 87
DXGI_ADAPTER_FLAG_SOFTWARE = 2
DXGI_COLOR_SPACE_HDR10 = 12  # RGB_FULL_G2084_NONE_P2020, what an output reports while Windows HDR is on
D3D11_SDK_VERSION = 7
D3D11_CREATE_DEVICE_BGRA_SUPPORT = 0x20
D3D11_USAGE_DEFAULT, D3D11_USAGE_STAGING = 0, 3
D3D11_CPU_ACCESS_READ = 0x20000
D3D11_MAP_READ = 1

# ctypes.wintypes has the wrong sizes off Windows, where the tests run.
INT, UINT, LONG, HRESULT = ctypes.c_int32, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32
PTR = ctypes.c_void_p


class DuplicationError(Exception):
    def __init__(self, action, code=0):
        self.code = code & 0xFFFFFFFF
        super().__init__(f"{action} failed (0x{self.code:08X})" if code else action)


class NotUsable(Exception):
    """This display works but mss is the better choice for it, so don't try again."""


class RECT(ctypes.Structure):
    _fields_ = [("left", LONG), ("top", LONG), ("right", LONG), ("bottom", LONG)]


class OUTPUT_DESC(ctypes.Structure):
    _fields_ = [("DeviceName", ctypes.c_uint16 * 32), ("DesktopCoordinates", RECT),
                ("AttachedToDesktop", INT), ("Rotation", UINT), ("Monitor", PTR)]


class OUTPUT_DESC1(ctypes.Structure):
    _fields_ = OUTPUT_DESC._fields_ + [
        ("BitsPerColor", UINT), ("ColorSpace", UINT),
        ("RedPrimary", ctypes.c_float * 2), ("GreenPrimary", ctypes.c_float * 2),
        ("BluePrimary", ctypes.c_float * 2), ("WhitePoint", ctypes.c_float * 2),
        ("MinLuminance", ctypes.c_float), ("MaxLuminance", ctypes.c_float),
        ("MaxFullFrameLuminance", ctypes.c_float)]


class ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [("Description", ctypes.c_uint16 * 128), ("VendorId", UINT), ("DeviceId", UINT), ("SubSysId", UINT),
                ("Revision", UINT), ("DedicatedVideoMemory", ctypes.c_size_t), ("DedicatedSystemMemory", ctypes.c_size_t),
                ("SharedSystemMemory", ctypes.c_size_t), ("LuidLow", UINT), ("LuidHigh", LONG), ("Flags", UINT)]


class FRAME_INFO(ctypes.Structure):
    _fields_ = [("LastPresentTime", ctypes.c_int64), ("LastMouseUpdateTime", ctypes.c_int64),
                ("AccumulatedFrames", UINT), ("RectsCoalesced", INT), ("ProtectedContentMaskedOut", INT),
                ("PointerX", LONG), ("PointerY", LONG), ("PointerVisible", INT),
                ("TotalMetadataBufferSize", UINT), ("PointerShapeBufferSize", UINT)]


class TEXTURE2D_DESC(ctypes.Structure):
    _fields_ = [(name, UINT) for name in (
        "Width", "Height", "MipLevels", "ArraySize", "Format", "SampleCount", "SampleQuality",
        "Usage", "BindFlags", "CPUAccessFlags", "MiscFlags")]


class MAPPED_SUBRESOURCE(ctypes.Structure):
    _fields_ = [("pData", PTR), ("RowPitch", UINT), ("DepthPitch", UINT)]


class BOX(ctypes.Structure):
    _fields_ = [(name, UINT) for name in ("left", "top", "front", "right", "bottom", "back")]


def _guid(text):
    return (ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le)


IID_IDXGIFactory1 = _guid("770aae78-f26f-4dba-a829-253c83d1b387")
IID_IDXGIOutput1 = _guid("00cddea8-939b-4b83-a340-a685226666cc")
IID_IDXGIOutput6 = _guid("068346e8-aaec-4b84-add7-137f513f77a1")
IID_ID3D11Texture2D = _guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c")

# (position in the COM object's function table, result type, argument types), from the Windows SDK's
# dxgi.h, dxgi1_2.h, dxgi1_6.h and d3d11.h. A wrong position or type crashes the process.
QUERY_INTERFACE = (0, HRESULT, PTR, PTR)
RELEASE = (2, UINT)
FACTORY_ENUM_ADAPTERS1 = (12, HRESULT, UINT, PTR)
ADAPTER_GET_DESC1 = (10, HRESULT, PTR)
ADAPTER_ENUM_OUTPUTS = (7, HRESULT, UINT, PTR)
OUTPUT_GET_DESC = (7, HRESULT, PTR)
OUTPUT_DUPLICATE = (22, HRESULT, PTR, PTR)
OUTPUT_GET_DESC1 = (27, HRESULT, PTR)
DUPLICATION_ACQUIRE = (8, HRESULT, UINT, PTR, PTR)
DUPLICATION_RELEASE_FRAME = (14, HRESULT)
DEVICE_CREATE_TEXTURE2D = (5, HRESULT, PTR, PTR, PTR)
CONTEXT_MAP = (14, HRESULT, PTR, UINT, UINT, UINT, PTR)
CONTEXT_UNMAP = (15, None, PTR, UINT)
CONTEXT_COPY_REGION = (46, None, PTR, UINT, UINT, UINT, UINT, PTR, UINT, PTR)
CONTEXT_COPY_RESOURCE = (47, None, PTR, PTR)
TEXTURE_GET_DESC = (10, None, PTR)


class _Com:
    """An owned COM pointer. release() is safe to call twice."""

    def __init__(self, pointer):
        self.pointer = pointer

    def call(self, method, *arguments):
        index, result, *types = method
        table = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(PTR)))[0]
        # The macro needs 64-bit Python, where Windows has one calling convention, so CFUNCTYPE fits.
        return ctypes.CFUNCTYPE(result, PTR, *types)(table[index])(self.pointer, *arguments)

    def check(self, action, method, *arguments):
        code = self.call(method, *arguments)
        if code < 0:
            raise DuplicationError(action, code)

    def create(self, action, method, *arguments):
        """Call a method whose last argument receives a new COM object."""
        created = PTR()
        self.check(action, method, *arguments, ctypes.byref(created))
        return _Com(created)

    def query(self, action, interface):
        return self.create(action, QUERY_INTERFACE, interface)

    def release(self):
        pointer, self.pointer = self.pointer, None
        if pointer:
            _Com(pointer).call(RELEASE)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.release()


def _create_factory():
    try:
        create = ctypes.WinDLL("dxgi").CreateDXGIFactory1
    except (OSError, AttributeError) as error:
        raise NotUsable(f"DXGI could not be loaded: {error}")
    create.restype, create.argtypes = HRESULT, [PTR, PTR]
    factory = PTR()
    code = create(IID_IDXGIFactory1, ctypes.byref(factory))
    if code < 0:
        raise DuplicationError("CreateDXGIFactory1", code)
    return _Com(factory)


def graphics_cards():
    """The names of the graphics cards in this PC, without Windows' own software one."""
    names = []
    with _create_factory() as factory:
        for adapter in _children(factory, "EnumAdapters1", FACTORY_ENUM_ADAPTERS1):
            desc = ADAPTER_DESC1()
            adapter.check("IDXGIAdapter1.GetDesc1", ADAPTER_GET_DESC1, ctypes.byref(desc))
            name = bytes(desc.Description).decode("utf-16-le", "replace").split("\0")[0].strip()
            if name not in names and not desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE:
                names.append(name)
    return names


def hdr_is_on():
    """Whether Windows HDR is on for any display. Windows older than 10 1703 can't say, which counts as off."""
    with _create_factory() as factory:
        for adapter in _children(factory, "EnumAdapters1", FACTORY_ENUM_ADAPTERS1):
            for output in _children(adapter, "EnumOutputs", ADAPTER_ENUM_OUTPUTS):
                try:
                    output6 = output.query("IDXGIOutput6", IID_IDXGIOutput6)
                except DuplicationError:
                    continue
                with output6:
                    desc = OUTPUT_DESC1()
                    output6.check("IDXGIOutput6.GetDesc1", OUTPUT_GET_DESC1, ctypes.byref(desc))
                if desc.ColorSpace == DXGI_COLOR_SPACE_HDR10:
                    return True
    return False


def _create_device(adapter):
    """(ID3D11Device, ID3D11DeviceContext) on the graphics card that drives the display."""
    try:
        create = ctypes.WinDLL("d3d11").D3D11CreateDevice
    except (OSError, AttributeError) as error:
        raise NotUsable(f"Direct3D could not be loaded: {error}")
    create.restype = HRESULT
    create.argtypes = [PTR, UINT, PTR, UINT, PTR, UINT, UINT, PTR, PTR, PTR]
    device, context = PTR(), PTR()
    # driver type 0 (unknown) is required when the adapter is given
    code = create(adapter.pointer, 0, None, D3D11_CREATE_DEVICE_BGRA_SUPPORT, None, 0,
                  D3D11_SDK_VERSION, ctypes.byref(device), None, ctypes.byref(context))
    if code < 0:
        raise DuplicationError("D3D11CreateDevice", code)
    return _Com(device), _Com(context)


def _children(parent, action, method):
    """Yield what an EnumXxx method lists. Each one is released when the caller moves on."""
    index = 0
    while True:
        try:
            child = parent.create(action, method, index)
        except DuplicationError as error:
            if error.code == DXGI_ERROR_NOT_FOUND:
                return
            raise
        with child:
            yield child
        index += 1


class _Capture:
    """The primary display's newest frame."""

    def __init__(self):
        self._owned = []
        self._hasFrame = False
        self.waitMs = 0.0  # how long the last crop waited for the graphics card
        try:
            self._open()
        except BaseException:
            self.close()
            raise

    def _own(self, com):
        self._owned.append(com)
        return com

    def _open(self):
        with _create_factory() as factory:
            for adapter in _children(factory, "EnumAdapters1", FACTORY_ENUM_ADAPTERS1):
                for output in _children(adapter, "EnumOutputs", ADAPTER_ENUM_OUTPUTS):
                    desc = OUTPUT_DESC()
                    output.check("IDXGIOutput.GetDesc", OUTPUT_GET_DESC, ctypes.byref(desc))
                    area = desc.DesktopCoordinates
                    # Windows puts the primary display's top left corner at 0, 0
                    if desc.AttachedToDesktop and area.left == 0 and area.top == 0:
                        if desc.Rotation > 1:
                            raise NotUsable("the display is rotated")
                        self.width, self.height = area.right, area.bottom
                        return self._duplicate(adapter, output)
        raise DuplicationError("No primary display was found")

    def _duplicate(self, adapter, output):
        device, context = _create_device(adapter)
        self._own(device)
        self._context = self._own(context)
        try:
            output1 = output.query("IDXGIOutput1", IID_IDXGIOutput1)
        except DuplicationError as error:
            if error.code == 0x80004002:  # E_NOINTERFACE
                raise NotUsable("this display does not support Desktop Duplication")
            raise
        with output1:
            self._duplication = self._own(output1.create("DuplicateOutput", OUTPUT_DUPLICATE, device.pointer))
        # The duplicated frame has to be given back at once, so keep a copy on the graphics card.
        self._latest = self._texture(device, D3D11_USAGE_DEFAULT, 0)
        self._staging = self._texture(device, D3D11_USAGE_STAGING, D3D11_CPU_ACCESS_READ)
        deadline = time.monotonic() + FIRST_FRAME_SECONDS
        while not self._hasFrame:
            if time.monotonic() >= deadline:
                raise DuplicationError("No frame arrived")
            self._refresh(50)

    def _texture(self, device, usage, cpuAccess):
        desc = TEXTURE2D_DESC(self.width, self.height, 1, 1, DXGI_FORMAT_B8G8R8A8_UNORM, 1, 0, usage, 0, cpuAccess, 0)
        return self._own(device.create("CreateTexture2D", DEVICE_CREATE_TEXTURE2D, ctypes.byref(desc), None))

    def _refresh(self, timeoutMs=0):
        """Copy the desktop image if it changed since the last call."""
        info, resource = FRAME_INFO(), PTR()
        code = self._duplication.call(DUPLICATION_ACQUIRE, timeoutMs, ctypes.byref(info), ctypes.byref(resource))
        if code & 0xFFFFFFFF == DXGI_ERROR_WAIT_TIMEOUT:
            return
        if code < 0:
            raise DuplicationError("AcquireNextFrame", code)
        try:
            with _Com(resource) as frame:
                if info.LastPresentTime:  # 0 when only the mouse moved
                    with frame.query("ID3D11Texture2D", IID_ID3D11Texture2D) as texture:
                        desc = TEXTURE2D_DESC()
                        texture.call(TEXTURE_GET_DESC, ctypes.byref(desc))
                        if (desc.Width, desc.Height, desc.Format) != (self.width, self.height, DXGI_FORMAT_B8G8R8A8_UNORM):
                            raise DuplicationError("The display mode changed")
                        self._context.call(CONTEXT_COPY_RESOURCE, self._latest.pointer, texture.pointer)
                    self._hasFrame = True
        finally:
            # Windows only collects further screen changes while no frame is held.
            released = self._duplication.call(DUPLICATION_RELEASE_FRAME)
        if released < 0:
            raise DuplicationError("ReleaseFrame", released)

    def covers(self, x, y, w, h):
        return x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= self.width and y + h <= self.height

    def crop(self, x, y, w, h):
        self._refresh()
        box = BOX(x, y, 0, x + w, y + h, 1)
        self._context.call(CONTEXT_COPY_REGION, self._staging.pointer, 0, 0, 0, 0,
                           self._latest.pointer, 0, ctypes.byref(box))
        mapped = MAPPED_SUBRESOURCE()
        started = time.perf_counter()
        self._context.check("Map", CONTEXT_MAP, self._staging.pointer, 0, D3D11_MAP_READ, 0, ctypes.byref(mapped))
        self.waitMs = (time.perf_counter() - started) * 1000
        try:
            pixels = (ctypes.c_ubyte * (mapped.RowPitch * h)).from_address(mapped.pData)
            region = np.frombuffer(pixels, dtype=np.uint8).reshape(h, mapped.RowPitch // 4, 4)[:, :w].copy()
        finally:
            self._context.call(CONTEXT_UNMAP, self._staging.pointer, 0)
        region[:, :, 3] = 255  # the desktop's alpha is undefined
        return region

    def close(self):
        while self._owned:
            self._owned.pop().release()


def _mss_grab(x, y, w, h):
    from modules.screen.mss_session import grab_untimed
    return np.asarray(grab_untimed({"left": x, "top": y, "width": w, "height": h}))


def _matches_mss(capture):
    """Whether a frame shows the same colours as mss, or None if too much of the screen is moving."""
    area = (0, 0, capture.width, capture.height)
    sawMismatch = False
    for _ in range(MATCH_ATTEMPTS):
        before = _mss_grab(*area)
        frame = capture.crop(*area)
        after = _mss_grab(*area)
        if before.shape != frame.shape or after.shape != frame.shape:
            raise DuplicationError("the display changed while comparing with mss")
        still = (before[:, :, :3] == after[:, :, :3]).all(axis=2)
        if still.mean() >= MIN_STILL_SHARE:
            if (before[:, :, :3] == frame[:, :, :3]).all(axis=2)[still].mean() >= MIN_MATCH_SHARE:
                return True
            sawMismatch = True
    return False if sawMismatch else None


def _median_ms(grab):
    times = []
    for _ in range(SPEED_SAMPLES):
        started = time.perf_counter()
        grab()
        times.append((time.perf_counter() - started) * 1000)
    return statistics.median(times)


def _compare_speed(capture, area):
    """(ms, mss ms, summary) of capturing an area both ways."""
    waits = []

    def crop():
        capture.crop(*area)
        waits.append(capture.waitMs)

    fast, slow = _median_ms(crop), _median_ms(lambda: _mss_grab(*area))
    return fast, slow, f"{fast:.1f} ms ({statistics.median(waits):.1f} ms waiting for the graphics card), mss {slow:.1f} ms"


def _open_checked():
    capture = _Capture()
    try:
        matches = _matches_mss(capture)
        if matches is None:
            raise DuplicationError("The screen was moving too much to compare with mss")
        if not matches:
            raise NotUsable("its colours differ from mss (HDR or colour management)")
        fast, slow, full = _compare_speed(capture, (0, 0, capture.width, capture.height))
        w, h = min(SMALL_AREA[0], capture.width), min(SMALL_AREA[1], capture.height)
        smallFast, smallSlow, small = _compare_speed(
            capture, ((capture.width - w) // 2, (capture.height - h) // 2, w, h))
        speeds = f"full screen {capture.width}x{capture.height} {full}; small area {w}x{h} {small}"
        if smallFast >= smallSlow or fast > slow * FULL_SCREEN_MARGIN:
            raise NotUsable(f"it is not faster ({speeds})")
        terminal.info(f"Using Desktop Duplication: {speeds}", "screen")
        return capture
    except BaseException:
        capture.close()
        raise


# A Direct3D context is not thread safe, and the macro captures from several threads.
_lock = threading.Lock()
_enabled = False
_capture = None
_failures = 0
_openFailuresOnly = True  # no display has opened and then failed since the retry delays started over
_retryAt = 0.0
_openedAt = 0.0  # 0.0 until a display has opened in this process


def start():
    """Let grab() serve captures. Returns False when mss is being used, for now or for good."""
    global _enabled, _retryAt
    with _lock:
        _enabled = True
        _retryAt = 0.0
        return _ready()


def grab(x, y, w, h):
    """BGRA array of a primary-display region with the pixels an mss grab gives, or None."""
    if not _enabled:
        return None
    if _capture is None:
        _open_in_background()
        return None
    with _lock:
        if _capture is None or not _capture.covers(x, y, w, h):
            return None
        try:
            return _capture.crop(x, y, w, h)
        except (DuplicationError, OSError) as error:
            # Normal after a display mode change, a UAC prompt or a locked screen.
            _failed(error)
            return None


def _open_in_background():
    """Opening compares the display with mss, which can take seconds. Captures use mss meanwhile."""
    if time.monotonic() < _retryAt or not _lock.acquire(blocking=False):
        return

    def run():
        try:
            _ready()
        finally:
            _lock.release()

    try:
        threading.Thread(target=run, name="desktop-duplication", daemon=True).start()
    except RuntimeError:  # no more threads, or the process is exiting
        _lock.release()


def _ready():
    """Open the display if it isn't, unless the last failure is too recent."""
    global _capture, _enabled, _failures, _openedAt, _openFailuresOnly
    if _capture is not None:
        return True
    if not _enabled or time.monotonic() < _retryAt:
        return False
    try:
        _capture = _open_checked()
        _openedAt = time.monotonic()
        if _openFailuresOnly:
            # Opening after a run of failed opens starts the retry delays over.
            _failures = 0
            _openFailuresOnly = False
        return True
    except NotUsable as reason:
        terminal.warn(f"Not using Desktop Duplication, {reason}", "screen")
        _enabled = False
    except Exception as error:
        if getattr(error, "code", 0) == DXGI_ERROR_UNSUPPORTED and not _openedAt:
            # A laptop's display can belong to the other graphics card than the one this process runs on.
            # Once a display has worked, a locked screen or mode change can cause this too, so retry.
            terminal.warn(f"Not using Desktop Duplication: {error}", "screen")
            _enabled = False
        else:
            _failed(error)
    return False


def _failed(error):
    global _capture, _failures, _retryAt, _openFailuresOnly
    if _capture is not None:
        if time.monotonic() - _openedAt >= STABLE_SECONDS:
            _failures = 0
            _openFailuresOnly = True
        else:
            # It opened and dropped again, so the next open must not start the delays over.
            _openFailuresOnly = False
    if _failures == 0:
        if _capture is not None:
            terminal.warn(f"Desktop Duplication stopped, using mss until it is back: {error}", "screen")
        else:
            terminal.warn(f"Could not start Desktop Duplication, using mss: {error}", "screen")
    delay = RETRY_SECONDS[min(_failures, len(RETRY_SECONDS) - 1)]
    _failures += 1
    _retryAt = time.monotonic() + delay
    if _capture is not None:
        capture, _capture = _capture, None
        capture.close()
