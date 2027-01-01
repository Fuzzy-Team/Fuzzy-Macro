"""Regression tests for Windows updater locks, console close cleanup, report file races and ctypes."""
import ast
import ctypes
from pathlib import Path
import subprocess
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def test_update_install_script_uses_no_window_with_new_process_group(monkeypatch, tmp_path):
    from modules.misc import update

    (tmp_path / "install_dependencies.bat").write_text("@echo off\r\n")
    calls = []

    def fake_popen(cmd, **kwargs):
        calls.append((cmd, kwargs))

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200, raising=False)
    monkeypatch.setattr(subprocess, "DETACHED_PROCESS", 0x00000008, raising=False)

    update._run_install_script(str(tmp_path))

    assert len(calls) == 1
    cmd, kwargs = calls[0]
    assert cmd == ["cmd", "/c", "install_dependencies.bat", "--no-launch"]
    assert kwargs["creationflags"] == (0x08000000 | 0x00000200)
    assert not (kwargs["creationflags"] & 0x00000008)


def test_update_copy_renames_locked_binary_on_windows(monkeypatch, tmp_path):
    from modules.misc import update

    src = tmp_path / "new.pyd"
    dst = tmp_path / "bitmap_matcher.pyd"
    src.write_bytes(b"new-binary")
    dst.write_bytes(b"old-binary")

    real_copy2 = update.shutil.copy2
    locked = {"active": True}

    def fake_copy2(s, d, *args, **kwargs):
        if d == str(dst) and locked["active"]:
            locked["active"] = False
            raise PermissionError("file mapped in memory")
        return real_copy2(s, d, *args, **kwargs)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(update.shutil, "copy2", fake_copy2)

    update._copy_update_file(str(src), str(dst))

    assert dst.read_bytes() == b"new-binary"
    assert (tmp_path / "bitmap_matcher.pyd.old").read_bytes() == b"old-binary"


def test_update_copy_fallback_name_rollback_and_non_windows(monkeypatch, tmp_path):
    import pytest
    from modules.misc import update

    src = tmp_path / "new.pyd"
    dst = tmp_path / "ext.pyd"
    stale = tmp_path / "ext.pyd.old"
    src.write_bytes(b"v2")
    dst.write_bytes(b"v1")
    stale.write_bytes(b"v0-locked")

    real_copy2 = update.shutil.copy2
    real_remove = update.os.remove

    # Fallback to unique .old.<pid>.<ns> when .old is still locked
    first = {"fail": True}
    def locked_copy(s, d, *args, **kwargs):
        if d == str(dst) and first["fail"]:
            first["fail"] = False
            raise PermissionError("mapped")
        return real_copy2(s, d, *args, **kwargs)

    def locked_remove(path):
        if path == str(stale):
            raise PermissionError("still locked")
        return real_remove(path)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(update.shutil, "copy2", locked_copy)
    monkeypatch.setattr(update.os, "remove", locked_remove)
    monkeypatch.setattr(update.time, "time_ns", lambda: 123456789)

    update._copy_update_file(str(src), str(dst))
    assert dst.read_bytes() == b"v2"
    assert (tmp_path / f"ext.pyd.old.{update.os.getpid()}.123456789").read_bytes() == b"v1"

    # Rollback restores original file if the second copy fails
    def always_fail(s, d, *args, **kwargs):
        raise PermissionError("copy failed")

    monkeypatch.setattr(update.shutil, "copy2", always_fail)
    monkeypatch.setattr(update.time, "time_ns", lambda: 987654321)
    with pytest.raises(PermissionError):
        update._copy_update_file(str(src), str(dst))
    assert dst.read_bytes() == b"v2"
    assert not (tmp_path / f"ext.pyd.old.{update.os.getpid()}.987654321").exists()

    # Non-Windows re-raises without renaming aside
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(PermissionError):
        update._copy_update_file(str(src), str(dst))
    assert dst.read_bytes() == b"v2"


