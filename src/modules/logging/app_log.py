"""Puts messages in the log on the Home tab, which tells the user what the macro is doing in plain words.

logger.webhook() already adds its messages there. Use tell() for what the user should know but Discord
shouldn't get. Technical details go to the terminal through terminal.py. The app also prints there what it shows here.
"""
import os
import time

_queue = None  # read by the app, which shows the messages; the macro and the Discord bot have their own process


def setQueue(queue):
    global _queue
    _queue = queue


def tell(title, desc, color="light blue", every=0):
    """every: leave the message out if the same one was shown within this many seconds."""
    from modules.logging.log import colors  # log.py imports this module
    put({"type": "app", "onlyInApp": True, "time": time.strftime("%H:%M:%S"), "title": title, "desc": desc,
         "color": colors.get(color, colors["light blue"]), "every": every})


def put(entry, queue=None):
    """queue: where to put it instead of this process's log."""
    queue = queue or _queue
    try:
        if queue is not None:
            queue.put(entry)
    except Exception:
        pass  # the app is closing


class Repeats:
    """Decides in the app which messages to leave out, because a bot that can't start is a new process each time."""

    def __init__(self):
        self._shown = {}

    def skip(self, entry):
        every = entry.get("every")
        if not every:
            return False
        key, now = (entry["title"], entry["desc"]), time.monotonic()
        if key in self._shown and now - self._shown[key] < every:
            return True
        self._shown[key] = now
        return False


def startedByLauncher():
    return bool(os.environ.get("FUZZY_RUN_STATE_FILE"))


def detailsPlace():
    """Where the user finds the technical details. The launcher shows them itself and opens no terminal."""
    return "the launcher's log" if startedByLauncher() else "the terminal"
