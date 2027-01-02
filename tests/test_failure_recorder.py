import ast
import base64
import io
import os
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image

import modules.controls.keyboard as keyboard
import modules.logging.failure_recorder as failure_recorder
import modules.logging.log as logModule
import modules.macro.core as core
from modules.logging.failure_recorder import FailureRecorder

WINDOW = SimpleNamespace(mx=0, my=0, mw=1440, mh=900)


@pytest.fixture
def recorder(monkeypatch, tmp_path):
    monkeypatch.setattr(failure_recorder, "getLogDir", lambda: str(tmp_path))
    monkeypatch.setattr(failure_recorder.screenshot, "usePillow", False)
    monkeypatch.setattr(failure_recorder.screenshot, "mssScreenshot", lambda *args, **kwargs: Image.new("RGB", (1440, 900), (200, 30, 30)))
    monkeypatch.setattr(failure_recorder.appManager, "robloxInFront", lambda: True)
    monkeypatch.setattr(failure_recorder, "is_paused", lambda: False)
    rec = FailureRecorder(WINDOW)
    yield rec
    rec.stop()


def save(recorder):
    while recorder._failures:
        recorder._save(*recorder._failures.popleft())


@pytest.mark.parametrize("message, name", [
    ("Failed to land in field", "missed the field"),
    ("Can't find hive, resetting", "hive not found"),
    ("Notice: Could not find cannon (attempt 1/3)", "cannon not found"),
    ("Stuck for 4.1s on the way to Rose, resetting", "stuck"),
    ("Player Died", "died"),
    ("Couldn't find Heat-Treated in inventory, retrying", "planter not placed"),
    ("Couldn't confirm Heat-Treated was placed", "planter not confirmed"),
    ("Died to Coconut Crab", "died"),
    ("Died fighting the Vicious Bee", "died"),
    ("Failed to reach Blender", "place not reached"),
    ("Couldn't confirm Heat-Treated was harvested", "planter not confirmed"),
    ("Sticker Printer: couldn't confirm the question, answered No and left it on", None),
    ("Sticker Stack: couldn't confirm the question, answered No and left it on", None),
    ("Not in a field, couldn't place Heat-Treated", "missed the field"),
    ("Planter Paper still not found in inventory after 3 attempts. Keeping planter state and retrying later.", "planter not found"),
    ("Couldn't find the quest", None),
    ("Spawn detection found no claimable hive", "hive not claimed"),
    ("Died soon after arriving: no quest gathering in Rose for 10 minutes", "died"),
    ("Roblox was not in front, so Petal could not be placed", "planter not placed"),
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
    assert len(recorder.frames) == len(recorder.messages) == 31
    assert len(recorder.keys) == 31 and heldAt(recorder, now[0]) == ["w"]


def heldAt(recorder, moment):
    return failure_recorder.heldKeys(list(recorder.keys), moment)


def test_a_key_held_for_longer_than_a_recording_is_still_shown(recorder, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(failure_recorder, "time", SimpleNamespace(monotonic=lambda: now[0], strftime=time.strftime))
    recorder.noteKey("e", True)
    recorder.noteKey("e", False)
    recorder.noteKey("w", True)
    now[0] += 60
    recorder._takeFrame()
    assert list(recorder.keys) == [(100.0, "w", True)]
    recorder.noteKey("w", False)
    now[0] += 60
    recorder._takeFrame()
    assert not recorder.keys


def test_links_are_not_saved(recorder):
    recorder.noteMessage("", "Failed to reach https://discord.com/api/webhooks/123/secret")
    save(recorder)
    assert "secret" not in open(failure_recorder.saved()[0], encoding="utf-8").read()


def test_every_started_macro_records():
    source = Path(core.__file__).read_text(encoding="utf-8")
    start = next(node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef) and node.name == "start")
    line = next(node for node in start.body if "FailureRecorder" in ast.dump(node))
    rejoin = next(node for node in start.body if "attr='rejoin'" in ast.dump(node))
    assert line.lineno < rejoin.lineno  # so a failure to join is recorded too
    macro = SimpleNamespace(robloxWindow=WINDOW, setdat={}, logger=SimpleNamespace(failureRecorder=None))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(FailureRecorder, "start", lambda self: ("started", self.window))
        exec(compile(ast.Module([line], []), "core", "exec"), {"self": macro, "FailureRecorder": core.FailureRecorder})
    assert macro.logger.failureRecorder == ("started", WINDOW)


def test_export_debug_includes_the_recordings(recorder, monkeypatch):
    import gui
    monkeypatch.setattr(gui.settingsManager, "exportProfile", lambda name: (True, "{}", "profile.json"))
    monkeypatch.setattr(gui.diagnostics, "savedReport", lambda: "")
    recorder._takeFrame()
    recorder.noteMessage("", "Player died")
    save(recorder)
    done, content, _ = gui.exportDebugZip("a")
    assert done is True
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(content))) as archive:
        kept = sorted(name for name in archive.namelist() if name.startswith("failures/"))
        assert [name.rsplit(" ", 1)[1] for name in kept] == ["died.jpg", "died.txt"]
        assert archive.read(kept[1]).startswith(b"Player died")


