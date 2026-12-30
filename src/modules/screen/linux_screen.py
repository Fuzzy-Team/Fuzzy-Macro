"""Linux: the screen, its capture on Wayland, and the window of the app that runs Roblox.

X11 lets any program read the screen, so mss captures it. Wayland only hands it out through the desktop's
screen sharing dialog, so linux_screen_share.py holds one share for the whole app and writes the newest frame
to shared memory. Every process reads frames from there through ScreenShareSession, which works like an mss
session.

Only the standard library is imported at the top: linux_screen_share.py loads this file without the modules
folder, and main.py starts the share before it knows whether the macro's libraries are installed.
"""
import atexit
import json
import mmap
import os
import re
import shutil
import signal
import struct
import subprocess
import threading
import time

SOBER = "org.vinegarhq.Sober"
# Used when Sober is not installed, which is always so on ARM: name -> its Flatpak, its command, its game's
# process, and the options that start the game at once instead of its launcher.
OTHER_APPS = {
    "Cordial": ("io.github.luohoa97.Cordial", "cordial", "cordial-run", ["--play", "--fullscreen"]),
    "Nightcap": ("io.github.CoderDayton.nightcap", "mocktail", "mocktail", ["--play"]),
}
# Inherited by every process the app starts, so they all read the same frames.
SHARE_VARIABLE = "FUZZY_SCREEN_SHARE"

# magic, sequence, width, height, slot, seconds (CLOCK_MONOTONIC) when the share was last known to work
HEADER = struct.Struct("<4sxxxxQIIIxxxxd")
SEQUENCE = slice(8, 16)  # where the header has it
HEADER_SIZE = 64
MAGIC = b"FZSC"
SLOTS = 3
SLOT_BYTES = 7680 * 4320 * 4
SHARE_BYTES = HEADER_SIZE + SLOTS * SLOT_BYTES
# The helper refreshes the time every second, so this long without one means it is gone or stuck.
STALE_SECONDS = 10

FALLBACK_SIZE = (1920, 1080)


def _warn(message):
    from modules.logging import terminal
    terminal.warn(message)


class ScreenShareError(RuntimeError):
    pass


def is_wayland():
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session in ("wayland", "x11"):
        return session == "wayland"
    return bool(os.environ.get("WAYLAND_DISPLAY"))


# ---- X11, which Wayland desktops also provide for older apps ----
_x_lock = threading.RLock()
_x_display = None
_x_failed = False


def x_display():
    """This process's X connection, or None without an X server."""
    global _x_display, _x_failed
    with _x_lock:
        if _x_display is None and not _x_failed and os.environ.get("DISPLAY"):
            try:
                from Xlib import display
                _x_display = display.Display()
            except Exception as error:
                _warn(f"Could not connect to the X server: {error}")
                _x_failed = True
        return _x_display


def _with_x(read, default=None):
    """read(display), or default without an X server or when a window closes while it is being read."""
    global _x_display
    with _x_lock:
        display = x_display()
        if display is None:
            return default
        try:
            return read(display)
        except Exception as error:
            if type(error).__name__ in ("ConnectionClosedError", "BrokenPipeError"):
                _x_display = None
            return default


def x_root_size():
    return _with_x(lambda display: (display.screen().width_in_pixels, display.screen().height_in_pixels))


def x_cursor():
    def read(display):
        found = display.screen().root.query_pointer()
        return found.root_x, found.root_y
    return _with_x(read)


def x_key(char):
    """(evdev key code, needs shift) that types char on the user's keyboard layout, or None."""
    def read(display):
        point = ord(char)
        # X names Latin-1 characters by their code and any other by its Unicode code plus this
        keysym = point if point < 0x100 else 0x01000000 + point
        found = [(index, code) for code, index in display.keysym_to_keycodes(keysym) if index in (0, 1)]
        if not found:
            return None
        index, code = min(found)
        return code - 8, index == 1
    return _with_x(read)


