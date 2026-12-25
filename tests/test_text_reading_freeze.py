import os
import pickle
import signal
import subprocess
import sys
import threading
import time

import pytest
from PIL import Image

from modules.screen import ocr, vision_process
from modules.screen.vision_process import SRC, VisionProcess

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Apple Vision is only on macOS")

# Stands in for Vision here and in the new process. Every read reports the process it ran in.
FAKE_OCRMAC = """
import os, time
class OCR:
    def __init__(self, img, **options):
        self.level = options["recognition_level"]
    def recognize(self, px=False):
        here = str(os.getpid())
        if os.environ["VISION_HANGS_IN"] in (here, "all"):
            time.sleep(1000)
        if os.environ["VISION_HANGS_IN"] == "crash":
            os._exit(1)
        return [] if os.environ["VISION_HANGS_IN"] == "blank" else [(here, 1.0, (0, 0, 5, 5))]
"""
IMAGE = Image.new("RGB", (20, 10))


@pytest.fixture
def exits(tmp_path, monkeypatch):
    (tmp_path / "ocrmac").mkdir()
    (tmp_path / "ocrmac/__init__.py").write_text("")
    (tmp_path / "ocrmac/ocrmac.py").write_text(FAKE_OCRMAC)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("VISION_HANGS_IN", "")
    fake, reasons = {}, []
    exec(FAKE_OCRMAC, fake)
    monkeypatch.setattr(ocr, "ocrmac", type("ocrmac", (), {"OCR": fake["OCR"]}))
    monkeypatch.setattr(ocr, "visionLevel", "accurate")
    monkeypatch.setattr(ocr, "visionProcess", None)
    monkeypatch.setattr(ocr, "VISION_READ_TIMEOUT", 0.2)
    monkeypatch.setattr(ocr, "hang_watchdog_started", lambda: True)
    monkeypatch.setattr(ocr, "hang_exit", reasons.append)
    yield reasons
    if ocr.visionProcess:
        ocr.visionProcess.close()


def reader():
    return int(ocr.lockedOcrMac(IMAGE)[0][1][0])


def test_the_macro_reads_text_itself_until_a_read_hangs(exits):
    assert reader() == os.getpid()
    assert ocr.visionProcess is None


def test_a_hung_read_is_answered_by_a_new_process_that_later_reads_reuse(exits, monkeypatch):
    monkeypatch.setenv("VISION_HANGS_IN", str(os.getpid()))
    first = reader()
    assert first == ocr.visionProcess.process.pid
    assert reader() == first
    assert exits == []


def test_the_accurate_mode_check_also_leaves_the_stuck_process(exits, monkeypatch):
    monkeypatch.setenv("VISION_HANGS_IN", str(os.getpid()))
    reader()
    ocr.visionProcess.close()
    monkeypatch.setenv("VISION_HANGS_IN", "blank")
    monkeypatch.setattr(ocr, "lastVisionCheck", float("-inf"))
    monkeypatch.setattr(ocr, "probeVision", lambda: pytest.fail("checked in the stuck process"))
    assert ocr.lockedOcrMac(IMAGE) == []
    assert ocr.visionLevel == "fast"


@pytest.mark.parametrize("failure", ["all", "crash"])
def test_the_macro_still_restarts_when_a_new_process_fails_too(exits, monkeypatch, failure):
    monkeypatch.setattr(VisionProcess, "READ_TIMEOUT", 0.5)
    monkeypatch.setattr(ocr, "visionProcess", VisionProcess())
    monkeypatch.setenv("VISION_HANGS_IN", failure)
    ocr.readVision(IMAGE)
    assert exits == ["Text reading froze: Apple Vision did not answer in a new process"]
    assert ocr.visionProcess.process is None


def test_a_waiting_read_outlasts_the_whole_recovery():
    assert ocr.VISION_READ_TIMEOUT + VisionProcess.TOTAL_TIMEOUT + 10 <= ocr.VISION_PROBE_TIMEOUT + 30


