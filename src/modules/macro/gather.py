import contextlib
import os
import threading
import modules.controls.mouse as mouse
from modules.misc import hotbar_limit
from modules.logging import terminal
import modules.misc.settingsManager as settingsManager
from modules.misc import hive_colors
from modules.misc.docs import guide
from modules.misc.settings_defaults import FUZZY_AI_RUNTIME_DEFAULTS, hotbar_slot_for
from modules.controls.sleep import InterruptRequested, interrupt_cleanup, is_stopped, pause_aware_time as time, paused_seconds, sleep
from modules.gather_session import (
    pattern_supports_field, field_pattern_variables, convert_due, GatherPatternRunner, GatherSession, HeldCondition,
)
from modules.quest_planning import BEESMAS_QUESTS, quest_check_due, kill_objective_mob, beesmas_task_off
from modules.reports import pattern_trips
from modules.screen import overlay, virtual_display
from modules.screen.screenshot import mssScreenshot
from modules.submacros import patternSync
from modules.submacros.focus_pause import FocusPauseWatcher
from modules.submacros.tadAltSync import field_alt_leave_reason, is_field_alt, main_field_for_alt
from modules.submacros.walk_check import WalkBlocked, WalkCheck
import modules.macro.pattern_environment as patternEnvironment
from modules.macro.game_data import (
    collectData,
    MAIN_GAME_PLACE_ID,
    regularMobTypesInFields,
    fieldFlowerSizes,
    startLocationDimensions,
    turnedFieldSize,
    turnedSpots,
)


#how many sprinklers each sprinkler type places
sprinklerCount = {
    "basic":1,
    "silver":2,
    "golden":3,
    "gold":3,
    "diamond":4,
    "saturator":1,
    "supreme":1,
}

#studs a field dimension covers per millisecond (the dimensions are walk times at 18 studs/s), and studs per tile
STUDS_PER_MS = 18/1000
STUDS_PER_TILE = 4
#Walk to the Next Field goes home first when the backpack is fuller than this (%), so there is room left to gather
WALK_ON_MAX_BACKPACK = 50
#and after this many walks, because each one starts where the last one ended and small errors add up
MAX_WALKS_IN_A_ROW = 3
#the sprinkler offset setting is in flowers
STUDS_PER_FLOWER = 3.908

#sprinklers can't be placed within 8 tiles of each other unless placed middair. One more tile covers walking error
MIN_SPRINKLER_GAP = 9

#a death this soon after arriving means something was waiting there, and how long quests then avoid the field
QUICK_DEATH_SECONDS = 60
DEADLY_FIELD_SECONDS = 30*60
#how long an infinite gather can have a full bag and make no honey before it resets
FULL_BAG_STUCK_SECONDS = 120

#where to place each sprinkler so every one covers its own part of the field
#the field is split into equal zones, one per sprinkler: 2 and 3 sprinklers are strips along the longer side, 4 is a square
#fieldDimensions is the [length, width] from startLocationDimensions
#spots and start are (right, up) tile offsets from the field center. The spots are ordered to walk the shortest way from start
#with spacing (studs between neighbouring sprinklers) the same layout is centered on start, inside the field, instead of spread across it
def sprinklerSpots(count, fieldDimensions, start=(0, 0), spacing=0):
    halfUp, halfRight = [ms*STUDS_PER_MS/STUDS_PER_TILE for ms in fieldDimensions]
    rows, cols = {2:(2, 1), 3:(3, 1), 4:(2, 2)}.get(count, (1, 1))
    if halfRight > halfUp:
        rows, cols = cols, rows
    if spacing > 0:
        step = spacing/STUDS_PER_TILE
        #kept inside the field, so a large spacing or a start near an edge never places outside it
        ups = [max(-halfUp, min(halfUp, start[1] + (i - (rows-1)/2)*step)) for i in range(rows)]
        rights = [max(-halfRight, min(halfRight, start[0] + (i - (cols-1)/2)*step)) for i in range(cols)]
    else:
        #the center of each zone, from -half to +half
        ups = [((2*i+1)/rows - 1)*halfUp for i in range(rows)]
        rights = [((2*i+1)/cols - 1)*halfRight for i in range(cols)]
    remaining = [(right, up) for up in ups for right in rights]
    ordered = []
    here = start
    while remaining:
        nearest = min(remaining, key=lambda spot: abs(spot[0] - here[0]) + abs(spot[1] - here[1]))
        remaining.remove(nearest)
        ordered.append(nearest)
        here = nearest
    return ordered


