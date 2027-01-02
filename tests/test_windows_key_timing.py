"""The paths are timed on a Mac, so the same keys have to take about as long on Windows and Linux."""
import importlib.util
import math
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

# imported before the platform is faked
import modules.controls.sleep  # noqa: F401
from modules.screen import virtual_display  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
TICK = 1 / 64

# how long a sleep really takes
SLEEPS = {
    "mac": lambda seconds: seconds + (0.0025 if seconds <= 0.01 else 0.004),
    "windows": lambda seconds: seconds + 0.0005,
    "linux": lambda seconds: seconds + 0.0002,
    "old windows": lambda seconds: math.ceil(seconds / TICK) * TICK,  # before Python 3.11
}


def load_keyboard(monkeypatch, system):
    """The keyboard module as this system runs it, with a clock that only moves when it sleeps.
    events gets each key event that is sent, with its time."""
    now, events = [0], []

    def sleep(seconds):
        if seconds > 0:
            now[0] += SLEEPS[system](seconds)

    def backend(name, catchUp):
        module = ModuleType(name)
        module.PAUSE = 0.1

        def event(key, down, _pause=True):
            events.append((key, down, now[0]))
            sleep(catchUp)
            if _pause:
                sleep(module.PAUSE)
            return key != "refused"

        module.keyDown = lambda key, _pause=True: event(key, True, _pause)
        module.keyUp = lambda key, _pause=True: event(key, False, _pause)
        return module

    if system == "linux":
        def linuxBackend():
            """pyautogui with linux_input's real key functions behind it, as linux_input.install() leaves it."""
            module = ModuleType("pyautogui")
            module.PAUSE = 0.1
            names = {code: name for name, (code, _) in linux_input.KEY_CODES.items()}
            names.update({linux_input.KEY_CODES[name][0]: name for name in ("e", "w", "space", ",", ".")})
            device = SimpleNamespace(send=lambda *sent: events.extend((names[code], bool(down), now[0]) for _, code, down in sent))
            monkeypatch.setattr(linux_input._devices, "_made", (device, device, device))
            monkeypatch.setattr(linux_input, "_pressed_at", {})
            monkeypatch.setattr(linux_input, "_last_camera_key", -1)
            monkeypatch.setattr(linux_input, "time", clock)

            def paused(send):
                def key(name, _pause=True):
                    send(name)
                    if _pause:
                        sleep(module.PAUSE)
                return key

            module.keyDown, module.keyUp = paused(linux_input.key_down), paused(linux_input.key_up)
            return module

    clock = SimpleNamespace(sleep=sleep, time=lambda: now[0], perf_counter=lambda: now[0], monotonic=lambda: now[0])
    if system == "linux":
        linux_input = pytest.importorskip("modules.controls.linux_input", exc_type=ImportError)
        monkeypatch.setitem(sys.modules, "pyautogui", linuxBackend())
    else:
        monkeypatch.setitem(sys.modules, "pyautogui", backend("pyautogui", 0.01))
    monkeypatch.setitem(sys.modules, "pydirectinput", backend("pydirectinput", 0))
    monkeypatch.setitem(sys.modules, "modules.misc.appManager",
                        SimpleNamespace(robloxWindowGone=lambda: False, robloxTakesText=lambda: True, useSessionEventTap=lambda: None))
    monkeypatch.setattr(sys, "platform", {"mac": "darwin", "linux": "linux"}.get(system, "win32"))
    monkeypatch.setattr(sys, "version_info", (3, 10, 11) if system == "old windows" else (3, 11, 0))
    spec = importlib.util.spec_from_file_location("keyboard_under_test", ROOT / "src/modules/controls/keyboard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(module, "_holdFor", lambda duration, *args, **kwargs: sleep(duration) or True)
    monkeypatch.setattr(module.keyboard, "walk", lambda self, *args, **kwargs: True)
    monkeypatch.setattr(module.keyboard, "multiWalk", lambda self, *args, **kwargs: True)
    return module, clock, events


def glider_delay(monkeypatch, system, path, speed=28):
    """Seconds from firing the cannon to the Space that opens the glider."""
    module, clock, events = load_keyboard(monkeypatch, system)
    monkeypatch.setattr(module.keyboard, "getMoveSpeed", lambda self: speed)
    player = SimpleNamespace(keyboard=object.__new__(module.keyboard), setdat={})
    exec((ROOT / "paths" / path).read_text(encoding="utf-8"), {"self": player, "time": clock, "sleep": clock.sleep, "is_stopped": lambda: False})
    fired = next(at for key, down, at in events if key == "e" and down)
    return [at - fired for key, down, at in events if key == "space" and down and at > fired][1]


PATHS = ["collect/royal_jelly_dispenser.py", "collect/memory_match.py", "quests/polar bear.py"]
LINUX_PATHS = PATHS + ["collect/snow_machine.py", "collect/sticker_printer.py", "collect/strawberry_dispenser.py"]


@pytest.mark.parametrize("path", PATHS)
def test_the_glider_opens_as_long_after_the_cannon_on_windows_as_on_a_mac(monkeypatch, path):
    assert glider_delay(monkeypatch, "windows", path) == pytest.approx(glider_delay(monkeypatch, "mac", path), abs=0.02)


@pytest.mark.parametrize("path", LINUX_PATHS)
def test_the_glider_opens_as_long_after_the_cannon_on_linux_as_on_a_mac(monkeypatch, path):
    assert glider_delay(monkeypatch, "linux", path) == pytest.approx(glider_delay(monkeypatch, "mac", path), abs=0.02)


@pytest.mark.parametrize("path", PATHS)
def test_rounded_up_sleeps_do_not_open_the_glider_too_late(monkeypatch, path):
    assert glider_delay(monkeypatch, "old windows", path) <= glider_delay(monkeypatch, "mac", path)


def test_a_fast_character_opens_the_glider_to_polar_bear_sooner(monkeypatch):
    normal, haste = (glider_delay(monkeypatch, "mac", "quests/polar bear.py", speed) for speed in (36.68, 58.69))
    assert normal - haste == pytest.approx(0.17, abs=0.01)


def test_a_key_the_game_refuses_is_still_reported(monkeypatch):
    module, *_ = load_keyboard(monkeypatch, "windows")

    for send in (module.keys.keyDown, module.keys.keyUp):
        assert send("refused", _pause=False) is False
        assert send("w", _pause=False) is True


def test_the_wait_comes_after_the_key(monkeypatch):
    module, clock, events = load_keyboard(monkeypatch, "windows")
    user32 = SimpleNamespace(keybd_event=lambda *args: events.append(("pageup", args[2], clock.time())))
    monkeypatch.setattr(module.ctypes, "windll", SimpleNamespace(user32=user32), raising=False)

    for key in ("w", "pageup"):
        for send in (module.keys.keyDown, module.keys.keyUp):
            before = clock.time()
            send(key, _pause=False)
            assert events[-1][2] == before and clock.time() - before == pytest.approx(module.KEY_CATCH_UP, abs=0.001)
