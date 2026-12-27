"""Prints what the macro is doing to the terminal, one timestamped line at a time.

    [12:04:31]       macro    Gathering: Pine Tree - Limit: 10m
    [12:04:40] WARN  macro    Can't find hive, resetting (gather.py:1167)

Users paste this into support requests, so it has to read the same without color. The macro can't
stop because of a message, so nothing here raises.
"""
import os
import platform
import re
import shutil
import sys
import threading
import time
import traceback
from modules.logging import terminal_log
from modules.logging.app_log import startedByLauncher

INFO, WARN, ERROR = "", "WARN", "ERROR"
SOURCE_WIDTH = 8
MESSAGE_COLUMN = len("[00:00:00] ERROR ") + SOURCE_WIDTH + 1
REPEAT_SECONDS = 30  # the same warning again within this time is counted instead of printed
MAX_REMEMBERED = 200
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")) + os.sep

BOLD, DIM = "1", "2"
# The labels carry their own background, so they stand out on both light and dark terminals.
LABEL_STYLES = {WARN: "30;43", ERROR: "1;37;41"}
TITLE_STYLES = {
    "green": "1;32", "bright green": "1;32", "light green": "1;32",
    "blue": "1;36", "light blue": "1;36",
    "purple": "1;35", "pink": "1;35",
}

SECRETS = (
    (re.compile(r"(/api/(?:v\d+/)?webhooks/\d+/)[\w-]+"), r"\1[hidden]"),
    (re.compile(r"((?:privateServerLinkCode|linkCode|accessCode)=)[\w-]+", re.I), r"\1[hidden]"),
    (re.compile(r"((?:roblox\.com/share(?:-links)?|navigation/share_links)\?\S*?\bcode=)[\w-]+", re.I), r"\1[hidden]"),
    (re.compile(r"([?&]k=)[\w-]+"), r"\1[hidden]"),  # opens the stream of the user's screen
    (re.compile(r"\b[\w-]{23,28}\.[\w-]{6}\.[\w-]{27,}"), "[hidden]"),  # Discord bot token
)

# Red and orange messages that are part of a normal run. Discord keeps its colors; here they'd hide real problems.
ROUTINE = re.compile(
    r"Macro (?:Stopped|Paused|Auto Stopped|Standby (?:Disabled|Ended))|Stream Stopped|[\w ]+: interrupted"
    r"|Resetting character, Attempt: 1$|Boosted Fields: (?!None)|Task (?:Skipped|Reset)\b|AFB Reroll|Find Item"
    r"|Collect Planter|Sticker Sprout")
FAILURE = re.compile(r"\b(?:Error|Failed|Crashed|[Cc]ould(?: not|n't)|Missing Permission)\b")
CARRIES_ON = re.compile(r"\b(?:retrying|trying the next|falling back|returning to)\b")

_source = "app"  # which process this is
_lock = threading.RLock()  # for the state below and the line being printed
_repeats = {}  # key -> (when it was last printed in full, times held back since)
_colorStream = (None, False)  # the stream last checked and whether it takes color
_steps = {}  # source -> step its progress bar is at
_bar = None  # source whose progress bar is on the current line


def setSource(name):
    """Name this process in every line it prints."""
    global _source
    _source = name


def info(message, source=None):
    _emit(INFO, message, source)


def warn(message, source=None, key=None, every=REPEAT_SECONDS):
    """Something went wrong and the macro carries on. key: count these messages as the same one."""
    _problem(WARN, message, source, key, every, _location(2))


def error(message, source=None, where=None, details=""):
    """Something the user asked for did not happen. details: text printed below it, such as a stack.
    Every error is printed, but the same details only once in REPEAT_SECONDS."""
    _problem(ERROR, message, source, None, REPEAT_SECONDS, where or _location(2), details)


