import cv2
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
from modules.macro.planters import compactText
from modules.misc import hotbar_limit
from modules.misc.settings_defaults import hotbar_slot_for
from modules.screen.imageSearch import locateImageInScreen, locateImageOnScreen
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP


# Bee Swarm Simulator displays owned inventory items in a fixed internal order.
# Grouping known items into coarse ordered tiers lets searches start from the closer
# edge (bottom-up for vials/balloons/waxes/planters/eggs/jellies) and exit early when
# scrolling past the target's tier, while unknown or newly added items still fall back
# to a full top-to-bottom scan.
INVENTORY_ITEM_TIERS = (
    ("cog", "cogs", "ticket", "tickets", "sprinklerbuilder", "beequipcase"),
    ("gumdrop", "gumdrops", "coconut", "coconuts", "stinger", "stingers", "snowflake", "snowflakes",
     "microconverter", "microconverters", "honeysuckle", "honeysuckles", "whirligig", "whirligigs"),
    ("fielddice", "smoothdice", "loadeddice", "jellybean", "jellybeans"),
    ("redextract", "blueextract", "glitter", "glue", "oil", "enzyme", "enzymes",
     "tropicaldrink", "purplepotion", "supersmoothie", "marshmallowbee"),
    ("magicbean", "festivebean", "cloudvial", "nightbell", "boxofrogs", "antpass",
     "brokendrive", "7prongedcog", "robopass", "translator", "spiritpetal", "present"),
    ("treat", "treats", "startreat", "atomictreat", "sunflowerseed", "sunflowerseeds",
     "strawberry", "strawberries", "pineapple", "pineapples", "blueberry", "blueberries",
     "bitterberry", "bitterberries", "neonberry", "neonberries", "mooncharm", "mooncharms",
     "gingerbreadbear", "agedgingerbreadbear"),
    ("whitedrive", "reddrive", "bluedrive", "glitcheddrive"),
    ("comfortingvial", "invigoratingvial", "motivatingvial", "refreshingvial", "satisfyingvial",
     "nectarshowervial"),
    ("pinkballoon", "redballoon", "whiteballoon", "blackballoon"),
    ("softwax", "hardwax", "causticwax", "swirledwax", "debugwax", "turpentine"),
    ("paperplanter", "ticketplanter", "festiveplanter", "stickerplanter", "plasticplanter",
     "candyplanter", "redclayplanter", "blueclayplanter", "tackyplanter", "pesticideplanter",
     "heattreatedplanter", "hydroponicplanter", "petalplanter",
     "planterofplenty", "theplanterofplenty", "planterofplentyplanter"),
    ("basicegg", "silveregg", "goldegg", "diamondegg", "mythicegg", "staregg",
     "giftedsilveregg", "giftedgoldegg", "gifteddiamondegg", "giftedmythicegg",
     "royaljelly", "starjelly"),
)
INVENTORY_ITEM_TIER = {
    name: tier_index
    for tier_index, names in enumerate(INVENTORY_ITEM_TIERS)
    for name in names
}
BOTTOM_UP_MIN_TIER = 7
EARLY_EXIT_CHECK_INTERVAL = 4


def _normalizeInventoryTitle(text):
    """Normalize an inventory label or item name into a compact lookup key without stack counts."""
    cleaned = re.sub(r"\s+(?:[x×]\s*)?[\d,]+\s*$", "", str(text or "").strip(), flags=re.IGNORECASE)
    key = compactText(cleaned)
    if key and key[-1].isdigit():
        no_digits = re.sub(r"\d+$", "", key)
        if no_digits in INVENTORY_ITEM_TIER:
            return no_digits
        if no_digits.endswith("x") and no_digits[:-1] in INVENTORY_ITEM_TIER:
            return no_digits[:-1]
        return no_digits
    return key


def inventoryItemTier(itemName):
    """Return the coarse inventory tier (0 = top .. 11 = bottom) for a known BSS item, or None."""
    key = _normalizeInventoryTitle(itemName)
    return INVENTORY_ITEM_TIER.get(key)


