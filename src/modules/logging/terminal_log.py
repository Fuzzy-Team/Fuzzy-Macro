"""Keeps everything the terminal shows in a file, so the Home tab can export it.

The app sends its output to a small helper process, which shows it in the terminal and saves it. The processes
the app starts inherit that, so messages from system components and other programs are saved too. The helper
runs until the last of them has closed, so it still gets the final words of one that crashed.
"""
import codecs
import glob
import io
import os
import re
import signal
import subprocess
import sys
import threading
import time

PATH_VARIABLE = "FUZZY_TERMINAL_LOG"  # the file, for the processes started by the app
SCREEN_VARIABLE = "FUZZY_TERMINAL_SCREEN"  # what the real terminal can show: "color", "plain", or empty for a file
KEEP = 5  # logs, one for each time the app was opened
MAX_BYTES = 50 * 1024 * 1024  # weeks of messages; only stops a stuck loop from filling the disk
START_SECONDS = 5
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SETTLE_SECONDS = 2
MISSING = "Part of the log is missing"
GAP = f"{MISSING} here."  # a line of its own in the file
SHORTENED = "The middle of this log was left out because it is too long."
TUNNEL = re.compile(r"[\w-]+\.trycloudflare\.com")  # opens the user's reports while it is up
COLOR_CODES = re.compile(r"\033\[[\d;]*m")

_lock = threading.Lock()  # an export must not see the file being cleared
screen = None  # SCREEN_VARIABLE, once this process's output goes to the helper


def start(folder):
    """Begin this session's log. Called by the app before it starts the other processes."""
    try:
        for old in sorted(glob.glob(os.path.join(folder, "terminal-*.log")), key=os.path.getmtime)[:-(KEEP - 1)]:
            os.remove(old)
    except OSError:
        pass
    path = os.path.join(folder, f"terminal-{time.strftime('%Y-%m-%d_%H-%M-%S')}-{os.getpid()}.log")
    os.environ.pop(PATH_VARIABLE, None)
    try:
        from modules.logging import terminal
        shows = "color" if terminal.takesColor(sys.stdout) else "plain" if sys.stdout.isatty() else ""
        sys.stdout.flush()
        sys.stderr.flush()
        helper = subprocess.Popen([sys.executable, "-m", __name__, path], cwd=SRC, stdin=subprocess.PIPE)
        deadline = time.monotonic() + START_SECONDS
        while not os.path.exists(path):  # created once the helper is ready
            if helper.poll() is not None or time.monotonic() > deadline:
                helper.kill()
                helper.stdin.close()
                helper.wait()
                return  # the terminal still shows everything
            time.sleep(0.01)
        os.dup2(helper.stdin.fileno(), 1)
        os.dup2(helper.stdin.fileno(), 2)
        helper.stdin.close()
    except Exception:
        return
    os.environ[PATH_VARIABLE], os.environ[SCREEN_VARIABLE] = path, shows
    join()


class _Output(io.TextIOWrapper):
    """A print() must not stop a task because the helper has died, so from then on the output goes nowhere."""

    def __init__(self, number):
        super().__init__(open(number, "wb", closefd=False), encoding="utf-8", errors="backslashreplace", newline="\n", line_buffering=True)

    def write(self, text):
        try:
            return super().write(text)
        except OSError:
            self._discard()
            return len(text)

    def flush(self):
        try:
            super().flush()
        except OSError:
            self._discard()

    def _discard(self):
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, self.fileno())
        os.close(nowhere)


def join():
    """Set up this process's output for the helper, if the app has started it."""
    global screen
    if not os.environ.get(PATH_VARIABLE):
        return
    try:
        sys.stdout, sys.stderr = _Output(1), _Output(2)
        screen = os.environ.get(SCREEN_VARIABLE, "")
    except (OSError, ValueError):
        pass


def hide(text):
    """The text without tokens, private links and the address of the user's stream."""
    from modules.logging import terminal
    return TUNNEL.sub("[hidden].trycloudflare.com", terminal.redact(text))


def read(limit=None):
    """This session's log without the user's folder name. It says so first if messages are missing from it.

    limit: leave out the middle of a log with more bytes than this."""
    try:
        with _lock:
            complete = _settle("Exporting the log")
            with open(os.environ[PATH_VARIABLE], "rb") as f:
                if limit and os.fstat(f.fileno()).st_size > limit:
                    start = f.read(limit // 2).rpartition(b"\n")[0]
                    f.seek(-(limit // 2), os.SEEK_END)
                    data = start + f"\n\n{SHORTENED}\n\n".encode() + f.read(limit // 2).partition(b"\n")[2]
                else:
                    data = f.read(limit or -1)
        text = data.decode("utf-8", "replace").replace("\r\n", "\n")
    except (KeyError, OSError):
        return ""
    home = os.path.expanduser("~")
    if len(home) > 3:
        for path in (home.replace("\\", "\\\\"), home, home.replace("\\", "/")):
            text = re.sub(re.escape(path) + r"(?![\w-])", "~", text, flags=re.I)
    if text and not complete:
        return f"{MISSING}: the newest messages could not be saved.\n\n{text}"
    if f"\n{GAP}\n" in text:
        return f"{MISSING}. Search for the same words below to find where.\n\n{text}"
    return text


def clear():
    """Empty this session's log. Returns whether there is one."""
    try:
        with _lock:
            _settle("Clearing the log")
            os.truncate(os.environ[PATH_VARIABLE], 0)
        return True
    except (KeyError, OSError):
        return False


def _settle(message):
    """Print a message and wait until it is saved, and so is everything before it. False if it never is."""
    from modules.logging import terminal
    path = os.environ[PATH_VARIABLE]
    deadline = time.monotonic() + SETTLE_SECONDS
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        terminal.info(message)
        saved = b""
        while message.encode() not in saved:
            if time.monotonic() > deadline:
                return False
            time.sleep(0.01)
            saved += f.read()
    return True


def _help(path):
    """The helper process. It must keep reading whatever happens, or the macro would stop at its next message."""
    from modules.logging import terminal
    for name in ("SIGINT", "SIGHUP"):  # Ctrl+C and closing the terminal reach every process in it
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    unfinished, lost = "", False
    # Appending and unbuffered, so clear() can empty the file and a failed write leaves nothing behind.
    with open(path, "ab", buffering=0, opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
        while True:
            data = os.read(0, 65536)
            text = decoder.decode(data, final=not data).replace("\r\n", "\n")
            terminal.show(text, end="")
            lines = (unfinished + text).split("\n")
            unfinished = lines.pop()
            if unfinished and not data:
                lines.append(unfinished)
            # after a progress bar redraws its line, only the last version is left on the screen
            lines = [hide(COLOR_CODES.sub("", line.rstrip("\r").rpartition("\r")[2])) for line in lines]
            if lines:
                lost = not _save(f, lines, lost)
            if not data:
                return
            unfinished = unfinished[-MAX_BYTES // 100:]


def _save(f, lines, lost):
    """lost: whether the lines before these are missing. Returns whether these were saved."""
    size = os.fstat(f.fileno()).st_size
    try:
        if size >= MAX_BYTES:
            return False
        if lost and size:
            lines = ["", GAP, *lines]
        data = "".join(line + "\n" for line in lines).encode("utf-8", "backslashreplace")
        while data:
            data = data[f.write(data):]
        return True
    except OSError:  # the disk is full
        try:
            if os.fstat(f.fileno()).st_size > size:
                os.ftruncate(f.fileno(), size)  # no half lines
        except OSError:
            pass
        return False


if __name__ == "__main__":
    _help(sys.argv[1])