def x_key_char(code):
    """The character an evdev key types without shift on the user's keyboard layout, or None."""
    def read(display):
        keysym = display.keycode_to_keysym(code + 8, 0)
        if 0x20 < keysym < 0x100:
            return chr(keysym)
        if keysym > 0x01000000:
            return chr(keysym - 0x01000000)
        return None
    return _with_x(read)


# ---- screen size ----
def screen_size():
    """Size in pixels of the screen the macro reads."""
    if is_wayland():
        shared = _shared_size()
        return shared or x_root_size() or FALLBACK_SIZE
    try:
        from modules.screen.mss_session import get_mss
        monitor = get_mss().monitors[1]
        return monitor["width"], monitor["height"]
    except Exception:
        return x_root_size() or FALLBACK_SIZE


def pointer_space():
    """Size of the area an absolute pointer device covers. On X11 that is every monitor together."""
    if not is_wayland():
        return x_root_size() or screen_size()
    return screen_size()


# ---- shared frames ----
class _Frames:
    """The memory linux_screen_share.py writes frames to."""

    def __init__(self, path):
        with open(path, "rb") as file:
            self.memory = mmap.mmap(file.fileno(), SHARE_BYTES, access=mmap.ACCESS_READ)

    def header(self):
        while True:
            first = HEADER.unpack_from(self.memory)
            # An odd sequence means the header is being written right now.
            if first[1] % 2 == 0 and HEADER.unpack_from(self.memory)[1] == first[1]:
                return first
            time.sleep(0)

    def size(self):
        magic, _, width, height, _, _ = self.header()
        return (width, height) if magic == MAGIC and width and height else None

    def crop(self, left, top, width, height):
        """BGRA bytes of a region. Anything outside the screen is black."""
        import numpy as np

        for _ in range(20):
            magic, sequence, screen_w, screen_h, slot, alive = self.header()
            if magic != MAGIC or not screen_w or not screen_h:
                raise ScreenShareError("The screen share has not sent a picture yet.")
            if time.monotonic() - alive > STALE_SECONDS:
                raise ScreenShareError("The screen share has stopped. Restart Fuzzy Macro and share the screen again.")
            frame = np.frombuffer(self.memory, np.uint8, screen_w * screen_h * 4,
                                  HEADER_SIZE + slot * SLOT_BYTES).reshape(screen_h, screen_w, 4)
            x1, y1 = max(0, left), max(0, top)
            x2, y2 = min(screen_w, left + width), min(screen_h, top + height)
            out = np.zeros((height, width, 4), np.uint8)
            if x2 > x1 and y2 > y1:
                out[y1 - top:y2 - top, x1 - left:x2 - left] = frame[y1:y2, x1:x2]
            out[:, :, 3] = 255
            # Each new frame goes to the next slot, so this one stays untouched until two more have started.
            if self.header()[1] - sequence < 2 * (SLOTS - 1):
                return out
        raise ScreenShareError("The screen changes faster than it can be read.")


_frames = None
_frames_path = None
_frames_lock = threading.Lock()


def _shared_frames():
    global _frames, _frames_path
    path = os.environ.get(SHARE_VARIABLE)
    if not path:
        return None
    with _frames_lock:
        if path != _frames_path:
            try:
                _frames, _frames_path = _Frames(path), path
            except (OSError, ValueError):
                return None
        return _frames


def _shared_size():
    frames = _shared_frames()
    return frames.size() if frames else None