def test_app_installs_and_unregisters_windows_console_close_handler(monkeypatch):
    from modules import app

    calls = []

    class FakeFn:
        argtypes = None
        restype = None

        def __call__(self, callback, add):
            calls.append((callback, add))
            return 1

    fake_kernel32 = types.SimpleNamespace(SetConsoleCtrlHandler=FakeFn())
    fake_wintypes = types.SimpleNamespace(BOOL=ctypes.c_int, DWORD=ctypes.c_uint)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, use_last_error=False: fake_kernel32, raising=False)
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", lambda *sig: (lambda fn: fn), raising=False)
    monkeypatch.setitem(sys.modules, "ctypes.wintypes", fake_wintypes)
    monkeypatch.setattr(ctypes, "wintypes", fake_wintypes, raising=False)
    monkeypatch.setattr(app, "_consoleCtrlHandler", None)
    monkeypatch.setattr(app, "_consoleCtrlKernel32", None)

    events = []
    assert app._installWindowsCloseHandler(lambda ctrl: events.append(ctrl)) is True
    first_cb = app._consoleCtrlHandler
    assert calls == [(first_cb, True)]

    assert first_cb(0) is False
    assert first_cb(1) is False
    assert first_cb(5) is False
    assert first_cb(6) is False
    assert events == []

    assert first_cb(2) is True
    assert events == [2]

    # Re-installing unregisters the previous callback first
    assert app._installWindowsCloseHandler(lambda ctrl: None) is True
    second_cb = app._consoleCtrlHandler
    assert calls == [(first_cb, True), (first_cb, False), (second_cb, True)]

    # Removing unregisters and clears module references
    app._removeWindowsCloseHandler()
    assert calls[-1] == (second_cb, False)
    assert app._consoleCtrlHandler is None
    assert app._consoleCtrlKernel32 is None


def test_hourly_and_interactive_use_retry_helpers(monkeypatch, tmp_path):
    from modules.reports import hourly, interactive

    replaced = []
    real_replace = hourly.replaceFile

    def track_replace(src, dst):
        replaced.append((src, dst))
        return real_replace(src, dst)

    monkeypatch.setattr(hourly, "replaceFile", track_replace)
    monkeypatch.setattr(hourly.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))

    report = hourly.HourlyReport()
    report.saveHourlyReportData()
    report.loadHourlyReportData()

    assert len(replaced) == 1 and replaced[0][1].endswith("hourly_report_stats.pkl")
    assert report.snapshotSavedAt > 0

    # A PermissionError that exhausts retries must not quarantine a valid report file
    real_open = open
    def deny_pkl(path, *args, **kwargs):
        if str(path).endswith("hourly_report_stats.pkl"):
            raise PermissionError("locked by writer")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", deny_pkl)
    report.loadHourlyReportData(quarantine=True)
    assert (tmp_path / "hourly_report_stats.pkl").exists()
    assert not (tmp_path / "hourly_report_stats.pkl.corrupt").exists()
    monkeypatch.setattr("builtins.open", real_open)

    ireplaced, iread = [], []
    real_read = interactive.readFile
    monkeypatch.setattr(interactive, "replaceFile", lambda src, dst: (ireplaced.append(dst), real_replace(src, dst))[1])
    monkeypatch.setattr(interactive, "readFile", lambda path, mode="rb": (iread.append((path, mode)), real_read(path, mode))[1])
    monkeypatch.setattr(interactive.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(interactive.settingsManager, "getUserDataDir", lambda: str(tmp_path))

    hist = tmp_path / "report_history"
    hist.mkdir()
    entry_path = hist / "session-123.json"
    interactive._writeJson(str(entry_path), {"id": "session-123", "ok": True})
    interactive._writeJson(str(hist / "session.index.json"), [{"id": "session-123"}])

    assert interactive._readIndex("session") == [{"id": "session-123"}]
    assert interactive.loadEntry("session-123") == {"id": "session-123", "ok": True}
    assert len(ireplaced) == 2
    assert [mode for _, mode in iread] == ["rb", "rb"]


def test_mini_window_declares_argtypes_and_restype_for_all_user32_calls():
    source = (SRC / "modules" / "screen" / "mini_window.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    called = set()
    argtypes_set = set()
    restype_set = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "_user32":
                called.add(node.func.attr)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Attribute)
                        and isinstance(target.value.value, ast.Name)
                        and target.value.value.id == "_user32"):
                    if target.attr == "argtypes":
                        argtypes_set.add(target.value.attr)
                    elif target.attr == "restype":
                        restype_set.add(target.value.attr)

    assert called
    assert called <= argtypes_set, f"Missing argtypes: {sorted(called - argtypes_set)}"
    assert called <= restype_set, f"Missing restype: {sorted(called - restype_set)}"


