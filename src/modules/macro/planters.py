import cv2
import numpy as np
import os
import re
import threading
from difflib import SequenceMatcher
from modules.misc import hotbar_limit
from modules.controls.keyboard import keyboard
# path files run by goToPlanter use time and sleep
from modules.controls.sleep import is_stopped, pause_aware_time as time, sleep  # noqa: F401
from modules.logging import terminal
from modules.macro.game_data import planterFullGrowSeconds
from modules.macro.planter_plan import scheduledHarvest
from modules.misc.docs import guide
from modules.misc.formatting import formatHMS
from modules.misc.planter_clock import planterTime
from modules.reports import statistics
from modules.screen.imageSearch import findColorObjectRGB
from modules.screen.screenshot import mssScreenshotNP

# Planters whose harvest is confirmed by any "Planter" message, without the "+1"
NAME_ONLY_HARVEST_PLANTERS = ("ticket", "sticker", "festive")


def compactText(text):
    return ''.join(ch for ch in str(text or "").lower() if ch.isalnum())


def hasPlanterCountMessage(text, planter, signs):
    '''True when the blue text holds "<sign>1 <planter> Planter", e.g. "-1 Plastic Planter" after placing'''
    target = compactText(planter)
    if "planter" not in target:
        target += "planter"
    # EasyOCR at 1x can read the sign as ~/= and the 1 as l/I, and can get one
    # letter of the planter name wrong. Accept those without loosening the name.
    minRatio = (len(target) - 1) / len(target)
    for match in re.finditer(rf"[{re.escape(signs)}~=]\s*[1lI]", text):
        after = compactText(text[match.end():])
        #a multi-digit count ("-10") would otherwise let its last digit pose as the one allowed typo
        if after[:1].isdigit():
            continue
        if after.startswith(target):
            return True
        candidate = after[:len(target)]
        if candidate and SequenceMatcher(None, candidate, target).ratio() >= minRatio:
            return True
    return False


