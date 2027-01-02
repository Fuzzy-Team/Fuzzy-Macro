import threading
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from modules.controls import keyboard as keyboard_module
from modules.controls import sleep as sleep_module
from modules.macro import inventory, inventory_search, planters, shift_lock
from modules.macro.planters import PlanterMixin
from modules.macro.shift_lock import ShiftLockMixin

ITEMS = ["Ticket", "Star Treat", "Glitter", "Paper Planter", "Ticket Planter", "Blue Clay Planter", "Heat-Treated Planter", "Treat"]
TESTS = Path(__file__).parent


class Game:
    """An inventory whose Search box works as captured on Windows: typing scrolls to the first match and
    pins the box to the top, a drop-down lists the matches, and Enter uses the item."""
    def __init__(self):
        self.hasBox, self.takesText = True, True
        self.clears, self.reopenClears, self.dropped = True, True, ""
        self.shortcuts, self.events = [], []
        self.inFront, self.missedClick, self.readable = True, False, True
        self.asked, self.prompt, self.answers = 0, None, []
        self.text, self.focused, self.selected, self.top = "", False, False, 0
        self.pointer, self.keys, self.scrolls, self.used = (0, 0), [], 0, []
        self.onKey = lambda key: None
        self.opened, self.onWait, self.elsewhere = [], lambda: None, []

    @property
    def box(self):
        return (200, 184 if self.top else 272)

    def click(self):
        if not self.inFront:
            self.elsewhere.append("click")
            return
        x, y = self.pointer
        if y < 150:  # the menu buttons
            self.focused = False
            if x == 30 and self.reopenClears:
                self.text = ""
            return
        self.focused = not self.missedClick and self.hasBox and 154 <= x <= 262 and abs(y - self.box[1]) < 10
        # Rows scrolled under the pinned header still take a click there, as on a Mac's Retina screen
        if not self.focused and x < 306 and y > (169 if self.top else 290):
            self.used.append(self.pointer)

    def keyDown(self, key, _pause=True):
        self.keys.append(key)
        self.events.append(("down", key))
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
        if not self.inFront:
            self.elsewhere.append("scroll")
            return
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

    def release(key, _pause=True):
        game.events.append(("up", key))

    def inFront():
        game.asked += 1
        return game.inFront

    for module in (keyboard_module, inventory_search):
        monkeypatch.setattr(module, "robloxTakesText", inFront)
    monkeypatch.setattr(inventory_search, "appManager", SimpleNamespace(
        openApp=lambda app: game.opened.append(app)))
    monkeypatch.setattr(inventory_search, "sleep", lambda seconds: game.onWait())
    monkeypatch.setattr(keyboard_module, "pag", SimpleNamespace(keyDown=game.keyDown, keyUp=release))
    monkeypatch.setattr(keyboard_module, "keys", SimpleNamespace(keyDown=shortcutDown, keyUp=release))
    mouse = SimpleNamespace(moveTo=lambda x, y: setattr(game, "pointer", (x, y)), moveBy=lambda *a, **k: None,
                            click=game.click, scroll=game.scroll)
    mouse.clickToLeaveText = lambda x, y: (mouse.moveTo(x, y), mouse.click())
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
        if not game.readable:
            return []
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

    def _noButton(self):
        return None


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


def unreadable(game, host):
    game.missedClick = True
    game.onKey = lambda key: setattr(game, "readable", False)


@pytest.mark.parametrize("setup", [
    lambda game, host: setattr(game, "missedClick", True), lambda game, host: setattr(game, "takesText", False), unreadable])
def test_a_missed_click_sends_no_key_that_moves_the_player(game, setup):
    host = Host()
    setup(game, host)
    assert host._jumpToItem("smooth dice") is False
    assert set(game.keys) == {"z", "backspace"} and not game.focused


def test_every_key_goes_up_before_the_next_and_the_shortcut_in_reverse(game):
    Host()._jumpToItem("blueclayplanter")
    control = inventory_search.SELECT_ALL[0]
    tap = lambda key: [("down", key), ("up", key)]
    clear = [("down", control), ("down", "a"), ("up", "a"), ("up", control)] + tap("backspace")
    typed = [event for char in "blue clay" for event in tap("space" if char == " " else char)]
    assert game.events == tap("z") * 4 + clear + typed + clear