def test_update_copy_reports_failed_rollback_and_preserves_backup(monkeypatch, tmp_path):
    import pytest
    from modules.misc import update

    src = tmp_path / "new.pyd"
    dst = tmp_path / "ext.pyd"
    src.write_bytes(b"v2")
    dst.write_bytes(b"v1")

    real_replace = update.os.replace
    errors = []

    def always_fail_copy(s, d, *args, **kwargs):
        raise PermissionError("copy failed")

    def fail_restore(src_path, dst_path):
        if src_path.endswith(".old"):
            raise PermissionError("destination locked")
        return real_replace(src_path, dst_path)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(update.shutil, "copy2", always_fail_copy)
    monkeypatch.setattr(update.os, "replace", fail_restore)
    monkeypatch.setattr(update.terminal, "error", lambda msg, source=None: errors.append((msg, source)))

    with pytest.raises(PermissionError, match="copy failed") as exc_info:
        update._copy_update_file(str(src), str(dst))

    backup = tmp_path / "ext.pyd.old"
    assert backup.read_bytes() == b"v1"
    assert len(errors) == 1
    assert str(backup) in errors[0][0]
    assert "destination locked" in errors[0][0]
    assert getattr(exc_info.value, "rollback_recovery", None) == errors[0][0]

    # _apply_downloaded_update surfaces the recovery guidance in the user-facing dialog.
    shown = []
    extract_tmp = tmp_path / "extract_tmp"
    extract_tmp.mkdir()
    monkeypatch.setattr(update, "_apply_update_files", lambda *a, **kw: (_ for _ in ()).throw(exc_info.value))
    monkeypatch.setattr(update, "msgBox", lambda title, text: shown.append((title, text)))
    assert update._apply_downloaded_update(str(tmp_path), str(extract_tmp), str(extract_tmp), None) is False
    assert len(shown) == 1
    assert shown[0][0] == "Update failed"
    assert str(backup) in shown[0][1]
    assert backup.read_bytes() == b"v1"


def test_hourly_quarantine_uses_single_os_replace_not_retry_helper(monkeypatch, tmp_path):
    from modules.reports import hourly

    corrupt_file = tmp_path / "hourly_report_stats.pkl"
    corrupt_file.write_bytes(b"not-a-valid-pickle")

    replace_file_calls = []
    os_replace_calls = []
    real_os_replace = hourly.os.replace

    def fail_replace_file(src, dst):
        replace_file_calls.append((src, dst))
        raise AssertionError("quarantine must not use replaceFile retries")

    def track_os_replace(src, dst):
        os_replace_calls.append((src, dst))
        return real_os_replace(src, dst)

    monkeypatch.setattr(hourly, "replaceFile", fail_replace_file)
    monkeypatch.setattr(hourly.os, "replace", track_os_replace)
    monkeypatch.setattr(hourly.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))

    report = hourly.HourlyReport()
    report.loadHourlyReportData(quarantine=True)

    assert replace_file_calls == []
    assert len(os_replace_calls) == 1
    assert os_replace_calls[0][1].endswith("hourly_report_stats.pkl.corrupt")
    assert (tmp_path / "hourly_report_stats.pkl.corrupt").exists()


