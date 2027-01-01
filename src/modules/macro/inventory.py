import cv2
import numpy as np
import queue
import re
import threading
import time as raw_time
from contextlib import contextmanager
from types import SimpleNamespace
from modules.misc.imageManipulation import adjustImage, average_hash
from PIL import Image
from difflib import SequenceMatcher
import modules.controls.mouse as mouse
import modules.misc.appManager as appManager
import modules.misc.settingsManager as settingsManager
import modules.screen.ocr as ocr
from modules.logging import terminal
from modules.controls.sleep import is_paused, is_stopped, pause_aware_time as time, set_run_state, sleep
from modules.macro.inventory_search import CANCELLED, NO_MATCH, PLANTER_ITEMS, InventorySearchMixin
from modules.macro.planters import compactText
from modules.misc import hotbar_limit
from modules.misc.settings_defaults import gumdrop_slot, hotbar_slot_for
from modules.screen.imageSearch import locateImageInScreen, locateImageOnScreen
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP


def _normalizeItemOCRText(text, stripPlanter=False):
    """Compare OCR text and item names like-for-like: no spaces or dashes, lowercase,
    no stack count, and no "planter" suffix when the item name has one."""
    text = text.replace(" ", "").replace("-", "").lower()
    text = re.sub(r"x?\d+$", "", text)
    if not stripPlanter:
        return text
    if "planter" in text:
        return text.replace("planter", "")
    #easyocr can misread or truncate a character in "Planter" itself ("pianter", "Plantr");
    #leaving it in drags an 8-character name down to 0.696, so drop a tail that is one off
    planter = "planter"
    #only strip a tail that starts where "Planter" starts, so the last letter of the name
    #before it ("y" in "Blue Clay Plantr") is never mistaken for the typo
    if len(text) > 7 and text[-7:].startswith("p") and sum(a == b for a, b in zip(text[-7:], planter)) >= 6:
        return text[:-7]
    if len(text) > 6 and text[-6:].startswith("p") and SequenceMatcher(None, text[-6:], planter).ratio() >= 6 / 7:
        return text[:-6]
    if len(text) > 8 and text[-8:].startswith("p") and SequenceMatcher(None, text[-8:], planter).ratio() >= 7 / 8:
        return text[:-8]
    return text


def _readsAsOtherPlanter(query, title):
    """True when the label could just as well be another planter with one letter misread: "Ticker Planter" is one
    letter from both Ticket Planter and Sticker Planter."""
    if query not in PLANTER_ITEMS or title == query:
        return False
    return any(SequenceMatcher(None, other, title).ratio() >= (len(other) - 1) / len(other)
               for other in PLANTER_ITEMS if other != query)