def test_a_key_that_fails_to_release_does_not_hold_the_others(monkeypatch):
    released = []

    def keyUp(key, _pause=True):
        released.append(key)
        if key == "a":
            raise OSError

    monkeypatch.setattr(sleep_module, "_run_state", None)
    monkeypatch.setattr(keyboard_module, "robloxTakesText", lambda: True)
    monkeypatch.setattr(keyboard_module, "keys", SimpleNamespace(keyDown=lambda key, _pause=True: None, keyUp=keyUp))
    with pytest.raises(OSError):
        keyboard_module.keyboard.tapKeys([("ctrl", "a")], 0)
    assert released == ["a", "ctrl"]


@pytest.mark.parametrize("letter", [None, "z", "g", "r"])
def test_nothing_is_typed_or_clicked_into_another_app(game, letter):
    host = Host()
    if letter is None:
        game.inFront = False
    clicked = []

    def switch(key):
        if key == letter:
            game.inFront = False
            clicked.append(game.pointer)
            game.keys.append("switched")

    game.onKey = switch
    host._jumpToItem("glitter")
    assert game.keys[-1:] == ([] if letter is None else ["switched"])
    # nothing moved the pointer away for the click that leaves the box
    assert game.pointer == ((0, 0) if letter is None else clicked[-1])


@pytest.mark.parametrize("search", ["findItemInInventory", "findItemByName"])
@pytest.mark.parametrize("letter", ["z", "g", "r"])
def test_waits_for_roblox_before_recovering_from_another_app(game, search, letter):
    game.onKey = lambda key: setattr(game, "inFront", False) if key == letter and not game.waits else None
    game.waits = 0

    def wait():
        game.waits += 1
        game.inFront = game.waits > 45

    game.onWait = wait
    assert getattr(Host(), search)("glitter")
    assert game.elsewhere == [] and game.opened == ["Roblox"] * 2
    assert left(game)


@pytest.mark.parametrize("search", ["findItemInInventory", "findItemByName"])
def test_stop_while_another_app_is_in_front_sends_it_nothing(game, search):
    game.onKey = lambda key: setattr(game, "inFront", False) if key == "g" else None
    game.onWait = lambda: setattr(game.run, "value", 0)
    host = Host()
    host.run = game.run
    assert getattr(host, search)("glitter") is None
    assert game.elsewhere == []


@pytest.mark.parametrize("search", ["findItemInInventory", "findItemByName"])
@pytest.mark.parametrize("letter", [None, "z", "g"])
def test_roblox_closing_ends_the_search_without_touching_another_app(game, search, letter):
    host = Host()
    host._searchFromAnyThread = True
    shots = []
    game.onKey = lambda key: setattr(game, "inFront", False) if key == letter else None
    if letter is None:
        # it closes as soon as the inventory was opened
        host.toggleInventory = lambda mode: setattr(game, "inFront", False)
    host._visibleItemPosition = lambda *args: shots.append(1)
    host._clickInventoryAndScrollToTop = lambda *args, **kwargs: shots.append(1)
    assert getattr(host, search)("glitter") is None
    assert game.elsewhere == shots == [] and game.opened == ["Roblox"] * inventory_search.FRONT_TRIES


def test_logs_what_the_box_read_when_a_missing_planter_was_not_confirmed(game, monkeypatch):
    logged = []
    monkeypatch.setattr(inventory_search.terminal, "info", logged.append)
    host = Host()
    host._gameFindsNothing = lambda text=None, lines=None, lastLetterErased=False: text is None
    host.findItemInInventory("petalplanter")
    line = next(line for line in logged if "did not show" in line)
    assert line.count("petal plante") == 1 + inventory_search.NO_MATCH_READS and "no items match" in line


def test_asks_for_the_front_app_before_every_key(game):
    Host()._jumpToItem("glitter")
    taps = len([event for event in game.events if event[0] == "up" and event[1] not in ("command", "ctrl")])
    assert game.asked >= taps - 2  # a shortcut is one tap


