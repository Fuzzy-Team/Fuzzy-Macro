"""The Search box above the inventory list. Typing a name scrolls the list to the first item that
contains it. Servers without the box, and anything that goes wrong here, fall back to scrolling
(modules/macro/inventory.py)."""
import re
import sys
import threading
import time as raw_time

import cv2
from PIL import Image

import modules.controls.mouse as mouse
import modules.screen.ocr as ocr
from modules.controls.hotkeys import normalize_key_name, parse_keybind
from modules.controls.keyboard import keyboard, typing_text
from modules.controls.sleep import check_run_state, sleep
from modules.logging import terminal
from modules.macro.game_data import allPlanters
from modules.macro.planters import compactText
from modules.misc import appManager
from modules.misc.appManager import robloxTakesText
from modules.misc.imageManipulation import average_hash
from modules.screen import virtual_display
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP

# In points from the left and top of the Roblox window, from Windows captures
# The box, both above an unscrolled list and pinned to the top. The Grid View box to its left can keep "Search" from being read.
HEADER_LEFT, HEADER_TOP, HEADER_WIDTH, HEADER_HEIGHT = 150, 90, 160, 210
CLICK_LEFT_OF_END = 15   # from the right end of the word "Search" to a spot inside the box
# A click here leaves the box. It is on the scroll bar's strip, beside the rows wherever the list is. The header isn't
# safe: rows scrolled under it still take the click.
LEAVE_SPOT = (312, 200)
# Never press Enter in the box: it uses the item. Escape opens the Roblox menu if the box isn't focused.
SELECT_ALL = ("command", "a") if sys.platform == "darwin" else ("ctrl", "a")
KEY_INTERVAL = 0.03
PROBE = "zzzz"           # no item has this, and Z does nothing in the game, so it can be typed without the focus
MESSAGE_BOTTOM = 330     # the first line of the drop-down ends above this in both positions
PINNED_MESSAGE_BOTTOM = 235  # the same with the box pinned to the top, above the half-covered row that can garble it
TYPED_AREA = (150, 160, 310, 440)  # left, top, right, bottom of the box and its drop-down, in both positions
JUMP_SECONDS = 0.15      # the list starts to move about 0.1 seconds after a letter
SETTLE_SECONDS = 1
NO_MATCH_READS = 3
FRONT_SECONDS = 10       # how long another app stays in front before Roblox is brought back
FRONT_TRIES = 6
FAILURES_ALLOWED = 2     # searches in a row without a working box, before this server's searches only scroll

# The box needs the game's own spacing. Names that may have a hyphen are searched by the part after it.
_SEARCH_NAMES = {compactText(name) + "planter": name.replace("_", " ") + " planter" for name in allPlanters}
_SEARCH_NAMES.update({
    # The box shows about 15 letters, and all of them have to be visible to trust "No items match"
    "pesticideplanter": "pesticide", "hydroponicplanter": "hydroponic",
    "redclayplanter": "red clay", "blueclayplanter": "blue clay",
    "planterofplentyplanter": "planter of plenty", "heattreatedplanter": "treated planter",
    "jellybean": "jelly bean", "jellybeans": "jelly bean", "microconverter": "converter",
    "boxofrogs": "frogs", "7prongedcog": "pronged cog",
})
# Planters whose spelling in the game is certain, so "No items match" means the player has none
_CERTAIN_NAMES = {compactText(name) + "planter" for name in allPlanters} - {"heattreatedplanter", "planterofplentyplanter"}
PLANTER_ITEMS = _CERTAIN_NAMES | {"heattreatedplanter", "planterofplenty"}
NO_MATCH = "no match"
CANCELLED = "cancelled"    # nothing may be clicked or scrolled anymore


def searchText(itemName):
    """What to type for an item, in lower case with its spaces."""
    return _SEARCH_NAMES.get(compactText(itemName), str(itemName).lower().strip())


def _inReadingOrder(boxes):
    """The text OCR read, row by row and left to right. Without positions, the order it came in."""
    boxes = [(bbox, text) for bbox, (text, _conf) in boxes if text]
    if any(len(bbox or ()) < 4 for bbox, _text in boxes):
        return [text for _bbox, text in boxes]
    rows = []
    for middle, left, height, text in sorted(
            (sum(point[1] for point in bbox) / len(bbox), min(point[0] for point in bbox),
             max(point[1] for point in bbox) - min(point[1] for point in bbox), text) for bbox, text in boxes):
        if not rows or middle - rows[-1][0] > height / 2:
            rows.append((middle, []))
        rows[-1][1].append((left, text))
    return [text for _middle, row in rows for _left, text in sorted(row)]


