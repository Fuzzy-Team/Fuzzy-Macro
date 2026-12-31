"""Lifecycle and coordinates for the bundled, single-client Fuzzy Display helper."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from modules.logging import terminal

from modules.controls.sleep import check_run_state

ENV = "FUZZY_DISPLAY_SESSION"
# Published by DisplaySession so a child started before the session can find it.
POINTER = os.path.join(tempfile.gettempdir(), "fuzzy-display-session.json")
# Game-area sizes the helper accepts. Each runs at 1x scale.
SIZES = {"1920x1080": (1920, 1080), "1600x900": (1600, 900), "1366x768": (1366, 768)}
DEFAULT_SIZE = "1920x1080"
ASSETS = Path(__file__).resolve().parents[2] / "assets" / "fuzzy-display"
# The helper rewrites status.json every 0.2 s from its main thread, which its macOS calls can hold up.
STALE_SECONDS = 3
STALL_LIMIT_SECONDS = 15
# The macro process exits with this code when Roblox is gone and the app should rejoin.
ROBLOX_CLOSED_EXIT = 75


class DisplayError(RuntimeError):
    pass


class DisplayStalled(DisplayError):
    """The status is old, but not yet old enough to give up on the helper."""


class DisplayWaitStopped(DisplayError):
    """Stop was pressed while waiting out a stall. Not a display failure."""


# Counts old statuses. A thread's keys need Roblox confirmed in front after any it hasn't confirmed since.
# Kept per thread, so one thread's check can't clear another's.
_stalls = 0
_confirmed = threading.local()
_stallCheckedAt = 0.0


def active():
    return bool(session_dir())


def session_dir():
    directory = os.environ.get(ENV)
    if directory:
        # close() deletes the session directory, so a child spawned during a session that
        # still has the variable afterwards must not keep using the dead path.
        if os.path.isdir(directory):
            return directory
        return adopted_session() if sys.platform == "darwin" else None
    if sys.platform != "darwin":
        return None
    return adopted_session()


def adopted_session():
    """The live session a direct child of the GUI may use without FUZZY_DISPLAY_SESSION.

    The Discord bot process starts before 1080p mode is enabled and outlives the session,
    so it never has the variable: it was spawned before start() set it, or it kept a stale
    copy after close(). Only a direct child of the process that published the session may
    adopt it, which also rejects a crashed GUI (the child is re-parented), a closed session
    (close() unpublishes first) and a second Fuzzy Macro instance (different parent).
    """
    try:
        with open(POINTER) as handle:
            pointer = json.load(handle)
        owner = int(pointer["owner"])
        directory = pointer["directory"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if owner != os.getppid() or not os.path.isdir(directory) or not live_status(directory):
        return None
    return directory


def live_status(directory):
    """True while the helper in directory is writing status.json, or has only just stalled."""
    try:
        with open(os.path.join(directory, "status.json")) as handle:
            result = json.load(handle)
        return result.get("protocol") == 1 and abs(time.time() - result["updated"]) <= STALL_LIMIT_SECONDS
    except (OSError, ValueError, KeyError, TypeError):
        return False


def publish_session(directory):
    try:
        temporary = "{}.{}.tmp".format(POINTER, os.getpid())
        Path(temporary).write_text(json.dumps({"owner": os.getpid(), "directory": str(directory)}))
        os.replace(temporary, POINTER)
    except OSError as error:
        # The display is already running; a failed publish only costs children the session.
        terminal.warn("Could not publish the Fuzzy Display session: {}".format(error))


def unpublish_session(directory):
    try:
        with open(POINTER) as handle:
            pointer = json.load(handle)
        if int(pointer["owner"]) == os.getpid() and pointer["directory"] == str(directory):
            os.unlink(POINTER)
    except (OSError, ValueError, KeyError, TypeError):
        pass


def state(require_window=False, allow_error=False, wait=True):
    """The helper's status, never older than STALE_SECONDS.

    During a short stall this waits for a new status, so no input or capture uses the old one.
    wait=False raises DisplayStalled instead of waiting.
    """
    global _stalls
    directory = session_dir()
    if directory is None:
        raise DisplayError("Virtual display mode is not active.")
    stalledFor = 0
    try:
        while True:
            with open(os.path.join(directory, "status.json")) as handle:
                result = json.load(handle)
            age = time.time() - result["updated"]
            if result.get("protocol") == 1 and abs(age) <= STALE_SECONDS:
                break
            late = result.get("protocol") == 1 and STALE_SECONDS < age <= STALL_LIMIT_SECONDS
            _stalls += late
            if late and not wait:
                raise DisplayStalled("Fuzzy Display is slow to respond.")
            if not late:
                raise DisplayError("Fuzzy Display stopped responding. Restart the macro.")
            stalledFor = age
            time.sleep(0.1)
        if stalledFor:
            terminal.info("Fuzzy Display recovered after not responding for {:.1f}s.".format(stalledFor))
        if result.get("error") and not allow_error:
            raise DisplayError(result["error"])
        if require_window and not result.get("window_ready"):
            raise DisplayError("Roblox has no verified game area on Fuzzy Display.")
        return result
    except (OSError, ValueError, KeyError) as error:
        raise DisplayError("Cannot read Fuzzy Display status: {}".format(error))


def stall_count():
    """Goes up during every stall, so a caller can tell whether there was one since it last asked."""
    return _stalls


def stalled():
    """True while the status is old. Walks ask every 10 ms, so it is read at most 4 times a second."""
    global _stallCheckedAt
    if time.monotonic() - _stallCheckedAt < 0.25:
        return False
    _stallCheckedAt = time.monotonic()
    if not active():
        return False
    try:
        state(wait=False)
    except DisplayStalled:
        _stallCheckedAt = 0.0
        return True
    except DisplayError:
        pass  # the next input raises it
    return False


def _pointerOn(content):
    import pyautogui
    x, y = pyautogui.position()
    left, top, width, height = content
    return left <= x < left + width and top <= y < top + height


def input_allowed(kind):
    """Call right before sending input, and send nothing on False.

    kind is "key", "move" for a move to a game point, "pointer" for input that acts where the pointer is, or
    "drag" for the same while a button is held: it never waits, since a Stop then would leave the button down.
    "cleanup" is a key that also goes after Stop, without waiting, if Roblox is confirmed in front.
    "leave" and "leave click" get the macro out of a text box: a key or move, and a click where the pointer is.
    They go during a pause as well, since the player's own keys would land in the box.
    """
    if not active():
        return True
    if kind.startswith("leave"):
        if not any(check_run_state()) and input_allowed("pointer" if kind == "leave click" else "key"):
            return True
        if not any(check_run_state()):
            return False
        try:
            content = state(require_window=True, wait=False)["content"]
        except DisplayError:
            return False
        from modules.misc.appManager import isRobloxPlayerFocusedMac
        return ((kind != "leave click" or _pointerOn(content))
                and isRobloxPlayerFocusedMac(assumeOnFailure=False))
    if kind == "cleanup":
        if not check_run_state()[0]:
            kind = "key"
        else:
            try:
                state(require_window=True, wait=False)
            except DisplayError:
                return False
            from modules.misc.appManager import isRobloxPlayerFocusedMac
            return isRobloxPlayerFocusedMac(assumeOnFailure=False)
    try:
        result = state(require_window=True, wait=kind != "drag")
    except DisplayStalled:
        if kind != "drag":
            raise
        return False
    if kind in ("pointer", "drag"):
        if not _pointerOn(result["content"]):
            return False
    stalls = _stalls
    unconfirmed = kind == "key" and stalls != getattr(_confirmed, "stalls", 0)
    if unconfirmed:
        from modules.misc.appManager import isRobloxPlayerFocusedMac
        if not isRobloxPlayerFocusedMac(assumeOnFailure=False):
            terminal.warn("Key held back: Roblox is not confirmed in front after Fuzzy Display stalled.")
            return False
    # Last: Stop must hold back the very next input, and the checks above give the user time to pause.
    if any(check_run_state()):
        return False
    if unconfirmed:
        _confirmed.stalls = stalls
    return True


def roblox_closed(wait=5):
    """True when the Roblox player has exited and the display still passes the helper's checks."""
    if not active():
        return False
    from modules.misc.appManager import isRobloxPlayerRunningMac, ownsGameWindowMac
    deadline = time.monotonic() + wait
    # Its window goes away shortly before the process does.
    while isRobloxPlayerRunningMac():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)
    try:
        # A new command also clears an error the helper kept from reading the closing window.
        result = prepare_window()
    except DisplayWaitStopped:
        raise
    except (DisplayError, OSError):
        return False
    # A pid without a game window, such as one left over from a player that has quit, is not an open Roblox.
    pid = result.get("window_pid")
    return not result.get("window_ready") and not (pid and ownsGameWindowMac({pid}))