def test_clears_the_box_with_the_input_the_game_listens_to(game):
    Host()._jumpToItem("glitter")
    assert [key for key in game.shortcuts if key not in ("command", "ctrl")] == ["a", "backspace"] * 2


@pytest.mark.parametrize("settings, allowed", [
    ({"alarms": [{"id": "1", "keybind": "G"}]}, False), ({"alarms": [{"id": "1", "keybind": "K"}]}, True),
    ({"alarms": [{"id": "1", "keybind": ""}, None]}, True), ({"alarms": None}, True), ({"pause_keybind": "Z"}, False),
    ({"pause_keybind": "+".join(inventory_search.SELECT_ALL)}, False), ({"stop_keybind": "F3"}, True)])
def test_hotkeys_and_alarm_keys_that_typing_would_press(settings, allowed):
    host = Host()
    host.setdat = settings
    assert host._canTypeInInventory("glitter") is allowed


@pytest.mark.parametrize("row", ["Ticker Planter", "Sticket Planter"])
def test_a_label_that_fits_two_planters_is_neither(game, monkeypatch, row):
    monkeypatch.setitem(globals(), "ITEMS", ["Glitter", row])
    game.hasBox = False
    host = Host()
    for wanted in ("ticketplanter", "stickerplanter"):
        assert host._findItemInInventoryByText(wanted) is None
        assert host.findVisibleItemInInventory(wanted) is None
        assert host.findItemByName(wanted[:-7] + " planter") is None


def test_a_misread_letter_still_finds_a_planter_that_fits_no_other(game, monkeypatch):
    monkeypatch.setitem(globals(), "ITEMS", ["Glitter", "Plastlc Planter"])
    game.hasBox = False
    assert Host()._findItemInInventoryByText("plasticplanter") == rowOf(game, "Plastlc Planter")


@pytest.mark.parametrize("hasBox", [True, False])
@pytest.mark.parametrize("query, row", [
    ("Treat", "Treat"), ("treat", "Treat"), ("plast", "Plastic Planter"), ("Star Treat", "Star Treat"), ("clay planter", "Blue Clay Planter")])
def test_finditem_prefers_the_exact_name(game, monkeypatch, hasBox, query, row):
    monkeypatch.setitem(globals(), "ITEMS", ["Ticket", "Star Treat", "Glitter", "Oil", "Glue", "Enzymes", "Treat",
                                              "Paper Planter", "Plastic Planter", "Blue Clay Planter", "Coconut"])
    game.hasBox = hasBox
    assert Host().findItemByName(query)[0] == row


@pytest.mark.parametrize("hasBox", [True, False])
def test_finditem_prefers_the_exact_name_with_a_stack_count(game, monkeypatch, hasBox):
    monkeypatch.setitem(globals(), "ITEMS", ["Ticket", "Star Treat x1", "Glitter", "Oil", "Glue", "Enzymes", "Treat x12", "Coconut"])
    game.hasBox = hasBox
    assert Host().findItemByName("treat")[0] == "Treat x12"


def test_unticks_grid_view_once_the_list_is_at_the_top(game, monkeypatch):
    tops = []
    game.hasBox, game.top = False, 5
    monkeypatch.setattr(inventory, "uncheckGridView", lambda window: tops.append(game.top))
    assert Host()._findItemInInventoryByText("glitter") == rowOf(game, "Glitter")
    assert tops[-1] == 0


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
    ("Q, blue clay x", None), ("Q, blueclay x", None), ("Q, pesticide x", True), ("pesticide]", True), ("sticide", False), ("ide", False), ("pestcide", False),
    ("pesticide planter", False), ("Q Search", False)])
def test_no_match_counts_only_with_the_whole_name_in_the_box(monkeypatch, typed, nothing):
    monkeypatch.setattr(inventory_search, "mssScreenshot", lambda *region: None)
    monkeypatch.setattr(inventory_search.ocr, "ocrRead", lambda image: [(None, (typed, 1)), (None, ("No items match", 1))])
    if nothing is None:
        # without its space the game finds nothing either, even for a planter the player has
        assert Host()._gameFindsNothing("blue clay") is ("blue clay" in typed)
    else:
        assert Host()._gameFindsNothing("pesticide") is nothing


