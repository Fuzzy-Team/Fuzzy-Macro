"""Linux keyboard and mouse input through the kernel, which works the same on X11 and Wayland.

/dev/uinput makes virtual devices the desktop treats like real ones, and /dev/input/event* reports the real
keyboards for the hotkeys. install_dependencies.sh gives the signed-in user access to both.

install() makes pyautogui use these devices, so shared code and patterns that call pyautogui work unchanged.
"""
import enum
import fcntl
import glob
import os
import select
import struct
import sys
import threading
import time
import types

from modules.logging import terminal
from modules.screen import linux_screen

UINPUT = "/dev/uinput"
DEVICE_NAME = "Fuzzy Macro"

# linux/input-event-codes.h
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0, 1, 6, 8
ABS_X, ABS_Y = 0, 1
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
INPUT_PROP_POINTER = 0
BUS_VIRTUAL = 6

EVENT = struct.Struct("llHHi")
ABS_RANGE = 65536


def _ioctl_code(direction, group, number, size):
    return direction << 30 | size << 16 | ord(group) << 8 | number


UI_DEV_CREATE = _ioctl_code(0, "U", 1, 0)
UI_DEV_SETUP = _ioctl_code(1, "U", 3, 92)
UI_ABS_SETUP = _ioctl_code(1, "U", 4, 28)
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT, UI_SET_ABSBIT = (_ioctl_code(1, "U", number, 4) for number in (100, 101, 102, 103))
UI_SET_PROPBIT = _ioctl_code(1, "U", 110, 4)

# The desktop needs a moment to notice a new device, and loses what is sent before that.
DEVICE_SETTLE_SECONDS = 1.0
# On a Mac every key event costs a 0.01 second wait in pyautogui, and each sleep runs a few milliseconds over. The
# paths are timed there, so without this the glider opens too early after the cannon.
KEY_CATCH_UP = 0.015
# Sober misses a key that is released sooner than this after its press.
MIN_KEY_SECONDS = 0.04
# Sober turns the camera once when two camera keys come closer together than this.
CAMERA_KEY_SECONDS = 0.15
CAMERA_KEYS = {",", ".", "pageup", "pagedown", "pgup", "pgdn"}
# One wheel step per event, spaced so none are merged
WHEEL_SECONDS = 0.004


# ---- key names ----
def _key_codes():
    """pyautogui's key names -> (key code, needs shift) at their US positions, which is where Roblox looks for
    its controls on every keyboard layout."""
    codes = {}
    for first, row in ((2, "1234567890-="), (16, "qwertyuiop[]"), (30, "asdfghjkl;'`"), (43, "\\zxcvbnm,./")):
        for code, char in enumerate(row, first):
            codes[char] = code, False
    for plain, shifted in zip("1234567890-=[];'`\\,./", '!@#$%^&*()_+{}:"~|<>?'):
        codes[shifted] = codes[plain][0], True
    for char in "abcdefghijklmnopqrstuvwxyz":
        codes[char.upper()] = codes[char][0], True
    named = {
        "esc": 1, "escape": 1, "backspace": 14, "\b": 14, "tab": 15, "\t": 15, "enter": 28, "return": 28, "\n": 28,
        "\r": 28, "ctrl": 29, "ctrlleft": 29, "shift": 42, "shiftleft": 42, "shiftright": 54, "multiply": 55,
        "alt": 56, "altleft": 56, "option": 56, "optionleft": 56, "space": 57, " ": 57, "capslock": 58,
        "numlock": 69, "scrolllock": 70, "subtract": 74, "add": 78, "decimal": 83, "ctrlright": 97, "divide": 98,
        "printscreen": 99, "prtsc": 99, "prtscr": 99, "prntscrn": 99, "print": 99, "altright": 100,
        "optionright": 100, "home": 102, "up": 103, "pageup": 104, "pgup": 104, "left": 105, "right": 106,
        "end": 107, "down": 108, "pagedown": 109, "pgdn": 109, "insert": 110, "delete": 111, "del": 111,
        "volumemute": 113, "volumedown": 114, "volumeup": 115, "pause": 119, "command": 125, "win": 125,
        "winleft": 125, "winright": 126, "apps": 127, "f11": 87, "f12": 88,
    }
    named.update({f"f{number}": 58 + number for number in range(1, 11)})
    named.update({f"f{number}": 170 + number for number in range(13, 25)})
    named.update({f"num{digit}": code for digit, code in zip("7894561230", (71, 72, 73, 75, 76, 77, 79, 80, 81, 82))})
    codes.update({name: (code, False) for name, code in named.items()})
    return codes