class GatherMixin:
    deadlyFields = {} #field: when quests may gather there again

    def noteDeadlyField(self, field):
        self.deadlyFields = {**self.deadlyFields, field: time.time() + DEADLY_FIELD_SECONDS}
        self.logger.webhook("", f"Died soon after arriving: no quest gathering in {field.title()} for {DEADLY_FIELD_SECONDS//60} minutes",
                            "orange", route_category="quests")

    def questFieldSettings(self):
        """The field settings quests may pick from."""
        return {field: settings for field, settings in self.fieldSettings.items() if self.deadlyFields.get(field, 0) <= time.time()}

    #hold jump and spam place sprinklers for the given seconds
    def jumpAndPlaceSprinklers(self, sprinklerSlot, seconds):
        try:
            self.keyboard.keyDown("space")
            st = time.time()
            while time.time() - st < seconds:
                pausedBefore = paused_seconds()
                checkStart = time.time()
                if self.checkPauseAndWait():
                    return False
                if paused_seconds() > pausedBefore:
                    st += time.time() - checkStart
                    if time.time() - st >= seconds:
                        break
                    if is_stopped():
                        return False
                    self.keyboard.keyDown("space")
                pausedBefore = paused_seconds()
                pressStart = time.time()
                self.keyboard.press(sprinklerSlot)
                if paused_seconds() > pausedBefore:
                    st += time.time() - pressStart
                if is_stopped():
                    return False
        finally:
            self.keyboard.keyUp("space")
        return True

    #place sprinklers by jumping up and down and placing them middair
    #fieldDimensions and startOffset (right, up tiles from the field center) spread sprinklers that place more than one
    #across the field. Without them, or with spread off, they are all placed where the player stands
    #sprinklerOffset (right, up tiles) is the field's sprinkler offset, already included in startOffset. It shifts the spread
    #spread and spacing are the field's spread_sprinklers and sprinkler_spacing settings
    def placeSprinkler(self, fieldDimensions=None, startOffset=(0, 0), sprinklerOffset=(0, 0), spread=True, spacing=0):
        sprinklerSlot = str(self.setdat['sprinkler_slot'])
        sprinklerType = str(self.setdat.get("sprinkler_type", "")).strip().lower()
        times = sprinklerCount.get(sprinklerType, 1)
        #(right, up) tiles from where the player ends up to each sprinkler, for the AI patterns' sprinkler anchor
        self.placedSprinklerSpots = [(0.0, 0.0)]
        if is_stopped():
            return False
        if times > 1 and fieldDimensions and spread:
            base = (startOffset[0] - sprinklerOffset[0], startOffset[1] - sprinklerOffset[1])
            try:
                spacing = max(0.0, float(spacing or 0))
            except (TypeError, ValueError):
                spacing = 0.0
            if spacing > 0:
                #startOffset already includes the sprinkler offset; the grid is kept inside the field around it
                spots = sprinklerSpots(times, fieldDimensions, startOffset, spacing)
            else:
                spots = [(x + sprinklerOffset[0], y + sprinklerOffset[1]) for x, y in sprinklerSpots(times, fieldDimensions, base, 0)]
            return self.placeSprinklersSpread(sprinklerSlot, spots, startOffset)
        #place one sprinkler and check if its in field
        self.keyboard.press(sprinklerSlot)
        time.sleep(1)
        if is_stopped():
            return False
        if self.blueTextImageSearch("notinfield"):
            return False
        #place the remaining sprinklers
        #hold jump and spam place sprinklers
        if times > 1:
            if is_stopped():
                return False
            if not self.jumpAndPlaceSprinklers(sprinklerSlot, times*2):
                return False
        if is_stopped():
            return False
        return True

    #walk right and up by the given tiles (left and down when negative)
    def walkTiles(self, right, up):
        for key, tiles in (("d" if right > 0 else "a", abs(right)), ("w" if up > 0 else "s", abs(up))):
            if is_stopped():
                return False
            if tiles > 0.01:
                self.keyboard.tileWalk(key, tiles)
        return not is_stopped()

    #walk to each spot and place one sprinkler there, then walk back to where the player started
    def placeSprinklersSpread(self, sprinklerSlot, spots, startOffset):
        x, y = startOffset
        placed = []
        for spotX, spotY in spots:
            if not self.walkTiles(spotX - x, spotY - y):
                return False
            x, y = spotX, spotY
            if any(max(abs(spotX - px), abs(spotY - py)) < MIN_SPRINKLER_GAP for px, py in placed):
                #too close to an earlier sprinkler, so place middair. Sprinklers have a 1 second cooldown, so a
                #1 second window places only one here and never pushes out the previous spot's sprinkler
                if not self.jumpAndPlaceSprinklers(sprinklerSlot, 1):
                    return False
            else:
                self.keyboard.press(sprinklerSlot)
                time.sleep(1)
                if is_stopped():
                    return False
                #the first one also checks if its in field
                if not placed and self.blueTextImageSearch("notinfield"):
                    return False
            placed.append((spotX, spotY))
        self.placedSprinklerSpots = [(px - startOffset[0], py - startOffset[1]) for px, py in placed]
        #walk back to the start location, where gathering begins
        return self.walkTiles(startOffset[0] - x, startOffset[1] - y)

    def waitForPatternSync(self, field):
        """Pattern Sync: post this alt's arrival and wait for the main's go, so alts sent to one field
        start their patterns together. Once per field per run. Returns False if the macro was stopped."""
        if not patternSync.is_synced_alt(self.setdat) or getattr(self, "patternSyncedField", None) == field:
            return True
        # a field alt waits only in the main's boosted field; its own fields have nobody to wait for
        if is_field_alt(self.setdat) and main_field_for_alt(settingsManager.loadSettings(), time.time()) != field:
            return True
        self.patternSyncedField = field
        postedAt = time.time()
        if not patternSync.post(self.setdat, patternSync.arrived_message(field)):
            self.logger.webhook("Pattern Sync", "Could not post to the Pattern Sync webhook, starting without the other alts", "red", route_category="gathering")
            return True
        self.logger.webhook("Pattern Sync", f"Waiting for the other alts in {field.title()}", "light blue", route_category="gathering")
        deadline = time.monotonic() + patternSync.ALT_WAIT_LIMIT
        while time.monotonic() < deadline:
            if is_stopped() or self.checkPauseAndWait():
                return False
            if patternSync.go_since(field, postedAt):
                self.logger.webhook("Pattern Sync", f"Starting the pattern after waiting {time.time() - postedAt:.1f}s", "light blue", route_category="gathering")
                return True
            sleep(0.1)
        self.logger.webhook("Pattern Sync", f"No go from the main after {patternSync.ALT_WAIT_LIMIT}s, starting anyway", "orange", route_category="gathering")
        return True

    def holdGatherClick(self):
        """Hold the gather click. False when the virtual display refused it."""
        if mouse.mouseDown() is not False:
            return True
        if self.checkPauseAndWait(): # a pause refuses the press too
            return True
        # The user's pointer can still be on their own screen after a pause.
        self.moveMouseToDefault()
        return mouse.mouseDown() is not False or is_stopped()

    BEE_DEATH_REST_SECS = 10
    BEE_DEATH_STALE_SECS = 30
    beesRestingAfterDeath = False
    lastBeeRestTime = 0
    gumdropsMissingLogged = False # said once per run

    def notePlayerDied(self):
        """Record an in-game death so the next combat departure waits for bees to recover.

        Does nothing while Wait for Bees After Dying is off: departures then keep their normal wait."""
        if not self.setdat.get("wait_for_bees_after_death", False):
            return
        self.beesRestingAfterDeath = True
        self.lastBeeRestTime = time.time()

    def _normalBeeWait(self):
        bees = self.setdat.get("bees", 50)
        if bees > 45:
            return 4
        if bees > 40:
            return 8
        if bees > 35:
            return 13
        return 20

    def waitForBees(self, afterDeath=False):
        if afterDeath and getattr(self, "beesRestingAfterDeath", False) is True:
            # After a death, combat departures wait up to BEE_DEATH_REST_SECS (10s) at the hive
            # once reset() finishes (or the normal hive-size wait if larger for smaller hives),
            # minus any time already elapsed since reset() completed.
            target = max(self.BEE_DEATH_REST_SECS, self._normalBeeWait())
            death_at = getattr(self, "lastBeeRestTime", 0) or 0
            reset_at = getattr(self, "lastResetTime", 0) or 0
            wait_from = reset_at if reset_at >= death_at and reset_at > 0 else death_at
            if wait_from > 0:
                remaining = target - max(0.0, time.time() - wait_from)
            else:
                remaining = target
            if remaining > 0:
                terminal.info(f"Waiting {max(1, int(round(remaining)))}s at hive for bees to wake up after death")
                time.sleep(remaining)
            if not is_stopped():
                self.beesRestingAfterDeath = False
            return
        if getattr(self, "alreadyConverted", False):
            return
        wait = self._normalBeeWait()
        rest_started = getattr(self, "lastResetTime", 0) or 0
        if rest_started > 0:
            wait = max(0.0, wait - max(0.0, time.time() - rest_started))
        if wait > 0:
            time.sleep(wait)

    def waitForBeesAtHive(self, onlyAfterDeath=False):
        """Ensure the player is at the hive before waiting for bees for a combat departure."""
        if not self.setdat.get("wait_for_bees_after_death", False):
            self.beesRestingAfterDeath = False # turned off since the death was recorded
        if onlyAfterDeath and getattr(self, "beesRestingAfterDeath", False) is not True:
            return True
        if getattr(self, "location", "spawn") != "spawn" and hasattr(self, "reset"):
            if not self.reset(convert=False):
                return False
            if is_stopped():
                return False
        self.waitForBees(afterDeath=True)
        return not is_stopped()

    def convertSecsToMinsAndSecs(self, n):
        m = n // 60
        s = n % 60
        return f"{int(m)}m {int(s):02d}s"

    def configureAIGatherCamera(self):
        for _ in range(11):
            self.keyboard.press("pageup", 0.01)
            sleep(0.01)
        for _ in range(3):
            self.keyboard.press("pagedown", 0.01)
            sleep(0.01)

    def aiGatherPatternVariables(self, field, fieldSetting, sproutIdleSquare=False):
        """The pattern_* names Fuzzy AI Gather and Red AI read: AI Gathering defaults, the field's token lists, its sprinkler and start offset."""
        overlay.on_stream = bool(self.setdat.get("stream_ai_detections", False))
        #Red AI is always a red hive's; the hive color setting is AI Gathering's
        hiveColor = "red" if fieldSetting.get("shape") == "red_ai_gather" else self.setdat.get("ai_token_hive_color")
        ranking = settingsManager.loadFuzzyAITokenRanking(field, hiveColor)
        sprinklerLabels = {
            "basic": "Sprinkler",
            "silver": "Sprinkler",
            "golden": "Sprinkler",
            "gold": "Sprinkler",
            "diamond": "Sprinkler",
            "saturator": "Supreme",
            "supreme": "Supreme",
        }
        return {
            **{"pattern_" + key[len("fuzzy_ai_"):]: value for key, value in FUZZY_AI_RUNTIME_DEFAULTS.items()},
            "pattern_live_overlay": bool(self.setdat.get("ai_detection_overlay", False)),
            "pattern_field_drift_compensation": bool(fieldSetting.get("field_drift_compensation", False)),
            "pattern_field_dimensions": startLocationDimensions.get(field.replace("_", " ")),
            #the stump is round, so its square doesn't show where the edge is
            "pattern_field_flowers": fieldFlowerSizes.get(field.replace("_", " ")) if field.replace("_", " ") != "stump" else None,
            "pattern_field_size": fieldFlowerSizes.get(field.replace("_", " ")),
            "pattern_sprinkler_spots": [] if field.replace("_", " ") == "hive hub" else list(getattr(self, "placedSprinklerSpots", [(0.0, 0.0)])),
            "pattern_field_center": (
                [-self.gatherStartTiles[0], -self.gatherStartTiles[1]]
                if getattr(self, "gatherStartTiles", None) is not None
                else None
            ),
            #the dimensions only match the pattern's directions with the camera unturned, and the stump is round
            "pattern_field_axis_aligned": (
                field.replace("_", " ") != "stump"
                and (fieldSetting.get("turn") not in ("left", "right") or not int(fieldSetting.get("turn_times", 0) or 0) % 8)
            ),
            "pattern_use_sprinkler_model_for_drift_compensation": bool(
                self.setdat.get("use_sprinkler_model_for_drift_compensation", False)
            ),
            "pattern_backpack_limit": fieldSetting.get("backpack", 100),
            "pattern_red_ai_plan": {key: value for key, value in fieldSetting.items() if key.startswith("red_ai_")},
            "pattern_stand_on_targets": bool(fieldSetting.get("red_ai_stand_on_targets", False)),
            "pattern_target_sprinkler_label": sprinklerLabels.get(str(self.setdat.get("sprinkler_type", "")).strip().lower(), ""),
            "pattern_preferred_tokens": fieldSetting.get("fuzzy_ai_preferred_tokens", ranking.get("preferred_tokens", "")),
            "pattern_ignored_tokens": hive_colors.ignored_for_hive(
                fieldSetting.get("fuzzy_ai_ignored_tokens", ranking.get("ignored_tokens", "")),
                fieldSetting.get("fuzzy_ai_hive_color", hiveColor),
                keep_tokens=fieldSetting.get("fuzzy_ai_allow_tokens", ()),
            ),
            "pattern_sprout_idle_square": sproutIdleSquare,
        }

    #None while the setting is off
    def newWalkCheck(self, route):
        return WalkCheck(route, self.robloxWindow) if self.setdat.get("blocked_walk_check", False) else None

    def walkBlocked(self, blocked, destination):
        self.keyboard.releaseMovement()
        self.logger.webhook("", f"Stuck for {blocked.seconds:.1f}s on the way to {destination}, resetting", "orange", "screen")

    def gatherForComparison(self, field, settings, tool):
        """Gather for a gather-list entry while the Compare Patterns tool is on. A trip counts when it started and ended at the hive
        with the bag emptied, and the pattern ran until the gather's own limits ended it."""
        field = field.replace('_', ' ')
        if tool["compare_patterns_mode"] == "auto":
            showAll = self.setdat.get("show_disabled_patterns", False)
            try:
                settings = pattern_trips.choose(field, settings, tool["compare_patterns_candidates"], self.patternTries, lambda pattern: showAll or pattern_supports_field(pattern, field))
            except Exception as error:
                terminal.warn(f"Could not choose a pattern to compare: {error}")
            self.logger.webhook("", f"Pattern for {field.title()}: {settings['shape']}", "light blue")
        #5 is the lowest reading of a bag with pollen in it
        atHive = self.location == "spawn" and self.getBackpack() == 0
        honeyBefore = self.getAgreedHoney() if atHive else None
        started = time.time()
        pausedBefore = paused_seconds()
        self.finishedPattern = None
        self.gather(field, settings)
        #a conversion before the pattern ended, such as after a failed landing, doesn't count: this trip's pollen is still in the bag.
        #after a reset on the way home, such as when the walk misses the hive, the pollen is gone and there is nothing to convert
        converted = self.lastConvertTime > self.finishedAt and not self.finishedAt < self.lastResetTime < self.lastConvertTime
        if honeyBefore is not None and self.finishedPattern == settings["shape"] and converted and self.location == "spawn" and not is_stopped():
            seconds = time.time() - started - (paused_seconds() - pausedBefore)
            honeyAfter = self.getAgreedHoney()
            if honeyAfter is not None and honeyAfter > honeyBefore and seconds > 0:
                try:
                    pattern_trips.record(field, settings, honeyAfter - honeyBefore, seconds)
                except Exception as error:
                    self.logger.webhook("Compare Patterns", f"Could not save this trip: {error}", "orange")

    def killReadyQuestMobs(self, readyMobs):
        """Kill the (mob, field) pairs that interrupted a gather, then reread the quests they count toward."""
        fought = False
        for mob, mobField in readyMobs:
            if is_stopped():
                return
            # Recheck because another field run can update shared mob timings.
            if self.hasMobRespawned(mob, mobField):
                fought = True
                self.killMob(mob, mobField)
        # A finished kill objective stops interrupting later gathers.
        killedMobs = {mob for mob, _ in readyMobs}
        for questGiver, mobs in self.questGatherInterruptMobs.items():
            if not (mobs & killedMobs) or is_stopped():
                continue
            remaining = self.findQuest(questGiver, logDetection=False)
            if remaining is not None:
                rows = getattr(self, "questObservations", {}).get(questGiver) or []
                off = {row["action"] for row in rows if beesmas_task_off(row, self.setdat)}
                off -= {row["action"] for row in rows
                        if row["status"] != "complete" and not beesmas_task_off(row, self.setdat)}
                mobs &= {kill_objective_mob(action) for action in remaining if action not in off}
        # The next gather walks to the cannon without resetting, so it has to start at the hive.
        # A failed trip to a mob can end anywhere with the location still "spawn".
        if fought and not is_stopped():
            self.reset(convert=False)

    def backpackTwice(self):
        """How full the backpack is. An unreadable one reads as 0, so this reads it twice."""
        backpack = self.getBackpack()
        time.sleep(0.3)
        return max(backpack, self.getBackpack())

    def _walkOnConversionDue(self, backpack):
        """True when explicit conversion rules say it is time to convert."""
        try:
            maxBackpack = float(self.setdat.get("convert_max_backpack", 0) or 0)
        except (TypeError, ValueError):
            return False
        return maxBackpack > 0 and convert_due(self.setdat, backpack, (time.time() - self.lastConvertTime) / 60)

    def canWalkOn(self):
        """Whether the player may stay where a task ended, for the next gather to go on from there."""
        if not self.setdat.get("walk_between_fields", False) or is_stopped():
            return False
        balloonSetting = str(self.setdat.get("convert_balloon", "")).lower().replace(" ", "_")
        if balloonSetting in ("every_gather", "balloon_blessing") or self.isBalloonEveryDue():
            return False
        backpack = self.backpackTwice()
        return backpack <= WALK_ON_MAX_BACKPACK and not self._walkOnConversionDue(backpack)

    #nextField() gives the field the next gather is in, or None. With Walk to the Next Field on, the player can then stay
    #at this field's center for the next gather() to walk on from
    def gather(self, field, settingsOverride = {}, questObjective=None, stopWhen=None, badgeName=None, fromGatherList=False, nextField=None):
        if fromGatherList and self.setdat.get("macro_mode", "normal") != "alt":
            comparisonSettings = {**self.fieldSettings[field.replace('_', ' ')], **settingsOverride}
            tool = settingsManager.loadAllSettings() #read now, so the tool can be switched while the macro runs
            if (tool.get("compare_patterns") and not comparisonSettings.get("infinite_gather")
                    and not comparisonSettings.get("plant_sprout") and comparisonSettings.get("return") != "reset"):
                self.gatherForComparison(field, comparisonSettings, tool)
                return
        gatherCalledAt = self.gatherCalledAt = time.time() #a field alt leaves for main messages that arrive after this
        self.gatherStartTiles = None #set after placement; None means the field-centre offset is unknown
        self.robloxWindow.questMenuVisibleForAI = False
        if not ((questObjective and self.setdat.get("quest_progress_watch", False))
                or (badgeName and self.setdat.get("badge_progress_watch", False))):
            self.closeQuestMenu()
        if stopWhen and stopWhen():
            return
        # Convert underscores to spaces for fieldSettings lookup
        normalized_field = field.replace('_', ' ')
        altMode = self.setdat.get("macro_mode", "normal") == "alt"
        isHiveHubField = normalized_field == "hive hub"
        fieldSetting = {**self.fieldSettings[normalized_field], **settingsOverride}
        isSproutGather = not altMode and bool(fieldSetting.get("plant_sprout", False))
        skipTravel = bool(fieldSetting.get("skip_travel", False)) and self.location == normalized_field and not isHiveHubField
        pattern = fieldSetting['shape']
        patternRunner = GatherPatternRunner(
            settingsManager.getProjectRoot(),
            pattern,
            alert=lambda failed_pattern, error: self.logger.webhook(
                "Gather Pattern Failed",
                f"{failed_pattern}: {error}. Using e_lol for the rest of this gather." + guide("troubleshooting/gathering"),
                "red",
                "screen",
                ping_category="ping_critical_errors",
                route_category="gathering",
            ),
            fatal_exceptions=(InterruptRequested,),
        )
        if not self.setdat.get("show_disabled_patterns", False) and not pattern_supports_field(pattern, normalized_field):
            patternRunner.mark_failed(f"Pattern cannot run in {normalized_field}")
            pattern = patternRunner.active_pattern
            fieldSetting["shape"] = pattern
        aiPatternLabels = {"fuzzy_ai_gather", "red_ai_gather", "blooms_ai"}
        def shouldUseHoneyWreathReturn():
            if altMode or not fieldSetting.get("honey_wreath_return", True):
                return False
            if not self.setdat.get("wreath", False) or self.beesmasSkips("wreath"):
                return False

            fields_enabled = list(self.setdat.get("fields_enabled", []))
            configured_fields = list(self.setdat.get("fields", []))
            for index, enabled in enumerate(fields_enabled):
                if not enabled or index >= len(configured_fields):
                    continue
                configured_field = str(configured_fields[index]).replace("_", " ").strip().lower()
                if configured_field == normalized_field.lower():
                    return True
            return False

        def isHoneyWreathReady():
            cooldown = self.collectCooldowns.get("wreath", collectData["wreath"][2])
            return self.hasRespawned("wreath", cooldown) and not getattr(self, "taskHeld", lambda _id: False)("collect_wreath")

        preloadedAIGatherNameSpace = None
        if pattern in ("fuzzy_ai_gather", "red_ai_gather"):
            try:
                aiPatternVariables = self.aiGatherPatternVariables(normalized_field, fieldSetting, isSproutGather)
                pattern_ai_warmup_only = True
                if isSproutGather and pattern == "fuzzy_ai_gather":
                    self._fuzzy_ai_gather_state = {}
                elif isSproutGather and pattern == "red_ai_gather":
                    self._red_ai_gather_state = {}
                preloadedAIGatherNameSpace = {**locals(), **aiPatternVariables, **field_pattern_variables(fieldSetting), **vars(patternEnvironment)}
                pattern = patternRunner.warmup(preloadedAIGatherNameSpace, owner=self)
            except InterruptRequested:
                raise
            except Exception as error:
                terminal.exception("The AI Gather warm-up failed")
                patternRunner.mark_failed(error)
                pattern = patternRunner.active_pattern

        fieldWalk = None if self.movedSinceStay() else self.fieldWalk(normalized_field)
        if fieldWalk is None and self.location.startswith(("center ", "place ")):
            #no way there from where the last task ended, or something else came up since
            fromPlace = self.location.startswith("place ")
            #False can also mean that there was nothing to convert
            if not self.reset(convert=fromPlace) and (not fromPlace or is_stopped()):
                return

        def skipWalkFromNowOn():
            """The walk missed on its own, and not because of a pause or a death on the way."""
            if paused_seconds() == pausedBefore and not self.diedAwayFromHive():
                self.failedFieldWalks = self.failedFieldWalks | {(walkedFrom, normalized_field)}

        landedInField = False
        pausedAtArrival = None
        if skipTravel:
            landedInField = True
            if isSproutGather:
                self.logger.webhook("Sprouts", f"Planting next sprout from current position in {field.title()}", "light blue", "screen", route_category="activities")
        else:
            for i in range(3):
                if is_stopped():
                    return
                self.waitForBees()
                if is_stopped():
                    return
                #go to field
                try:
                    self.set_task_status(f"travelling_{field}", activity="travelling", field=field)
                except Exception:
                    pass
                walkedFrom = None
                walkCheck = None
                if i == 0 and fieldWalk is not None:
                    walkedFrom = self.awayForWalk()
                    pausedBefore = paused_seconds()
                    self.logger.webhook("", f"Walking on: {walkedFrom.title()} to {field.title()}", "light blue")
                    if len(fieldWalk) == 1 and self.location.startswith("center "): #not for a glide
                        walkCheck = self.newWalkCheck(f"field_to_field/{walkedFrom}/{normalized_field}")
                else:
                    if not isHiveHubField and not self.travelToField(field, "Gathering", resetIfAway=False):
                        return
                    self.logger.webhook("",f"Travelling: {field.title()}, Attempt {i+1}", "light blue")
                    if not isHiveHubField and self.walksToField(field):
                        walkCheck = self.newWalkCheck(f"ramp_to_field/{normalized_field}")
                try:
                    with walkCheck or contextlib.nullcontext():
                        if walkedFrom:
                            reached = self.walkToNextField(fieldWalk, normalized_field)
                        else:
                            reached = self.goToField(
                                field,
                                startLocation=fieldSetting.get("start_location", "center"),
                            )
                except WalkBlocked as blocked:
                    if walkedFrom:
                        skipWalkFromNowOn()
                    self.walkBlocked(blocked, field.title())
                    self.reset()
                    continue
                if not reached:
                    if walkedFrom and not is_stopped(): #the player is somewhere along the route
                        skipWalkFromNowOn()
                        self.reset()
                    continue
                if isHiveHubField:
                    landedInField = True
                    break
                #go to start location (match natro's)
                startLocation = fieldSetting["start_location"]
                moveSpeedFactor = 18/self.setdat["movespeed"]
                flen, fwid = [x*fieldSetting["distance"]/10 for x in startLocationDimensions[normalized_field]]
                startUp = startRight = 0 #start location in ms from the field center
                if "upper" in startLocation or "top" in startLocation:
                    self.sleepMSMove("w", flen*moveSpeedFactor)
                    startUp = flen
                elif "lower" in startLocation or "bottom" in startLocation:
                     self.sleepMSMove("s", flen*moveSpeedFactor)
                     startUp = -flen

                if "left" in startLocation:
                     self.sleepMSMove("a", fwid*moveSpeedFactor)
                     startRight = -fwid
                elif "right" in startLocation:
                     self.sleepMSMove("d", fwid*moveSpeedFactor)
                     startRight = fwid

                time.sleep(0.4)
                #the field's sprinkler offset (flowers right and up from the start location). The sprinkler goes where the player stands,
                #so drift correction, which keeps the sprinkler on screen center, then holds the offset spot
                sprinklerOffset = tuple(float(fieldSetting.get(key, 0) or 0)*STUDS_PER_FLOWER/STUDS_PER_TILE for key in ("sprinkler_offset_x", "sprinkler_offset_y"))
                if not self.walkTiles(*sprinklerOffset):
                    return
                #place sprinkler + check if in field. Sprinklers that place more than one are spread across the field
                startTiles = (startRight*STUDS_PER_MS/STUDS_PER_TILE + sprinklerOffset[0], startUp*STUDS_PER_MS/STUDS_PER_TILE + sprinklerOffset[1])
                self.gatherStartTiles = startTiles
                pausedAtArrival = paused_seconds()
                if self.placeSprinkler(startLocationDimensions[normalized_field], startTiles, sprinklerOffset,
                                       fieldSetting.get("spread_sprinklers", True), fieldSetting.get("sprinkler_spacing", 0)):
                    landedInField = True
                    self.walksInARow = self.walksInARow + 1 if walkedFrom else 0
                    if walkCheck:
                        walkCheck.arrived()
                    break
                if is_stopped():
                    return
                if walkedFrom:
                    skipWalkFromNowOn()
                self.logger.webhook("", "Failed to land in field", "red", "screen", ping_category="ping_critical_errors")
                self.reset()
        if not landedInField: #failed too many times
            if isHiveHubField and not is_stopped():
                # The Hive Hub only has its own field, so no other task can run from there.
                self.logger.webhook("", "Could not reach the Hive Hub; returning to the main game", "red", "screen")
                self.rejoin(placeId=MAIN_GAME_PLACE_ID, claimHive=True)
            return
        if is_stopped():
            return
        # the AI warmup may already have switched to the fallback pattern
        pattern = patternRunner.active_pattern
        #rotate camera
        if fieldSetting["turn"] == "left":
            for _ in range(fieldSetting["turn_times"]):
                self.keyboard.press(",")
        elif fieldSetting["turn"] == "right":
            for _ in range(fieldSetting["turn_times"]):
                self.keyboard.press(".")
        try:
            startingPatternYaw = int(fieldSetting.get("turn_times", 0) or 0)
        except (TypeError, ValueError):
            startingPatternYaw = 0
        if fieldSetting.get("turn") == "left":
            startingPatternYaw *= -1
        elif fieldSetting.get("turn") != "right":
            startingPatternYaw = 0
        patternYawApplied = False
        patternYawTurn = 0

        def setPatternYaw(targetYaw):
            """Set a pattern's yaw once, relative to this gather's start."""
            nonlocal patternYawApplied, patternYawTurn
            if patternYawApplied:
                return
            try:
                targetYaw = int(targetYaw)
            except (TypeError, ValueError):
                return
            targetYaw = max(-8, min(8, targetYaw))
            delta = targetYaw - startingPatternYaw
            rotationKey = "." if delta > 0 else ","
            for _ in range(abs(delta)):
                self.keyboard.press(rotationKey)
            patternYawApplied = True
            patternYawTurn = delta
        if pattern in aiPatternLabels:
            self.configureAIGatherCamera()
        sproutFinalLootStart = None
        sproutFinalLootSeconds = self._sproutFinalLootSeconds()
        sproutLimitLogged = False
        lastSproutPlantAttempt = 0
        currentSproutRarity = None
        sproutCompletionMessageSeen = False
        sproutBeansUsedThisGather = 0
        sproutSlotUsedUp = False
        try:
            sproutGatherBeanLimit = max(1, min(500, int(fieldSetting.get("sprout_max_beans_per_gather", self._sproutGatherBeanLimit()) or 500)))
        except Exception:
            sproutGatherBeanLimit = self._sproutGatherBeanLimit()
        def plantSproutBean():
            nonlocal lastSproutPlantAttempt, currentSproutRarity, sproutCompletionMessageSeen, sproutBeansUsedThisGather, sproutSlotUsedUp
            sproutSlot = str(fieldSetting.get("sprout_magic_bean_slot", self.setdat.get("sprouts_magic_bean_slot", 1)))
            if sproutBeansUsedThisGather >= sproutGatherBeanLimit:
                return "gather_limit"
            sproutSlotUsedUp = not hotbar_limit.available(self.setdat, sproutSlot)
            if sproutSlotUsedUp or self.sproutBeansUsed >= self._sproutBeanLimit():
                return "limit"
            lastSproutPlantAttempt = time.time()
            previousSproutRarity = currentSproutRarity
            currentSproutRarity = None
            sproutCompletionMessageSeen = False
            self.logger.webhook("Sprouts", f"Planting sprout in {field.title()} ({self.sproutBeansUsed + 1}/{self._sproutBeanLimit()})", "light blue", "screen", route_category="activities")
            if not hotbar_limit.press(self.setdat, sproutSlot, lambda: self.keyboard.press(sproutSlot)):
                sproutSlotUsedUp = not hotbar_limit.available(self.setdat, sproutSlot)
                return "limit" if sproutSlotUsedUp else "unsent"
            self.markSproutBeanUsed()
            getattr(self, "noteWork", lambda _name: None)("gather") #a bean is spent, so the run counts
            sproutBeansUsedThisGather += 1
            time.sleep(0.6)
            planted = False
            for _ in range(5):
                sproutInfo = self.blueSproutMessageInfo()
                if sproutInfo and "planted" in sproutInfo.get("text", ""):
                    planted = True
                if sproutInfo and sproutInfo.get("rarity"):
                    currentSproutRarity = sproutInfo["rarity"]
                if sproutInfo and "already" in sproutInfo.get("text", "") and "field" in sproutInfo.get("text", ""):
                    self.unmarkSproutBeanUsed()
                    sproutBeansUsedThisGather = max(0, sproutBeansUsedThisGather - 1)
                    currentSproutRarity = previousSproutRarity
                    self.logger.webhook("Sprouts", "A sprout is already in this field; Magic Bean use was not counted. Continuing to collect.", "orange", "screen", route_category="activities")
                    return "already"
                time.sleep(0.4)
            if not planted:
                # Keep the press against the limits even if OCR missed a successful use.
                self.logger.webhook("Sprouts", f"Could not confirm planting from slot {sproutSlot}. Checking for a sprout pop.",
                                    "orange", "screen", route_category="activities")
                return "unconfirmed"
            return "planted"

        if not altMode and fieldSetting.get("plant_sprout", False):
            self.ensure_shift_lock_off("sprouts")
            initialSproutPlantResult = plantSproutBean()
            if initialSproutPlantResult == "unsent":
                self.sproutRetryAt = time.time() + 60
                self.reset()
                return
            if initialSproutPlantResult == "limit":
                self.logger.webhook("", "Sprout bean limit reached before planting", "orange", route_category="activities")
                return
            if initialSproutPlantResult == "gather_limit":
                self.logger.webhook("", "Sprout gather limit reached before planting", "orange", route_category="activities")
                return
        infiniteGather = altMode or bool(fieldSetting.get("infinite_gather", False))
        maxGatherTime = fieldSetting["mins"]*60
        if not (stopWhen or infiniteGather):
            maxGatherTime *= self.tapGatherFactor(maxGatherTime)
        self.stampTap(normalized_field)
        gatherTimeLimit = "Until next task" if stopWhen else "Infinite" if infiniteGather else self.convertSecsToMinsAndSecs(maxGatherTime)
        returnType = "rejoin" if isHiveHubField else fieldSetting["return"]
        pattern_blooms_ai_model = str(self.setdat.get("blooms_ai_model", "Standard"))
        pattern_pine_dupe_detection = str(fieldSetting.get("pine_dupe_detection", "Pixel"))
        aiPatternVariables = self.aiGatherPatternVariables(field, fieldSetting, isSproutGather)
        # The pattern frame is camera-relative: the camera turn above rotates its axes, so a
        # field centre measured before the turn is in the old frame and the off-field check
        # would compare sprinkler detections against the wrong axes. Leave the centre unknown
        # for any turned frame so that check is skipped and the leash stays start-centred (the
        # pre-patch behaviour); a (0,0) centre gives the same leash either way. Unturned
        # gathers keep the check.
        if startingPatternYaw % 8:
            aiPatternVariables["pattern_field_center"] = None
            aiPatternVariables["pattern_field_size"] = turnedFieldSize(
                aiPatternVariables.get("pattern_field_size"), startingPatternYaw
            )
            # the sprinklers too, or a walk to one goes the wrong way
            aiPatternVariables["pattern_sprinkler_spots"] = turnedSpots(
                aiPatternVariables.get("pattern_sprinkler_spots") or [], startingPatternYaw
            )
        # Before the gather timer starts, so inventory time isn't counted as gathering, and before
        # the quest watch opens the menu, since using an item closes it. The Hive Hub has no field
        # to use them in, and a sprout gather has already planted its bean.
        if not (isHiveHubField or isSproutGather):
            self.useQuestItems("gather")
        # monotonic, like the paused time it subtracts, so a clock change can't shorten a gather
        gatherSession = GatherSession(patternRunner, time.monotonic)
        if pattern not in aiPatternLabels:
            #the entry's camera tilt and zoom, undone when the gather ends so returning to hive sees the usual view
            def cameraSteps(key, low, high):
                try:
                    return max(low, min(high, int(fieldSetting.get(key, 0) or 0)))
                except (TypeError, ValueError):
                    return 0
            cameraTilt = self.setCameraPitch(cameraSteps("camera_tilt", -6, 3), 0)
            cameraZoom = cameraSteps("camera_zoom", 0, 5)
            self.setCameraZoom(0, cameraZoom)
            if cameraTilt or cameraZoom:
                def restoreCamera():
                    if is_stopped():
                        return
                    self.setCameraPitch(0, cameraTilt)
                    self.setCameraZoom(cameraZoom, 0)
                gatherSession.add_cleanup(restoreCamera)
        gatherSession.start()
        keepGathering = True
        readyQuestMobs = [] #(mob, field) pairs that ended this gather; fought once back at the hive
        self.died = False
        self.diedGathering = False #set only by the death watch, as fights run from in here set died too
        #time to gather
        gatherNameSpace = {**locals(), **aiPatternVariables, **field_pattern_variables(fieldSetting), **vars(patternEnvironment)}
        if preloadedAIGatherNameSpace is not None:
            preloadedAIGatherNameSpace.update(gatherNameSpace, pattern_ai_warmup_only=False)
            gatherNameSpace = preloadedAIGatherNameSpace
        gatherNameSpace["setPatternYaw"] = setPatternYaw
        # Drop any offset saved by an earlier non-walk gather so a pre-cycle exit cannot reuse it.
        if pattern in aiPatternLabels:
            for stale_state in (getattr(self, f"_{pattern}_state", None), gatherNameSpace.get(f"_{pattern.upper()}_STATE")):
                if isinstance(stale_state, dict):
                    stale_state.pop("gather_end_offset", None)
        if isSproutGather:
            self.set_task_status("collect_sprouts", task="collect", field=field, activity="sprouts")
        else:
            self.set_task_status(f"gather_{field}", task="gather", field=field)

        questMenuKeptOpen = False
        questWatchGiver = questObjective["giver"] if questObjective else None
        questWatchObjective = questObjective["action"] if questObjective else None
        lastQuestProgressCheck = time.time()
        questWatchFailures = 0
        if questObjective and self.setdat.get("quest_progress_watch", False) and not isSproutGather:
            try:
                questMenuKeptOpen = True
                beesmas = questObjective["title"] in BEESMAS_QUESTS
                found = self.findQuest(questWatchGiver, keepQuestMenuOpen=True, logDetection=False, beesmas=beesmas)
                if found is None:
                    found = self.findQuest(questWatchGiver, keepQuestMenuOpen=True, logDetection=False, beesmas=beesmas)
                if found is None:
                    questMenuKeptOpen = False
                    self.questGatherOutcome = "unreadable"
                    self.logger.webhook("Quest progress unreadable", f"Deferring {questWatchGiver.title()} until the next pass.",
                                        "orange", route_category="quests")
                    keepGathering = False
                else:
                    observed = next((obj for obj in (self.questObservations.get(questWatchGiver) or [])
                                     if obj["id"] == questObjective["id"]), None)
                    if observed and observed["status"] == "complete":
                        self.questGatherOutcome = "complete"
                        keepGathering = False
                    self.moveMouseToDefault()
            except InterruptRequested as interrupt:
                with interrupt_cleanup(interrupt, self.skipTask):
                    try:
                        self.closeQuestMenu()
                    finally:
                        gatherSession.finish(gatherNameSpace)
                raise
            except Exception:
                terminal.exception("Could not start watching the quest")
                self.questGatherOutcome = "unreadable"
                keepGathering = False

        # A badge gather can keep the badge panel open and end when its tier is ready or changes.
        badgeMenuKeptOpen = False
        badgeWatchTier = None
        badgeWatchFailures = 0
        lastBadgeCheck = time.time()
        if badgeName and self.setdat.get("badge_progress_watch", False) and not isSproutGather:
            try:
                badgeInfo = self.findBadge(badgeName, keepBadgeMenuOpen=True, logDetection=False)
                if badgeInfo and badgeInfo["status"] != "not_found":
                    badgeMenuKeptOpen = True
                    badgeWatchTier = badgeInfo["tier"]
                    if badgeInfo["status"] in ("claimable", "done"):
                        keepGathering = False
                    self.moveMouseToDefault()
                else:
                    self.closeQuestMenu()
            except InterruptRequested as interrupt:
                with interrupt_cleanup(interrupt, self.skipTask):
                    try:
                        self.closeQuestMenu()
                    finally:
                        gatherSession.finish(gatherNameSpace)
                raise
            except Exception:
                terminal.exception("Could not start watching the badge")
                self.closeQuestMenu()

        self.robloxWindow.questMenuVisibleForAI = questMenuKeptOpen or badgeMenuKeptOpen

        gooSlot = self.gumdropSlot() if fieldSetting.get("goo", False) else 0
        useGoo = bool(gooSlot)
        if fieldSetting.get("goo", False) and not useGoo and not self.gumdropsMissingLogged:
            self.gumdropsMissingLogged = True
            self.logger.webhook("", "Gathering without goo: could not tell which hotbar slot has Gumdrops. Pick the Gumdrop Slot in the settings, even if the right one already shows", "orange", "screen", route_category="gathering")
        lastGooTime = 0  # Track when goo was last used
        gooTimerActive = True  # Flag to control goo timer thread
        honeyWreathReturnEnabled = shouldUseHoneyWreathReturn()
        honeyWreathPending = False
        honeyWreathWaitLogged = False
        inactiveHoneyResetEnabled = bool(self.setdat.get("inactive_honey_reset", False)) and not isHiveHubField
        inactiveHoneyTimerActive = True
        inactiveHoneyEvent = threading.Event()

        # Add goo status to webhook message
        gooStatus = " - Goo Enabled" if useGoo else ""
        backpackLimitLabel = "Ignored" if infiniteGather else f"{fieldSetting['backpack']}%"
        getattr(self, "noteWork", lambda _name: None)("gather") #the task rules count the run from here
        if isSproutGather:
            self.logger.webhook("Sprouts", f"Collecting drops in {field.title()} with AI Gathering", "light green", route_category="activities")
        else:
            self.logger.webhook(f"Gathering: {field.title()}", f"Limit: {gatherTimeLimit} - {fieldSetting['shape']} - Backpack: {backpackLimitLabel}{gooStatus}", "light green", route_category="gathering")

        # Quest defaults and overrides are already resolved in fieldSetting.
        def isGatherPaused():
            return self.run is not None and self.run.value == 6

        def gooTimerThread():
            nonlocal lastGooTime
            gooInterval = int(fieldSetting.get("goo_interval", 3))
            while gooTimerActive:
                currentTime = time.time()
                if not is_stopped() and not isGatherPaused() and (currentTime - lastGooTime) >= gooInterval \
                        and hotbar_limit.press(self.setdat, gooSlot, lambda: self.keyboard.press(str(gooSlot))):
                    time.sleep(0.05)
                    lastGooTime = currentTime
                time.sleep(0.5)

        def inactiveHoneyTimerThread():
            #stop once no honey has been made for the Inactive Honey Timeout (seconds) with room left in the bag
            inactive = HeldCondition(self.setdat.get("inactive_honey_timeout", 30))
            #a full bag doesn't end an infinite gather, so one that makes no honey is most likely off the field. It gets
            #longer, because the pollen can be waiting for the next instant conversion
            stuckFull = HeldCondition(max(inactive.seconds, FULL_BAG_STUCK_SECONDS) if inactive.seconds > 0 else 0)
            while inactiveHoneyTimerActive:
                try:
                    if self.isInactiveHoneyResetPaused():
                        inactive.update(False, time.time())
                        stuckFull.update(False, time.time())
                        time.sleep(1)
                        continue
                    hasRoom = self.getBackpack() < fieldSetting["backpack"]
                    stalled = (hasRoom or (infiniteGather and not altMode)) and not self.isActiveHoney()
                    isInactive = inactive.update(stalled and hasRoom, time.time())
                    if stuckFull.update(stalled, time.time()) or isInactive:
                        inactiveHoneyEvent.set()
                        return
                except Exception:
                    inactive.update(False, time.time())
                    stuckFull.update(False, time.time())
                time.sleep(1)

        def deathWatchThread():
            #a death puts the character back at the hive, where the held click can open a bee's window
            while not gatherStopped and not is_stopped():
                time.sleep(1)
                try:
                    if gatherStopped or isGatherPaused() or not self.blueTextImageSearch("died"):
                        continue
                    time.sleep(0.5)
                    #twice in a row, so one close match of other blue text doesn't end the gather
                    if not self.blueTextImageSearch("died"):
                        continue
                    with self._gatherInputLock:
                        if gatherStopped or isGatherPaused():
                            continue
                        quickDeath = getGatherTime() <= QUICK_DEATH_SECONDS
                        self.died = self.diedGathering = True
                        mouse.mouseUp()
                    #recorded here, so nothing that ends the gather afterwards can lose it
                    if quickDeath:
                        self.noteDeadlyField(normalized_field)
                    return
                except Exception:
                    terminal.exception("Could not look for a death")

        mouse.moveBy(10,5)
        self.keyboard.releaseMovement()

        def getGatherTime():
            return gatherSession.elapsed()

        liveGatherReport = None
        if self.liveGatherReportEnabled() and not isSproutGather:
            liveGatherReport = self.createLiveGatherReport()
            liveGatherReport.start(field, gatherTimeLimit, getGatherTime, isGatherPaused)
            gatherSession.add_cleanup(liveGatherReport.stop)

        liveQuestProgressReport = None
        if questMenuKeptOpen and self.liveQuestProgressReportEnabled():
            liveQuestProgressReport = self.createLiveQuestProgressReport()
            liveQuestProgressReport.start(
                questWatchGiver,
                questWatchObjective,
                getGatherTime,
                isGatherPaused,
                activity="Quest Progress",
            )
            gatherSession.add_cleanup(liveQuestProgressReport.stop)
        
        if badgeMenuKeptOpen and self.liveGatherReportEnabled():
            liveBadgeProgressReport = self.createLiveBadgeProgressReport()
            liveBadgeProgressReport.start(badgeName, badgeWatchTier, getGatherTime, isGatherPaused, activity="Badge Progress")
            gatherSession.add_cleanup(liveBadgeProgressReport.stop)

        #a gather that ignores the backpack limit ends once the bag has stayed full this long (0 never ends it)
        fullBag = HeldCondition(0 if altMode or isHiveHubField else self.setdat.get("full_bag_timeout", 0))
        #one misread can show a full bag, so a gather can wait for it to stay at the limit
        bagAtLimit = HeldCondition(self.setdat.get("full_bag_wait", 0))

        def isBagAtLimit():
            atLimit = self.getBackpack() >= fieldSetting["backpack"]
            held = bagAtLimit.update(atLimit, getGatherTime())
            return held or (atLimit and bagAtLimit.seconds <= 0)
        endedForBalloon = False
        endedForFullBag = False
        gatherStopped = False
        self._gatherLostRoblox = False
        #the virtual display keeps Roblox apart from the windows you use, so nothing can get in front of it
        focusWatcher = None
        if self.setdat.get("pause_when_unfocused", False) and self.run is not None and not virtual_display.active():
            try:
                focusPauseLimit = max(0.0, float(self.setdat.get("pause_when_unfocused_limit", 10) or 0))
            except (TypeError, ValueError):
                focusPauseLimit = 10.0
            focusWatcher = FocusPauseWatcher(self.run, focusPauseLimit,
                lambda text: self.logger.webhook("Gathering", text, "orange", route_category="gathering"))
        def stopGather():
            nonlocal gooTimerActive, inactiveHoneyTimerActive, questMenuKeptOpen, badgeMenuKeptOpen, gatherStopped
            if gatherStopped:
                return
            gatherStopped = True
            if focusWatcher:
                focusWatcher.stop() #first, so a pause it made has ended before the input state is put back
            gooTimerActive = False  # Stop the goo timer thread
            inactiveHoneyTimerActive = False
            try:
                # Inventory can be paused while holding its interaction lock. Only
                # serialize input state here, never wait for the inventory operation.
                with self._gatherInputLock:
                    self.isGathering = False
                    # An inventory timer can leave the gather click held when the loop exits before its next pair.
                    mouse.mouseUp()
                    if isGatherPaused():
                        return
                    if self._gatherShiftLockEnabled:
                        self.disableShiftLock()
                        self._gatherShiftLockEnabled = False
                if questMenuKeptOpen or badgeMenuKeptOpen:
                    self.closeQuestMenu()
                    questMenuKeptOpen = badgeMenuKeptOpen = False
                self.moveMouseToDefault()
            finally:
                self.robloxWindow.questMenuVisibleForAI = False
                try:
                    self.clear_task_status()
                finally:
                    gatherSession.finish(gatherNameSpace)

        try:
            synced = self.waitForPatternSync(normalized_field)
        except InterruptRequested as interrupt:
            with interrupt_cleanup(interrupt, self.skipTask):
                stopGather()
            raise
        if not synced:
            stopGather()
            return
        try:
            if useGoo:
                gooThread = threading.Thread(target=gooTimerThread, daemon=True)
                gooThread.start()
            if inactiveHoneyResetEnabled:
                inactiveHoneyThread = threading.Thread(target=inactiveHoneyTimerThread, daemon=True)
                inactiveHoneyThread.start()
            if not self.acquireInventoryForGather():
                stopGather()
                return
            try:
                with self._gatherInputLock:
                    if fieldSetting["shift_lock"] != self._gatherShiftLockEnabled:
                        if fieldSetting["shift_lock"]:
                            self.enableShiftLock()
                        else:
                            self.releaseShiftLock()
                        self._gatherShiftLockEnabled = bool(fieldSetting["shift_lock"])
                    self.isGathering = True
            finally:
                self._inventoryInteractionLock.release()
            clickWarned = False
            if focusWatcher:
                focusWatcher.start()
            threading.Thread(target=deathWatchThread, daemon=True).start()
            while keepGathering:
                if self.checkPauseAndWait():
                    # Stop was requested while paused
                    stopGather()
                    return
            
                self.raiseIfInterrupted()

                # Tap a Stump star in place before the cooldown check, so the star can't end a gather in Stump
                if normalized_field == "stump" and self.stumpTapDue() and self.stampTap(normalized_field):
                    self.useHotbar(tapping=True)

                if not isHiveHubField:
                    self.useInventoryTimers()

                if self._gatherLostRoblox and not is_stopped():
                    if self.diedGathering:
                        break
                    self._gatherShiftLockEnabled = False  # not known anymore, so it is looked at instead
                    stopGather()
                    self.logger.webhook("Gathering: interrupted", "Roblox was not in front", "orange")
                    self.ensure_shift_lock_off("gathering")
                    self.reset()
                    return

                if stopWhen and stopWhen():
                    keepGathering = False
                    self.logger.webhook("Cooldown gathering finished", "A task is ready or settings changed. Returning to the task queue.",
                                        "light blue", route_category="gathering")
                    break

                if is_field_alt(self.setdat):
                    leaveReason = field_alt_leave_reason(settingsManager.loadSettings(), normalized_field, gatherCalledAt, time.time())
                    if leaveReason:
                        keepGathering = False
                        self.logger.webhook("Gathering: Ended", leaveReason, "light green", route_category="gathering")
                        break

                patternStartTime = time.time()
                # wait for any inventory interaction to finish before clicking again
                if not self.acquireInventoryForGather():
                    stopGather()
                    return
                try:
                    if self._gatherLostRoblox:
                        continue
                    # between patterns nothing is walking, and holding the lock keeps the inventory shut
                    getattr(self, "servePlayerList", lambda: None)()
                    held = self.died or self.holdGatherClick()
                finally:
                    self._inventoryInteractionLock.release()
                if not held and not clickWarned:
                    clickWarned = True
                    self.logger.webhook("Gathering", "Could not hold the mouse button in the game, so this gather may not collect pollen.",
                                        "red", "screen", route_category="gathering")

                try:
                    try:
                        if not self.died:
                            pattern = gatherSession.run_cycle(gatherNameSpace, owner=self)
                    except Exception:
                        # The handler around the whole gather stops the rest of it.
                        self.keyboard.releaseMovement()
                        raise

                    # A Stump star that showed up during the pattern is tapped here, before any check can end the gather for it
                    if normalized_field == "stump" and self.stumpTapDue() and self.stampTap(normalized_field):
                        self.useHotbar(tapping=True)

                    #field drift compensation — AI patterns already manage sprinkler
                    # anchoring / idle patrol themselves, so skip the post-cycle nudge
                    # that would fight a continuous square walk around the sprinkler.
                    if fieldSetting["field_drift_compensation"] and pattern not in aiPatternLabels and not self.died:
                        self.fieldDriftCompensation.run(startLocationDimensions.get(normalized_field))

                    #cycle ends
                    mouse.mouseUp()
                finally:
                    if not isSproutGather:
                        self.hourlyReport.addHourlyStat("gathering_time", time.time()-patternStartTime)
                gatherTime = self.convertSecsToMinsAndSecs(getGatherTime())

                if badgeMenuKeptOpen and quest_check_due(self.setdat, time.time() - lastBadgeCheck):
                    lastBadgeCheck = time.time()
                    try:
                        badgeInfo = self.findBadge(badgeName, badgeScreens=[self.captureBadgeWatchScreen()], logDetection=False)
                        if badgeInfo["status"] in ("claimable", "done") or (
                                badgeInfo["tier"] and badgeWatchTier and badgeInfo["tier"] != badgeWatchTier):
                            self.logger.webhook("Badge tier ready", badgeInfo["display_name"], "light green", route_category="badges")
                            keepGathering = False
                            continue
                        # Something else (a Glitter inventory search) can cover the panel. Stop watching and
                        # let the gather's own limit end it; the rescan afterwards reads the badge.
                        badgeWatchFailures = badgeWatchFailures + 1 if badgeInfo["status"] == "not_found" else 0
                        if badgeWatchFailures >= 3:
                            badgeMenuKeptOpen = False
                            self.robloxWindow.questMenuVisibleForAI = questMenuKeptOpen
                    except InterruptRequested:
                        raise
                    except Exception:
                        terminal.exception("Could not check the badge")

                if questMenuKeptOpen and quest_check_due(self.setdat, time.time() - lastQuestProgressCheck):
                    lastQuestProgressCheck = time.time()
                    try:
                        objectiveStatus = self.readWatchedQuestObjective(questObjective)
                        if objectiveStatus == "unknown":
                            objectiveStatus = self.readWatchedQuestObjective(questObjective, reposition=True)
                        if objectiveStatus == "complete":
                            self.questGatherOutcome = "complete"
                            self.logger.webhook("Quest objective complete",
                                f"{questWatchGiver.title()}: {questWatchObjective.replace('_', ' ')}",
                                "light green", route_category="quests")
                            keepGathering = False
                            continue
                        questWatchFailures = questWatchFailures + 1 if objectiveStatus == "unknown" else 0
                    except InterruptRequested:
                        raise
                    except Exception:
                        questWatchFailures += 1
                        terminal.exception("Could not check the quest")
                    if questWatchFailures >= 3:
                        self.questGatherOutcome = "unreadable"
                        self.logger.webhook("Quest progress unreadable",
                            f"Deferring {questWatchGiver.title()}: {questWatchObjective.replace('_', ' ')} until the next pass.",
                            "orange", route_category="quests")
                        keepGathering = False
                        continue

                #a death goes before the other reasons to end the gather, and is handled after the loop
                if self.diedGathering:
                    break
                if self._gatherLostRoblox:
                    continue

                if inactiveHoneyEvent.is_set():
                    stopGather()
                    self.logger.webhook("Gathering: interrupted", "Inactive Honey Reset (Beta)", "orange", "screen")
                    self.reset()
                    return
                elif not altMode and fieldSetting.get("plant_sprout", False):
                    sproutGatherLimitReached = sproutBeansUsedThisGather >= sproutGatherBeanLimit
                    sproutSessionLimitReached = self.sproutBeansUsed >= self._sproutBeanLimit()
                    if sproutFinalLootStart is None and not sproutGatherLimitReached and not sproutSessionLimitReached:
                        sproutInfo = self.blueSproutMessageInfo()
                        if sproutInfo:
                            if sproutInfo.get("rarity"):
                                currentSproutRarity = sproutInfo["rarity"]
                            if self.isSproutCompletionMessage(sproutInfo.get("text", "")):
                                sproutCompletionMessageSeen = True
                        # blueSproutMessageInfo() read this tick's blue text already, and it is None
                        # exactly when that text has no "sprout" in it, so a second capture would
                        # only report the same frame.
                        if sproutCompletionMessageSeen and sproutInfo is None:
                            self.logger.webhook("Sprouts", f"Detected sprout pop message; planting next sprout ({self.sproutBeansUsed + 1}/{self._sproutBeanLimit()}).", "light blue", "screen", route_category="activities")
                            plantSproutBean()
                        else:
                            fallbackSeconds = self.sproutReplantFallbackSeconds(currentSproutRarity)
                            if time.time() - lastSproutPlantAttempt >= fallbackSeconds:
                                rarityLabel = currentSproutRarity.title() if currentSproutRarity else "unknown"
                                self.logger.webhook("Sprouts", f"No sprout pop message detected for {fallbackSeconds} seconds ({rarityLabel}); trying next sprout ({self.sproutBeansUsed + 1}/{self._sproutBeanLimit()}).", "light blue", "screen", route_category="activities")
                                plantSproutBean()
                    sproutGatherLimitReached = sproutBeansUsedThisGather >= sproutGatherBeanLimit
                    sproutSessionLimitReached = self.sproutBeansUsed >= self._sproutBeanLimit()
                    if sproutFinalLootStart is None and (sproutSessionLimitReached or sproutGatherLimitReached or sproutSlotUsedUp):
                        sproutFinalLootStart = time.time()
                        if not sproutLimitLogged:
                            if sproutSessionLimitReached:
                                self.logSproutBeanLimitReached(f"Sprout session limit reached. Collecting remaining drops for {sproutFinalLootSeconds} seconds before resetting.")
                            elif sproutSlotUsedUp:
                                self.logger.webhook("Sprouts", f"The Magic Bean slot is at its daily limit. Collecting remaining drops for {sproutFinalLootSeconds} seconds before moving on.", "light blue", "screen", route_category="activities")
                            else:
                                self.logger.webhook("Sprouts", f"Sprout gather limit reached ({sproutBeansUsedThisGather}/{sproutGatherBeanLimit}). Collecting remaining drops for {sproutFinalLootSeconds} seconds before moving on.", "light blue", "screen", route_category="activities")
                            sproutLimitLogged = True
                    if sproutFinalLootStart is not None and time.time() - sproutFinalLootStart >= sproutFinalLootSeconds:
                        stopGather()
                        self.logger.webhook("Sprouts", "Final sprout loot collection finished. Resetting to hive.", "light green", route_category="activities")
                        self.reset()
                        return
                elif not altMode and self.setdat.get("macro_mode") != "resources" and self.setdat["Auto_Field_Boost"] and not self.AFBLIMIT and self.canAFBInterruptGather():
                    stopGather()
                    self.AFB(gatherInterrupt=True)
                    return
                #check for gather interrupts
                elif self.stingerHuntDue():
                    #rely on task function in main to execute the stinger hunt
                    stopGather()
                    self.logger.webhook("Gathering: interrupted","Stinger Hunt","orange")
                    self.reset(convert=False)
                    break
                elif (
                    self.setdat.get("macro_mode", "normal") not in ("quest", "alt", "boost")
                    and self.setdat["mondo_buff"]
                    and self.hasMondoRespawned()
                    and self.setdat["mondo_buff_interrupt_gathering"]
                ):
                    stopGather()
                    self.logger.webhook("Gathering: interrupted","Mondo Buff","orange")
                    self.reset(convert=False)
                    self.collectMondoBuff(mayStay=True)
                    break
                elif normalized_field != "stump" and self.stumpTapDue():
                    #rely on the post-task check in main to do the tap
                    stopGather()
                    self.logger.webhook("Gathering: interrupted", "Stump Tap", "orange")
                    self.reset(convert=False)
                    break
                elif (
                    self.setdat.get("macro_mode", "normal") not in ("quest", "alt", "boost")
                    and self.setdat["sticker_stack"]
                    and self.setdat.get("sticker_stack_interrupt_gathering", False)
                    and self.hasStickerStackRespawned()
                    and not getattr(self, "taskHeld", lambda _id: False)("collect_sticker_stack")
                ):
                    stopGather()
                    self.logger.webhook("Gathering: interrupted", "Sticker Stack", "orange")
                    self.reset(convert=False)
                    self.collect("sticker_stack")
                    getattr(self, "noteTaskRun", lambda _id: None)("collect_sticker_stack")
                    break
                elif not altMode:
                    questMobsByGiver = getattr(self, "questGatherInterruptMobs", {})
                    questMobs = {
                        mob
                        for questGiver, mobs in questMobsByGiver.items()
                        if self.setdat.get(f"{questGiver.replace(' ', '_')}_quest_gather_interrupt", False)
                        for mob in mobs
                    }
                    respawnedQuestMobs = [
                        (mob, mobField)
                        for mob in questMobs
                        for mobField in regularMobTypesInFields
                        if mob in regularMobTypesInFields[mobField] and self.hasMobRespawned(mob, mobField)
                    ]
                    # A death resets first, and the mobs are fought after that
                    if respawnedQuestMobs and not self.died:
                        mobNames = ", ".join(sorted({mob.replace("_", " ").title() for mob, _ in respawnedQuestMobs}))
                        self.logger.webhook("Gathering: interrupted", f"Quest mobs ready: {mobNames} - Return: {returnType.title()}", "orange")
                        readyQuestMobs = respawnedQuestMobs
                        keepGathering = False
                        break
                if (
                    self.setdat.get("macro_mode", "normal") not in ("quest", "alt", "boost")
                    and not isSproutGather
                    and self.isBalloonEveryDue()
                ):
                    # the balloon timer is due, so head back and let convert() refresh it
                    self.logger.webhook("Gathering: Ended", f"Time: {gatherTime} - Balloon Due - Return: {returnType.title()}", "light green", "screen", route_category="gathering")
                    endedForBalloon = True
                    keepGathering = False
                elif not infiniteGather and not stopWhen and getGatherTime() > maxGatherTime:
                    if honeyWreathReturnEnabled and isHoneyWreathReady():
                        backpackFull = isBagAtLimit()
                        # A slow or misread bag may never fill, so wait one more time limit at most and claim anyway
                        if backpackFull or getGatherTime() > maxGatherTime * 2:
                            self.logger.webhook(
                                "Gathering: Ended",
                                f"Time: {gatherTime} - Time Limit - Backpack {'Full' if backpackFull else 'Not Full'} - Return: Honey Wreath",
                                "light green",
                                "screen"
                            )
                            honeyWreathPending = True
                            keepGathering = False
                        elif not honeyWreathWaitLogged:
                            self.logger.webhook(
                                "Gathering: Extended",
                                "Time limit reached. Waiting for backpack to fill before claiming Honey Wreath",
                                "light green",
                                "screen"
                            )
                            honeyWreathWaitLogged = True
                    else:
                        self.logger.webhook("Gathering: Ended", f"Time: {gatherTime} - Time Limit - Return: {returnType.title()}", "light green", "screen", route_category="gathering")
                        keepGathering = False
                #check backpack
                elif isHiveHubField or infiniteGather:
                    if fullBag.seconds > 0 and fullBag.update(self.getBackpack() >= 100, getGatherTime()):
                        self.logger.webhook("Gathering: Ended", f"Time: {gatherTime} - Full Bag Timeout - Return: {returnType.title()}", "light green", "screen", route_category="gathering")
                        endedForFullBag = True
                        keepGathering = False
                    continue
                else:
                    if isBagAtLimit():
                        if honeyWreathReturnEnabled and isHoneyWreathReady():
                            self.logger.webhook(
                                "Gathering: Ended",
                                f"Time: {gatherTime} - Backpack Full - Return: Honey Wreath",
                                "light green",
                                "screen"
                            )
                            honeyWreathPending = True
                            keepGathering = False
                        else:
                            self.logger.webhook("Gathering: Ended", f"Time: {gatherTime} - Backpack - Return: {returnType.title()}", "light green", "screen", route_category="gathering")
                            keepGathering = False
        except BaseException as error:
            # whatever raised, stop the gather's threads and reports before leaving
            with interrupt_cleanup(error, self.skipTask):
                mouse.mouseUp()
                stopGather()
            raise

        #however the loop ended, a death comes first. Stop still wins
        if self.diedGathering:
            stopGather()
            if not is_stopped():
                self.notePlayerDied()
                self.logger.webhook("","Player died", "red","screen", ping_category="ping_character_deaths")
                time.sleep(0.4)
                self.reset()
            return

        #gathering was interrupted
        if keepGathering:
            return
        else:
            stopGather()
            #a due balloon or ready quest mobs cut the gather short, and the Honey Wreath turns the pollen into honey away from the hive
            if not (endedForBalloon or readyQuestMobs or honeyWreathPending):
                self.finishedPattern = patternRunner.active_pattern
                self.finishedAt = time.time()

        def walkToHive(convertAtHive=True, returnToSprinkler=True, stopAtCenter=False):
            """stopAtCenter ends at the field's center facing north, or returns False when the way there isn't known."""
            if is_stopped():
                return False
            if returnToSprinkler and pattern in aiPatternLabels:
                runtime = getattr(self, f"_{pattern}_state", None)
                if not isinstance(runtime, dict):
                    runtime = gatherNameSpace.get(f"_{pattern.upper()}_STATE")
                if isinstance(runtime, dict):
                    keys = (gatherNameSpace["tcfbkey"], gatherNameSpace["afcfbkey"],
                            gatherNameSpace["tclrkey"], gatherNameSpace["afclrkey"])
                    # Vision uses physical axes, not inverted commands. Turned gathers with spread spots stay put too.
                    # Fuzzy AI can also recalibrate from the model without recording a passive anchor.
                    turned = fieldSetting["turn"] in ("left", "right") and fieldSetting["turn_times"] % 8 != 0
                    if runtime.get("sprinkler_session") is not None and (
                        keys != ("w", "s", "a", "d")
                        or (turned and any(x or y for x, y in runtime.get("sprinkler_spots") or []))
                    ):
                        if stopAtCenter:
                            return False
                        runtime.pop("gather_end_offset", None)
                    else:
                        import modules.misc.ai_gather_common as ai_gather_common
                        if stopAtCenter and not ai_gather_common.can_return_to_sprinkler(runtime):
                            return False
                        ai_gather_common.return_to_sprinkler(runtime, self.keyboard, *keys, is_stopped=is_stopped)
                    if is_stopped():
                        return False
                elif stopAtCenter:
                    return False
            #face correct direction (towards hive), undoing the pattern's own turn first
            for _ in range(abs(patternYawTurn)):
                self.keyboard.press("," if patternYawTurn > 0 else ".")
            if fieldSetting["turn"] == "left":
                for _ in range(fieldSetting["turn_times"]):
                    self.keyboard.press(".")
            elif fieldSetting["turn"] == "right":
                for _ in range(fieldSetting["turn_times"]):
                    self.keyboard.press(",")
            if stopAtCenter:
                if not self.walkTiles(-self.gatherStartTiles[0], -self.gatherStartTiles[1]):
                    return False
                self.faceDirection(normalized_field, "north")
                return not is_stopped()
            self.faceDirection(field, "south")
            #start walk
            self.canDetectNight = False
            try:
                try:
                    self.set_task_status("travelling_hive", activity="travelling", field="hive")
                except Exception:
                    pass
                self.logger.webhook("",f"Walking back to hive: {field.title()}", "light blue")
                fastReturn = self.setdat.get("fast_return_paths", False) or (field == "pine tree" and self.setdat.get("pine_tree_fast_return", False))
                if field in ("bamboo", "blue flower"):
                    fastReturn = self.setdat.get("blue_hq_return", False) # the HQ's door needs 4 types of blue bees
                elif field == "dandelion":
                    fastReturn = False # its shorter walk misses the hives, and updates can leave the old file behind
                fastReturn = fastReturn and os.path.isfile(f"../paths/field_to_hive_fast/{field}.py")
                route = f"field_to_hive{'_fast' if fastReturn else ''}/{field}"
                walkCheck = self.newWalkCheck(route)
                with walkCheck or contextlib.nullcontext():
                    pathResult = self.runPath(route)
            except WalkBlocked as blocked:
                self.walkBlocked(blocked, "the hive")
                # The reset empties the backpack, so wait on the balloon like when the hive can't be found.
                self.hiveRecovered = self.reset(forced_convert_balloon=convertAtHive)
                return False
            finally:
                self.canDetectNight = True
            if pathResult is False or is_stopped():
                return False
            #where the route ended, saved if the hive isn't found from here so the route can be corrected
            try:
                window = self.robloxWindow
                walkEnd = mssScreenshot(window.mx, window.my, window.mw, window.mh, hide_notifications=True)
            except Exception:
                walkEnd = None

            seenHive = False
            def seesHive():
                nonlocal seenHive
                seenHive = bool(self.isBesideEImage("makehoney"))
                return seenHive

            #find hive and convert
            #a Pause or Stop can arrive while the screen is read, so deal with both before pressing a key
            if self.checkPauseAndWait() or is_stopped():
                return False
            try:
                self.keyboard.keyDown("a")
                st = time.time()
                while time.time()-st < 10:
                    pausedBefore = paused_seconds()
                    checkStart = time.time()
                    if self.checkPauseAndWait():
                        return False
                    wasPaused = paused_seconds() > pausedBefore
                    if wasPaused:
                        st += time.time() - checkStart
                    if seesHive():
                        break
                    if time.time() - st >= 10:
                        break
                    if wasPaused:
                        if is_stopped():
                            break
                        self.keyboard.keyDown("a")
            finally:
                self.keyboard.keyUp("a")
            #in case we overrun
            time.sleep(0.4)
            if is_stopped():
                return False
            backTowardsHive = "d" #the way to nudge after overrunning
            atHive = self.isBesideEImage("makehoney")
            #a prompt that was seen and overrun is nudged back to below, so only sweep on when there was none
            missed = not (seenHive or atHive)
            if missed:
                if self.checkPauseAndWait() or is_stopped():
                    return False
                if walkEnd:
                    try:
                        walkEnd.save(settingsManager.getUserDataPath(f"missed_walk_home_{field}.png"))
                    except Exception:
                        terminal.exception("Could not save where the walk home ended")
                self.logger.webhook("", "No hive to the left, sweeping back to the right", "orange", "screen")
            walkEnd = None #a full screen image, so not held through the conversion
            if missed:
                if self.checkPauseAndWait() or is_stopped():
                    return False
                # The return can land on the path in front of the pads. Sweeping back
                # along that same line misses every prompt a second time.
                self.keyboard.tileWalk("w", 1.7)
                if self.checkPauseAndWait() or is_stopped():
                    return False
                try:
                    self.keyboard.keyDown("d")
                    #the width of the six hive slots: enough from anywhere along them, or one slot short of the first
                    #the walk itself doesn't look for a Skip or Reset, so ask on each tick like the sweep left does
                    self.keyboard.tileWait(6 * self.hiveSlotTiles, until=lambda: self.raiseIfInterrupted() or seesHive())
                finally:
                    self.keyboard.keyUp("d")
                time.sleep(0.4)
                if is_stopped():
                    return False
                backTowardsHive = "a"
                atHive = self.isBesideEImage("makehoney")
            if atHive:
                if walkCheck:
                    walkCheck.arrived()
                if is_stopped():
                    return False
                if not convertAtHive:
                    self.noteHiveSeen()
                    return True
            elif not convertAtHive:
                if is_stopped():
                    return False
                self.logger.webhook("","Can't find hive, resetting", "orange", "screen")
                self.hiveRecovered = self.reset()
                return False

            for _ in range(7):
                if is_stopped():
                    return False
                converted = self.convert(forced_convert_balloon=(str(self.setdat.get("convert_balloon","")).lower().replace(" ","_")=="every_gather"))
                if is_stopped():
                    return False
                if converted:
                    return True
                self.keyboard.walk(backTowardsHive,0.1)
                time.sleep(0.2) #add a delay so that the E can popup
            if is_stopped():
                return False
            # If configured, attempt to use a whirligig before resetting
            if fieldSetting.get("use_whirlwig_fallback", False):
                self.logger.webhook("","Can't find hive, attempting whirligig fallback", "orange", "screen")
                self.useItem("whirligig")
                time.sleep(1)
                if is_stopped():
                    return False
                converted = self.convert(forced_convert_balloon=(str(self.setdat.get("convert_balloon","")).lower().replace(" ","_")=="every_gather"))
                if is_stopped():
                    return False
                if not converted:
                    self.logger.webhook("","Whirligig fallback failed, resetting", "orange", "screen")
                    self.hiveRecovered = self.reset(forced_convert_balloon=True)
                else:
                    # whirligig succeeded — perform non-converting reset behavior
                    self.hiveRecovered = self.reset(convert=False)
            else:
                self.logger.webhook("","Can't find hive, resetting", "orange", "screen")
                # The reset empties the backpack, so wait on the balloon instead of leaving at once.
                self.hiveRecovered = self.reset(forced_convert_balloon=True)
            return False

        #balloon conversions that convert() decides on its own (every gather, blessing, timer) are never skipped
        balloonSetting = str(self.setdat.get("convert_balloon", "")).lower().replace(" ", "_")
        def balloonNeedsHive():
            return balloonSetting in ("every_gather", "balloon_blessing") or endedForBalloon or self.isBalloonEveryDue()

        def stayForNextField():
            """True once the player is ready to walk to the next gather's field instead of going home."""
            if (nextField is None or not self.setdat.get("walk_between_fields", False) or is_stopped()
                    or self.gatherStartTiles is None or readyQuestMobs or honeyWreathPending or endedForFullBag
                    or isHiveHubField or isSproutGather or balloonNeedsHive() or self.walksInARow >= MAX_WALKS_IN_A_ROW):
                return False
            backpack = self.backpackTwice()
            #a nearly empty backpack reads as 0, as in canWalkOn()
            if backpack > WALK_ON_MAX_BACKPACK:
                return False
            #without a maximum every gather converts, which this setting is there to skip
            if self._walkOnConversionDue(backpack):
                return False
            following = nextField()
            if paused_seconds() != pausedAtArrival or self.diedAwayFromHive(): #the player may have been moved
                return False
            endedAt = self.location
            self.stayAt(f"center {normalized_field}")
            if (following and not is_stopped() and self.fieldWalk(following.replace("_", " ")) is not None
                    and walkToHive(stopAtCenter=True)):
                self.logger.webhook("", f"Backpack at {backpack}%, going on to {following.title()} without converting", "light blue")
                return True
            self.location = endedAt
            return False

        def goHome():
            """True once back at the hive."""
            actualReturnType = returnType
            if not (is_stopped() or isHiveHubField or endedForFullBag or honeyWreathPending) and returnType != "reset" and fieldSetting.get("low_backpack_reset", False):
                try:
                    lowBagPercentage = fieldSetting.get("low_backpack_reset_percentage", 10)
                    lowBagPercentage = min(100, max(int(lowBagPercentage), 0))
                except:
                    lowBagPercentage = 10
                bag = self.getBackpack()
                if not bag: #an almost empty bag and a failed read both give 0
                    time.sleep(0.3)
                    bag = self.getBackpack()
                if bag < lowBagPercentage:
                    self.logger.webhook("", f"Backpack at {bag}%, below {lowBagPercentage}%. Resetting instead of using Return Method", "light blue")
                    actualReturnType = "reset"
            #the conversion rules can send a gather that isn't full enough back to the hive without converting
            balloonDecides = balloonNeedsHive()
            if not (is_stopped() or honeyWreathPending or balloonDecides or endedForFullBag or isHiveHubField or isSproutGather):
                minutesSinceConvert = (time.time() - self.lastConvertTime) / 60
                due = convert_due(self.setdat, self.getBackpack(), minutesSinceConvert)
                if not due:
                    # an unreadable backpack reads as 0, so read it once more before skipping the conversion
                    time.sleep(0.3)
                    due = convert_due(self.setdat, self.getBackpack(), minutesSinceConvert)
                if not due:
                    self.logger.webhook("", "Conversion not due yet, returning without converting", "light blue")
                    if actualReturnType == "walk":
                        #walking keeps the pollen for the next conversion; if the hive isn't found it resets itself
                        if walkToHive(convertAtHive=False):
                            self.location = "spawn"
                            self.clear_task_status()
                            return True
                        return False
                    return self.reset(convert=False)

            if honeyWreathPending:
                if walkToHive(convertAtHive=False):
                    self.logger.webhook("", "Claiming Honey Wreath before converting", "dark brown", "screen")
                    # Already at the hive. Without this the trip resets first, which empties the backpack.
                    self.location = "spawn"
                    self.collect("wreath")
                    getattr(self, "noteTaskRun", lambda _id: None)("collect_wreath")
                    return self.reset(convert=True, forced_convert_balloon=balloonSetting == "every_gather")
                return False

            if actualReturnType == "reset":
                return self.reset(forced_convert_balloon=balloonSetting == "every_gather")
            elif actualReturnType == "rejoin":
                return self.rejoin(placeId=MAIN_GAME_PLACE_ID, claimHive=True, forced_convert_balloon=balloonSetting == "every_gather")
            elif actualReturnType == "whirligig":
                whirligigUsed = self.useItem("whirligig")
                time.sleep(1)
                converted = self._tryConvert(forced_convert_balloon=balloonSetting == "every_gather")
                if converted is None:
                    self.logger.webhook("","Whirligigs failed, walking to hive", "orange", "screen")
                    # A slot press counts as used even when the slot is empty, so the player may still be in the field
                    return walkToHive(returnToSprinkler=not whirligigUsed or bool(hotbar_slot_for(self.setdat, "whirligig")))
                return converted and self.reset(convert=False)
            elif actualReturnType == "walk":
                return walkToHive()

        if stayForNextField():
            return
        server, conversions = self.serverGeneration, self.conversions
        #walkToHive() is False after its recovery reset or whirligig, even when that got home
        self.hiveRecovered = False
        if (goHome() or self.hiveRecovered) and readyQuestMobs and not is_stopped():
            #rejoin() ignores a conversion that times out and loses the server again, so a trip that rejoined must have converted
            if self.serverGeneration == server or self.conversions > conversions:
                self.killReadyQuestMobs(readyQuestMobs)
        #after a failed trip home the main loop fights them on its next pass
