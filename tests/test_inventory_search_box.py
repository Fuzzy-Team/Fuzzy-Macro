import threading
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from modules.controls import keyboard as keyboard_module
from modules.controls import sleep as sleep_module
from modules.macro import inventory, inventory_search
from modules.macro.planters import PlanterMixin

ITEMS = ["Ticket", "Star Treat", "Glitter", "Paper Planter", "Ticket Planter", "Blue Clay Planter", "Heat-Treated Planter", "Treat"]
TESTS = Path(__file__).parent


class Game:
    """An inventory whose Search box works as captured on Windows: typing scrolls to the first match and
    pins the box to the top, a drop-down lists the matches, and Enter uses the item."""
    def __init__(self):
        self.hasBox, self.takesText = True, True
        self.clears, self.reopenClears, self.dropped = True, True, ""
        self.shortcuts = []
        self.text, self.focused, self.selected, self.top = "", False, False, 0
        self.pointer, self.keys, self.scrolls, self.used = (0, 0), [], 0, []
        self.onKey = lambda key: None

    @property
    def box(self):
        return (200, 184 if self.top else 272)

    def click(self):
        x, y = self.pointer
        if y < 150:  # the menu buttons
            self.focused = False
            if x == 30 and self.reopenClears:
                self.text = ""
            return
        self.focused = self.hasBox and 154 <= x <= 262 and abs(y - self.box[1]) < 10
        if not self.focused and x < 306 and y > (200 if self.top else 290):
            self.used.append(self.pointer)

    def keyDown(self, key, _pause=True):
        self.keys.append(key)
        if key == "enter":
            self.used.append(key)
        if self.focused and self.takesText:
            if key == "a" and self.keys[-2:-1] and self.keys[-2] in ("command", "ctrl"):
                self.selected = True
            elif key == "backspace":
                if self.clears:
                    self.text = "" if self.selected else self.text[:-1]
                self.selected = False
            elif key not in ("command", "ctrl", self.dropped):
                self.text += " " if key == "space" else key
                matches = self.matches()
                if matches:
                    self.top = ITEMS.index(matches[0])
        self.onKey(key)

    def matches(self):
        return [name for name in ITEMS if self.text.lower() in name.lower()] if self.text else []

    def scroll(self, clicks, *args):
        self.scrolls += 1
        self.top = 0 if clicks > 0 else min(len(ITEMS) - 1, self.top + 1)

    def lines(self):
        """(text, left, right, y) of everything on screen. Four rows fit."""
        lines = [] if self.top else [("Inventory", 101, 216, 192), ("Grid View", 61, 124, 272)]
        if self.hasBox:
            lines.append((self.text or "Q Search", 157, 217, self.box[1]))
        suggestions = self.matches() or ["No items match"] if self.text else []
        lines += [(name, 155, 245, self.box[1] + 29 + 24 * row) for row, name in enumerate(suggestions)]
        return lines + [(name, 150, 250, 330 + 90 * row) for row, name in enumerate(ITEMS[self.top:self.top + 4])]