def test_export_debug_says_what_the_ai_runs_on(recorder, monkeypatch):
    import gui
    from modules.screen import desktop_duplication
    monkeypatch.setattr(gui.settingsManager, "exportProfile", lambda name: (True, "{}", "profile.json"))
    monkeypatch.setattr(gui.diagnostics, "savedReport", lambda: "")
    monkeypatch.setattr(gui.terminal_log, "read", lambda limit: "model.onnx runs on the CPU")
    monkeypatch.setattr(desktop_duplication, "graphics_cards", lambda: ["Card A", "Card B"])
    monkeypatch.setattr(gui.sys, "platform", "win32")
    done, content, _ = gui.exportDebugZip("a")
    assert done is True
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(content))) as archive:
        assert archive.read("terminal.log") == b"model.onnx runs on the CPU"
        assert b"graphics_cards=Card A, Card B\n" in archive.read("system_info.txt")


def test_export_debug_hides_the_stream_link_and_says_when_there_is_no_terminal_log(recorder, monkeypatch):
    import gui
    monkeypatch.setattr(gui.settingsManager, "exportProfile", lambda name: (True, "{}", "profile.json"))
    monkeypatch.setattr(gui.diagnostics, "savedReport", lambda: "")
    monkeypatch.setattr(gui.terminal_log, "read", lambda limit: "")
    monkeypatch.setattr(gui, "_recent_logs", [
        {"title": "Stream Started", "desc": "Stream URL: https://some-words.trycloudflare.com/?k=abc123"}])
    done, content, _ = gui.exportDebugZip("a")
    assert done is True
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(content))) as archive:
        logs = archive.read("logs.txt")
        assert b"Stream Started" in logs
        assert b"some-words" not in logs and b"abc123" not in logs
        assert b"not saved" in archive.read("terminal.log")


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
    recorder._takeFrame()
    for _ in range(3):
        recorder.noteMessage("", "Could not find cannon (attempt 1/3)")
    assert len(recorder._failures) == 1
    save(recorder)
    names = [os.path.basename(path) for path in failure_recorder.saved()]
    assert len(names) == 20 and names[0].startswith("2026-01-13") and names[-1].endswith("cannon not found.txt")


def test_the_export_stays_small_enough_to_send(recorder, monkeypatch, tmp_path):
    folder = tmp_path / "failures"
    folder.mkdir()
    for hour in range(4):
        (folder / f"2026-01-10_{hour:02}-00-00 died.jpg").write_bytes(b"0" * 100)
    monkeypatch.setattr(failure_recorder, "EXPORT_BYTES", 250)
    assert [os.path.basename(path)[11:13] for path in failure_recorder.forExport()] == ["03", "02"]
    gone = failure_recorder.saved() + [str(folder / "2026-01-11_00-00-00 died.jpg")]
    monkeypatch.setattr(failure_recorder, "saved", lambda: gone)
    assert len(failure_recorder.forExport()) == 2  # one that is gone doesn't stop the export


