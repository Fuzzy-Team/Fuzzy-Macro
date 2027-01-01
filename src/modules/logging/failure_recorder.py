"""Keeps the last seconds of play in memory, and saves them when the macro reports that something went wrong.

A saved recording is a sheet of small game pictures and a text file with the keys and messages of the same
seconds. Both stay on this computer until the user makes an Export Debug zip, which includes them.
"""
import os
import re
import sys
import threading
import time
from collections import deque

import cv2
import numpy as np

import modules.screen.screenshot as screenshot
from modules.controls import keyboard
from modules.controls.sleep import is_paused
from modules.logging import app_log, terminal
from modules.logging.log import getLogDir
from modules.misc import appManager
from modules.screen import virtual_display

SECONDS = 30  # how far back a recording goes
FRAME_SECONDS = 1
SLOW_FRAME = 0.3  # a capture that takes longer is followed by a longer wait
LONGEST_WAIT = 5
SAME_FAILURE_SECONDS = 300  # a failure that keeps repeating must not push the others out
KEEP = 10
EXPORT_BYTES = 8_000_000  # Discord takes files of up to 10 MB
TILE_WIDTH = 480
COLUMNS = 6
LABEL_HEIGHT = 24

# What the macro says when it is lost or stuck. The name is used for the files, the text is a regular expression.
FAILURES = (
    ("missed the field", "failed to land"),
    ("hive not found", "can't find hive"),
    ("cannon not found", "could not find cannon"),
    ("stuck", "stuck for"),
    ("died", "player died"),
    ("died", "died to"),
    ("died", "died fighting"),
    ("died", "died soon after"),
    ("place not reached", "could not return to"),
    ("hive not found", "could not find hive prompts"),
    ("respawn not seen", "unable to detect that player respawned"),
    ("hive not claimed", "failed to claim hive"),
    ("hive not claimed", "no claimable hive"),
    ("planter not found", "unable to find planter"),
    ("planter not found", "still not found in inventory"),
    ("missed the field", "not in a field, couldn't place"),
    ("planter not placed", r"couldn't find .+ in inventory"),
    ("planter not placed", "could not be placed"),
    ("planter not confirmed", r"couldn't confirm .+ was (placed|harvested)"),
    ("place not reached", "failed to reach"),
    ("place not reached", "could not reach"),
)

_SEQ_RE = re.compile(r"^(\d+) ")
_STEM_RE = re.compile(r"^(?:\d+ )?\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2} (.+)$")


def _seq(filename):
    match = _SEQ_RE.match(filename)
    return int(match.group(1)) if match else 0


def _recordingName(stem):
    match = _STEM_RE.match(stem)
    return match.group(1) if match else stem.split(" ", 1)[-1]


def failureName(message):
    message = message.lower()
    return next((name for name, text in FAILURES if re.search(text, message)), None)


def folder():
    return os.path.join(getLogDir(), "failures")


def saved():
    """The files of the recordings, oldest first (by save order, not just wall-clock time)."""
    try:
        names = [name for name in os.listdir(folder()) if name.endswith((".jpg", ".txt"))]
    except OSError:
        return []
    names.sort(key=lambda name: (_seq(name), name))
    return [os.path.join(folder(), name) for name in names]


def forExport():
    """The newest complete recordings that fit in an Export Debug zip."""
    recordings, byStem = [], {}
    for path in saved():
        stem = os.path.splitext(path)[0]
        if stem not in byStem:
            byStem[stem] = []
            recordings.append(byStem[stem])
        byStem[stem].append(path)
    files, size = [], 0
    for group in reversed(recordings):
        try:
            groupSize = sum(os.path.getsize(path) for path in group)
        except OSError:
            continue  # a new recording replaced it
        if size + groupSize > EXPORT_BYTES:
            break
        size += groupSize
        files.extend(group)
    return files


def heldKeys(keys, moment):
    """The keys that were down at this moment."""
    held = []
    for when, key, down in keys:
        if when > moment:
            break
        if key in held:
            held.remove(key)
        if down:
            held.append(key)
    return held


