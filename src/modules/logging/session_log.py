"""Every log message since the app opened, for the Home tab's Share button.

The Home tab and the Discord bot keep the last 100 messages. This keeps the whole session with everything the
macro recorded, so a copied or exported log has the full detail whatever the window shows.
"""
import os
import platform
import re
import sys
import time
from collections import deque

import modules.logging.log as logModule
import modules.misc.settingsManager as settingsManager

MAX_ENTRIES = 50000  # days of messages; only stops a stuck loop from filling the memory
ERROR_LOG_BYTES = 64 * 1024

_opened = time.time()
_entries = deque(maxlen=MAX_ENTRIES)
_COLOR_NAMES = {code: name for name, code in logModule.colors.items() if name != "blue"}

# Shared logs get posted publicly. Only links to our own site and repository are safe to keep:
# others can be webhooks, private servers or the screen stream.
_LINK = re.compile(r"\b(?:https?|roblox|wss?)://[^\s<>\"']+", re.IGNORECASE)
_SAFE_LINK = re.compile(r"https://(?:www\.)?(?:fuzzymacro\.com|github\.com/Fuzzy-Team)(?:[/?#]|$)", re.IGNORECASE)
_BOT_TOKEN = re.compile(r"\b[\w-]{23,30}\.[\w-]{6,7}\.[\w-]{27,}")


def add(entry):
    _entries.append(dict(entry))


def clear():
    _entries.clear()


def _stamp(seconds):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(seconds))


def redact(text):
    text = _LINK.sub(lambda match: match[0] if _SAFE_LINK.match(match[0]) else "[link removed]", text)
    text = _BOT_TOKEN.sub("[token removed]", text)
    home = os.path.expanduser("~")  # its last folder is the user's name
    if len(home) > 3:
        # tracebacks can also show a Windows path with doubled or forward slashes
        for path in (home.replace("\\", "\\\\"), home, home.replace("\\", "/")):
            text = re.sub(re.escape(path), "~", text, flags=re.IGNORECASE)
    return text


def _recent_errors():
    try:
        with open(os.path.join(logModule.getLogDir(), "errors.log"), "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - ERROR_LOG_BYTES))
            text = f.read().decode("utf-8", errors="replace")
    except OSError:
        return "None"
    if size > ERROR_LOG_BYTES:
        text = "(older errors left out)\n" + text.partition("\n")[2]
    return text.strip() or "None"


def _format(entry):
    details = [entry.get("category"), _COLOR_NAMES.get(entry.get("color"), entry.get("color"))]
    line = f"[{_stamp(entry.get('at', _opened))}]"
    line += "".join(f" [{detail}]" for detail in details if detail)
    message = "\n".join(str(part) for part in (entry.get("title"), entry.get("desc")) if part).replace("<br>", "\n")
    return f"{line} " + message.replace("\n", "\n    ")


def export():
    """The whole session as text."""
    entries = list(_entries)
    text = "\n".join([
        "Fuzzy Macro Logs",
        "================",
        f"Exported: {_stamp(time.time())} {time.strftime('%z')}",
        f"App opened: {_stamp(_opened)}",
        f"Macro version: {settingsManager.getMacroVersion()}",
        f"System: {platform.platform()} ({platform.machine()})",
        f"Python: {sys.version.split()[0]}",
        f"Profile: {settingsManager.getCurrentProfile()}",
        f"Messages: {len(entries)}",
        "",
        "Messages",
        "--------",
        *([_format(entry) for entry in entries] or ["None"]),
        "",
        "Recent errors",
        "-------------",
        _recent_errors(),
        "",
    ])
    return redact(text)