def test_the_recording_just_saved_stays_when_the_clock_was_set_back(recorder, monkeypatch, tmp_path):
    folder = tmp_path / "failures"
    folder.mkdir()
    for hour in range(10):
        (folder / f"2099-01-10_{hour:02}-00-00 died.txt").write_text("old")
    (folder / "2099-01-10_00-00-00 died.jpg.part").write_text("half")
    def locked(path):
        if path.endswith(".txt"):
            raise PermissionError(path)  # open in another program
    remove = os.remove
    with monkeypatch.context() as patch:
        patch.setattr(failure_recorder.os, "remove", lambda path: locked(path) or remove(path))
        recorder.noteMessage("", "Player died")
        save(recorder)
    assert len(failure_recorder.saved()) == 11 and not list(folder.glob("*.part"))
    recorder._savedAt.clear()
    recorder.noteMessage("", "Failed to land in field")
    save(recorder)
    names = [os.path.basename(path) for path in failure_recorder.saved()]
    assert len(names) == 10 and any(name.endswith("missed the field.txt") for name in names)


def test_a_night_of_deaths_leaves_the_other_failures(recorder, monkeypatch, tmp_path):
    folder = tmp_path / "log files" / "failures"  # the folder's name can have spaces
    folder.mkdir(parents=True)
    monkeypatch.setattr(failure_recorder, "getLogDir", lambda: str(folder.parent))
    for hour, name in enumerate(["hive not found", *["died"] * 9]):
        for end in ("jpg", "txt"):
            (folder / f"2026-01-10_{hour:02}-00-00 {name}.{end}").write_text("old")
    recorder.noteMessage("", "Player died")
    save(recorder)
    names = [os.path.basename(path) for path in failure_recorder.saved() if path.endswith(".txt")]
    assert len(names) == 10 and names[0].endswith("hive not found.txt") and names[1].startswith("2026-01-10_02")


def test_the_macros_messages_reach_a_running_recorder(recorder, monkeypatch):
    monkeypatch.setattr(failure_recorder.keyboard, "watchKeys", lambda note: None)
    monkeypatch.setattr(failure_recorder, "FRAME_SECONDS", 0.01)
    logger = logModule.log(SimpleNamespace(put=lambda entry: None), False, "", False)
    logger.webhook("", "Player died", "red")  # not started yet
    logger.failureRecorder = recorder.start()
    deadline = time.monotonic() + 5
    while not recorder.frames and time.monotonic() < deadline:
        time.sleep(0.005)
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


