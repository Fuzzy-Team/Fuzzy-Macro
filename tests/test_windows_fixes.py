"""Regression tests for Windows launcher quoting, updater locks, console close cleanup, report file races and ctypes."""
import ast
import ctypes
from pathlib import Path
import subprocess
import sys
import types


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def test_run_macro_bat_elevates_via_cmd_s_c_and_keeps_crlf():
    raw = (ROOT / "run_macro.bat").read_bytes()
    assert b"\r\n" in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")

    text = raw.decode("utf-8")
    elevate_line = next(line for line in text.splitlines() if "Start-Process" in line and "RunAs" in line)
    assert "-FilePath 'cmd.exe'" in elevate_line
    assert "/d /s /c " in elevate_line
    assert "$env:FUZZY_LAUNCHER" in elevate_line
    assert "$env:FUZZY_AFTER_INSTALL" in elevate_line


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
    assert events == []

    for code in (2, 5, 6):
        assert first_cb(code) is True
    assert events == [2, 5, 6]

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
