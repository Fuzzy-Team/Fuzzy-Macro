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
from modules.controls.keyboard import keyboard, typing_text
from modules.controls.sleep import check_run_state
from modules.logging import terminal
from modules.macro.game_data import allPlanters
from modules.macro.planters import compactText
from modules.misc.imageManipulation import average_hash
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP

# In points from the left and top of the Roblox window, from Windows captures
HEADER_TOP, HEADER_WIDTH, HEADER_HEIGHT = 90, 310, 210  # holds the box both above an unscrolled list and pinned to the top
CLICK_LEFT_OF_END = 15   # from the right end of the word "Search" to a spot inside the box
EMPTY_SPOT = (20, 184)   # bare panel whether the list is scrolled or not; a click here leaves the box
# Never press Enter in the box: it uses the item. Escape opens the Roblox menu if the box isn't focused.
SELECT_ALL = ("command", "a") if sys.platform == "darwin" else ("ctrl", "a")
KEY_INTERVAL = 0.03
TYPED_AREA = (150, 160, 310, 440)  # left, top, right, bottom of the box and its drop-down, in both positions
JUMP_SECONDS = 0.15      # the list starts to move about 0.1 seconds after a letter
SETTLE_SECONDS = 1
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


def searchText(itemName):
    """What to type for an item, in lower case with its spaces."""
    return _SEARCH_NAMES.get(compactText(itemName), str(itemName).lower().strip())


class InventorySearchMixin:
    _searchAvailable = True
    _searchFailures = 0
    _searchTextLeft = False       # True from typing until the box has been seen empty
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
        used = set(text) | {"space", "backspace", "ctrl+a", "cmd+a"}
        for key, value in (getattr(self, "setdat", None) or {}).items():
            # The macro's own hotkeys hear what it types, so a Pause set to P would pause it
            if str(key).endswith("keybind") and str(value).strip().lower() in used:
                return False
        return True

    def _readInventoryHeader(self):
        win = self.robloxWindow
        return ocr.ocrRead(mssScreenshot(win.mx, win.my + HEADER_TOP, HEADER_WIDTH, HEADER_HEIGHT))

    def _gameFindsNothing(self, text):
        """True when the box holds exactly this text and the game says "No items match" below it."""
        win = self.robloxWindow
        left, top, right, _bottom = TYPED_AREA
        # Without the row beside it, which can keep the message from being read
        image = mssScreenshot(win.mx + left, win.my + top, right - left, HEADER_TOP + HEADER_HEIGHT - top)
        lines = [compactText(line) for _bbox, (line, _conf) in ocr.ocrRead(image)]
        # The magnifying glass, the cursor and the clear button can read as letters
        typed = re.compile(".?" + re.escape(compactText(text)) + ".{0,2}")
        return any("noitemsmatch" in line for line in lines) and any(typed.fullmatch(line) for line in lines)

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
                return int(right - CLICK_LEFT_OF_END), int(middle + HEADER_TOP)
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
        if not text or not self.inventorySearchAvailable():
            return False
        box = self._findEmptySearchBox()
        if box is None:
            # A player or an earlier run may have left text in it, which would read like the item's row
            self._reopenInventory()
            box = self._findEmptySearchBox()
        if box is None:
            self._inventorySearchFailed("not found")
            return False
        if not self._canTypeInInventory(text):
            return False
        win = self.robloxWindow
        names = ["space" if char == " " else char for char in text]
        with typing_text() as allowed:
            if not allowed or any(check_run_state()):
                return False
            try:
                mouse.moveTo(win.mx + box[0], win.my + box[1])
                mouse.moveBy(1, 1)
                mouse.click()
                raw_time.sleep(0.1)
                self._searchTextLeft = True
                if not keyboard.tapKeys(names[:1], KEY_INTERVAL):
                    return False
                raw_time.sleep(0.1)
                # A focused box looks the same until it holds text, so check before typing the rest into the game
                if self._findEmptySearchBox() is not None:
                    self._inventorySearchFailed("typing did not take")
                    return False
                if not keyboard.tapKeys(names[1:], KEY_INTERVAL):
                    return False
                self._waitForInventoryToSettle()
                # A name with a lost letter also matches nothing, so the box is read as well
                if compactText(itemName) in _CERTAIN_NAMES and self._gameFindsNothing(text):
                    return NO_MATCH
                return True
            finally:
                keyboard.tapKeys([SELECT_ALL, "backspace"], KEY_INTERVAL, cleanup=True)
                mouse.moveTo(win.mx + EMPTY_SPOT[0], win.my + EMPTY_SPOT[1])
                mouse.click()

    def _reopenInventory(self):
        """The game empties the box when the inventory closes."""
        self.toggleInventory("close")
        self.toggleInventory("open")

    def _searchInventoryBox(self, itemName, findRow):
        """Jump to the item and return findRow(), None to scroll instead, or NO_MATCH when there is no such item."""
        jumped = self._jumpToItem(itemName)
        if not self._searchTextLeft:
            return None
        self.moveMouseToDefault()
        if self.checkPauseAndWait():
            return None
        if not self._searchBoxIsEmpty():
            self._inventorySearchFailed("could not be emptied")
            self._reopenInventory()
            if not self.checkPauseAndWait():
                self._searchBoxIsEmpty()
            return None
        if not jumped:
            return None
        self._searchFailures = 0
        if jumped == NO_MATCH:
            terminal.info(f"Inventory search: no item matches \"{searchText(itemName)}\"")
            return NO_MATCH
        found = findRow()
        if not found:
            terminal.info(f"Inventory search for \"{searchText(itemName)}\" did not show {itemName}, scrolling instead")
        return found
