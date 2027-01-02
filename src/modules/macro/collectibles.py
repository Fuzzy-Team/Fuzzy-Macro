from modules.misc.imageManipulation import average_hash
import math
import re
from difflib import SequenceMatcher, get_close_matches
import sys
import threading
from datetime import timedelta
import modules.controls.mouse as mouse
import modules.misc.settingsManager as settingsManager
from modules.gather_session import gather_entries
from modules.misc import hotbar_limit
from modules.misc.settings_defaults import glitter_slot, glitter_slot_label, hotbar_slot_for
from modules.submacros import patternSync
from modules.submacros.tadAltSync import GO_TO, GO_TO_END, REVERT_DISLIKED, REVERT_UNSEEN, STAY_IN, STAY_IN_END, broadcast_to_field_alts
import modules.screen.ocr as ocr
from modules.controls.sleep import InterruptRequested, is_stopped, pause_aware_time as time, paused_seconds, sleep
from modules.logging import terminal
from modules.macro.game_data import (
    BEESMAS_COLLECTS,
    blenderItems,
    fieldBoosterData,
    fieldTripFields,
    mergedCollectData,
    startLocationDimensions,
    stickerNames,
    windShrineDonationItems,
)
from modules.screen.imageSearch import captureRegionBGR, locateImageInScreen, locateImageOnScreen, locateTransparentImageOnScreen, locateTransparentImagesOnScreen
from modules.screen.screenshot import mssScreenshot


#the fields each booster can boost
fieldBoosterCandidateFields = {
    "blue_booster": ["pine tree", "blue flower", "bamboo", "stump"],
    "red_booster": ["rose", "strawberry", "mushroom", "pepper"],
    "mountain_booster": ["sunflower", "dandelion", "spider", "clover", "pineapple", "pumpkin", "cactus"],
}


#fields fireflies land in at night, leaving Moon Charms for whoever touches them
FIREFLY_FIELDS = ("rose", "cactus", "pineapple", "spider", "strawberry", "bamboo")


def keptStickerIn(text, keptLetters):
    """The kept sticker a question names, or empty. Every known name is compared and only the one explaining the most
    of the text counts, so keeping Scooper doesn't keep Super-Scooper. A long name matches through a one-letter OCR slip.
    text and keptLetters are lowercase letters only."""
    best, bestNames = (0, 0), []
    for name in (name for group in stickerNames.values() for name in group):
        letters = re.sub(r"[^a-z]", "", name.lower())
        matcher = SequenceMatcher(None, autojunk=False)
        matcher.set_seq2(letters)
        for i in range(max(1, len(text)-len(letters)+1)):
            matcher.set_seq1(text[i:i+len(letters)])
            if matcher.quick_ratio() < 0.9 or matcher.ratio() < 0.9:
                continue
            score = (sum(block.size for block in matcher.get_matching_blocks()), matcher.ratio())
            if score > best:
                best, bestNames = score, [(name, letters)]
            elif score == best and (name, letters) not in bestNames:
                bestNames.append((name, letters))
    return next((name for name, letters in bestNames if letters in keptLetters), "")


def showsCooldown(prompt):
    """Return whether the brackets in a prompt hold a time left, not an amount like "(50 Royal Jellies)"."""
    if "(" not in prompt or ":" not in prompt:
        return False
    inside = prompt.rpartition("(")[2].partition(")")[0]
    return bool(re.search(r"\d\s*:\s*\d", inside)) or not re.search(r"[a-z]{3}", inside.lower())


def walkToPrompt(macro, key, words):
    """Walk towards a prompt that the path stopped short of. Returns its text, or False."""
    armed = True  # False while an E key that was already read and turned down is still up
    seen = False

    def eKeyCameUp():
        nonlocal armed, seen
        macro.raiseIfInterrupted()
        if not macro.isBesideEImage("ebutton"):
            armed = True
            return False
        seen = armed
        return seen

    back = {"w": "s", "s": "w", "a": "d", "d": "a"}[key]
    tiles = 6 * 0.2 * 28 / 4  # no further than six walks of 0.2
    while tiles > 0 and not is_stopped():
        seen = False
        try:
            macro.keyboard.keyDown(key, False)
            macro.keyboard.tileWait(tiles, until=eKeyCameUp)
        finally:
            macro.keyboard.keyUp(key, False)
        if not seen:
            break
        tiles = macro.keyboard.walkLeft / 4
        reached = macro.isBesideE(words)
        if reached:
            return reached
        armed = False
        if not is_stopped() and not macro.isBesideEImage("ebutton"):  # slid past it
            macro.keyboard.walk(back, 0.1)
            reached = macro.isBesideE(words)
            if reached:
                return reached
            macro.keyboard.walk(key, 0.1)

    if is_stopped():
        return False
    reached = macro.isBesideE(words)
    # A cooldown, a locked item and a full stock of passes show no E key, so the walk can pass them.
    # Go back over it, reading as it goes.
    for _ in range(5):
        if reached or is_stopped():
            break
        macro.keyboard.walk(back, 0.2)
        reached = macro.isBesideE(words)
    return reached