@pytest.mark.parametrize("line, exact", [
    ("blue clayy", False), ("bblue clay", False), ("blue clay", True), ("blue clayx", True), ("q blue clay x", True),
    ("qblue clay", True), ("blue clay ix", True), ("q blue clayl x", True), ("blue clay i x", True), ("blue clayyx", False), ("blue clay planter", False)])
def test_a_letter_typed_twice_is_not_the_planters_name(line, exact):
    assert Host()._gameFindsNothing("blue clay", [line, "no items match"]) is exact


def test_finditem_looks_past_a_longer_name_read_without_its_space(game, monkeypatch):
    monkeypatch.setitem(globals(), "ITEMS", ["StarTreat", "Glitter", "Oil", "Glue", "Enzymes", "Treat"])
    game.hasBox = False
    assert Host().findItemByName("Treat")[0] == "Treat"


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


@pytest.mark.parametrize("top", range(1, len(ITEMS)))
def test_leaving_a_scrolled_list_never_clicks_a_row(game, top):
    game.top = top
    Host()._jumpToItem("glitter")
    assert left(game)


@pytest.mark.parametrize("search", ["findItemInInventory", "findItemByName"])
def test_a_box_opened_while_leaving_is_answered_no(game, search):
    host = Host()
    boxes = [(1, 1)] * 2
    host._noButton = lambda: boxes[-1] if boxes else None

    def answerNo():
        game.answers.append("no")
        boxes.clear()

    host.clearBlockingPopups = answerNo
    assert getattr(host, search)("glitter")
    assert game.answers == ["no"] and game.scrolls == 0


def test_other_keys_wait_until_the_box_is_seen_empty(game):
    host, waiting = Host(), []
    host.moveMouseToDefault = lambda: waiting.append(keyboard_module._typingThread)
    host.findItemInInventory("glitter")
    assert threading.current_thread() in waiting
    assert keyboard_module._typingThread is None


@pytest.mark.parametrize("frames, nothing, reads", [
    ([["pesticide"], ["pesticide", "No items match"]], True, 2),
    ([["pestici|de", "No items match"], ["pesticide", "No items match"]], True, 2),
    ([["pesticide", "Pesticide Planter"]], False, 1), ([["pesticide"]] * 3, False, 3)])
def test_no_match_is_read_again_before_scrolling(game, monkeypatch, frames, nothing, reads):
    seen = []
    monkeypatch.setattr(inventory_search, "mssScreenshot", lambda *region: None)
    monkeypatch.setattr(inventory_search.ocr, "ocrRead",
                        lambda image: seen.append(1) or [(None, (line, 1)) for line in frames[len(seen) - 1]])
    assert Host()._noItemHas("pesticide") is nothing and len(seen) == reads


def cursorReadsAs(monkeypatch, letters):
    """The text reader takes the cursor behind the typed text for these letters."""
    read = inventory_search.ocr.ocrRead
    monkeypatch.setattr(inventory_search.ocr, "ocrRead", lambda image: [
        (bbox, (text + letters if bbox[0][0] == 7 and text[:1].islower() else text, conf)) for bbox, (text, conf) in read(image)])


@pytest.mark.parametrize("letters", ["f", "t", "k", "f x", "fx"])
def test_a_cursor_read_as_a_letter_does_not_hide_that_there_is_no_planter(game, monkeypatch, letters):
    cursorReadsAs(monkeypatch, letters)
    host = Host()
    assert host.findItemInInventory("petalplanter") is None
    assert host.inventoryHasNoMatch and game.scrolls == 0 and left(game)