def exception(message, source=None):
    """An error with the stack of the exception being handled."""
    try:
        excType, exc, tb = sys.exc_info()
        summary = f"{message}: {excType.__name__}: {exc}"
        stack = "".join(traceback.format_exception(excType, exc, tb))
        _problem(ERROR, summary, source, None, REPEAT_SECONDS, raisedAt(tb), stack)
    except Exception:
        pass


def debug(message, source=None):
    """Details only a developer needs, shown when FUZZY_DEBUG is 1."""
    if os.environ.get("FUZZY_DEBUG") == "1":
        _emit(INFO, message, source)


def appLog(entry):
    """What the app's log just showed the user, unless activity() has printed the same text."""
    if entry.get("onlyInApp"):
        info(" - ".join(part for part in (entry["title"], entry["desc"]) if part), "app log")


def activity(title, desc, color):
    """A message that also goes to the app's log and Discord. Its color there says how serious it is."""
    try:
        title, desc = str(title or ""), str(desc or "")
        level = INFO
        if color in ("red", "orange") and not ROUTINE.match(title or desc):
            text = f"{title} {desc}"
            level = ERROR if color == "red" and FAILURE.search(text) and not CARRIES_ON.search(text) else WARN
        _emit(level, " - ".join(part for part in (title, desc) if part), None,
              where=_location(3) if level else "", bold=len(title), style=TITLE_STYLES.get(color, BOLD))
    except Exception:
        pass


def duration(seconds):
    seconds = max(0, seconds)
    if seconds < 10:
        return f"{seconds:.1f}s"
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m" if hours else f"{minutes}m {seconds}s" if minutes else f"{seconds}s"


def startup(version):
    """The details every support request needs, before anything else can fail."""
    try:
        if sys.platform == "darwin":
            system = f"macOS {platform.mac_ver()[0]}"
        else:
            # the build number, because Python before 3.10 calls Windows 11 "Windows 10"
            system = f"{platform.system()} {platform.version()}"
        _emit(INFO, f"Fuzzy Macro {version} - {time.strftime('%Y-%m-%d')} - {system} {platform.machine()}"
                    f" - Python {platform.python_version()}{' - started by the launcher' if startedByLauncher() else ''}", None, bold=len(f"Fuzzy Macro {version}"))
    except Exception:
        pass


def progress(done, total, message, source=None, step=None):
    """A progress bar that redraws its line. Output saved to a file gets one line per step instead."""
    global _bar
    try:
        source, step = source or _source, step or message
        with _lock:
            stream = sys.stdout
            # One bar fits on the line, so a second one also gets a line per step.
            if stream is None or not _redraws(stream) or _bar not in (None, source):
                if step != _steps.get(source):
                    _emit(INFO, message, source)
                    _steps[source] = step
                return
            filled = 24 * done // total if total else 24
            columns = max(20, _columns() - 1)  # a line that wraps can't be redrawn
            line = f"{_prefix(INFO, source)}[{'#' * filled}{'-' * (24 - filled)}] {redact(message)}"[:columns]
            _steps[source], _bar = step, source
            show("\r" + line.ljust(columns), end="")
    except Exception:
        pass


def endProgress(source=None):
    """The work source reported with progress() is over."""
    source = source or _source
    with _lock:
        _steps.pop(source, None)
        if _bar == source:
            _leaveBar()


def _leaveBar():
    """Move on from the line a progress bar is on."""
    global _bar
    active, _bar = _bar, None
    if active is not None:
        show("")


def raisedAt(tb):
    """The line of the macro's own code nearest to where an exception was raised."""
    where = ""
    for frame in traceback.extract_tb(tb):
        if not where or os.path.abspath(frame.filename).startswith(PROJECT_ROOT):
            where = f"{os.path.basename(frame.filename)}:{frame.lineno}"
    return where


def _location(depth):
    try:
        frame = sys._getframe(depth)
        return f"{os.path.basename(frame.f_code.co_filename)}:{frame.f_lineno}"
    except Exception:
        return ""


