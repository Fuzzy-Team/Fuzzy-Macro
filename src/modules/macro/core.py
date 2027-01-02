import copy
import json
import math
import os
import sys
import threading
import ctypes
import time as raw_time
from contextlib import contextmanager
from datetime import datetime, timezone
import modules.controls.mouse as mouse
import modules.logging.log as logModule
import modules.misc.appManager as appManager
import modules.misc.settingsManager as settingsManager
from modules.misc.docs import docsUrl, guide
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS
from modules.controls.keyboard import keyboard
from modules.controls.sleep import (
    raise_if_interrupted,
    is_paused,
    is_stopped,
    pause_aware_time as time,
    paused_seconds,
    set_interrupt_action,
    set_resume_callback,
    set_run_state,
)
from modules.logging import terminal
from modules.logging.failure_recorder import FailureRecorder
from modules.macro.game_data import mergedCollectData, mobRespawnFactor, PING_SETTING_KEYS
from modules.misc import messageBox
from modules.task_rules import needs_night_detection
from modules.screen.robloxWindow import RobloxWindowBounds
from modules.screen import screen_stream, virtual_display
from modules.screen.screenshot import benchmarkMSS, mssScreenshot
from modules.submacros.fieldDriftCompensation import (
    fieldDriftCompensation as fieldDriftCompensationClass,
)
from modules.submacros.hasteCompensation import HasteCompensationRevamped
from modules.reports.buffs import BuffDetector, normalizeHotbarBuffConditions
from modules.reports.hourly import HourlyReport
from modules.reports.item_monitor import ItemMonitor
from modules.submacros.memoryMatch import MemoryMatch
from modules.submacros import patternSync
from modules.submacros.tadAltSync import ALT_BUFF_STATE_USE_WHEN, TadAltSync, active_alt_buff_states, is_field_alt
from modules.macro.shift_lock import ShiftLockMixin
from modules.misc import hotbar_limit
from modules.misc.settings_defaults import hotbar_slot_for
from modules.macro.events import EventDetectionMixin
from modules.macro.sprouts import SproutMixin
from modules.macro.hotbar import INVENTORY_MIN_SECS, INVENTORY_RETRY_SECS, activitySeconds, inventoryItemName, isSprinklerSlot
from modules.macro.screen import ScreenMixin
from modules.macro.navigation import NavigationMixin
from modules.macro.collectibles import CollectiblesMixin
from modules.macro.inventory import InventoryMixin
from modules.macro.hive import HiveMixin
from modules.macro.rejoin import RejoinMixin
from modules.macro.reports import ReportMixin, hourStart
from modules.macro.gather import GatherMixin
from modules.macro.mobs import MobMixin
from modules.macro.mondo import MondoMixin
from modules.macro.vicious import ViciousMixin
from modules.macro.planters import PlanterMixin
from modules.macro.quests import QuestMixin
from modules.macro.quest_objectives import QuestObjectiveMixin
from modules.macro.badges import BadgeMixin
from modules.macro.afb import AFBMixin


DEFAULT_MOVESPEED = DEFAULT_GENERAL_SETTINGS["movespeed"]


def _normalizeMovespeed(value):
    """Use the default when a blank, zero, or non-numeric movespeed would break walking."""
    if isinstance(value, bool):
        return DEFAULT_MOVESPEED
    try:
        # A huge int raises OverflowError on conversion; a guard must not leak it.
        magnitude = float(value)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_MOVESPEED
    if not math.isfinite(magnitude) or magnitude <= 0:
        return DEFAULT_MOVESPEED
    # Keep a valid int/float as saved; only legacy string values need converting.
    return value if isinstance(value, (int, float)) else magnitude


