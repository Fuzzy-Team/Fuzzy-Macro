from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from modules.macro import inventory
from modules.macro.planters import PlanterMixin

ROW = 90


@pytest.fixture
def host(monkeypatch):
    '''An open inventory list drawn from the planter's template, at whatever height a test puts it'''
    template = np.random.default_rng(1).integers(0, 255, (40, 60, 3), np.uint8)
    state = SimpleNamespace(top=None, searches=[])

    def listCapture(x, y, w, h):
        screen = np.zeros((h, w, 4), np.uint8)
        if state.top is not None:
            screen[state.top:state.top + 40, 10:70, :3] = template
        return screen

    monkeypatch.setattr(inventory, "mssScreenshotNP", listCapture)
    monkeypatch.setattr(inventory, "mssScreenshot", lambda *args: None)
    monkeypatch.setattr(inventory.ocr, "ocrRead",
                        lambda image: [] if state.top is None else [([], ("Plastic Planter", 1))])

    class Host(inventory.InventoryMixin, PlanterMixin):
        robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=900, multi=1)

        def inventoryInteraction(self):
            return nullcontext()

        def checkPauseAndWait(self, stop_event=None):
            return False

        def adjustImage(self, folder, name):
            return template

        def findPlanterInInventory(self, name, stop_event=None):
            state.searches.append(name)
            self.planterCoords = (40, 500)

    host = Host()
    host.state = state
    return host


@pytest.mark.parametrize("top", [200, 200 + ROW, 200 - ROW])
def test_uses_the_row_where_it_is_now(host, top):
    host.planterCoords = (40, 280)
    host.state.top = top
    host.refindPlanterInInventory("plastic")
    assert host.planterCoords == (40, top + 80)
    assert host.state.searches == []


def test_searches_again_when_the_row_has_left_the_list(host, monkeypatch):
    monkeypatch.setattr(host, "_itemPositionInText", lambda name, page: None)
    host.planterCoords = (40, 280)
    host.refindPlanterInInventory("plastic")
    assert host.planterCoords == (40, 500)
    assert host.state.searches == ["plastic"]