class ScreenShareSession:
    """The parts of an mss session the macro uses, reading the shared screen."""

    def __init__(self, **_):
        # with_cursor is ignored: the share leaves the cursor out for every reader
        pass

    @property
    def monitors(self):
        width, height = screen_size()
        monitor = {"left": 0, "top": 0, "width": width, "height": height}
        return [dict(monitor), dict(monitor)]

    def grab(self, region):
        from mss.screenshot import ScreenShot

        if not isinstance(region, dict):
            left, top, right, bottom = region
            region = {"left": left, "top": top, "width": right - left, "height": bottom - top}
        left, top, width, height = (int(region[key]) for key in ("left", "top", "width", "height"))
        if width <= 0 or height <= 0:
            raise ScreenShareError(f"Cannot capture an empty region ({width}x{height}).")
        frames = _shared_frames()
        if frames is None:
            raise ScreenShareError("The screen is not being shared with Fuzzy Macro.")
        pixels = frames.crop(left, top, width, height)
        return ScreenShot(bytearray(pixels), {"left": left, "top": top, "width": width, "height": height})

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# ---- starting the share (main process only) ----
SHARE_PROBLEMS = {
    "declined": "The screen was not shared. Press Start again and choose your screen when the desktop asks.",
    "libraries": "The screen sharing libraries are missing. Run install_dependencies.sh again.",
    "portal": "This desktop has no screen sharing portal. Install the xdg-desktop-portal package for your desktop, or log in to an X11 session.",
    "stopped": "Screen sharing was stopped. Press Start again to share the screen.",
}

_helper = None
_helper_problem = ""
_helper_lock = threading.Lock()


def _token_path():
    state = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(state, "fuzzy-macro", "screen-share-token")


def clean_environment():
    """The environment for system programs, without what points at the macro's own Python and certificates."""
    dropped = ("SSL_CERT_FILE", "VIRTUAL_ENV", "LD_LIBRARY_PATH")
    return {name: value for name, value in os.environ.items() if name not in dropped and not name.startswith("PYTHON")}


def start_share(timeout=180):
    """Share the screen on Wayland. Returns "" once frames arrive, or what is wrong. Asks which screen the
    first time; later starts use the saved permission."""
    global _helper, _helper_problem
    if not is_wayland():
        return ""
    with _helper_lock:
        if _helper is not None and _helper.poll() is None and _shared_size():
            return ""
        _stop_helper()
        folder = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
        path = os.path.join(folder, f"fuzzy-macro-screen-{os.getpid()}-{time.monotonic_ns()}")
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "linux_screen_share.py")
        # The system Python, because GStreamer's Python bindings come from the distribution's packages
        python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else "python3"
        _helper_problem = ""
        try:
            _helper = subprocess.Popen([python, script, path, _token_path()], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, text=True, env=clean_environment())
        except OSError as error:
            _helper_problem = f"The screen could not be shared: {error}"
            return _helper_problem
        ready = threading.Event()
        threading.Thread(target=_watch_helper, args=(_helper, path, ready), daemon=True).start()
        if not ready.wait(timeout):
            _stop_helper()
            _helper_problem = SHARE_PROBLEMS["declined"]
        return _helper_problem


def _watch_helper(helper, path, ready):
    """Follow what the helper reports until it exits."""
    global _helper_problem
    reason = "error"
    for line in helper.stdout:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if message.get("state") == "ready":
            os.environ[SHARE_VARIABLE] = path
            ready.set()
        else:
            reason = message.get("reason", "error")
            detail = message.get("detail")
            if detail:
                _warn(f"Screen share: {detail}")
    helper.wait()
    if helper is _helper:
        _helper_problem = SHARE_PROBLEMS.get(reason, "The screen could not be shared. Restart Fuzzy Macro to try again.")
    ready.set()


def _stop_helper():
    global _helper
    helper, _helper = _helper, None
    if helper is None:
        return
    try:
        helper.stdin.close()  # the helper ends and removes its file when this closes
        helper.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        helper.kill()
        helper.wait()


atexit.register(_stop_helper)


# ---- The apps that run Roblox ----
_app = None  # the one last seen running, so a rejoin opens the same one again


