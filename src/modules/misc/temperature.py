"""The Mac's CPU temperature, read without admin rights or extra software.

Apple Silicon reports it through HID sensors and Intel through the SMC. A Mac with
neither still has macOS's thermal pressure state.
"""
import ctypes
import struct
import sys
from ctypes import POINTER, byref, c_char_p, c_double, c_int32, c_int64, c_long, c_size_t, c_uint8, c_uint16, c_uint32, c_void_p

_UTF8 = 0x08000100
_THERMAL_STATES = ("Nominal", "Fair", "Serious", "Critical")
# Intel CPU keys: proximity, die, PECI
_SMC_KEYS = ("TC0P", "TC0D", "TC0E", "TC0F", "TCXC")


def _function(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


def _frameworks():
    path = "/System/Library/Frameworks/{0}.framework/{0}"
    return ctypes.CDLL(path.format("CoreFoundation")), ctypes.CDLL(path.format("IOKit"))


def _plausible(value):
    return 0 < value < 130


def _hidTemperature():
    """The hottest sensor on the processor's die, or None."""
    cf, io = _frameworks()
    string = _function(cf, "CFStringCreateWithCString", c_void_p, c_void_p, c_char_p, c_uint32)
    number = _function(cf, "CFNumberCreate", c_void_p, c_void_p, c_long, c_void_p)
    dictionary = _function(cf, "CFDictionaryCreate", c_void_p, c_void_p, POINTER(c_void_p), POINTER(c_void_p),
                           c_long, c_void_p, c_void_p)
    release = _function(cf, "CFRelease", None, c_void_p)
    count = _function(cf, "CFArrayGetCount", c_long, c_void_p)
    itemAt = _function(cf, "CFArrayGetValueAtIndex", c_void_p, c_void_p, c_long)
    text = _function(cf, "CFStringGetCString", ctypes.c_bool, c_void_p, c_char_p, c_long, c_uint32)
    createClient = _function(io, "IOHIDEventSystemClientCreate", c_void_p, c_void_p)
    setMatching = _function(io, "IOHIDEventSystemClientSetMatching", c_int32, c_void_p, c_void_p)
    copyServices = _function(io, "IOHIDEventSystemClientCopyServices", c_void_p, c_void_p)
    copyProperty = _function(io, "IOHIDServiceClientCopyProperty", c_void_p, c_void_p, c_void_p)
    copyEvent = _function(io, "IOHIDServiceClientCopyEvent", c_void_p, c_void_p, c_int64, c_int32, c_int64)
    floatValue = _function(io, "IOHIDEventGetFloatValue", c_double, c_void_p, c_int32)

    created = []

    def keep(reference):
        if reference:
            created.append(reference)
        return reference

    try:
        # Apple's vendor page, temperature sensor
        keys = (c_void_p * 2)(keep(string(None, b"PrimaryUsagePage", _UTF8)), keep(string(None, b"PrimaryUsage", _UTF8)))
        values = (c_void_p * 2)(*[keep(number(None, 3, byref(c_int32(value)))) for value in (0xff00, 5)])
        callbacks = [ctypes.addressof(ctypes.c_char.in_dll(cf, name))
                     for name in ("kCFTypeDictionaryKeyCallBacks", "kCFTypeDictionaryValueCallBacks")]
        match = keep(dictionary(None, keys, values, 2, *callbacks))
        client = keep(createClient(None))
        if not client:
            return None
        setMatching(client, match)
        services = keep(copyServices(client))
        if not services:
            return None
        product = keep(string(None, b"Product", _UTF8))
        readings = []
        for index in range(count(services)):
            service = itemAt(services, index)
            nameReference = keep(copyProperty(service, product))
            name = ctypes.create_string_buffer(128)
            if not nameReference or not text(nameReference, name, len(name), _UTF8):
                continue
            # "PMU tdie1", or "pACC MTR Temp Sensor0" on the M1. Skips the battery, SSD and calibration sensors.
            if b"tdie" not in name.value and b"ACC MTR Temp" not in name.value:
                continue
            event = keep(copyEvent(service, 15, 0, 0))  # temperature event
            if event:
                readings.append(floatValue(event, 15 << 16))
        return max(filter(_plausible, readings), default=None)
    finally:
        for reference in reversed(created):
            release(reference)


class _SmcVersion(ctypes.Structure):
    _fields_ = [("major", c_uint8), ("minor", c_uint8), ("build", c_uint8), ("reserved", c_uint8),
                ("release", c_uint16)]


class _SmcLimits(ctypes.Structure):
    _fields_ = [("version", c_uint16), ("length", c_uint16), ("cpu", c_uint32), ("gpu", c_uint32),
                ("memory", c_uint32)]


class _SmcKeyInfo(ctypes.Structure):
    _fields_ = [("size", c_uint32), ("type", c_uint32), ("attributes", c_uint8)]


class _SmcData(ctypes.Structure):
    _fields_ = [("key", c_uint32), ("version", _SmcVersion), ("limits", _SmcLimits), ("info", _SmcKeyInfo),
                ("result", c_uint8), ("status", c_uint8), ("command", c_uint8), ("data32", c_uint32),
                ("bytes", c_uint8 * 32)]


def _smcDecode(kind, data):
    if kind == b"sp78" and len(data) >= 2:
        return int.from_bytes(data[:2], "big", signed=True) / 256
    if kind == b"flt " and len(data) >= 4:
        return struct.unpack("<f", data[:4])[0]
    return None


def _smcTemperature():
    """The first CPU temperature key the SMC has, or None."""
    _, io = _frameworks()
    libc = ctypes.CDLL(None)
    matching = _function(io, "IOServiceMatching", c_void_p, c_char_p)
    findService = _function(io, "IOServiceGetMatchingService", c_uint32, c_uint32, c_void_p)
    openService = _function(io, "IOServiceOpen", c_int32, c_uint32, c_uint32, c_uint32, POINTER(c_uint32))
    closeService = _function(io, "IOServiceClose", c_int32, c_uint32)
    releaseObject = _function(io, "IOObjectRelease", c_int32, c_uint32)
    call = _function(io, "IOConnectCallStructMethod", c_int32, c_uint32, c_uint32, c_void_p, c_size_t,
                     c_void_p, POINTER(c_size_t))

    service = findService(0, matching(b"AppleSMC"))  # consumes the matching dictionary
    if not service:
        return None
    connection = c_uint32()
    opened = openService(service, c_uint32.in_dll(libc, "mach_task_self_").value, 0, byref(connection))
    releaseObject(service)
    if opened:
        return None

    def ask(request):
        reply = _SmcData()
        size = c_size_t(ctypes.sizeof(reply))
        failed = call(connection, 2, byref(request), ctypes.sizeof(request), byref(reply), byref(size))
        return None if failed or reply.result else reply

    try:
        for key in _SMC_KEYS:
            request = _SmcData(key=int.from_bytes(key.encode(), "big"), command=9)  # key info
            info = ask(request)
            if not info or not 0 < info.info.size <= 32:
                continue
            request.info.size = info.info.size
            request.command = 5  # read
            reply = ask(request)
            if not reply:
                continue
            value = _smcDecode(info.info.type.to_bytes(4, "big"), bytes(reply.bytes[:info.info.size]))
            if value is not None and _plausible(value):
                return value
        return None
    finally:
        closeService(connection)


def _thermalState():
    from Foundation import NSProcessInfo

    return _THERMAL_STATES[NSProcessInfo.processInfo().thermalState()]


def describe():
    """(field name, text) for the /performance command, or None where nothing can be read."""
    if sys.platform != "darwin":
        return None
    for read in (_hidTemperature, _smcTemperature):
        try:
            value = read()
        except Exception:
            value = None
        if value is not None:
            return "CPU temperature", f"{value:.0f} °C"
    try:
        return "Thermal pressure", f"{_thermalState()} (this Mac's temperature can't be read)"
    except Exception:
        return None