@pytest.mark.parametrize("letters", ["", "f"])
@pytest.mark.parametrize("before, extra", [(0, "f"), (0, "ff"), (0, None), (1, "w"), (1, None), (2, "w"), (2, None)])
def test_a_planter_the_player_has_is_found_after_a_key_too_many(game, monkeypatch, letters, before, extra):
    """extra lands this many letters before the end. None repeats the letter in front of it."""
    cursorReadsAs(monkeypatch, letters)
    tap = keyboard_module.keyboard.tapKeys
    for item in sorted(inventory_search._CERTAIN_NAMES):
        text = inventory_search.searchText(item)
        monkeypatch.setitem(globals(), "ITEMS", ["Glitter", text.replace(" planter", "").title() + " Planter", "Treat"])
        typed = text[:len(text) - before]
        typed += (extra or typed[-1]) + text[len(text) - before:]

        def tapKeys(names, *args, **kwargs):
            sent = tap(names, *args, **kwargs)
            if game.text == text and names[-1] != "backspace":
                game.text = typed
            return sent

        monkeypatch.setattr(inventory_search.keyboard, "tapKeys", tapKeys)
        host = Host()
        assert host.findItemInInventory(item) == rowOf(game, ITEMS[1]), typed
        assert not host.inventoryHasNoMatch and left(game)


def test_a_lost_backspace_does_not_confirm_a_wrong_name():
    host = Host()
    nothing = lambda line: host._gameFindsNothing("petal planter", [line, "no items match"], lastLetterErased=True)
    assert nothing("petal plante") and nothing("petal plantef") and nothing("petal planter")
    assert not any(map(nothing, ("petal planterf", "petal planterf x", "petal plant", "ppetal plante", "petalplante")))


@pytest.mark.parametrize("has, searches, messages", [
    (False, 1, ["Could not find petalplanter in inventory"] * 2),
    (None, 2, ["Could not find petalplanter in inventory", "Could not find petalplanter in inventory (attempt 1) - retrying",
               "Could not find petalplanter in inventory", "Could not find petalplanter in inventory"])])
def test_a_planter_is_only_looked_for_again_when_the_game_gave_no_answer(game, monkeypatch, has, searches, messages):
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    if has is None:
        monkeypatch.setattr(inventory_search, "_CERTAIN_NAMES", set())
    host, logged, typed = Host(), [], []
    host.logger = SimpleNamespace(webhook=lambda title, text, *args, **kwargs: logged.append(text.split("\n")[0]))
    jump = host._jumpToItem
    host._jumpToItem = lambda item: typed.append(item) or jump(item)
    host.findPlanterInInventory("petal")
    assert host.planterCoords is None and len(typed) == searches and logged == messages


def test_an_earlier_answer_does_not_stop_the_search_for_another_planter(game, monkeypatch):
    monkeypatch.setattr(planters, "is_stopped", lambda: False)
    host = Host()
    host.findPlanterInInventory("petal")
    assert host.inventoryHasNoMatch
    answers = iter([None, (40, 300)])
    host._visibleItemPosition = lambda *args: next(answers)
    monkeypatch.setattr(host, "_clickInventoryAndScrollToTop", lambda *args, **kwargs: False)
    host.findPlanterInInventory("ticket")
    assert host.planterCoords == (40, 300)


@pytest.mark.parametrize("parts, query, found", [
    (("Pesticide", "Planter"), "Pesticide Planter", "Pesticide Planter"), (("Blue Clay", "Planter"), "Blue Clay Planter", "Blue Clay Planter"),
    (("Sticker", "Planter"), "Ticket Planter", None), (("Ticket", "Planter"), "Sticker Planter", None),
    (("Ticker", "Planter"), "Ticket Planter", None), (("Star", "Treat"), "Treat", "Star Treat")])
def test_a_row_read_in_two_parts_counts_as_one_name(game, monkeypatch, parts, query, found):
    game.hasBox = False

    def ocrRead(image):
        return [([(x, 240), (x + 60, 240), (x + 60, 260), (x, 260)], (text, 1)) for x, text in zip((120, 190), parts)]

    monkeypatch.setattr(inventory.ocr, "ocrRead", ocrRead)
    result = Host().findItemByName(query)
    assert (result and result[0]) == found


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
    monkeypatch.setattr(inventory_search, "mssScreenshot", lambda x, y, w, h: image.crop((x, y - 90, x + w, y - 90 + h)))
    found = Host()._findEmptySearchBox()
    assert found is None if spot is None else 165 < found[0] < 260 and abs(found[1] - spot) <= 3


