"""Keeps everything the terminal shows in a file, so the Home tab can export it.

The app, the macro and the Discord bot are separate processes that add to the same file. terminal.py
records its own messages. Anything else that prints, such as a library's error, is copied on its way out.
"""
import glob
import os
import re
import sys
import threading
import time

PATH_VARIABLE = "FUZZY_TERMINAL_LOG"  # tells the processes started by the app which file to use
KEEP = 5  # logs, one for each time the app was opened
MAX_BYTES = 50 * 1024 * 1024  # weeks of messages; only stops a stuck loop from filling the disk
COLOR_CODES = re.compile(r"\033\[[\d;]*m")

_file = None


def start(folder):
    """Begin this session's log. Called by the app before it starts the other processes."""
    try:
        for old in sorted(glob.glob(os.path.join(folder, "terminal-*.log")), key=os.path.getmtime)[:-(KEEP - 1)]:
            os.remove(old)
    except OSError:
        pass
    os.environ[PATH_VARIABLE] = os.path.join(folder, f"terminal-{time.strftime('%Y-%m-%d_%H-%M-%S')}-{os.getpid()}.log")
    join()


def join():
    """Add this process's output to the log the app began."""
    global _file
    path = os.environ.get(PATH_VARIABLE)
    if not path or _file is not None:
        return
    try:
        _file = _openToAppend(path)
    except Exception:
        return  # the terminal still shows everything
    sys.stdout, sys.stderr = _copied(sys.stdout), _copied(sys.stderr)


def record(text):
    """Add finished lines. One write each, so lines from different processes don't run into each other."""
    try:
        if _file is not None and os.fstat(_file).st_size < MAX_BYTES:
            os.write(_file, (text + "\n").encode("utf-8", "backslashreplace"))
    except Exception:
        pass  # the disk is full


def read():
    """This session's log, without what shouldn't be posted: the user's folder name and the link to their screen."""
    try:
        with open(os.environ[PATH_VARIABLE], encoding="utf-8", errors="replace") as f:
            text = f.read()
    except (KeyError, OSError):
        return ""
    home = os.path.expanduser("~")
    if len(home) > 3:
        for path in (home.replace("\\", "\\\\"), home, home.replace("\\", "/")):
            text = re.sub(re.escape(path) + r"(?![\w-])", "~", text, flags=re.I)
    return re.sub(r"[\w-]+\.trycloudflare\.com", "[hidden].trycloudflare.com", text)


def _openToAppend(path):
    if sys.platform != "win32":
        return os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    # Python's own append mode on Windows moves to the end and then writes, so two processes can overwrite each other.
    import _winapi
    import msvcrt
    appendOnly, shareAll, openOrCreate = 0x4, 0x7, 4
    return msvcrt.open_osfhandle(_winapi.CreateFile(path, appendOnly, shareAll, 0, openOrCreate, 0, 0), 0)


def _copied(stream):
    return stream if stream is None else Copied(stream)


class Copied:
    """An output stream that also records what is written to it."""

    def __init__(self, stream):
        self.original = stream
        self._line = ""  # the start of a line that isn't finished yet
        self._lock = threading.Lock()

    def write(self, text):
        written = self.original.write(text)
        with self._lock:
            *lines, self._line = (self._line + text).split("\n")
            self._line = self._line.rpartition("\r")[2]  # a progress bar that redraws its line
        if lines:
            from modules.logging import terminal
            # after a redraw only the last version of the line is left on the screen
            record(terminal.redact("\n".join(COLOR_CODES.sub("", line.rstrip("\r").rpartition("\r")[2]) for line in lines)))
        return written

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def __iter__(self):
        return iter(self.original)

    def __getattr__(self, name):
        return getattr(self.original, name)