def uncheckGridView(window):
    """The newer inventory and badge menus have a Grid View box. Grid view drops the item names and
    badge titles the macro reads, so click it off when it is ticked. The older menus have no ticked
    box, so there this finds nothing and does nothing."""
    try:
        box = adjustImage("./images/menu", "gridviewon", window.display_type)
    except FileNotFoundError:
        return False
    top = window.my + 120
    res = locateImageOnScreen(box, window.mx, top, 320, 200, 0.75, return_scale=True)
    if not res:
        return False
    multi = window.multi
    height, width = box.shape[:2]
    height, width = int(height * res[2]), int(width * res[2])  # the match may be a scaled copy of the template
    mouse.moveTo(window.mx + (res[1][0] + width // 2) // multi, top + (res[1][1] + height // 2) // multi)
    time.sleep(0.1)
    mouse.moveBy(1, 1)
    time.sleep(0.1)
    mouse.click()
    time.sleep(0.3)
    return True


EXACT_NAME_PAGES = 8  # how much further /finditem looks for an exact name once it has a longer one
BOX_READS = 3  # looks at a Yes/No box before giving up on its title


class InventoryMixin(InventorySearchMixin):
    @contextmanager
    def inventoryInteraction(self):
        """Release the gather click and shift lock while the inventory is in use."""
        with self._inventoryInteractionLock:
            with self._gatherInputLock:
                wasGathering = self.isGathering
                if wasGathering:
                    mouse.mouseUp()
            restoreShiftLock = False
            previousInventoryUsing = getattr(self, "_inventoryUsing", False)
            self._inventoryUsing = True
            try:
                if wasGathering and not self._waitForRobloxInFront():
                    self._gatherLostRoblox = True  # so the search doesn't wait again, with shift lock still on
                elif wasGathering:
                    # Detection can sleep. Recheck gathering before changing Shift.
                    try:
                        detection = self._detect_shift_lock_state_with_retries()
                    except Exception:
                        detection = None
                    with self._inventoryGatherInput() as active:
                        if active and detection and detection.get("state") is not None:
                            # Roblox can show behind another app, which would get the key
                            if detection["state"] and not self._robloxInFront():
                                self._gatherLostRoblox = True
                            else:
                                self._gatherShiftLockEnabled = bool(detection["state"])
                                if self._gatherShiftLockEnabled:
                                    self.releaseShiftLock()
                                    self._gatherShiftLockEnabled = False
                                    restoreShiftLock = True
                    if restoreShiftLock:
                        self.logger.webhook("", "Shift Lock detected during inventory access, turning it off", "dark brown")
                        time.sleep(0.35)
                yield
                # Another app in front for a moment is not a reason to end the gather: give Roblox the search's
                # wait to come back. A cancelled search has had it, and after Stop or a death the gather ends anyway.
                if (wasGathering and self.isGathering and self._robloxAway and not self._gatherLostRoblox
                        and not self.inventorySearchCancelled and not getattr(self, "died", False) and not is_stopped()):
                    self._waitForRobloxInFront()
            finally:
                if wasGathering and (self._robloxAway or self.inventorySearchCancelled):
                    self._gatherLostRoblox = True
                self._inventoryUsing = previousInventoryUsing
                if wasGathering:
                    with self._gatherInputToRestore() as active:
                        if active and restoreShiftLock:
                            self.enableShiftLock()
                            self._gatherShiftLockEnabled = True
                    if active and restoreShiftLock:
                        time.sleep(0.35)
                    with self._gatherInputToRestore() as active:
                        if active:
                            self.moveMouseToDefault()
                    with self._gatherInputToRestore() as active:
                        # a death during the search ends the gather, so the click stays up
                        if active and not getattr(self, "died", False):
                            mouse.mouseDown()

    @contextmanager
    def _gatherInputToRestore(self):
        """Like _inventoryGatherInput, but not active without Roblox in front. The gather then ends instead."""
        with self._inventoryGatherInput() as active:
            if active and not self._gatherLostRoblox and not self._robloxInFront():
                self._gatherLostRoblox = True
            yield active and not self._gatherLostRoblox

    @contextmanager
    def _inventoryGatherInput(self):
        # Wait outside the state lock so shutdown can finish even during a pause.
        while True:
            self._gatherInputLock.acquire()
            active = (self.isGathering
                      and (self.run is None or self.run.value != 0))
            if not active or self.run is None or not is_paused():
                break
            self._gatherInputLock.release()
            raw_time.sleep(0.1)
        try:
            yield active
        finally:
            self._gatherInputLock.release()

    def acquireInventoryForGather(self):
        """Acquire inventory access without hiding pause, stop, or skip requests."""
        while not self._inventoryInteractionLock.acquire(timeout=0.1):
            if self.checkPauseAndWait():
                return False
        try:
            if not self.checkPauseAndWait():
                return True
        except BaseException:
            self._inventoryInteractionLock.release()
            raise
        self._inventoryInteractionLock.release()
        return False

    def toggleInventory(self, mode):
        def clickInv():
            if self.checkPauseAndWait():
                return False
            mouse.moveTo(self.robloxWindow.mx+30, self.robloxWindow.my+113)
            time.sleep(0.1)
            if self.checkPauseAndWait():
                return False
            mouse.moveBy(0,3)
            time.sleep(0.1)
            if self.checkPauseAndWait():
                return False
            mouse.click()
            time.sleep(0.1)
            return True

        if self.checkPauseAndWait() or not self._robloxIsBack():
            return
        if mode == "open": #already open
            #click the system settings
            mouse.moveTo(self.robloxWindow.mx+245, self.robloxWindow.my+113)
            time.sleep(0.1)
            if self.checkPauseAndWait():
                return
            mouse.moveBy(0,3)
            time.sleep(0.1)
            if self.checkPauseAndWait():
                return
            mouse.click()
            if not clickInv():
                return
            time.sleep(0.1)
        else:
            if not clickInv():
                return
        if self.checkPauseAndWait():
            return
        if mode == "open":
            time.sleep(0.2)
            uncheckGridView(self.robloxWindow)
        self.moveMouseToDefault()
        time.sleep(0.3)
        if self.checkPauseAndWait():
            return
        # Cleared only once every pause is done, so an interrupt mid-close still lets reset close the panel.
        self.questMenuOpen = False

    def getStringSimilarity(self, str1, str2):
        return SequenceMatcher(None, str1, str2).ratio()

    #scroll to an item in the inventory and return the x,y coordinates
    def findItemInInventory(self, itemName, stop_event=None):
        with self.inventoryInteraction():
            result = self._findItemInInventory(itemName, stop_event=stop_event)
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            return result

    def _scrollInventoryToTop(self, stop_event=None):
        hashes = []
        for _ in range(9):
            if self.checkPauseAndWait(stop_event=stop_event):
                return
            mouse.scroll(100)
            sleep(0.05)
            if self.checkPauseAndWait(stop_event=stop_event):
                return
            screen = cv2.cvtColor(mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my+120, 100, 200), cv2.COLOR_BGRA2RGB)
            hashes.append(average_hash(Image.fromarray(screen)))
            #stop once the list hasn't moved over the last 3 scrolls (150ms+), so a frame
            #that lags behind a scroll can't be mistaken for the top
            if len(hashes) >= 4 and all(h == hashes[-1] for h in hashes[-4:]):
                break

    def findItemReport(self, query):
        """findItemByName as (message, screenshot of the row or None)."""
        self.inventorySearchCancelled = False
        result = self.findItemByName(query)
        if self.run is not None and is_stopped():
            return "Inventory search stopped", None
        if self.inventorySearchCancelled:
            return "Roblox was not in front, so the inventory could not be searched", None
        if result is None:
            return f"Could not find an item matching \"{query}\" in the inventory", None
        return f"Found {result[0]}", result[1]

    def findItemByName(self, query):
        """Search the inventory, or read every row of it with OCR, and return (row text, screenshot of the row)
        for the closest match to a possibly misspelled name, or None if nothing is close."""
        if self.checkPauseAndWait():
            return None
        typed, query = query, compactText(query)
        if not query:
            return None
        multi = self.robloxWindow.multi
        best = (0, None, None)

        def readPage():
            nonlocal best
            page = self._withoutTypedText(
                mssScreenshot(self.robloxWindow.mx, self.robloxWindow.my+90, 310, self.robloxWindow.mh-180), 0, 90)
            boxes = list(ocr.ocrRead(page))
            merged = self._mergeOCRBoxesByRow(boxes, " ")
            # Whole rows first: OCR can split a name into parts, and "Treat" alone may be half of "Star Treat"
            for bbox, (text, _conf) in merged + boxes:
                name = compactText(text)
                if not name or _readsAsOtherPlanter(query, name):
                    continue
                title = re.sub(r"x?\d+$", "", name)  # without the stack count
                if title in (query, query + "s") and not self._inMergedRow(bbox, merged):
                    score = 2.0
                else:
                    score = 1.0 if query in name else self.getStringSimilarity(query, name)
                if score > best[0]:
                    top = int(min(point[1] for point in bbox))
                    row = page.crop((0, max(0, top-30*multi), page.width, min(page.height, top+70*multi)))
                    best = (score, text.strip(), row)
            return page

        def foundRow():
            # "treat" is a whole word of "Star Treat", so an item named just that can be further down
            word = r"(?<![a-z0-9])" + re.escape(str(typed).lower().strip()) + r"(?![a-z0-9])"
            spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", best[1] or "")  # OCR can lose the space in "Star Treat"
            return best[0] == 2.0 or best[0] == 1.0 and not re.search(word, spaced.lower())

        def findRow():
            readPage()
            return best[1:] if foundRow() else None

        with self.inventoryInteraction():
            if not self._waitForRobloxInFront():
                return None
            self.toggleInventory("open")
            try:
                if self.checkPauseAndWait():
                    return None
                found = self._searchInventoryBox(typed, findRow)
                if found in (CANCELLED, NO_MATCH):
                    return None
                if found:
                    return found
                if best[0] >= 1.0:
                    # The box jumps to the first item with the name in it, so an exact one can only be below
                    mouse.moveTo(self.robloxWindow.mx+312, self.robloxWindow.my+200)
                elif not self._clickInventoryAndScrollToTop():
                    return None
                time.sleep(0.3)
                if self.checkPauseAndWait():
                    return None
                prevHash = None
                unchanged = 0
                pagesSincePartial = 0
                for _ in range(180):
                    if self.checkPauseAndWait():
                        return None
                    page = readPage()
                    pagesSincePartial += best[0] >= 1.0
                    if foundRow() or pagesSincePartial > EXACT_NAME_PAGES:
                        break
                    #stop after the list hasn't moved for 3 pages in a row
                    hash = average_hash(page)
                    unchanged = unchanged + 1 if hash == prevHash else 0
                    if unchanged >= 3:
                        break
                    prevHash = hash
                    if self.checkPauseAndWait():
                        return None
                    mouse.scroll(-2, True)
                    time.sleep(0.15)
                    if self.checkPauseAndWait():
                        return None
            finally:
                if not (self.run is not None and is_stopped()):
                    self.toggleInventory("close")
        # Planter names are alike ("Ticket Planter" is 0.89 of "Sticker Planter"), so one typed in full only allows a misread letter
        if best[0] < (0.9 if query in PLANTER_ITEMS else 0.7):
            return None
        return best[1], best[2]

    def _clickInventoryAndScrollToTop(self, stop_event=None, scroll_stop_event=None):
        """With the inventory just opened, focus its list and scroll to the top. False if stopped."""
        time.sleep(0.3)
        if self.checkPauseAndWait(stop_event=stop_event):
            return False
        mouse.moveTo(self.robloxWindow.mx+312, self.robloxWindow.my+200)
        mouse.click()
        self._scrollInventoryToTop(stop_event=scroll_stop_event)
        if self.checkPauseAndWait(stop_event=stop_event):
            return False
        # The inventory reopens where it was scrolled to, which hides the Grid View box from the check on opening
        uncheckGridView(self.robloxWindow)
        return not self.checkPauseAndWait(stop_event=stop_event)

    def _findItemInInventory(self, itemName, stop_event=None):
        if self.checkPauseAndWait(stop_event=stop_event):
            return None
        try:
            itemImg = self.adjustImage("./images/inventory", itemName)
        except FileNotFoundError:
            return self._findItemInInventoryByText(itemName, stop_event)

        itemNameLower = itemName.lower()
        stripPlanter = "planter" in itemNameLower
        itemOCRName = _normalizeItemOCRText(itemNameLower, stripPlanter) #the name of the item used to check with the ocr to verify its correct

        if not self._waitForRobloxInFront():
            return None
        self.toggleInventory("open")
        if self.checkPauseAndWait(stop_event=stop_event):
            return None
        position = self._searchInventoryBox(itemName, lambda: self._visibleItemPosition(itemName, itemImg))
        if position == CANCELLED:
            return None
        if position == NO_MATCH:
            self.logger.webhook("", f"Could not find {itemName} in inventory", "orange")
            return None
        if position:
            return position
        if not self._clickInventoryAndScrollToTop(stop_event, scroll_stop_event=stop_event):
            return None
        #scroll down until the item is found
        bestY = None

        prevHash = None
        unchanged = 0
        time.sleep(0.3)
        for step in range(180):
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            listHeight = self.robloxWindow.mh - 180
            listCapture = mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my+90, 100, listHeight)
            if step:
                # Only reuse a complete 200-point strip at the capture display's scale.
                scale = listCapture.shape[1] // 100
                if listHeight >= 210 and scale in (1, 2) and listCapture.shape[:2] == (listHeight * scale, 100 * scale):
                    hashCrop = listCapture[10 * scale:210 * scale, :]
                else:
                    hashCrop = mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my+100, 100, 200)
                screen = cv2.cvtColor(hashCrop, cv2.COLOR_BGRA2RGB)
                hash = average_hash(Image.fromarray(screen))
                # A frame lagging behind a scroll can't end the scan above the item's row.
                unchanged = unchanged + 1 if hash == prevHash else 0
                if unchanged >= 3:
                    break
                prevHash = hash
            listBGR = cv2.cvtColor(listCapture, cv2.COLOR_BGRA2BGR)
            max_val, max_loc = locateImageInScreen(itemImg, listBGR) or (0, None)
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            #most likely the correct item, stop searching
            if max_val > 0.7 and self._rowNamesItem(max_loc[1], itemOCRName, stripPlanter):
                bestY = max_loc[1]
                break

            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            mouse.scroll(-2, True)
            time.sleep(0.06)

        if bestY is None:
            if not (self.run is not None and is_stopped()) and not (stop_event is not None and stop_event.is_set()):
                self.logger.webhook("", f"Could not find {itemName} in inventory", "orange")
            return None
        return self._positionAtMatch(bestY)

    def _rowNamesItem(self, matchY, itemOCRName, stripPlanter):
        '''Read the label beside a template match to check it is the item'''
        top = matchY//self.robloxWindow.multi+60
        itemScreenshot = self._withoutTypedText(mssScreenshot(self.robloxWindow.mx+90, self.robloxWindow.my+top, 220, 60), 90, top)
        itemOCRText = _normalizeItemOCRText(
            ''.join([x[1][0] for x in ocr.ocrRead(itemScreenshot)]), stripPlanter)
        if itemOCRName in itemOCRText or self.getStringSimilarity(itemOCRName, itemOCRText) > 0.7:
            terminal.debug(f"Inventory row reads: {itemOCRText}")
            return True
        return False

    def _positionAtMatch(self, matchY):
        return (40, matchY//self.robloxWindow.multi+80)

    def findVisibleItemInInventory(self, itemName):
        '''Click position of the item in the list as it is on screen now, without opening or scrolling it.
        None when its row isn't showing.'''
        with self.inventoryInteraction():
            if self.checkPauseAndWait():
                return None
            try:
                itemImg = self.adjustImage("./images/inventory", itemName)
            except FileNotFoundError:
                itemImg = None
            return self._visibleItemPosition(itemName, itemImg)

    def _visibleItemPosition(self, itemName, itemImg):
        if itemImg is not None:
            listCapture = mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my+90, 100, self.robloxWindow.mh-180)
            listBGR = cv2.cvtColor(listCapture, cv2.COLOR_BGRA2BGR)
            max_val, max_loc = locateImageInScreen(itemImg, listBGR) or (0, None)
            stripPlanter = "planter" in itemName.lower()
            if max_val > 0.7 and self._rowNamesItem(
                    max_loc[1], _normalizeItemOCRText(itemName.lower(), stripPlanter), stripPlanter):
                return self._positionAtMatch(max_loc[1])
        page = self._withoutTypedText(
            mssScreenshot(self.robloxWindow.mx, self.robloxWindow.my+90, 310, self.robloxWindow.mh-180), 0, 90)
        return self._itemPositionInText(itemName, page)

    @staticmethod
    def _mergeOCRBoxesByRow(ocrBoxes, separator=''):
        """Join OCR boxes that sit on the same inventory row, left to right, so a name easyocr
        split into "Blue Clay" and "Planter" is also read as one label."""
        def center(bbox):
            return (sum(point[0] for point in bbox) / len(bbox),
                    sum(point[1] for point in bbox) / len(bbox))

        def height(bbox):
            return max(point[1] for point in bbox) - min(point[1] for point in bbox)

        rows = []
        for bbox, (text, conf) in ocrBoxes:
            #ocrRead returns [[[""], ["", 0]]] when the OCR engine fails, which has no box points
            if len(bbox) < 4:
                continue
            cx, cy = center(bbox)
            boxHeight = height(bbox)
            for row in rows:
                #same row: the centers are within a quarter of the two box heights
                if abs(cy - row["cy"]) <= max(4.0, (boxHeight + row["height"]) / 4):
                    row["parts"].append((cx, text, conf))
                    row["boxes"].append(bbox)
                    row["cy"] = (row["cy"] * row["count"] + cy) / (row["count"] + 1)
                    row["height"] = max(row["height"], boxHeight)
                    row["count"] += 1
                    break
            else:
                rows.append({"parts": [(cx, text, conf)], "boxes": [bbox],
                             "cy": cy, "height": boxHeight, "count": 1})
        merged = []
        for row in rows:
            if len(row["parts"]) < 2:
                continue
            #single boxes are read as they are, only rows that easyocr split need joining
            points = [point for bbox in row["boxes"] for point in bbox]
            left, right = min(point[0] for point in points), max(point[0] for point in points)
            top, bottom = min(point[1] for point in points), max(point[1] for point in points)
            text = separator.join(part for _cx, part, _conf in sorted(row["parts"]))
            conf = min(conf for _cx, _text, conf in row["parts"])
            merged.append(([(left, top), (right, top), (right, bottom), (left, bottom)], (text, conf)))
        return merged

    @staticmethod
    def _inMergedRow(bbox, merged):
        """True for a box that is one part of a merged row, not for the row itself."""
        if len(bbox) < 4:
            return False
        cy = sum(point[1] for point in bbox) / len(bbox)
        return any(row[0] is not bbox and row[0][0][1] <= cy <= row[0][2][1] for row in merged)

    def _itemPositionInText(self, itemName, page):
        '''Click position of the row on this page of the inventory whose label reads as the item, or None'''
        query = compactText(itemName)
        #10+ character names still match with one misread character; shorter ones would collide
        typoThreshold = (len(query) - 1) / len(query) if len(query) >= 10 else None
        boxes = list(ocr.ocrRead(page))
        #read split rows whole instead of by part: easyocr can split "Star Treat" into "Star" and "Treat"
        merged = self._mergeOCRBoxesByRow(boxes)
        boxes = [box for box in boxes if not self._inMergedRow(box[0], merged)] + merged
        partial = None
        for bbox, (text, _conf) in boxes:
            rowText = compactText(text)
            title = re.sub(r"x?\d+$", "", rowText)
            # A short name only counts as the whole title ("Treat", not "Star Treat" or "Atomic Treat").
            matches = query in rowText if typoThreshold is not None else title in (query, query + "s")
            if not matches and typoThreshold is not None:
                matches = self.getStringSimilarity(query, title) >= typoThreshold
            if not matches or _readsAsOtherPlanter(query, title):
                continue
            rowCenter = sum(point[1] for point in bbox) / len(bbox) / self.robloxWindow.multi
            position = (40, int(90 + rowCenter - 15))
            # "treat" must not pick "Star Treat": on a page, take a row named exactly that, else the first that contains it.
            if title in (query, query + "s"):
                return position
            partial = partial or position
        return partial

    def _findItemInInventoryByText(self, itemName, stop_event=None):
        """For items with no template image: read the inventory with OCR and return the click position
        in the same form as _findItemInInventory (the click lands on the item's row)."""
        if self.checkPauseAndWait(stop_event=stop_event) or not self._waitForRobloxInFront():
            return None
        self.toggleInventory("open")
        if self.checkPauseAndWait(stop_event=stop_event):
            return None
        position = self._searchInventoryBox(itemName, lambda: self._visibleItemPosition(itemName, None))
        if position == CANCELLED:
            return None
        if position == NO_MATCH:
            self.logger.webhook("", f"Could not find {itemName} in inventory", "orange")
            return None
        if position:
            return position
        if not self._clickInventoryAndScrollToTop(stop_event):
            return None
        time.sleep(0.3)
        prevHash = None
        unchanged = 0
        for _ in range(180):
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            page = self._withoutTypedText(
                mssScreenshot(self.robloxWindow.mx, self.robloxWindow.my+90, 310, self.robloxWindow.mh-180), 0, 90)
            position = self._itemPositionInText(itemName, page)
            if position:
                return position
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            hash = average_hash(page)
            #same 3-screen rule as findItemByName: one lagged or colliding hash must not end the scan
            unchanged = unchanged + 1 if hash == prevHash else 0
            if unchanged >= 3:
                break
            prevHash = hash
            mouse.scroll(-2, True)
            time.sleep(0.15)
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
        self.logger.webhook("", f"Could not find {itemName} in inventory", "dark brown")
        return None

    def _namedPlanter(self, names):
        """The planter that fits one of these readings of a box best, or None when no reading is clear."""
        fits = [(self.getStringSimilarity(planter, name), planter, name) for name in names for planter in PLANTER_ITEMS
                if planter == "planterofplenty" or self.getStringSimilarity("planter", name[-7:]) >= 0.7]
        score, planter, name = max(fits, default=(0, None, None))
        if (score < 0.8 or _readsAsOtherPlanter(planter, name)
                or any(other[0] == score and other[1] != planter for other in fits)):
            return None
        return planter

    def _boxTexts(self, boxes):
        """Every line OCR read in a box, then the same line joined with the ones below it, since a long title wraps."""
        boxes = [box for box in boxes if box[1][0]]  # a failed read is one box with no text or position
        merged = self._mergeOCRBoxesByRow(boxes, " ")
        lines = [(min(point[1] for point in bbox) if len(bbox) >= 4 else 0, text, bbox)
                 for bbox, (text, _conf) in boxes + merged]
        rows = sorted((line for line in lines if len(line[2]) < 4 or not self._inMergedRow(line[2], merged)),
                      key=lambda line: line[0])
        texts = []
        for top, text, _bbox in lines:
            texts.append(text)
            for below, more, _bbox in rows:
                if "?" in text:
                    break
                if below > top + 10:
                    text += " " + more
                    texts.append(text)
        return texts

    def _otherItemInBox(self, itemName):
        """The item a "Use <item>?" or "Place <planter>?" box names when it isn't itemName, else None. A list still moving
        under the click opens the box of the row beside the one that was found.
        A planter has to be named: "nothing" when no title could be read. Other items may open no box, or one with
        other words, so those count as theirs unless another item was named."""
        win = self.robloxWindow
        wanted = _normalizeItemOCRText(itemName).replace("_", "")
        if wanted == "planterofplentyplanter":
            wanted = "planterofplenty"
        planter = "planter" in wanted
        # A space or a capital has to follow "Use", so words like "Useful" aren't read as a title
        title = r"\s*([Uu][Ss][Ee]|[Pp][Ll1I][Aa][Cc][Ee])(?:\s+(?:an?\s+)?|(?=[A-Z]))([A-Za-z][A-Za-z0-9 '-]*?)[\s?]*"
        other = None
        for _attempt in range(BOX_READS):
            time.sleep(0.4)
            if self.checkPauseAndWait():
                return "nothing"
            capture = mssScreenshot(win.mx+win.mw//2-240, win.my+win.mh//2-140, 480, 148)
            texts = self._boxTexts(list(ocr.ocrRead(capture)))
            titles = [match.groups() for match in (re.fullmatch(title, text) for text in texts) if match]
            names = [_normalizeItemOCRText(name) for _verb, name in titles]
            # Only "Place" places a planter: "Use a Festive Bean?" is close to Festive Planter
            placed = self._namedPlanter([name for (verb, _), name in zip(titles, names) if verb[0] in "Pp"])
            if placed == wanted if planter else not placed and any(
                    self.getStringSimilarity(wanted, name) >= 0.8 for name in names):
                return None
            # The words alone could be anything in the world behind, so there has to be a box too
            boxOpen = self.clickYes(detectOnly=True)
            if boxOpen and not names:
                # "Place" was misread, but a planter's name is clear enough without it
                placed = self._namedPlanter([_normalizeItemOCRText(text.rstrip("? ")) for text in texts])
                if placed and placed == wanted:
                    return None
                names = [placed] if placed else []
            if names:
                other = placed or names[-1]
                if boxOpen:
                    return other
            elif not (planter or boxOpen or other):
                return None
        return other or ("nothing" if planter else None)

    def _answerNoToOpenBox(self):
        """Answer No to a Yes/No box that was already up, so a Yes meant for another item can't accept it.
        False if one is still there."""
        for attempt in range(3):
            if not self._noButton():
                return True
            if self.checkPauseAndWait():
                return False
            if attempt:  # the first look can catch the last answered box on its way out
                terminal.warn("Answering No to a box that was open in front of the inventory")
                self.clearBlockingPopups()
            time.sleep(0.3)
        return not self._noButton()

    def findHotbarSlot(self, item):
        """The one hotbar slot that shows this item (a picture in images/memorymatch/normal) with some left, or None.
        Only the part of the picture above the quantity is compared."""
        window = getattr(self, "robloxWindow", None)
        if not window or window.mw < 525 or window.mh < 100:
            return None
        bar = mssScreenshotNP(window.mx + window.mw // 2 - 262, window.my + window.mh - 100, 525, 100)
        bar = cv2.resize(bar[:, :, :3], (525, 100))
        icon = cv2.imread(f"./images/memorymatch/normal/{item}.webp", cv2.IMREAD_UNCHANGED)
        if icon is None or icon.shape[2] != 4:
            return None
        icon = cv2.resize(icon, (40, 40))
        mask = np.uint8(icon[:, :, 3] > 200)
        mask[29:] = 0
        scores = cv2.matchTemplate(bar[:65], icon[:, :, :3], cv2.TM_CCORR_NORMED, mask=mask)
        slots = [slot for slot in range(1, 8)
                 if np.any(scores[:, (slot - 1) * 75 + 5:(slot - 1) * 75 + 30] >= 0.95)]
        return slots[0] if len(slots) == 1 else None

    def gumdropSlot(self):
        """The hotbar slot to press for Gumdrops: where the hotbar shows them, else where they are set. 0 when
        neither says, so nothing is pressed that could be another item."""
        shown = self.findHotbarSlot("gumdrops")
        if shown:
            return 0 if str(shown) == str(self.setdat.get("sprinkler_slot")) else shown
        return gumdrop_slot(self.setdat)

    def pressHotbarSlot(self, slot):
        """Press a slot because the macro needs its item. False if the macro was stopped first, or a limited slot was not pressed.
        The slot's own timer counts this use too, and the lock keeps the background thread from
        pressing it on an old time."""
        while not self.checkPauseAndWait():
            self.hotbarPressWaiting = True  # the background thread leaves its other slots for later
            with self.hotbarLock:
                self.hotbarPressWaiting = False
                # A stop, pause or skip can come while waiting for the lock
                self.raiseIfInterrupted()
                if is_stopped() or is_paused():
                    continue
                if not hotbar_limit.press(self.setdat, slot, lambda: self.keyboard.press(str(slot))):
                    terminal.info(f"Hotbar slot {slot} was not pressed: daily limit reached, or the key was not sent")
                    return False
                timings = self._loadHotbarTimings()
                timings[int(slot)] = time.time()
                settingsManager.saveUserLiteral("hotbar_timings.txt", timings)
                return True
        return False

    def useItem(self, itemName):
        """Use an item from the hotbar slot the user set it in, else find it in the inventory.
        A slot press can't be checked, so it counts as used."""
        self.inventorySearchCancelled = False
        slot = hotbar_slot_for(self.setdat, itemName)
        if not slot:
            return self.useItemInInventory(itemName)
        if not self.pressHotbarSlot(slot):
            return False
        terminal.info(f"Used {itemName} from hotbar slot {slot}")
        time.sleep(0.5)
        return True

    #click at the specified coordinates to use an item in the inventory
    #if x/y is not provided, find the item in inventory
    def useItemInInventory(self, itemName = None, x = None, y = None, closeInventoryAfter=True):
        self.inventorySearchCancelled = False
        # A timer can get here while a quest giver is talking, when any box up may be the giver's own
        if getattr(self, "talkingToQuestGiver", False):
            return None
        with self.inventoryInteraction():
            if self._gatherLostRoblox and self.isGathering:
                self.inventorySearchCancelled = True
                return False
            search = x is None or y is None
            if search and itemName is None:
                raise Exception("tried searching for item but no item name is provided")
            for _attempt in range(2):
                if search:
                    res = self._findItemInInventory(itemName)
                    if self.checkPauseAndWait():
                        return False
                    if res is None:
                        break
                    x, y = res

                if self.checkPauseAndWait():
                    return False
                if not self._answerNoToOpenBox():
                    break
                mouse.moveTo(self.robloxWindow.mx+x, self.robloxWindow.my+y)
                mouse.moveBy(10,15)
                for _ in range(3):
                    if self.checkPauseAndWait():
                        return False
                    mouse.click()
                    mouse.moveBy(0,15, pause=False)
                    time.sleep(0.03)
                if self.checkPauseAndWait():
                    return False
                other = self._otherItemInBox(itemName) if itemName else None
                if self.checkPauseAndWait():
                    return False
                if other is None:
                    if self.clickYes() is None:
                        # Left alone, so nothing was used. None, not False: the item is in the inventory
                        # A quest visit that started meanwhile answers its own box
                        if not getattr(self, "talkingToQuestGiver", False):
                            self.clickNo()
                        if closeInventoryAfter:
                            self.toggleInventory("close")
                        return None
                    self.inventoryItemUsed = True
                    if self.checkPauseAndWait():
                        return False
                    if closeInventoryAfter:
                        self.toggleInventory("close")
                    return True
                self.logger.webhook("", f"The box named {other}, not {itemName}", "orange", "screen")
                if not self.clickNo():
                    break  # the box is still up, so clicking again could answer it

            if closeInventoryAfter:
                self.toggleInventory("close")
            return False


_standaloneSearchLock = threading.Lock()

class _WhileAllowed:
    """A run state that reads as running, then as stopped once allowed() is False. That ends every wait."""
    def __init__(self, allowed):
        self._allowed = allowed

    @property
    def value(self):
        return 2 if self._allowed() else 0

def findItemWithoutMacro(query, discordMessageQueue=None, allowed=lambda: True):
    """/finditem while the macro is stopped or paused, run in the Discord bot process.
    Focuses Roblox, or joins Bee Swarm with the macro's own rejoin (private servers, failover, join errors)
    if it isn't open, then searches. Returns (message, image or None).
    allowed() turning False ends it, so it never shares the mouse with the macro or a tool."""
    if not _standaloneSearchLock.acquire(blocking=False):
        return "Already searching the inventory", None
    try:
        from modules.macro.core import macro
        # Not the macro's own run state or interrupt, so nothing in this macro waits on a pause. Status and logs
        # stay local so they don't overwrite a paused macro's, but its messages still reach Discord.
        host = macro(SimpleNamespace(value=""), queue.Queue(), SimpleNamespace(value=0), discordMessageQueue=discordMessageQueue)
        set_run_state(_WhileAllowed(allowed))
        host.checkPauseAndWait = lambda stop_event=None: is_stopped()
        host._searchFromAnyThread = True
        interrupted = "The search ended because the macro or a tool started, stopped or resumed. The inventory may still be open. Search for the item again."
        if appManager.isAppOpen("roblox"):
            appManager.openApp("Roblox")
            raw_time.sleep(0.5)
            host.setRobloxWindowInfo()
        elif not host.rejoin("Opening Roblox for /finditem", claimHive=False):
            return interrupted if is_stopped() else "Could not join Bee Swarm", None
        message, image = host.findItemReport(query)
        return (interrupted, None) if image is None and is_stopped() else (message, image)
    finally:
        set_run_state(None)
        _standaloneSearchLock.release()