def test_grid_view_beside_the_box_does_not_hide_it(game, monkeypatch):
    read = inventory.ocr.ocrRead

    def ocrRead(image):  # as on a Mac, where "Search" goes missing with Grid View in the picture
        found = read(image)
        texts = [text for _bbox, (text, _conf) in found]
        return [line for line in found if not ("Grid View" in texts and "Search" in line[1][0])]

    monkeypatch.setattr(inventory.ocr, "ocrRead", ocrRead)
    x, y = Host()._findEmptySearchBox()
    assert 165 < x < 260 and y == 272


@pytest.mark.parametrize("ask", [lambda host: host._noItemHas("pesticide"), lambda host: host._boxTookText()])
def test_no_match_is_read_without_the_half_covered_row_below_it(game, monkeypatch, ask):
    def ocrRead(image):  # as on a Mac with the box pinned to the top
        _x, y, _w, h = image.info["region"]
        return [(None, ("pesticide", 1)), (None, ("notty s match" if y + h > 240 else "No items match", 1))]

    monkeypatch.setattr(inventory_search.ocr, "ocrRead", ocrRead)
    assert ask(Host()) is True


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


def test_a_key_waiting_for_the_text_is_not_sent_after_stop(game):
    keyboard, sent = keyboard_module.keyboard(28, False, None), []
    game.onKey = sent.append
    waiting = [lambda: keyboard_module.keyboard.pagPress("3", lambda: True), lambda: keyboard.press("3"),
               lambda: keyboard_module.keyboard.keyDown("w"), lambda: keyboard.slowPress("e")]
    results = []
    with keyboard_module.typing_text():
        threads = [threading.Thread(target=lambda press=press: results.append(press()), daemon=True) for press in waiting]
        for thread in threads:
            thread.start()
        game.run.value = 0
        for thread in threads:
            thread.join(2)
    assert sent == [] and keyboard_module._held == []
    assert sorted(results, key=str) == [False, False, None, None]


def test_a_cleanup_key_still_goes_after_stop_once_the_text_is_done(game):
    keyboard = keyboard_module.keyboard(28, False, None)
    with keyboard_module.typing_text():
        thread = threading.Thread(target=lambda: keyboard.press("shift", cleanup=True), daemon=True)
        thread.start()
        game.run.value = 0
        thread.join(0.05)
        assert game.keys == []
    thread.join(2)
    assert game.keys == ["shift"]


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

    def use(name, x, y):
        raise Placed

    host.goToPlanter, host.findPlanterInInventory, host.useItemInInventory = walk, find, use
    with pytest.raises(Placed):
        host.placePlanter("Paper", "sunflower", False)
    assert walkSearch == [not available] and searchedOn == [available]


# Another app in front

class GatheringHost(ShiftLockMixin, Host):
    """A gather with shift lock on. Shift toggles it in the game, and only when Roblox is in front. The camera shows it
    even behind another app."""
    inventoryInteraction = inventory.InventoryMixin.inventoryInteraction
    died = talkingToQuestGiver = False

    def __init__(self, game, monkeypatch):
        super().__init__()
        self.game, self.run, self.isGathering = game, game.run, True
        self._inventoryInteractionLock, self._gatherInputLock = threading.RLock(), threading.RLock()
        self._gatherShiftLockEnabled = game.shiftLock = True
        self.held, self.messages, self.onDetect = True, [], lambda: None
        self.keyboard = SimpleNamespace(press=self.press)
        self.logger = SimpleNamespace(webhook=lambda title, text, *a, **k: self.messages.append(text))
        monkeypatch.setattr(shift_lock, "mouse", SimpleNamespace(moveTo=lambda *a: self.sent("move")))
        monkeypatch.setattr(inventory.mouse, "mouseUp", lambda: setattr(self, "held", False), raising=False)
        monkeypatch.setattr(inventory.mouse, "mouseDown", self.mouseDown, raising=False)

    def sent(self, what):
        if not self.game.inFront:
            self.game.elsewhere.append(what)

    def press(self, key, cleanup=False):
        self.sent(key)
        if key == "shift" and self.game.inFront:
            self.game.shiftLock = not self.game.shiftLock

    def mouseDown(self):
        self.sent("button")
        self.held = True

    def moveMouseToDefault(self):
        self.sent("move")

    def _detect_shift_lock_state_with_retries(self):
        state = self.game.shiftLock
        self.onDetect()
        return {"state": state}


