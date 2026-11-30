import re
import threading
import modules.misc.settingsManager as settingsManager
import modules.screen.ocr as ocr
from modules.controls.sleep import InterruptRequested, is_stopped, pause_aware_time as time
from modules.macro.game_data import startLocationDimensions


class AFBMixin:
    def saveAFB(self, name):
        return settingsManager.saveSettingFile(name, time.time(), settingsManager.getUserDataPath("AFB.txt"))

    def resetAFBSessionTimings(self):
        try:
            data = settingsManager.readSettingsFile(settingsManager.getUserDataPath("AFB.txt"))
        except Exception:
            data = {}

        now = time.time()
        rebuffCooldown = max(0, float(self.setdat.get("AFB_rebuff", 0) or 0) * 60)

        # Start the AFB time-limit window fresh on each macro run.
        data["AFB_limit"] = now
        # Make startup behave as "ready after the configured rebuff interval"
        # instead of "just used right now", which can skew the dice/glitter order.
        data["AFB_dice_cd"] = now - rebuffCooldown
        data["AFB_glitter_cd"] = now - rebuffCooldown

        settingsManager.saveDict(settingsManager.getUserDataPath("AFB.txt"), data)

    def getAFBtiming(self,name = None):
        for _ in range(3):
            data = settingsManager.readSettingsFile(settingsManager.getUserDataPath("AFB.txt"))
            if data: break #most likely another process is writing to the file
            time.sleep(0.1)
        data = data or {}
        if name is not None:
            if not name in data:
                print(f"could not find timing for {name}, setting a new one")
                self.saveAFB(name)
                return time.time()
            return data[name]
        return data

    def hasAFBRespawned(self, name, cooldown, applyMobRespawnBonus = False, timing = None):
        if timing is None: timing = self.getAFBtiming(name)
        if not isinstance(timing, float) and not isinstance(timing, int):
            print(f"Timing is not a valid number? {timing}")
            timing = 0 #treat a corrupted entry as never done
        mobRespawnBonus = 1
        if applyMobRespawnBonus:
            mobRespawnBonus -= 0.15 if self.setdat["gifted_vicious"] else 0
            mobRespawnBonus -= self.setdat["stick_bug_amulet"]/100 
            mobRespawnBonus -= self.setdat["icicles_beequip"]/100 

        return time.time() - timing >= cooldown*mobRespawnBonus

    def _AFBApplyGlitter(self, targetField, glitterslot):
        self.logger.webhook("", "Rebuffing: Glitter", "pink")

        # slot 0 finds Glitter in the inventory. AFB always ends the gather before this, so it
        # never opens the inventory mid-pattern.
        glitterCoords = None
        if glitterslot == 0:
            try:
                glitterCoords = self.findItemInInventory("glitter")
            except InterruptRequested:
                raise
            except Exception:
                glitterCoords = None
            if is_stopped():
                return False

        if not self.travelViaCannon("Auto Field Boost"):
            if glitterslot == 0 and not is_stopped():
                self.toggleInventory("close")
            return False

        if glitterslot == 0 and glitterCoords:
            if is_stopped():
                return False
            self.useItemInInventory(x=glitterCoords[0], y=glitterCoords[1], closeInventoryAfter=False)
            if is_stopped():
                return False
            if self.goToField(targetField) is False:
                if not is_stopped():
                    self.toggleInventory("close")
                return False
            if is_stopped():
                return False
            self.clickYes()
            if is_stopped():
                return False
            self.toggleInventory("close")
        elif glitterslot == 0:
            results = {}
            def runInThread(name, func, *args):
                try:
                    results[name] = func(*args)
                except BaseException as e:
                    results[name] = e
            glitterThread = threading.Thread(target=runInThread, args=("glitter", self.useItemInInventory, "glitter"))
            fieldThread = threading.Thread(target=runInThread, args=("field", self.goToField, targetField))
            glitterThread.start()
            fieldThread.start()
            # Plain joins: goToField and useItemInInventory take longer than a timeout and
            # handle stop internally, so a short timeout would cut a normal run short.
            fieldThread.join()
            glitterThread.join()
            for result in results.values():
                if isinstance(result, InterruptRequested):
                    raise result
            if any(isinstance(result, BaseException) for result in results.values()) or results.get("field") is False:
                if not is_stopped():
                    self.toggleInventory("close")
                return False
            if is_stopped():
                return False
            self.clickYes()
            if is_stopped():
                return False
        else:
            if is_stopped():
                return False
            if self.goToField(targetField) is False:
                return False
            if is_stopped():
                return False
            time.sleep(0.5)
            if is_stopped():
                return False
            self.keyboard.press(str(glitterslot))
            if is_stopped():
                return False

        if is_stopped():
            return False
        self.logger.webhook("", "Rebuffed: Glitter", "pink")
        self.saveAFB("AFB_dice_cd")
        self.saveAFB("AFB_glitter_cd")
        self.AFBglitter = False
        self.cAFBglitter = False
        # Keep self.afb held across reset(): the convert() it starts must not trigger AFB again.
        if is_stopped():
            return False
        self.reset()

    def _normalizeAFBText(self, text):
        text = text.lower()
        text = re.sub(r"[^a-z\s]", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def _removeAFBNonBoostText(self, text):
        # Coconut Belt kick messages share the blue-text feed with boost messages
        # and can otherwise be mistaken for a field dice result.
        text = re.sub(
            r"\bkicked\b.*?\bto\b.*?\b(?:forest|field)\b",
            " ",
            text,
            flags=re.IGNORECASE,
        )
        return text

    def _getAFBTargetFields(self):
        raw = str(self.setdat.get("AFB_field", "sunflower")).lower().replace("_", " ")
        chunks = [x.strip() for x in re.split(r"[,/|]", raw) if x.strip()]
        if not chunks:
            chunks = [raw.strip()] if raw.strip() else []
        if not chunks:
            chunks = ["sunflower"]
        return chunks

    def _extractAFBBoostedFields(self, rawBlueTexts, candidateFields):
        fields = {
            "rose": [["rose"]],
            "strawberry": [["strawberry"]],
            "mushroom": [["mushroom"]],
            "pepper": [["pepper"]],
            "sunflower": [["sunflower"]],
            "dandelion": [["dandelion"]],
            "spider": [["spider"]],
            "coconut": [["coconut"]],
            "pine tree": [["pine", "tree"]],
            "blue flower": [["blue", "flower"]],
            "bamboo": [["bamboo"]],
            "stump": [["stump"]],
            "clover": [["clover"]],
            "pineapple": [["pineapple"]],
            "pumpkin": [["pumpkin"]],
            "cactus": [["cactus"]],
            "mountain top": [["mountain", "top"]],
        }
        ignore = {
            "strawberry",
            "strawberries",
            "blueberry",
            "blueberries",
            "seed",
            "seeds",
            "pineapple",
            "pineapples",
            "honey",
            "from",
        }
        # "hive hub" is a travel point, never a boosted gathering field, so only
        # candidates with an explicit field pattern are considered below.
        # readBlueText() joins OCR boxes with '', so names can be glued to the next
        # word ("TheBambooFieldisnowboosted"). Accept a boundary or the words that can
        # follow a field name in a boost/guiding-star message.
        prefix = r"(?:^|(?<=the)|(?<=in)|(?<=at)|(?<![a-z]))"
        tail = r"(?=\b|is|was|has|are|by|boost|guiding|falling)"

        def findFieldPosition(line, pattern, requireSuffix=False):
            words = r"\s*".join(re.escape(word) for word in pattern)
            if requireSuffix:
                suffix = r"\s*(?:field|forest)s?"
            else:
                suffix = r"(?:\s*(?:field|forest)s?)?"
            match = re.search(prefix + words + suffix + tail, line)
            return match.start() if match else None

        knownCandidates = [candidate for candidate in candidateFields if candidate in fields]

        def findFields(line, candidates, requireSuffixForSingleWord=False):
            matches = []
            for candidate in candidates:
                for pattern in fields[candidate]:
                    requireSuffix = requireSuffixForSingleWord and len(pattern) == 1
                    position = findFieldPosition(line, pattern, requireSuffix)
                    if position is not None:
                        matches.append((position, candidate))
                        break
            matches.sort()
            return [candidate for _, candidate in matches]

        boostCandidateText = self._removeAFBNonBoostText(rawBlueTexts)
        boostedLines = []
        for line in boostCandidateText.split("\n"):
            line = self._normalizeAFBText(line)
            if "boost" in line or "guiding" in line or "falling" in line:
                boostedLines.append(line)

        if boostedLines:
            # A later read can be a truncated "...is now boosted", so try the newest
            # line first and use the first one that names a field. If every boost
            # line is fieldless, do not fall through to item/quest text.
            for line in reversed(boostedLines):
                found = findFields(line, knownCandidates)
                if found:
                    return found
            return []

        # A cut-off or misread "boosted" leaves no boost line. Keep the origin/main
        # fallback, but only on lines that are not quests or loot pickups, and require
        # "Field"/"Forest" for single-word names so "+1 Cactus" cannot match.
        fallbackLines = []
        for line in boostCandidateText.split("\n"):
            lowerLine = line.lower()
            if "quest" in lowerLine or "+" in line or "harvest" in lowerLine:
                continue
            fallbackLines.append(line)
        fallbackText = self._normalizeAFBText("\n".join(fallbackLines))
        tokens = set(fallbackText.split())
        allowedCandidates = [
            candidate for candidate in knownCandidates
            if not any((word in tokens and word not in candidate.replace(" ", "")) for word in ignore)
        ]
        return findFields(fallbackText, allowedCandidates, requireSuffixForSingleWord=True)

    def _AFBTimeLimitReached(self):
        if self.AFBLIMIT:
            return True
        limitHours = float(self.setdat.get("AFB_limit", 0) or 0)
        if self.setdat["AFB_limit_on"] and limitHours > 0:
            limitTiming = self.getAFBtiming("AFB_limit")
            # A timing entry written as text (partial write, manual edit) must be
            # treated as never done, the same guard hasAFBRespawned() applies.
            if not isinstance(limitTiming, (int, float)) or limitTiming <= 0:
                self.saveAFB("AFB_limit")
            elif self.hasAFBRespawned("AFB_limit", limitHours * 60 * 60, timing=limitTiming):
                self.logger.webhook("AFB", "Time limit reached: Skipping", "red")
                self.AFBLIMIT = True
                return True
        return False

    def canAFBInterruptGather(self):
        """True if AFB(gatherInterrupt=True) would leave the field to boost. Does not start the boost."""
        if self._AFBTimeLimitReached():
            return False
        rebuff = self.setdat["AFB_rebuff"]
        glitter = self.setdat["AFB_glitter"]
        afbGlitter = glitter and self.AFBglitter
        diceReady = self.hasAFBRespawned("AFB_dice_cd", rebuff * 60)
        glitterReady = glitter and self.hasAFBRespawned("AFB_glitter_cd", rebuff * 60)
        canUseGlitter = glitterReady and afbGlitter
        canUseDice = diceReady and not afbGlitter
        # The dice/glitter cooldowns already suppress a retry after a failed
        # roll; _AFBRun clears the latch when the next boost is actually due.
        return bool(canUseGlitter or canUseDice)

    def AFB(self, gatherInterrupt = False, turnOffShiftLock = False):  # Auto Field Boost - WOOHOO
        """Returns the target fields on a boost. On a gather interrupt, other exits return whether
        the player was reset out of the field; the time limit always returns False."""

        # AFB owns the latch: it guards the reset() -> convert() calls below from re-entering
        # AFB and is released on every exit, including failures, stops and interrupts.
        self.afb = True
        try:
            return self._AFBRun(gatherInterrupt, turnOffShiftLock)
        finally:
            self.afb = False

    def _AFBRun(self, gatherInterrupt, turnOffShiftLock):
        returnVal = None
        # Only true when the inventory dice search ran and left the inventory open.
        # Initialized here because the cleanup below runs even when the dice branch is skipped.
        closeInventoryAfterDice = False
        leftField = False
        def failedExit():
            return leftField if gatherInterrupt else None

        if self._AFBTimeLimitReached():
            return False
        if is_stopped():
            return failedExit()

        attempts = max(1, int(self.setdat.get("AFB_attempts", 10) or self.setdat.get("attempts", 10) or 10))
        targetFields = self._getAFBTargetFields()
        rebuff = self.setdat["AFB_rebuff"]
        dice = self.setdat["AFB_dice"]
        glitter = self.setdat["AFB_glitter"]
        diceslot = self.setdat["AFB_slotD"]
        glitterslot = self.setdat["AFB_slotG"]
        if not glitter:
            self.AFBglitter = False
            self.cAFBglitter = False
        diceReady = self.hasAFBRespawned("AFB_dice_cd", rebuff * 60)
        glitterReady = glitter and self.hasAFBRespawned("AFB_glitter_cd", rebuff * 60)

        # A failed roll armed the cooldowns above; clear the latch once a boost is
        # due again so the interrupt below can take AFB back to the hive.
        if diceReady or (glitterReady and self.AFBglitter):
            self.failed = False

        if gatherInterrupt:
            canUseGlitter = glitterReady and self.AFBglitter
            canUseDice = diceReady and not self.AFBglitter
            if (canUseGlitter or canUseDice) and not self.failed:
                self.clear_task_status()
                if turnOffShiftLock:
                    self.disableShiftLock()
                self.logger.webhook("Gathering: interrupted", "Automatic Field Boost", "orange")
                if self.AFBglitter:
                    self.reset(convert=False)
                else:
                    self.reset(AFB=True)
                leftField = True

        if diceReady or (glitterReady and self.AFBglitter):
            if self.setdat["Auto_Field_Boost"]:
                if self.AFBglitter and glitterReady:
                    if is_stopped():
                        return failedExit()
                    if self._AFBApplyGlitter(targetFields[0], glitterslot) is False:
                        return failedExit()
                    return targetFields

                if self.cAFBDice or (diceReady and not self.AFBglitter):
                    self.cAFBDice = False
                    self.logger.webhook("", "Auto Field Boost", "pink")
                    for _ in range(2):
                        self.keyboard.press("i")
                    self.keyboard.press("pageup")
                    if is_stopped():
                        return failedExit()

                    if "loaded" in dice:
                        if not self.travelViaCannon("Auto Field Boost"):
                            if not is_stopped():
                                self.keyboard.press("pagedown")
                                for _ in range(3):
                                    self.keyboard.press("o")
                            return failedExit()
                        if is_stopped():
                            return failedExit()
                        if self.goToField(targetFields[0]) is False:
                            if not is_stopped():
                                self.keyboard.press("pagedown")
                                for _ in range(3):
                                    self.keyboard.press("o")
                            return failedExit()

                    diceCoords = None
                    if diceslot == 0:
                        try:
                            diceCoords = self.findItemInInventory(self.setdat['AFB_dice'])
                        except FileNotFoundError:
                            # A dice with no image in images/inventory (Smooth Dice has none) can never
                            # be found by image search. Skip the dice loop instead of raising, which
                            # would take the macro down mid-gather.
                            self.logger.webhook("", f"{str(dice).title()}: No inventory image, use a hotbar slot", "red")
                            attempts = 0
                        else:
                            # the search leaves the inventory open, so the failure path below closes it
                            closeInventoryAfterDice = True
                            if is_stopped():
                                return failedExit()
                            if diceCoords is None:
                                self.logger.webhook("", f"{str(dice).title()}: Not found in inventory", "red")
                                attempts = 0 # skip the attempts, the failure path below puts the camera back and starts the cooldown

                    for attempt in range(attempts):
                        bluetexts = ""
                        self.logger.webhook("", f"{str(dice).title()}, Attempt: {attempt+1}/{attempts}", "pink")

                        if diceslot == 0:
                            if diceCoords:
                                self.useItemInInventory(x=diceCoords[0], y=diceCoords[1], closeInventoryAfter=False)
                                if is_stopped():
                                    return failedExit()
                        else:
                            self.keyboard.press(str(diceslot))

                        deadline = time.monotonic() + 15
                        while True:
                            if is_stopped():
                                return failedExit()
                            if self.blueTextImageSearch("boosted"):
                                time.sleep(2)
                                break
                            if time.monotonic() >= deadline:
                                self.logger.webhook("", "Auto Field Boost: Timeout", "pink")
                                self.keyboard.press("pagedown")
                                for _ in range(3):
                                    self.keyboard.press("o")
                                if diceslot == 0:
                                    self.toggleInventory("close")
                                self.saveAFB("AFB_dice_cd")
                                self.AFBglitter = False
                                return failedExit()
                            time.sleep(0.05)

                        for _ in range(8):
                            bluetexts += ocr.readBlueText() + "\n"

                        if is_stopped():
                            return failedExit()

                        allCandidateFields = list(startLocationDimensions.keys())
                        detectedBoostedFields = self._extractAFBBoostedFields(bluetexts, allCandidateFields)
                        latestDetectedBoost = detectedBoostedFields[-1] if detectedBoostedFields else None
                        detectedBoostText = latestDetectedBoost if latestDetectedBoost else "None"
                        self.logger.webhook(
                            "",
                            f"{str(dice).title()}, Attempt: {attempt+1}/{attempts} - Detected: {detectedBoostText}",
                            "pink"
                        )

                        if "field" in dice:
                            boostedField = latestDetectedBoost if latestDetectedBoost in targetFields else None

                            if boostedField is not None:
                                self.logger.webhook("", f"Boosted Field: {boostedField}", "bright green", "blue")
                                returnVal = targetFields
                                self.keyboard.press("pagedown")
                                for _ in range(3):
                                    self.keyboard.press("o")
                                if diceslot == 0:
                                    self.toggleInventory("close")
                                self.saveAFB("AFB_dice_cd")
                                if glitter:
                                    self.AFBglitter = True
                                    self.saveAFB("AFB_glitter_cd")
                                return returnVal
                            continue

                        boostedFields = detectedBoostedFields
                        targetBoostedFields = [field for field in boostedFields if field in targetFields]

                        if targetBoostedFields:
                            self.logger.webhook("", f"Boosted Fields: {', '.join(targetBoostedFields)}", "blue")
                            returnVal = targetFields
                            self.keyboard.press("pagedown")
                            for _ in range(3):
                                self.keyboard.press("o")
                            if diceslot == 0:
                                self.toggleInventory("close")
                            self.saveAFB("AFB_dice_cd")
                            if glitter:
                                self.AFBglitter = True
                                self.saveAFB("AFB_glitter_cd")
                            return returnVal

                        if boostedFields:
                            self.logger.webhook("", f"Boosted Fields: {', '.join(boostedFields)}", "red")
                        else:
                            self.logger.webhook("", "Boosted Fields: None", "red")

                            if glitter and not self.failed and self.hasAFBRespawned("AFB_glitter_cd", rebuff*60):
                                if self.AFBglitter:
                                    if self._AFBApplyGlitter(targetFields[0], glitterslot) is False:
                                        return failedExit()
                                    return targetFields

            if returnVal is None:
                if is_stopped():
                    return failedExit()
                self.failed = True
                self.keyboard.press("pagedown")
                for _ in range(3):
                    self.keyboard.press("o")
                self.logger.webhook("", f"Failed to boost {', '.join(targetFields)}", "red")
                self.saveAFB("AFB_dice_cd")
                if glitter:
                    self.saveAFB("AFB_glitter_cd")
                    self.AFBglitter = False
                if closeInventoryAfterDice:
                    self.toggleInventory("close")
                return failedExit()
        return failedExit()
