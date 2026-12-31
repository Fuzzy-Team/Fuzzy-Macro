import re
import threading
import modules.misc.settingsManager as settingsManager
import modules.screen.ocr as ocr
from modules.controls.keyboard import HotbarDispatch
from modules.controls.sleep import (InterruptRequested, interrupt_cleanup, interrupt_reset_owner, is_paused, is_stopped,
                                    paused_seconds, pause_aware_time as time, raise_if_interrupted,
                                    wait_while_paused)
from modules.logging import terminal
from modules.screen.imageSearch import require_match_score
from modules.macro.game_data import startLocationDimensions
from modules.misc import hotbar_limit
from modules.misc.settings_defaults import hotbar_slot_for


# The "(from <field>)" note on a loot line names where the item came from, never a
# boosted field. It is only a loot source when a ")" closes it, and the source text
# may not contain a boost, guiding or falling word, so a ")" that OCR dropped cannot
# make the match run on into the next boost message and take its real field with
# it. Parentheses and newlines are excluded so the match cannot jump into an
# unrelated "(...)" or into another feed line.
AFB_LOOT_SOURCE = re.compile(
    r"\(\s*from\b(?:(?!boost|guiding|falling)[^()\n]){0,40}\)",
    re.IGNORECASE,
)

# A loot line starts with its amount ("+1", "+1,250") and only ends with the
# source. Dropping just the source leaves the item name in the line, so an item
# that is also a field name ("+1 Pineapple (from Pineapple Patch)") is read as a
# boosted field. Drop the whole line instead: from the amount through the closing
# ")". The amount only starts at the first character of a digit run, so the match
# is linear: without that anchor every digit in a long OCR run starts its own
# attempt, and a 20000-digit line takes tens of seconds. The gap is bounded, may
# not hold a boost, guiding or falling word (nor "Field"/"Forest": a boost message
# names its field with that suffix, so a digit OCR put inside one, "boosted 5
# Mushroom Field", cannot start the match and swallow the field name), and may not
# hold a digit or a comma, so it cannot walk back through the amount's own
# characters. Neither the gap nor the source may hold a boost, guiding or falling
# word, so a dropped ")" followed by a later one cannot make the match run on into
# the next boost message and take its real field with it.
AFB_LOOT_LINE = re.compile(
    r"(?<![\d,])"
    r"[+]?\d[\d,]*"
    r"(?:(?!boost|guiding|falling|field|forest)[^()\n\d,]){0,60}"
    r"\(\s*from\b(?:(?!boost|guiding|falling)[^()\n]){0,40}\)",
    re.IGNORECASE,
)


# A field boost lasts 15 minutes. The last 2 are for resetting and getting back to the field with Glitter.
AFB_GLITTER_LATEST = 13 * 60


