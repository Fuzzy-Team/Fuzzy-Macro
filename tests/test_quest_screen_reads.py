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
    listEnd = SimpleNamespace(ended=True, moved=lambda screen: screen[0] != "end")
    shots = iter([["top"], ["first"], ["second"], ["third"], ["end"]])
    monkeypatch.setattr(quests, "ListEnd", lambda: listEnd)
    monkeypatch.setattr(quests, "mssScreenshotPillowRGBA", lambda *args: next(shots))
    monkeypatch.setattr(quests, "sleep", lambda seconds: None)
    monkeypatch.setattr(quests, "is_stopped", lambda: False)
    monkeypatch.setattr(quests.mouse, "scroll", lambda *args: started.wait(10) if reads else None)
    monkeypatch.setattr(quests.ocr, "ocrRead", slowRead)
    macro = quests.QuestMixin()
    macro.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600)
    macro.toggleInventory = lambda state: None
    macro.toggleQuest = macro.moveMouseToDefault = lambda: None

    first, second, third = macro.captureQuestScreenshots()
    # the scan ended while the first screen was still being read
    assert started.wait(10) and reads == ["first"]
    assert macro.readQuestScreen(second) == ["second"]
    release.set()
    assert macro.readQuestScreen(first) == ["first"]
    assert reads == ["first", "second"]