class CollectiblesMixin:
    def fireflyField(self, field):
        """With Fireflies on and night detected, the first firefly field in the gather list to gather in
        instead of `field`. None when `field` already is one, or the list has none."""
        if not (self.setdat.get("fireflies", False) and self.night) or field in FIREFLY_FIELDS:
            return None
        return next((name for name, _ in gather_entries(self.setdat, self.fieldSettings) if name in FIREFLY_FIELDS), None)

    def collectWindShrine(self, reached):
        cooldownSeconds = self.collectCooldowns["wind_shrine"]

        def normalizeShrineItemName(value):
            text = self.convertCyrillic(str(value or "").replace("_", " ").lower())
            return ''.join(ch for ch in text if ch.isalnum())

        def getShrineItemAliases(value):
            normalizedValue = normalizeShrineItemName(value)
            aliases = {normalizedValue}
            # A full item name must not also accept longer ones containing it ("treat" and "star treat").
            isKnownItem = any(normalizeShrineItemName(knownItem) == normalizedValue for knownItem in windShrineDonationItems)
            for knownItem in windShrineDonationItems:
                if normalizedValue and not isKnownItem and normalizedValue in normalizeShrineItemName(knownItem):
                    aliases.add(normalizeShrineItemName(knownItem))
            if normalizedValue.endswith("y"):
                aliases.add(normalizedValue[:-1] + "ies")
            elif normalizedValue.endswith("s"):
                aliases.add(normalizedValue[:-1])
            else:
                aliases.add(normalizedValue + "s")
            return [alias for alias in aliases if alias]

        def readSelectedShrineItem(nameX, nameY, nameW, nameH):
            itemTextImg = mssScreenshot(nameX, nameY, nameW, nameH)
            textParts = [text for _bbox, (text, _conf) in ocr.ocrRead(itemTextImg)]
            return normalizeShrineItemName(" ".join(textParts))

        def clickWindShrineDialogsUntilGone():
            dialogImg = self.adjustImage("./images/menu", "dialog")
            searchX = self.robloxWindow.mx + math.floor(0.25 * self.robloxWindow.mw)
            searchY = self.robloxWindow.my + math.floor(0.55 * self.robloxWindow.mh)
            searchW = math.floor(0.5 * self.robloxWindow.mw)
            searchH = math.floor(0.4 * self.robloxWindow.mh)
            clickX = self.robloxWindow.mx + self.robloxWindow.mw // 2
            clickY = self.robloxWindow.my + math.floor(0.82 * self.robloxWindow.mh)
            consecutiveMisses = 0

            for _ in range(80):
                dialogVisible = False
                result = locateTransparentImageOnScreen(dialogImg, searchX, searchY, searchW, searchH, 0.65)
                if result:
                    dialogVisible = True
                    _score, loc = result
                    # The middle of the "Click to continue" line, which sits just inside the bottom of the box.
                    clickY = searchY + (loc[1] + dialogImg.shape[0] // 2) // self.robloxWindow.multi
                else:
                    try:
                        dialogText = ''.join([x[1][0] for x in ocr.ocrRead(mssScreenshot(searchX, searchY, searchW, searchH))]).lower()
                        dialogVisible = any(text in dialogText for text in ("wind shrine", "click to continue", "blown", "whirlwind"))
                    except Exception:
                        dialogVisible = False

                if not dialogVisible:
                    consecutiveMisses += 1
                    if consecutiveMisses >= 3:
                        break
                    time.sleep(0.15)
                    continue

                consecutiveMisses = 0
                mouse.moveTo(clickX, clickY)
                mouse.click()
                time.sleep(0.2)

            # One final generic dialog pass catches any follow-up line that appears
            # after the Wind Shrine-specific text has advanced.
            for _ in range(3):
                result = locateTransparentImageOnScreen(dialogImg, searchX, searchY, searchW, searchH, 0.65)
                if not result:
                    break
                _score, loc = result
                mouse.moveTo(clickX, searchY + (loc[1] + dialogImg.shape[0] // 2) // self.robloxWindow.multi)
                mouse.click()
                time.sleep(0.2)

        def lootWindShrineTokens():
            # The rewards land in a ring 5.8 tiles from the middle of the round stone, open towards the shrine.
            # The donation leaves the player on the stone, about a tile left of its middle. Walk along the ring,
            # then back closer to the stone and once more further out, in case the player stood elsewhere.
            back = 2.3  # tiles past the middle, just short of the shrine's feet
            self.keyboard.tileWalk("a", 4.7)
            self.keyboard.tileWalk("w", back + 0.7)
            for radius, across, stepOut in ((5.8, "d", 0), (4.5, "a", 1.3), (7.1, "d", 2.6)):
                if stepOut:
                    self.keyboard.tileWalk("a", stepOut)
                side, corner = back + 0.4 * radius, 0.6 * radius * math.sqrt(2)
                self.keyboard.tileWalk("s", side)
                self.keyboard.multiTileWalk(["s", across], corner)
                self.keyboard.tileWalk(across, 0.8 * radius)
                self.keyboard.multiTileWalk(["w", across], corner)
                self.keyboard.tileWalk("w", side)

        item = str(self.setdat.get("wind_shrine_item", "field dice")).replace("_", " ").lower()
        itemAliases = getShrineItemAliases(item)
        quantity = max(1, int(self.setdat.get("wind_shrine_quantity", 1) or 1))
        # A waiting quest donation goes first, in place of the settings' item for this visit.
        questDonation = next(iter(self.pendingQuestObjectives("donate")), None)
        if questDonation:
            item = questDonation["action"].partition("_")[2].partition("_")[2]
            itemAliases = getShrineItemAliases(item)
            # A long row is donated over several visits; the quest log is read again before the next one.
            quantity = min(self.questItemsLeft(questDonation), 500)
        time.sleep(2)

        # Open the shrine item selector from the initial dialog.
        mouse.moveTo(self.robloxWindow.mx + self.robloxWindow.mw // 2, self.robloxWindow.my + math.floor(0.74 * self.robloxWindow.mh) - 5)
        mouse.click()
        time.sleep(0.5)

        try:
            itemImg = self.adjustImage("./images/inventory", item)
        except Exception:
            itemImg = None

        # Part of "star jelly", or its picture, could pick another offering for a quest
        wholeName = questDonation and item == "star jelly"
        foundItem = False
        # The game draws the picker at the same size in every window; only its centre moves.
        selectorCenterX = self.robloxWindow.mx + math.floor(0.515 * self.robloxWindow.mw)
        selectorCenterY = self.robloxWindow.my + math.floor(0.535 * self.robloxWindow.mh)
        searchX = selectorCenterX - 250
        searchY = selectorCenterY - 100
        searchW = 500
        searchH = 300
        nameX = selectorCenterX - 230
        nameY = selectorCenterY - 75
        nameW = 200
        nameH = 70
        nextX = selectorCenterX + 157
        nextY = selectorCenterY - 45
        knownNames = [normalizeShrineItemName(known) for known in windShrineDonationItems]
        for _ in range(80):
            selectedItemText = readSelectedShrineItem(nameX, nameY, nameW, nameH)
            # The offering on show: the name closest to the text, else the longest name in it, so that
            # "gifted gold egg" is never taken for "gold egg", not even with a misread letter.
            shownItem = next(iter(get_close_matches(selectedItemText, knownNames, 1, 0.8)), None) or max(
                (known for known in knownNames if known in selectedItemText), key=len, default=None)
            if selectedItemText in itemAliases or not wholeName and len(selectedItemText) >= 3 and (
                any(shownItem.startswith(alias) for alias in itemAliases) if shownItem else
                any(alias in selectedItemText for alias in itemAliases)
                # Part of a name only counts when no other offering has it too
                or all(any(known.startswith(alias) for alias in itemAliases) for known in knownNames if selectedItemText in known)
                and any(selectedItemText in alias for alias in itemAliases)
            ):
                foundItem = True
                break
            if itemImg is not None and not wholeName and not shownItem:
                itemMatch = locateImageOnScreen(itemImg, searchX, searchY, searchW, searchH, 0.62)
                if itemMatch and itemMatch[0] > 0.62:
                    foundItem = True
                    break
            if is_stopped():
                return None
            mouse.moveTo(nextX, nextY)
            mouse.click()
            time.sleep(0.15)
        if is_stopped():
            return None

        if not foundItem:
            self.logger.webhook("", f"Wind Shrine offering failed: could not find {item.title()} in shrine selector", "red", "screen")
            if sys.platform == "win32":
                # E leaves the picker open on Windows. Click Cancel, then the message that follows it.
                mouse.moveTo(selectorCenterX + 78, selectorCenterY + 127)
                mouse.click()
                time.sleep(0.5)
                clickWindShrineDialogsUntilGone()
            else:
                self.keyboard.press("e")
            if questDonation:
                self.questItemShort[questDonation["id"]] = time.time()
            else:
                self.saveTiming("wind_shrine", remaining=30*60) # or every pass goes back for an item that has run out
                self.collectBackedOff = "wind_shrine"
            return None

        addX = selectorCenterX + 157
        addY = selectorCenterY + 40
        mouse.moveTo(addX, addY)
        for _ in range(max(0, quantity - 1)):
            if is_stopped():
                return None
            mouse.click()
            time.sleep(0.04)

        donateX = selectorCenterX - 72
        donateY = selectorCenterY + 116
        mouse.moveTo(donateX, donateY)
        mouse.click()
        time.sleep(2)
        clickWindShrineDialogsUntilGone()
        self.logger.webhook("", f"Offered {item.title()} x{quantity} to Wind Shrine", "bright green", "screen")
        if questDonation:
            self.questItemUses[questDonation["id"]] = self.questItemUses.get(questDonation["id"], 0) + quantity
        time.sleep(0.5)
        lootWindShrineTokens()
        self.logger.webhook("", "Collected loot from Wind Shrine", "bright green", "screen")
        return cooldownSeconds

    def scheduleFieldBoosterGlitterExtension(self):
        """Use Glitter at 14:30 of a detected field booster."""
        if not self.setdat.get("field_booster_glitter_extend_enabled", False):
            return

        extended = threading.Event()
        glitterSlot = glitter_slot(self.setdat)
        with self._fieldBoosterGlitterLock:
            self._fieldBoosterGlitterGeneration += 1
            generation = self._fieldBoosterGlitterGeneration
            boost = self.fieldBoost
            mainBoost = self.mainBoost

        def stillCurrent():
            # An Auto Field Boost roll replaces fieldBoost but doesn't end this booster, so only the generation counts.
            return generation == self._fieldBoosterGlitterGeneration and (self.run is None or self.run.value != 0)

        def extendLater():
            # Leave enough time for an inventory search before the 15-minute boost expires.
            time.sleep(14 * 60 + 30)
            # The game can refresh the boost's icon before the inventory is closed and the use is recorded, or a
            # pause can come in between. Until then the buff bar scan must not take it for a new boost.
            with self._fieldBoosterGlitterLock:
                if not stillCurrent():
                    return
                self.fieldBoostExtending = boost
            try:
                useGlitter()
            except InterruptRequested:
                # A task request can end this while the inventory closes, after the Glitter was used. The alts then
                # stay away from this boost for as long as an extension would last.
                with self._fieldBoosterGlitterLock:
                    if stillCurrent():
                        self.fieldBoostExtendedAt = time.time()
                raise
            finally:
                if self.fieldBoostExtending is boost:
                    self.fieldBoostExtending = None

        def useGlitter():
            # This runs beside the macro, and the inventory can fail to open while it is travelling,
            # so try a few times in the 30s the boost has left. A search takes several seconds, so none
            # starts in the last 10: Glitter used after the boost has ended extends nothing.
            lastStart = time.time() + 20
            for attempt in range(3):
                with self._fieldBoosterGlitterLock:
                    if not stillCurrent():
                        return
                try:
                    usedSlot = self.useGlitterFromSlot(glitterSlot)
                    break
                except RuntimeError as error:
                    if is_stopped():
                        return
                    if attempt == 2 or time.time() + 7 > lastStart:
                        with self._fieldBoosterGlitterLock:
                            if not stillCurrent():
                                return
                        self.logger.webhook("", f"Could not extend field booster: {error}", "red")
                        return
                    time.sleep(7)
            usedAt = time.time()
            # Inventory search can outlive the roll or profile. Keep the original timestamp for hotbar use.
            with self._fieldBoosterGlitterLock:
                if not stillCurrent():
                    return
                self.fieldBoostExtendedAt = usedAt
                followed = mainBoost and self.mainBoost == mainBoost
                if followed:
                    self.mainBoost = (mainBoost[0], usedAt)
                settings = self.setdat
                extended.set()
            if followed:
                broadcast_to_field_alts(settings, f"{STAY_IN}{mainBoost[0]}{STAY_IN_END}")
            self.logger.webhook("", f"Used Glitter from {glitter_slot_label(usedSlot)}; extending field booster", "bright green")

        threading.Thread(target=extendLater, name="field-booster-glitter-extension", daemon=True).start()
        return extended

    def useGlitterFromSlot(self, slot):
        """Use a Glitter hotbar slot. For slot 0, use the slot Glitter is set in, else the inventory.
        Returns the slot used, 0 for the inventory. Raises RuntimeError if Glitter wasn't used."""
        slot = int(slot) or hotbar_slot_for(self.setdat, "glitter")
        if slot == 0:
            if not self.useItemInInventory("glitter"):
                raise RuntimeError("Glitter could not be used from the inventory")
        elif not self.pressHotbarSlot(slot):
            if not hotbar_limit.available(self.setdat, slot):
                raise RuntimeError(f"hotbar slot {slot} is at its daily limit")
            raise RuntimeError("the macro was stopped" if is_stopped() else "the key was not sent")
        return slot


    def antChallenge(self):
        self.logger.webhook("","Travelling: Ant Challenge","light blue")
        if getattr(self, "beesRestingAfterDeath", False) is True and hasattr(self, "waitForBeesAtHive"):
            if not self.waitForBeesAtHive(onlyAfterDeath=True):
                return False
        if not self.travelViaCannon("Ant Challenge"):
            return False
        self.runPath("boss/ant_challenge")
        # The dispatcher runs this with resetAfter=False, so record where the player
        # ends up: the next travel then resets first instead of walking to the cannon
        # from the Ant Challenge area.
        self.location = "ant challenge"
        time.sleep(0.5)

        # If the red box (where E would be) says 'need', fetch a free ant pass
        beside_text = self.getTextBesideE() or ""
        if "need" in beside_text.lower():
            if not self.setdat.get("ant_pass_dispenser"):
                self.logger.webhook("", "No Ant Pass and the free dispenser is off", "orange", "screen")
                self.questCollectBackoff["ant_challenge"] = time.time()
                return False
            self.logger.webhook("", "No ant passes detected — fetching free ant pass","dark brown")
            try:
                self.reset(convert=False)
                self.collect("ant_pass_dispenser")
            except InterruptRequested:
                raise
            except Exception:
                self.logger.webhook("", "Failed to collect ant pass","red", "screen", ping_category="ping_critical_errors")
            else:
                # the player is at the dispenser now, so walk back before reading the challenge prompt
                self.logger.webhook("","Travelling: Ant Challenge","light blue")
                if not self.travelViaCannon("Ant Challenge"):
                    return False
                self.runPath("boss/ant_challenge")
                self.location = "ant challenge"
            time.sleep(1)
            if "need" in (self.getTextBesideE() or "").lower():
                self.logger.webhook("", "Still no Ant Pass", "orange", "screen")
                self.questCollectBackoff["ant_challenge"] = time.time()
                return False

        if self.isBesideE(["spen","play"], ["need"]):
            self.logger.webhook("","Start Ant Challenge","bright green", "screen")
            self.keyboard.press("e")
            time.sleep(1)
            self.placeSprinkler()
            if is_stopped():
                return False
            # Clicks and holds land where the cursor is. Put it back in the game first: on the
            # virtual display it can be on the real screen, and a held click there never reaches Roblox.
            self.moveMouseToDefault()
            mouse.click()
            time.sleep(1)
            self.keyboard.walk("s",1.5)
            self.keyboard.walk("w",0.15)
            self.keyboard.walk("d",0.3)
            challengeStart = time.time()

            def clickKeepOld(keepOld=None):
                if keepOld is None:
                    keepOld = self.keepOldCheck()
                if keepOld is None:
                    keepOld = (
                        int(self.robloxWindow.mx + self.robloxWindow.mw/2),
                        int(self.robloxWindow.my + self.robloxWindow.mh*0.58),
                    )
                time.sleep(0.1)
                mouse.moveTo(*keepOld)
                time.sleep(0.2)
                mouse.click()

            try:
                # In the try so a fail-safe or interrupt during the press still reaches
                # the finally below and releases the button.
                mouse.mouseDown()
                while True:
                    # checkPauseAndWait keeps the mouse released while paused and raises on interrupt
                    pausedBefore = paused_seconds()
                    checkStart = time.time()
                    if self.checkPauseAndWait():
                        return False
                    wasPaused = paused_seconds() > pausedBefore
                    if wasPaused:
                        # paused wall-clock time does not count against the challenge timeout
                        challengeStart += time.time() - checkStart
                    keepOld = self.keepOldCheck()
                    if keepOld is not None:
                        mouse.mouseUp()
                        self.logger.webhook("","Ant Challenge Complete","bright green", "screen", ping_category="ping_ant_challenge")
                        clickKeepOld(keepOld)
                        return True
                    if self.blueTextImageSearch("died", 0.8):
                        mouse.mouseUp()
                        if hasattr(self, "notePlayerDied"):
                            self.notePlayerDied()
                        self.logger.webhook("","Player died during Ant Challenge; resetting", "red", "screen", ping_category="ping_character_deaths")
                        self.reset(convert=False)
                        return False
                    if time.time() - challengeStart > 8*60:
                        mouse.mouseUp()
                        self.logger.webhook("","Ant Challenge timed out waiting for score popup; pressing Keep Old and resetting", "red", "screen", ping_category="ping_critical_errors")
                        clickKeepOld()
                        self.reset(convert=False)
                        return False
                    if wasPaused:
                        # a pause was waited out: hold left click again once the checks above pass.
                        # The cursor may have been moved while paused, so put it back in the game first.
                        self.moveMouseToDefault()
                        mouse.mouseDown()
                    time.sleep(0.25)
            finally:
                mouse.mouseUp()

        self.logger.webhook("", "Cant start ant challenge", "red", "screen", ping_category="ping_critical_errors")
        return False

    def hasStickerStackRespawned(self):
        # An unreadable or unanswered dialog retries in 15 minutes without overwriting the saved buff duration.
        if time.time() < getattr(self, "stickerStackRetryAt", 0):
            return False
        with open(settingsManager.ensureUserFile("sticker_stack.txt"), "r") as f:
            stickerStackCD = int(f.read())
        return self.hasRespawned("sticker_stack", stickerStackCD)

    def collectStickerPrinter(self):
        self.set_task_status("sticker_printer", activity="sticker_printer")
        reached = False
        for _ in range(2):
            if is_stopped():
                return
            self.logger.webhook("","Travelling: Sticker Printer","light blue")
            if not self.travelViaCannon("Sticker Printer"):
                return
            if is_stopped():
                return
            self.runPath("collect/sticker_printer")
            if is_stopped():
                return
            self.location = "collect"
            for _ in range(6):
                if is_stopped():
                    return
                self.keyboard.walk("w", 0.2)
                reached = self.isBesideE(["inspect", "stick", "print"])
                if reached: break
            if reached: break
            self.logger.webhook("", "Failed to reach sticker printer", "orange", "screen")
            self.reset(convert=False)
        else:
            self.leaveUnreached("sticker_printer")
            return
        self.collectBackedOff = None

        if is_stopped():
            return
        self.keyboard.press("e")
        eggPosData = {
            "basic": -95, 
            "silver": -40,
            "gold": 15,
            "diamond": 70,
            "mythic": 125
        }
        time.sleep(2)
        eggPos = eggPosData[self.setdat["sticker_printer_egg"]]
        mouse.moveTo(self.robloxWindow.mx+(self.robloxWindow.mw//2+eggPos), self.robloxWindow.my+(4*self.robloxWindow.mh//10-20))
        time.sleep(0.2)
        mouse.click()
        time.sleep(1)
        confirmImg = self.adjustImage("./images/menu", "confirm")
        if not locateImageOnScreen(confirmImg, self.robloxWindow.mx+(self.robloxWindow.mw//2+150), self.robloxWindow.my+(4*self.robloxWindow.mh//10+160), 120, 60, 0.7):
            self.logger.webhook("", "Sticker printer on cooldown", "orange", "screen")
            self.keyboard.press("e")
            self.saveTiming("sticker_printer")
            return
        #confirm
        mouse.moveTo(self.robloxWindow.mx+(self.robloxWindow.mw//2+225), self.robloxWindow.my+(4*self.robloxWindow.mh//10+195))
        time.sleep(0.1)
        mouse.click()
        time.sleep(0.2)
        mouse.moveBy(0, 3)
        time.sleep(0.1)
        mouse.click()
        time.sleep(0.2)
        if is_stopped():
            return
        answered = self.clickYes(detect=True)
        if answered is None:
            if is_stopped():
                return
            self.clickNo()
            self.logger.webhook("", "Sticker Printer: couldn't confirm the question, answered No and left it on", "orange", "screen")
            self.keyboard.press("e")
            self.saveTiming("sticker_printer")
            return
        if not answered:
            if is_stopped():
                return
            egg = self.setdat["sticker_printer_egg"]
            self.logger.webhook("", f"No {egg} eggs left, Sticker Printer has been disabled", "red", "screen", ping_category="ping_critical_errors")
            self.updateGUI.value = 1
            self.setdat["sticker_printer"] = False
            settingsManager.saveProfileSetting("sticker_printer", False)
            self.keyboard.press("e")
            return
        #wait for sticker to generate
        time.sleep(7)
        if is_stopped():
            return
        self.logger.webhook("", "Claimed sticker", "bright green", "sticker", ping_category="ping_sticker_events")
        self.saveTiming("sticker_printer")
        time.sleep(1)
        self.toggleInventory("close")

    def leaveUnreached(self, objective):
        """Wait half an hour, or the item's own cooldown if shorter, before going back to one that wasn't reached."""
        # Sticker Stack's cooldown is not in collectCooldowns; it has a retry time of its own.
        wait = 30*60 if objective == "sticker_stack" else min(30*60, self.collectCooldowns.get(objective, 0))
        if not wait or is_stopped():
            return
        displayName = objective.replace("_", " ").title()
        self.logger.webhook("", f"Leaving {displayName} for {wait // 60} minutes", "orange")
        if objective == "sticker_stack":
            self.stickerStackRetryAt = time.time() + wait
        else:
            self.saveTiming(objective, remaining=wait)
        self.collectBackedOff = objective

    def collect(self, objective):
        self.set_task_status(objective, activity=objective)
        reached = None
        objectiveData = mergedCollectData[objective]
        displayName = objective.replace("_"," ").title()
        st = time.time()
        def updateHourlyTime():
            self.hourlyReport.addHourlyStat("misc_time", time.time()-st)
        # A Coconut Dispenser that has not been reached since it was backed off gets one try, not three.
        tries = 1 if getattr(self, "unreachedDispenser", None) == objective else 3
        for i in range(tries):
            if is_stopped():
                updateHourlyTime()
                return
            self.logger.webhook("",f"Travelling: {displayName}","light blue")
            if objective in ["honey_dispenser", "gingerbread"]:
                self.reset(convert=False)
            else:
                if not self.travelToField(fieldTripFields.get(objective, ""), displayName):
                    updateHourlyTime()
                    return
            if is_stopped():
                updateHourlyTime()
                return
            self.location = "collect"
            # Special-case: run a bespoke sequence for Honey Storm instead of the
            # default path/walk system.
            if objective == "honeystorm":
                self.runPath("collect/stockings")
                if is_stopped():
                    updateHourlyTime()
                    return
                self.keyboard.walk("a",1.25, False)
                self.keyboard.walk("s",1.5)
                self.keyboard.walk("d",0.45)
                reached = self.isBesideE(objectiveData[0])
                for _ in range(10):
                    if is_stopped():
                        updateHourlyTime()
                        return
                    if reached or self.checkPauseAndWait():
                        break
                    self.keyboard.walk("s", 0.4)
                    reached = self.isBesideE(objectiveData[0])
                if not reached:
                    self.logger.webhook("", "Failed to reach Honey Storm summon point", "orange", "screen")
                    self.leaveUnreached(objective)
                    updateHourlyTime()
                    return
                self.collectBackedOff = None
                if showsCooldown(reached):
                    cooldownSeconds = objectiveData[2]
                    cd = self.cdTextToSecs(reached, True, cooldownSeconds)
                    if cd:
                        cooldownFormat = timedelta(seconds=cd)
                        self.logger.webhook("", f"Honey Storm is on cooldown ({cooldownFormat} remaining)", "orange", "screen")
                        self.saveTiming(objective, remaining=cd)
                        return
                # Execute honey storm actions
                if is_stopped():
                    updateHourlyTime()
                    return
                self.keyboard.press("e")
                time.sleep(0.5)
                self.saveTiming("honeystorm")
                self.logger.webhook("", "Honey Storm summoned", "bright green", "screen")
                if not self.setdat.get("honeystorm_collect_tokens", False):
                    self.reset(convert=True)
                    return
                # Clover is right next to the summon pad. Walk in and gather from here. The distances are 3s right
                # then 0.75s forward at 27 walkspeed, and walk() takes seconds at 28 walkspeed.
                self.keyboard.walk("d", 3 * 27 / 28)
                self.keyboard.walk("w", 0.75 * 27 / 28)
                if is_stopped():
                    updateHourlyTime()
                    return
                self.location = "clover"
                if not self.placeSprinkler():
                    self.logger.webhook("", "Failed to land in Clover", "orange", "screen")
                    self.reset(convert=True)
                    return
                # The storm drops Honey Tokens, which the default token lists ignore. Allow them for this
                # gather only, on top of the user's Clover token lists.
                honeyTokens = ["Honey Token", "Duped Honey Token"]
                ranking = settingsManager.loadFuzzyAITokenRanking("clover", self.setdat.get("ai_token_hive_color"))
                ignored = [t for t in ranking["ignored_tokens"].split(",") if t.strip() not in honeyTokens]
                self.gather("clover", {
                    "shape": "fuzzy_ai_gather",
                    "shift_lock": False,
                    "field_drift_compensation": True,
                    "skip_travel": True,
                    "honey_wreath_return": False,
                    "size": "s",
                    "width": 5,
                    "turn": "none",
                    "turn_times": 0,
                    "mins": 1,
                    "fuzzy_ai_preferred_tokens": ",".join(honeyTokens + [ranking["preferred_tokens"]]),
                    "fuzzy_ai_ignored_tokens": ",".join(ignored),
                    "fuzzy_ai_allow_tokens": honeyTokens,
                })
                return
            # Tolerate a missing path file and continue to per-objective handling.
            self.runPath(f"collect/{objective}", fileMustExist=False)
            if is_stopped():
                updateHourlyTime()
                return
            reached = self.isBesideE(objectiveData[0])
            if not reached and objectiveData[1] is not None:
                reached = walkToPrompt(self, objectiveData[1], objectiveData[0])
            # A long glide lands between the Stockings circle and the fireplace, and the steps left pass behind
            # the circle. Step back level with it and return across it. From against the fireplace that takes two steps.
            if objective == "stockings" and not reached and not is_stopped():
                self.keyboard.walk(objectiveData[1], 5 * 0.2)  # back to where the walk towards it ended
                for key in ["s", "s"] + ["d"] * 6:
                    if is_stopped():
                        break
                    self.keyboard.walk(key, 0.2)
                    reached = self.isBesideE(objectiveData[0])
                    if reached:
                        break
            if is_stopped():
                updateHourlyTime()
                return
            if reached: break
            self.logger.webhook("", f"Failed to reach {displayName}", "orange", "screen")
            if objective == "buy_ant_pass":
                self.logger.webhook("", "Maybe you have maxed out ant passes?", "orange")
            # The wreath is claimed with a full backpack, which the first reset already loses. Don't go again;
            # the caller resets.
            if objective == "wreath": break
            if i != tries - 1: self.reset(convert=False)
        
        if not reached:
            # The Coconut Crab stays until it is beaten and kills whoever walks past, so trying again right away fails too.
            if objective == "coconut_dispenser" and not is_stopped():
                self.logger.webhook("", "The Coconut Crab may be in the way; leaving it for at least an hour", "orange")
                self.saveTiming(objective, remaining=60*60)
                self.collectBackedOff = objective
                self.unreachedDispenser = objective
            elif objective == "wreath" and not is_stopped():
                self.saveTiming(objective) # or the next full backpack goes straight back
                self.collectBackedOff = objective
            else:
                self.leaveUnreached(objective)
            updateHourlyTime()
            return
        # Only a trip that arrives clears this: a Reset runs collect again within the same task, and that try can fail too.
        self.collectBackedOff = None
        if getattr(self, "unreachedDispenser", None) == objective:
            self.unreachedDispenser = None
        # A locked Beesmas item shows a message where the prompt goes, naming the item but with no E key.
        # A cooldown has no E key either, and is read off its timer below.
        # The Gummy Beacon's messages are told apart below.
        def showsEKey():
            if self.isBesideEImage("ebutton"):
                return True
            time.sleep(0.5)  # one missed look must not cost a whole cooldown
            return bool(self.isBesideEImage("ebutton"))
        if objective in BEESMAS_COLLECTS and objective != "gummy_beacon" and "(" not in reached and not showsEKey():
            self.logger.webhook("", f"{displayName} is not unlocked", "orange", "screen")
            if not is_stopped():
                self.saveTiming(objective)
                self.collectBackedOff = objective
            updateHourlyTime()
            return
        if objective in ("ant_pass_dispenser", "robo_pass_dispenser"):
            reachedText = str(reached).lower()
            kind = objective.split("_")[0]
            if (
                kind in reachedText
                and (("already" in reachedText and "pass" in reachedText) or ("10" in reachedText and "more" in reachedText))
            ):
                self.logger.webhook("", f"You already have the most {kind} passes", "orange", "screen")
                if not is_stopped():
                    self.saveTiming(objective)
                updateHourlyTime()
                return
        if objective == "gummy_beacon":
            reachedText = str(reached).lower()
            if "siege" in reachedText and "progress" in reachedText:
                self.logger.webhook("", "Gummy Beacon is already active", "orange", "screen")
                if not is_stopped():
                    self.saveTiming(objective)
                updateHourlyTime()
                return
            if ("satellite" in reachedText or "satelite" in reachedText) and "vibes" in reachedText:
                self.logger.webhook("", "Gummy Beacon is not unlocked", "orange", "screen")
                if not is_stopped():
                    self.saveTiming(objective)
                updateHourlyTime()
                return
            if showsCooldown(reachedText):
                cd = self.cdTextToSecs(reachedText, True, self.collectCooldowns[objective])
                if cd:
                    cooldownFormat = timedelta(seconds=cd)
                    self.logger.webhook("", f"{displayName} is on cooldown ({cooldownFormat} remaining)", "orange", "screen")
                    self.saveTiming(objective, remaining=cd)
                    updateHourlyTime()
                    return
        cooldownSeconds = objectiveData[2]
        remaining = None
        returnVal = None
        if showsCooldown(reached):
            cd = self.cdTextToSecs(reached, True, self.collectCooldowns[objective])
            if cd: cooldownSeconds = remaining = cd
            cooldownFormat = timedelta(seconds=cooldownSeconds)
            self.logger.webhook("", f"{displayName} is on cooldown ({cooldownFormat} remaining)", "orange", "screen")
        else: #not on cooldown
            if objective in fieldBoosterData:
                #the buff bar scan would otherwise move the alts for this booster before the field is read below
                self.buffBarBoostPausedUntil = time.time() + 120 #safety cap, cleared once the field is handled below
            for _ in range(1 if objective == "sticker_stack" else 2):
                self.keyboard.press("e")
            #run the claim path (if it exists)
            if is_stopped():
                updateHourlyTime()
                return
            self.runPath(f"collect/claim/{objective}", fileMustExist=False)
            if is_stopped():
                updateHourlyTime()
                return
            if "memory_match" in objective:
                if objective == "memory_match":
                    mmType = "normal"
                else:
                    mmType = objective.split("_")[0]
                time.sleep(2)
                self.logger.webhook("", f"Solving: {displayName}", "dark brown", "screen")
                self.canDetectNight = False
                try:
                    completed = self.memoryMatch.solveMemoryMatch(mmType, *self.memoryMatchRewards(mmType))
                finally:
                    self.canDetectNight = True
                time.sleep(2)
                if completed:
                    self.logger.webhook("", f"Completed: {displayName}", "bright green", "blue")
                elif not is_stopped():
                    self.logger.webhook("", f"Could not confirm completion of {displayName}", "orange", "screen")
            elif objective in fieldBoosterData:
                claimedAt = time.time()
                sleep(3)
                # Reuse AFB parsing logic to robustly detect boosted field names, but only let it
                # match fields this booster can boost so another field name in the feed can't win.
                candidateFields = fieldBoosterCandidateFields.get(objective, list(startLocationDimensions.keys()))
                bluetexts = ""
                detectedBoostedFields = []
                #get the blue texts up to 4 times to avoid missing the field, stopping once an explicit boost line matches
                for _ in range(4):
                    if is_stopped():
                        updateHourlyTime()
                        return
                    bluetexts += ocr.readBlueText(self.robloxWindow).lower() + "\n"
                    if is_stopped():
                        updateHourlyTime()
                        return
                    detectedBoostedFields = self._extractAFBBoostedFields(
                        bluetexts, candidateFields, allowFallback=False
                    )
                    if detectedBoostedFields:
                        break
                if not detectedBoostedFields:
                    detectedBoostedFields = self._extractAFBBoostedFields(bluetexts, candidateFields)
                boostedField = detectedBoostedFields[-1] if detectedBoostedFields else ""
                returnVal = boostedField
                self.logger.webhook("", f"Collected: {displayName}, Boosted Field: {boostedField.title()}", "bright green", "screen")
                if boostedField:
                    with self._fieldBoosterGlitterLock:
                        boost = self.fieldBoost = (boostedField, time.time())
                        self.fieldBoostExtendedAt = None
                        self._fieldBoosterGlitterGeneration += 1 #a search for the last booster can't mark this one
                    #field alts follow the main only into a boosted field it gathers in
                    if self.setdat.get("gather_boosted", False):
                        self.mainBoost = (boostedField, time.time())
                        if str(self.setdat.get("field_alt_webhook", "") or "").strip():
                            patternSync.arm(self.setdat, boostedField, int(self.setdat.get("pattern_sync_field_alts", 3) or 0))
                        broadcast_to_field_alts(self.setdat, f"{GO_TO}{boostedField}{GO_TO_END}")
                    else:
                        self.mainBoost = None #the field alts are sent back, so no boost is being followed
                        broadcast_to_field_alts(self.setdat, REVERT_DISLIKED)
                    extendFieldBooster = self.setdat.get("field_booster_glitter_extend_enabled", False)
                    #on a thread because moving the alts waits over 10s, which would waste the start of the
                    #main's booster and stall the walk into the boosted field.
                    threading.Thread(
                        target=self.tadAltSync.sync_to_field_boost,
                        args=(boost,),
                        kwargs={
                            "extended": self.scheduleFieldBoosterGlitterExtension() if extendFieldBooster else None,
                            "extension_duration": 15 * 60 if extendFieldBooster else 0,
                            "claimed_at": claimedAt,
                        },
                        name="tad-alt-sync-boost",
                        daemon=True,
                    ).start()
                else:
                    self.mainBoost = None
                    broadcast_to_field_alts(self.setdat, REVERT_UNSEEN)
                    self.tadAltSync.initialize_alts()
                if is_stopped():
                    updateHourlyTime()
                    return
                self.buffBarBoostPausedUntil = 0
                self.saveTiming("last_booster")
            elif objective == "sticker_stack":
                if "your" in reached or "activated" in reached:
                    self.logger.webhook("", "Sticker Stack on cooldown", "orange", "screen")
                    if not is_stopped():
                        # the saved time says it is due, so without a wait the macro comes straight back
                        self.stickerStackRetryAt = time.time() + 15*60
                        self.collectBackedOff = objective
                    updateHourlyTime()
                    return
                if not self.claimStickerStack():
                    updateHourlyTime()
                    return
            elif objective == "wind_shrine":
                if self.collectWindShrine(reached) is None:
                    updateHourlyTime()
                    return
            else:
                time.sleep(0.1)
                self.logger.webhook("", f"Collected: {displayName}", "bright green", "screen")
        if is_stopped():
            updateHourlyTime()
            return
        self.saveTiming(objective, remaining=remaining)
        updateHourlyTime()
        return returnVal

    def closeBlenderGUI(self):
        mouse.moveTo(self.robloxWindow.mx+(self.robloxWindow.mw/2-250), self.robloxWindow.my+(math.floor(self.robloxWindow.mh*0.48))-200)
        time.sleep(0.1)
        mouse.click()

    def blender(self, blenderData, questCraft=None):
        """questCraft: (item, quantity) a quest asked for, crafted instead of the next Blender slot.
        The slot cycle is left as it was. Returns False when the quest item can't be crafted."""
        self.set_task_status("blender", activity="blender")
        itemNo = blenderData["item"]
        st = time.time()
        def updateHourlyTime():
            self.hourlyReport.addHourlyStat("misc_time", time.time()-st)

        def saveBlenderData():
            settingsManager.saveUserLiteral("blender.txt", blenderData)
            updateHourlyTime()
            noteWork = getattr(self, "noteWork", None)
            if callable(noteWork):
                noteWork("blender")
        
        def canCraftSlot(slot):
            #item must be in the active queue, set, and have repeats
            return (
                isinstance(slot, int) and not isinstance(slot, bool)
                and 1 <= slot <= self.setdat["blender_slots"]
                and self.setdat[f"blender_item_{slot}"] != "none"
                and (self.setdat[f"blender_repeat_{slot}"] > 0 or self.setdat[f"blender_repeat_inf_{slot}"])
            )

        def getNextItem():
            slots = self.setdat["blender_slots"]
            nextItem = itemNo
            for _ in range(slots + 1):
                nextItem += 1
                if nextItem > slots:
                    nextItem = 1
                if canCraftSlot(nextItem):
                    return nextItem
            return 0 #no items to craft

        def skipUnavailableCraft(reason):
            # Do not confirm a craft that the blender rejected or whose quantity
            # could not be read. Moving to another configured slot leaves this
            # slot's repeat count and the craft timer untouched so it can retry.
            if is_stopped():
                return
            self.logger.webhook("", reason, "orange", "screen")
            self.closeBlenderGUI()
            if is_stopped():
                return
            nextItem = getNextItem()
            if nextItem and nextItem != itemNo:
                blenderData["item"] = nextItem
                # On a first run collectTime is still 0, which makes the next
                # blender() call re-run its initialization getNextItem() and
                # advance past the slot just selected. Mark the blender as due
                # so blenderData["item"] is preserved on the next dispatch.
                if blenderData["collectTime"] == 0:
                    blenderData["collectTime"] = time.time()
                saveBlenderData()
            else:
                if not is_stopped():
                    # A single configured slot, or one with no repeats left,
                    # would otherwise be retried on every macro loop. Back off
                    # for five minutes whether collectTime was 0 or expired.
                    blenderData["collectTime"] = time.time() + 5 * 60
                    saveBlenderData()
                else:
                    updateHourlyTime()

        # A saved slot can outlive the queue or lose its recipe/repeats (a slot was
        # removed, the profile has fewer slots, or blender.txt was edited). Rescan
        # instead of indexing a missing slot or crafting an unavailable recipe.
        savedItem = blenderData["item"]
        invalidSavedItem = (
            isinstance(savedItem, bool)
            or not isinstance(savedItem, int)
            or not (0 <= savedItem <= self.setdat["blender_slots"])
        )
        # Keep an in-range but ineligible saved slot so getNextItem() advances
        # to the following recipe instead of restarting at slot 1.
        itemNo = 0 if invalidSavedItem else savedItem
        staleItem = invalidSavedItem or (savedItem != 0 and not canCraftSlot(savedItem))

        #check if item is none (settings got changed but user did not reset the blender data)
        #or first blender of the reset, or a stale saved slot
        if not questCraft and (blenderData["collectTime"] == 0 or staleItem):
            # item already names the next slot; only advance when that saved
            # slot cannot be crafted (a fresh reset stores slot 1 here).
            if not canCraftSlot(itemNo):
                itemNo = getNextItem() #advance to the next craftable slot
            if not itemNo and blenderData["collectTime"] <= 0: #no items available and no craft to collect
                blenderData["item"] = itemNo
                blenderData["collectTime"] = -1
                saveBlenderData()
                return
        elif questCraft and not itemNo:
            # A quest craft sets collectTime, so the regular Blender would skip its
            # first-run init and find no item. Pick the first slot now.
            blenderData["item"] = getNextItem()

        for _ in range(2):
            if is_stopped():
                updateHourlyTime()
                return
            self.logger.webhook("","Travelling: Blender","light blue")
            if not self.travelViaCannon("Blender"):
                updateHourlyTime()
                return
            if is_stopped():
                updateHourlyTime()
                return
            self.runPath("collect/blender")
            if is_stopped():
                updateHourlyTime()
                return
            self.location = "collect"
            for _ in range(6):
                if is_stopped():
                    updateHourlyTime()
                    return
                self.keyboard.walk("d", 0.2)
                reached = self.isBesideE(["open"])
                if reached: break
            if reached: break
        else:
            self.logger.webhook("","Failed to reach Blender", "orange", "screen")
            updateHourlyTime()
            return
        
        x = self.robloxWindow.mx + self.robloxWindow.mw//2 - 280
        y = self.robloxWindow.my + self.robloxWindow.mh//2 - 240

        def clickOnBlenderElement(cx, cy):
            cx //= self.robloxWindow.multi
            cy //= self.robloxWindow.multi
            mouse.moveTo(cx+x, cy+y)
            time.sleep(0.1)
            mouse.click()
            mouse.moveBy(2,2)
            time.sleep(0.1)
            mouse.click()
            #close and reopen gui
            time.sleep(0.1)
            self.closeBlenderGUI()
            time.sleep(0.3)
            self.keyboard.press("e")

        if is_stopped():
            updateHourlyTime()
            return
        self.keyboard.press("e")
        time.sleep(1)
        # These three checks inspect the same dialog at the same moment, so they share one
        # screenshot. A click changes the GUI, and the check after it takes a fresh one.
        screen = captureRegionBGR(x, y, 560, 480)
        #check if blender is done and click on end crafting
        doneImg = self.adjustImage("images/menu", "blenderdone")
        res = locateImageInScreen(doneImg, screen, 0.75)
        collected = bool(res)
        if res:
            terminal.info("Blender: crafting is done")
            clickOnBlenderElement(*res[1])
            screen = captureRegionBGR(x, y, 560, 480)

        cancelImg = self.adjustImage("images/menu", "blendercancel")
        res = locateImageInScreen(cancelImg, screen, 0.75)
        if res:
            terminal.info("Blender: cancelling the current craft")
            clickOnBlenderElement(*res[1])
            screen = captureRegionBGR(x, y, 560, 480)

        #check if still crafting and get cd
        notDoneImg = self.adjustImage("images/menu", "blenderend")
        res = locateImageInScreen(notDoneImg, screen, 0.75)

        def cancelCraft():
            self.logger.webhook("", "Unable to detect remaining crafting time, ending craft", "orange", "screen")
            clickOnBlenderElement(*res[1])

        def readCraftTimer():
            cdImg = mssScreenshot(self.robloxWindow.mx+(self.robloxWindow.mw/2-130),self.robloxWindow.my+(math.floor(self.robloxWindow.mh*0.48)-70), 400, 65)
            cdRaw = ocr.ocrRead(cdImg)
            return ''.join([x[1][0] for x in cdRaw])

        if res:
            cd = self.cdTextToSecs(readCraftTimer(), False, 3600) #1 hour cd
            if cd:
                cooldownFormat = timedelta(seconds=cd)
                self.logger.webhook("", f"Blender is currently crafting an item ({cooldownFormat} remaining)", "dark brown", "screen")
                #set the target time and quit
                self.closeBlenderGUI()
                if is_stopped():
                    updateHourlyTime()
                    return
                blenderData["collectTime"] = time.time() + cd
                saveBlenderData()
                return
            else: #cant detect cd, just cancel craft
                cancelCraft()
        
        if questCraft and collected:
            # Read the quest log again before crafting more, so a batch it already counts is not crafted twice.
            self.closeBlenderGUI()
            blenderData["collectTime"] = time.time()
            saveBlenderData()
            return True
        if not questCraft and not itemNo: #if itemNo is 0, there are no items to craft. The macro has collected the last item to craft
            self.closeBlenderGUI()
            if is_stopped():
                updateHourlyTime()
                return
            blenderData["item"] = 0
            blenderData["collectTime"] = -1 #set collectTime to -1 (disable blender)
            saveBlenderData()
            return
        item = questCraft[0] if questCraft else self.setdat[f"blender_item_{itemNo}"]
        #click to the item
        itemDisplay = item.title()
        mouse.moveTo(self.robloxWindow.mx+(self.robloxWindow.mw/2+240), self.robloxWindow.my+(math.floor(self.robloxWindow.mh*0.48))+128)
        for _ in range(blenderItems.index(item)):
            if is_stopped():
                updateHourlyTime()
                return
            mouse.click()
            sleep(0.06)
        #check if the item can be crafted
        canMake = self.adjustImage("images/menu", "blendermake")
        if not locateImageOnScreen(canMake, x, y, 560, 480, 0.8):
            if questCraft:
                self.logger.webhook("", f"Unable to craft {itemDisplay} for a quest", "orange", "screen")
                self.closeBlenderGUI()
                updateHourlyTime()
                return False
            skipUnavailableCraft(f"Unable to craft {itemDisplay}")
            return
        #open the crafting menu
        if is_stopped():
            updateHourlyTime()
            return
        mouse.moveTo(self.robloxWindow.mx+(self.robloxWindow.mw/2), self.robloxWindow.my+(math.floor(self.robloxWindow.mh*0.48))+130)
        time.sleep(0.1)
        mouse.click()
        #set the quantity
        mouse.moveTo(self.robloxWindow.mx+(self.robloxWindow.mw/2-60), self.robloxWindow.my+(math.floor(self.robloxWindow.mh*0.48))+140)
        #check if max
        if not questCraft and self.setdat[f"blender_quantity_max_{itemNo}"]:
            def quantityScreenshot():
                return average_hash(mssScreenshot(self.robloxWindow.mx+(self.robloxWindow.mw/2-60-140), self.robloxWindow.my+(math.floor(self.robloxWindow.mh*0.48)+140-20), 110, 20*2))
            quantity1Img = quantityScreenshot()
            while True:
                if is_stopped():
                    updateHourlyTime()
                    return
                for _ in range(5): #add 5 quantity
                    if is_stopped():
                        updateHourlyTime()
                        return
                    mouse.click()
                    sleep(0.03)
                quantity2Img = quantityScreenshot()
                if quantity2Img == quantity1Img:
                    break
                quantity1Img = quantity2Img
            quantity = ''.join([x[1][0] for x in ocr.ocrRead(mssScreenshot(self.robloxWindow.mx+(self.robloxWindow.mw/2-60-140), self.robloxWindow.my+(math.floor(self.robloxWindow.mh*0.48)+140-20), 110, 23*2))])
            quantity = int(''.join([x for x in quantity if x.isdigit()]) or 0)
        else: 
            #normal quantity
            quantity = questCraft[1] if questCraft else self.setdat[f"blender_quantity_{itemNo}"]
            for _ in range(quantity-1): #-1 because the quantity starts from 1
                if is_stopped():
                    updateHourlyTime()
                    return
                mouse.click()
                sleep(0.03)
        #confirm
        if is_stopped():
            updateHourlyTime()
            return
        mouse.moveTo(self.robloxWindow.mx+(self.robloxWindow.mw/2 + 70), self.robloxWindow.my+(math.floor(self.robloxWindow.mh*0.48))+130)
        time.sleep(0.1)
        mouse.click()
        #go to next item
        #decrement the repeat count
        if not questCraft:
            if not self.setdat[f"blender_repeat_inf_{itemNo}"]:
                # only its own key, as the rest of setdat holds what this pass runs with
                repeat = f"blender_repeat_{itemNo}"
                self.setdat[repeat] = settingsManager.incrementProfileSetting(repeat, -1)[repeat]
                self.updateGUI.value = 1
            blenderData["item"] = getNextItem()
        craftTime = quantity*5*60 #5mins per item
        blenderData["collectTime"] = time.time() + craftTime
        time.sleep(1) #add a delay here before taking a screenshot, since bss displays the crafting screen with default values for a bit
        if is_stopped():
            updateHourlyTime()
            return
        if not quantity:
            # The number in the box couldn't be read, but the timer counts 5 minutes for every item
            timer = readCraftTimer()
            if is_stopped():
                updateHourlyTime()
                return
            if re.fullmatch(r"(\d+:[0-5]\d|[0-5]?\d):[0-5]\d", timer.strip()): # a lost colon or digit would give a wrong amount
                craftTime = self.cdTextToSecs(timer, False)
            quantity = math.ceil(craftTime/(5*60))
            blenderData["collectTime"] = time.time() + craftTime
        if quantity:
            crafted = f"Crafted: {itemDisplay} x{quantity}, Ready in: {timedelta(seconds=craftTime)}"
        else:
            crafted = f"Crafted: {itemDisplay}. Couldn't read how many, so the macro will get the crafting time on the next visit"
        self.logger.webhook("", crafted, "bright green", "screen", ping_category="ping_conversion_events")
        saveBlenderData()
        self.closeBlenderGUI()
        return True

    def stickerOnKeepList(self, isHiveSkin=False):
        """After a sticker is clicked, read its "Add X Sticker?" question once the dialog's No button shows.
        Returns the kept name it names, or "unreadable question" when the dialog or its text isn't read, so anything
        unclear is answered No. Empty means it may be stacked. An empty keep list skips the check."""
        kept = self.setdat.get("sticker_stack_keep") or []
        if isinstance(kept, str):
            kept = kept.split(",")
        keptLetters = {re.sub(r"[^a-z]", "", name.lower()) for name in kept} - {""}
        if not keptLetters:
            return ""
        w = self.robloxWindow
        text = ""
        for _ in range(3):
            time.sleep(0.5)
            if is_stopped():
                return ""
            if not self.stickerNoButton():
                continue
            screen = mssScreenshot(w.mx+w.mw//2-290, w.my+w.mh//2-180, 580, 360)
            text = re.sub(r"[^a-z]", "", ''.join([x[1][0] for x in ocr.ocrRead(screen)]).lower())
            if "sticker" in text or (isHiveSkin and "skin" in text):
                break
        else:
            return "unreadable question"
        return keptStickerIn(text, keptLetters)

    def stickerNoButton(self):
        """Window position of the sticker question's No button, or None when it isn't showing."""
        w = self.robloxWindow
        bx = int(w.mx+w.mw//2-300)
        by = int(w.my+w.mh*0.35)
        bh = max(1, int(w.mh*0.45))
        res = locateImageOnScreen(self.adjustImage("./images/menu", "no"), bx, by, 650, bh, 0.8)
        if not res:
            return None
        x, y = [j//w.multi for j in res[1]]
        return bx+x, by+y

    def claimStickerStack(self):
        time.sleep(1)
        if is_stopped():
            return False
        x = self.robloxWindow.mw//2-275
        y = 4*self.robloxWindow.mh//10

        #detect sticker stack boost time
        screen = mssScreenshot(self.robloxWindow.mx+(x+550/2),self.robloxWindow.my+y,550/2,40)
        ocrRes = ''.join([x[1][0] for x in ocr.ocrRead(screen)])
        ocrRes = re.findall(r"\(.*?\)", ocrRes) #get text between brackets
        finalTime = None
        def cantDetectTime():
            self.logger.webhook("", "Failed to detect sticker stack buff duration", "red", "screen", ping_category="ping_critical_errors")
        if ocrRes:
            times = []
            if "x" in ocrRes[0]: #number of stickers
                stickerDigits = ''.join([x for x in ocrRes[0] if x.isdigit()])
                if stickerDigits:
                    times.append(15*60 + 10*int(stickerDigits))
                ocrRes.pop(0)
            if ocrRes and ":" in ocrRes[0]: #direct
                shownTime = self.cdTextToSecs(ocrRes[0], True, 0)
                if shownTime: #0 means it could not be read
                    times.append(shownTime)
            if times:
                finalTime = max(times)
            else:
                cantDetectTime()
        else:
            cantDetectTime()
        stickerUsed = False
        if "sticker" in self.setdat["sticker_stack_item"]:
            regularSticker = self.adjustImage("images/sticker_stack", "regularsticker")
            batches = [(regularSticker, False)]
            keptNames = self.setdat.get("sticker_stack_keep") or []
            if isinstance(keptNames, str):
                keptNames = keptNames.split(",")
            keptNames = {name.strip().lower() for name in keptNames}
            #only look for hive skins when at least one of them may be stacked
            if any(name.lower() not in keptNames for name in stickerNames["Hive Skins"]):
                batches.append((self.adjustImage("images/sticker_stack", "hivesticker"), True))
            keptReason = ""
            tried = []
            truncated = False
            for template, isHiveSkin in batches:
                stickers = locateTransparentImagesOnScreen(template, self.robloxWindow.mx+(x), self.robloxWindow.my+(y), 550, 220, 0.7)
                if len(stickers) > 24:
                    truncated = True
                for _, stickerLoc in stickers[:24]: #best match first; a sticker on the keep list is answered No and the next one is tried
                    xr, yr = [j//self.robloxWindow.multi for j in stickerLoc]
                    if any(abs(xr - tx) < 15 and abs(yr - ty) < 15 for tx, ty in tried):
                        continue
                    tried.append((xr, yr))

                    if is_stopped():
                        return False
                    mouse.moveTo(self.robloxWindow.mx+(x+xr), self.robloxWindow.my+(y+yr))
                    time.sleep(0.1)
                    mouse.moveBy(3,-3)
                    time.sleep(0.2)
                    mouse.click()
                    kept = self.stickerOnKeepList(isHiveSkin=isHiveSkin)
                    if is_stopped():
                        return False
                    if not kept:
                        stickerUsed = True
                        break
                    answered = self.clickNo()
                    if is_stopped():
                        return False
                    if answered:
                        self.logger.webhook("", f"Sticker Stack: answered No ({kept})", "orange", "screen")
                    else:
                        self.logger.webhook("", f"Sticker Stack: could not click No ({kept})", "orange", "screen")
                    time.sleep(0.5)
                    if kept == "unreadable question" or not answered:
                        if is_stopped():
                            return False
                        #leave Sticker Stack on and try again in 15 minutes rather than guess which sticker this is
                        self.keyboard.press("e")
                        self.stickerStackRetryAt = time.time() + 15*60
                        return False
                    keptReason = kept
                if stickerUsed:
                    break
            if not stickerUsed and not "/" in self.setdat["sticker_stack_item"]:
                if is_stopped():
                    return False
                if truncated:
                    self.logger.webhook("", "Sticker Stack: too many kept stickers matched to find a stackable one, retrying in 15 minutes", "orange", "screen")
                    self.keyboard.press("e")
                    self.stickerStackRetryAt = time.time() + 15*60
                    return False
                self.logger.webhook("", "No Stickers left to stack" + (f" except the ones you keep ({keptReason})" if keptReason else "") + ", Sticker Stack has been disabled", "red", "screen", ping_category="ping_critical_errors")
                self.updateGUI.value = 1
                self.setdat["sticker_stack"] = False
                settingsManager.saveProfileSetting("sticker_stack", False)
                self.keyboard.press("e")
                return False
        if "ticket" in self.setdat["sticker_stack_item"] and not stickerUsed:
                mouse.moveTo(self.robloxWindow.mx+(self.robloxWindow.mw//2+105), self.robloxWindow.my+(4*self.robloxWindow.mh//10-78))
                time.sleep(0.1)
                mouse.click()
                time.sleep(0.1)
                mouse.moveBy(2,2)
                mouse.click()

        #click yes (regular stickers have 2 confirms; cub/hive skins can have 4)
        yesPopup = False
        for _ in range(4):
            if is_stopped():
                return False
            answered = self.clickYes(detect=True, clickOnce=True)
            if answered is None:
                if is_stopped():
                    return False
                if yesPopup and not self._noButton():
                    break  # the confirms are answered; this was only green scenery behind them
                self.clickNo()
                self.logger.webhook("", "Sticker Stack: couldn't confirm the question, answered No and left it on", "orange", "screen")
                self.keyboard.press("e")
                self.stickerStackRetryAt = time.time() + 15*60
                return False
            if not answered:
                break
            yesPopup = True
            # Second confirm can take a beat to replace the first; wait before re-scanning
            time.sleep(0.7)

        if "ticket" in self.setdat["sticker_stack_item"] and not stickerUsed and not yesPopup: #if no popup appears, ran out of tickets
            if is_stopped():
                return False
            self.logger.webhook("", "No Tickets left, Sticker Stack has been disabled", "red", "screen", ping_category="ping_critical_errors")
            self.setdat["sticker_stack"] = False
            settingsManager.saveProfileSetting("sticker_stack", False)
            self.updateGUI.value = 1
            self.keyboard.press("e")
            return False
        if finalTime is not None:
            if stickerUsed: finalTime += 10
            finalTime = min(finalTime, 60*60)
            self.logger.webhook("", f"Activated Sticker Stack, Buff Duration: {timedelta(seconds=finalTime)}", "bright green")
        else:
            with open(settingsManager.ensureUserFile("sticker_stack.txt"), "r") as f: #get the cooldown from the prev detection
                stickerStackCD = int(f.read())
            if stickerStackCD > 15*60: #make sure the time is valid
                finalTime = min(stickerStackCD + 10, 60*60)
            else:
                finalTime = 60*60 #default to 1hr
            self.logger.webhook("", f"Activated Sticker Stack, Buff Duration: {timedelta(seconds=finalTime)} (Defaulted to 1hr)", "bright green")
        if is_stopped():
            return False
        self.keyboard.press("e")
        self.stickerStackRetryAt = 0
        settingsManager.saveUserText("sticker_stack.txt", str(finalTime))
        return True

    def feedBee(self, item, quantity):
        res = self.findItemInInventory(item)
        if not res: 
            # Every caller runs feedBee with resetAfter=False, so close the inventory before returning.
            if not is_stopped():
                self.toggleInventory("close")
            return
        
        x, y = res
        #re-adjust camera
        for _ in range(10):
            self.keyboard.press("pageup")
        for _ in range(4):
            self.keyboard.press("pagedown")

        for _ in range(2):
            # start slightly lower to avoid being barely too high
            mouse.moveTo(self.robloxWindow.mx+(x), self.robloxWindow.my+(y+25))
            time.sleep(0.3)
            mouse.dragTo(self.robloxWindow.mx + self.robloxWindow.mw//2, self.robloxWindow.my + self.robloxWindow.mh//2-80, 0.6, button='left')

        #interact with feed menu
        time.sleep(1)
        feedButtonImg = self.adjustImage("./images/menu", "feed")
        fx = self.robloxWindow.mx + (54*self.robloxWindow.mw)//100-300
        fy = self.robloxWindow.my + self.robloxWindow.yOffset + (46*self.robloxWindow.mh)//100-59
        fres = locateImageOnScreen(feedButtonImg, fx, fy, 300, 120, 0.75)
        if not fres:
            if not is_stopped():
                self.toggleInventory("close")
            return

        frx, fry = [x//self.robloxWindow.multi for x in fres[1]]

        mouse.moveTo(fx+frx+150, fy+fry+8)
        time.sleep(0.1)
        for _ in range(2):
            mouse.click()
            time.sleep(0.02)
        self.keyboard.write(str(quantity))

        mouse.moveTo(fx+frx, fy+fry)
        time.sleep(0.1)
        for _ in range(2):
            mouse.click()
            time.sleep(0.02)
        
        self.logger.webhook("",f"Fed {quantity} {item}", "bright green")

        if not is_stopped():
            self.toggleInventory("close")