def _other_games(proc="/proc"):
    """{process id: app} of the games run by OTHER_APPS, however they were installed. Their launchers don't count."""
    apps = {game: name for name, (_, _, game, _) in OTHER_APPS.items()}
    games = {}
    for pid in filter(str.isdigit, os.listdir(proc) if os.path.isdir(proc) else ()):
        try:
            if os.stat(os.path.join(proc, pid)).st_uid != os.getuid():
                continue
            with open(os.path.join(proc, pid, "cmdline"), "rb") as file:
                program = os.fsdecode(file.read().split(b"\0")[0])
        except OSError:
            continue  # it closed while it was being read
        app = apps.get(os.path.basename(program))
        if app:
            games[int(pid)] = app
    return games


def _sober_instances():
    """Flatpak's ids of the running copies of Sober."""
    try:
        listing = subprocess.run(["flatpak", "ps", "--columns=application,instance"], capture_output=True, text=True,
                                 timeout=10, env=clean_environment())
    except (OSError, subprocess.SubprocessError):
        return set()
    rows = (line.split() for line in listing.stdout.splitlines())
    return {row[1] for row in rows if len(row) == 2 and row[0] == SOBER}


def roblox_instances():
    """Ids of the running copies of Roblox."""
    global _app
    sober, others = _sober_instances(), _other_games()
    if sober or others:
        _app = "Sober" if sober else min(others.values())
    return sober | {f"{app} {pid}" for pid, app in others.items()}