KEY_CODES = _key_codes()
SHIFT_CODE = KEY_CODES["shift"][0]

# The names hotkeys are saved under (hotkeys.normalize_key_name) for the keys that type nothing.
_HOTKEY_NAMES = {
    1: "esc", 14: "backspace", 15: "tab", 28: "enter", 96: "enter", 29: "ctrl", 97: "ctrl", 42: "shift", 54: "shift",
    56: "alt", 100: "alt", 125: "cmd", 126: "cmd", 57: "space", 58: "capslock", 102: "home", 103: "up", 104: "pageup",
    105: "left", 106: "right", 107: "end", 108: "down", 109: "pagedown", 110: "insert", 111: "delete",
}
_HOTKEY_NAMES.update({code: name.upper() for name, (code, _) in KEY_CODES.items() if name[0] == "f" and name[1:].isdigit()})
_HOTKEY_NAMES.update({code: f"Numpad{name[3]}" for name, (code, _) in KEY_CODES.items() if name[:3] == "num" and name[3:].isdigit()})
_US_CHARS = {code: name for name, (code, shifted) in KEY_CODES.items() if len(name) == 1 and not shifted and name > " "}


def hotkey_name(code):
    """What a key is called in hotkey settings, by what it types on the user's layout. None if it has no name."""
    if code in _HOTKEY_NAMES:
        return _HOTKEY_NAMES[code]
    if code not in _US_CHARS:
        return None
    return linux_screen.x_key_char(code) or _US_CHARS[code]


# ---- virtual devices ----
class VirtualDevice:
    def __init__(self, name, keys=(), relative=(), absolute=()):
        self._lock = threading.Lock()
        self._file = os.open(UINPUT, os.O_WRONLY | os.O_NONBLOCK)
        try:
            for kind, request, codes in ((EV_KEY, UI_SET_KEYBIT, keys), (EV_REL, UI_SET_RELBIT, relative),
                                         (EV_ABS, UI_SET_ABSBIT, absolute)):
                if codes:
                    fcntl.ioctl(self._file, UI_SET_EVBIT, kind)
                for code in codes:
                    fcntl.ioctl(self._file, request, code)
            if relative or absolute:
                fcntl.ioctl(self._file, UI_SET_PROPBIT, INPUT_PROP_POINTER)
            for code in absolute:
                # code, then the value, minimum, maximum, fuzz, flat and resolution of the axis
                fcntl.ioctl(self._file, UI_ABS_SETUP, struct.pack("H2x6i", code, 0, 0, ABS_RANGE - 1, 0, 0, 0))
            fcntl.ioctl(self._file, UI_DEV_SETUP, struct.pack("4H80sI", BUS_VIRTUAL, 0, 0, 1, name.encode(), 0))
            fcntl.ioctl(self._file, UI_DEV_CREATE)
        except OSError:
            os.close(self._file)
            raise

    def send(self, *events):
        """Send (kind, code, value) events as one update."""
        with self._lock:
            # The kernel fills in the time.
            os.write(self._file, b"".join(EVENT.pack(0, 0, *event) for event in (*events, (EV_SYN, 0, 0))))


class _Devices:
    """This process's devices, made on first use. The kernel removes them, and lets go of anything they still
    hold, when the process ends for any reason."""

    def __init__(self):
        self._lock = threading.Lock()
        self._made = None

    def get(self):
        with self._lock:
            if self._made is None:
                buttons = (BTN_LEFT, BTN_RIGHT, BTN_MIDDLE)
                self._made = (
                    VirtualDevice(f"{DEVICE_NAME} keyboard", keys=sorted({code for code, _ in KEY_CODES.values()})),
                    VirtualDevice(f"{DEVICE_NAME} pointer", keys=buttons, absolute=(ABS_X, ABS_Y)),
                    # A device can't mix both kinds of movement, and turning the camera needs relative movement.
                    VirtualDevice(f"{DEVICE_NAME} mouse", keys=buttons, relative=(REL_X, REL_Y, REL_WHEEL, REL_HWHEEL)),
                )
                time.sleep(DEVICE_SETTLE_SECONDS)
            return self._made

    keyboard = property(lambda self: self.get()[0])
    pointer = property(lambda self: self.get()[1])
    mouse = property(lambda self: self.get()[2])