@pytest.fixture
def game(monkeypatch):
    game = Game()
    run = SimpleNamespace(value=2)
    game.run = run
    monkeypatch.setattr(sleep_module, "_run_state", run)
    monkeypatch.setattr(keyboard_module, "_held", [])
    monkeypatch.setattr(inventory_search, "KEY_INTERVAL", 0)

    def shortcutDown(key, _pause=True):
        game.shortcuts.append(key)
        game.keyDown(key)

    release = lambda key, _pause=True: None
    monkeypatch.setattr(keyboard_module, "pag", SimpleNamespace(keyDown=game.keyDown, keyUp=release))
    monkeypatch.setattr(keyboard_module, "keys", SimpleNamespace(keyDown=shortcutDown, keyUp=release))
    if hasattr(keyboard_module, "robloxWindowGone"):
        monkeypatch.setattr(keyboard_module, "robloxWindowGone", lambda: False)

    mouse = SimpleNamespace(moveTo=lambda x, y: setattr(game, "pointer", (x, y)), moveBy=lambda *a, **k: None,
                            click=game.click, scroll=game.scroll)
    monkeypatch.setattr(inventory, "mouse", mouse)
    monkeypatch.setattr(inventory_search, "mouse", mouse)
    monkeypatch.setattr(inventory, "sleep", lambda seconds: None)
    monkeypatch.setattr(inventory.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(inventory_search, "raw_time", SimpleNamespace(
        sleep=lambda seconds: None, monotonic=inventory_search.raw_time.monotonic))
    monkeypatch.setattr(inventory, "uncheckGridView", lambda window: False)

    def shot(x, y, w, h):
        image = Image.new("RGB", (w, h), "white")
        image.info["region"] = (x, y, w, h)
        return image

    def ocrRead(image):
        x, y, w, h = image.info["region"]
        return [([(left - x, line - y - 8), (right - x, line - y - 8), (right - x, line - y + 8), (left - x, line - y + 8)], (text, 1))
                for text, left, right, line in game.lines()
                # a blanked line can't be read
                if x <= left < x + w and y <= line < y + h and image.getpixel((left - x, line - y)) != (0, 0, 0)]

    for module in (inventory, inventory_search):
        monkeypatch.setattr(module, "mssScreenshot", shot)
        monkeypatch.setattr(module, "mssScreenshotNP", lambda x, y, w, h: np.full((h, w, 4), game.top, np.uint8))
    monkeypatch.setattr(inventory, "average_hash", lambda image: game.top)
    monkeypatch.setattr(inventory.ocr, "ocrRead", ocrRead)
    return game


class Host(inventory.InventoryMixin, PlanterMixin):
    robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=900, multi=1)
    run = None
    questMenuOpen = False

    def __init__(self):
        self.setdat = {}
        self.logger = SimpleNamespace(webhook=lambda *a, **k: None)

    def inventoryInteraction(self):
        return nullcontext()

    def checkPauseAndWait(self, stop_event=None):
        return sleep_module.is_stopped()

    def moveMouseToDefault(self):
        pass

    def adjustImage(self, folder, name):
        raise FileNotFoundError(name)


def rowOf(game, name):
    return (40, 330 + 90 * ITEMS[game.top:].index(name) - 15)


def left(game):
    """The box is empty, nothing has the focus, and no item was clicked or used on the way."""
    return (game.text, game.focused, game.used) == ("", False, [])


@pytest.mark.parametrize("item, row", [
    ("glitter", "Glitter"), ("ticketplanter", "Ticket Planter"), ("blueclayplanter", "Blue Clay Planter"),
    ("heattreatedplanter", "Heat-Treated Planter"), ("ticket", "Ticket")])
def test_jumps_to_the_item_and_leaves_the_box_empty(game, item, row):
    assert Host().findItemInInventory(item) == rowOf(game, row)
    assert game.scrolls == 0 and left(game)
    assert "enter" not in game.keys and "esc" not in game.keys


def test_a_name_other_items_share_still_finds_the_exact_item(game, monkeypatch):
    # "treat" jumps to Star Treat, with Treat further down
    assert Host().findItemInInventory("treat") == rowOf(game, "Treat")
    assert game.scrolls and left(game)


def test_searches_again_from_where_the_box_moved_to(game):
    host = Host()
    host.findItemInInventory("blueclayplanter")
    assert game.box[1] == 184
    assert host.findItemInInventory("glitter") == rowOf(game, "Glitter")
    assert game.scrolls == 0 and left(game)


@pytest.mark.parametrize("setup", [
    lambda game, host: setattr(game, "hasBox", False),
    lambda game, host: setattr(game, "takesText", False),
    lambda game, host: host.setdat.update(pause_keybind="L"),
    lambda game, host: keyboard_module._held.append(keyboard_module._Hold("w")),
])
def test_scrolls_when_it_cannot_type(game, setup):
    host = Host()
    setup(game, host)
    assert host.findItemInInventory("glitter") == rowOf(game, "Glitter")
    assert game.scrolls and left(game)


def test_types_only_one_letter_when_typing_does_not_take(game):
    game.takesText = False
    Host()._jumpToItem("glitter")
    assert [key for key in game.keys if key not in ("command", "ctrl", "a", "backspace")] == ["g"]