def test_events_after_a_failure_are_excluded(recorder, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(failure_recorder, "time", SimpleNamespace(monotonic=lambda: now[0], strftime=time.strftime, time=time.time))
    recorder.noteKey("w", True)
    recorder._takeFrame()
    now[0] = 101.0
    recorder.noteMessage("", "Player died")
    # Later events arrive before _save runs
    now[0] = 102.0
    recorder.noteKey("w", False)
    recorder.noteKey("d", True)
    recorder.noteMessage("", "After failure")
    recorder._takeFrame()
    save(recorder)
    text = next(p for p in failure_recorder.saved() if p.endswith(".txt"))
    content = open(text, encoding="utf-8").read()
    assert "After failure" not in content
    assert "key d" not in content
    assert "key w still held" in content
    assert "+" not in content.split("Seconds before the failure:", 1)[1]


def test_blocked_capture_does_not_stall_saving(recorder, monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(failure_recorder.screenshot, "mssScreenshot", lambda *args, **kwargs: gate.wait(5) or Image.new("RGB", (1440, 900)))
    monkeypatch.setattr(failure_recorder.keyboard, "watchKeys", lambda note: None)
    recorder.start()
    recorder.noteMessage("", "Player died")
    deadline = time.monotonic() + 2
    while not failure_recorder.saved() and time.monotonic() < deadline:
        time.sleep(0.01)
    gate.set()
    assert any(p.endswith(".txt") for p in failure_recorder.saved())


def test_for_export_keeps_recording_pairs_whole_and_newest_first_even_after_clock_jump(recorder, monkeypatch, tmp_path):
    folder = tmp_path / "failures"
    folder.mkdir()
    # Legacy recording with a far-future timestamp
    (folder / "2099-01-10_00-00-00 died.txt").write_bytes(b"a" * 100)
    (folder / "2099-01-10_00-00-00 died.jpg").write_bytes(b"b" * 100)
    # Save a newer recording (gets sequence prefix 000001)
    recorder._takeFrame()
    recorder.noteMessage("", "Failed to land in field")
    save(recorder)
    new_files = [p for p in failure_recorder.saved() if "missed the field" in p]
    pair_size = sum(os.path.getsize(p) for p in new_files)
    # Budget fits the new pair + only half of the older pair -> older pair must not be split
    monkeypatch.setattr(failure_recorder, "EXPORT_BYTES", pair_size + 150)
    exported = failure_recorder.forExport()
    assert sorted(exported) == sorted(new_files)


def test_uninitialized_window_bounds_do_not_capture_desktop(recorder, monkeypatch):
    recorder.window = SimpleNamespace(mx=0, my=0, mw=1440, mh=900, boundsReady=False)
    recorder._takeFrame()
    assert not recorder.frames
    recorder.window.boundsReady = True
    recorder._takeFrame()
    assert len(recorder.frames) == 1


def test_unsent_keys_are_not_recorded(monkeypatch):
    noted = []
    fake = SimpleNamespace(
        keyDown=lambda key, **kwargs: False if key == "w" else True,
        keyUp=lambda key, **kwargs: True,
        press=lambda key, **kwargs: None,
    )
    monkeypatch.setattr(keyboard, "keys", fake)
    monkeypatch.setattr(keyboard.sys, "platform", "darwin")
    keyboard.watchKeys(lambda key, down: noted.append((key, down)))
    assert fake.keyDown("w") is False
    assert fake.keyDown("a") is True
    assert fake.press("e") is None
    assert noted == [("a", True), ("e", True), ("e", False)]


def test_cooldown_persists_across_restarts(recorder):
    recorder.noteMessage("", "Player died")
    save(recorder)
    restarted = FailureRecorder(WINDOW)
    restarted.noteMessage("", "Player died")
    assert not restarted._failures


def test_forget_evicts_expired_keys_behind_a_held_key_and_keeps_cross_boundary_press(recorder, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(failure_recorder, "time", SimpleNamespace(monotonic=lambda: now[0], strftime=time.strftime, time=time.time))
    recorder.noteKey("w", True)   # held the whole time
    now[0] = 101.0
    recorder.noteKey("e", True)   # expired before window
    now[0] = 102.0
    recorder.noteKey("e", False)
    now[0] = 105.0
    recorder.noteKey("a", True)   # pressed before window, released inside window
    now[0] = 140.0
    recorder.noteKey("a", False)
    now[0] = 160.0  # before = 130.0
    recorder._takeFrame()
    assert list(recorder.keys) == [(100.0, "w", True), (105.0, "a", True), (140.0, "a", False)]


def test_watch_keys_does_not_stack_wrappers_on_repeated_calls(monkeypatch):
    noted = []
    fake = SimpleNamespace(keyDown=lambda key, **kwargs: True, keyUp=lambda key, **kwargs: True, press=lambda key, **kwargs: None)
    monkeypatch.setattr(keyboard, "keys", fake)
    monkeypatch.setattr(keyboard.sys, "platform", "darwin")
    keyboard.watchKeys(lambda key, down: noted.append(("first", key, down)))
    keyboard.watchKeys(lambda key, down: noted.append(("second", key, down)))
    fake.keyDown("w")
    assert noted == [("second", "w", True)]