def _problem(level, message, source, key, every, where, details=""):
    try:
        key = key or (level, str(message), where, details)
        now = time.monotonic()
        with _lock:
            last, held = _repeats.get(key, (None, 0))
            if last is not None and now - last < every:
                if level == ERROR:
                    _emit(level, f"{message} (same details as above)" if details else message, source, where)
                else:
                    _repeats[key] = (last, held + 1)
                return
            if len(_repeats) >= MAX_REMEMBERED:
                _repeats.clear()
            _repeats[key] = (now, 0)
            if held:
                message = f"{message} (and {held} more like it since the last one)"
            _emit(level, message, source, where, details)
    except Exception:
        pass


def redact(text):
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def _prefix(level, source):
    return f"[{time.strftime('%H:%M:%S')}] {level:<5} {source or _source:<{SOURCE_WIDTH}} "


def _emit(level, message, source, where="", details="", bold=0, style=BOLD):
    try:
        lines = redact(str(message)).strip().splitlines() or [""]
        if where:
            lines[0] += f" ({where})"
        prefix = _prefix(level, source)
        between, stack = "\n" + " " * MESSAGE_COLUMN, ""
        if details.strip():
            stack = ["    " + line for line in redact(details.replace(PROJECT_ROOT, "")).rstrip().splitlines()]
            # The launcher's "Errors only" takes the first line that isn't indented as the end of a traceback.
            stack[-1] = stack[-1].strip()
            stack = "\n" + "\n".join(stack)
        if _hasColor(sys.stdout):
            stamp, name = prefix[:10], prefix[17:]
            label = f"\033[{LABEL_STYLES[level]}m{level}\033[0m{' ' * (5 - len(level))}" if level else " " * 5
            prefix = f"\033[{DIM}m{stamp}\033[0m {label} \033[{DIM}m{name}\033[0m"
            bold = len(lines[0]) if level else min(bold, len(lines[0]))
            if bold:
                lines[0] = f"\033[{BOLD if level else style}m{lines[0][:bold]}\033[0m{lines[0][bold:]}"
        with _lock:
            _leaveBar()
            show(prefix + between.join(lines) + stack)
    except Exception:
        pass


def _redraws(stream):
    """Whether the stream ends up in a terminal, where a line can be drawn again."""
    return bool(terminal_log.screen) if terminal_log.screen is not None else stream.isatty()


def _columns():
    try:
        columns = os.get_terminal_size(0).columns  # the output may go through terminal_log's helper
    except (OSError, ValueError):
        columns = 0
    return columns or shutil.get_terminal_size().columns


def _hasColor(stream):
    global _colorStream
    if stream is not _colorStream[0]:
        _colorStream = (stream, takesColor(stream))
    return _colorStream[1]


def takesColor(stream):
    if terminal_log.screen is not None:
        return terminal_log.screen == "color"
    try:
        if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb" or not stream.isatty():
            return False
        if sys.platform != "win32":
            return True
        # Windows shows color codes only once the console is asked to. Consoles that can't refuse.
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetStdHandle.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel32.GetStdHandle(ctypes.c_ulong(-11 & 0xFFFFFFFF)))  # STD_OUTPUT_HANDLE
        mode = ctypes.c_ulong()
        return bool(kernel32.GetConsoleMode(handle, ctypes.byref(mode))
                    and kernel32.SetConsoleMode(handle, mode.value | 4))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        return False


def show(text, end="\n"):
    # One write per message, so lines from the app, macro and bot processes don't run into each other.
    stream = sys.stdout  # None when started with pythonw
    if stream is None:
        return
    text += end
    try:
        try:
            stream.write(text)
        except UnicodeEncodeError:
            encoding = getattr(stream, "encoding", None) or "ascii"
            stream.write(text.encode(encoding, "backslashreplace").decode(encoding))
        stream.flush()
    except (OSError, ValueError):
        pass  # the terminal was closed