def contactSheet(frames, keys, end):
    """All frames in one picture, each with its time before the failure and the keys held then."""
    height = max(frame.shape[0] for _, frame in frames) + LABEL_HEIGHT
    rows = -(-len(frames) // COLUMNS)
    sheet = np.zeros((rows * height, min(len(frames), COLUMNS) * TILE_WIDTH, 3), np.uint8)
    for index, (when, frame) in enumerate(frames):
        top, left = index // COLUMNS * height, index % COLUMNS * TILE_WIDTH
        label = " ".join([f"{when - end:.1f} s"] + heldKeys(keys, when))
        cv2.putText(sheet, label, (left + 6, top + 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        sheet[top + LABEL_HEIGHT:top + LABEL_HEIGHT + frame.shape[0], left:left + TILE_WIDTH] = frame
    return sheet


def describe(message, keys, messages, end):
    """The text file: what went wrong, then every key and message with its time before the failure."""
    lines = []
    for index, (when, key, down) in enumerate(keys):
        if down:
            up = next((later for later, other, pressed in keys[index + 1:] if other == key and not pressed), None)
            lines.append((when, f"key {key} " + ("still held" if up is None else f"held for {up - when:.2f} s")))
    lines += [(when, text) for when, text in messages]
    lines.sort(key=lambda line: line[0])
    return "\n".join([message, time.strftime("%Y-%m-%d %H:%M:%S"), "", "Seconds before the failure:"]
                     + [f"{when - end:7.2f}  {text}" for when, text in lines]) + "\n"


class FailureRecorder:
    def __init__(self, window):
        self.window = window
        self.frames = deque()
        # Only the recorder's thread forgets old ones, and a capture that hangs stops it
        self.keys = deque(maxlen=5000)
        self.messages = deque(maxlen=5000)
        self._lock = threading.Lock()
        self._savedAt = self._loadCooldowns()
        self._failures = deque()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._warned = False

    @staticmethod
    def _loadCooldowns():
        nowWall, nowMono = time.time(), time.monotonic()
        savedAt = {}
        for path in saved():
            if not path.endswith(".txt"):
                continue
            try:
                age = nowWall - os.path.getmtime(path)
            except OSError:
                continue
            if 0 <= age < SAME_FAILURE_SECONDS:
                name = _recordingName(os.path.splitext(os.path.basename(path))[0])
                when = nowMono - age
                if name not in savedAt or when > savedAt[name]:
                    savedAt[name] = when
        return savedAt

    def start(self):
        keyboard.watchKeys(self.noteKey)
        self._try(appManager.robloxInFront)  # its macOS libraries can't be loaded by two threads at once
        threading.Thread(target=self._captureLoop, daemon=True, name="failure recorder capture").start()
        threading.Thread(target=self._saveLoop, daemon=True, name="failure recorder save").start()
        return self

    def stop(self):
        self._stop.set()
        self._wake.set()

    def noteKey(self, key, down):
        with self._lock:
            self.keys.append((time.monotonic(), str(key), down))

    def noteMessage(self, title, desc):
        """Called with every message of the macro. Never waits: the pictures are taken and saved on background threads."""
        now = time.monotonic()
        message = terminal.redact(re.sub(r"\s+", " ", ": ".join(part for part in (str(title or ""), str(desc or "")) if part)))
        name = failureName(message)
        wake = False
        with self._lock:
            self.messages.append((now, message))
            if name and now - self._savedAt.get(name, -SAME_FAILURE_SECONDS) >= SAME_FAILURE_SECONDS:
                self._savedAt[name] = now
                self._failures.append((now, name, message, list(self.frames), list(self.keys), list(self.messages)))
                wake = True
        if wake:
            self._wake.set()

    def _captureLoop(self):
        while not self._stop.is_set():
            started = time.monotonic()
            self._try(self._takeFrame)
            took = time.monotonic() - started
            wait = FRAME_SECONDS if took < SLOW_FRAME else min(took * 10, LONGEST_WAIT)
            self._stop.wait(wait)

    def _saveLoop(self):
        while True:
            self._wake.wait()
            self._wake.clear()
            while True:
                with self._lock:
                    if not self._failures:
                        break
                    failure = self._failures.popleft()
                self._try(self._save, *failure)
            if self._stop.is_set():
                break

    def _try(self, action, *args):
        """The macro goes on without a recording when one can't be made."""
        try:
            action(*args)
        except Exception as error:
            with self._lock:
                first = not self._warned
                self._warned = True
            if first:
                terminal.warn(f"The failure recorder had a problem: {error}")

    def _takeFrame(self):
        """Remember what the game looks like now, unless it isn't in front, bounds aren't ready, or capture is slow."""
        self._forget(time.monotonic() - SECONDS)
        window = self.window
        if (
            screenshot.usePillow
            or is_paused()
            or not getattr(window, "boundsReady", True)
            or not (virtual_display.active() or appManager.robloxInFront())
        ):
            return
        mx, my, mw, mh = getattr(window, "bounds", (window.mx, window.my, window.mw, window.mh))
        if mw <= 0 or mh <= 0:
            return
        image = np.asarray(screenshot.mssScreenshot(mx, my, mw, mh, hide_notifications=sys.platform == "darwin"))
        height = max(1, round(image.shape[0] * TILE_WIDTH / image.shape[1]))
        small = cv2.resize(image, (TILE_WIDTH, height), interpolation=cv2.INTER_AREA)
        bgr = cv2.cvtColor(small, cv2.COLOR_RGB2BGR)
        with self._lock:
            self.frames.append((time.monotonic(), bgr))

    def _forget(self, before):
        with self._lock:
            for remembered in (self.frames, self.messages):
                while remembered and remembered[0][0] < before:
                    remembered.popleft()
            # Keep every event in the window plus the latest down-press before it for any key held into the window
            if self.keys and self.keys[0][0] < before:
                lastBefore = {}
                inWindow = []
                firstAtBefore = set()
                for entry in self.keys:
                    when, key, down = entry
                    if when < before:
                        lastBefore[key] = entry
                    else:
                        if when == before and down:
                            firstAtBefore.add(key)
                        inWindow.append(entry)
                carry = [entry for key, entry in lastBefore.items() if entry[2] and key not in firstAtBefore]
                carry.sort(key=lambda entry: entry[0])
                self.keys = deque(carry + inWindow, maxlen=self.keys.maxlen)

    def _save(self, end, name, message, frames=None, keys=None, messages=None):
        if frames is None or keys is None or messages is None:
            with self._lock:
                frames = [item for item in self.frames if item[0] <= end] if frames is None else frames
                keys = [item for item in self.keys if item[0] <= end] if keys is None else keys
                messages = [item for item in self.messages if item[0] <= end] if messages is None else messages
        os.makedirs(folder(), exist_ok=True)
        nextSeq = max((_seq(existing) for existing in os.listdir(folder())), default=0) + 1
        path = os.path.join(folder(), f"{nextSeq:06d} {time.strftime('%Y-%m-%d_%H-%M-%S')} {name}")
        self._write(path + ".txt", describe(message, keys, messages, end).encode("utf-8"))
        if frames:
            _, picture = cv2.imencode(".jpg", contactSheet(frames, keys, end), [cv2.IMWRITE_JPEG_QUALITY, 80])
            self._write(path + ".jpg", picture.tobytes())
        self._removeOld(path)
        app_log.tell("Failure Recorder", f"Saved the last {SECONDS} seconds{'' if frames else ' without pictures'}. "
                                         "Config > Updates & Support > Export Debug includes it")

    @staticmethod
    def _removeOld(newest):
        """Of the failure that was saved most often the oldest goes first, so a night of deaths leaves the others."""
        for name in os.listdir(folder()):
            if name.endswith(".part"):  # a Stop came while it was written
                try:
                    os.remove(os.path.join(folder(), name))
                except OSError:
                    pass
        # The newest stays even when the clock was set back
        recordings, seen = [], set()
        for file in saved():
            stem = os.path.splitext(file)[0]
            if stem != newest and stem not in seen:
                seen.add(stem)
                recordings.append(stem)
        while len(recordings) >= KEEP:
            names = [_recordingName(os.path.basename(recording)) for recording in recordings]
            oldest = recordings.pop(names.index(max(names, key=names.count)))
            for end in (".jpg", ".txt"):
                try:
                    os.remove(oldest + end)
                except OSError:
                    pass  # not there, or open in another program. The next recording tries again

    @staticmethod
    def _write(path, content):
        """An export or a Stop in between must not leave half a file."""
        with open(path + ".part", "wb") as file:
            file.write(content)
        os.replace(path + ".part", path)