def test_both_tries_share_one_time_limit(exits, monkeypatch):
    monkeypatch.setenv("VISION_HANGS_IN", "all")
    monkeypatch.setattr(VisionProcess, "READ_TIMEOUT", 0.8)
    monkeypatch.setattr(VisionProcess, "TOTAL_TIMEOUT", 1)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        VisionProcess().read(IMAGE, {"recognition_level": "accurate"})
    assert time.monotonic() - started < 1.5


def test_a_try_that_timed_out_never_uses_the_next_process(exits, monkeypatch):
    """The first try is held between sending and receiving until the second process is running."""
    second = threading.Event()
    vision = VisionProcess()
    start, dump, load, used = vision._start, pickle.dump, pickle.load, []

    def startProcess():
        start()
        if used:
            second.set()

    def slowDump(request, pipe):
        first = not used
        used.append(pipe)
        if first:
            second.wait(10)
            return
        time.sleep(0.5)  # the first try carries on meanwhile
        dump(request, pipe)

    received = []
    monkeypatch.setattr(vision, "_start", startProcess)
    monkeypatch.setattr(vision_process.pickle, "dump", slowDump)
    monkeypatch.setattr(vision_process.pickle, "load", lambda pipe: received.append(pipe) or load(pipe))
    limits = iter((0.2, 5))
    run = vision_process.run_with_limit
    monkeypatch.setattr(vision_process, "run_with_limit", lambda func, _seconds: run(func, next(limits)))
    try:
        assert int(vision.read(IMAGE, {"recognition_level": "accurate"})[0][0]) == vision.process.pid
        # The late first try only ever touches its own closed pipe.
        assert received.count(vision.process.stdout) == 1
    finally:
        vision.close()


def test_a_hung_accurate_mode_check_is_answered_by_a_new_process(exits, monkeypatch):
    monkeypatch.setattr(ocr, "lastVisionCheck", float("-inf"))
    monkeypatch.setattr(ocr, "probeVision", lambda: pytest.fail("used the slower check"))
    monkeypatch.setattr(ocr, "visionTestImage", lambda: Image.new("RGB", (13, 13)))
    recognize = ocr.ocrmac.OCR.recognize
    init = ocr.ocrmac.OCR.__init__

    def remember(self, img, **options):
        init(self, img, **options)
        self.isCheck = img.size == (13, 13)

    monkeypatch.setattr(ocr.ocrmac.OCR, "__init__", remember)
    monkeypatch.setattr(ocr.ocrmac.OCR, "recognize", lambda self, px=False: time.sleep(1000) if self.isCheck else [])
    assert ocr.lockedOcrMac(IMAGE) == []
    assert ocr.visionProcess is not None
    assert ocr.visionLevel == "accurate"
    assert exits == []


def test_the_new_process_gives_up_on_a_hung_load_by_itself(tmp_path, exits):
    (tmp_path / "ocrmac/ocrmac.py").write_text("import time; time.sleep(1000)")
    code = "from modules.screen import vision_process as v; v.VisionProcess.READ_TIMEOUT = -9; v.serve()"
    process = subprocess.Popen([sys.executable, "-c", code], cwd=SRC, stdin=subprocess.PIPE)
    try:
        assert process.wait(10) == -signal.SIGALRM
    finally:
        process.kill()


def test_the_new_process_ends_when_the_macro_does(exits):
    code = "import sys, os; from PIL import Image; from modules.screen.vision_process import VisionProcess;" \
           "v = VisionProcess(); v.read(Image.new('RGB', (9, 9)), {'recognition_level': 'fast'});" \
           "print(v.process.pid, flush=True); os._exit(0)"
    pid = int(subprocess.run([sys.executable, "-c", code], cwd=SRC, stdout=subprocess.PIPE, check=True, timeout=30).stdout)
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    pytest.fail("still running")
