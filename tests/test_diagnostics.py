import json
import os
import sys
import time
from unittest import mock

import pytest

pytest.importorskip("psutil")

from modules.misc import diagnostics
from modules.screen import capture_timing


@pytest.fixture(autouse=True)
def isolated(tmp_path):
    """A temporary data folder and no session left over from another test."""
    folder = str(tmp_path / "diagnostics")
    with mock.patch.object(capture_timing, "folder", return_value=folder), \
            mock.patch.object(capture_timing, "FLUSH_SECONDS", 0.02), \
            mock.patch.object(diagnostics, "SAMPLE_SECONDS", 0.02), \
            mock.patch.object(capture_timing, "_session", None), \
            mock.patch.object(capture_timing, "_nextCheck", 0.0), \
            mock.patch.object(diagnostics, "_recorder", None), \
            mock.patch.object(diagnostics, "_systemInfo", return_value={
                "version": "1.0", "system": "TestOS arm64", "cores": 4, "ram_gb": 8.0,
                "python": "3.9.0", "display": "retina 2880x1800"}):
        yield folder
        diagnostics.stop(wait=True)
        waitFor(lambda: capture_timing._session is None)


def waitFor(condition):
    deadline = time.time() + 5
    while not condition():
        assert time.time() < deadline, "timed out"
        time.sleep(0.01)


def savedResult():
    return capture_timing.readJson(diagnostics.resultPath())


