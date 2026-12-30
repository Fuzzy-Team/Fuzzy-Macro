"""Follow a join in the log Roblox writes, which knows about a full server or a finished join before the screen shows it.

Everything here is read only, and the log holds sign-in tickets, so none of its text is kept or shown.
A missing log or changed wording reports nothing, and the rejoin goes by the screen alone.
"""

import glob
import os
import re
import sys
import threading
import time

# A server that is full because of the player's own old connection lets them in within a few seconds.
QUEUE_WAIT_SECS = 5
# Only the newest logs can belong to a Roblox that is still open.
NEWEST_LOGS = 4

_REQUEST = re.compile(r"GameJoinUtil::joinGamePost\w+")
_PLACE = re.compile(r'"placeId":\s*(\d+)')
_ANSWER = re.compile(r'"jobId":[^,]*,"status":(\d+)')
_POSITION = re.compile(r'"queuePosition":(\d+)')
_JOINED = "[FLog::Network] Replicator created for player"
_LEFT = ("[FLog::Network] Disconnect reason received", "[FLog::Network] Connection lost",
         "[FLog::Network] Time to disconnect replication data", "[FLog::SingleSurfaceApp] leaveUGCGameInternal")
_QUEUED = "22"


def _log_folders():
    if sys.platform == "darwin":
        return [os.path.expanduser("~/Library/Logs/Roblox")]
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        local = os.environ["LOCALAPPDATA"]
        # the Microsoft Store version can keep its own copy inside its package folder
        return [os.path.join(local, "Roblox", "logs")] + glob.glob(
            os.path.join(glob.escape(local), "Packages", "ROBLOXCORPORATION.ROBLOX_*", "LocalState", "logs"))
    return []


def _started(path):
    """The start time in a log's name, which is the only part that sorts across Roblox versions."""
    match = re.search(r"_(\d{8}T\d{6})Z_Player_", os.path.basename(path))
    return match.group(1) if match else ""


class JoinLog:
    """What Roblox's log says about the join opened after this was made. Safe to read from two threads."""

    def __init__(self, placeId, folders=None):
        self.placeId = str(placeId)
        self.folders = _log_folders() if folders is None else folders
        self.inGame = False
        self.queuePosition = ""
        self._queuedSince = None
        self._source = None # the log with the newest request for this place, the only one that tells about the join
        self._lock = threading.Lock()
        self._partial = {}
        # what is already written belongs to earlier joins
        self._old = set(self._logs())
        self._offsets = {}
        for path in self._newest(self._old):
            try:
                self._offsets[path] = os.path.getsize(path)
            except OSError:
                pass

    def _logs(self):
        return [path for folder in self.folders for path in glob.glob(os.path.join(glob.escape(folder), "*_Player_*.log"))
                if "CrashHandler" not in os.path.basename(path)]

    @staticmethod
    def _newest(paths):
        return sorted(paths, key=_started)[-NEWEST_LOGS:]

    def queued(self):
        """True once the server has kept the player in its queue for a few seconds."""
        since = self._queuedSince
        return since is not None and time.monotonic() - since >= QUEUE_WAIT_SECS

    def read(self):
        with self._lock:
            paths = self._newest(self._logs())
            if self._source not in paths:
                self._forget()
            for path in paths:
                if path in self._old and path not in self._offsets:
                    continue
                offset = self._offsets.get(path, 0)
                try:
                    with open(path, "rb") as f:
                        f.seek(offset)
                        data = f.read()
                except OSError:
                    if path == self._source:
                        self._forget()
                    continue
                self._offsets[path] = offset + len(data)
                lines = (self._partial.get(path, b"") + data).split(b"\n")
                self._partial[path] = lines.pop()
                for line in lines:
                    self._readLine(path, line.decode("utf-8", "replace"))

    def _forget(self):
        self.inGame = False
        self._queuedSince = None

    def _readLine(self, path, line):
        if _REQUEST.search(line):
            place = _PLACE.search(line)
            if place and place.group(1) == self.placeId:
                self._forget()
                self._source = path
            elif path == self._source:
                self._forget()
                self._source = None
        elif path != self._source:
            return
        elif any(left in line for left in _LEFT):
            self._forget()
        elif _JOINED in line:
            self.inGame = True
            self._queuedSince = None
        else:
            answer = _ANSWER.search(line)
            if not answer:
                return
            if answer.group(1) != _QUEUED:
                self._queuedSince = None
                return
            position = _POSITION.search(line)
            self.queuePosition = position.group(1) if position and position.group(1) != "0" else ""
            if self._queuedSince is None:
                self._queuedSince = time.monotonic()
