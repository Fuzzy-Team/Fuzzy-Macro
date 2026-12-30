"""Display detection keeps Windows at 1x built-in scale and picks the primary monitor."""
import sys
import types

from modules.screen import screenData


class FakeSct:
    def __init__(self, monitors, grab_width):
        self.monitors = monitors
        self._grab_width = grab_width

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def grab(self, region):
        return types.SimpleNamespace(width=self._grab_width, height=region["height"])


def test_windows_multi_monitor_and_dpi_mismatch_stay_built_in(monkeypatch, tmp_path):
    saved = {}
    monitors = [
        {"left": -2560, "top": 0, "width": 4480, "height": 1440},
        {"left": -2560, "top": 0, "width": 2560, "height": 1440},
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
    ]
    monkeypatch.setattr(screenData.virtual_display, "active", lambda: False)
    monkeypatch.setattr(screenData.pag, "size", lambda: (1920, 1080))
    monkeypatch.setattr(screenData, "new_mss", lambda: FakeSct(monitors, 150))
    monkeypatch.setattr(screenData, "screenPath", str(tmp_path / "screen.txt"))
    monkeypatch.setattr(screenData.settingsManager, "saveDict", lambda path, data: saved.update(data))
    monkeypatch.setattr(sys, "platform", "win32")

    screenData.setScreenData()

    assert saved["display_type"] == "built-in"
    assert (saved["screen_width"], saved["screen_height"]) == (1920, 1080)

    saved.clear()
    monkeypatch.setattr(screenData.pag, "size", lambda: (1536, 864))
    screenData.setScreenData()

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
    monkeypatch.setattr(sys, "platform", "darwin")

    monkeypatch.setattr(screenData, "new_mss", lambda: FakeSct(monitors, 150))
    screenData.setScreenData()
    assert saved["display_type"] == "built-in"
    assert (saved["screen_width"], saved["screen_height"]) == (1440, 900)

    saved.clear()
    monkeypatch.setattr(screenData, "new_mss", lambda: FakeSct(monitors, 300))
    screenData.setScreenData()
    assert saved["display_type"] == "retina"
    assert (saved["screen_width"], saved["screen_height"]) == (1440, 900)