def test_on_exit_releases_inputs_before_diagnostics_and_stop_app_restores_live_child():
    import queue
    import signal
    import threading
    import time
    import pytest

    source = (SRC / "modules" / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    funcs = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}

    # 1. onExit calls release_inputs() before diagnostics.stop("app closed", wait=True)
    events = []
    scope = dict(
        signal=types.SimpleNamespace(SIGTERM=signal.SIGTERM, SIG_IGN=signal.SIG_IGN, signal=lambda *a: None),
        time=time,
        current_thread=threading.current_thread,
        main_thread=threading.main_thread,
        _removeWindowsCloseHandler=lambda: None,
        release_inputs=lambda: events.append("release_inputs"),
        run=types.SimpleNamespace(value=2),
        diagnostics=types.SimpleNamespace(stop=lambda *a, **kw: events.append("diagnostics")),
        stopStandbyKeepAwake=lambda: None,
        stopApp=lambda fast=False: events.append("stopApp"),
        displaySession=types.SimpleNamespace(close=lambda: None),
        gui=types.SimpleNamespace(closeWindow=lambda: None),
        settingsManager=types.SimpleNamespace(saveSettingFile=lambda *a: None, getUserDataPath=lambda n: n),
        richPresenceManager=None,
        terminal=types.SimpleNamespace(warn=lambda *a: None),
        sessionWatch=types.SimpleNamespace(active=False, reportQueued=False, end=lambda: None),
        setdat={},
        queue=queue,
        logger=types.SimpleNamespace(discordMessageQueue=None),
        session_end=types.SimpleNamespace(sendSessionReport=lambda *a, **kw: None, sendBotMessages=lambda *a: True),
        discordBotProc=None,
        finishDiscordMessages=lambda: True,
        botCanSend=lambda: False,
    )
    exec(compile(ast.Module(body=[funcs["onExit"]], type_ignores=[]), str(SRC / "modules" / "app.py"), "exec"), scope)
    scope["onExit"]()
    assert events.index("release_inputs") < events.index("diagnostics") < events.index("stopApp")

    # 2. stopApp restores macroProc under macroProcLock if terminate() raises while proc is alive
    clock = {"now": 100.0}

    class StubProc:
        def is_alive(self):
            return True

        def join(self, timeout=None):
            clock["now"] += timeout or 0.1
            return None

        def terminate(self):
            raise OSError("terminate failed")

    stub_proc = StubProc()
    wrapper_code = (
        "def make_stop(proc, lock):\n"
        "    macroProc = proc\n"
        "    macroProcLock = lock\n"
        "    startCancelled = False\n"
        "    def get_proc():\n"
        "        return macroProc\n"
        "    return stopApp, get_proc\n"
    )
    wrapper = ast.parse(wrapper_code)
    wrapper.body[0].body.insert(3, funcs["stopApp"])
    stop_scope = dict(
        time=types.SimpleNamespace(time=lambda: clock["now"]),
        gui=types.SimpleNamespace(cancelHopRequests=lambda: None),
        release_inputs=lambda: None,
        diagnostics=types.SimpleNamespace(stop=lambda *a, **kw: None),
        killProcess=lambda p: None,
        stream=types.SimpleNamespace(stopVideo=lambda: None, stop=lambda: None),
        resetStreamPin=lambda: None,
    )
    exec(compile(wrapper, str(SRC / "modules" / "app.py"), "exec"), stop_scope)
    stop_fn, get_proc = stop_scope["make_stop"](stub_proc, threading.Lock())
    with pytest.raises(OSError, match="terminate failed"):
        stop_fn(keepReport=True, fast=True)
    assert get_proc() is stub_proc

    # A macro that died on its own may have left the shortcut key down
    released = []
    stop_scope["keyboardModule"] = types.SimpleNamespace(releaseShortcut=lambda: released.append(True))
    dead_proc = types.SimpleNamespace(is_alive=lambda: False)
    stop_scope["make_stop"](dead_proc, threading.Lock())[0](keepReport=True, fast=True)
    assert released == [True]

    # 3. Windows console close callback sets run.value = 0 and releases inputs before shutDown()
    close_events = []
    quit_list = []
    run_state = types.SimpleNamespace(value=2)
    close_scope = dict(
        quitRequested=quit_list,
        run=run_state,
        release_inputs=lambda: close_events.append(("release_inputs", run_state.value)),
        shutDown=lambda: close_events.append(("shutDown", run_state.value)),
    )
    exec(compile(ast.Module(body=[funcs["onConsoleClose"]], type_ignores=[]), str(SRC / "modules" / "app.py"), "exec"), close_scope)
    close_scope["onConsoleClose"](2)
    assert quit_list == [2]
    assert close_events == [("release_inputs", 0), ("shutDown", 0)]


@pytest.mark.parametrize("gone, front, other, expected", [
    (False, 70, False, True), (False, 99, False, False), (False, 99, True, True), (True, 70, True, False), (False, None, False, False)])
def test_text_is_typed_only_while_roblox_is_in_front(monkeypatch, gone, front, other, expected):
    from modules.misc import appManager
    monkeypatch.setattr(appManager, "IS_WINDOWS", True)
    monkeypatch.setattr(appManager, "robloxWindowGone", lambda: gone)
    monkeypatch.setattr(appManager, "_inputWindow", None if gone else (7, 1))
    monkeypatch.setattr(appManager, "isAppFocusedWin", lambda: other)
    monkeypatch.setattr(appManager, "user32", SimpleNamespace(
        GetForegroundWindow=lambda: front, GetAncestor=lambda hwnd, _flag: hwnd * 10), raising=False)
    assert appManager.robloxTakesText() is expected