class AFBMixin:
    def saveAFB(self, name, when=None):
        return settingsManager.saveSettingFile(name, time.time() if when is None else when, settingsManager.getUserDataPath("AFB.txt"))

    def AFBRebuffSeconds(self):
        """Time between boosts. A Re-Buff Every of 0 would roll again straight after every boost, so
        0 or an empty box counts as 15 minutes, how long a field boost lasts."""
        try:
            minutes = float(self.setdat.get("AFB_rebuff") or 0)
        except (TypeError, ValueError):
            minutes = 0
        return (minutes if minutes > 0 else 15) * 60

    def resetAFBSessionTimings(self):
        try:
            data = settingsManager.readSettingsFile(settingsManager.getUserDataPath("AFB.txt"))
        except Exception:
            data = {}

        now = time.time()
        rebuffCooldown = self.AFBRebuffSeconds()

        # Start the AFB time-limit window fresh on each macro run.
        data["AFB_limit"] = now
        # Make startup behave as "ready after the configured rebuff interval"
        # instead of "just used right now", which can skew the dice/glitter order.
        data["AFB_dice_cd"] = now - rebuffCooldown
        data["AFB_glitter_cd"] = now - rebuffCooldown

        settingsManager.saveDict(settingsManager.getUserDataPath("AFB.txt"), data)

    def getAFBtiming(self,name):
        for _ in range(3):
            data = settingsManager.readSettingsFile(settingsManager.getUserDataPath("AFB.txt"))
            if data: break #most likely another process is writing to the file
            time.sleep(0.1)
        data = data or {}
        if not name in data:
            terminal.debug(f"No saved time for {name} yet, starting a new one")
            self.saveAFB(name)
            return time.time()
        return data[name]

    def hasAFBRespawned(self, name, cooldown, applyMobRespawnBonus = False, timing = None):
        if timing is None: timing = self.getAFBtiming(name)
        if not isinstance(timing, float) and not isinstance(timing, int):
            terminal.warn(f"The saved time for {name} is not a number: {timing}")
            timing = 0 #treat a corrupted entry as never done
        return self.hasRespawned(name, cooldown, applyMobRespawnBonus, timing)

    def _AFBSaveCooldown(self, name, pressTime):
        """Write a cooldown. The hotbar path passes the moment the slot was pressed; every other
        path has no such moment and keeps the one-argument call that all its callers and test
        doubles expect."""
        if pressTime is None:
            return self.saveAFB(name)
        return self.saveAFB(name, pressTime)

    def _AFBGlitterRefusalUp(self):
        """True or False when the feed was read, None when the read itself failed.

        A read that fails says nothing about the feed: a refusal that was up before the press may
        still be there, so an unknown can neither refuse the press nor clear that guard.
        """
        previous = require_match_score.get()
        require_match_score.set(True)
        try:
            return bool(self.blueTextImageSearch("notinfield"))
        except Exception:
            return None
        finally:
            require_match_score.set(previous)

    def _AFBMayAct(self, pressTime=None):
        # Once the slot went down, a pause must not redeliver a pending request before
        # the outcome is recorded. wait_while_paused still honors Stop.
        if pressTime is not None:
            return not wait_while_paused()
        while is_paused():
            if is_stopped():
                return False
            time.sleep(0.05)
        return not is_stopped()

    def _AFBGlitterRefused(self, refusalAlreadyUp, pressedAt):
        """True when the game answered this hotbar press with its "you must be in a field" refusal.

        The game prints nothing for a Glitter that works, so the press boosted the field unless it
        refused, and only a refusal this press provoked means the Glitter did nothing. A refusal
        that was already up before the press has to clear first, so a stale one is not blamed on
        the press, and only a successful read of an empty feed clears it. Only time the macro was
        running counts against the wait, so a pause cannot spend it, and a sample that only comes
        back once the wait is over is not taken as the answer. A read that fails is neither a
        refusal nor a clear, so the wait looks again.

        An error that ends the wait out of the sleep between polls is raised on after one last
        look has been recorded in self._afbGlitterRefusalSeen, so the caller can still record a
        refusal that already happened. An error out of the stop and pause waits above skips that
        look: the caller then reads the False set right after the press and records no refusal.
        """
        # None means the read before the press failed, so a refusal may already be up.
        waitingForClear = refusalAlreadyUp is not False
        deadline = pressedAt + 15

        def inWindow():
            return not wait_while_paused() and time.monotonic() - paused_seconds() < deadline

        while inWindow():
            refusalUp = self._AFBGlitterRefusalUp()
            if not inWindow():
                return False
            if waitingForClear:
                if refusalUp is False:
                    waitingForClear = False
            elif refusalUp is True:
                return True
            try:
                time.sleep(0.05)
            except Exception:
                # A refusal may have come up while the macro slept, and the Glitter is already
                # spent, so look once more before letting the error out.
                if not waitingForClear and inWindow():
                    self._afbGlitterRefusalSeen = self._AFBGlitterRefusalUp() is True and inWindow()
                raise
        return False

    def _answerGlitterBox(self):
        """Yes to a box still open after the walk, but only when it asks for Glitter."""
        if not self.clickYes(detectOnly=True):
            return
        other = self._otherItemInBox("glitter", mustName=True)
        if is_stopped():
            return
        if other is None:
            self.clickYes()
        else:
            self.clickNo()

    def _AFBApplyGlitter(self, targetField, glitterslot):
        self.logger.webhook("", "Rebuffing: Glitter", "pink")

        # slot 0 finds Glitter in the inventory. AFB always ends the gather before this, so it
        # never opens the inventory mid-pattern.
        glitterCoords = None
        refused = False
        waitError = None
        pressTime = None
        if glitterslot == 0:
            try:
                glitterCoords = self.findItemInInventory("glitter")
            except InterruptRequested:
                raise
            except Exception:
                glitterCoords = None
            if is_stopped():
                return False

        if not self.travelToField(targetField, "Auto Field Boost"):
            if glitterslot == 0 and not is_stopped():
                self.toggleInventory("close")
            return False

        if glitterslot == 0 and glitterCoords:
            if is_stopped():
                return False
            used = self.useItemInInventory("glitter", *glitterCoords, closeInventoryAfter=False)
            if is_stopped():
                return False
            if not used:
                self.toggleInventory("close")
                # the box couldn't be confirmed or closed: go back to dice, or every gather would be interrupted to try again
                self.AFBglitter = self.cAFBglitter = False
                return False
            if self.goToField(targetField) is False:
                if not is_stopped():
                    self.toggleInventory("close")
                return False
            if is_stopped():
                return False
            self._answerGlitterBox()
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
            if results.get("glitter") is None:
                self.AFBglitter = self.cAFBglitter = False  # not confirmed: back to dice, as above
                return False
            if not results.get("glitter"):
                if not self.inventorySearchCancelled:
                    self.logger.webhook("", "Glitter: Not found in inventory", "red")
                    # go back to dice, or every gather would be interrupted to look for Glitter again
                    self.AFBglitter = False
                    self.cAFBglitter = False
                # Return to the hive; only convert when not already inside convert().
                if not is_stopped():
                    self.reset(convert=not getattr(self, "converting", False))
                return False
            self._answerGlitterBox()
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
            refusalAlreadyUp = self._AFBGlitterRefusalUp()
            if not self._AFBMayAct():
                return False
            # A normal return can also mean the display held the key back. Start both clocks
            # at dispatch, after any contention and before the key hold and slot bookkeeping.
            with HotbarDispatch(str(glitterslot)) as dispatch:
                # A key that was not sent leaves dispatch.wallTime unset, which is handled below
                if not self.pressHotbarSlot(glitterslot) and not hotbar_limit.available(self.setdat, glitterslot):
                    self.AFBglitter = self.cAFBglitter = False
                    return False
            if dispatch.wallTime is None:
                # The player is still standing in the field, and an interrupted conversion has to go on at the hive.
                if not is_stopped():
                    self.reset(convert=not getattr(self, "converting", False))
                return False
            pressTime = dispatch.wallTime
            pressedAt = dispatch.activeTime
            self._afbGlitterRefusalSeen = False
            try:
                refused = self._AFBGlitterRefused(refusalAlreadyUp, pressedAt)
            except Exception as error:
                # Whatever ended the wait early (an interrupt request, a blocked walk) must not
                # lose a refusal the game already gave: record what the last look saw, then
                # let the error out once the outcome is on record.
                refused = self._afbGlitterRefusalSeen
                waitError = error

        # A wait cut short by Stop also returns with no refusal, so check before reading it as a boost.
        if not self._AFBMayAct(pressTime):
            return False
        if not refused:
            self.logger.webhook("", "Rebuffed: Glitter", "pink")
            # The webhook can take a moment, so a pause that starts inside it is waited out here.
            if not self._AFBMayAct(pressTime):
                return False
            self._AFBSaveCooldown("AFB_dice_cd", pressTime)
        else:
            # The game refused the press, so this Glitter boosted nothing and must not delay the
            # next roll. The Glitter cooldown still starts: the item was spent on the attempt.
            self.logger.webhook(
                "",
                f"Glitter: Pressed hotbar slot {glitterslot}, the game refused it (you must be in a field), dice not held back",
                "red",
            )
        if not self._AFBMayAct(pressTime):
            return False
        self._AFBSaveCooldown("AFB_glitter_cd", pressTime)
        self.AFBglitter = False
        self.cAFBglitter = False
        # Keep self.afb held across reset(): the convert() it starts must not trigger AFB again.
        if is_stopped() or (pressTime is not None and wait_while_paused()):
            return False
        # A refusal or timeout can end polling without another interruptible sleep. Take an
        # armed request before reset's first sleep, but leave a second one for the runner.
        if waitError is not None and not isinstance(waitError, InterruptRequested):
            self.reset()
            raise waitError
        resetting = False
        try:
            if waitError is not None:
                raise waitError
            if pressTime is not None:
                raise_if_interrupted()
            resetting = True
            self.reset()
        except InterruptRequested as error:
            # The task runner resets even if a first attempt here was interrupted. Outside
            # its stack we still owe the return when a request cut the wait short.
            if pressTime is not None and interrupt_reset_owner.get() is self:
                error.returningFromGlitter = True
                error.consume(self.skipTask)
            elif not resetting:
                with interrupt_cleanup(error, getattr(self, "skipTask", None)):
                    self.reset()
            raise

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
        return chunks or [raw.strip() or "sunflower"]

    def _extractAFBBoostedFields(self, rawBlueTexts, candidateFields, allowFallback=True):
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

        def findFieldPosition(line, name, requireSuffix=False):
            words = r"\s*".join(re.escape(word) for word in name.split())
            if requireSuffix:
                suffix = r"\s*(?:field|forest)s?"
            else:
                suffix = r"(?:\s*(?:field|forest)s?)?"
            match = re.search(prefix + words + suffix + tail, line)
            return match.start() if match else None

        knownCandidates = [c for c in candidateFields if c in startLocationDimensions and c != "hive hub"]

        def findFields(line, candidates, requireSuffixForSingleWord=False):
            matches = []
            for candidate in candidates:
                requireSuffix = requireSuffixForSingleWord and len(candidate.split()) == 1
                position = findFieldPosition(line, candidate, requireSuffix)
                if position is not None:
                    matches.append((position, candidate))
            matches.sort()
            return [candidate for _, candidate in matches]

        boostCandidateText = self._removeAFBNonBoostText(rawBlueTexts)
        boostedLines = []
        for line in boostCandidateText.split("\n"):
            normalized = self._normalizeAFBText(line)
            if "boost" in normalized or "guiding" in normalized or "falling" in normalized:
                # Keep the raw line: normalization drops digits, and the loot amount
                # is what marks where the boost message ends.
                boostedLines.append(line)

        if boostedLines:
            # A later read can be a truncated "...is now boosted", so try the newest
            # line first and use the first one that names a field. If every boost
            # line is fieldless, do not fall through to item/quest text.
            for line in reversed(boostedLines):
                # Drop the whole loot line, so an item that is also a field name is
                # not read as a boosted field; the source-only drop then still
                # cleans a loot line whose amount OCR dropped.
                line = AFB_LOOT_LINE.sub(" ", line)
                line = AFB_LOOT_SOURCE.sub(" ", line)
                # readBlueText() glues the next feed line onto the boost message, and
                # a loot line starts with its amount ("+1 Blueberry (from Pine Tree
                # Forest)"), so end the newest boost message at its first digit.
                # Otherwise the loot's field would be taken as the boosted field,
                # while an older boost earlier in the line still counts.
                lowerLine = line.lower()
                boostAt = max(lowerLine.rfind("boost"), lowerLine.rfind("guiding"), lowerLine.rfind("falling"))
                amount = re.search(r"\d", line[boostAt:]) if boostAt != -1 else None
                if amount:
                    line = line[:boostAt + amount.start()]
                found = findFields(self._normalizeAFBText(line), knownCandidates)
                if found:
                    return found
            return []

        if not allowFallback:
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

    def _AFBSlot(self, override, item):
        return self.setdat.get(override) or hotbar_slot_for(self.setdat, item)

    def AFBDiceReady(self):
        """Whether a dice roll can be made now: off cooldown, and its slot not at its Daily Limit."""
        return (self.hasAFBRespawned("AFB_dice_cd", self.AFBRebuffSeconds())
                and hotbar_limit.available(self.setdat, self._AFBSlot("AFB_slotD", self.setdat.get("AFB_dice"))))

    def AFBGlitterUsable(self):
        """Glitter is on and its slot is not at its Daily Limit."""
        return bool(self.setdat["AFB_glitter"]
                    and hotbar_limit.available(self.setdat, self._AFBSlot("AFB_slotG", "glitter")))

    def AFBGlitterReady(self, extraSeconds=0):
        """Whether to extend the dice boost with Glitter now. Glitter only adds to a boost that is still
        active, so a longer Re-Buff Every doesn't hold it back past AFB_GLITTER_LATEST."""
        wait = min(self.AFBRebuffSeconds() + extraSeconds, AFB_GLITTER_LATEST)
        return bool(self.AFBglitter and self.AFBGlitterUsable() and self.hasAFBRespawned("AFB_glitter_cd", wait))

    def canAFBInterruptGather(self):
        """True if AFB(gatherInterrupt=True) would leave the field to boost. Does not start the boost."""
        if self._AFBTimeLimitReached():
            return False
        afbGlitter = self.AFBGlitterUsable() and self.AFBglitter
        diceReady = self.AFBDiceReady()
        glitterReady = self.AFBGlitterReady()
        canUseGlitter = glitterReady and afbGlitter
        canUseDice = diceReady and not afbGlitter
        # The dice/glitter cooldowns already suppress a retry after a failed
        # roll; _AFBRun clears the latch when the next boost is actually due.
        return bool(canUseGlitter or canUseDice)

    def AFB(self, gatherInterrupt = False):  # Auto Field Boost - WOOHOO
        """Returns the target fields on a boost. On a gather interrupt, other exits return whether
        the player was reset out of the field; the time limit always returns False."""

        # AFB owns the latch: it guards the reset() -> convert() calls below from re-entering
        # AFB and is released on every exit, including failures, stops and interrupts.
        self.afb = True
        try:
            return self._AFBRun(gatherInterrupt)
        finally:
            self.afb = False

    def _AFBRun(self, gatherInterrupt):
        returnVal = None
        # Only true when the inventory dice search ran and left the inventory open.
        # Initialized here because the cleanup below runs even when the dice branch is skipped.
        closeInventoryAfterDice = False
        diceSearchCancelled = False
        leftField = False
        def failedExit():
            return leftField if gatherInterrupt else None

        if self._AFBTimeLimitReached():
            return False
        if is_stopped():
            return failedExit()

        attempts = max(1, int(self.setdat.get("AFB_attempts", 10) or self.setdat.get("attempts", 10) or 10))
        targetFields = self._getAFBTargetFields()
        dice = self.setdat["AFB_dice"]
        diceslot = self._AFBSlot("AFB_slotD", dice)
        glitterslot = self._AFBSlot("AFB_slotG", "glitter")
        # Glitter at its limit goes back to dice
        glitter = self.AFBGlitterUsable()
        if not glitter:
            self.AFBglitter = False
            self.cAFBglitter = False
        diceReady = self.AFBDiceReady()
        glitterReady = self.AFBGlitterReady()

        # A failed roll armed the cooldowns above; clear the latch once a boost is
        # due again so the interrupt below can take AFB back to the hive.
        if diceReady or (glitterReady and self.AFBglitter):
            self.failed = False

        if gatherInterrupt:
            canUseGlitter = glitterReady and self.AFBglitter
            canUseDice = diceReady and not self.AFBglitter
            if canUseGlitter or canUseDice:
                self.clear_task_status()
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
                        if not self.travelToField(targetFields[0], "Auto Field Boost"):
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
                                diceSearchCancelled = self.inventorySearchCancelled
                                if not diceSearchCancelled:
                                    self.logger.webhook("", f"{str(dice).title()}: Not found in inventory", "red")
                                attempts = 0 # skip the attempts, the failure path below puts the camera back and starts the cooldown

                    for attempt in range(attempts):
                        bluetexts = ""
                        self.logger.webhook("", f"{str(dice).title()}, Attempt: {attempt+1}/{attempts}", "pink")

                        if diceslot == 0:
                            if diceCoords:
                                self.useItemInInventory(self.setdat['AFB_dice'], *diceCoords, closeInventoryAfter=False)
                                if is_stopped():
                                    return failedExit()
                        elif not self.pressHotbarSlot(diceslot):
                            if is_stopped():
                                return failedExit()
                            break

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
                                if glitter:
                                    # Otherwise the Glitter still counts as due, and AFB is called after every task.
                                    self.saveAFB("AFB_glitter_cd")
                                self.AFBglitter = False
                                return failedExit()
                            time.sleep(0.05)

                        allCandidateFields = list(startLocationDimensions.keys())
                        detectedBoostedFields = []
                        isFieldDice = "field" in dice
                        for _ in range(8):
                            if is_stopped():
                                return failedExit()
                            bluetexts += ocr.readBlueText(self.robloxWindow) + "\n"
                            if is_stopped():
                                return failedExit()
                            explicitFields = self._extractAFBBoostedFields(
                                bluetexts, allCandidateFields, allowFallback=False
                            )
                            if explicitFields and (
                                any(field in targetFields for field in explicitFields)
                                or (attempt == 0 and isFieldDice)
                            ):
                                detectedBoostedFields = explicitFields
                                break
                        if not detectedBoostedFields:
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
                                self.fieldBoost = (boostedField, time.time())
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
                            self.fieldBoost = (targetBoostedFields[0], time.time())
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

            if returnVal is None:
                if is_stopped():
                    return failedExit()
                self.failed = True
                if not diceSearchCancelled or self._robloxInFront():
                    self.keyboard.press("pagedown")
                    for _ in range(3):
                        self.keyboard.press("o")
                self.logger.webhook("", f"Failed to boost {', '.join(targetFields)}", "red")
                if not diceSearchCancelled:
                    self.saveAFB("AFB_dice_cd")
                    if glitter:
                        self.saveAFB("AFB_glitter_cd")
                        self.AFBglitter = False
                if closeInventoryAfterDice:
                    self.toggleInventory("close")
                return failedExit()
        return failedExit()