class PlanterMixin:
    planterWalkedFrom = None #the planter spot that goToPlanter() walked on from, or None when it came from the hive

    def goToPlanter(self, planter, field, method, afterCannon=None):
        global finalKey
        if is_stopped():
            return False
        #still standing at the last planter: walk straight to this field when there is a path for the pair
        direct = self.directPath(field)
        if direct and self.movedSinceStay():
            direct = None
        self.planterWalkedFrom = self.location if direct else None
        if not direct and not self.travelToField(field, "Planters"):
            return False
        if is_stopped():
            return False
        self.logger.webhook("", f"Travelling: {planter.title()} Planter ({field.title()}), {method.title()}", "light blue")
        if direct:
            if not self.walkDirectToField(field):
                if is_stopped():
                    return False
                self.planterWalkedFrom = None
                if not self.travelToField(field, "Planters") or not self.goToField(field, "north"):
                    return False
        elif not self.goToField(field, "north"):
            return False
        if is_stopped():
            return False
        #the search can't run during the walk: its screen reads slow the camera turns and the route drifts
        if afterCannon:
            afterCannon()
        #move from center of field to planter spot
        finalKey = None
        path = f"../paths/planters/{field}.py"
        if os.path.isfile(path): #not all fields have a planter path
            with open(path) as pathFile:
                exec(pathFile.read())
        if is_stopped():
            return False
        #go to the planter
        if method == "collect": #return true if the planter can be found
            time.sleep(1)
            if finalKey is not None:
                st = time.time()
                while time.time()-st < (finalKey[1]+1):
                    self.keyboard.walk(finalKey[0],0.25)
                    if is_stopped():
                        return False
                    if self.isBesideEImage("ebutton"): 
                        return True
            else:
                time.sleep(1)
                if self.isBesideEImage("ebutton"): 
                    return True
            if is_stopped():
                return False
            #can't find it, try detecting and moving to it
            self.moveToPlanter()
            if is_stopped():
                return False
            if self.isBesideE(["harvest", "planter"]):
                return True
            return False
                
        else: #place, just walk there
            if finalKey is not None: self.keyboard.walk(finalKey[0], finalKey[1])
            if is_stopped():
                return False
            self.stayAt(f"planter {field}")
            return True

    def findPlanterInInventory(self, name, stop_event=None):
        # Always invalidate cached planter coordinates before searching
        self.planterCoords = None
        itemName = f"{name}planter"
        for attempt in range(2):
            if is_stopped() or (stop_event is not None and stop_event.is_set()):
                return
            if attempt == 0:
                res = self.findItemInInventory(itemName, stop_event=stop_event)
            else:
                # The icon template can stop matching after a game update, so the retry
                # reads the row labels instead of repeating the same failed image scan.
                res = self._findItemInInventoryByText(itemName, stop_event=stop_event)
            if is_stopped() or (stop_event is not None and stop_event.is_set()):
                return
            if res:
                self.planterCoords = res
                return
            if self.inventorySearchCancelled:
                return
            # Reading the labels can't find what the game itself says isn't there
            if attempt or self.inventoryHasNoMatch:
                self.logger.webhook("", f"Could not find {name}planter in inventory" + guide("troubleshooting/planters"), "orange")
                return
            self.logger.webhook("", f"Could not find {name}planter in inventory (attempt {attempt+1}) - retrying", "red")
            time.sleep(1)

    def refindPlanterInInventory(self, name):
        '''The walk to the planter spot can add or remove inventory rows above the planter, which moves
        it, so read its row again before the click and search again if it has left the list.'''
        self.planterCoords = self.findVisibleItemInInventory(f"{name}planter")
        if self.planterCoords is None:
            self.findPlanterInInventory(name)

    def getPlanterHotbarSlot(self, planter):
        settingName = planter.lower().replace(" ", "_")
        try:
            slot = int(self.setdat.get(f"planter_hotbar_{settingName}_slot", 0) or 0)
        except Exception:
            return 0
        if slot < 1 or slot > 7:
            return 0
        return slot

    def planterGrowthBarVisible(self):
        '''A run of the empty growth bar colour above the player, which a just-placed planter shows'''
        w = self.robloxWindow
        screen = mssScreenshotNP(w.mx+w.mw//2-100, w.my+w.yOffset+100, 200, w.mh//2-100)
        screen = cv2.cvtColor(screen, cv2.COLOR_BGRA2BGR)
        mask = cv2.inRange(screen, (70, 118, 84), (74, 122, 88)) #RGB (86, 120, 72) +-2
        runLength = max(1, round(w.mh*0.06*w.multi))
        run = cv2.erode(mask, np.ones((1, runLength), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        return bool(run.any())

    #place the planter and return true if successfully placed
    def placePlanter(self, planter, field, glitter):
        st = time.time()
        lastHourlyUpdate = st
        self.lastPlanterPlacementFailure = None
        self.glitterUsedOnPlanter = False
        name = planter.lower().replace(" ","").replace("-","")

        def updateHourlyTime():
            # Add only the slice since the previous call: retries call this more
            # than once, and time.time()-st would record the earlier slice again.
            nonlocal lastHourlyUpdate
            now = time.time()
            self.hourlyReport.addHourlyStat("misc_time", now-lastHourlyUpdate)
            lastHourlyUpdate = now

        def recoverAlreadyPlacedPlanterState(move=True):
            if is_stopped():
                return False
            try:
                promptText = self.getTextBesideE()
                if self.isSpecificPlanterPrompt(planter, promptText):
                    return True
                if not move:
                    return False
                self.moveToPlanter()
                if is_stopped():
                    return False
                promptText = self.getTextBesideE()
                return self.isSpecificPlanterPrompt(planter, promptText)
            except Exception:
                return False

        def alreadyPlaced():
            self.logger.webhook("", f"{planter.title()} is already in {field.title()}", "orange", "screen")
            updateHourlyTime()
            return True

        max_attempts = 2
        cooldown_seconds = 3  # Wait 3 seconds before retrying if planter is missing
        for attempt in range(max_attempts):
            if is_stopped():
                updateHourlyTime()
                return False
            # A slot at its daily limit places from the inventory, which doesn't use the planter up
            hotbarSlot = self.getPlanterHotbarSlot(planter)
            if hotbarSlot and not hotbar_limit.available(self.setdat, hotbarSlot):
                hotbarSlot = 0
            findPlanterInventoryThread = None
            stopInventorySearch = threading.Event()
            # The blue text log keeps a message up for several seconds, so remember what was
            # already there: only a max-planters message that appears after this point is
            # about this placement.
            blueTextBeforePlacement = self.blueTextScreen()

            # Search the inventory once the player has reached the field, during the walk to
            # the planter spot; the reset, cannon and field walk can't share the screen with it.
            def startInventorySearch():
                nonlocal findPlanterInventoryThread
                findPlanterInventoryThread = threading.Thread(target=self.findPlanterInInventory, args=(name, stopInventorySearch))
                findPlanterInventoryThread.daemon = True
                findPlanterInventoryThread.start()

            def joinInventorySearch(stop=False):
                # Signal before joining so a failed run cannot start another scan, then
                # wait for any in-flight scan to release the inventory lock. Join in
                # bounded slices so a pause longer than one timeout cannot leak the thread.
                thread = findPlanterInventoryThread
                if stop:
                    stopInventorySearch.set()
                while thread is not None and thread.is_alive():
                    if is_stopped():
                        stopInventorySearch.set()
                    thread.join(timeout=1.0)

            try:
                # Typing in the Search box needs the player to stand still, so only a scrolling search starts during the walk
                scrollDuringWalk = not hotbarSlot and not self.inventorySearchAvailable()
                if not self.goToPlanter(planter, field, "place", startInventorySearch if scrollDuringWalk else None):
                    updateHourlyTime()
                    return False
                if is_stopped():
                    updateHourlyTime()
                    return False
                #a planter that is already here isn't in the inventory, and looking for it there can take minutes
                if recoverAlreadyPlacedPlanterState(move=False):
                    joinInventorySearch(stop=True)
                    if is_stopped():
                        updateHourlyTime()
                        return False
                    if findPlanterInventoryThread is not None:
                        self.toggleInventory("close")
                    if glitter and attempt: #the first attempt placed it without being able to tell
                        self.glitterUsedOnPlanter = self.useItem("glitter")
                    return alreadyPlaced()
                if hotbarSlot:
                    self.logger.webhook("", f"Placing {planter.title()} (slot {hotbarSlot})", "dark brown")
                    # A key that was not sent is caught by the placement check below
                    if (not hotbar_limit.press(self.setdat, hotbarSlot, lambda: self.keyboard.press(str(hotbarSlot)))
                            and not hotbar_limit.available(self.setdat, hotbarSlot)):
                        # The slot's last use went elsewhere on the way here
                        hotbarSlot = 0
                if not hotbarSlot:
                    if findPlanterInventoryThread is None:
                        self.findPlanterInInventory(name, stopInventorySearch)
                    #wait for thread to finish; a legitimate scan may take >5 s
                    joinInventorySearch()
                    if is_stopped():
                        updateHourlyTime()
                        return False
            finally:
                # An early return, stop, or InterruptRequested from goToPlanter must not
                # leave the inventory thread scrolling after the macro moves on.
                joinInventorySearch(stop=True)

            if not hotbarSlot and self.planterCoords is not None and not is_stopped():
                self.refindPlanterInInventory(name)

            #Couldn't find planter
            if not hotbarSlot and self.planterCoords is None:
                # A search that finds nothing leaves the inventory panel open, so close it
                # before the retry, the field check and every return below: callers with
                # resetAfter=False would otherwise keep walking and gathering underneath it.
                if not is_stopped():
                    self.toggleInventory("close")
                # Walking there again could end somewhere else, so look for the planter from here first
                if recoverAlreadyPlacedPlanterState(move=not self.inventorySearchCancelled):
                    return alreadyPlaced()
                # If not found: retry only if we haven't exhausted attempts.
                if attempt < max_attempts - 1:
                    if self.inventorySearchCancelled:
                        self.logger.webhook("", f"Roblox was not in front while looking for {planter.title()}, retrying", "red", "screen")
                    else:
                        self.logger.webhook("", f"Couldn't find {planter.title()} in inventory, retrying", "red", "screen", ping_category="ping_critical_errors")
                    updateHourlyTime()
                    time.sleep(cooldown_seconds)
                    continue
                else:
                    if self.inventorySearchCancelled:
                        self.logger.webhook("", f"Roblox was not in front, so {planter.title()} could not be placed", "red", "screen", ping_category="ping_critical_errors")
                        self.lastPlanterPlacementFailure = "search_cancelled"
                        updateHourlyTime()
                        return False
                    self.logger.webhook("", f"Couldn't find {planter.title()} in inventory", "red", "screen", ping_category="ping_critical_errors")
                    # Do not auto-disable planter settings here.
                    # A temporary state desync (already placed / stale planter data)
                    # can also make the planter unavailable in inventory.
                    self.lastPlanterPlacementFailure = "missing_inventory"
                    updateHourlyTime()
                    return False
            #place planter
            if not hotbarSlot:
                if is_stopped():
                    updateHourlyTime()
                    return False
                self.useItemInInventory(f"{name}planter", self.planterCoords[0], self.planterCoords[1])

            #wait up to 6s for proof: the "-1 <planter>" message, or the new growth bar seen twice
            deadline = time.time() + 6
            time.sleep(0.5)
            placedPlanter = False
            placementError = None
            growthBarSightings = 0
            while time.time() < deadline:
                if is_stopped():
                    updateHourlyTime()
                    return False
                blueText = self.blueTextScreen()
                if self.blueTextImageSearch("notinfield", screen=blueText):
                    placementError = "notinfield"
                    break
                # The max-planters message appears for hotbar and inventory placement,
                # so neither path may assume the planter was placed when it shows.
                if (self.blueTextImageSearch("maxplanters", screen=blueText)
                        and not self.blueTextImageSearch("maxplanters", screen=blueTextBeforePlacement)):
                    placementError = "maxplanters"
                    break
                # The bar check is cheap, so it goes first: on a Mac where reading text takes
                # seconds, the window could end after one sighting and never see the second.
                if self.planterGrowthBarVisible():
                    growthBarSightings += 1
                    if growthBarSightings >= 2:
                        placedPlanter = True
                        break
                # While the bar is showing the next pass confirms it, so skip the slower text read.
                # A bar that isn't showing falls back to the text, even after an earlier sighting.
                else:
                    readStart = time.time()
                    messageFound = hasPlanterCountMessage(self.readBlueText(), planter, "-\u2013\u2014\u2212")
                    # Time spent reading text doesn't count against the 6 s wait
                    deadline += time.time() - readStart
                    if messageFound:
                        placedPlanter = True
                        break
                time.sleep(0.3)
            if is_stopped() and not placedPlanter:
                updateHourlyTime()
                return False
            #no message or bar: the planter's own harvest prompt here also proves it was placed
            if not placedPlanter and placementError is None:
                placedPlanter = recoverAlreadyPlacedPlanterState()
            if placedPlanter: 
                self.logger.webhook("",f"Placed {planter.title()} Planter", "light green", "screen")
                if glitter and not is_stopped():
                    self.glitterUsedOnPlanter = self.useItem("glitter")
                updateHourlyTime()
                return True
            if placementError == "maxplanters" and recoverAlreadyPlacedPlanterState():
                return alreadyPlaced()
            if placementError == "notinfield":
                failMsg = f"Not in a field, couldn't place {planter.title()}"
                if self.planterWalkedFrom: #don't try this walk again until the next start
                    self.failedFieldWalks = self.failedFieldWalks | {(self.planterWalkedFrom, field)}
            elif placementError == "maxplanters":
                failMsg = f"Already at max planters, couldn't place {planter.title()}"
            else:
                failMsg = f"Couldn't confirm {planter.title()} was placed" + guide("troubleshooting/planters")
            if is_stopped():
                updateHourlyTime()
                return False
            self.logger.webhook("", failMsg, "red", "screen", ping_category="ping_critical_errors")
            self.lastPlanterPlacementFailure = placementError or "placement_failed"
            if is_stopped():
                updateHourlyTime()
                return False
            self.reset()
            # The game's planter limit won't change on a retry
            if placementError == "maxplanters":
                break
            # If failed to place, wait before next attempt
            if attempt < max_attempts - 1:
                time.sleep(cooldown_seconds)
        updateHourlyTime()
        return False

    #locate the planter's growth bar and move there
    def moveToPlanter(self):
        if is_stopped():
            return False
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT,(2,2))
        def getPlanterLocation():
            screen = mssScreenshotNP(self.robloxWindow.mx,self.robloxWindow.my,self.robloxWindow.mw,self.robloxWindow.mh)
            screen = cv2.cvtColor(screen, cv2.COLOR_BGRA2BGR)
            point = findColorObjectRGB(screen, (134, 213, 112), kernel=kernel, variance=2, draw=False)
            if not point:
                point = findColorObjectRGB(screen, (31, 231, 68), kernel=kernel, variance=2)
            
            if point:
                point = [x//self.robloxWindow.multi for x in point] 
            return point

        winUp, winDown = self.robloxWindow.mh/3.1, self.robloxWindow.mh/2.9
        winLeft, winRight = self.robloxWindow.mw/2.14, self.robloxWindow.mw/1.88

        hmove, vmove = "", ""
        for _ in range(10):
            if is_stopped():
                return False
            location = getPlanterLocation()
            if location:
                break
        else:
            return
        
        x,y = location

        #move towards the planter
        if x >= winLeft and x <= winRight and y >= winUp and y <= winDown: 
            return
        try:
            if x < winLeft:
                keyboard.keyDown("a", False)
                hmove = "a"
            elif x > winRight:
                keyboard.keyDown("d", False)
                hmove = "d"
            if y < winUp:
                keyboard.keyDown("w", False)
                vmove = "w"
            elif y > winDown:
                keyboard.keyDown("s", False)
                vmove = "s"

            i = 0
            while hmove or vmove:
                if is_stopped():
                    return False
                #check if reached the planter
                if (hmove == "a" and x >= winLeft) or (hmove == "d" and x <= winRight):
                    keyboard.keyUp(hmove, False)
                    hmove = ""
                
                if (vmove == "w" and y >= winUp) or (vmove == "s" and y <= winDown):
                    keyboard.keyUp(vmove, False)
                    vmove = ""
            
                time.sleep(0.02)
                #taking too long, just give up
                if i >= 100:
                    terminal.warn("Gave up lining up with the planter")
                    keyboard.releaseMovement()
                    break
                location = getPlanterLocation()
                if location:
                    x,y = location

                else: #cant find planter, pause
                    keyboard.releaseMovement()
                    #try to find planter
                    for _ in range(10):
                        time.sleep(0.02)
                        if is_stopped():
                            return False
                        location = getPlanterLocation()
                        if location:
                            #move towards planter
                            if hmove:
                                keyboard.keyDown(hmove)
                            if vmove:
                                keyboard.keyDown(vmove)
                            x,y = location
                            break
                    else: #still cant find it, give up
                        return
                i += 1
        finally:
            keyboard.releaseMovement()

    def collectPlanter(self, planter, field, returnToHive=True):
        field_key = field.replace(" ", "_")
        self.set_task_status(f"planter_{field_key}", task="planter", field=field)
        st = time.time()
        def updateHourlyTime():
            self.hourlyReport.addHourlyStat("misc_time", time.time()-st)

        def finishCollected():
            updateHourlyTime()
            if returnToHive and not is_stopped():
                self.reset()
            return True
        # Determine whether planter-check retry behavior is enabled for current mode
        try:
            mode = int(self.setdat.get("planters_mode", 0))
        except Exception:
            mode = 0

        if mode == 1:
            check_enabled = bool(self.setdat.get("manual_planters_check", False))
        elif mode == 2:
            check_enabled = bool(self.setdat.get("auto_planters_check", False))
        else:
            check_enabled = False

        attempts = 3 if check_enabled else 1
        collect_loot_enabled = bool(self.setdat.get("planters_collect_loot", True))

        # normalize planter name for inventory lookup
        name = planter.lower().replace(" ", "").replace("-", "")
        harvestCounted = False
        harvestTried = False

        def countHarvest():
            # once per collect, even when the planter check goes back for another look
            nonlocal harvestCounted
            if not harvestCounted:
                harvestCounted = True
                statistics.record("planter_harvests", 1)

        for attempt in range(attempts):
            if is_stopped():
                updateHourlyTime()
                return False
            if not self.goToPlanter(planter, field, "collect"):
                if is_stopped():
                    updateHourlyTime()
                    return False
                # If we cannot find the planter in-field, verify inventory before failing.
                # If it is already in inventory, treat this as collected so callers reset timers/state.
                self.findPlanterInInventory(name)
                if not is_stopped():
                    self.toggleInventory("close")
                if self.planterCoords is not None:
                    if is_stopped():
                        updateHourlyTime()
                        return False
                    # an earlier look pressed harvest and couldn't confirm it
                    if harvestTried:
                        countHarvest()
                    self.logger.webhook("", f"{planter.title()} not found in field, but found in inventory. Marking as collected.", "orange", "screen")
                    return finishCollected()
                self.logger.webhook("", f"Unable to find Planter: {planter.title()}" + guide("troubleshooting/planters"), "red", "screen")
                if is_stopped():
                    updateHourlyTime()
                    return False
                self.reset()
                if attempt == attempts - 1:
                    updateHourlyTime()
                    return False
                continue

            # Loot the planter
            if is_stopped():
                updateHourlyTime()
                return False
            self.keyboard.press("e")
            self.clickYes()
            harvestTried = True
            if is_stopped():
                updateHourlyTime()
                return False
            # paper planters have no known harvest message, so only the inventory can prove theirs
            harvested = self.confirmPlanterHarvest(planter)
            if harvested and name != "paper":
                countHarvest()
            if not harvested:
                if is_stopped():
                    updateHourlyTime()
                    return False
                #no harvest message: the planter being back in the inventory also proves it
                self.findPlanterInInventory(name)
                if not is_stopped():
                    self.toggleInventory("close")
                if is_stopped():
                    updateHourlyTime()
                    return False
                if self.planterCoords is None:
                    self.logger.webhook("", f"Couldn't confirm {planter.title()} was harvested" + guide("troubleshooting/planters"), "red", "screen")
                    self.reset()
                    if attempt == attempts - 1:
                        updateHourlyTime()
                        return False
                    continue
                countHarvest()
                self.logger.webhook("", f"Found {planter.title()} in inventory after harvest", "bright green", "screen")
            self.logger.webhook("", f"Looting: {planter.title()} planter", "bright green", "screen", ping_category="ping_conversion_events")
            if collect_loot_enabled:
                self.keyboard.multiWalk(["s","d"], 0.87)
                self.nmLoot(9, 5, "a")
            else:
                self.logger.webhook("", f"Skipping loot collection for {planter.title()} planter", "orange")
            if is_stopped():
                updateHourlyTime()
                return False
            self.setMobTimer(field)
            if is_stopped():
                updateHourlyTime()
                return False

            # If planter-check not enabled, we're done
            if not check_enabled:
                return finishCollected()

            # Planter-check enabled: verify the planter is now in inventory
            # findPlanterInInventory will set self.planterCoords if found
            self.findPlanterInInventory(name)
            if not is_stopped():
                self.toggleInventory("close")
            if is_stopped():
                updateHourlyTime()
                return False
            if self.planterCoords is not None:
                # found the planter in inventory — success
                countHarvest()
                self.logger.webhook("", f"Found {planter.title()} in inventory after collect", "bright green", "screen", ping_category="ping_conversion_events")
                return finishCollected()

            # Not found: log and retry (if attempts remain)
            self.logger.webhook("", f"Planter {planter.title()} not found in inventory after looting (attempt {attempt+1}/{attempts}), retrying.", "red", "screen")
            if is_stopped():
                updateHourlyTime()
                return False
            self.reset()
            time.sleep(1)

        # Exhausted attempts — move on but warn the user
        self.logger.webhook("", f"Planter {planter.title()} still not found in inventory after {attempts} attempts. Keeping planter state and retrying later.", "orange", "screen")
        updateHourlyTime()
        return False

    def confirmPlanterHarvest(self, planter):
        '''Wait up to 3s for the "+1 <planter> Planter" message (just "Planter" for some planters)'''
        name = compactText(planter)
        if name == "paper":
            return True #its harvest message is unknown, so it isn't checked
        deadline = time.time() + 3
        while time.time() < deadline:
            if is_stopped():
                return False
            text = self.readBlueText()
            if name in NAME_ONLY_HARVEST_PLANTERS:
                if "planter" in compactText(text):
                    return True
            elif hasPlanterCountMessage(text, planter, "+"):
                return True
            time.sleep(0.1)
        return False

    def placePlanterInCycle(self, slot, cycle, nextField=None):
        '''
        Returns planter, field, time planter is finish, if gather in field
        Returns none if placing it failed
        nextField: the field of the next planter. When there is a direct path to it, stay here instead of resetting.
        '''
        planter = self.setdat[f"cycle{cycle}_{slot+1}_planter"]
        field = self.setdat[f"cycle{cycle}_{slot+1}_field"]
        glitter = self.setdat[f"cycle{cycle}_{slot+1}_glitter"]
        gather = self.setdat[f"cycle{cycle}_{slot+1}_gather"]
        field_key = field.replace(" ", "_")
        self.set_task_status(f"planter_{field_key}", task="planter", field=field)
        #set the cooldown for planters and place them
        if not self.placePlanter(planter,field, glitter): #make sure the planter was placed
            return
        
        if self.setdat["manual_planters_collect_full"]:
            planterGrowthTime = planterFullGrowSeconds(planter, field, self.glitterUsedOnPlanter)
        else:
            planterGrowthTime = self.setdat["manual_planters_collect_every"]*60*60 
        
        scheduled = scheduledHarvest(self.setdat, slot)
        if scheduled is not None:
            planterGrowthTime = max(0, scheduled - planterTime())
        planterReady = formatHMS(planterGrowthTime)
        self.logger.webhook("", f"Planter will be ready in: {planterReady}", "light blue")

        planterCompleteTime = planterTime() + planterGrowthTime

        if not is_stopped() and not (nextField and self.directPath(nextField)):
            self.reset()

        return (planter, field, planterCompleteTime, gather)