def inventorySearchDirection(itemName):
    """Return 'up' (start from bottom) for bottom-half BSS items, else 'down' (start from top)."""
    tier = inventoryItemTier(itemName)
    if tier is not None and tier >= BOTTOM_UP_MIN_TIER:
        return "up"
    return "down"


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


class InventoryMixin:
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
                if wasGathering:
                    # Detection can sleep. Recheck gathering before changing Shift.
                    try:
                        detection = self._detect_shift_lock_state_with_retries()
                    except Exception:
                        detection = None
                    with self._inventoryGatherInput() as active:
                        if active and detection and detection.get("state") is not None:
                            self._gatherShiftLockEnabled = bool(detection["state"])
                            if self._gatherShiftLockEnabled:
                                self.releaseShiftLock()
                                self._gatherShiftLockEnabled = False
                                restoreShiftLock = True
                    if restoreShiftLock:
                        self.logger.webhook("", "Shift Lock detected during inventory access, turning it off", "dark brown")
                        time.sleep(0.35)
                yield
            finally:
                self._inventoryUsing = previousInventoryUsing
                if wasGathering:
                    with self._inventoryGatherInput() as active:
                        if active and restoreShiftLock:
                            self.enableShiftLock()
                            self._gatherShiftLockEnabled = True
                    if active and restoreShiftLock:
                        time.sleep(0.35)
                    with self._inventoryGatherInput() as active:
                        if active:
                            self.moveMouseToDefault()
                            # a death during the search ends the gather, so the click stays up
                            if not getattr(self, "died", False):
                                mouse.mouseDown()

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

        if self.checkPauseAndWait():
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

    def _scrollInventoryToEdge(self, direction="down", stop_event=None, maxScrolls=None):
        """Jump to the starting edge of the inventory before scanning ('down' -> top, 'up' -> bottom).

        Returns True when consecutive identical frames confirmed the list reached the edge.
        """
        scrollClicks = -100 if direction == "up" else 100
        if maxScrolls is None:
            maxScrolls = 30 if direction == "up" else 9
        hashes = []
        for _ in range(maxScrolls):
            if self.checkPauseAndWait(stop_event=stop_event):
                return False
            mouse.scroll(scrollClicks)
            sleep(0.05)
            if self.checkPauseAndWait(stop_event=stop_event):
                return False
            screen = cv2.cvtColor(mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my+120, 100, 200), cv2.COLOR_BGRA2RGB)
            hashes.append(average_hash(Image.fromarray(screen)))
            #stop once the list hasn't moved over the last 3 scrolls (150ms+), so a frame
            #that lags behind a scroll can't be mistaken for the edge
            if len(hashes) >= 4 and all(h == hashes[-1] for h in hashes[-4:]):
                return True
        return False

    def _scrollInventoryToTop(self, stop_event=None):
        return self._scrollInventoryToEdge("down", stop_event=stop_event)

    def _scrollInventoryToBottom(self, stop_event=None):
        return self._scrollInventoryToEdge("up", stop_event=stop_event)

    @classmethod
    def _pageTiersFromOCRBoxes(cls, ocrBoxes, direction="down"):
        """Return exact-matched landmark tiers visible on an inventory page.

        When scanning upward, Tier 0 is excluded as an early-exit landmark so truncated
        labels like 'Ticket' (from 'Ticket Planter') cannot falsely indicate the top of the list.
        """
        boxes = list(ocrBoxes)
        merged = cls._mergeOCRBoxesByRow(boxes)
        def inMergedRow(bbox):
            if len(bbox) < 4:
                return False
            cy = sum(point[1] for point in bbox) / len(bbox)
            return any(row[0][0][1] <= cy <= row[0][2][1] for row in merged)
        rows = [box for box in boxes if not inMergedRow(box[0])] + merged
        tiers = []
        for _bbox, (text, _conf) in rows:
            tier = INVENTORY_ITEM_TIER.get(_normalizeInventoryTitle(text))
            if tier is not None and (direction != "up" or tier > 0):
                tiers.append(tier)
        return tiers

    @classmethod
    def _isPagePastTargetTier(cls, ocrBoxes, targetTier, direction):
        """True when every recognized landmark on the page is strictly past targetTier."""
        if targetTier is None:
            return False
        tiers = cls._pageTiersFromOCRBoxes(ocrBoxes, direction=direction)
        if not tiers:
            return False
        if direction == "up":
            return max(tiers) < targetTier
        return min(tiers) > targetTier

    @classmethod
    def _bottomJumpStuckNearTop(cls, ocrBoxes, direction):
        """True when a bottom-up scan landed in the top half instead of reaching the bottom."""
        if direction != "up":
            return False
        tiers = cls._pageTiersFromOCRBoxes(ocrBoxes, direction="up")
        return bool(tiers) and max(tiers) < BOTTOM_UP_MIN_TIER

    def _fallbackToTopDownScan(self, stop_event=None):
        """Scroll back to the top edge before switching an unconfirmed upward scan downward.

        Returns False if paused/stopped while scrolling, else True.
        """
        self._scrollInventoryToEdge("down", stop_event=stop_event, maxScrolls=30)
        if self.checkPauseAndWait(stop_event=stop_event):
            return False
        time.sleep(0.3)
        return not self.checkPauseAndWait(stop_event=stop_event)

    def findItemReport(self, query):
        """findItemByName as (message, screenshot of the row or None)."""
        result = self.findItemByName(query)
        if self.run is not None and is_stopped():
            return "Inventory search stopped", None
        if result is None:
            return f"Could not find an item matching \"{query}\" in the inventory", None
        return f"Found {result[0]}", result[1]

    def findItemByName(self, query):
        """Read every row of the inventory with OCR and return (row text, screenshot of the row)
        for the closest match to a possibly misspelled name, or None if nothing is close."""
        if self.checkPauseAndWait():
            return None
        targetTier = inventoryItemTier(query)
        direction = inventorySearchDirection(query)
        query = compactText(query)
        if not query:
            return None
        multi = self.robloxWindow.multi
        best = (0, None, None)
        with self.inventoryInteraction():
            self.toggleInventory("open")
            try:
                reachedEdge = self._clickInventoryAndScrollToEdge(direction)
                if reachedEdge is None:
                    return None
                if direction == "up" and not reachedEdge:
                    # Did not confirm the bottom edge; fall back to scanning downward from top.
                    direction = "down"
                    if self._scrollInventoryToEdge("down") is False and self.checkPauseAndWait():
                        return None
                scrollDelta = 2 if direction == "up" else -2
                time.sleep(0.3)
                if self.checkPauseAndWait():
                    return None
                prevHash = None
                unchanged = 0
                pastTargetCount = 0
                confirmedBottom = direction != "up"
                for step in range(180):
                    if self.checkPauseAndWait():
                        return None
                    page = mssScreenshot(self.robloxWindow.mx, self.robloxWindow.my+90, 310, self.robloxWindow.mh-180)
                    boxes = list(ocr.ocrRead(page))
                    for bbox, (text, _conf) in boxes:
                        name = compactText(text)
                        if not name:
                            continue
                        score = 1.0 if query in name else self.getStringSimilarity(query, name)
                        if score > best[0]:
                            top = int(min(point[1] for point in bbox))
                            row = page.crop((0, max(0, top-30*multi), page.width, min(page.height, top+70*multi)))
                            best = (score, text.strip(), row)
                    if best[0] == 1.0:
                        break
                    #stop after the list hasn't moved for 3 pages in a row
                    hash = average_hash(page)
                    unchanged = unchanged + 1 if hash == prevHash else 0
                    if unchanged >= 3:
                        if direction == "up" and not confirmedBottom:
                            if not self._fallbackToTopDownScan():
                                return None
                            direction = "down"
                            scrollDelta = -2
                            prevHash = None
                            unchanged = 0
                            pastTargetCount = 0
                            confirmedBottom = True
                            continue
                        break
                    prevHash = hash
                    # Only advance the early-exit counter on newly scrolled pages so one lagged frame cannot count twice.
                    if step == 0 or unchanged == 0:
                        if not confirmedBottom:
                            if self._bottomJumpStuckNearTop(boxes, direction):
                                if not self._fallbackToTopDownScan():
                                    return None
                                direction = "down"
                                scrollDelta = -2
                                prevHash = None
                                unchanged = 0
                                pastTargetCount = 0
                                confirmedBottom = True
                                continue
                            elif self._pageTiersFromOCRBoxes(boxes, direction="up"):
                                confirmedBottom = True
                        if confirmedBottom and self._isPagePastTargetTier(boxes, targetTier, direction):
                            pastTargetCount += 1
                            if pastTargetCount >= 2:
                                terminal.debug(f"Inventory search for {query} passed tier {targetTier}; stopping early")
                                break
                        else:
                            pastTargetCount = 0
                    if self.checkPauseAndWait():
                        return None
                    mouse.scroll(scrollDelta, True)
                    time.sleep(0.15)
                    if self.checkPauseAndWait():
                        return None
            finally:
                if not (self.run is not None and is_stopped()):
                    self.toggleInventory("close")
        if best[0] < 0.7:
            return None
        return best[1], best[2]

    def _clickInventoryAndScrollToEdge(self, direction="down", stop_event=None, scroll_stop_event=None):
        """With the inventory just opened, focus its list and scroll to the starting edge.

        Returns True if the edge was confirmed, False if scrolling ran out of attempts without
        confirming the edge, or None if paused/stopped.
        """
        time.sleep(0.3)
        if self.checkPauseAndWait(stop_event=stop_event):
            return None
        mouse.moveTo(self.robloxWindow.mx+312, self.robloxWindow.my+200)
        mouse.click()
        reachedEdge = self._scrollInventoryToEdge(direction, stop_event=scroll_stop_event)
        if self.checkPauseAndWait(stop_event=stop_event):
            return None
        return reachedEdge

    def _clickInventoryAndScrollToTop(self, stop_event=None, scroll_stop_event=None):
        """With the inventory just opened, focus its list and scroll to the top. False if stopped."""
        return self._clickInventoryAndScrollToEdge("down", stop_event=stop_event, scroll_stop_event=scroll_stop_event) is not None

    def _openInventoryAtEdge(self, direction="down", stop_event=None, scroll_stop_event=None):
        self.toggleInventory("open")
        return self._clickInventoryAndScrollToEdge(direction, stop_event=stop_event, scroll_stop_event=scroll_stop_event)

    def _openInventoryAtTop(self, stop_event=None, scroll_stop_event=None):
        return self._openInventoryAtEdge("down", stop_event=stop_event, scroll_stop_event=scroll_stop_event) is not None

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
        targetTier = inventoryItemTier(itemName)
        direction = inventorySearchDirection(itemName)

        reachedEdge = self._openInventoryAtEdge(direction, stop_event=stop_event, scroll_stop_event=stop_event)
        if reachedEdge is None:
            return None
        if direction == "up" and not reachedEdge:
            # Did not confirm the bottom edge; fall back to scanning downward from top so we never
            # start above a bottom-half target and early-exit away from it.
            direction = "down"
            self._scrollInventoryToEdge("down", stop_event=stop_event)
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
        scrollDelta = 2 if direction == "up" else -2
        #scroll from the closer edge until the item is found
        bestY = None

        prevHash = None
        unchanged = 0
        pastTargetCount = 0
        confirmedBottom = direction != "up"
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
                    if direction == "up" and not confirmedBottom:
                        if not self._fallbackToTopDownScan(stop_event=stop_event):
                            return None
                        direction = "down"
                        scrollDelta = -2
                        prevHash = None
                        unchanged = 0
                        pastTargetCount = 0
                        confirmedBottom = True
                        continue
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

            if (targetTier is not None
                    and step > 0
                    and unchanged == 0
                    and (step % EARLY_EXIT_CHECK_INTERVAL == 0 or pastTargetCount > 0)):
                labelPage = mssScreenshot(self.robloxWindow.mx+90, self.robloxWindow.my+90, 220, listHeight)
                labelBoxes = ocr.ocrRead(labelPage)
                if self.checkPauseAndWait(stop_event=stop_event):
                    return None
                if not confirmedBottom:
                    if self._bottomJumpStuckNearTop(labelBoxes, direction):
                        if not self._fallbackToTopDownScan(stop_event=stop_event):
                            return None
                        direction = "down"
                        scrollDelta = -2
                        prevHash = None
                        unchanged = 0
                        pastTargetCount = 0
                        confirmedBottom = True
                        continue
                    elif self._pageTiersFromOCRBoxes(labelBoxes, direction="up"):
                        confirmedBottom = True
                if confirmedBottom and self._isPagePastTargetTier(labelBoxes, targetTier, direction):
                    pastTargetCount += 1
                    if pastTargetCount >= 2:
                        terminal.debug(f"Inventory search for {itemName} passed tier {targetTier}; stopping early")
                        break
                else:
                    pastTargetCount = 0

            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            mouse.scroll(scrollDelta, True)
            time.sleep(0.06)

        if bestY is None:
            if not (self.run is not None and is_stopped()) and not (stop_event is not None and stop_event.is_set()):
                self.logger.webhook("", f"Could not find {itemName} in inventory", "orange")
            return None
        return self._positionAtMatch(bestY)

    def _rowNamesItem(self, matchY, itemOCRName, stripPlanter):
        '''Read the label beside a template match to check it is the item'''
        itemScreenshot = mssScreenshot(self.robloxWindow.mx+90, self.robloxWindow.my+(matchY//self.robloxWindow.multi)+60, 220, 60)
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
            if itemImg is not None:
                listCapture = mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my+90, 100, self.robloxWindow.mh-180)
                listBGR = cv2.cvtColor(listCapture, cv2.COLOR_BGRA2BGR)
                max_val, max_loc = locateImageInScreen(itemImg, listBGR) or (0, None)
                stripPlanter = "planter" in itemName.lower()
                if max_val > 0.7 and self._rowNamesItem(
                        max_loc[1], _normalizeItemOCRText(itemName.lower(), stripPlanter), stripPlanter):
                    return self._positionAtMatch(max_loc[1])
            page = mssScreenshot(self.robloxWindow.mx, self.robloxWindow.my+90, 310, self.robloxWindow.mh-180)
            return self._itemPositionInText(itemName, page)

    @staticmethod
    def _mergeOCRBoxesByRow(ocrBoxes):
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
            text = ''.join(part for _cx, part, _conf in sorted(row["parts"]))
            conf = min(conf for _cx, _text, conf in row["parts"])
            merged.append(([(left, top), (right, top), (right, bottom), (left, bottom)], (text, conf)))
        return merged

    def _itemPositionInText(self, itemName, page, ocrBoxes=None):
        '''Click position of the row on this page of the inventory whose label reads as the item, or None'''
        query = compactText(itemName)
        #10+ character names still match with one misread character; shorter ones would collide
        typoThreshold = (len(query) - 1) / len(query) if len(query) >= 10 else None
        boxes = list(ocr.ocrRead(page) if ocrBoxes is None else ocrBoxes)
        #read split rows whole instead of by part: easyocr can split "Star Treat" into "Star" and "Treat"
        merged = self._mergeOCRBoxesByRow(boxes)
        def inMergedRow(bbox):
            if len(bbox) < 4:
                return False
            cy = sum(point[1] for point in bbox) / len(bbox)
            return any(row[0][0][1] <= cy <= row[0][2][1] for row in merged)
        boxes = [box for box in boxes if not inMergedRow(box[0])] + merged
        partial = None
        for bbox, (text, _conf) in boxes:
            rowText = compactText(text)
            title = re.sub(r"x?\d+$", "", rowText)
            # A short name only counts as the whole title ("Treat", not "Star Treat" or "Atomic Treat").
            matches = query in rowText if typoThreshold is not None else title in (query, query + "s")
            if not matches and typoThreshold is not None:
                matches = self.getStringSimilarity(query, title) >= typoThreshold
            if not matches:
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
        if self.checkPauseAndWait(stop_event=stop_event):
            return None
        targetTier = inventoryItemTier(itemName)
        direction = inventorySearchDirection(itemName)
        reachedEdge = self._openInventoryAtEdge(direction, stop_event=stop_event, scroll_stop_event=stop_event)
        if reachedEdge is None:
            return None
        if direction == "up" and not reachedEdge:
            direction = "down"
            self._scrollInventoryToEdge("down", stop_event=stop_event)
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
        scrollDelta = 2 if direction == "up" else -2
        time.sleep(0.3)
        prevHash = None
        unchanged = 0
        pastTargetCount = 0
        confirmedBottom = direction != "up"
        for step in range(180):
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            page = mssScreenshot(self.robloxWindow.mx, self.robloxWindow.my+90, 310, self.robloxWindow.mh-180)
            boxes = list(ocr.ocrRead(page))
            position = self._itemPositionInText(itemName, page, ocrBoxes=boxes)
            if position:
                return position
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
            hash = average_hash(page)
            #same 3-screen rule as findItemByName: one lagged or colliding hash must not end the scan
            unchanged = unchanged + 1 if hash == prevHash else 0
            if unchanged >= 3:
                if direction == "up" and not confirmedBottom:
                    if not self._fallbackToTopDownScan(stop_event=stop_event):
                        return None
                    direction = "down"
                    scrollDelta = -2
                    prevHash = None
                    unchanged = 0
                    pastTargetCount = 0
                    confirmedBottom = True
                    continue
                break
            prevHash = hash
            if step == 0 or unchanged == 0:
                if not confirmedBottom:
                    if self._bottomJumpStuckNearTop(boxes, direction):
                        if not self._fallbackToTopDownScan(stop_event=stop_event):
                            return None
                        direction = "down"
                        scrollDelta = -2
                        prevHash = None
                        unchanged = 0
                        pastTargetCount = 0
                        confirmedBottom = True
                        continue
                    elif self._pageTiersFromOCRBoxes(boxes, direction="up"):
                        confirmedBottom = True
                if confirmedBottom and self._isPagePastTargetTier(boxes, targetTier, direction):
                    pastTargetCount += 1
                    if pastTargetCount >= 2:
                        terminal.debug(f"Inventory text search for {itemName} passed tier {targetTier}; stopping early")
                        break
                else:
                    pastTargetCount = 0
            mouse.scroll(scrollDelta, True)
            time.sleep(0.15)
            if self.checkPauseAndWait(stop_event=stop_event):
                return None
        self.logger.webhook("", f"Could not find {itemName} in inventory", "dark brown")
        return None

    def _otherItemInBox(self, itemName):
        """The item a "Use <item>?" box names when it isn't itemName, else None. A list still moving
        under the click opens the box of the row beside the one that was found."""
        win = self.robloxWindow
        time.sleep(0.4)
        capture = mssScreenshot(win.mx+win.mw//2-240, win.my+win.mh//2-140, 480, 148)
        boxes = list(ocr.ocrRead(capture))
        # OCR can split the title into "Use" and the name, so read each whole row as well
        lines = [text for _bbox, (text, _conf) in boxes + self._mergeOCRBoxesByRow(boxes)]
        # A space or a capital has to follow "Use", so words like "Useful" aren't read as a title
        title = r"\s*[Uu][Ss][Ee](?:\s+(?:an?\s+)?|(?=[A-Z]))([A-Za-z][A-Za-z '-]*?)[\s?]*"
        found = (re.fullmatch(title, line) for line in lines)
        names = [_normalizeItemOCRText(match.group(1)) for match in found if match]
        wanted = _normalizeItemOCRText(itemName)
        if not names or any(self.getStringSimilarity(wanted, name) >= 0.8 for name in names):
            return None
        # The words alone could be anything in the world behind, so there has to be a box too
        return names[-1] if self.clickYes(detectOnly=True) else None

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
        # A timer can get here while a quest giver is talking, when any box up may be the giver's own
        if getattr(self, "talkingToQuestGiver", False):
            return None
        with self.inventoryInteraction():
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
                self.logger.webhook("", f"The box asked to use {other}, not {itemName}", "orange", "screen")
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
