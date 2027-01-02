import ctypes
import sys
import threading

import numpy as np
import pytest

from modules.screen import desktop_duplication as dd

ACCESS_LOST = 0x887A0026
PITCH_PADDING = 32  # drivers pad rows, so the copied region must not assume width * 4


def signed(code):
    return code - (1 << 32) if code & 0x80000000 else code


class FakeObject:
    """A COM object in memory: a pointer to a table of C function pointers."""

    def __init__(self, methods):
        self.references = 1
        methods = {dd.RELEASE: self.release, **methods}
        self.table = (ctypes.c_void_p * 48)()
        self.callbacks = []
        for (index, result, *types), function in methods.items():
            callback = ctypes.CFUNCTYPE(result, ctypes.c_void_p, *types)(lambda this, *args, f=function: f(*args))
            self.callbacks.append(callback)
            self.table[index] = ctypes.cast(callback, ctypes.c_void_p).value
        self.memory = ctypes.c_void_p(ctypes.addressof(self.table))
        self.pointer = ctypes.addressof(self.memory)

    def release(self):
        self.references -= 1
        return self.references

    def give(self, target):
        self.references += 1
        ctypes.cast(target, ctypes.POINTER(ctypes.c_void_p))[0] = self.pointer
        return 0


def write(target, value):
    ctypes.cast(target, ctypes.POINTER(type(value)))[0] = value
    return 0