def test_reading_waits_out_a_file_being_replaced(isolated):
    os.makedirs(isolated)
    path = os.path.join(isolated, "result.json")
    capture_timing.writeJson(path, {"samples": 1})
    calls = []
    realOpen = open

    def busyOnce(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise PermissionError("in use")
        return realOpen(*args, **kwargs)

    with mock.patch.object(capture_timing, "open", busyOnce, create=True):
        assert capture_timing.readJson(path) == {"samples": 1}


def test_captures_are_untouched_without_a_session():
    capture = mock.Mock(return_value="frame", __name__="capture")
    timedCapture = capture_timing.timed("screenshot", capture)
    with mock.patch.object(capture_timing, "_record") as record:
        assert [timedCapture(1, 2) for _ in range(50)] == ["frame"] * 50
    record.assert_not_called()
    assert capture.call_count == 50


def test_session_counts_captures_and_failures(isolated):
    def grab(fail=False, unavailable=False):
        if fail:
            raise OSError("/Users/someone/secret.png")
        return None if unavailable else "frame"

    timedGrab = capture_timing.timed("screenshot", grab)
    assert diagnostics.start(2, capture=True)
    assert not diagnostics.start(2, capture=True)
    for _ in range(9):
        timedGrab()
    timedGrab(unavailable=True)  # the caller takes another path, so it isn't a capture
    with pytest.raises(OSError):
        timedGrab(fail=True)
    diagnostics.stop(wait=True)

    stats = savedResult()["capture"]["screenshot"]
    assert stats["count"] == 10
    assert stats["failures"] == {"OSError": 1}
    assert sum(stats["buckets"].values()) == 9
    text = diagnostics.status()["report"]
    assert "ended: stopped by user" in text
    assert "screenshot" not in savedResult()["processes"]
    assert "- all: 10 (" in text and "1 failed (OSError 1)" in text
    assert "secret" not in text and isolated not in text
    assert len(text) < 2000
    assert not os.path.exists(capture_timing.controlPath())
    assert not os.path.exists(capture_timing.partsFolder())


def test_captures_are_not_recorded_unless_asked():
    timedGrab = capture_timing.timed("screenshot", lambda: "frame")
    diagnostics.start(2, capture=False)
    timedGrab()
    diagnostics.stop(wait=True)
    assert savedResult()["capture"] == {}
    assert "Screen captures: not recorded" in diagnostics.savedReport()


def test_session_ends_at_its_time_limit():
    diagnostics.start(2)
    diagnostics.stop(wait=True)
    with mock.patch.object(diagnostics._Recorder, "__init__", autospec=True,
                           side_effect=shortSession):
        diagnostics.start(2)
    waitFor(lambda: not diagnostics.isRunning())
    assert savedResult()["ended"] == "time limit"
    assert savedResult()["state"] == "finished"


_realInit = diagnostics._Recorder.__init__


def shortSession(self, minutes, capture, rootPid):
    _realInit(self, 0.002, capture, rootPid)


def test_session_is_limited_to_ten_minutes():
    diagnostics.start(600)
    assert savedResult()["planned"] == 600


def test_macro_stopping_keeps_its_reason():
    diagnostics.start(2)
    diagnostics.stop("macro stopped", wait=True)
    diagnostics.stop("app closed", wait=True)
    assert savedResult()["ended"] == "macro stopped"


def test_unfinished_session_is_closed_on_the_next_launch():
    os.makedirs(capture_timing.partsFolder())
    result = {"state": "recording", "ended": None, "session": "5", "capture": {}}
    capture_timing.writeJson(diagnostics.resultPath(), result)
    capture_timing.writeJson(capture_timing.controlPath(), {"id": "5", "capture": True, "deadline": time.time() + 60})
    capture_timing.writeJson(os.path.join(capture_timing.partsFolder(), "5-123.json"),
                             {"screenshot": {"count": 3, "max_ms": 2, "failures": {}, "buckets": {"0": 3}}})
    diagnostics.recover()
    saved = savedResult()
    assert saved["ended"] == "app closed unexpectedly"
    assert saved["capture"]["screenshot"]["count"] == 3
    assert not os.path.exists(capture_timing.controlPath())


def test_clear_deletes_the_result(isolated):
    diagnostics.start(2)
    assert not diagnostics.clear()
    diagnostics.stop(wait=True)
    assert diagnostics.clear()
    assert diagnostics.status() == {"running": False, "finishing": False, "remaining": 0, "report": ""}
    assert not os.path.exists(isolated)


def test_child_processes_are_sampled_under_their_labels_and_survive_exit():
    import subprocess
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        with mock.patch.dict(diagnostics._labels, {child.pid: "macro"}):
            diagnostics.start(2)
            waitFor(lambda: "macro" in (savedResult() or {}).get("processes", {}))
            child.kill()
            child.wait()
            samples = savedResult()["samples"]
            waitFor(lambda: savedResult()["samples"] > samples + 2)
            assert diagnostics.isRunning()
            diagnostics.stop(wait=True)
    finally:
        child.kill()
    saved = savedResult()
    assert saved["processes"]["app"]["mem_peak"] > 0
    assert saved["processes"]["macro"]["mem_count"] < saved["samples"]


def test_percentiles_are_within_a_bucket():
    session = {"backends": {}, "dirty": False}
    for milliseconds in range(1, 101):
        capture_timing._record(session, "screenshot", milliseconds=milliseconds)
    stats = json.loads(json.dumps(session["backends"]["screenshot"]))
    assert capture_timing.percentile(stats, 0.5) == pytest.approx(50, rel=0.05)
    assert capture_timing.percentile(stats, 0.95) == pytest.approx(95, rel=0.05)


def test_every_mss_session_is_timed_once():
    pytest.importorskip("mss")
    from modules.screen import mss_session

    class Session:
        __slots__ = ()

        def grab(self, region):
            return "frame"

    with mock.patch.object(mss_session.mss, "mss", Session):
        mss_session.new_mss()
        patched = Session.grab
        assert mss_session.new_mss().grab({}) == "frame"
    assert patched.timesCaptures and Session.grab is patched


def test_a_transient_control_read_failure_keeps_the_session_and_its_stats(isolated, monkeypatch):
    os.makedirs(capture_timing.partsFolder(), exist_ok=True)
    session = {"id": "s1", "backends": {}, "dirty": False, "deadline": time.time() + 60}
    capture_timing._record(session, "screenshot", milliseconds=2.0)
    capture_timing._record(session, "screenshot", milliseconds=3.0)
    capture_timing.writeJson(capture_timing.controlPath(),
                             {"id": "s1", "capture": True, "deadline": session["deadline"]})
    realRead = capture_timing.readJson
    replies = iter([None, {"id": "s1", "capture": True, "deadline": session["deadline"]},
                    {"id": "", "capture": False, "deadline": 0}])
    kept = []
    def fakeRead(path):
        reply = next(replies)
        kept.append(capture_timing._session is session)
        return reply
    monkeypatch.setattr(capture_timing, "readJson", fakeRead)
    monkeypatch.setattr(capture_timing, "FLUSH_SECONDS", 0)
    monkeypatch.setattr(capture_timing, "_session", session)
    capture_timing._flushUntilOver(session)
    assert kept == [True, True, True]
    assert capture_timing._session is None
    part = realRead(os.path.join(capture_timing.partsFolder(), f"s1-{os.getpid()}.json"))
    assert part["screenshot"]["count"] == 2


def test_a_failed_final_result_write_keeps_parts_for_the_next_recovery(isolated, monkeypatch):
    os.makedirs(capture_timing.partsFolder(), exist_ok=True)
    result = {"state": "recording", "ended": None, "session": "5", "capture": {}, "samples": 1}
    capture_timing.writeJson(diagnostics.resultPath(), result)
    capture_timing.writeJson(os.path.join(capture_timing.partsFolder(), "5-1.json"),
                             {"screenshot": {"count": 3, "max_ms": 2, "failures": {}, "buckets": {"0": 3}}})
    realWrite = capture_timing.writeJson
    def failResult(path, data):
        if path == diagnostics.resultPath():
            raise OSError("disk full")
        return realWrite(path, data)
    monkeypatch.setattr(capture_timing, "writeJson", failResult)
    diagnostics.recover()
    assert os.path.exists(capture_timing.partsFolder())
    assert savedResult()["state"] == "recording"
    monkeypatch.setattr(capture_timing, "writeJson", realWrite)
    diagnostics.recover()
    saved = savedResult()
    assert saved["state"] == "finished" and saved["ended"] == "app closed unexpectedly"
    assert saved["capture"]["screenshot"]["count"] == 3
    assert not os.path.exists(capture_timing.partsFolder())


def test_a_control_file_that_cannot_be_deleted_is_marked_ended(isolated, monkeypatch):
    os.makedirs(capture_timing.folder(), exist_ok=True)
    capture_timing.writeJson(capture_timing.controlPath(),
                             {"id": "s1", "capture": True, "deadline": time.time() + 60})
    monkeypatch.setattr(capture_timing, "retryWhileOpen", lambda action, *args: action(*args))
    monkeypatch.setattr(capture_timing.os, "remove", lambda path: (_ for _ in ()).throw(PermissionError("locked")))
    diagnostics._removeControl()
    control = capture_timing.readJson(capture_timing.controlPath())
    assert control and control["capture"] is False
    assert not capture_timing._isRunning(control)


def test_a_missing_control_file_leaves_nothing_behind(isolated):
    os.makedirs(capture_timing.folder(), exist_ok=True)
    for _ in range(3):
        diagnostics._removeControl()
        assert not os.path.exists(capture_timing.controlPath())
    os.makedirs(capture_timing.partsFolder(), exist_ok=True)
    for _ in range(3):
        diagnostics.recover()
        assert not os.path.exists(capture_timing.controlPath())


def test_a_process_that_cannot_be_read_gets_no_label(monkeypatch):
    labels, created = {}, {}
    monkeypatch.setattr(diagnostics, "_labels", labels)
    monkeypatch.setattr(diagnostics, "_labelCreated", created)
    monkeypatch.setattr(diagnostics.psutil, "Process", mock.Mock(side_effect=diagnostics.psutil.NoSuchProcess(99999999)))
    diagnostics.labelProcess(99999999, "gone")
    assert labels == {} and created == {}
    assert diagnostics._labelFor(mock.Mock(pid=99999999), 1.0, "python helper") == "python helper"


def test_export_during_recording_includes_the_capture_stats_so_far(isolated):
    timedGrab = capture_timing.timed("screenshot", lambda: "frame")
    assert diagnostics.start(2, capture=True)
    timedGrab()
    waitFor(lambda: capture_timing._session is not None)
    capture_timing._flush(capture_timing._session)
    report = diagnostics.savedReport()
    assert "Screen captures: none" not in report
    assert "- all: 1" in report
    diagnostics.stop(wait=True)


def test_clear_reports_failure_when_the_folder_stays(isolated, monkeypatch):
    os.makedirs(isolated, exist_ok=True)
    monkeypatch.setattr(diagnostics.shutil, "rmtree", lambda *args, **kwargs: None)
    assert diagnostics.clear() is False


def test_recover_removes_leftover_parts_for_a_finished_result(isolated):
    os.makedirs(capture_timing.partsFolder(), exist_ok=True)
    capture_timing.writeJson(diagnostics.resultPath(), {"state": "finished", "ended": "time limit", "capture": {}})
    diagnostics.recover()
    assert not os.path.exists(capture_timing.partsFolder())


def test_a_reused_pid_does_not_take_the_old_process_label(monkeypatch):
    process = mock.Mock(pid=4242)
    monkeypatch.setattr(diagnostics, "_labels", {4242: "macro"})
    monkeypatch.setattr(diagnostics, "_labelCreated", {4242: 10.0})
    assert diagnostics._labelFor(process, 10.0, "python helper") == "macro"
    assert diagnostics._labelFor(process, 11.0, "python helper") == "python helper"
    assert diagnostics._labelFor(mock.Mock(pid=9), 1.0, "python helper") == "python helper"