def leaves(game, when):
    """Another app comes to the front before the search, or at a letter of it, and stays there."""
    if when is None:
        game.inFront = False
    game.onKey = lambda key: setattr(game, "inFront", False) if key == when else None


SEARCHES = [lambda host: host.findItemInInventory("glitter"), lambda host: host.useItemInInventory("glitter"),
            lambda host: host.findItemByName("glitter"), lambda host: host.findPlanterInInventory("ticket")]


@pytest.mark.parametrize("search", SEARCHES)
@pytest.mark.parametrize("when", [None, "z", "t"])
def test_a_cancelled_search_sends_no_click_or_key_even_while_cleaning_up(game, monkeypatch, search, when):
    host = GatheringHost(game, monkeypatch)
    leaves(game, when)
    assert not search(host)
    host.toggleInventory("close")  # what the callers do next
    assert game.elsewhere == [] and not host.held
    assert host.inventorySearchCancelled and not host._inventoryUsing
    assert host._gatherLostRoblox and host._gatherShiftLockEnabled is game.shiftLock is (when is None)
    assert not any("Could not find" in message for message in host.messages)


@pytest.mark.parametrize("search", SEARCHES)
def test_roblox_leaving_while_shift_lock_is_looked_for_keeps_the_key(game, monkeypatch, search):
    host = GatheringHost(game, monkeypatch)
    host.onDetect = lambda: setattr(game, "inFront", False)
    assert not search(host)
    assert game.elsewhere == [] and not host.held and host._gatherLostRoblox
    assert host._gatherShiftLockEnabled is game.shiftLock is True


@pytest.mark.parametrize("search", SEARCHES)
def test_a_gather_that_is_ending_does_not_search_again(game, monkeypatch, search):
    host = GatheringHost(game, monkeypatch)
    leaves(game, None)
    host.useItemInInventory("glitter")
    game.inFront, typed = True, len(game.keys)
    assert not search(host)
    assert host.inventorySearchCancelled and not host.held and len(game.keys) == typed
    host.isGathering = False
    assert host.findItemInInventory("glitter")  # the next task searches as usual


@pytest.mark.parametrize("search", SEARCHES + [
    lambda host: host.useItemInInventory("glitter", 10, 200), lambda host: host.findVisibleItemInInventory("glitter")])
@pytest.mark.parametrize("end", ["gives up", "stop"])
def test_a_first_wait_that_fails_is_the_only_one(game, monkeypatch, search, end):
    host = GatheringHost(game, monkeypatch)
    host._visibleItemPosition = lambda *args: None
    leaves(game, None)
    waits, limit = [], inventory_search.FRONT_SECONDS * 2 * inventory_search.FRONT_TRIES

    def wait():
        waits.append(1)
        if end == "stop":
            game.run.value = 0
        game.inFront = len(waits) > limit  # back during what would be a second wait

    game.onWait = wait
    assert not search(host)
    assert len(waits) == (1 if end == "stop" else limit)
    assert game.keys == game.elsewhere == [] and game.pointer == (0, 0) and not host.held
    assert host._gatherLostRoblox and game.shiftLock


def test_no_mouse_press_when_roblox_leaves_during_the_pointer_move(game, monkeypatch):
    host = GatheringHost(game, monkeypatch)
    # shift lock is back on by the last move, the one before the press
    host.moveMouseToDefault = lambda: setattr(game, "inFront", not game.shiftLock)
    assert host.findItemInInventory("glitter")
    assert game.elsewhere == [] and not host.held and host._gatherLostRoblox


