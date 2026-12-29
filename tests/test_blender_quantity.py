from types import SimpleNamespace
from unittest import mock

import pytest

import modules.macro.collectibles as collectibles
from modules.macro.screen import ScreenMixin


@pytest.mark.parametrize("box, timer, message, seconds", [
    ("3", "unused", "Crafted: Blue Extract x3, Ready in: 0:15:00", 900),
    ("", "4:59", "Crafted: Blue Extract x1, Ready in: 0:04:59", 299),
    ("", "1:14:59", "Crafted: Blue Extract x15, Ready in: 1:14:59", 4499),
    ("", "", "Crafted: Blue Extract. Couldn't read how many, so the macro will get the crafting time on the next visit", 0),
])
def test_an_unread_max_quantity_comes_from_the_crafting_timer(monkeypatch, box, timer, message, seconds):
    reads = iter([box, timer])
    monkeypatch.setattr(collectibles.ocr, "ocrRead", lambda image: [(None, (next(reads), 1.0))])
    monkeypatch.setattr(collectibles, "mssScreenshot", lambda *args: None)
    monkeypatch.setattr(collectibles, "captureRegionBGR", lambda *args: None)
    monkeypatch.setattr(collectibles, "average_hash", lambda image: 0)
    monkeypatch.setattr(collectibles, "locateImageInScreen", lambda *args: None)
    monkeypatch.setattr(collectibles, "locateImageOnScreen", lambda *args: True)
    monkeypatch.setattr(collectibles, "mouse", mock.Mock())
    monkeypatch.setattr(collectibles, "sleep", lambda seconds: None)
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(time=lambda: 1000, sleep=lambda seconds: None))
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles.settingsManager, "saveUserLiteral", lambda name, value: None)
    host = SimpleNamespace(
        setdat={"blender_slots": 1, "blender_item_1": "blue extract", "blender_repeat_1": 0,
                "blender_repeat_inf_1": True, "blender_quantity_max_1": True, "blender_quantity_1": 1},
        robloxWindow=SimpleNamespace(mx=0, my=0, mw=1440, mh=900, multi=1),
        logger=mock.Mock(), hourlyReport=mock.Mock(), keyboard=mock.Mock(),
        set_task_status=lambda *args, **kwargs: None, travelViaCannon=lambda place: True, runPath=lambda path: None,
        isBesideE=lambda texts: True, adjustImage=lambda folder, name: name, closeBlenderGUI=lambda: None,
        cdTextToSecs=lambda *args: ScreenMixin.cdTextToSecs(None, *args))
    blenderData = {"item": 1, "collectTime": 1}

    assert collectibles.CollectiblesMixin.blender(host, blenderData)
    assert host.logger.webhook.call_args.args[1] == message
    assert blenderData["collectTime"] == 1000 + seconds