class InventorySearchMixin:
    _searchAvailable = True
    _searchFailures = 0
    _noItemReads = ()             # what the box showed when it was checked for "No items match"
    _searchTextLeft = False       # True from typing until the box has been seen empty
    inventorySearchCancelled = False  # True when the last search ended because Roblox wasn't in front, so the item may exist
    inventoryHasNoMatch = False   # True when the game said at the last search that no item has the name
    _robloxAway = False           # True from seeing another app in front until Roblox is confirmed there again
    _gatherLostRoblox = False     # True when a gather's inventory use found Roblox gone, which ends the gather
    _searchServer = 0
    _searchFromAnyThread = False  # /finditem outside the macro runs in a worker thread, where nothing walks

    def inventorySearchAvailable(self):
        """False once this server has shown no working Search box. A rejoin tries again."""
        server = getattr(self, "serverGeneration", 0)
        if server != self._searchServer:
            self._searchServer, self._searchAvailable, self._searchFailures = server, True, 0
        return self._searchAvailable

    def _inventorySearchFailed(self, reason):
        self._searchFailures += 1
        self._searchAvailable = self._searchFailures < FAILURES_ALLOWED
        terminal.info(f"Inventory search box: {reason}, scrolling instead")

    def _canTypeInInventory(self, text):
        # Walks run on the main thread, so a search on another one can be running during a walk
        if not self._searchFromAnyThread and threading.current_thread() is not threading.main_thread():
            return False
        settings = getattr(self, "setdat", None) or {}
        keybinds = [value for key, value in settings.items() if str(key).endswith("keybind")]
        alarms = settings.get("alarms")
        keybinds += [alarm.get("keybind") for alarm in (alarms if isinstance(alarms, list) else []) if isinstance(alarm, dict)]
        # The macro's own hotkeys hear what it types, so a Pause set to P would pause it
        used = {normalize_key_name("space" if key == " " else key) for key in (*text, *PROBE, *SELECT_ALL, "backspace")}
        return not any(keys and used.issuperset(keys) for keys in map(parse_keybind, keybinds))

    def _readInventoryHeader(self):
        win = self.robloxWindow
        return ocr.ocrRead(mssScreenshot(win.mx + HEADER_LEFT, win.my + HEADER_TOP, HEADER_WIDTH, HEADER_HEIGHT))

    def _readTypedArea(self, bottom=MESSAGE_BOTTOM):
        """The lines of the box and the first one of its drop-down, in lower case and reading order."""
        win = self.robloxWindow
        left, top, right, _bottom = TYPED_AREA
        # Without the row beside it, which can keep the message from being read
        image = mssScreenshot(win.mx + left, win.my + top, right - left, bottom - top)
        # The spaces stay, since a name typed without one matches nothing either
        return [re.sub(r"[^a-z0-9]+", " ", line.lower()).strip() for line in _inReadingOrder(ocr.ocrRead(image))]

    def _gameFindsNothing(self, text=None, lines=None, lastLetterErased=False):
        """True when the game says "No items match" below the box and, given a text, the box holds exactly that.
        With lastLetterErased, one letter may follow the rest of the text."""
        lines = self._readTypedArea() if lines is None else lines
        # One line can be read in two or three parts. Joined parts have to be the message and nothing else.
        joined = [" ".join(lines[start:start + parts]) for parts in (2, 3) for start in range(len(lines) - parts + 1)]
        if not (any("noitemsmatch" in compactText(line) for line in lines)
                or any(compactText(line) == "noitemsmatch" for line in joined)):
            return False
        # The magnifying glass, the cursor and the clear button can read as letters. Without a space only letters shaped
        # like them count, since a letter typed twice matches nothing either.
        name = re.escape(text[:-1]) + "[a-z0-9]?" if lastLetterErased else re.escape(text or "")
        around = "(?:[qo0] ?|. )?" + name + "(?: ?[il1]{0,2} ?x?| .{1,2})"
        return text is None or any(re.fullmatch(around, line) for line in lines + joined)

    def _noItemHas(self, text):
        """True when the game finds no item with this text. One frame can miss it, with the message still being
        drawn or the cursor on a letter, so look again unless the drop-down already shows an item."""
        self._noItemReads = []
        erased = False
        for attempt in range(NO_MATCH_READS):
            if attempt:
                raw_time.sleep(JUMP_SECONDS)
            if any(check_run_state()):
                return False
            lines = self._readTypedArea(PINNED_MESSAGE_BOTTOM if attempt == 1 else MESSAGE_BOTTOM)
            self._noItemReads.append(lines)
            if self._gameFindsNothing(text, lines, lastLetterErased=erased):
                return True
            if sum(compactText(text) in compactText(line) for line in lines) > 1:
                return False
            # The cursor touching the last letter can read as one more letter, which looks like a typing mistake. Without
            # its last letter the box holds the name or the start of it, and finding nothing for either means no such item.
            if (not erased and attempt < NO_MATCH_READS - 1 and self._gameFindsNothing(lines=lines)
                    and any(text in line for line in lines)):
                if not keyboard.tapKeys(["backspace"], KEY_INTERVAL):
                    return False
                erased = True
                self._waitForInventoryToSettle()
        return False

    def _boxTookText(self):
        """The game's answer to PROBE is the proof that the box has the focus. Anything unreadable is not."""
        for bottom in (MESSAGE_BOTTOM, PINNED_MESSAGE_BOTTOM, MESSAGE_BOTTOM):
            raw_time.sleep(JUMP_SECONDS)
            if any(check_run_state()):
                return False
            if self._gameFindsNothing(lines=self._readTypedArea(bottom)):
                return True
        return False

    def _searchBoxIsEmpty(self):
        for _attempt in range(3):
            if self._findEmptySearchBox() is not None:
                self._searchTextLeft = False
                return True
            raw_time.sleep(0.1)
        return False

    def _withoutTypedText(self, image, left, top):
        """Blank the box and its drop-down while they may hold a typed name, which reads just like the
        item's row. left and top are where the image starts in the window."""
        if not self._searchTextLeft:
            return image
        multi = self.robloxWindow.multi
        x1, y1, x2, y2 = TYPED_AREA
        area = [int(max(0, edge) * multi) for edge in (x1 - left, y1 - top, x2 - left, y2 - top)]
        if area[2] > area[0] and area[3] > area[1]:
            image = image.copy()
            image.paste((0, 0, 0), tuple(area))
        return image

    def _findEmptySearchBox(self):
        """Where to click the box, from the word "Search" it shows while empty. None when that isn't on
        screen. The box moves when the list scrolls and an item row takes its place, so look right before each click."""
        win = self.robloxWindow
        for bbox, (text, _conf) in self._readInventoryHeader():
            # The magnifying glass can read as a letter, and "Grid View" can be joined to it
            if len(bbox) == 4 and re.fullmatch(r"(?:.?gridview)?.?search", compactText(text)):
                right = max(point[0] for point in bbox) / win.multi
                middle = sum(point[1] for point in bbox) / len(bbox) / win.multi
                return int(HEADER_LEFT + right - CLICK_LEFT_OF_END), int(middle + HEADER_TOP)
        return None

    def _waitForInventoryToSettle(self):
        win = self.robloxWindow
        previous, end = None, raw_time.monotonic() + SETTLE_SECONDS
        raw_time.sleep(JUMP_SECONDS)
        while raw_time.monotonic() < end and not any(check_run_state()):
            capture = mssScreenshotNP(win.mx, win.my + HEADER_TOP, 100, win.mh - 180)
            current = average_hash(Image.fromarray(cv2.cvtColor(capture, cv2.COLOR_BGRA2RGB)))
            if current == previous:
                return
            previous = current
            raw_time.sleep(0.1)

    def _jumpToItem(self, itemName):
        """With the inventory open, scroll its list to the item with the Search box. True when the name was
        typed, NO_MATCH when the game says no item has it. The text is cleared, and the list stays where it is.
        Nothing in here waits out a pause or raises for a request, so the box can't keep the focus."""
        text = searchText(itemName)
        self._noItemReads = ()
        if not text or not self.inventorySearchAvailable():
            return False
        box = self._findEmptySearchBox()
        if box is None:
            # A player or an earlier run may have left text in it, which would read like the item's row
            if not self._reopenInventory():
                return CANCELLED
            box = self._findEmptySearchBox()
        if box is None:
            self._inventorySearchFailed("not found")
            return False
        if not self._canTypeInInventory(text):
            return False
        win = self.robloxWindow
        names = ["space" if char == " " else char for char in text]
        with typing_text() as allowed:
            if not allowed or any(check_run_state()) or not robloxTakesText():
                return False
            tookText = False
            try:
                mouse.moveTo(win.mx + box[0], win.my + box[1])
                mouse.moveBy(1, 1)
                mouse.click()
                raw_time.sleep(0.1)
                self._searchTextLeft = True
                if not keyboard.tapKeys(PROBE, KEY_INTERVAL):
                    return False
                # A focused box looks the same until it holds text, and without the focus the name would move the player
                tookText = self._boxTookText()
                if not tookText:
                    if not any(check_run_state()):
                        self._inventorySearchFailed("typing did not take")
                    return False
                if not keyboard.tapKeys([SELECT_ALL, "backspace"] + names, KEY_INTERVAL):
                    return False
                self._waitForInventoryToSettle()
                # A name with a lost letter also matches nothing, so the box is read as well
                if compactText(itemName) in _CERTAIN_NAMES and self._noItemHas(text):
                    return NO_MATCH
                return True
            finally:
                # The A of the shortcut would move the player if the box might not have the focus
                keyboard.tapKeys([SELECT_ALL, "backspace"] if tookText else ["backspace"] * len(PROBE), KEY_INTERVAL, cleanup=True)
                if robloxTakesText():
                    mouse.clickToLeaveText(win.mx + LEAVE_SPOT[0], win.my + LEAVE_SPOT[1])
                else:
                    self._robloxAway = True

    def _robloxInFront(self):
        self._robloxAway = not (virtual_display.active() or robloxTakesText())
        return not self._robloxAway

    def _robloxIsBack(self):
        """False while a search has seen another app in front and Roblox isn't confirmed there again. Nothing may be
        clicked, pressed or held until then."""
        return not self._robloxAway or self._robloxInFront()

    def _waitForRobloxInFront(self):
        """While another app is in front, clicks and scrolls would go to it. False if stopped, or if Roblox can't be
        confirmed in front, such as when it has closed. That cancels the search."""
        self.inventorySearchCancelled = self._gatherLostRoblox and self.isGathering
        if self.inventorySearchCancelled:
            return False
        for halfSeconds in range(1, FRONT_SECONDS * 2 * FRONT_TRIES + 1):
            if self._robloxInFront():
                return True
            if self.checkPauseAndWait():
                self.inventorySearchCancelled = True
                return False
            if halfSeconds == 1:
                terminal.info("Inventory search: waiting for Roblox to be in front")
            if halfSeconds % (FRONT_SECONDS * 2) == 0:
                appManager.openApp("Roblox")
            sleep(0.5)
        self.inventorySearchCancelled = True
        terminal.warn("Inventory search: Roblox did not come to the front, giving up")
        return False

    def _reopenInventory(self):
        """The game empties the box when the inventory closes. False when nothing may be clicked."""
        if not self._waitForRobloxInFront():
            return False
        self.toggleInventory("close")
        self.toggleInventory("open")
        return True

    def _searchInventoryBox(self, itemName, findRow):
        """Jump to the item and return findRow(), None to scroll instead, NO_MATCH when there is no such item, or
        CANCELLED."""
        self.inventoryHasNoMatch = False
        # Held until the box is seen empty. If it couldn't be left, a key from another thread would land in it.
        with typing_text():
            jumped = self._jumpToItem(itemName)
            if jumped == CANCELLED or not self._waitForRobloxInFront():
                return CANCELLED
            if not self._searchTextLeft:
                return None
            self.moveMouseToDefault()
            if self.checkPauseAndWait():
                return None
            empty = self._searchBoxIsEmpty()
            # An open box dims the list, so it can't be read
            if not self._answerNoToOpenBox():
                return None
            if not empty and not self._searchBoxIsEmpty():
                self._inventorySearchFailed("could not be emptied")
                if not self._reopenInventory():
                    return CANCELLED
                if not self.checkPauseAndWait():
                    self._searchBoxIsEmpty()
                return None
        if not jumped:
            return None
        self._searchFailures = 0
        if jumped == NO_MATCH:
            self.inventoryHasNoMatch = True
            terminal.info(f"Inventory search: no item matches \"{searchText(itemName)}\"")
            return NO_MATCH
        found = findRow()
        if not found:
            terminal.info(f"Inventory search for \"{searchText(itemName)}\" did not show {itemName}, scrolling instead"
                          + (f". The box read {self._noItemReads}" if self._noItemReads else ""))
        return found