class FakeDesktop:
    def __init__(self, width=64, height=48):
        self.screen = np.random.default_rng(1).integers(0, 255, (height, width, 4), dtype=np.uint8)
        self.width, self.height = width, height
        self.changed, self.mouseOnly, self.error, self.rotation, self.held = True, False, 0, 1, False
        self.textures = {}
        self.frame = self.texture()
        self.duplication = FakeObject({dd.DUPLICATION_ACQUIRE: self.acquire,
                                       dd.DUPLICATION_RELEASE_FRAME: self.release_frame})
        self.output = FakeObject({
            dd.QUERY_INTERFACE: lambda iid, out: self.output.give(out),
            dd.OUTPUT_GET_DESC: lambda out: write(out, dd.OUTPUT_DESC(
                DesktopCoordinates=dd.RECT(0, 0, width, height), AttachedToDesktop=1, Rotation=self.rotation)),
            dd.OUTPUT_DUPLICATE: lambda device, out: self.duplication.give(out)})
        self.adapter = FakeObject({dd.ADAPTER_ENUM_OUTPUTS: self.only(self.output)})
        self.factory = FakeObject({dd.FACTORY_ENUM_ADAPTERS1: self.only(self.adapter)})
        self.device = FakeObject({dd.DEVICE_CREATE_TEXTURE2D: lambda desc, data, out: self.texture().give(out)})
        self.context = FakeObject({
            dd.CONTEXT_COPY_RESOURCE: lambda to, source: self.pixels(to).__setitem__(slice(None), self.pixels(source)),
            dd.CONTEXT_COPY_REGION: self.copy_region, dd.CONTEXT_MAP: self.map,
            dd.CONTEXT_UNMAP: lambda resource, index: None})

    @staticmethod
    def only(child):
        return lambda index, out: child.give(out) if index == 0 else signed(dd.DXGI_ERROR_NOT_FOUND)

    def texture(self):
        texture = FakeObject({
            dd.QUERY_INTERFACE: lambda iid, out: texture.give(out),
            dd.TEXTURE_GET_DESC: lambda out: write(out, dd.TEXTURE2D_DESC(
                Width=self.width, Height=self.height, Format=dd.DXGI_FORMAT_B8G8R8A8_UNORM)) and None})
        self.textures[texture.pointer] = texture, np.zeros((self.height, self.width + PITCH_PADDING // 4, 4), np.uint8)
        return texture

    def pixels(self, pointer):
        return self.textures[pointer][1]

    def acquire(self, timeout, info, out):
        assert not self.held, "a frame was kept"
        if self.error:
            return signed(self.error)
        if not self.changed and not self.mouseOnly:
            return signed(dd.DXGI_ERROR_WAIT_TIMEOUT)
        write(info, dd.FRAME_INFO(LastPresentTime=1 if self.changed else 0))
        if self.changed:
            self.pixels(self.frame.pointer)[:, :self.width] = self.screen
        else:
            self.pixels(self.frame.pointer)[:] = 0
        self.changed, self.held = False, True
        return self.frame.give(out)

    def release_frame(self):
        self.held = False
        return 0

    def copy_region(self, to, toIndex, x, y, z, source, sourceIndex, box):
        box = ctypes.cast(box, ctypes.POINTER(dd.BOX))[0]
        self.pixels(to)[:box.bottom - box.top, :box.right - box.left] = \
            self.pixels(source)[box.top:box.bottom, box.left:box.right]

    def map(self, resource, index, kind, flags, out):
        pixels = self.pixels(resource)
        return write(out, dd.MAPPED_SUBRESOURCE(pixels.ctypes.data, pixels.shape[1] * 4, 0))

    def show(self, seed):
        self.screen = np.random.default_rng(seed).integers(0, 255, self.screen.shape, dtype=np.uint8)
        self.changed = True

    def references(self):
        """What the capture still holds, beyond the fakes' own references."""
        objects = [self.duplication, self.output, self.adapter, self.factory, self.device, self.context, self.frame]
        return sum(item.references - 1 for item in objects)


@pytest.fixture
def desktop(monkeypatch):
    fake = FakeDesktop()

    def give(item):
        item.references += 1
        return dd._Com(ctypes.c_void_p(item.pointer))

    monkeypatch.setattr(dd, "_create_factory", lambda: give(fake.factory))
    monkeypatch.setattr(dd, "_create_device", lambda adapter: (give(fake.device), give(fake.context)))
    monkeypatch.setattr(dd, "_mss_grab", lambda x, y, w, h: fake.screen[y:y + h, x:x + w].copy())
    speeds = iter([1.0, 15.0] * 10)
    monkeypatch.setattr(dd, "_median_ms", lambda grab: (grab(), next(speeds))[1])
    for name, value in {"_enabled": False, "_capture": None, "_failures": 0, "_openFailuresOnly": True,
                        "_retryAt": 0.0, "_openedAt": 0.0}.items():
        monkeypatch.setattr(dd, name, value)
    return fake


def assertShows(desktop, region, x, y, w, h):
    assert region.shape == (h, w, 4)
    assert (region[:, :, :3] == desktop.screen[y:y + h, x:x + w, :3]).all()
    assert (region[:, :, 3] == 255).all()


def grabAfterOpening(*region):
    """The capture that starts opening the display uses mss. The next one after it opened doesn't."""
    assert dd.grab(*region) is None
    with dd._lock:  # held until the display is open
        pass
    return dd.grab(*region)


def test_regions_follow_the_screen(desktop):
    assert dd.grab(0, 0, 4, 4) is None  # nothing before start()
    assert dd.start()
    assertShows(desktop, dd.grab(5, 7, 20, 9), 5, 7, 20, 9)
    desktop.show(2)
    assertShows(desktop, dd.grab(0, 0, 64, 48), 0, 0, 64, 48)
    assertShows(desktop, dd.grab(63, 47, 1, 1), 63, 47, 1, 1)  # unchanged screen, kept frame
    desktop.mouseOnly = True
    assertShows(desktop, dd.grab(5, 7, 20, 9), 5, 7, 20, 9)
    assert dd.grab(60, 0, 5, 5) is None and dd.grab(-1, 0, 5, 5) is None


def test_lost_access_uses_mss_then_recovers_and_frees_everything(desktop, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(dd.time, "monotonic", lambda: now[0])
    assert dd.start()
    held = desktop.references()
    desktop.error = ACCESS_LOST
    assert dd.grab(0, 0, 4, 4) is None
    assert desktop.references() == 0
    desktop.error = 0
    desktop.changed = True
    assert dd.grab(0, 0, 4, 4) is None  # still waiting to retry
    now[0] += dd.RETRY_SECONDS[0]
    assertShows(desktop, grabAfterOpening(0, 0, 4, 4), 0, 0, 4, 4)
    assert desktop.references() == held


@pytest.mark.parametrize("reason", ["colours", "rotated"])
def test_display_that_mss_handles_better_is_left_to_mss(desktop, monkeypatch, reason):
    if reason == "colours":
        monkeypatch.setattr(dd, "_mss_grab", lambda x, y, w, h: desktop.screen[y:y + h, x:x + w] // 2)
    else:
        desktop.rotation = 2
    assert not dd.start()
    assert not dd._enabled
    assert dd.grab(0, 0, 4, 4) is None
    assert desktop.references() == 0


@pytest.mark.skipif(sys.platform != "win32", reason="needs Direct3D")
def test_real_windows_display():
    """Runs the real calls. A wrong function position crashes here; no usable display is a skip."""
    try:
        capture = dd._Capture()
    except (dd.DuplicationError, dd.NotUsable) as error:
        pytest.skip(str(error))
    try:
        assert capture.crop(0, 0, 32, 16).shape == (16, 32, 4)
    finally:
        capture.close()


def test_graphics_cards_are_the_ones_in_the_pc(monkeypatch):
    def card(name, flags=0):
        letters = (ctypes.c_uint16 * 128)(*name.encode("utf-16-le")[::2])
        return FakeObject({dd.ADAPTER_GET_DESC1: lambda out: write(out, dd.ADAPTER_DESC1(Description=letters, Flags=flags))})

    cards = [card("Built-in"), card("Fast card"), card("Fast card"), card("Software", dd.DXGI_ADAPTER_FLAG_SOFTWARE)]
    factory = FakeObject({dd.FACTORY_ENUM_ADAPTERS1: lambda index, out: cards[index].give(out) if index < len(cards)
                          else signed(dd.DXGI_ERROR_NOT_FOUND)})

    def create():
        factory.references += 1
        return dd._Com(ctypes.c_void_p(factory.pointer))

    monkeypatch.setattr(dd, "_create_factory", create)
    assert dd.graphics_cards() == ["Built-in", "Fast card"]
    assert [com.references for com in [factory, *cards]] == [1] * 5


@pytest.mark.skipif(sys.platform != "win32", reason="needs DXGI")
def test_graphics_cards_can_be_read_on_windows():
    assert all(dd.graphics_cards())


@pytest.mark.parametrize("colorSpaces, on", [((0,), False), ((0, 12), True), ((), False), ((None,), False)])
def test_hdr_is_read_from_every_display(monkeypatch, colorSpaces, on):
    def display(colorSpace):
        def query(iid, out):
            if colorSpace is None:  # Windows without IDXGIOutput6
                return signed(0x80004002)
            assert bytes((ctypes.c_ubyte * 16).from_address(iid)) == bytes(dd.IID_IDXGIOutput6)
            return output.give(out)

        output = FakeObject({dd.QUERY_INTERFACE: query,
                             dd.OUTPUT_GET_DESC1: lambda out: write(out, dd.OUTPUT_DESC1(ColorSpace=colorSpace))})
        return output

    def listed(items):
        return lambda index, out: items[index].give(out) if index < len(items) else signed(dd.DXGI_ERROR_NOT_FOUND)

    outputs = [display(colorSpace) for colorSpace in colorSpaces]
    adapter = FakeObject({dd.ADAPTER_ENUM_OUTPUTS: listed(outputs)})
    factory = FakeObject({dd.FACTORY_ENUM_ADAPTERS1: listed([adapter])})

    def create():
        factory.references += 1
        return dd._Com(ctypes.c_void_p(factory.pointer))

    monkeypatch.setattr(dd, "_create_factory", create)
    assert dd.hdr_is_on() is on
    assert [com.references for com in [factory, adapter, *outputs]] == [1] * (2 + len(outputs))


def test_the_hdr_description_has_the_windows_layout():
    assert dd.OUTPUT_DESC1.ColorSpace.offset == dd.OUTPUT_DESC1.BitsPerColor.offset + 4
    assert ctypes.sizeof(dd.OUTPUT_DESC1) == (152 if ctypes.sizeof(ctypes.c_void_p) == 8 else 144)


@pytest.mark.skipif(sys.platform != "win32", reason="needs DXGI")
def test_hdr_can_be_read_on_windows():
    """Runs the real calls. A wrong function position crashes here."""
    assert dd.hdr_is_on() in (True, False)


def test_a_successful_open_resets_the_retry_delays(desktop, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(dd.time, "monotonic", lambda: now[0])
    open_ok = dd._create_factory
    def fail_open():
        raise dd.DuplicationError("CreateDXGIFactory1", ACCESS_LOST)
    monkeypatch.setattr(dd, "_create_factory", fail_open)
    for _ in range(5):
        assert not dd.start()
        now[0] += 61
    assert dd._failures == 5
    monkeypatch.setattr(dd, "_create_factory", open_ok)
    assert dd.start()
    assert dd._failures == 0
    desktop.error = ACCESS_LOST
    assert dd.grab(0, 0, 4, 4) is None
    assert dd._failures == 1
    assert dd._retryAt == pytest.approx(now[0] + dd.RETRY_SECONDS[0])


def test_a_display_that_keeps_dropping_waits_longer_between_tries(desktop, monkeypatch, capsys):
    now = [100.0]
    monkeypatch.setattr(dd.time, "monotonic", lambda: now[0])
    assert dd.start()
    for count in (1, 2, 3):
        desktop.error = ACCESS_LOST
        assert dd.grab(0, 0, 4, 4) is None
        assert dd._failures == count
        assert dd._retryAt == pytest.approx(now[0] + dd.RETRY_SECONDS[count - 1])
        desktop.error = 0
        desktop.changed = True
        now[0] = dd._retryAt
        assertShows(desktop, grabAfterOpening(0, 0, 4, 4), 0, 0, 4, 4)
    stopped = [line for line in capsys.readouterr().out.splitlines() if "Desktop Duplication stopped" in line]
    assert len(stopped) == 1, stopped
    now[0] += dd.STABLE_SECONDS  # a display that stayed up this long starts the delays over
    desktop.error = ACCESS_LOST
    assert dd.grab(0, 0, 4, 4) is None
    assert dd._failures == 1 and dd._retryAt == pytest.approx(now[0] + dd.RETRY_SECONDS[0])


@pytest.mark.parametrize("full, small, used", [
    ((70.0, 90.0), (9.0, 1.0), False),
    ((67.2, 66.8), (2.0, 15.0), True),  # a full screen tie
    ((90.0, 70.0), (2.0, 15.0), False),
])
def test_both_capture_sizes_decide(desktop, monkeypatch, full, small, used):
    speeds = iter([*full, *small])
    monkeypatch.setattr(dd, "_median_ms", lambda grab: (grab(), next(speeds))[1])
    assert dd.start() is used
    assert dd._enabled is used


def test_a_capture_does_not_wait_for_the_display_to_reopen(desktop, monkeypatch):
    dd._enabled = True
    checking, finish = threading.Event(), threading.Event()
    openers = []
    openChecked = dd._open_checked

    def slowOpen():
        openers.append(threading.current_thread())
        checking.set()
        assert finish.wait(5)
        return openChecked()

    monkeypatch.setattr(dd, "_open_checked", slowOpen)
    try:
        assert dd.grab(0, 0, 4, 4) is None  # would hang here if it opened the display itself
        assert checking.wait(5)
        assert dd.grab(0, 0, 4, 4) is None
    finally:
        finish.set()
    with dd._lock:
        pass
    assertShows(desktop, dd.grab(0, 0, 4, 4), 0, 0, 4, 4)
    assert len(openers) == 1 and openers[0] is not threading.current_thread()


def test_speed_checks_stay_out_of_the_diagnostics(monkeypatch):
    pytest.importorskip("mss")
    from modules.screen import capture_timing, mss_session

    class Session:
        def grab(self, region):
            return np.zeros((region["height"], region["width"], 4), np.uint8)

    recorded = []
    monkeypatch.setattr(mss_session.mss, "mss", Session)
    monkeypatch.setattr(mss_session, "_local", threading.local())
    monkeypatch.setattr(capture_timing, "_session", {"id": "test"})
    monkeypatch.setattr(capture_timing, "_record", lambda session, backend, **stats: recorded.append(backend))
    assert dd._mss_grab(0, 0, 4, 2).shape == (2, 4, 4)
    assert recorded == []
    mss_session.get_mss().grab({"left": 0, "top": 0, "width": 4, "height": 2})
    assert recorded == ["screenshot"]


def test_unsupported_is_only_permanent_before_a_display_has_opened(desktop, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(dd.time, "monotonic", lambda: now[0])
    openOk = dd._create_factory

    def unsupported():
        raise dd.DuplicationError("DuplicateOutput", dd.DXGI_ERROR_UNSUPPORTED)

    monkeypatch.setattr(dd, "_create_factory", unsupported)
    assert not dd.start()
    assert not dd._enabled

    monkeypatch.setattr(dd, "_create_factory", openOk)
    assert dd.start()
    desktop.error = ACCESS_LOST
    assert dd.grab(0, 0, 4, 4) is None
    monkeypatch.setattr(dd, "_create_factory", unsupported)
    now[0] = dd._retryAt
    assert grabAfterOpening(0, 0, 4, 4) is None
    assert dd._enabled and dd._retryAt > now[0]

    monkeypatch.setattr(dd, "_create_factory", openOk)
    desktop.error, desktop.changed = 0, True
    now[0] = dd._retryAt
    assertShows(desktop, grabAfterOpening(0, 0, 4, 4), 0, 0, 4, 4)


def test_a_shape_change_while_comparing_is_retried_not_permanent(desktop, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(dd.time, "monotonic", lambda: now[0])
    real_grab = dd._mss_grab
    monkeypatch.setattr(dd, "_mss_grab", lambda x, y, w, h: desktop.screen[:2, :2].copy())
    assert not dd.start()
    assert dd._enabled
    assert dd._capture is None and dd._failures == 1
    monkeypatch.setattr(dd, "_mss_grab", real_grab)
    now[0] += dd.RETRY_SECONDS[0]
    desktop.changed = True
    assert grabAfterOpening(0, 0, 4, 4) is not None


def test_a_single_mismatched_validation_sample_is_not_permanent(desktop, monkeypatch):
    real_grab = dd._mss_grab
    calls = [0]

    def flaky(x, y, w, h):
        calls[0] += 1
        if calls[0] <= 2:
            return desktop.screen[y:y + h, x:x + w].copy() // 2
        return real_grab(x, y, w, h)

    monkeypatch.setattr(dd, "_mss_grab", flaky)
    assert dd.start()
    assert dd._capture is not None


@pytest.mark.parametrize("failure", ["missing", "entry point"])
def test_unusable_graphics_libraries_fall_back_to_mss(monkeypatch, failure):
    def load(name):
        if failure == "missing":
            raise OSError("no library")
        return object()

    monkeypatch.setattr(dd.ctypes, "WinDLL", load, raising=False)
    with pytest.raises(dd.NotUsable, match="DXGI"):
        dd._create_factory()
    with pytest.raises(dd.NotUsable, match="Direct3D"):
        dd._create_device(None)
