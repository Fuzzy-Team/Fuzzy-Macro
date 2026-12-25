import os
import subprocess
import sys
import time

import pytest
from PIL import Image

from modules.screen import ocr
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
