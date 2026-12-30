"""Display detection keeps Windows at 1x built-in scale and picks the primary monitor."""
import types

from modules.screen import screenData


class FakeSct:
    def __init__(self, monitors, grab_width, grab_height=None):
        self.monitors = monitors
        self._grab_width = grab_width
        self._grab_height = grab_height
        self.grabs = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def grab(self, region):
        self.grabs.append(region)
        return types.SimpleNamespace(
            width=self._grab_width,
            height=region["height"] if self._grab_height is None else self._grab_height,
        )


def test_primary_monitor_edge_cases():
    # Single monitor: monitors[0] is combined, monitors[1] is primary
    single = [
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]
    assert screenData.primaryMonitor(single) is single[1]

    # Single-entry list
    only_one = [{"left": 0, "top": 0, "width": 1280, "height": 720}]
    assert screenData.primaryMonitor(only_one) is only_one[0]

    # Secondary monitor positioned above primary (left == 0, top < 0)
    stacked = [
        {"left": 0, "top": -1080, "width": 1920, "height": 2160},
        {"left": 0, "top": -1080, "width": 1920, "height": 1080},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]
    assert screenData.primaryMonitor(stacked) is stacked[2]

    # No monitor at (0, 0) falls back to first individual monitor
    offset = [
        {"left": 100, "top": 0, "width": 1920, "height": 1080},
        {"left": 100, "top": 0, "width": 1920, "height": 1080},
    ]
    assert screenData.primaryMonitor(offset) is offset[1]


def test_windows_multi_monitor_and_dpi_mismatch_stay_built_in(monkeypatch, tmp_path):
    saved = {}
    monitors = [
        {"left": -2560, "top": 0, "width": 4480, "height": 1440},
        {"left": -2560, "top": 0, "width": 2560, "height": 1440},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]
    sct = FakeSct(monitors, 300)
    monkeypatch.setattr(screenData.virtual_display, "active", lambda: False)
    monkeypatch.setattr(screenData.pag, "size", lambda: (1920, 1080))
    monkeypatch.setattr(screenData, "new_mss", lambda: sct)
    monkeypatch.setattr(screenData, "screenPath", str(tmp_path / "screen.txt"))
    monkeypatch.setattr(screenData.settingsManager, "saveDict", lambda path, data: saved.update(data))
    monkeypatch.setattr(screenData, "sys", types.SimpleNamespace(platform="win32"))

    screenData.setScreenData()

    assert sct.grabs == []  # Windows does not waste a GDI grab on the macOS Retina probe
    assert saved["display_type"] == "built-in"
    assert (saved["screen_width"], saved["screen_height"]) == (1920, 1080)
    assert saved["x_scale"] == 1920 / screenData.BASE_SCREEN_WIDTH
    assert saved["y_scale"] == 1080 / screenData.BASE_SCREEN_HEIGHT
    assert saved["x_multiplier"] == screenData.BASE_SCREEN_WIDTH / 1920
    assert saved["y_multiplier"] == screenData.BASE_SCREEN_HEIGHT / 1080
    assert saved["x_length_multiplier"] == saved["x_multiplier"]
    assert saved["y_length_multiplier"] == saved["y_multiplier"]

    # DPI mismatch updates physical dimensions but still never flips Windows to "retina"
    saved.clear()
    monkeypatch.setattr(screenData.pag, "size", lambda: (1536, 864))
    screenData.setScreenData()

    assert saved["display_type"] == "built-in"
    assert (saved["screen_width"], saved["screen_height"]) == (1920, 1080)

    # Empty monitors list falls back to full-screen grab and still stays "built-in" on Windows
    saved.clear()
    fallback_sct = FakeSct([], 1920, 1080)
    monkeypatch.setattr(screenData, "new_mss", lambda: fallback_sct)
    screenData.setScreenData()

    assert len(fallback_sct.grabs) == 1
    assert saved["display_type"] == "built-in"
    assert (saved["screen_width"], saved["screen_height"]) == (1920, 1080)


def test_macos_detects_retina_and_uses_primary_monitor(monkeypatch, tmp_path):
    saved = {}
    monitors = [
        {"left": 0, "top": 0, "width": 3360, "height": 1080},
        {"left": 1440, "top": 0, "width": 1920, "height": 1080},
        {"left": 0, "top": 0, "width": 1440, "height": 900},
    ]
    monkeypatch.setattr(screenData.virtual_display, "active", lambda: False)
    monkeypatch.setattr(screenData.pag, "size", lambda: (1440, 900))
    monkeypatch.setattr(screenData, "screenPath", str(tmp_path / "screen.txt"))
    monkeypatch.setattr(screenData.settingsManager, "saveDict", lambda path, data: saved.update(data))
    monkeypatch.setattr(screenData, "sys", types.SimpleNamespace(platform="darwin"))

    monkeypatch.setattr(screenData, "new_mss", lambda: FakeSct(monitors, 150))
    screenData.setScreenData()
    assert saved["display_type"] == "built-in"
    assert (saved["screen_width"], saved["screen_height"]) == (1440, 900)

    saved.clear()
    monkeypatch.setattr(screenData, "new_mss", lambda: FakeSct(monitors, 300))
    screenData.setScreenData()
    assert saved["display_type"] == "retina"
    assert (saved["screen_width"], saved["screen_height"]) == (1440, 900)

    # Empty monitors fallback on macOS detects Retina when grab dimensions exceed pag.size()
    saved.clear()
    monkeypatch.setattr(screenData, "new_mss", lambda: FakeSct([], 2880, 1800))
    screenData.setScreenData()
    assert saved["display_type"] == "retina"
    assert (saved["screen_width"], saved["screen_height"]) == (2880, 1800)


def test_virtual_display_skips_physical_screen_write(monkeypatch):
    writes = []
    monkeypatch.setattr(screenData.virtual_display, "active", lambda: True)
    monkeypatch.setattr(screenData.settingsManager, "saveDict", lambda *args: writes.append(args))
    screenData.setScreenData()
    assert writes == []
