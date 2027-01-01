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
    ("place not reached", "could not return to"),
    ("hive not found", "could not find hive prompts"),
    ("respawn not seen", "unable to detect that player respawned"),
    ("hive not claimed", "failed to claim hive"),
    ("planter not found", "unable to find planter"),
    ("planter not found", "still not found in inventory"),
    ("missed the field", "not in a field, couldn't place"),
    ("planter not placed", r"couldn't find .+ in inventory"),
    ("planter not confirmed", r"couldn't confirm .+ was (placed|harvested)"),
    ("place not reached", "failed to reach"),
    ("place not reached", "could not reach"),
)


def failureName(message):
    message = message.lower()
    return next((name for name, text in FAILURES if re.search(text, message)), None)


def folder():
    return os.path.join(getLogDir(), "failures")


def saved():
    """The files of the recordings, oldest first."""
    try:
        return [os.path.join(folder(), name) for name in sorted(os.listdir(folder())) if name.endswith((".jpg", ".txt"))]
    except OSError:
        return []


def forExport():
    """The newest recordings that fit in an Export Debug zip."""
    files, size = [], 0
    for path in reversed(saved()):
        try:
            size += os.path.getsize(path)
        except OSError:
            continue  # a new recording replaced it
        if size > EXPORT_BYTES:
            break
        files.append(path)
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
        self._savedAt = {}
        self._failures = deque()
        self._wake = threading.Event()
        self._warned = False

    def start(self):
        keyboard.watchKeys(self.noteKey)
        self._try(appManager.robloxInFront)  # its macOS libraries can't be loaded by two threads at once
        threading.Thread(target=self._run, daemon=True, name="failure recorder").start()
        return self

    def noteKey(self, key, down):
        self.keys.append((time.monotonic(), str(key), down))

    def noteMessage(self, title, desc):
        """Called with every message of the macro. Never waits: the pictures are taken and saved on the recorder's thread."""
        now = time.monotonic()
        message = terminal.redact(re.sub(r"\s+", " ", ": ".join(part for part in (str(title or ""), str(desc or "")) if part)))
        self.messages.append((now, message))
        name = failureName(message)
        if name and now - self._savedAt.get(name, -SAME_FAILURE_SECONDS) >= SAME_FAILURE_SECONDS:
            self._savedAt[name] = now
            self._failures.append((now, name, message))
            self._wake.set()

    def _run(self):
        wait = FRAME_SECONDS
        while True:
            self._wake.wait(wait)
            self._wake.clear()
            started = time.monotonic()
            self._try(self._takeFrame)
            took = time.monotonic() - started
            wait = FRAME_SECONDS if took < SLOW_FRAME else min(took * 10, LONGEST_WAIT)
            while self._failures:
                self._try(self._save, *self._failures.popleft())

    def _try(self, action, *args):
        """The macro goes on without a recording when one can't be made."""
        try:
            action(*args)
        except Exception as error:
            if not self._warned:
                self._warned = True
                terminal.warn(f"The failure recorder had a problem: {error}")

    def _takeFrame(self):
        """Remember what the game looks like now, unless it isn't in front or taking a picture is slow here."""
        self._forget(time.monotonic() - SECONDS)
        if screenshot.usePillow or is_paused() or not (virtual_display.active() or appManager.robloxInFront()):
            return
        window = self.window
        image = np.asarray(screenshot.mssScreenshot(window.mx, window.my, window.mw, window.mh, hide_notifications=sys.platform == "darwin"))
        height = max(1, round(image.shape[0] * TILE_WIDTH / image.shape[1]))
        small = cv2.resize(image, (TILE_WIDTH, height), interpolation=cv2.INTER_AREA)
        self.frames.append((time.monotonic(), cv2.cvtColor(small, cv2.COLOR_RGB2BGR)))

    def _forget(self, before):
        for remembered in (self.frames, self.messages):
            while remembered and remembered[0][0] < before:
                remembered.popleft()
        # The press of a key that is still down stays, however long ago it was
        while self.keys and self.keys[0][0] < before:
            when, key, down = self.keys[0]
            if down and not any(other == key for _, other, _ in list(self.keys)[1:]):
                break
            self.keys.popleft()

    def _save(self, end, name, message):
        # The last frame was taken just after the message
        frames, keys, messages = list(self.frames), list(self.keys), list(self.messages)
        os.makedirs(folder(), exist_ok=True)
        path = os.path.join(folder(), f"{time.strftime('%Y-%m-%d_%H-%M-%S')} {name}")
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
                os.remove(os.path.join(folder(), name))
        # The newest stays even when the clock was set back
        recordings = sorted({os.path.splitext(file)[0] for file in saved()} - {newest})
        while len(recordings) >= KEEP:
            names = [os.path.basename(recording).split(" ", 1)[-1] for recording in recordings]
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