_devices = _Devices()


# ---- keyboard ----
_key_lock = threading.Lock()
_pressed_at = {}
_last_camera_key = 0.0


def key_down(name):
    global _last_camera_key
    if name not in KEY_CODES:
        return
    code, shifted = KEY_CODES[name]
    if name in CAMERA_KEYS:
        with _key_lock:
            wait = _last_camera_key + CAMERA_KEY_SECONDS - time.monotonic()
            _last_camera_key = time.monotonic() + max(0, wait)
        if wait > 0:
            time.sleep(wait)
    _press(code, shifted)
    time.sleep(KEY_CATCH_UP)


def key_up(name):
    if name in KEY_CODES:
        _release(*KEY_CODES[name])
        time.sleep(KEY_CATCH_UP)


def _press(code, shifted):
    if shifted:
        _devices.keyboard.send((EV_KEY, SHIFT_CODE, 1))
    _devices.keyboard.send((EV_KEY, code, 1))
    with _key_lock:
        _pressed_at[code] = time.monotonic()


def _release(code, shifted):
    with _key_lock:
        pressed = _pressed_at.pop(code, None)
    if pressed is None and _devices._made is None:
        return  # letting go of keys this process never touched; don't make the devices for it
    if pressed is not None:
        time.sleep(max(0, pressed + MIN_KEY_SECONDS - time.monotonic()))
    _devices.keyboard.send((EV_KEY, code, 0))
    if shifted:
        _devices.keyboard.send((EV_KEY, SHIFT_CODE, 0))


def type_text(text, interval=0.1):
    """Type text into a box. Unlike the controls, this follows the user's keyboard layout."""
    for char in text:
        key = linux_screen.x_key(char) or KEY_CODES.get(char)
        if key is None:
            terminal.warn(f"No key types {char!r} on this keyboard layout.")
            continue
        _press(*key)
        _release(*key)
        time.sleep(interval)