class macro(
    ShiftLockMixin,
    EventDetectionMixin,
    SproutMixin,
    ScreenMixin,
    NavigationMixin,
    CollectiblesMixin,
    InventoryMixin,
    HiveMixin,
    RejoinMixin,
    ReportMixin,
    GatherMixin,
    MobMixin,
    MondoMixin,
    ViciousMixin,
    PlanterMixin,
    QuestMixin,
    QuestObjectiveMixin,
    BadgeMixin,
    AFBMixin,
):
    def __init__(self, status, logQueue, updateGUI, run=None, skipTask=None, presence=None, discordMessageQueue=None, skipServer=None, signInPending=None):
        self.status = status
        self.presence = presence
        self.updateGUI = updateGUI
        self.run = run
        self.skipTask = skipTask
        self.skipServer = skipServer
        if signInPending is not None:
            self.signInPending = signInPending
        
        # Set the run state for pause-aware sleep functions
        if run is not None:
            set_run_state(run)
            set_resume_callback(self._redetect_y_offset_after_resume)
        if skipTask is not None:
            set_interrupt_action(skipTask)
        
        profile = settingsManager.loadMacroProfile()
        # tasks can change setdat for one pass, so keep the loaded copy apart
        self._loadedProfile = profile
        self.setdat = copy.deepcopy(profile["settings"])
        self.setdat["movespeed"] = _normalizeMovespeed(self.setdat.get("movespeed"))
        # The Night Hop tool starts this process with the variable set, without changing the saved mode.
        if os.environ.get("FUZZY_NIGHT_HOP") == "1":
            self.setdat["macro_mode"] = "night"
        self.fieldSettings = copy.deepcopy(profile["fields"])
        self._reportedProfileProblems = []

        self.robloxWindow = RobloxWindowBounds()
        
        self.hasteCompensation = HasteCompensationRevamped(self.robloxWindow, self.setdat["movespeed"])
        self.fieldDriftCompensation = fieldDriftCompensationClass(self.robloxWindow)
        self.keyboard = keyboard(self.setdat["movespeed"], self.setdat["haste_compensation"], self.hasteCompensation)
        pingSettings = {key: self.setdat.get(key, False) for key in PING_SETTING_KEYS}
        
        self.logger = logModule.log(logQueue, logModule.delivery_uses_webhook(self.setdat), logModule.get_default_delivery_route(self.setdat), self.setdat.get("send_screenshot", True), hourlyReportOnly=self.setdat.get("only_send_hourly_report", False), robloxWindow=self.robloxWindow, discordUserID=self.setdat.get("discord_user_id", ""), pingSettings=pingSettings, webhookTimeFormat=self.setdat.get("webhook_time_format", 24), enableDiscordBot=logModule.delivery_uses_bot_messages(self.setdat), discordMessageQueue=discordMessageQueue, routeSettings=logModule.build_route_settings(self.setdat))
        # Balloon age counts from the last finished balloon conversion, or from macro start, so an old session doesn't ping on launch.
        self.balloonConvertedAt = time.time()
        # the gather conversion rules time their minimum/maximum minutes from here
        self.lastConvertTime = time.time()
        self.finishedPattern = None #the pattern of the last gather that ended on its own limits
        self.finishedAt = 0 #when it ended
        self.patternTries = {} #see pattern_trips.choose
        self.taskHeld = lambda taskId: False #set by the macro loop from the task rules
        self.chainKillHeld = lambda mob: False
        self.noteChainedKill = lambda mob: None
        self.noteTaskRun = lambda taskId: None
        self.balloonPingedFor = None
        self.tadAltSync = TadAltSync(
            self.setdat,
            self.logger,
            use_glitter=self.useGlitterFromSlot,
        )
        self.mainBoost = None #(field, time) the main last sent the field alts to
        self.mainBoostEndSent = None
        self.fieldBoost = None #(field, time) of the last field boost from a booster or Auto Field Boost
        self.fieldBoostExtendedAt = None #when Glitter extended that boost
        self.fieldBoostExtending = None #the boost Glitter is being used on, until the result is in
        self.hotbarBoostFired = {} #hotbar slot -> the fieldBoost time it already fired for
        self.patternSyncHold = None #the Pattern Sync wait this main is holding its Boost Start slots for
        self._fieldBoosterGlitterGeneration = 0
        self._fieldBoosterGlitterLock = threading.Lock()
        self._inventoryInteractionLock = threading.RLock()
        self._gatherInputLock = threading.RLock()
        self._gatherShiftLockEnabled = False
        self.reportProfileProblems(profile)
        self.buffDetector = BuffDetector(self.robloxWindow)
        self.hourlyReport = HourlyReport(self.buffDetector, self.setdat.get("hourly_report_time_format", 24))
        self.itemMonitor = ItemMonitor(self.robloxWindow)
        self.memoryMatch = MemoryMatch(self.robloxWindow)

        self._applySettingsState()
        self.canDetectNight = True
        self.night = False
        self.huntedThisNight = False # one Stinger Hunt per night
        self.nightEndsAt = 0 #time the detected night is assumed to end, 0 when not in one
        self.beesmasSkipNoted = False
        self.moonSproutsStart = 0 #sproutBeansUsed when the current night was detected
        self.location = "spawn"

        self.questCards = {} # {giver: {is the Beesmas quest: rows left, or None when the giver has none}}
        self.questSetAside = {} # {(giver, is the Beesmas quest): when a finished quest may be handed in again}
        self.questItemUses = {}
        self.questHotbarUses = {} # {objective id: count before its item was used from the hotbar}
        self.questItemShort = {}
        self.questCollectBackoff = {}
        self.lastBlueTextScan = 0
        self.guidingStarLastAnnounced = {}
        # serverGeneration is bumped on each rejoin; a scan that began on the old server must not publish its detections
        self.serverGeneration = 0
        self.scanGeneration = 0
        self.serverLock = threading.Lock()
        self.tappedAt = {}
        self.tapTriedAt = {}
        self.hotbarLock = threading.Lock()
        self.hotbarPressWaiting = False # pressHotbarSlot() is waiting for the lock
        self.atMondo = False
        self.inventoryTimersCheckedAt = 0
        self.inventoryRetryAt = {} #item -> when to search the inventory for it again
        self._inventoryUsing = False
        self.unusualSproutLastAnnounced = {}
        self.windyBeeLastAnnounced = {}
        self.gummyballLevel = None
        self.gummyballLastSeen = 0
        self.gummyballSoundAt = None  # when its sound last played, or None before it has for this buff
        self.buffBarBoostPausedUntil = 0
        self.stickerSproutDetectedAt = 0
        self.stickerSproutLastAnnounced = 0
        self.stickerSproutInterruptRequested = False
        self.stickerSproutWaiting = False  # announced while a gather or convert had to finish first
        self.gatherNeverEnds = False
        self.sproutBeansUsed = 0
        self.sproutLimitLoggedAt = 0 #sproutBeansUsed when the limit was last announced

        self.isGathering = False
        self.hiveClaimMisses = 0
        # The quest menu can stay open between a scan and the work it chose. The step counts
        # scroll notches from the top, and each giver's step is where its quest was last seen.
        self.questMenuOpen = False
        self.questMenuStep = None
        self.questGiverSteps = {}
        self.converting = False
        self.convertingBalloon = False #the bag is empty and the bees are on the balloon
        self.alreadyConverted = False
        self.beesRestingAfterDeath = False
        self.lastBeeRestTime = 0
        self.cannonFromHive = False
        self._inactiveHoneyResetResumeBlockUntil = 0.0

        #auto field boost
        self.failed = False
        self.AFBLIMIT = False
        self.AFBglitter = False
        self.cAFBglitter = False
        self.cAFBDice = False
        self.afb = False

        self.hiveSlotTiles = 9.75 #distance between hive slots (in tiles)


        self.setRobloxWindowInfo(setYOffset=False)

    def reportProfileProblems(self, profile):
        """Report settings that couldn't be read (defaults are used for them) once, and again if they change."""
        problems = profile["errors"] + profile["warnings"]
        if problems == self._reportedProfileProblems:
            return
        self._reportedProfileProblems = problems
        if problems:
            self.logger.webhook(
                "Settings Problem",
                f"Profile '{profile['profile']}' has settings that couldn't be read, so defaults are used for them:\n" + "\n".join(f"- {problem}" for problem in problems),
                "red",
                ping_category="ping_critical_errors",
            )

    def checkAndReloadSettings(self):
        """Reload settings for a new loop pass and apply profile changes"""
        profile = settingsManager.loadMacroProfile()
        self.reportProfileProblems(profile)
        last = self._loadedProfile
        profileChanged = profile["profile"] != last["profile"]
        settingsChanged = (
            profileChanged
            or profile["settings"] != last["settings"]
            or profile["fields"] != last["fields"]
        )
        if settingsChanged:
            self._loadedProfile = copy.deepcopy(profile)
        # Start every pass from the saved settings so quest overrides do not carry over.
        # loadMacroProfile() returns fresh containers; _loadedProfile kept its own copy above.
        self.setdat = profile["settings"]
        self.setdat["movespeed"] = _normalizeMovespeed(self.setdat.get("movespeed"))
        # The Night Hop tool starts this process with the variable set, without changing the saved mode.
        if os.environ.get("FUZZY_NIGHT_HOP") == "1":
            self.setdat["macro_mode"] = "night"
        if settingsChanged:
            if profileChanged or not self.setdat.get("field_booster_glitter_extend_enabled", False):
                with self._fieldBoosterGlitterLock:
                    self._fieldBoosterGlitterGeneration += 1
            self.tadAltSync.update_settings(self.setdat)
            if profileChanged:
                # Queued alt commands and the boost restore timer belong to the old profile's alts.
                self.tadAltSync.cancel()
                if self.setdat.get("macro_mode", "normal") != "alt":
                    self.tadAltSync.initialize_alts()
            self.fieldSettings = copy.deepcopy(profile["fields"])
            # Update logger with new webhook settings
            pingSettings = {key: self.setdat.get(key, False) for key in PING_SETTING_KEYS}
            self.logger.enableWebhook = logModule.delivery_uses_webhook(self.setdat)
            self.logger.enableDiscordBot = logModule.delivery_uses_bot_messages(self.setdat)
            self.logger.webhookURL = logModule.get_default_delivery_route(self.setdat)
            self.logger.routeSettings = logModule.build_route_settings(self.setdat)
            self.logger.sendScreenshots = self.setdat.get("send_screenshot", True)
            self.logger.discordUserID = self.setdat.get("discord_user_id", "")
            self.logger.pingSettings = pingSettings
            self.logger.webhookTimeFormat = self.setdat.get("webhook_time_format", 24)
            self.logger.hourlyReportOnly = self.setdat["only_send_hourly_report"]
            # Update movement settings while keeping the boolean enable flag
            # separate from the compensation object used by keyboard.getMoveSpeed().
            # Buff timers belong to the running game, so keep them across settings/profile changes.
            self.hasteCompensation.baseMoveSpeed = self.setdat["movespeed"]
            self.keyboard.ws = self.setdat["movespeed"]
            self.keyboard.enableHasteCompensation = bool(self.setdat["haste_compensation"])
            self.keyboard.hasteCompensation = self.hasteCompensation
            self._applySettingsState()
            if profileChanged:
                self.logger.webhook(
                    "Profile Changed",
                    f"Switched to profile: {profile['profile']}",
                    "blue",
                )
        return settingsChanged

    def applySavedSettings(self):
        """Take up settings saved during a pass, between two of its tasks. What the pass changed in memory,
        such as what a quest turned on, stays unless that setting was saved too.
        Returns (something was saved, the mode or profile is another one now)."""
        before = self._loadedProfile
        saved = before["settings"]
        mode = self.setdat.get("macro_mode", "normal")
        passChanges = {key: value for key, value in self.setdat.items() if key not in saved or value != saved[key]}
        changed = self.checkAndReloadSettings()
        newProfile = self._loadedProfile["profile"] != before["profile"]
        if not newProfile:
            now = self._loadedProfile["settings"]
            self.setdat.update({key: value for key, value in passChanges.items() if now.get(key) == saved.get(key)})
        return changed, newProfile or self.setdat.get("macro_mode", "normal") != mode

    def _applySettingsState(self):
        """State derived from settings, rebuilt whenever settings reload."""
        self.collectCooldowns = {k: v[2] for k, v in mergedCollectData.items()}
        self.collectCooldowns["sticker_printer"] = 1*60*60
        self.enableNightDetection = bool(self.setdat["stinger_hunt"] or self.setdat.get("moon_sprouts_enable", False)
                                         or self.setdat.get("fireflies", False) or needs_night_detection(self.setdat))
        #fields vic can appear in, filtered to the ones the player enabled
        vicFields = ["pepper", "mountain top", "rose", "cactus", "spider"]
        self.vicFields = [x for x in vicFields if self.setdat["stinger_{}".format(x.replace(" ","_"))]]

    #get the size of the roblox window and update the relevant variables
    def setRobloxWindowInfo(self, setYOffset=True, cancelled=None):
        self.robloxWindow.setRobloxWindowBounds(setYOffset=setYOffset, cancelled=cancelled)

    def _redetect_y_offset_after_resume(self):
        # Fullscreen can activate Roblox and send F11 while the user is reading a code.
        # A successful rejoin restores fullscreen before any gameplay input.
        if self.signInPending.value and not virtual_display.active() and not appManager.isRobloxPlayerFocused():
            return
        # First, so a Pause during a stalled helper leaves all of this for the next resume.
        self.setRobloxWindowInfo(setYOffset=True, cancelled=is_paused)
        with self._gatherInputLock:
            # A gather stopped during pause must defer its Shift toggle until resume.
            if not self.isGathering and self._gatherShiftLockEnabled:
                self.releaseShiftLock()
                self._gatherShiftLockEnabled = False

    def set_task_status(self, status_key=None, *, update_presence=True, **presence):
        """Set the GUI status and, optionally, the Discord presence (activity, task, field, state, details)."""
        self.status.value = status_key or ""
        if not update_presence or self.presence is None:
            return
        payload = {k: v for k, v in presence.items() if v} or {"activity": status_key}
        try:
            self.presence.value = f"rp:{json.dumps(payload)}" if status_key else ""
        except Exception:
            pass

    def clear_task_status(self):
        self.set_task_status(None)

    def raiseIfInterrupted(self):
        # Shares the task runner's arming rule: only an armed caller is interrupted.
        raise_if_interrupted()

    def checkPauseAndWait(self, stop_event=None):
        """Check if macro is paused and wait until resumed. Returns True if stop was requested."""
        if stop_event is not None and stop_event.is_set():
            return True
        if self.run is None:
            return False
        self.raiseIfInterrupted()
        # Wait while paused (state 6)
        wasPaused = False
        while True:
            while is_paused():
                wasPaused = True
                self._inactiveHoneyResetResumeBlockUntil = time.monotonic() + 2
                # Keep inputs released while paused
                self.keyboard.releaseMovement()
                mouse.mouseUp()
                raw_time.sleep(0.1)
                if stop_event is not None and stop_event.is_set():
                    return True
                self.raiseIfInterrupted()
            if not wasPaused:
                break
            self._inactiveHoneyResetResumeBlockUntil = time.monotonic() + 2
            try:
                self._redetect_y_offset_after_resume()
                break
            except virtual_display.DisplayWaitStopped:
                if is_stopped():
                    raise
        # Check if stop was requested (state 0)
        if stop_event is not None and stop_event.is_set():
            return True
        return self.run.value == 0

    def isInactiveHoneyResetPaused(self):
        if self.run is not None and self.run.value == 6:
            self._inactiveHoneyResetResumeBlockUntil = time.monotonic() + 2
            return True
        return time.monotonic() < self._inactiveHoneyResetResumeBlockUntil

    @contextmanager
    def timingSnapshot(self):
        """Reuse one timings.txt read across calls on the current thread within a scan."""
        local = getattr(self, "_timingSnapshotLocal", None)
        if local is None:
            local = threading.local()
            self._timingSnapshotLocal = local
        if hasattr(local, "data"):
            yield local
            return
        local.data = None
        try:
            yield local
        finally:
            del local.data

    def getTiming(self,name = None):
        local = getattr(self, "_timingSnapshotLocal", None)
        use_snapshot = local is not None and hasattr(local, "data")
        if use_snapshot and local.data is not None:
            data = local.data
        else:
            timings_path = settingsManager.getUserDataPath("timings.txt")
            for _ in range(3):
                data = settingsManager.readSettingsFile(timings_path)
                if data: break #most likely another process is writing to the file
                time.sleep(0.1)
            data = data or {}
            if use_snapshot:
                local.data = data
        if name is not None:
            if not name in data:
                terminal.debug(f"No saved time for {name} yet, starting a new one")
                settingsManager.saveSettingFile(name, 0, settingsManager.getUserDataPath("timings.txt"))
                if use_snapshot:
                    data[name] = 0
                return 0
            return data[name]
        return data

    def saveTiming(self, name, remaining=None):
        """Save now as when `name` was last used. `remaining` is the seconds the game still shows on a
        cooldown that already started, saved as the time it began so it still ends on time after a restart."""
        now = time.time()
        cooldown = self.collectCooldowns.get(name) if remaining else None
        if cooldown:
            now -= cooldown - remaining
        result = settingsManager.saveSettingFile(name, now, settingsManager.getUserDataPath("timings.txt"))
        getattr(self, "noteWork", lambda _name: None)(name) #the task rules count the run from here
        local = getattr(self, "_timingSnapshotLocal", None)
        if local is not None and getattr(local, "data", None) is not None:
            local.data[name] = now
        return result

    #returns true if the cooldown is up
    #note that cooldown is in seconds
    def hasRespawned(self, name, cooldown, applyMobRespawnBonus = False, timing = None):
        if timing is None: timing = self.getTiming(name)
        if not isinstance(timing, float) and not isinstance(timing, int):
            terminal.warn(f"The saved time for {name} is not a number: {timing}")
            timing = 0 #treat a corrupted entry as never done
        mobRespawnBonus = mobRespawnFactor(self.setdat) if applyMobRespawnBonus else 1
        if time.time() - timing < cooldown*mobRespawnBonus:
            return False
        # Not due while its gumdrop slot is used up, and its cooldown is left alone
        if name == "glue_dispenser" and any(not hotbar_limit.available(self.setdat, i) for i in range(1, 8)):
            # the slot paths/collect/glue_dispenser.py presses
            slot = (self.gumdropSlot() if self.setdat.get("glue_dispenser_use_gumdrop_slot")
                    else hotbar_slot_for(self.setdat, "gumdrops"))
            if not hotbar_limit.available(self.setdat, slot):
                return False
        return True

    def getCurrentMinute(self):
        return datetime.now(timezone.utc).minute

    def checkEmergencyBalloon(self):
        mins = int(self.setdat.get("emergency_balloon_mins", 60) or 0)
        convertSetting = str(self.setdat.get("convert_balloon", "")).lower()
        if not self.setdat.get("ping_emergency_balloon", False) or mins <= 0 or convertSetting == "never":
            return
        lastConvert = self.balloonConvertedAt
        # One ping per balloon: a finished conversion sets a new time, which re-arms the ping.
        if lastConvert == self.balloonPingedFor or time.time() - lastConvert < mins * 60:
            return
        self.balloonPingedFor = lastConvert
        age = int((time.time() - lastConvert) // 60)
        self.logger.webhook("Emergency Balloon", f"The balloon hasn't been converted in {age} minutes", "orange", ping_category="ping_emergency_balloon")

    def backgroundOnce(self):
        if is_stopped() or is_paused():
            return
        self.checkEmergencyBalloon()
        if virtual_display.active() and (self.status.value == "rejoining" or not virtual_display.state().get("window_ready")):
            return
        if self.enableNightDetection or self.stingerHuntOn():
            self.detectNight()
        self.scanBlueTextAnnouncements()
        self.buffBandScreen = None #captured on first use by captureBuffBand
        self.scanGummyballBuff()
        self.scanBuffBarBoost()
        self.checkMainBoostEnd()
        self.syncAltBuffStates()
        self.useHotbar()

    def useHotbar(self, tapping=False):
        """Press the hotbar slots that are due. A tap visit presses only the Tap slots, which are skipped otherwise (Tap + Gather also fires while gathering)."""
        # Tap visits and gathers press from the main thread, so this keeps them from pressing and saving timings over the background thread
        with self.hotbarLock:
            self._useHotbar(tapping)

    def hotbarBoostDue(self, slot):
        boost = self.fieldBoost
        return bool(
            boost
            and getattr(self, "isGathering", False)
            and str(self.location).lower() == str(boost[0]).strip().lower()
            and time.time() - boost[1] < 15 * 60
            and self.hotbarBoostFired.get(slot) != boost[1]
            and not self.patternSyncHolding(boost[0])
        )

    def patternSyncHolding(self, field):
        """Delay Start Until Alt Arrival: hold Boost Start slots until the alts sent to field have arrived,
        for at most the Pattern Sync timeout."""
        if not self.setdat.get("pattern_sync_delay_main", False) or not patternSync.is_coordinator(self.setdat):
            return False
        barrier = patternSync.pending(field)
        if barrier is None:
            if self.patternSyncHold and self.patternSyncHold[2] == field and not self.patternSyncHold[3]:
                self.patternSyncHold[3] = True
                self.logger.webhook("Pattern Sync", "Alt wait is over, using boost items", "light blue", route_category="boosts")
            return False
        if not self.patternSyncHold or self.patternSyncHold[0] != barrier.get("armed_at"):
            # [wait armed at, hold started, field, finished]
            self.patternSyncHold = [barrier.get("armed_at"), raw_time.monotonic(), field, False]
            self.logger.webhook("Pattern Sync", f"Holding boost items for up to {patternSync.timeout(self.setdat):g}s until the alts arrive", "light blue", route_category="boosts")
        if self.patternSyncHold[3]:
            return False
        if raw_time.monotonic() - self.patternSyncHold[1] < patternSync.timeout(self.setdat):
            return True
        self.patternSyncHold[3] = True
        self.logger.webhook("Pattern Sync", "Alts are not all here, using boost items anyway", "orange", route_category="boosts")
        return False

    def hotbarInventoryItem(self, slot):
        """The item this slot takes from the inventory instead of the hotbar, or None."""
        if not self.setdat.get(f"hotbar{slot}_from_inventory", False):
            return None
        return inventoryItemName(self.setdat.get(f"hotbar{slot}_item"))

    def _loadHotbarTimings(self):
        try:
            timings = settingsManager.loadUserLiteral("hotbar_timings.txt")
        except Exception:
            timings = None
        return timings if isinstance(timings, dict) else {}

    def _altBuffStates(self):
        """Buff states the main account sent to this alt or field alt; always empty on any other macro."""
        if self.setdat.get("macro_mode", "normal") == "alt" or is_field_alt(self.setdat):
            return active_alt_buff_states()
        return set()

    def _sproutHotbarSlot(self, slot):
        if not self.setdat.get("sprouts_enable", False):
            return False
        try:
            return int(self.setdat.get("sprouts_magic_bean_slot", 1) or 1) == slot
        except Exception:
            return False

    def _hotbarSlotDue(self, i, timings, mainBuffs, tapping=False, singleUse=False):
        """Whether the slot's Use When, timer, buff conditions and bean limits all allow using it now."""
        slotUseWhen = self.setdat[f"hotbar{i}_use_when"]
        #check if use when is correct
        if slotUseWhen == "never":
            return False
        elif not self.hotbarInventoryItem(i) and isSprinklerSlot(self.setdat, i):
            return False
        elif self.status.value == "rejoining":
            return False
        elif tapping and slotUseWhen not in ("tap", "tap_gather"):
            return False
        elif not tapping and (slotUseWhen == "tap" or (slotUseWhen == "tap_gather" and not getattr(self, "isGathering", False))):
            return False
        # Only use hotbar slots configured for 'Gathering' when the macro
        # is actively gathering in-field (self.isGathering True). This
        # prevents hotbar items being used while preparing/traveling to
        # a field before the gather actually begins.
        elif slotUseWhen == "gathering" and not getattr(self, "isGathering", False):
            return False
        # "field": gathering in the field chosen for this slot
        elif slotUseWhen == "field" and not (getattr(self, "isGathering", False) and str(self.location).lower() == str(self.setdat.get(f"hotbar{i}_field", "pine tree")).strip().lower()):
            return False
        # "boost": once per field boost, while gathering in the boosted field. A boost lasts 15 minutes.
        elif slotUseWhen == "boost" and not self.hotbarBoostDue(i):
            return False
        elif slotUseWhen == "converting" and not self.status.value == "converting":
            return False
        elif slotUseWhen == "converting_balloon" and not (self.status.value == "converting" and self.convertingBalloon):
            return False
        elif slotUseWhen == "attacking" and not self.status.value == "attacking":
            return False
        elif slotUseWhen == "main_materials" and "materials" not in mainBuffs:
            return False
        elif slotUseWhen in ALT_BUFF_STATE_USE_WHEN and ALT_BUFF_STATE_USE_WHEN[slotUseWhen] not in mainBuffs:
            return False
        # If 'always', or matches any of the above, allow
        #check cd. A tap visit is its own activity, so it keeps Use Every
        cdSecs = None if tapping else activitySeconds(self, self.setdat.get(f"hotbar{i}_activity_timers"))
        if cdSecs is None:
            cdSecs = self.setdat[f"hotbar{i}_use_every_value"]
            if self.setdat[f"hotbar{i}_use_every_format"] == "mins": 
                cdSecs *= 60
        if self.hotbarInventoryItem(i):
            cdSecs = max(cdSecs, INVENTORY_MIN_SECS)
        # One last-used time per slot, so changing activity can't use the item twice in a row
        slotTiming = timings.get(i, 0)
        if not isinstance(slotTiming, (int, float)):
            slotTiming = 0
        if time.time() - slotTiming < cdSecs:
            return False
        if not hotbar_limit.available(self.setdat, i):
            return False
        # Optional buffs this slot waits for. Read last because it takes a screenshot.
        buffConditions = normalizeHotbarBuffConditions(self.setdat.get(f"hotbar{i}_buff_conditions"))
        if buffConditions and (not self.buffDetector.buffConditionsMet(buffConditions) or self.status.value == "rejoining"):
            return False # a rejoin can start while the bar is being read
        if not self.canUseSproutBeanSlot(i):
            return False
        # The hotbar path presses twice and uses two beans; the inventory path uses one bean.
        presses = 1 if singleUse else 2
        return not (self._sproutHotbarSlot(i) and self.sproutBeansUsed + presses > self._sproutBeanLimit())

    def _useHotbar(self, tapping):
        if all(self.setdat[f"hotbar{i}_use_when"] == "never" for i in range(1,8)):
            return
        hotbarSlotTimings = self._loadHotbarTimings()
        mainBuffs = self._altBuffStates()
        for i in range(1,8):
            if self.hotbarPressWaiting and not tapping:
                return
            # Inventory items are used by useInventoryTimers on the main thread
            if self.hotbarInventoryItem(i) or not self._hotbarSlotDue(i, hotbarSlotTimings, mainBuffs, tapping):
                continue
            # Inventory search owns the mouse and keyboard; a key press now can type into its search box.
            if getattr(self, "_inventoryUsing", False):
                return
            sproutHotbarSlot = self._sproutHotbarSlot(i)
            if is_stopped() or is_paused():
                return
            pressed = False
            for _ in range(2):
                # Earlier slots or a pause can outlast the main's request, so check it again before each press
                if self.setdat[f"hotbar{i}_use_when"] == "main_materials" and "materials" not in self._altBuffStates():
                    break
                # One use left today means one press
                if not hotbar_limit.available(self.setdat, i):
                    break
                if not pressed:
                    terminal.info(f"Pressed hotbar slot {i}")
                if not hotbar_limit.press(self.setdat, i, lambda: keyboard.pagPress(str(i))):
                    break
                pressed = True
                # One bean is used per press that actually went out, so count it now.
                if sproutHotbarSlot:
                    self.markSproutBeanUsed()
                time.sleep(0.4)
                if is_stopped() or is_paused():
                    break
            if not pressed:
                continue
            if self.setdat[f"hotbar{i}_use_when"] == "boost":
                self.hotbarBoostFired[i] = self.fieldBoost[1]
            hotbarSlotTimings[i] = time.time()
            settingsManager.saveUserLiteral("hotbar_timings.txt", hotbarSlotTimings)

    def useInventoryTimers(self):
        """Use the due items that come from the inventory. It takes over the mouse, so only the main
        thread calls it, from the gather and convert loops."""
        slots = [i for i in range(1,8) if self.setdat.get(f"hotbar{i}_use_when", "never") != "never" and self.hotbarInventoryItem(i)]
        # Opening the inventory would close a quest menu that is being watched
        if not slots or self.questMenuOpen or getattr(self, "_inventoryUsing", False):
            return
        now = raw_time.monotonic()
        if now - self.inventoryTimersCheckedAt < 5:
            return
        self.inventoryTimersCheckedAt = now
        seenItems = set()
        for i in slots:
            item = self.hotbarInventoryItem(i)
            # Duplicate slots share one search, one use and one retry lockout per item.
            if item in seenItems:
                continue
            seenItems.add(item)
            if now < self.inventoryRetryAt.get(item, 0):
                continue
            matchingSlots = [j for j in slots if self.hotbarInventoryItem(j) == item]
            usesSproutBean = any(self._sproutHotbarSlot(j) for j in matchingSlots)
            # The lock is only for the timings file; a search is too long to hold it
            with self.hotbarLock:
                if is_stopped() or is_paused():
                    continue
                # Any duplicate slot being the magic bean slot shares that slot's bean limit.
                if usesSproutBean and self.sproutBeansUsed + 1 > self._sproutBeanLimit():
                    continue
                timings = self._loadHotbarTimings()
                mainBuffs = self._altBuffStates()
                dueSlots = [j for j in matchingSlots if self._hotbarSlotDue(j, timings, mainBuffs, singleUse=True)]
                if not dueSlots:
                    continue
                # Slots sharing an item each count its use. Count before the search: the Discord bot or the
                # Hotbar Buff tool can take a slot's last use while it runs.
                reserved = [j for j in matchingSlots if hotbar_limit.take(self.setdat, j)]
                if not set(dueSlots) <= set(reserved):
                    for j in reserved:
                        hotbar_limit.give_back(self.setdat, j)
                    continue
            pausedBefore = paused_seconds()
            used = self.inventoryItemUsed = False
            try:
                used = self.useItemInInventory(item)
            finally:
                # An interrupt or a stop can end this after the item was already used
                if not (used or self.inventoryItemUsed):
                    for j in reserved:
                        hotbar_limit.give_back(self.setdat, j)
            if not used:
                if is_stopped() or is_paused():
                    return
                if paused_seconds() != pausedBefore:
                    continue  # a pause cut the search short; the item was not missing
                if self.inventorySearchCancelled:
                    return  # Roblox wasn't in front, so nothing is known about the item
                self.inventoryRetryAt[item] = raw_time.monotonic() + INVENTORY_RETRY_SECS
                continue
            if usesSproutBean:
                self.markSproutBeanUsed()
            with self.hotbarLock:
                timings = self._loadHotbarTimings()
                usedAt = time.time()
                for j in matchingSlots:
                    if j in dueSlots and self.setdat[f"hotbar{j}_use_when"] == "boost" and self.fieldBoost:
                        self.hotbarBoostFired[j] = self.fieldBoost[1]
                    timings[j] = usedAt
                settingsManager.saveUserLiteral("hotbar_timings.txt", timings)

    def background(self):
        while True:
            try:
                self.backgroundOnce()
            except virtual_display.DisplayWaitStopped:
                return
            except virtual_display.DisplayError as error:
                self.keyboard.releaseMovement()
                mouse.mouseUp()
                # With Roblox gone, the main thread or the app rejoins.
                try:
                    closed = virtual_display.roblox_closed()
                except virtual_display.DisplayWaitStopped:
                    return
                if not closed:
                    self.logger.webhook("Virtual Display Error", str(error), "red")
                    if self.run is not None:
                        logModule.finishMessages()
                        self.run.value = 0
                    return
            except Exception:
                terminal.exception("A background check failed")
            raw_time.sleep(1)

    def _hasUnscaledMacNotch(self):
        if sys.platform != "darwin" or virtual_display.active():
            return False

        def _displayHasUnshieldedNotch():
            try:
                from AppKit import NSScreen
                screen = NSScreen.mainScreen()
                if (
                    screen is None
                    or not screen.respondsToSelector_("safeAreaInsets")
                    or float(screen.safeAreaInsets().top) <= 0.0
                ):
                    return False
            except (AttributeError, ImportError):
                # AppKit is unavailable, so let the screenshot make the call.
                return True

            try:
                import Quartz
                sky = ctypes.CDLL("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight")
                safeAperture = sky.SLSDisplayIsSafeAperture
                safeAperture.argtypes = [ctypes.c_uint32]
                safeAperture.restype = ctypes.c_bool
                if safeAperture(Quartz.CGMainDisplayID()):
                    return False
            except (
                OSError,
                AttributeError,
                ImportError,
                TypeError,
                ValueError,
                ctypes.ArgumentError,
            ):
                pass
            return True

        def _robloxIsSetToScale():
            # The Get Info checkbox itself, read through the key Finder uses for it. When it is on,
            # the screen checks can still report a notch and a black strip.
            try:
                from AppKit import NSRunningApplication, NSWorkspace
                # Read the copy that is running. A second Roblox.app has its own checkbox.
                running = NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.roblox.RobloxPlayer")
                if running:
                    app = running[0].bundleURL()
                else:
                    app = NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_("com.roblox.RobloxPlayer")
                if app is None:
                    return False
                read, enabled, _ = app.getResourceValue_forKey_error_(
                    None, "_NSURLApplicationPrefersGenericFullScreenCompatibilityKey", None
                )
                return bool(read and enabled)
            except (AttributeError, ImportError, TypeError, ValueError):
                return False

        def _topStripIsBlack():
            topScreen = mssScreenshot(0, 0, max(1, int(self.robloxWindow.mw)), 2)
            return topScreen.convert("L").getextrema() == (0, 0)

        if _robloxIsSetToScale() or not (_displayHasUnshieldedNotch() and _topStripIsBlack()):
            return False

        time.sleep(0.5)
        if is_stopped():
            return False
        self.setRobloxWindowInfo(setYOffset=False)
        return _displayHasUnshieldedNotch() and _topStripIsBlack()

    def startDetect(self):
        self.moveMouseToDefault()
        time.sleep(1)
        if self._hasUnscaledMacNotch():
            messageBox.msgBox(text='It seems like you have not enabled roblox scaling. The macro will not work properly.\n1. Close Roblox\n2. Go to finder -> applications -> right click roblox -> get info -> enable "scale to fit below built-in camera" (called "automatically size to fit on screen" on newer macOS)' + guide("setup/enable-roblox-scaling"), title='Roblox scaling')
        time.sleep(1)
        self.moveMouseToDefault()

        #check for accessibility
        #if the cursor didn't move, assume accessibility is not enabled
        originalX = mouse.getPos()[0]
        mouse.moveBy(100, 0)
        time.sleep(0.15)
        newX = mouse.getPos()[0]
        if sys.platform == "darwin" and originalX == newX:
            messageBox.msgBox(text='It seems like terminal does not have the accessibility permission. The macro will not work properly.\n\nTo fix it, go to System Settings -> Privacy and Security -> Accessibility -> add and enable Terminal.\n\nOn macOS 27 to 27.2, Accessibility is called Device Control and Data Access. On macOS 27.3 and later, allow Terminal under System & App Protection Override instead: add Terminal there, then add Roblox.app in its sheet and set it to Always.\n\nDetailed instructions: ' + docsUrl('setup/terminal-permissions') + '\n\n NOTE: This popup might be incorrect. If the macro is able to input keypresses and interact with the game, you can dismiss this popup', title='Accessibility Permission')
        time.sleep(1)

    def start(self):
        terminal.debug("macro object started")
        self.resetAFBSessionTimings()

        if self.setdat.get("macro_mode", "normal") != "alt":
            self.tadAltSync.initialize_alts()

        #enable background threads
        self.nightDetectStreaks = 0
        self.hourlyReport.loadHourlyReportData()
        if getattr(self.hourlyReport, "itemMonitorSnapshot", None):
            self.itemMonitor.load_snapshot(self.hourlyReport.itemMonitorSnapshot)
        self.prevMin = -1  
        self.prevSec = -1
        self.prevItemMonitorSec = -1
        self.multi = self.robloxWindow.multi
        self.lastHourlyReport = 0
        # after a crash the loaded stats can be from an hour before this one; stats without an hour are from an older version
        if not self.hourlyReport.reportHour:
            self.hourlyReport.reportHour = hourStart(self.hourlyReport.snapshotSavedAt or time.time())

        self.logger.failureRecorder = FailureRecorder(self.robloxWindow).start()

        backgroundThread = threading.Thread(target=self.background, daemon=True)
        backgroundThread.start()

        hourlyReportBackgroundThread = threading.Thread(target=self.hourlyReportBackground, daemon=True)
        hourlyReportBackgroundThread.start()
        
        # Night Hop and Server Hop do their own joining and never claim a hive.
        hopping = self.setdat.get("macro_mode", "normal") == "night"
        conversions = self.conversions
        # Rejoin at startup unless Roblox is already open and the user has
        # explicitly disabled Always Rejoin.
        if not hopping:
            if self.setdat.get("always_rejoin", True) or not appManager.openApp("Roblox"):
                if not self.rejoin():
                    # A failed rejoin must stop the macro instead of entering the task
                    # loop with run.value still set, which keeps the loop running.
                    if not is_stopped() and self.run is not None:
                        logModule.finishMessages()
                        self.run.value = 0
                    return False
            else:
                self.setRobloxWindowInfo()
                self.startDetect()
                if is_stopped():
                    return False
        if is_stopped():
            return False
    
        window = self.robloxWindow
        terminal.info(f"Roblox window: {window.mw}x{window.mh} at {window.mx},{window.my}")
        if not benchmarkMSS():
            self.logger.webhook("", "MSS is too slow, switching to pillow", "orange",
                                appLog=("Screen capture", "It is slow on this computer, so the macro switched to another method."))
        elif screen_stream.problem():
            self.logger.webhook("", f"Fast screen capture is off, so screen checks are slower: {screen_stream.problem()}", "orange")
        
        if not hopping and (not self.hourlyReport.hourlyReportStats["start_time"] or not self.hourlyReport.hourlyReportStats["start_honey"]):
            self.hourlyReport.setSessionStats(self.getSettledHoney(), time.time())
            self.startHoneyUnchecked = True

        if is_stopped():
            return False
        if not hopping:
            # A rejoin that finished converting has just seen the hive's prompt, so the player stands on its pad.
            # Otherwise they can be anywhere, or still have pollen. Auto Field Boost can end the convert in a field.
            if self.conversions > conversions and self.location == "spawn":
                self.checkStartHoney()
            else:
                self.reset(convert=True)
            self.startHoneyUnchecked = False
            if is_stopped():
                return False
        self.saveTiming("rejoin_every")
        return True