def _has_flatpak(app):
    try:
        return subprocess.run(["flatpak", "info", app], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=10, env=clean_environment()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _start_command(app):
    """What starts one of OTHER_APPS, or None when it is not installed."""
    flatpak, program, _, options = OTHER_APPS[app]
    if _has_flatpak(flatpak):
        return ["flatpak", "run", flatpak] + options
    path = shutil.which(program)
    return [path] + options if path else None


def roblox_app():
    """The name of the app that was open last, otherwise of the first one installed, starting with Sober."""
    if _app:
        return _app
    if not _has_flatpak(SOBER):
        for app in OTHER_APPS:
            if _start_command(app):
                return app
    return "Sober"


def is_roblox_open():
    return bool(roblox_instances())


def _property(display, window, name):
    from Xlib import X
    found = window.get_full_property(display.intern_atom(name), X.AnyPropertyType)
    return list(found.value) if found else []


def _is_game_window(names):
    # The launchers of the other apps have windows too, with other names than these
    return any("sober" in name.lower() for name in names) or bool(names) and names[0] in ("cordial", "mocktail")


def _find_roblox(display):
    """The largest game window X knows about, as (window, bounds)."""
    root = display.screen().root
    best = None
    for window_id in _property(display, root, "_NET_CLIENT_LIST"):
        window = display.create_resource_object("window", window_id)
        try:
            names = window.get_wm_class() or ()
            if not _is_game_window(names):
                continue
            geometry = window.get_geometry()
            corner = root.translate_coords(window, 0, 0)
        except Exception:
            continue  # it closed while it was being read
        if best is None or geometry.width * geometry.height > best[1][2] * best[1][3]:
            best = window, (corner.x, corner.y, geometry.width, geometry.height)
    return best


def _is_fullscreen(display, window):
    return display.intern_atom("_NET_WM_STATE_FULLSCREEN") in _property(display, window, "_NET_WM_STATE")


def roblox_window():
    """{"id", "bounds", "fullscreen", "focused"} of the game's window, or None when X can't see one. A game
    that runs directly on Wayland is always hidden from other apps."""
    def read(display):
        found = _find_roblox(display)
        if not found:
            return None
        window, (x, y, w, h) = found
        root = display.screen()
        width, height = screen_size()
        # Wayland desktops with display scaling can give X a smaller screen than the real one
        sx, sy = width / root.width_in_pixels, height / root.height_in_pixels
        if not is_wayland():
            sx = sy = 1
        return {
            "id": window.id,
            "bounds": (round(x * sx), round(y * sy), round(w * sx), round(h * sy)),
            "fullscreen": _is_fullscreen(display, window),
            "focused": window.id in _property(display, root.root, "_NET_ACTIVE_WINDOW"),
        }
    return _with_x(read)


def x_app_focused():
    """Whether an app X knows about has the focus. On Wayland, no means a Wayland app has it."""
    return bool(_with_x(lambda display: any(_property(display, display.screen().root, "_NET_ACTIVE_WINDOW")), False))


def _ask_window_manager(display, window, message, values):
    from Xlib import X
    from Xlib.protocol import event
    root = display.screen().root
    request = event.ClientMessage(window=window, client_type=display.intern_atom(message),
                                  data=(32, (list(values) + [0] * 5)[:5]))
    root.send_event(request, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
    display.flush()


def focus_roblox():
    """Ask the desktop to bring the game to the front. False when X can't see its window."""
    def ask(display):
        found = _find_roblox(display)
        if not found:
            return False
        _ask_window_manager(display, found[0], "_NET_ACTIVE_WINDOW", (2, 0, 0))  # 2: sent on the user's behalf
        return True
    return _with_x(ask, False)


def make_roblox_fullscreen():
    """Ask for fullscreen unless the game already is. Returns the window's id if it asked, otherwise None."""
    def ask(display):
        found = _find_roblox(display)
        if not found or _is_fullscreen(display, found[0]):
            return None
        _ask_window_manager(display, found[0], "_NET_WM_STATE", (1, display.intern_atom("_NET_WM_STATE_FULLSCREEN"), 0, 1))
        return found[0].id
    return _with_x(ask)


def sober_link(link):
    """The form of a Roblox link that Sober and the other apps open. roblox://placeID=1&linkCode=2 is the desktop client's."""
    match = re.match(r"roblox://(place_?id=.*)$", link, re.IGNORECASE)
    if not match:
        return link
    query = re.sub(r"^place_?id=", "placeId=", match.group(1), flags=re.IGNORECASE)
    return "roblox://experiences/start?" + query


def roblox_hidden():
    """Whether the game is open directly on Wayland, where the macro can't see its window, but could run on X."""
    return is_wayland() and x_display() is not None and is_roblox_open() and roblox_window() is None


def _roblox_environment():
    """On Wayland desktops, one that puts the game on X, where the macro can find its window and make it fullscreen.
    Flatpak gives them X when there is no Wayland to connect to. Changing Sober's permissions instead would make
    it show a warning."""
    environment = clean_environment()
    if is_wayland() and x_display() is not None:
        environment.pop("WAYLAND_SOCKET", None)
        environment.update(WAYLAND_DISPLAY="fuzzy-macro-no-wayland", SDL_VIDEODRIVER="x11", CORDIAL_X11="1")
    return environment


def open_roblox(link=None):
    command = ["flatpak", "run", SOBER]
    app = roblox_app()
    if app in OTHER_APPS:
        command = _start_command(app)
        if not command:
            raise OSError("it is no longer installed")
    if link:
        command.append(sober_link(link))
    # its own session, so closing the terminal doesn't close Roblox
    subprocess.Popen(command, start_new_session=True, env=_roblox_environment(), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _signal(pids, number):
    for pid in pids:
        try:
            os.kill(pid, number)
        except OSError:
            pass  # it has closed


def close_roblox():
    """Close the game and wait until it is gone. Returns whether it is."""
    roblox_instances()  # remembers which app to open again
    games = _other_games()
    _signal(games, signal.SIGTERM)
    try:
        subprocess.run(["flatpak", "kill", SOBER], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=20, env=clean_environment())
    except (OSError, subprocess.SubprocessError) as error:
        if roblox_app() == "Sober":
            _warn(f"Could not close Sober: {error}")
    deadline = time.monotonic() + 10
    while is_roblox_open():
        if time.monotonic() >= deadline:
            if not games:
                return False
            _signal(games.keys() & _other_games().keys(), signal.SIGKILL)  # frozen
            games, deadline = None, time.monotonic() + 3
        time.sleep(0.2)
    return True