def test_clears_the_box_with_the_input_the_game_listens_to(game):
    Host()._jumpToItem("glitter")
    assert game.shortcuts[1:] == ["a", "backspace"]


@pytest.mark.parametrize("reopenClears", [True, False])
@pytest.mark.parametrize("item, row", [("blueclayplanter", "Blue Clay Planter"), ("heattreatedplanter", "Heat-Treated Planter")])
def test_a_box_that_stays_full_is_never_taken_for_the_item(game, reopenClears, item, row):
    game.clears, game.reopenClears = False, reopenClears
    assert Host().findItemInInventory(item) == rowOf(game, row)
    assert game.scrolls and not game.focused and game.used == []


@pytest.mark.parametrize("reopenClears", [True, False])
def test_a_missing_planter_is_not_found_in_a_box_that_stays_full(game, reopenClears, monkeypatch):
    monkeypatch.setattr(inventory_search, "_CERTAIN_NAMES", set())
    game.clears, game.reopenClears = False, reopenClears
    host = Host()
    assert host.findItemInInventory("petalplanter") is None
    assert host.findItemByName("Petal Planter") is None


@pytest.mark.parametrize("canType", [True, False])
@pytest.mark.parametrize("search", ["findItemInInventory", "findItemByName"])
def test_text_left_by_an_earlier_run_is_not_the_item(game, monkeypatch, search, canType):
    monkeypatch.setattr(inventory_search, "_CERTAIN_NAMES", set())
    game.text = "petal planter"
    host = Host()
    host._canTypeInInventory = lambda text: canType
    assert getattr(host, search)("Petal Planter") is None
    assert left(game)


def test_a_box_that_stays_full_is_not_shown_by_finditem(game):
    game.clears = game.reopenClears = False
    name, _row = Host().findItemByName("Blue Clay Planter")
    assert name == "Blue Clay Planter" and game.scrolls


def test_no_match_for_a_certain_name_skips_the_scroll(game):
    assert Host().findItemInInventory("petalplanter") is None
    assert game.scrolls == 0 and left(game)


def test_the_box_shows_every_letter_typed_for_a_planter():
    assert {name for name in inventory_search._CERTAIN_NAMES if len(inventory_search.searchText(name)) > 15} == set()


@pytest.mark.parametrize("typed, nothing", [
    ("Q, pesticide x", True), ("pesticide]", True), ("sticide", False), ("ide", False), ("pestcide", False),
    ("pesticide planter", False), ("Q Search", False)])
def test_no_match_counts_only_with_the_whole_name_in_the_box(monkeypatch, typed, nothing):
    monkeypatch.setattr(inventory_search, "mssScreenshot", lambda *region: None)
    monkeypatch.setattr(inventory_search.ocr, "ocrRead", lambda image: [(None, (typed, 1)), (None, ("No items match", 1))])
    assert Host()._gameFindsNothing("pesticide") is nothing


@pytest.mark.parametrize("wanted, others", [
    ("Pesticide Planter", ["Sticker Planter", "Festive Planter", "Plastic Planter"]),
    ("Ticket Planter", ["Sticker Planter"]), ("Red Clay Planter", ["Blue Clay Planter"])])
def test_a_missing_planter_is_not_taken_for_another_one(game, monkeypatch, wanted, others):
    monkeypatch.setitem(globals(), "ITEMS", ["Glitter", "Oil"] + others)
    game.hasBox = False
    assert Host().findItemByName(wanted) is None
    assert Host()._findItemInInventoryByText(wanted) is None
    host = Host()
    assert host.findItemByName("Stiker Plantr")[0] == "Sticker Planter" if "Sticker Planter" in others else True


def test_no_match_after_a_lost_letter_still_scrolls(game):
    game.dropped = "y"
    # not NO_MATCH, so the search goes on
    assert Host()._jumpToItem("blueclayplanter") is True
    assert Host().findItemInInventory("blueclayplanter") == rowOf(game, "Blue Clay Planter")


def test_scrolls_when_nothing_matches(game, monkeypatch):
    monkeypatch.setitem(inventory_search._SEARCH_NAMES, "blueclayplanter", "zzzz")
    monkeypatch.setattr(inventory_search, "_CERTAIN_NAMES", set())
    assert Host().findItemInInventory("blueclayplanter") == rowOf(game, "Blue Clay Planter")
    assert game.scrolls and left(game)