# ---- mouse ----
_BUTTONS = {"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE, 1: BTN_LEFT, 2: BTN_MIDDLE, 3: BTN_RIGHT}
_cursor = None
_last_sent = None


def position():
    """Where the cursor is. Wayland tells no one, so there it is where this process last put it."""
    if not linux_screen.is_wayland():
        found = linux_screen.x_cursor()
        if found:
            return found
    if _cursor:
        return _cursor
    width, height = linux_screen.screen_size()
    return width // 2, height // 2


def move_to(x, y):
    global _cursor, _last_sent
    width, height = linux_screen.pointer_space()
    x, y = min(max(int(x), 0), width - 1), min(max(int(y), 0), height - 1)
    target = tuple(int((value + 0.5) * ABS_RANGE / size) for value, size in ((x, width), (y, height)))
    if _last_sent == target:
        # The kernel drops an unchanged position, but the user may have moved the cursor since.
        nudged = target[0] - 1 if target[0] else 1
        _devices.pointer.send((EV_ABS, ABS_X, nudged))
    _devices.pointer.send((EV_ABS, ABS_X, target[0]), (EV_ABS, ABS_Y, target[1]))
    _last_sent, _cursor = target, (x, y)


def move_by(dx, dy):
    """Relative movement, which Roblox turns the camera by while the right button is held."""
    _devices.mouse.send((EV_REL, REL_X, int(dx)), (EV_REL, REL_Y, int(dy)))


def button_down(button="left"):
    _devices.pointer.send((EV_KEY, _BUTTONS[button], 1))


def button_up(button="left"):
    if _devices._made is not None:
        _devices.pointer.send((EV_KEY, _BUTTONS[button], 0))


def wheel(clicks, axis=REL_WHEEL):
    clicks = int(clicks)
    for _ in range(abs(clicks)):
        _devices.mouse.send((EV_REL, axis, 1 if clicks > 0 else -1))
        time.sleep(WHEEL_SECONDS)


class Button(enum.Enum):
    """The names pynput uses, which mouse.py's callers pass."""
    left = "left"
    right = "right"
    middle = "middle"


class MouseController:
    """The parts of pynput.mouse.Controller the macro uses."""
    position = property(lambda self: position(), lambda self, point: move_to(*point))

    def press(self, button):
        button_down(button.value)

    def release(self, button):
        button_up(button.value)


class KeyboardController:
    """The parts of pynput.keyboard.Controller patterns can use."""

    def press(self, key):
        key_down(getattr(key, "name", key))

    def release(self, key):
        key_up(getattr(key, "name", key))

    def type(self, text):
        type_text(text, 0)


# ---- pyautogui ----
def _pyautogui_backend():
    def click(x, y, button):
        mouse_down(x, y, button)
        time.sleep(MIN_KEY_SECONDS)
        mouse_up(x, y, button)

    def mouse_down(x, y, button):
        if (x, y) != tuple(position()):
            move_to(x, y)
        button_down(button)

    def mouse_up(x, y, button):
        if (x, y) != tuple(position()):
            move_to(x, y)
        button_up(button)

    backend = types.ModuleType("pyautogui._pyautogui_x11")
    vars(backend).update(
        keyboardMapping=KEY_CODES, _keyDown=key_down, _keyUp=key_up, _position=position, _size=linux_screen.screen_size,
        _moveTo=move_to, _mouseDown=mouse_down, _mouseUp=mouse_up, _click=click, _mouse_is_swapped=lambda: False,
        _scroll=lambda clicks, x=None, y=None: wheel(clicks), _vscroll=lambda clicks, x=None, y=None: wheel(clicks),
        _hscroll=lambda clicks, x=None, y=None: wheel(clicks, REL_HWHEEL),
    )
    return backend


def install():
    """Give pyautogui these devices instead of its own Linux input, which only reaches X11 apps. Call it before
    pyautogui is first imported."""
    sys.modules.setdefault("pyautogui._pyautogui_x11", _pyautogui_backend())


# ---- hotkeys ----
def _keyboard_paths():
    """Event files of the real keyboards, without the macro's own."""
    found = []
    for folder in glob.glob("/sys/class/input/event*"):
        try:
            with open(os.path.join(folder, "device", "name"), encoding="utf-8", errors="replace") as file:
                if file.read().startswith(DEVICE_NAME):
                    continue
            with open(os.path.join(folder, "device", "capabilities", "key"), encoding="ascii") as file:
                words = file.read().split()
        except OSError:
            continue
        # The lowest keys are in the last word. A keyboard has every key from Esc to S.
        if words and int(words[-1], 16) & 0xFFFFFFFE == 0xFFFFFFFE:
            found.append("/dev/input/" + os.path.basename(folder))
    return found


class Listener(threading.Thread):
    """Calls on_press and on_release with the hotkey name of each key pressed on a real keyboard."""
    RESCAN_SECONDS = 3

    def __init__(self, on_press, on_release):
        super().__init__(name="hotkeys", daemon=True)
        self.on_press, self.on_release = on_press, on_release
        self._open = {}

    def start(self):
        self._scan()
        if not self._open:
            raise OSError("no keyboard could be read")
        super().start()

    def _scan(self):
        """Pick up keyboards that were plugged in or woke up."""
        for path in _keyboard_paths():
            if path not in self._open:
                try:
                    self._open[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    continue  # no access, or it was just unplugged

    def _forget(self, path):
        os.close(self._open.pop(path))

    def run(self):
        scan_at = time.monotonic() + self.RESCAN_SECONDS
        while True:
            by_file = {file: path for path, file in self._open.items()}
            ready = select.select(list(by_file), [], [], max(0, scan_at - time.monotonic()))[0]
            for file in ready:
                try:
                    data = os.read(file, EVENT.size * 64)
                except BlockingIOError:
                    continue
                except OSError:  # unplugged
                    self._forget(by_file[file])
                    continue
                self._read_events(data)
            if time.monotonic() >= scan_at:
                self._scan()
                scan_at = time.monotonic() + self.RESCAN_SECONDS

    def _read_events(self, data):
        for offset in range(0, len(data) - EVENT.size + 1, EVENT.size):
            _, _, kind, code, value = EVENT.unpack_from(data, offset)
            name = hotkey_name(code) if kind == EV_KEY else None
            if name:
                (self.on_press if value else self.on_release)(name)  # 2 repeats a held key


# ---- access ----
def input_problems():
    """What keeps the macro from pressing keys or hearing hotkeys, in words for the user."""
    problems = []
    if not os.access(UINPUT, os.W_OK):
        problems.append("Fuzzy Macro is not allowed to press keys or move the mouse (/dev/uinput).")
    keyboards = _keyboard_paths()
    if keyboards and not any(os.access(path, os.R_OK) for path in keyboards):
        problems.append("Fuzzy Macro is not allowed to read the keyboard, so hotkeys do not work (/dev/input).")
    return problems
