import threading
from types import SimpleNamespace

from modules.macro import quests


def test_the_scan_reads_ahead_and_leaves_unstarted_screens_to_whoever_asks(monkeypatch):
    started, release, reads = threading.Event(), threading.Event(), []

    def slowRead(screen):
        reads.append(screen[0])
        if screen == ["first"]:
            started.set()
            release.wait(10)
        return screen

    # the list ends after three screens
    listEnd = SimpleNamespace(ended=True, shift=50, moved=lambda screen: screen[0] != "end")
    shots = iter([["top"], ["first"], ["second"], ["third"], ["end"]])
    monkeypatch.setattr(quests, "ListEnd", lambda: listEnd)
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", lambda *args: next(shots))
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests.mouse, "scroll", lambda *args: started.wait(10) if reads else None)
    engineLoads = []
    monkeypatch.setattr(quests.ocr, "loadOcrEngine", lambda: engineLoads.append(threading.get_ident()))
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600)
    macro.readQuestTitles = slowRead
    macro.questScrollStep = lambda screen: 1
    macro.toggleInventory = lambda state: None
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None

    first, second, third = macro.captureQuestScreenshots()
    # the engine loads on this (main) thread before any background read starts
    assert engineLoads == [threading.get_ident()]
    # the scan ended while the first screen was still being read
    assert started.wait(10) and reads == ["first"]
    assert macro.readQuestScreen(second) == ["second"]
    release.set()
    assert macro.readQuestScreen(first) == ["first"]
    assert reads == ["first", "second"]
    # screens that have been read are no longer held
    assert list(macro.questReads) == [id(third)]


def test_onnx_and_easyocr_reads_run_one_at_a_time(monkeypatch):
    import time

    import numpy as np

    from modules.screen import ocr, onnx_ocr

    lock, state = threading.Lock(), {"inside": 0, "worst": 0}

    def timed():
        with lock:
            state["inside"] += 1
            state["worst"] = max(state["worst"], state["inside"])
        time.sleep(0.05)
        with lock:
            state["inside"] -= 1
        return []

    monkeypatch.setattr(onnx_ocr, "readText", lambda img: timed())

    class FakeEasyReader:
        def readtext(self, img):
            return timed()

    monkeypatch.setattr(ocr, "easyocrReader", FakeEasyReader())

    threads = [
        threading.Thread(target=ocr.ocrOnnx, args=("img",)),
        threading.Thread(target=ocr.ocrEasy, args=(np.zeros((2, 2)),)),
        threading.Thread(target=ocr.ocrOnnx, args=("img",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    assert state["worst"] == 1
