from types import SimpleNamespace

import pytest

from modules.macro import planters, screen
from modules.macro.planters import PlanterMixin
from modules.macro.screen import ScreenMixin

# What the ONNX reader returned for a real capture of a growing planter
GROWING = ["Harvest the Heat-Treated", "E", "Planter (It's still growing)"]


class Host(PlanterMixin, ScreenMixin):
    pass


@pytest.fixture
def host(monkeypatch):
    host = Host()
    host.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=1080, yOffset=0)
    host.setdat = {}
    host.log, host.searches, host.trips, host.prompts = [], [], [], []
    host.logger = SimpleNamespace(webhook=lambda title, text, *args, **kwargs: host.log.append(text))
    host.hourlyReport = SimpleNamespace(addHourlyStat=lambda *args: None)
    host.blueTextScreen = lambda: None
    host.inventorySearchAvailable = lambda: True
    host.inventorySearchCancelled = False
    host.toggleInventory = lambda action: host.log.append(action)
    host.moveToPlanter = lambda: host.log.append("moved")

    def walk(planter, field, method, afterCannon):
        host.trips.append(field)
        if afterCannon:
            afterCannon()
        return True

    def find(name, stop_event=None):
        host.searches.append(name)
        host.planterCoords = None

    host.goToPlanter, host.findPlanterInInventory = walk, find
    monkeypatch.setattr(screen, "mssScreenshot", lambda *rect: None)
    monkeypatch.setattr(screen.ocr, "ocrRead",
                        lambda image: [[None, (line, 1)] for line in (host.prompts.pop(0) if host.prompts else [])])
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    monkeypatch.setattr(planters.time, "sleep", lambda seconds: None)
    return host


@pytest.mark.parametrize("lines, planter, found", [
    (GROWING, "heat-treated", True),
    (["E", "Harvest the Heat-Treated", "Planter (It's still growing)"], "heat-treated", True),
    (["Harvest the Heat-Treatd", "E", "Planter"], "heat-treated", True),
    (["Harvest the Heat-Treoted", "E", "Planter"], "heat-treated", True),
    (["Harvest the Heat-Treoted", "\u0415", "Planter"], "heat-treated", True),
    (["Harvest the Ticket Planter"], "sticker", False),
    (["Harvest the Sticker Planter"], "ticket", False),
    (["Harvest the ticker Planter"], "sticker", False),
    (GROWING, "hydroponic", False),
    (["Talk to Black Bear"], "heat-treated", False),
])
def test_the_prompt_names_the_planter(host, lines, planter, found):
    host.prompts = [lines]
    assert host.isSpecificPlanterPrompt(planter) is found


@pytest.mark.parametrize("slot", [0, 3])
@pytest.mark.parametrize("scrolls", [False, True])
def test_a_planter_that_is_already_there_is_not_looked_for(host, slot, scrolls):
    host.getPlanterHotbarSlot = lambda planter: slot
    host.inventorySearchAvailable = lambda: not scrolls
    host.prompts = [GROWING]
    assert host.placePlanter("heat-treated", "pineapple", False) is True
    assert host.log == ["close"] * (scrolls and not slot) + ["Heat-Treated is already in Pineapple"]
    # Only the search that already ran during the walk
    assert len(host.searches) == (scrolls and not slot) and len(host.trips) == 1


def test_it_looks_around_before_walking_there_again(host):
    host.prompts = [[], [], GROWING]
    assert host.placePlanter("heat-treated", "pineapple", False) is True
    assert host.log == ["close", "moved", "Heat-Treated is already in Pineapple"]
    assert len(host.searches) == len(host.trips) == 1


def test_a_planter_that_is_nowhere_is_still_missing(host):
    assert host.placePlanter("heat-treated", "pineapple", False) is False
    assert host.lastPlanterPlacementFailure == "missing_inventory"
    assert len(host.searches) == len(host.trips) == host.log.count("moved") == 2


def test_no_keys_are_pressed_while_another_app_is_in_front(host):
    host.inventorySearchCancelled = True
    assert host.placePlanter("heat-treated", "pineapple", False) is False
    assert host.lastPlanterPlacementFailure == "search_cancelled" and "moved" not in host.log


def test_glitter_is_still_used_when_the_first_attempt_could_not_tell_it_was_placed(host, monkeypatch):
    clock = iter(range(0, 10_000, 4))
    monkeypatch.setattr(planters, "time", SimpleNamespace(time=lambda: next(clock), sleep=lambda seconds: None))
    host.getPlanterHotbarSlot = lambda planter: 3
    monkeypatch.setattr(planters.hotbar_limit, "available", lambda *args: True)
    monkeypatch.setattr(planters.hotbar_limit, "press", lambda *args: True)
    host.blueTextImageSearch = lambda *args, **kwargs: False
    host.planterGrowthBarVisible = lambda: False
    host.readBlueText = lambda: ""
    host.reset = lambda: host.log.append("reset")
    host.useItem = lambda item: item == "glitter"
    host.prompts = [[], [], [], GROWING]
    assert host.placePlanter("heat-treated", "pineapple", True) is True
    assert host.glitterUsedOnPlanter is True and "reset" in host.log and len(host.trips) == 2
