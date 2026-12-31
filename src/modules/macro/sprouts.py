import re
import cv2
import numpy as np
from modules.screen.screenshot import mssScreenshotNP
from datetime import datetime
import modules.misc.settingsManager as settingsManager
from modules.misc import hotbar_limit
from modules.controls.sleep import INTERRUPT_STICKER_SPROUT, is_stopped, pause_aware_time as time
from modules.macro.game_data import (
    LOOT_ALL_TOKENS,
    SPROUT_RARITIES,
    SPROUT_REPLANT_FALLBACK_SECONDS,
    sprout_token_priority,
    startLocationDimensions,
    STICKER_SPROUT_COLLECTION_WINDOW_SECONDS,
    STICKER_SPROUT_INTERVAL_SECONDS,
    STICKER_SPROUT_SPAWN_MINUTE_OF_DAY,
)


def _clampedInt(setdat, key, default, low, high, blank=None):
    """A whole number setting kept within low..high. A blank or 0 value reads as blank, or the default."""
    try:
        value = int(setdat.get(key, default) or (default if blank is None else blank))
    except Exception:
        value = default
    return max(low, min(high, value))


class SproutMixin:
    sproutRetryAt = 0

    def isStickerSproutSpawnMessage(self, text):
        if "sticker" not in text or "sprout" not in text:
            return False
        if "spawned" not in text:
            return False
        return "hive hub" in text or "hive hubs" in text

    def isStickerSproutSoonMessage(self, text):
        if "sticker" not in text or "sprout" not in text:
            return False
        if "spawn" not in text:
            return False
        return "about" in text and ("hive hub" in text or "hive hubs" in text)

    def secondsSinceScheduledStickerSprout(self):
        now = datetime.now()
        secondsIntoDay = now.hour * 60 * 60 + now.minute * 60 + now.second
        firstSpawnSecond = STICKER_SPROUT_SPAWN_MINUTE_OF_DAY * 60
        return (secondsIntoDay - firstSpawnSecond) % STICKER_SPROUT_INTERVAL_SECONDS

    def isScheduledStickerSproutWindow(self):
        return self.secondsSinceScheduledStickerSprout() < STICKER_SPROUT_COLLECTION_WINDOW_SECONDS

    def stickerSproutTimingAnchor(self):
        if self.isScheduledStickerSproutWindow():
            return time.time() - self.secondsSinceScheduledStickerSprout()
        if self.stickerSproutDetectedAt:
            return self.stickerSproutDetectedAt
        return time.time()

    def detectStickerSproutAnnouncement(self, text, now):
        if "sticker" not in text or "sprout" not in text:
            return

        if self.isStickerSproutSpawnMessage(text):
            self.stickerSproutDetectedAt = now
            if (
                self.skipTask is not None
                and not self.stickerSproutInterruptRequested
                and self.status.value != "collect_sticker_sprout"
                and not self.taskHeld("collect_sticker_sprout")
                and self.stickerSproutReady()
            ):
                self.stickerSproutInterruptRequested = True
                self.skipTask.value = INTERRUPT_STICKER_SPROUT
            if now - self.stickerSproutLastAnnounced >= 10 * 60:
                self.stickerSproutLastAnnounced = now
                self.logger.webhook(
                    "Sticker Sprout",
                    "Spawn detected in Hive Hub",
                    "light green",
                    "screen",
                    ping_category="ping_sticker_events",
                    route_category="activities",
                )
        elif self.isStickerSproutSoonMessage(text) and now - self.stickerSproutLastAnnounced >= 10 * 60:
            self.stickerSproutLastAnnounced = now
            self.logger.webhook(
                "Sticker Sprout",
                "Hive Hub spawn soon",
                "light blue",
                "screen",
                ping_category="ping_sticker_events",
                route_category="activities",
            )

    def stickerSproutReady(self):
        if not self.setdat.get("sticker_sprout_watch", False):
            return False
        # The cooldown starts when the trip ends, so a trip in progress would otherwise be ready again
        # and a second announcement would interrupt or re-enter it.
        if getattr(self, "stickerSproutTripActive", False):
            return False
        cooldownReady = self.hasRespawned("sticker_sprout", self.collectCooldowns.get("sticker_sprout", 3*60*60))
        if not cooldownReady:
            return False
        # Already ready by a recent announcement or the schedule: reading the screen can't change the answer.
        if self.isScheduledStickerSproutWindow() or (self.stickerSproutDetectedAt and time.time() - self.stickerSproutDetectedAt < 10 * 60):
            return True
        if self.isStickerSproutSpawnMessage(self.readBlueText()):
            self.stickerSproutDetectedAt = time.time()
            return True
        return False

    def extractSproutRarity(self, text):
        if "sprout" not in text:
            return None
        for rarity in SPROUT_RARITIES:
            if re.search(rf"\b{re.escape(rarity)}\b", text):
                return rarity
        return None

    def extractPlantedSproutRarity(self, text):
        if "sprout" not in text or "planted" not in text:
            return None
        rarityPattern = "|".join(re.escape(rarity) for rarity in SPROUT_RARITIES)
        match = re.search(rf"\bplanted\s+a(?:n)?\s+({rarityPattern})\s+sprout\b", text)
        return match.group(1) if match else None

    def blueSproutMessageInfo(self):
        cached = getattr(self, "_lastBlueText", None)
        if (
            cached is not None
            and cached[1] == getattr(self, "serverGeneration", 0)
            and (time.monotonic() - cached[0]) < 0.35
        ):
            text = cached[2]
        else:
            text = self.readBlueText()
        if "sprout" not in text:
            return None
        rarity = self.extractPlantedSproutRarity(text)
        if rarity is None and "appeared" not in text and "planted" not in text:
            rarity = self.extractSproutRarity(text)
        return {
            "text": text,
            "rarity": rarity,
        }

    def isSproutCompletionMessage(self, text):
        if "sprout" not in text:
            return False
        if "already" in text and "field" in text:
            return False
        if "planted" in text or "appeared" in text:
            return False
        return True

    def sproutReplantFallbackSeconds(self, rarity):
        return SPROUT_REPLANT_FALLBACK_SECONDS.get(rarity or "", 120)

    def sproutLootTokens(self, field):
        """The (preferred, ignored) token lists for a sprout's loot: the saved ones, or the field's default order."""
        preferred = str(self.setdat.get("sprouts_preferred_tokens", "") or "").strip()
        ignored = str(self.setdat.get("sprouts_ignored_tokens", "") or "").strip()
        if not preferred:
            default = sprout_token_priority(field)
            preferred = ",".join(default)
            ignored = ignored or ",".join(name for name in LOOT_ALL_TOKENS if name not in default)
        return preferred, ignored

    def _sproutBeanLimit(self):
        return _clampedInt(self.setdat, "sprouts_max_beans", 500, 1, 500)

    def _sproutGatherBeanLimit(self):
        return _clampedInt(self.setdat, "sprouts_max_beans_per_gather", 500, 1, 500)

    def _sproutFinalLootSeconds(self):
        return _clampedInt(self.setdat, "sprouts_final_loot_seconds", 60, 0, 999, blank=0)

    def logSproutBeanLimitReached(self, message, color="light blue"):
        # A cooldown gather asks every few seconds, for as long as the limit stays reached.
        if self.sproutLimitLoggedAt == self.sproutBeansUsed:
            return
        self.sproutLimitLoggedAt = self.sproutBeansUsed
        self.logger.webhook("Sprouts", message, color, "screen", route_category="activities")

    def canUseSproutBeanSlot(self, slot):
        if not self.setdat.get("sprouts_enable", False):
            return True
        try:
            sproutSlot = int(self.setdat.get("sprouts_magic_bean_slot", 1) or 1)
            currentSlot = int(slot)
        except Exception:
            return True
        if currentSlot != sproutSlot:
            return True
        return self.sproutBeansUsed < self._sproutBeanLimit()

    def markSproutBeanUsed(self):
        self.sproutBeansUsed += 1

    def unmarkSproutBeanUsed(self):
        self.sproutBeansUsed = max(0, self.sproutBeansUsed - 1)

    def sproutBeansReady(self):
        """How many beans a Sprouts gather may plant now, 0 if there is nothing to plant yet."""
        if not self.setdat.get("sprouts_enable", False):
            return 0
        if self.sproutBeansUsed >= self._sproutBeanLimit():
            self.logSproutBeanLimitReached("Sprout bean limit reached", "orange")
            return 0
        if self.sproutRetryAt > time.time():
            return 0
        slot = _clampedInt(self.setdat, "sprouts_magic_bean_slot", 1, 1, 7)
        if str(slot) != str(self.setdat.get("sprinkler_slot")) and not hotbar_limit.available(self.setdat, slot):
            return 0

        gatherLimit = self._sproutGatherBeanLimit()
        if self.setdat.get("moon_sprouts_enable", False):
            # Moon sprouts only appear at night: wait for the night detector, then plant the chosen amount.
            moonLimit = _clampedInt(self.setdat, "moon_sprouts_count", 5, 1, 500)
            moonLeft = moonLimit - (self.sproutBeansUsed - self.moonSproutsStart)
            if not self.night:
                return 0
            gatherLimit = max(0, min(gatherLimit, moonLeft))
        return gatherLimit

    def detectMagicBeanSlot(self):
        """Match the bean above the quantity digits in the seven bottom-centred hotbar cells."""
        window = self.robloxWindow
        if window.mw < 525 or window.mh < 100:
            return None
        bar = mssScreenshotNP(window.mx + window.mw // 2 - 262, window.my + window.mh - 100, 525, 100)
        bar = cv2.resize(bar[:, :, :3], (525, 100))
        bean = cv2.imread("./images/memorymatch/normal/magic bean.webp", cv2.IMREAD_UNCHANGED)
        if bean is None or bean.shape[2] != 4:
            return None
        bean = cv2.resize(bean, (40, 40))
        mask = np.uint8(bean[:, :, 3] > 200)
        mask[29:] = 0
        scores = cv2.matchTemplate(bar[:65], bean[:, :, :3], cv2.TM_CCORR_NORMED, mask=mask)
        slots = [slot for slot in range(1, 8)
                 if np.any(scores[:, (slot - 1) * 75 + 5:(slot - 1) * 75 + 30] >= 0.95)]
        return slots[0] if len(slots) == 1 else None

    def collectSprouts(self):
        gatherLimit = self.sproutBeansReady()
        if not gatherLimit:
            return False

        field = str(self.setdat.get("sprouts_field", "sunflower") or "sunflower").replace("_", " ").strip().lower()
        if field not in startLocationDimensions:
            field = "sunflower"
        slot = _clampedInt(self.setdat, "sprouts_magic_bean_slot", 1, 1, 7)
        if str(slot) == str(self.setdat.get("sprinkler_slot")):
            slot = self.detectMagicBeanSlot()
            if not slot or str(slot) == str(self.setdat["sprinkler_slot"]) or not hotbar_limit.available(self.setdat, slot):
                self.sproutRetryAt = time.time() + 300
                self.logger.webhook("Sprouts", "Magic Bean Slot overlaps the sprinkler and no usable bean slot was found.",
                                    "orange", "screen", route_category="activities")
                return False
            self.logger.webhook("Sprouts", f"Magic Bean Slot overlaps the sprinkler. Found Magic Beans in slot {slot}.",
                                "light blue", route_category="activities")
        sproutPatternWidth = _clampedInt(self.setdat, "sprouts_pattern_width", 5, 1, 10)

        preferredTokens, ignoredTokens = self.sproutLootTokens(field)
        sproutOverride = {
            "shape": "fuzzy_ai_gather",
            "shift_lock": False,
            "field_drift_compensation": True,
            "start_location": "center",
            "distance": 1,
            "width": sproutPatternWidth,
            "turn": "none",
            "turn_times": 0,
            "goo": False,
            "skip_travel": self.location == field,
            "infinite_gather": True,
            "plant_sprout": True,
            "sprout_magic_bean_slot": slot,
            "sprout_max_beans_per_gather": gatherLimit,
            "fuzzy_ai_preferred_tokens": preferredTokens,
            "fuzzy_ai_ignored_tokens": ignoredTokens,
        }
        nextSessionBean = self.sproutBeansUsed + 1
        sessionLimit = self._sproutBeanLimit()
        self.logger.webhook(
            "Sprouts",
            f"Travelling to {field.title()} to plant sprout (1/{gatherLimit} gather and {nextSessionBean}/{sessionLimit} session)",
            "light blue",
            route_category="activities",
        )
        self.gather(field, sproutOverride)
        return True

    def collectStickerSprout(self):
        if not self.stickerSproutReady():
            return False
        # The trip is decided here, so a second announcement must not interrupt or re-enter it while the
        # note and the travel message are still going out.
        self.stickerSproutTripActive = True
        stopped = False
        # Replaced below by the schedule or detection anchor; reading that anchor is the only thing that
        # can fail before the trip, and the cooldown still has to be written when it does.
        timingAnchor = time.time()
        try:
            gatherMinutes = _clampedInt(self.setdat, "sticker_sprout_gather_minutes", 8, 1, 30)
            timingAnchor = self.stickerSproutTimingAnchor()
            self.stickerSproutInterruptRequested = False
            noteWork = getattr(self, "noteWork", None)
            if callable(noteWork):
                noteWork("sticker_sprout")
            self.logger.webhook(
                "Sticker Sprout",
                f"Travelling to Hive Hub to collect for {gatherMinutes} minutes",
                "light green",
                "screen",
                ping_category="ping_sticker_events",
                route_category="activities",
            )
            self.gather("hive hub", {
                "mins": gatherMinutes,
                "infinite_gather": False,
                "backpack": 100,
                "return": "rejoin",
            })
            stopped = is_stopped()
        finally:
            # A Stop can also surface as an exception, so the state is read again as the trip ends.
            stopped = stopped or is_stopped()
            # Only a Stop leaves the cooldown open: a finished trip, a Skip and an error all start it as
            # before, so they cannot repeat the trip. A stop ends with the sprout still on the field, and
            # starting the cooldown would skip it for the next 3 hours.
            try:
                if not stopped:
                    settingsManager.saveSettingFile("sticker_sprout", timingAnchor, settingsManager.getUserDataPath("timings.txt"))
                    self.stickerSproutDetectedAt = 0
            finally:
                # Released even when the cooldown write fails, so a sprout that could not be recorded
                # can still be read again instead of being locked out for the life of the macro.
                self.stickerSproutTripActive = False
        return not stopped
