import os
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image

import modules.controls.keyboard as keyboard
import modules.logging.failure_recorder as failure_recorder
import modules.logging.log as logModule
from modules.logging.failure_recorder import FailureRecorder

WINDOW = SimpleNamespace(mx=0, my=0, mw=1440, mh=900)


@pytest.fixture
def recorder(monkeypatch, tmp_path):
    monkeypatch.setattr(failure_recorder, "getLogDir", lambda: str(tmp_path))
    monkeypatch.setattr(failure_recorder.screenshot, "usePillow", False)
    monkeypatch.setattr(failure_recorder.screenshot, "mssScreenshot", lambda *args, **kwargs: Image.new("RGB", (1440, 900), (200, 30, 30)))
    monkeypatch.setattr(failure_recorder.appManager, "robloxInFront", lambda: True)
    monkeypatch.setattr(failure_recorder, "is_paused", lambda: False)
    return FailureRecorder(WINDOW)


def save(recorder):
    while recorder._failures:
        recorder._save(*recorder._failures.popleft())


@pytest.mark.parametrize("message, name", [
    ("Failed to land in field", "missed the field"),
    ("Can't find hive, resetting", "hive not found"),
    ("Notice: Could not find cannon (attempt 1/3)", "cannon not found"),
    ("Stuck for 4.1s on the way to Rose, resetting", "stuck"),
    ("Player Died", "died"),
    ("Failed to reach Blender", "place not reached"),
    ("Gathering: Pine Tree", None),
])
def test_only_failures_are_recorded(message, name):
    assert failure_recorder.failureName(message) == name


def test_a_failure_saves_the_pictures_keys_and_messages_before_it(recorder):
    recorder.noteMessage("Travelling", "Pine Tree")
    recorder.noteKey("w", True)
    for _ in range(8):
        recorder._takeFrame()
    recorder.noteKey("w", False)
    recorder.noteKey("a", True)
    recorder._takeFrame()
    recorder.noteMessage("", "Failed to land in field")
    save(recorder)
    text, picture = [next(path for path in failure_recorder.saved() if path.endswith(end)) for end in (".txt", ".jpg")]
    lines = open(text, encoding="utf-8").read().splitlines()
    assert lines[0] == "Failed to land in field"
    assert [line.split("  ")[-1].split(" for ")[0] for line in lines[4:]] == ["Travelling: Pine Tree", "key w held", "key a still held", "Failed to land in field"]
    sheet = cv2.imread(picture)
    assert sheet.shape == (2 * 324, 6 * 480, 3)
    assert abs(sheet[200, 200].astype(int) - (30, 30, 200)).max() < 12  # the colors aren't swapped
    assert sheet[400, 6 * 480 - 100].max() < 12  # nothing in the unused places


def test_the_label_names_the_keys_held_at_that_moment():
    keys = [(1, "w", True), (2, "a", True), (3, "w", False), (5, "a", False)]
    assert [failure_recorder.heldKeys(keys, moment) for moment in (0, 1.5, 2.5, 4, 6)] == [[], ["w"], ["w", "a"], ["a"], []]


def test_only_the_last_seconds_are_kept(recorder, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(failure_recorder, "time", SimpleNamespace(monotonic=lambda: now[0], strftime=time.strftime))
    for _ in range(90):
        recorder.noteKey("w", True)
        recorder.noteMessage("", "Gathering")
        recorder._takeFrame()
        now[0] += 1
    assert all(len(remembered) == 31 for remembered in (recorder.frames, recorder.keys, recorder.messages))


@pytest.mark.parametrize("change", ["other window", "paused", "slow capture"])
def test_no_picture_is_taken(recorder, monkeypatch, change):
    if change == "other window":
        monkeypatch.setattr(failure_recorder.appManager, "robloxInFront", lambda: False)
    elif change == "paused":
        monkeypatch.setattr(failure_recorder, "is_paused", lambda: True)
    else:
        monkeypatch.setattr(failure_recorder.screenshot, "usePillow", True)
    recorder._takeFrame()
    assert not recorder.frames
    recorder.noteMessage("", "Player died")
    save(recorder)
    assert [os.path.splitext(path)[1] for path in failure_recorder.saved()] == [".txt"]


def test_a_repeating_failure_is_saved_once_and_old_recordings_go(recorder, monkeypatch, tmp_path):
    folder = tmp_path / "failures"
    folder.mkdir()
    for day in range(10, 22):
        for end in ("jpg", "txt"):
            (folder / f"2026-01-{day}_10-00-00 died.{end}").write_text("old")
    for _ in range(3):
        recorder.noteMessage("", "Could not find cannon (attempt 1/3)")
    recorder._takeFrame()
    assert len(recorder._failures) == 1
    save(recorder)
    names = [os.path.basename(path) for path in failure_recorder.saved()]
    assert len(names) == 20 and names[0].startswith("2026-01-13") and names[-1].endswith("cannon not found.txt")


def test_the_macros_messages_reach_a_running_recorder(recorder, monkeypatch):
    monkeypatch.setattr(failure_recorder.keyboard, "watchKeys", lambda note: None)
    monkeypatch.setattr(failure_recorder, "FRAME_SECONDS", 0.01)
    logger = logModule.log(SimpleNamespace(put=lambda entry: None), False, "", False)
    logger.webhook("", "Player died", "red")  # turned off
    logger.failureRecorder = recorder.start()
    logger.webhook("", "Failed to land in field", "red")
    deadline = time.monotonic() + 5
    while len(failure_recorder.saved()) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert [path.rsplit(" ", 1)[1] for path in failure_recorder.saved()] == ["field.jpg", "field.txt"]


def test_a_failed_capture_still_saves_the_rest(recorder, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("no picture")
    monkeypatch.setattr(failure_recorder.screenshot, "mssScreenshot", fail)
    monkeypatch.setattr(failure_recorder.keyboard, "watchKeys", lambda note: None)
    recorder.start()
    recorder.noteMessage("", "Player died")
    deadline = time.monotonic() + 5
    while not failure_recorder.saved() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert failure_recorder.saved()


def test_every_key_is_noted_and_still_sent(monkeypatch):
    sent, noted = [], []
    fake = SimpleNamespace(**{name: (lambda key, name=name, **kwargs: sent.append((name, key)) or name) for name in ("keyDown", "keyUp", "press")})
    monkeypatch.setattr(keyboard, "keys", fake)
    monkeypatch.setattr(keyboard.sys, "platform", "darwin")
    keyboard.watchKeys(lambda key, down: noted.append((key, down)))
    assert fake.keyDown("w", _pause=False) == "keyDown"
    fake.keyUp("fn")
    fake.keyUp("w")
    fake.press("e")
    assert sent == [("keyDown", "w"), ("keyUp", "fn"), ("keyUp", "w"), ("press", "e")]
    assert noted == [("w", True), ("w", False), ("e", True), ("e", False)]
