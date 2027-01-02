from unittest import mock

from modules.misc import temperature


def _describe(platform="darwin", hid=None, smc=None, state="Fair"):
    with mock.patch.object(temperature.sys, "platform", platform), \
            mock.patch.object(temperature, "_hidTemperature", side_effect=[hid]), \
            mock.patch.object(temperature, "_smcTemperature", side_effect=[smc]), \
            mock.patch.object(temperature, "_thermalState", side_effect=[state]):
        return temperature.describe()


def test_apple_silicon_then_intel_sensors():
    assert _describe(hid=71.6) == ("CPU temperature", "72 °C")
    assert _describe(smc=55.2) == ("CPU temperature", "55 °C")
    # a sensor API that fails moves on to the next one
    assert _describe(hid=OSError(), smc=55.2) == ("CPU temperature", "55 °C")


def test_thermal_pressure_when_no_temperature_can_be_read():
    name, value = _describe()
    assert name == "Thermal pressure"
    assert value.startswith("Fair") and "can't be read" in value


def test_nothing_to_show():
    assert _describe(platform="win32", hid=70) is None
    assert _describe(platform="linux", hid=70) is None
    assert _describe(state=ImportError()) is None


def test_smc_values():
    assert temperature._smcDecode(b"sp78", bytes([55, 128])) == 55.5
    assert temperature._smcDecode(b"flt ", b"\x00\x00\x48\x42") == 50.0
    assert temperature._smcDecode(b"ui32", b"\x00\x00\x00\x01") is None
    assert temperature.ctypes.sizeof(temperature._SmcData) == 80