@pytest.mark.parametrize("end", ["stop", "leave"])
def test_nothing_is_pressed_after_a_stop_or_another_app_during_the_restore(game, monkeypatch, end):
    host = GatheringHost(game, monkeypatch)
    enable = host.enableShiftLock

    def enableThen():
        enable()
        game.run.value, game.inFront = (0, True) if end == "stop" else (game.run.value, False)

    host.enableShiftLock = enableThen
    host.findItemInInventory("glitter")
    assert game.elsewhere == [] and not host.held and host._gatherShiftLockEnabled is game.shiftLock is True


def test_a_search_that_works_restores_the_gather_click_and_shift_lock(game, monkeypatch):
    host = GatheringHost(game, monkeypatch)
    assert host.findItemInInventory("glitter")
    assert host.held and game.shiftLock and host._gatherShiftLockEnabled and not host._gatherLostRoblox


def test_a_skip_while_waiting_for_roblox_sends_the_other_app_nothing(game, monkeypatch):
    host = GatheringHost(game, monkeypatch)
    leaves(game, "z")

    def skip(stop_event=None):
        if not game.inFront:
            raise sleep_module.InterruptRequested("skip")
        return False

    host.checkPauseAndWait = skip
    with pytest.raises(sleep_module.InterruptRequested):
        host.useItemInInventory("glitter")
    assert game.elsewhere == [] and not host.held


def test_finditem_does_not_open_the_inventory_in_another_app(game):
    host = Host()
    leaves(game, None)
    message, image = host.findItemReport("glitter")
    assert game.elsewhere == [] and image is None and "not in front" in message


def test_a_cancelled_quest_item_is_not_marked_as_missing(game, monkeypatch):
    from modules.macro.quests import QUEST_ITEMS, QuestMixin

    host = GatheringHost(game, monkeypatch)
    item, (_name, _setting, when) = next(iter(QUEST_ITEMS.items()))
    objective = {"id": "row", "objective": item, "remaining": 1, "giver": "black bear"}
    host.questItemShort, host.questItemUses = {}, {}
    host.pendingQuestObjectives = lambda kind: [objective]
    host.questItemsLeft = lambda objective: 1
    monkeypatch.setattr("modules.macro.quests.quest_item", lambda objective: item)
    leaves(game, None)
    QuestMixin.useQuestItems(host, when)
    assert host.questItemShort == {} and game.elsewhere == []
    game.inFront = True
    host.useItem = lambda name: False
    host.inventorySearchCancelled = False
    QuestMixin.useQuestItems(host, when)
    assert "row" in host.questItemShort


# Text read in pieces

@pytest.mark.parametrize("lines, nothing", [
    (["pesticide", "no items", "match"], True), (["pesticide", "no", "items", "match"], True), (["pesti cide", "no items match"], False),
    (["pesticide", "no items", "pesticide planter"], False), (["pesticide", "pesticide planter", "match"], False),
    (["pesticide", "no items", "matches"], False), (["pesticide", "no items", "candy planter", "match"], False)])
def test_a_message_read_in_parts_still_counts(lines, nothing):
    assert Host()._gameFindsNothing("pesticide", lines) is nothing


def test_a_name_read_in_parts_still_counts():
    assert Host()._gameFindsNothing("blue clay", ["q blue", "clay x", "no items match"]) is True


def test_parts_are_joined_left_to_right_whatever_order_they_were_read_in(monkeypatch):
    def box(text, left, top):
        return [(left, top), (left + 40, top), (left + 40, top + 16), (left, top + 16)], (text, 1)

    monkeypatch.setattr(inventory_search, "mssScreenshot", lambda *region: None)
    monkeypatch.setattr(inventory_search.ocr, "ocrRead",
                        lambda image: [box("match", 60, 38), box("pesticide", 5, 10), box("No items", 5, 40)])
    assert Host()._readTypedArea() == ["pesticide", "no items", "match"]
    monkeypatch.setattr(inventory_search.ocr, "ocrRead", lambda image: [[[""], ["", 0]]])
    assert Host()._readTypedArea() == []