def command(action, timeout=8, wait=True, cancelled=None):
    """cancelled() ends the wait out of a stall, like Stop does in the macro process.
    wait=False never blocks: it sends without waiting for an answer, or returns False without sending
    while another command holds the lock."""
    # GUI lifecycle and macro placement may request commands from different processes.
    import fcntl  # Fuzzy Display is macOS only
    directory = session_dir()
    if directory is None:
        raise DisplayError("Virtual display mode is not active.")
    if wait and action != "quit":
        _wait_for_current_status(directory, cancelled)
    with open(os.path.join(directory, "command.lock"), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return _command(directory, action, timeout, wait)


def _wait_for_current_status(directory, cancelled=None):
    """Wait out a stall before sending, so it doesn't use up the command's deadline. Stop ends the wait."""
    global _stalls
    while True:
        try:
            with open(os.path.join(directory, "status.json")) as handle:
                age = time.time() - json.load(handle)["updated"]
        except (OSError, ValueError, KeyError, TypeError):
            return # the command reports it
        # The helper writes every 0.2 s. Past the limit, the command reports that it stopped.
        if not 1 < age <= STALL_LIMIT_SECONDS:
            return
        _stalls += age > STALE_SECONDS
        if check_run_state()[0] or (cancelled and cancelled()):
            raise DisplayWaitStopped("Stopped while waiting for Fuzzy Display.")
        time.sleep(0.1)


def _command(directory, action, timeout=8, wait=True):
    request = {"id": uuid.uuid4().hex, "action": action}
    directory = Path(directory)
    temporary = directory / (request["id"] + ".json")
    temporary.write_text(json.dumps(request))
    temporary.replace(directory / "command.json")
    if action == "quit" or not wait:
        return None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            # Waiting out a stall inside state() would run past this command's deadline.
            result = state(allow_error=True, wait=False)
        except DisplayStalled:
            result = {}
        if result.get("command") == request["id"]:
            if result.get("error"):
                raise DisplayError(result["error"])
            return result
        time.sleep(0.05)
    raise DisplayError("Fuzzy Display did not complete {}.".format(action))


def prepare_window(cancelled=None):
    directory = session_dir()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if directory:
            # Time spent waiting out a stall isn't time Roblox had to settle.
            started = time.monotonic()
            _wait_for_current_status(directory, cancelled)
            deadline += time.monotonic() - started
        result = command("prepare", cancelled=cancelled)
        if not result.get("settling") and (result.get("window_ready") or not result.get("window_pid")):
            return result
        time.sleep(0.2)
    raise DisplayError("Roblox could not settle on Fuzzy Display.")


@lru_cache(maxsize=None)
def _session_size(directory):
    return SIZES[(Path(directory) / "size").read_text().strip()]


def size():
    """Game-area size of the running session. Every process reads it from the session directory."""
    directory = session_dir()
    if directory is None:
        raise DisplayError("Virtual display mode is not active.")
    try:
        return _session_size(directory)
    except (OSError, KeyError) as error:
        raise DisplayError("Cannot read the Fuzzy Display size: {}".format(error))


def origin():
    result = state(require_window=True)
    x, y, width, height = result["content"]
    if (width, height) != size():
        raise DisplayError("Roblox's game area is not {}x{}.".format(*size()))
    return int(x), int(y)


def to_global(x, y):
    if active():
        left, top = origin()
        return int(left + x), int(top + y)
    return int(x), int(y)


def to_local(x, y):
    if active():
        left, top = origin()
        return x - left, y - top
    return x, y


def screen_size():
    if active():
        return size()
    import pyautogui
    return pyautogui.size()


class DisplaySession:
    """Owned by the GUI process so stopping a macro child retains its display."""
    def __init__(self):
        self.process = None
        self.directory = None
        self.log = None
        self.resolution = None

    def start(self, resolution=DEFAULT_SIZE):
        if resolution not in SIZES:
            raise DisplayError("Unsupported virtual display resolution {}.".format(resolution))
        # The helper's size is fixed at launch, so a new resolution needs a new helper.
        if self.process is not None and self.process.poll() is None and self.resolution == resolution:
            try:
                result = prepare_window()
                command("show")
                publish_session(self.directory.name)
                return result
            except (DisplayError, OSError):
                self.close()
        if self.directory is not None:
            self.close()
        version = platform.mac_ver()[0].split(".")[0]
        if platform.system() != "Darwin" or not version.isdigit() or int(version) < 13:
            raise DisplayError("Virtual display mode requires macOS 13 or later.")
        manifest = json.loads((ASSETS / "manifest.json").read_text())
        archive = ASSETS / "FuzzyDisplay.tar.gz"
        if hashlib.sha256(archive.read_bytes()).hexdigest() != manifest["sha256"]:
            raise DisplayError("The bundled Fuzzy Display archive is damaged. Reinstall Fuzzy Macro.")
        self.directory = tempfile.TemporaryDirectory(prefix="fuzzy-display-")
        directory = Path(self.directory.name)
        (directory / "size").write_text(resolution)
        self.resolution = resolution
        # A stable app path keeps macOS privacy permissions attached across starts.
        from modules.misc import settingsManager
        installed = Path(settingsManager.getUserDataPath("fuzzy-display")) / manifest["sha256"]
        installed.mkdir(parents=True, exist_ok=True)
        installed = installed.resolve()
        try:
            with tarfile.open(str(archive), "r:gz") as bundle:
                for member in bundle.getmembers():
                    target = installed / member.name
                    if member.issym() or member.islnk() or not (member.isfile() or member.isdir()) or not str(target.resolve()).startswith(str(installed) + os.sep):
                        raise DisplayError("The Fuzzy Display archive contains an invalid entry.")
                bundle.extractall(str(installed))
            executable = installed / "Fuzzy Display.app/Contents/MacOS/FuzzyDisplay"
            if hashlib.sha256(executable.read_bytes()).hexdigest() != manifest["executable_sha256"]:
                raise DisplayError("The installed Fuzzy Display binary is damaged.")
            executable.chmod(0o755)
            self.log = open(str(directory / "helper.log"), "w+")
            self.process = subprocess.Popen([str(executable), str(directory), str(os.getpid()), resolution], stdout=self.log, stderr=self.log)
            os.environ[ENV] = str(directory)
            deadline = time.monotonic() + 10
            while not (directory / "status.json").exists():
                if self.process.poll() is not None or time.monotonic() >= deadline:
                    self.log.seek(0)
                    raise DisplayError("Fuzzy Display could not start. {}".format(self.log.read()[-2000:]))
                time.sleep(0.05)
            result = prepare_window()
            publish_session(directory)
            return result
        except Exception:
            self.close()
            raise

    def close(self):
        # Unpublish first so a child reading the session stops using it before the helper quits.
        if self.directory is not None:
            unpublish_session(self.directory.name)
        # Only this Popen's process is ours. The helper restores saved placement.
        if self.process is not None and self.process.poll() is None:
            if active():
                try:
                    command("quit")
                except (DisplayError, OSError):
                    # Still wait for or terminate our process if its command channel failed.
                    pass
            try:
                self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
        self.process = None
        self.resolution = None
        os.environ.pop(ENV, None)
        if self.log is not None:
            self.log.close()
            self.log = None
        if self.directory is not None:
            self.directory.cleanup()
            self.directory = None