def test_text_is_not_typed_when_another_thread_drops_the_window(monkeypatch):
    from modules.misc import appManager
    monkeypatch.setattr(appManager, "IS_WINDOWS", True)
    monkeypatch.setattr(appManager, "robloxWindowGone", lambda: False)
    monkeypatch.setattr(appManager, "_inputWindow", None)
    assert appManager.robloxTakesText() is False


def test_text_is_not_typed_when_roblox_closes_with_nothing_in_front(monkeypatch):
    from modules.misc import appManager
    monkeypatch.setattr(appManager, "IS_WINDOWS", True)
    monkeypatch.setattr(appManager, "robloxWindowGone", lambda: False)
    monkeypatch.setattr(appManager, "_inputWindow", (7, 1))
    monkeypatch.setattr(appManager, "user32", SimpleNamespace(
        GetForegroundWindow=lambda: None, GetAncestor=lambda hwnd, _flag: None), raising=False)
    assert appManager.robloxTakesText() is False


def test_text_is_not_typed_when_macos_cannot_say_what_is_in_front(monkeypatch):
    from modules.misc import appManager
    monkeypatch.setattr(appManager, "IS_WINDOWS", False)
    monkeypatch.setattr(appManager.subprocess, "run", MagicMock(side_effect=OSError))
    assert appManager.robloxTakesText() is False


def test_images_load_from_a_folder_opencv_cannot_open(monkeypatch):
    """On Windows, cv2.imread gives None for a full path with letters like é or 中 in it."""
    from modules.macro import events
    from modules.reports import buffs
    from modules.screen import shiftLock, template_loader

    monkeypatch.chdir(SRC)
    monkeypatch.setattr(template_loader.cv2, "imread", lambda *_args: None)
    monkeypatch.setattr(shiftLock, "_template_cache", None)
    monkeypatch.setattr(buffs, "_blessingMaskCache", {})
    events._vicious_bitmap.cache_clear()
    template_loader._load_template_for_display.cache_clear()

    assert set(shiftLock._load_templates()) == {"on", "off"}
    assert events._vicious_bitmap(next((SRC / "images/vicious").glob("*.png")).stem).ndim == 3
    assert buffs._loadBlessingMask()[0].any()
    template = next(path for path in (SRC / "images/menu").glob("*.png") if not path.stem.endswith("-retina"))
    assert template_loader.load_template_for_display(str(template.with_suffix("")), "standard").size
    assert template_loader.read_image(SRC / "images/missing.png") is None


def test_the_ssa_roller_reads_its_prompt_from_a_pillow_capture(monkeypatch):
    """A Mac with a slow screen capture uses screencapture, whose pictures have a fourth value per pixel."""
    from PIL import Image
    from modules.screen import screenshot
    from modules.submacros import ssaRoller

    monkeypatch.setattr(screenshot, "usePillow", True)
    monkeypatch.setattr(screenshot.virtual_display, "active", lambda: False)
    monkeypatch.setattr(screenshot, "pillowGrab", lambda x, y, w, h: prompt)
    prompt = Image.new("RGBA", (117, 17), (30, 90, 200, 255))
    roller = SimpleNamespace(_prompt_center=lambda: (400, 400), _roll_offset=lambda: 50)
    assert ssaRoller.SsaRollerRunner._prompt_visible(roller) is False
    prompt.paste((40, 200, 60, 255), (0, 0, 17, 17))
    prompt.paste((220, 40, 40, 255), (100, 0, 117, 17))
    assert ssaRoller.SsaRollerRunner._prompt_visible(roller) is True


def test_a_capture_without_alpha_keeps_its_colours_when_resized(monkeypatch):
    """Item Monitor enlarges the capture before reading it, and Pillow makes see-through pixels black."""
    from PIL import Image
    from modules.screen import screenshot

    shot = SimpleNamespace(size=(4, 4), bgra=bytes((200, 100, 10, 0)) * 16)
    monkeypatch.setattr(screenshot, "usePillow", False)
    monkeypatch.setattr(screenshot.virtual_display, "active", lambda: False)
    monkeypatch.setattr(screenshot.screen_stream, "grab", lambda *_args: None)
    monkeypatch.setattr(screenshot, "_grabMss", lambda *_args: shot)
    image = screenshot.mssScreenshotPillowRGBA(0, 0, 4, 4)
    assert image.mode == "RGBA"
    assert image.resize((8, 8), Image.Resampling.LANCZOS).getpixel((4, 4)) == (10, 100, 200, 255)