def test_never_types_from_a_helper_thread(game):
    found = []
    thread = threading.Thread(target=lambda: found.append(Host().findItemInInventory("glitter")))
    thread.start()
    thread.join()
    assert found == [rowOf(game, "Glitter")]
    assert game.keys == []


@pytest.mark.parametrize("state", [0, 6])
@pytest.mark.parametrize("letter", ["g", "i", "r"])
def test_stop_or_pause_while_typing_empties_and_leaves_the_box(game, state, letter):
    game.onKey = lambda key: setattr(game.run, "value", state) if key == letter else None
    Host()._jumpToItem("glitter")
    assert left(game)


def test_an_error_while_typing_empties_and_leaves_the_box(game):
    host = Host()

    def fail():
        raise ValueError

    host._waitForInventoryToSettle = fail
    with pytest.raises(ValueError):
        host._jumpToItem("glitter")
    assert left(game)


@pytest.mark.parametrize("capture, spot", [("top", 272), ("scrolled", 185), ("typed", None)])
def test_finds_the_box_in_real_captures(monkeypatch, capture, spot):
    image = Image.open(TESTS / f"inventory-search-{capture}.png").convert("RGB")
    monkeypatch.setattr(inventory_search, "mssScreenshot", lambda x, y, w, h: image.crop((0, 0, w, h)))
    found = Host()._findEmptySearchBox()
    assert found is None if spot is None else 165 < found[0] < 260 and abs(found[1] - spot) <= 3


def test_finds_the_planter_in_a_real_capture_after_the_box_is_left(monkeypatch):
    image = Image.open(TESTS / "inventory-search-scrolled.png").convert("RGB")
    monkeypatch.setattr(inventory, "mssScreenshot", lambda x, y, w, h: image.crop((x, y - 90, x + w, y - 90 + h)))
    host = Host()
    host.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1920, mh=690, multi=1)
    x, y = host._visibleItemPosition("plasticplanter", None)
    assert x == 40 and 440 <= y <= 475


def test_other_threads_wait_with_their_keys_while_text_is_typed(game):
    with keyboard_module.typing_text() as allowed:
        assert allowed
        thread = threading.Thread(target=keyboard_module._waitForTyping, daemon=True)
        thread.start()
        thread.join(0.05)
        assert thread.is_alive()
    thread.join(2)
    assert not thread.is_alive()


def test_a_rejoin_looks_for_the_box_again(game):
    host = Host()
    host.serverGeneration = 0
    game.hasBox = False
    host.findItemInInventory("glitter")
    host.findItemInInventory("glitter")
    assert not host.inventorySearchAvailable()
    host.serverGeneration = 1
    assert host.inventorySearchAvailable()


def test_finditem_uses_the_box(game):
    name, row = Host().findItemByName("Paper Planter")
    assert name == "Paper Planter" and row.width == 310
    assert game.scrolls == 0 and left(game)


@pytest.mark.parametrize("available", [True, False])
def test_a_planter_search_waits_for_the_walk_when_it_can_type(monkeypatch, available):
    class Placed(Exception):
        pass

    host, searchedOn, walkSearch = Host(), [], []
    host.hourlyReport = SimpleNamespace(addHourlyStat=lambda *args: None)
    host.getPlanterHotbarSlot = lambda planter: 0
    host.blueTextScreen = lambda: None
    host.inventorySearchAvailable = lambda: available
    host.refindPlanterInInventory = lambda name: None

    def walk(planter, field, method, afterCannon):
        walkSearch.append(afterCannon is not None)
        if afterCannon:
            afterCannon()
        return True

    def find(name, stop_event=None):
        searchedOn.append(threading.current_thread() is threading.main_thread())
        host.planterCoords = (3, 4)

    def use(x, y):
        raise Placed

    host.goToPlanter, host.findPlanterInInventory, host.useItemInInventory = walk, find, use
    with pytest.raises(Placed):
        host.placePlanter("Paper", "sunflower", False)
    assert walkSearch == [not available] and searchedOn == [available]
