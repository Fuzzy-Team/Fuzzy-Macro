import ast
import json
import math
import sys
import time
from collections import Counter
import re
import modules.controls.mouse as mouse
import modules.misc.appManager as appManager
import modules.misc.settingsManager as settingsManager
from modules.screen import virtual_display
import modules.macro.planter_bonus_loot as bonusLoot
import modules.macro.planter_plan as planterPlan
from modules.misc.planter_clock import planterTime, start as startPlanterClock
from modules.misc.formatting import formatHMS
from modules.misc.task_requests import mob_fields
from modules.macro.game_data import HAND_IN_DECLINED, quest_data, MAIN_GAME_PLACE_ID, planterNectarPercent
from modules.gather_session import entry_identity, gather_entries, gather_task_id, numbered_gather_entries, waiting_entries
from modules.task_rules import TaskRuleTracker, effective_rules
from modules.reports import statistics
from modules.misc.badgeData import badge_id_from_task, gather_overrides, get_badge, resolve_gather_field, setting_key
from modules.submacros.player_list import capturePlayerList, takeRequests as takePlayerListRequests
from modules.submacros.tadAltSync import PREP, PREP_BOOSTERS, broadcast_to_field_alts, is_field_alt, main_field_for_alt
from modules.quest_planning import (quest_giver_order, bee_locked_quest_givers, choose_quest_gather, is_gather_objective, allowed_fields,
                                    quest_uses_ant_challenge, kill_objective_mob, manual_objective_name, quest_title_label, objective_allowed,
                                    FIXED_LINE_GIVERS, QUEST_BLENDER_SETTING,
                                    BEESMAS_QUESTS, beesmas_quest_task_keys, blocked_beesmas_row, empty_hand_in_switch_off, loot_tasks)
from modules.controls.sleep import (
    InterruptRequested,
    INTERRUPT_NONE,
    INTERRUPT_SKIP,
    INTERRUPT_RESET,
    INTERRUPT_AFB_REROLL,
    INTERRUPT_COLLECT_PLANTER,
    INTERRUPT_STICKER_SPROUT,
    INTERRUPT_FIND_ITEM,
    INTERRUPT_RUN_TASK,
    take_interrupt,
    interrupt_reset_owner,
    HANG_FILE,
    arm_interrupts,
    disarm_interrupts,
    interrupts_armed,
    wait_while_paused,
    is_stopped,
    paused_seconds,
    start_hang_watchdog,
)
from modules.logging import app_log, terminal


# Quest titles that are primarily bloom-petal objectives and can be skipped by setting.
HARDCODED_PETAL_IGNORE_TITLES = {"petal tabbouleh", "petals", "mashed blooms"}
# Collects a quest row can ask for even when their own setting is off (see questWantsCollect).
QUEST_COLLECTS = ("wind_shrine", "memory_match", "mega_memory_match", "extreme_memory_match")
# How long a quest read is reused while nothing else runs, so tasks done by hand are seen
QUEST_REREAD_SECONDS = 10 * 60
# Tasks that don't need to start at the hive: a gather may walk on from where the last task ended, the others only look
# at the screen or go to the hive themselves
STARTS_ANYWHERE = ("gather", "scanQuestProgress", "refreshQuestProgress", "closeQuestMenu", "scanAndClaim", "reset")


def loadBlenderData():
    """Load blender state, falling back to defaults if it is missing or malformed."""
    try:
        blenderData = settingsManager.loadUserLiteral("blender.txt")
        item = blenderData.get("item") if isinstance(blenderData, dict) else None
        collectTime = blenderData.get("collectTime") if isinstance(blenderData, dict) else None
        if (isinstance(item, (int, float)) and not isinstance(item, bool)
                and isinstance(collectTime, (int, float)) and not isinstance(collectTime, bool)):
            return blenderData
    except Exception:
        pass
    return {"item": 1, "collectTime": 0}


def blenderDue(setdat):
    """The saved Blender state when Blender is on and has something to do now, or None."""
    if not setdat.get("blender_enable", False):
        return None
    blenderData = loadBlenderData()
    # -1 is saved when no slot could be crafted. Start again once one can, or Blender would stay off for good.
    if blenderData["collectTime"] < 0 and any(
        setdat.get(f"blender_item_{slot}", "none") != "none"
        and (setdat.get(f"blender_repeat_{slot}", 0) > 0 or setdat.get(f"blender_repeat_inf_{slot}", False))
        for slot in range(1, setdat.get("blender_slots", 0) + 1)
    ):
        blenderData["collectTime"] = 0
    return blenderData if 0 <= blenderData["collectTime"] < time.time() else None


def emptyManualPlanterData():
    return {
        # 0 means the slot has not been planted yet: start at its first configured cycle.
        "cycles": [0, 0, 0],
        "planters": ["", "", ""],
        "fields": ["", "", ""],
        "gatherFields": ["", "", ""],
        "harvestTimes": [0, 0, 0],
        # expected nectar percent from each planter, for the forecast
        "nectarEst": [0, 0, 0]
    }


def normalizeManualPlanterData(rawData):
    normalized = emptyManualPlanterData()
    if not isinstance(rawData, dict):
        return normalized

    for key, defaultValues in normalized.items():
        values = rawData.get(key, defaultValues)
        if not isinstance(values, list):
            values = defaultValues

        cleaned = list(values[:3])
        while len(cleaned) < 3:
            cleaned.append(defaultValues[len(cleaned)])

        if key == "cycles":
            normalized[key] = []
            for value in cleaned:
                try:
                    cycle = int(value)
                except Exception:
                    cycle = 1
                normalized[key].append(min(5, max(0, cycle)))
        elif key in ("harvestTimes", "nectarEst"):
            normalized[key] = []
            for value in cleaned:
                try:
                    harvestTime = float(value or 0)
                except Exception:
                    harvestTime = 0
                normalized[key].append(harvestTime)
        else:
            normalized[key] = [str(value or "") for value in cleaned]

    return normalized


def canClaimTimedBearQuest(name, read_timings=None):
    """Return True if the given quest giver can be claimed for timed bear quests.

    Brown and black bear quests are limited to one claim per hour. This checks
    the timestamp stored in `src/data/user/timings.txt` under the key
    `<bear>_quest_cd`. If no valid timestamp exists, allow claiming.
    """
    if name not in ["brown bear", "black bear"]:
        return True
    timing_key = f"{name.replace(' ', '_')}_quest_cd"
    state_key = f"{name.replace(' ', '_')}_quest_state"
    try:
        if read_timings is None:
            timings = settingsManager.readSettingsFile(settingsManager.getUserDataPath("timings.txt")) or {}
        else:
            timings = read_timings()
    except InterruptRequested:
        raise
    except Exception:
        timings = {}
    state = timings.get(state_key, 0)
    timing = timings.get(timing_key)
    # Debug info to help diagnose state issues
    try:
        terminal.debug(f"canClaimTimedBearQuest: name={name}, state={state}, timing={timing}")
    except Exception:
        pass
    # If state is 1, we should not check until timer expires
    if state == 1:
        if not isinstance(timing, (float, int)):
            # Missing timestamp -> reset state to 0 to recover
            settingsManager.saveSettingFile(state_key, 0, settingsManager.getUserDataPath("timings.txt"))
            timings[state_key] = 0
            return True
        # If timer expired, reset state and allow claiming
        if time.time() - timing >= 60 * 60:
            settingsManager.saveSettingFile(state_key, 0, settingsManager.getUserDataPath("timings.txt"))
            timings[state_key] = 0
            return True
        return False
    # state == 0 -> allow claiming
    return True


def taskLabel(func, args):
    """The name of a task for the terminal, such as "kill mob (ladybug, strawberry)"."""
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", getattr(func, "__name__", "task")).lower()
    details = ", ".join(str(arg).replace("_", " ") for arg in args[:2] if isinstance(arg, str))
    return f"{name} ({details})" if details else name


# Reasons that come and go with every run of a task, so the app's log leaves them out.
ROUTINE_HOLDS = ("cooling down", "waiting for a conversion", "waiting to retry")


# Tasks whose setting is not named after them.
TASK_SETTINGS = {
    "auto_field_boost": "Auto_Field_Boost",
    "blender": "blender_enable",
    "collect_sprouts": "sprouts_enable",
    "collect_sticker_sprout": "sticker_sprout_watch",
}


def taskIsOn(taskId, settings, fieldSettings):
    """Whether the user turned the task on. The rules are also checked for tasks that are off."""
    kind, _, name = taskId.partition("_")
    if kind == "gather":
        return bool(gather_entries(settings, fieldSettings, name.replace("_", " ")))
    if kind == "badge":
        return bool(settings.get(setting_key(badge_id_from_task(taskId))))
    if taskId in TASK_SETTINGS:
        return bool(settings.get(TASK_SETTINGS[taskId]))
    return any(settings.get(key) for key in (taskId, name, f"{name}_quest", f"{taskId}_mode"))


def idle_wait(seconds, run_state):
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        state = run_state.value
        if state == 0:
            return
        if state == 6:
            if wait_while_paused():
                return
            if run_state.value == 6:
                time.sleep(0.05)
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.05, remaining))
    
def macro(status, logQueue, updateGUI, run, skipTask, presence=None, discordMessageQueue=None, planterCommandQueue=None, skipServer=None, signInPending=None, playerListQueue=None):
    from modules.screen.virtual_display import DisplayError
    app_log.setQueue(logQueue)
    try:
        _run_macro(status, logQueue, updateGUI, run, skipTask, presence, discordMessageQueue, planterCommandQueue, skipServer, signInPending, playerListQueue)
    except DisplayError as error:
        from modules.controls.keyboard import keyboard
        from modules.logging import log as logModule
        rejoin = False
        try:
            # A tripped PyAutoGUI fail-safe must not hide the display error below.
            for release in (keyboard.releaseMovement, mouse.mouseUp):
                try:
                    release()
                except Exception as releaseError:
                    terminal.warn(f"Could not release input after the display error: {releaseError}")
            if isinstance(error, virtual_display.DisplayWaitStopped):
                return
            # Closing Roblox is not a display failure. The app rejoins, as after a disconnect.
            try:
                rejoin = virtual_display.roblox_closed()
            except virtual_display.DisplayWaitStopped:
                return
            if not rejoin:
                settings = settingsManager.loadMacroProfile()["settings"]
                logger = logModule.log(
                    logQueue, logModule.delivery_uses_webhook(settings),
                    logModule.get_default_delivery_route(settings), False,
                    enableDiscordBot=logModule.delivery_uses_bot_messages(settings),
                    discordMessageQueue=discordMessageQueue,
                    routeSettings=logModule.build_route_settings(settings),
                    webhookTimeFormat=settings.get("webhook_time_format", 24),
                )
                logger.webhook("Virtual Display Error", str(error), "red", ping_category="ping_critical_errors")
                logModule.finishMessages()
        finally:
            if not rejoin:
                run.value = 0
        if rejoin:
            terminal.warn(f"Roblox closed, rejoining: {error}")
            sys.exit(virtual_display.ROBLOX_CLOSED_EXIT)
    finally:
        statistics.flush()


def requestWaiting(commands):
    """Whether a Discord command such as /collectplanter or /runtask is still in the queue."""
    return commands is not None and not commands.empty()


def requestName(command):
    """What a queued command asks for, as shown in messages."""
    action = command.get("action")
    if action == "collect":
        return f"collect {command.get('planter', '').replace('_', ' ').title()}"
    if action == "finditem":
        return f"find {command.get('item', '')}"
    if action == "gather":
        return f"gather in {command.get('field', '').title()}"
    return command.get("task", "").replace("_", " ").title()


def _run_macro(status, logQueue, updateGUI, run, skipTask, presence=None, discordMessageQueue=None, planterCommandQueue=None, skipServer=None, signInPending=None, playerListQueue=None):
    start_hang_watchdog(settingsManager.getUserDataPath(HANG_FILE))
    # An interrupt belongs to the task that was running when it was requested.
    # This is a fresh process, so any value left by a previous one is stale.
    take_interrupt(skipTask)
    # The same goes for a command one of them left in the queue: a later one would run it too.
    droppedRequests = []
    while requestWaiting(planterCommandQueue):
        droppedRequests.append(planterCommandQueue.get())
    startPlanterClock(run)

    # imported here so the GUI process, which only passes this function to the macro
    # process, doesn't load the macro package (OCR, cv2, Vision, pyautogui)
    import modules.macro as macroModule
    macro = macroModule.macro(status, logQueue, updateGUI, run, skipTask, presence, discordMessageQueue, skipServer, signInPending)
    altHostAuthorized = (
        macro.setdat.get("macro_mode", "normal") != "alt"
        or bool(macro.setdat.get("alt_mode_field_pending", False))
    )
    if macro.setdat.get("macro_mode", "normal") == "alt" and altHostAuthorized:
        settingsManager.saveProfileSetting("alt_mode_field_pending", False)
        macro.setdat["alt_mode_field_pending"] = False
    for command in droppedRequests:
        macro.logger.webhook("Request Dropped", f"The macro started again before it got to: {requestName(command)}. Send the command again if you still want it.", "orange")

    def postPlayerList(channels):
        try:
            message, images = capturePlayerList(lambda: run.value == 2)
            replies = []
            for number, image in enumerate(images, 1):
                path = f"playerList{number}.png"
                image.save(path, compress_level=1)
                replies.append((message if number == 1 else "", "bright green", path))
            replies = replies or [(message, "red", None)]
        except InterruptRequested:
            raise
        except Exception as error:
            terminal.exception("Could not capture the player list")
            replies = [(f"Could not capture the player list: {error}", "red", None)]
        for channel in channels:
            for message, color, path in replies:
                macro.logger.replyToChannel(channel, message, color, imagePath=path)

    def servePlayerList():
        """Answer waiting /players requests. Only call where the macro has no key sequence or dialog in progress."""
        if run.value == 2:
            channels = takePlayerListRequests(playerListQueue)
            if channels:
                postPlayerList(channels)

    macro.servePlayerList = servePlayerList

    #invert the regularMobTypesInFields dict
    #instead of storing mobs in field, store the fields associated with each mob
    regularMobData = {}
    for k,v in macroModule.regularMobTypesInFields.items():
        for x in v:
            if x in regularMobData:
                regularMobData[x].append(k)
            else:
                regularMobData[x] = [k]
    regularMobData["werewolf"] = ["pumpkin"]
    # Selected planters a drop could not find in the inventory, left out of drops until the macro restarts
    missingDropPlanters = set()
    bossCooldowns = macroModule.bossRespawnTimes
    
    taskCompleted = True
    questCache = {}
    questReadAt = {}
    missedRereads = set()

    def questReadStale(giver):
        return bool(questCache.get(giver)) and time.time() - questReadAt.get(giver, 0) >= QUEST_REREAD_SECONDS

    # Slots a nectar rule is holding back, so a due planter there doesn't keep cutting gathers short
    planterWaitUntil = {}
    plantersAtLastReading = None
    # Givers whose priority task left a non-empty quest cache entry that the next wipe keeps.
    freshQuestReads = set()
    emptyHandIns = {}
    # Quest givers left alone until the macro is restarted. Settings reload every pass, so they can't hold this.
    skippedQuestGivers = set()
    warnedBeeLocked = set()
    questScanScreens = None
    questScanOcrCache = {}
    macro.questGatherInterruptMobs = {}
    macro.questTaskWatchers = {}
    macro.deferredQuestObjectives = set()
    macro.completedQuestWatchTasks = set()
    macro.completedQuestWatchObjectives = set()
    macro.manualQuestNotices = {}
    macro.skippedBeesmasQuests = set()
    
    macro.start()
    lastIdleClick = time.time()

    # Task rules. A task without rules never reaches the tracker, so nothing is read or saved for it.
    try:
        with open(settingsManager.getUserDataPath("task_rule_history.json"), encoding="utf-8") as historyFile:
            ruleHistory = json.load(historyFile)
    except (OSError, ValueError):
        ruleHistory = {}
    ruleTracker = TaskRuleTracker(ruleHistory, getattr(macro, "conversions", 0))
    heldBy = {}  # task -> the rule last printed as holding it
    countedRuns = Counter()  # runs of each queue task; one Stop cuts off before it did anything is left out
    finishedCalls = set()  # (function name, args) of the collects that ran to the end
    runningTask = None  # the queue task being run, so its run can be recorded while it is still going
    countedThisPass = set()  # tasks whose run is already recorded; the fields of a regular mob are one run
    questRequiredTasks = {}  # giver -> queue tasks its quest asked for; their rules do not apply
    questSwitchedOn = {}  # giver -> settings its quest turned on for this pass

    def rememberQuestTasks(giver, requiredTasks):
        for task in requiredTasks or ():
            questRequiredTasks.setdefault(giver, set()).update((task, "kill_" + task, "collect_" + task))

    def switchOnQuestTasks(giver, requiredTasks):
        for task in requiredTasks:
            macro.setdat[task] = True
        questSwitchedOn.setdefault(giver, set()).update(requiredTasks)

    def dropQuestsTurnedOff():
        """Take back what a giver that is off now had turned on."""
        givers = set(quest_giver_order(macro.setdat))
        saved = savedSettings()
        for giver in [giver for giver in questSwitchedOn if giver not in givers]:
            tasks = questSwitchedOn.pop(giver)
            questRequiredTasks.pop(giver, None)
            for task in tasks.difference(*questSwitchedOn.values()):
                if task in saved:
                    macro.setdat[task] = saved[task]
                else:
                    macro.setdat.pop(task, None)
        # a scan registers these too, without switching anything on
        for task, watchers in macro.questTaskWatchers.items():
            macro.questTaskWatchers[task] = [watcher for watcher in watchers if watcher[0] in givers]
        for giver in [giver for giver in macro.questGatherInterruptMobs if giver not in givers]:
            del macro.questGatherInterruptMobs[giver]

    def isQuestRequired(taskId):
        questWantsCollect = getattr(macro, "questWantsCollect", None)
        return any(taskId in tasks for tasks in questRequiredTasks.values()) or (
            taskId.startswith("collect_") and callable(questWantsCollect) and questWantsCollect(taskId[8:]))

    def rulesFor(taskId):
        return effective_rules(taskId, macro.setdat)

    def ruleBlocked(taskId):
        if isQuestRequired(taskId) or not rulesFor(taskId):
            return False
        clock = time.localtime(time.time())
        reason = ruleTracker.reason(taskId, macro.setdat, now=time.time(), minute_of_day=clock.tm_hour * 60 + clock.tm_min,
                                    night=bool(macro.night), conversions=getattr(macro, "conversions", 0))
        told = reason if reason and taskIsOn(taskId, macro.setdat, macro.fieldSettings) else None
        if told and heldBy.get(taskId) != told:
            name = taskId.replace("_", " ")
            terminal.info(f"Holding {name} back: {reason}")
            if reason not in ROUTINE_HOLDS:
                app_log.tell("Task on hold", f"{name.capitalize()}: {reason}", "dark brown")
        heldBy[taskId] = told
        return reason is not None

    def waitsForGather(taskId):
        # Bug Run and Resources never gather, so the rule would stop the task from ever running there.
        return (not isQuestRequired(taskId) and macro.setdat.get("macro_mode", "normal") not in ("bug", "resources")
                and bool(rulesFor(taskId).get("before_gather")))

    def taskHeld(taskId):
        """Whether the rules keep this task from cutting into what is running now."""
        return ruleBlocked(taskId) or waitsForGather(taskId)

    macro.taskHeld = taskHeld

    def questUsesOwnTask(taskId):
        """Quest mode gets drops and nectar from the user's own tasks, with their rules and cooldowns."""
        return any(action.startswith(("loot_", "nectar_")) for _, action in macro.questTaskWatchers.get(taskId, ()))

    def recordRuleRun(taskId):
        if not rulesFor(taskId):
            return
        record = ruleTracker.finish_run if taskId in countedThisPass else ruleTracker.record_run
        record(taskId, time.time(), getattr(macro, "conversions", 0))
        countedThisPass.add(taskId)
        try:
            settingsManager.saveUserJson("task_rule_history.json", ruleTracker.history)
        except OSError as error:
            terminal.warn(f"Could not save the task rule history: {error}")

    def noteTaskRun(taskId):
        """A gather ran this task on the side, and its limits count that like a queued run."""
        countedThisPass.discard(taskId)
        recordRuleRun(taskId)

    macro.noteTaskRun = noteTaskRun

    chainedKills = set()  # mobs the current queue task walked on to, so their fields stay one run

    def chainKillHeld(mob):
        """Whether the rules keep a mob run from walking on to this mob."""
        taskId = "kill_" + mob
        return taskId != runningTask and taskId not in chainedKills and taskHeld(taskId)

    def noteChainedKill(mob):
        taskId = "kill_" + mob
        if taskId == runningTask or isQuestRequired(taskId):
            return
        (recordRuleRun if taskId in chainedKills else noteTaskRun)(taskId)
        chainedKills.add(taskId)

    macro.chainKillHeld = chainKillHeld
    macro.noteChainedKill = noteChainedKill

    def recordRunningTask():
        """Stop ends the process a second later, so a run is saved as soon as it counts."""
        if runningTask and runningTask not in countedThisPass:
            recordRuleRun(runningTask)

    def currentTasks(listTasks):
        """Each task once, from the list as it is after the one before, which can have saved settings."""
        offered = set()
        def mark(key):  # a slot is a place, which can hold another entry after a move during a gather
            return (key, len(gatheredEntries)) if key.startswith("slot:") else key
        while not passOver:
            key = next((key for key in listTasks() if mark(key) not in offered), None)
            if key is None:
                return
            offered.add(mark(key))
            yield key

    def listedTasks():
        nonlocal priorityOrder
        priorityOrder = get_task_list_order(macro.setdat)
        return priorityOrder

    def ruledTasks(listTasks):
        """The tasks the rules allow now, for the modes with their own loop. Each one that ran is recorded."""
        nonlocal runningTask
        for key in currentTasks(listTasks):
            taskId = gather_task_id(key, macro.setdat)
            if ruleBlocked(taskId):
                continue
            countedBefore = countedRuns[taskId]
            runningTask = taskId
            chainedKills.clear()
            yield key
            runningTask = None
            if countedRuns[taskId] != countedBefore:
                recordRuleRun(taskId)

    def planterPlacementReady():
        """Whether an empty planter slot can be placed right now."""
        plantersMode = macro.setdat.get("planters_mode", 0)
        if not plantersMode or macro.setdat.get("macro_mode", "normal") not in ("normal", "quest"):
            return False
        if plantersMode == 1:
            try:
                manual = normalizeManualPlanterData(settingsManager.loadUserLiteral("manualplanters.txt"))
            except Exception:
                manual = emptyManualPlanterData()
            for i in range(3):
                if manual["planters"][i]:
                    continue
                nextCycle = goToNextCycle(manual["cycles"][i], i)
                if not nextCycle:
                    continue
                planterToPlace = macro.setdat.get(f"cycle{nextCycle}_{i+1}_planter")
                fieldToPlace = macro.setdat.get(f"cycle{nextCycle}_{i+1}_field")
                otherPlanters = manual["planters"][:i] + manual["planters"][i+1:]
                otherFields = manual["fields"][:i] + manual["fields"][i+1:]
                if planterToPlace in otherPlanters or fieldToPlace in otherFields:
                    continue
                if slotMayAct(i, fieldToPlace, placing=True):
                    return True
            return False
        if plantersMode == 2:
            try:
                data = settingsManager.loadUserJson("auto_planters.json")
            except Exception:
                data = {}
            rows = data.get("planters", []) if isinstance(data, dict) else []
            if not isinstance(rows, list):
                rows = []
            maxPlanters = int(macro.setdat.get("auto_max_planters", 3) or 3)
            planted = sum(1 for row in rows if isinstance(row, dict) and row.get("planter"))
            if planted >= maxPlanters:
                return False
            return any(
                (i >= len(rows) or not (isinstance(rows[i], dict) and rows[i].get("planter")))
                and planterWaitUntil.get(i, 0) <= time.time()
                for i in range(min(3, maxPlanters))
            )
        return False

    def beforeGatherDue():
        """Whether any task set to run before_gather is actually enabled, unblocked, and due now."""
        if macro.setdat.get("macro_mode", "normal") != "normal":
            return False
        for task in get_task_list_order(macro.setdat):
            if not waitsForGather(task) or ruleBlocked(task) or not taskIsOn(task, macro.setdat, macro.fieldSettings):
                continue
            if task.startswith("collect_"):
                item = task[8:]
                if item == "sprouts":
                    if macro.sproutBeansReady():
                        return True
                elif item == "sticker_sprout":
                    if macro.stickerSproutReady():
                        return True
                elif item == "sticker_stack":
                    if macro.hasStickerStackRespawned():
                        return True
                elif item in macro.collectCooldowns:
                    if (macro.hasRespawned(item, macro.collectCooldowns[item])
                            and (item not in macroModule.fieldBoosterData
                                 or macro.hasRespawned("last_booster", macro.setdat["boost_seperate"] * 60))
                            and (item != "wreath" or isBackpackReadyForWreath())):
                        return True
                else:
                    return True
            elif task == "blender":
                if blenderDue(macro.setdat):
                    return True
            elif task == "planters":
                if planterPlacementReady() or cooldownTaskReady():
                    return True
            elif task.startswith("quest_"):
                giver = task[6:].replace("_", " ")
                if not questGiverSkipped(giver) and giver in quest_giver_order(macro.setdat) and canVisitQuestGiver(giver):
                    return True
            elif task.startswith("kill_"):
                mob = task[5:]
                if mob in regularMobData:
                    if any(macro.bugRunAllows(mob, field) and macro.hasMobRespawned(mob, field) for field in regularMobData[mob]):
                        return True
                elif mob == "stump_snail":
                    if not macro.stumpSnailHeld():
                        return True
                elif mob in bossCooldowns:
                    if not macro.bossHeld(mob) and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        return True
                else:
                    return True
            else:
                return True
        return False

    def tripBeforeNextGather():
        """Whether something that starts at the hive comes before the next gather. runTask() does most of these right after a gather."""
        mode = macro.setdat.get("macro_mode", "normal")
        return bool(
            beforeGatherDue()
            or viciousAttackAnnounced() or macro.stingerHuntDue() or macro.stumpTapDue() or macro.mondoHopped or macro.hasScheduledRejoinArrived()
            or ((mode != "quest" or macro.questTaskWatchers.get("mondo_buff")) and modeRuns("mondo_buff")
                and macro.setdat.get("mondo_buff") and macro.hasMondoRespawned())
            or (modeRuns("auto_field_boost") and macro.setdat.get("Auto_Field_Boost") and not macro.AFBLIMIT
                and (macro.AFBDiceReady() or macro.AFBGlitterReady())))

    def nextListField(taskIds, key, entries, entryNumber, finished=()):
        """The field the gather list goes to after this entry, or None when it isn't clear."""
        if is_field_alt(macro.setdat) or tripBeforeNextGather():
            return None  # a field alt goes where the main goes
        if entryNumber + 1 < len(entries):
            return entries[entryNumber + 1][0]
        if macro.setdat.get("macro_mode", "normal") != "field" and cooldownTaskReady():
            return None
        for other in taskIds[taskIds.index(key) + 1:]:
            taskId = gather_task_id(other, macro.setdat)
            if other in finished or ruleBlocked(taskId):
                continue
            # The check above doesn't know these
            if (taskId == "ant_challenge" and macro.setdat.get(taskId)
                    or taskId == "planters" and planterPlacementReady()
                    or taskId == "collect_sticker_sprout" and macro.stickerSproutReady()
                    or taskId.startswith("badge_") and taskIsOn(taskId, macro.setdat, macro.fieldSettings)):
                return None
            if taskId.startswith("quest_"):
                giver = taskId[6:].replace("_", " ")
                if not questGiverSkipped(giver) and giver in quest_giver_order(macro.setdat) and canVisitQuestGiver(giver):
                    return None
            if not taskId.startswith("gather_"):
                continue
            field = taskId[7:].replace("_", " ")
            if gather_entries(macro.setdat, macro.fieldSettings, field, queue_key=other, order=taskIds) and not leftToQuests(field):
                return None if macro.fireflyField(field) else field
        return None

    def leftToQuests(field):
        """Whether a quest gathers in this field, in quest order instead of the gather list's."""
        if macro.setdat.get("macro_mode", "normal") == "field":
            return False
        objectives = gatherObjectives()
        if any(obj["field"] == field for obj in objectives):
            return True
        selected = choose_quest_gather(objectives, macro.setdat, macro.questFieldSettings())
        return bool(selected) and selected["field"] == field

    def questGiverSkipped(giver):
        # A finished-with Beesmas quest only holds the giver back while nothing else is wanted from it.
        return giver in skippedQuestGivers or (
            giver in macro.skippedBeesmasQuests and macro.onlyBeesmasQuests(giver))

    def questGivers():
        """quest_giver_order without the givers whose rules hold them back."""
        return [giver for giver in quest_giver_order(macro.setdat)
                if not questGiverSkipped(giver)
                if not ruleBlocked("quest_" + giver.replace(" ", "_"))]

    def canVisitQuestGiver(giver, *readTimings):
        """Brown and Black Bear's hour between quests doesn't hold back their Beesmas quest when only that is done."""
        return macro.onlyBeesmasQuests(giver) or canClaimTimedBearQuest(giver, *readTimings)

    def clearCollectedPlanterState(command):
        nonlocal planterDataRaw
        mode = int(command.get("mode", 0) or 0)
        index = command.get("index")
        index = -1 if index is None or index == "" else int(index)
        if index < 0:
            return
        planter = command.get("planter", "")
        field = command.get("field", "")

        # The command waits in a queue while the macro keeps harvesting and replanting,
        # so the slot it names can already hold the next planter by the time it runs.
        # Clear the row that still holds this planter, and only when one does.
        def slotToClear(planterNames, fieldNames, preferIndex):
            if not isinstance(planterNames, list) or not isinstance(fieldNames, list):
                return None

            def clean(value):
                return str(value or "").strip().lower().replace("_", " ").replace("-", " ")

            def matches(slot):
                return (slot < len(planterNames) and slot < len(fieldNames)
                        and clean(planterNames[slot]) == clean(planter)
                        and clean(fieldNames[slot]) == clean(field))

            if matches(preferIndex):
                return preferIndex
            return next((slot for slot in range(len(planterNames)) if matches(slot)), None)

        def reportStaleSlot():
            macro.logger.webhook("", f"{str(planter).title()} is no longer in {str(field).title()}; its timer was already cleared", "dark brown")

        if mode == 1:
            try:
                with open(settingsManager.ensureUserFile("manualplanters.txt"), "r") as f:
                    raw = f.read().strip()
                planterData = normalizeManualPlanterData(ast.literal_eval(raw) if raw else {})
            except Exception as error:
                macro.logger.webhook("", f"Could not clear the collected planter's timer: {error}", "orange")
                return
            slot = slotToClear(planterData["planters"], planterData["fields"], index)
            if slot is None:
                reportStaleSlot()
                return
            for key in ("planters", "fields", "gatherFields"):
                planterData[key][slot] = ""
            planterData["harvestTimes"][slot] = 0
            settingsManager.saveUserLiteral("manualplanters.txt", planterData)
            # Keep the loop's copy of the file in step with the clear: the planter gather
            # fields are read from it later in this same pass.
            planterDataRaw = str(planterData)
        elif mode == 2:
            try:
                with open(settingsManager.ensureUserFile("auto_planters.json"), "r") as f:
                    autoData = json.load(f)
                planters = autoData.get("planters", []) if isinstance(autoData, dict) else []
            except Exception as error:
                macro.logger.webhook("", f"Could not clear the collected planter's timer: {error}", "orange")
                return
            if not isinstance(planters, list):
                macro.logger.webhook("", "Could not clear the collected planter's timer: auto planter state is malformed", "orange")
                return
            names = [row.get("planter", "") if isinstance(row, dict) else "" for row in planters]
            fields = [row.get("field", "") if isinstance(row, dict) else "" for row in planters]
            slot = slotToClear(names, fields, index)
            if slot is None:
                reportStaleSlot()
                return
            collected = planters[slot]
            bonusLoot.trackHarvest(planter, field, bonusLoot.fullyGrown(
                planter, field, collected.get("placed_time", 0), collected.get("natural_grow_duration") or None))
            planters[slot] = settingsManager.emptyAutoPlanterSlot()
            autoData["planters"] = planters
            settingsManager.saveUserJson("auto_planters.json", autoData)

    REQUEST_INTERRUPTS = (INTERRUPT_COLLECT_PLANTER, INTERRUPT_FIND_ITEM, INTERRUPT_RUN_TASK)
    activeRequests = [] # commands being served; one that arrives meanwhile is served on top of them

    def processPlanterCommandQueue():
        while requestWaiting(planterCommandQueue) and not is_stopped():
            command = planterCommandQueue.get()
            # Served now, so its interrupt must not cut off the next task. One that comes later still does.
            for action in REQUEST_INTERRUPTS:
                take_interrupt(skipTask, action)
            # The same command sent twice is done once. A repeated /gather starts its minutes again.
            if command in activeRequests and command.get("action") != "gather":
                continue
            activeRequests.append(command)
            try:
                serveRequest(command)
            finally:
                activeRequests.pop()

    def serveRequest(command):
        action = command.get("action")
        if action == "finditem":
            message, image = macro.findItemReport(command.get("item", ""))
            if image is None:
                macro.logger.webhook("", message, "red")
            else:
                image.save("findItem.png")
                macro.logger.webhook("", message, "bright green", imagePath="findItem.png")
        elif action in ("task", "gather"):
            runRequestedTask(command)
        elif action == "collect":
            planter = command.get("planter", "")
            field = command.get("field", "")
            if not planter or not field:
                return
            macro.logger.webhook("", f"Collect planter command received: {planter.title()} in {field.title()}", "orange")
            if runTask(macro.collectPlanter, args=(planter, field), resetAfter=False, allowAFB=False):
                clearCollectedPlanterState(command)
                macro.logger.webhook("", f"Collected {planter.title()} planter from {field.title()} and cleared its timer.", "bright green")

    gatherRequests = 0 # /gather requests so far; a newer one ends the one still gathering

    def runBooster(name):
        """Use a field booster, then gather in the field it boosted when that is on."""
        boostedField = runTask(macro.collect, args=(name,))
        # Field alts never gather their own boosted field, only the main's.
        if macro.setdat["gather_boosted"] and boostedField and not is_field_alt(macro.setdat):
            if macro.pineTapDue(boostedField):
                runTask(macro.tapField, args=("pine tree",), convertAfter=False)
            # Gather in boosted field for 15 minutes
            st = time.time()
            pausedAtStart = paused_seconds()
            boostedGather = ("gather", (boostedField,))
            skipsAtStart = skippedCalls.count(boostedGather)
            while run.value != 0 and skippedCalls.count(boostedGather) == skipsAtStart and time.time() - st - (paused_seconds() - pausedAtStart) < 15*60 \
                    and macro.setdat["gather_boosted"] and not passEnded():
                runTask(macro.gather, args=(boostedField,), resetAfter=False)

    gatheredEntries = []  # (number, identity) of each gather-list entry this pass has run

    def gatherEntriesInTurn(field, queueKey=None, listed=None):
        """Gather the field's entries, each with its own settings, looking them up again after each one.
        `listed` is (a function giving the gather list's tasks, the task these entries belong to), so that
        a gather can walk on to the next one."""
        ran = False
        while run.value != 0 and not passEnded():
            order = get_task_list_order(macro.setdat) # a move saved during the entry before can have split them
            unrun = waiting_entries(macro.setdat, gatheredEntries)
            waiting = [entry for entry in numbered_gather_entries(macro.setdat, macro.fieldSettings, field, queue_key=queueKey,
                                                                  order=order) if entry[0] in unrun]
            if not waiting:
                break
            number, entryField, entrySettings = waiting[0]
            gatheredEntries.append((number, entry_identity(macro.setdat, number)))
            # A field alt gathers in the main's field while the main has one, using that field's settings.
            mainField = main_field_for_alt(settingsManager.loadSettings(), time.time()) if is_field_alt(macro.setdat) else None
            if mainField:
                runTask(macro.gather, args=(mainField,), resetAfter=False)
                return True
            def nextField(current=(entryField, entrySettings)):
                if listed is None or passEnded():
                    return None
                listTasks, key = listed
                taskIds = listTasks()
                if key not in taskIds:
                    return None
                order = get_task_list_order(macro.setdat)
                unrun = waiting_entries(macro.setdat, gatheredEntries)
                rest = [entry[1:] for entry in numbered_gather_entries(macro.setdat, macro.fieldSettings, field,
                        queue_key=queueKey, order=order) if entry[0] in unrun]
                return nextListField(taskIds, key, [current, *rest], 0, executedTasks)
            runTask(macro.gather, args=(entryField, entrySettings, None, None, None, True, nextField), resetAfter=False)
            ran = True
        return ran

    def runRequestedTask(command):
        """Do what /runtask or /gather asked for, whatever its switch, timer and rules say."""
        nonlocal runningTask, gatherRequests
        name = command["field" if command["action"] == "gather" else "task"].replace("_", " ").title()
        if macro.setdat.get("macro_mode", "normal") in ("alt", "night"):
            macro.logger.webhook("Requested Task", f"{name} can't run in this macro mode", "orange")
            return
        if take_interrupt(skipTask, INTERRUPT_SKIP) == INTERRUPT_SKIP:
            # sent while the character was still resetting for this request
            macro.logger.webhook("Task Skipped", f"Skipped: {name}", "orange")
            return
        macro.logger.webhook("Requested Task", f"Starting: {name}", "orange")
        # Asked for by hand, so it does not use up a limit set in the task's rules and no quest holds it back.
        outerTask, runningTask = runningTask, None
        watchers, macro.questTaskWatchers = macro.questTaskWatchers, {}
        watched, macro.completedQuestWatchTasks = macro.completedQuestWatchTasks, set()
        try:
            if command["action"] == "gather":
                gatherRequests += 1
                gatherInField(command["field"], command.get("minutes"), gatherRequests)
            else:
                runTaskNow(command["task"])
        finally:
            runningTask = outerTask
            macro.questTaskWatchers = watchers
            macro.completedQuestWatchTasks = watched

    def gatherInField(field, minutes, request):
        """Gather until the minutes are over, a Skip or a newer request. Without minutes, gather once with the field's
        own settings. Infinite minutes repeat that, so the macro still converts and does what comes between tasks."""
        if not minutes:
            runTask(macro.gather, args=(field,), resetAfter=False)
            return
        startedAt, pausedAtStart = time.time(), paused_seconds()
        while run.value != 0 and request == gatherRequests:
            left = minutes * 60 - (time.time() - startedAt - (paused_seconds() - pausedAtStart))
            if left <= 0:
                return
            # Planting is off, as each repeat would use another Magic Bean.
            args = (field, {"plant_sprout": False, **({} if minutes == math.inf else {"mins": left / 60, "infinite_gather": False})})
            # The clock can stand still between two requests, so an earlier one may have had the same arguments.
            skipsBefore = skippedCalls.count(("gather", args))
            runTask(macro.gather, args=args, resetAfter=False)
            if skippedCalls.count(("gather", args)) != skipsBefore:
                return

    def runTaskNow(taskId):
        kind, _, name = taskId.partition("_")
        bosses = {"coconut_crab": "coconutCrab", "king_beetle": "kingBeetle", "tunnel_bear": "tunnelBear", "stump_snail": "stumpSnail"}
        if taskId == "ant_challenge":
            runTask(macro.antChallenge)
        elif name in bosses:
            runTask(getattr(macro, bosses[name]))
        elif kind == "kill":
            fieldsLeft = [field for field in mob_fields(name, macro.setdat) if macro.hasMobRespawned(name, field)]
            if not fieldsLeft:
                macro.logger.webhook("Requested Task", f"{name.replace('_', ' ').title()} is not back in any of its fields yet", "orange")
            for field in fieldsLeft:
                if not macro.hasMobRespawned(name, field):
                    continue  # killed on the way from an earlier field
                kill = ("killMob", (name, field))
                skipsBefore = skippedCalls.count(kill)
                runTask(macro.killMob, args=kill[1], convertAfter=False)
                if skippedCalls.count(kill) != skipsBefore or is_stopped():
                    return
        elif name in macroModule.fieldBoosterData:
            runBooster(name)
        elif name == "sticker_printer":
            runTask(macro.collectStickerPrinter)
        elif not macro.hasRespawned(name, 0):
            # no cooldown at all is only refused when the hotbar slot it needs is used up
            macro.logger.webhook("", f"{name.replace('_', ' ').title()} needs a hotbar slot that has no uses left", "orange")
        else:
            runTask(macro.collect, args=(name,))

    # Consecutive failures per task (keyed by function and its first two args), cleared when a gather finishes
    MAX_TASK_FAILURES = 3
    taskFailures = {}
    skippedCalls = [] #(function name, args) of each task the user skipped this pass

    #function to run a task
    #makes it easy to do any checks after a task is complete (like stinger hunt, rejoin every, etc)
    #capFailures: the task returns a falsy value when it fails, so it is skipped after MAX_TASK_FAILURES
    #failures in a row until the next gather
    def runTask(func = None, args = (), resetAfter = True, convertAfter = True, allowAFB = True, capFailures = False, countsAsRun = True):
        nonlocal taskCompleted, lastNectarRead, taskDepth
        # a harvest changes nectar, so the reading from before it is no use
        if func is not None and func == getattr(macro, "collectPlanter", None):
            lastNectarRead = None
        funcStarted = False
        funcFinished = False
        failureKey = (getattr(func, "__name__", ""), args[:2]) if capFailures else None
        if failureKey and taskFailures.get(failureKey, 0) >= MAX_TASK_FAILURES:
            return None
        cleanup = func is not None and func in (getattr(macro, "reset", None), getattr(macro, "closeQuestMenu", None))
        if passEnded() and not taskDepth and not cleanup:
            return None  # the next pass starts the new mode's or profile's tasks

        # between tasks only: a runTask from inside an armed task could be mid-walk or in a dialog
        if not interrupts_armed():
            servePlayerList()

        def watchedTaskKey():
            if func is None:
                return None
            functionName = getattr(func, "__name__", "")
            if functionName == "killMob" and args:
                return f"kill_{str(args[0]).replace(' ', '_')}"
            if functionName == "collect" and args:
                return f"collect_{str(args[0]).replace('-', '_').replace(' ', '_')}"
            if functionName == "feedBee" and args:
                return f"feed_{str(args[0]).replace(' ', '_')}"
            taskKeys = {
                "antChallenge": "ant_challenge",
                "coconutCrab": "kill_coconut_crab",
                "kingBeetle": "kill_king_beetle",
                "tunnelBear": "kill_tunnel_bear",
                "stumpSnail": "kill_stump_snail",
                "stingerHunt": "stinger_hunt",
                "shareJellyBeans": "use_jellybean",
            }
            return taskKeys.get(functionName)

        def handle_interrupt(action, returningFromGlitter=False):
            nonlocal taskCompleted
            macro.stickerSproutInterruptRequested = False
            macro.keyboard.releaseMovement()
            mouse.mouseUp()
            interrupted_status = status.value.replace('_', ' ').title() if status.value else "Current Task"
            macro.clear_task_status()
            taskCompleted = True
            freshQuestReads.clear()
            if action == INTERRUPT_SKIP:
                # a Skip after func finished was for the reset or a priority task that followed it
                if not funcFinished:
                    # one from before func started was for the task before it
                    if funcStarted:
                        skippedCalls.append((getattr(func, "__name__", ""), args))
                    if func == macro.gather and len(args) > 4 and args[4]:
                        macro.badgeGatherSkipped = True
                    elif func == macro.gather and len(args) > 2 and args[2]:
                        macro.questGatherOutcome = "skipped"
                        macro.deferredQuestObjectives.add(args[2]["id"])
                    else:
                        for giver, watchedAction in macro.questTaskWatchers.get(watchedTaskKey(), []):
                            objective = next((row for row in (macro.questObservations.get(giver) or [])
                                              if row["action"] == watchedAction and row["status"] != "complete"
                                              and row["id"] not in macro.deferredQuestObjectives), None)
                            if objective:
                                macro.deferredQuestObjectives.add(objective["id"])
                                break
                macro.logger.webhook("Task Skipped", f"Skipped: {interrupted_status}", "orange")
            elif action == INTERRUPT_RESET:
                macro.logger.webhook("Task Reset", f"Resetting and retrying: {interrupted_status}", "orange")
            elif action == INTERRUPT_AFB_REROLL:
                macro.logger.webhook("AFB Reroll", f"Reroll requested during: {interrupted_status}", "orange")
            elif action == INTERRUPT_COLLECT_PLANTER:
                macro.logger.webhook("Collect Planter", f"Collect planter requested during: {interrupted_status}", "orange")
            elif action == INTERRUPT_STICKER_SPROUT:
                macro.logger.webhook("Sticker Sprout", f"Interrupting {interrupted_status} to collect in Hive Hub", "orange")
            elif action == INTERRUPT_FIND_ITEM:
                macro.logger.webhook("Find Item", f"Inventory search requested during: {interrupted_status}", "orange")
            elif action == INTERRUPT_RUN_TASK:
                macro.logger.webhook("Requested Task", f"Interrupting: {interrupted_status}", "orange")
            if (getattr(func, "__name__", "") == "shareJellyBeans" or macro.location == "hive hub") and not is_stopped():
                # The Hive Hub has no hive to reset in and only its own field to gather; go back to the main game first.
                macro.rejoin(placeId=MAIN_GAME_PLACE_ID, claimHive=True)
            if returningFromGlitter:
                # AFB released its latch while unwinding. A refusal leaves dice due;
                # convert() must not start another boost before this action is handled.
                macro.afb = True
                try:
                    macro.reset(convert=True)
                finally:
                    macro.afb = False
            else:
                macro.reset(convert=True)
            # Also after another action: a /skip or /reset sent right after a request replaces its interrupt.
            gathersBefore = gatherRequests
            processPlanterCommandQueue()
            takeSavedSettings()

            def resumeRequest():
                """Do the request that was cut off, unless a newer /gather replaced it or it goes on by itself."""
                cutOff = activeRequests[-1] if activeRequests else {}
                if not cutOff or cutOff.get("minutes") or cutOff["action"] == "gather" and gatherRequests != gathersBefore:
                    return None
                if funcFinished and action != INTERRUPT_RESET:
                    return returnVal
                if is_stopped():
                    return None
                return runTask(func, args=args, resetAfter=resetAfter, convertAfter=convertAfter, allowAFB=allowAFB, capFailures=capFailures, countsAsRun=countsAsRun)

            if action in REQUEST_INTERRUPTS:
                return resumeRequest()
            if action == INTERRUPT_STICKER_SPROUT:
                nonlocal runningTask
                countedBefore, interrupted = countedRuns["collect_sticker_sprout"], runningTask
                runningTask = "collect_sticker_sprout"
                countedThisPass.discard(runningTask)
                runTask(macro.collectStickerSprout, resetAfter=False)
                runningTask = interrupted
                if countedRuns["collect_sticker_sprout"] != countedBefore:
                    recordRuleRun("collect_sticker_sprout")
                return resumeRequest()
            if action == INTERRUPT_AFB_REROLL:
                macro.AFBLIMIT = False
                macro.AFBglitter = False
                macro.cAFBglitter = False
                macro.cAFBDice = True
                macro.failed = False
                rebuffCooldown = macro.AFBRebuffSeconds()
                settingsManager.saveSettingFile("AFB_dice_cd", time.time() - rebuffCooldown, settingsManager.getUserDataPath("AFB.txt"))
                settingsManager.saveSettingFile("AFB_glitter_cd", time.time(), settingsManager.getUserDataPath("AFB.txt"))
                macro.AFB(gatherInterrupt=False)
                macro.cAFBDice = False
                return resumeRequest()
            if action == INTERRUPT_RESET and activeRequests:
                return resumeRequest()
            if action == INTERRUPT_RESET and func:
                return runTask(func, args=args, resetAfter=resetAfter, convertAfter=convertAfter, allowAFB=allowAFB, capFailures=capFailures, countsAsRun=countsAsRun)
            return None

        pending_action = take_interrupt(skipTask)
        if pending_action == INTERRUPT_SKIP:
            # A Skip that arrived while no task was armed does not belong to this task.
            macro.logger.webhook("Task Skipped", "No active task to skip", "orange")
            pending_action = INTERRUPT_NONE
        if pending_action == INTERRUPT_NONE and requestWaiting(planterCommandQueue) and not is_stopped():
            pending_action = INTERRUPT_RUN_TASK
        if pending_action != INTERRUPT_NONE:
            return handle_interrupt(pending_action)
        
        questWatchContext = None
        taskWatchKey = watchedTaskKey()
        if taskWatchKey and taskWatchKey in macro.completedQuestWatchTasks:
            return None
        watchers = macro.questTaskWatchers.get(taskWatchKey, [])
        if watchers:
            watchedRows = [row for giver, action in watchers for row in (macro.questObservations.get(giver) or [])
                           if row["action"] == action and row["status"] != "complete"]
            if watchedRows and all(row["id"] in macro.deferredQuestObjectives for row in watchedRows):
                return None

        # Only this task is interruptible. Rejoin, startup and menu scanning run
        # outside here with no handler, so they must not be handed an interrupt.
        arm_interrupts()
        previousOwner = interrupt_reset_owner.get()
        interrupt_reset_owner.set(macro)
        armed = True
        funcStarted = True
        try:
            if taskWatchKey:
                questWatchContext = macro.startQuestTaskWatch(taskWatchKey)
                if questWatchContext and questWatchContext.get("skip_task"):
                    # The watch just re-read the quest, so no cached read is still fresh.
                    freshQuestReads.clear()
                    questWatchContext = None
                    return None
            # No task has asked for an answer yet, so a Yes/No box here is a stray one.
            # The empty pass between loops has nothing to clear the way for. The hops start by joining
            # another server, and no game may be open to look at yet.
            if func is not None and getattr(func, "__name__", "") != "nightHop":
                macro.clearBlockingPopups()
            if func is not None and getattr(func, "__name__", "") not in STARTS_ANYWHERE and macro.location.startswith(("center ", "place ")):
                macro.reset(convert=True)
            # A task can change quest progress, so no read is reused past it.
            freshQuestReads.clear()
            if func:
                if func == macro.gather:
                    ruleTracker.gather_started(getattr(macro, "conversions", 0))
                worked = False

                def noteWork(name):
                    """func got as far as gathering, or saved the cooldown `name`."""
                    nonlocal worked
                    if name == "gather" and func != macro.gather:
                        # Clover and sprout tasks gather too, so the conversion rules wait after them as well.
                        ruleTracker.gather_started(getattr(macro, "conversions", 0))
                    # A conversion or rejoin on the way there saves a timing too, and is not the task.
                    if name == "gather" or (func != macro.gather and name not in ("convert_balloon", "rejoin_every", "mondo")):
                        worked = True
                        recordRunningTask()

                # a task run from inside another one hands the outer task its note back
                outerNote = getattr(macro, "noteWork", lambda name: None)
                macro.noteWork = noteWork
                label = taskLabel(func, args)
                terminal.info(f"Task started: {label}")
                startedAt = time.time()
                taskDepth += 1
                try:
                    returnVal = func(*args)
                except Exception as error:
                    reason = "interrupted" if isinstance(error, InterruptRequested) else type(error).__name__
                    terminal.info(f"Task ended early: {label}, after {terminal.duration(time.time() - startedAt)} ({reason})")
                    raise
                finally:
                    taskDepth -= 1
                    macro.noteWork = outerNote
                    # Skip and Reset raise out of func and still count. Stop only does after some work.
                    if countsAsRun and (worked or not is_stopped()):
                        countedRuns[runningTask] += 1
                        recordRunningTask()
                funcFinished = True
                terminal.info(f"Task ended: {label}, after {terminal.duration(time.time() - startedAt)}")
                funcName = getattr(func, "__name__", "")
                if funcName.startswith("collect"):  # other tasks take arguments a set cannot hold
                    finishedCalls.add((funcName, args[:1]))
                taskCompleted = True
                # Stamp placePlanter completion before finishQuestTaskWatch/reset/priority
                # tasks add delay. Gate on the function so a later runTask (for example
                # the gather after a placement) cannot overwrite the stamp.
                if func == macro.placePlanter and returnVal:
                    macro.lastTaskCompletedAt = time.time()
                if func == macro.gather:
                    taskFailures.clear()
                elif failureKey and returnVal:
                    taskFailures.pop(failureKey, None)
                elif failureKey and not is_stopped():
                    taskFailures[failureKey] = taskFailures.get(failureKey, 0) + 1
                    terminal.warn(f"{label} did not work, failure {taskFailures[failureKey]} of {MAX_TASK_FAILURES}")
                    if taskFailures[failureKey] == MAX_TASK_FAILURES:
                        macro.logger.webhook("", f"{func.__name__} failed {MAX_TASK_FAILURES} times in a row, skipping it until the next gather", "orange",
                                             appLog=("Skipping a task", f"{label.capitalize()} did not work {MAX_TASK_FAILURES} times in a row. The macro tries it again after the next gather."))
            else:
                returnVal = None
            if questWatchContext:
                if macro.finishQuestTaskWatch(questWatchContext):
                    macro.markQuestTaskWatchCompleted(questWatchContext)
                questWatchContext = None
            # After a place with a walk to a field, the player stays there and the next task decides whether to go home first
            staysForWalk = (not is_stopped() and convertAfter and getattr(func, "__name__", "") == "collect"
                            and macro.location.startswith("place ") and not tripBeforeNextGather() and macro.canWalkOn())
            if not is_stopped() and resetAfter and not staysForWalk:
                macro.reset(convert=convertAfter)
            takeSavedSettings()
            
            def goHomeForTrip():
                # a new mode or profile may start at the hive too
                if not is_stopped() and macro.location.startswith(("center ", "place ")) and (passOver or tripBeforeNextGather()):
                    macro.reset(convert=True)
            goHomeForTrip() # a gather that Mondo interrupted can end on mountain top too
            
            #do priority tasks
            # Quest and Alt modes stay isolated from priority tasks, except a Stinger Hunt or Mondo a quest needs.
            if not is_stopped() and viciousBeeIsOut():
                macro.closeQuestMenu()
                macro.stingerHunt()
                taskCompleted = True
                takeSavedSettings()
            if not is_stopped() and (
                (macro.setdat.get("macro_mode", "normal") not in ("quest", "alt", "night")
                 or macro.questTaskWatchers.get("mondo_buff"))
                and modeRuns("mondo_buff")
                and macro.setdat["mondo_buff"]
                and macro.hasMondoRespawned()
            ):
                macro.closeQuestMenu()
                macro.collectMondoBuff(mayStay=True)
                goHomeForTrip()
                taskCompleted = True
                takeSavedSettings()
            #hopped to find mondos and none is left this hour: go back to the private server
            if not is_stopped() and macro.mondoHopped and not macro.hasMondoRespawned():
                macro.mondoHopReturn()
                taskCompleted = True
            if not is_stopped() and macro.stumpTapDue():
                macro.closeQuestMenu()
                macro.tapField("stump")
                if not is_stopped():
                    macro.reset(convert=True)
                taskCompleted = True
            if not is_stopped() and macro.setdat.get("macro_mode", "normal") not in ("alt", "night") and not macro.mondoHopped and macro.hasScheduledRejoinArrived():
                if macro.rejoin("Rejoining (Scheduled)"):
                    macro.saveTiming("rejoin_every")
                taskCompleted = True
            
            #auto field boost (can be disabled per-call via allowAFB)
            if not is_stopped() and allowAFB and modeRuns("auto_field_boost") and macro.setdat["Auto_Field_Boost"] and not macro.AFBLIMIT:
                if macro.AFBDiceReady() or macro.AFBGlitterReady():
                    macro.AFB(gatherInterrupt=False)
                    taskCompleted = True
        except InterruptRequested as interrupt:
            interrupt_reset_owner.set(previousOwner)
            disarm_interrupts()
            armed = False
            interrupt.consume(skipTask)
            if questWatchContext:
                macro.finishQuestTaskWatch(questWatchContext, checkCompletion=False)
                questWatchContext = None
            return handle_interrupt(interrupt.action, interrupt.returningFromGlitter)
        finally:
            late_skip = False
            if armed:
                interrupt_reset_owner.set(previousOwner)
                disarm_interrupts()
                # Clear a Skip that arrived after the last checkpoint before any cleanup that could raise.
                late_skip = take_interrupt(skipTask, INTERRUPT_SKIP) == INTERRUPT_SKIP
            if questWatchContext:
                if macro.finishQuestTaskWatch(questWatchContext):
                    macro.markQuestTaskWatchCompleted(questWatchContext)
            if late_skip:
                macro.logger.webhook("Task Skipped", "Ignored late skip after task finished" if (funcFinished or func is None) else "Skipped: Current Task", "orange")

        # A hop's status belongs to its rejoin, which keeps it up between two Server Hop joins.
        if getattr(func, "__name__", "") != "nightHop":
            macro.clear_task_status()
        return returnVal
    

    def isBackpackReadyForWreath():
        try:
            current_backpack = macro.getBackpack()
            for _, field_settings in gather_entries(macro.setdat, macro.fieldSettings):
                threshold = field_settings.get("backpack", 100)
                try:
                    threshold = float(threshold)
                except Exception:
                    threshold = 100
                if current_backpack >= threshold:
                    return True
            return False
        except Exception:
            return False

    def switchOffQuestGiver(questGiver, persist=True):
        """persist=False skips the giver for this run only, leaving the profile setting on."""
        key = questGiver.replace(" ", "_") + "_quest"
        macro.setdat[key] = False
        if persist:
            settingsManager.saveProfileSetting(key, False)
        else:
            skippedQuestGivers.add(questGiver)
        macro.logger.webhook(f"{questGiver.title()}: no more quests",
                             "Switched this quest giver off." if persist else "Skipping this quest giver for this run.",
                             "light blue", ping_category="ping_quests", route_category="quests")

    def savedSettings():
        """The profile as saved: setdat also holds the tasks that quests have switched on."""
        profile = getattr(macro, "_loadedProfile", None)
        return profile["settings"] if isinstance(profile, dict) else macro.setdat

    def leftToPlayer(row):
        if row["kind"] in ("loot", "nectar"):
            return not loot_tasks(row, savedSettings())
        return blocked_beesmas_row(row, savedSettings(), getattr(macro, "fieldSettings", {}))

    def disableManualOnlyBeesmasQuest(questGiver):
        """Disable a Beesmas quest once every remaining row is manual."""
        allRows = macro.questObservations.get(questGiver) or []
        beesmasRows = [row for row in allRows if row["title"] in BEESMAS_QUESTS]
        if not beesmasRows:
            return False
        remaining = [row for row in beesmasRows if row["status"] != "complete"]
        if not remaining or not all(row["status"] == "incomplete" and row["kind"] == "manual" for row in remaining):
            return False
        titles = list(dict.fromkeys(row["title"] for row in beesmasRows))
        currentOff = savedSettings().get("quest_beesmas_off_tasks")
        currentOff = list(currentOff) if isinstance(currentOff, list) else []
        added = [key for key in dict.fromkeys(key for questTitle in titles
                                              for key in beesmas_quest_task_keys(questGiver, questTitle))
                 if key not in currentOff]
        if added:
            macro.setdat["quest_beesmas_off_tasks"] = currentOff + added
            macro._loadedProfile["settings"]["quest_beesmas_off_tasks"] = currentOff + added
            # The user may have switched profiles or edited the list since this pass loaded it.
            settingsManager.addToProfileList(macro._loadedProfile["profile"], "quest_beesmas_off_tasks", added)
        macro.skippedBeesmasQuests.add(questGiver)
        macro.questCards.get(questGiver, {}).pop(True, None)
        macro.questObservations[questGiver] = [row for row in allRows if row["title"] not in BEESMAS_QUESTS] or None
        if macro.onlyBeesmasQuests(questGiver):
            questCache.pop(questGiver, None)
        names = [manual_objective_name(row["action"]) for row in remaining]
        title = " & ".join(titles)
        notice = (title, tuple(names))
        if macro.manualQuestNotices.get(questGiver) != notice:
            macro.manualQuestNotices[questGiver] = notice
            macro.logger.webhook(f"{questGiver.title()} - {quest_title_label(title)}",
                                 "Only manual tasks left. Disabled this Beesmas quest:\n" + "\n".join(names),
                                 "light blue", ping_category="ping_quests", route_category="quests")
        return True

    def noticeManualObjectives(questGiver):
        """Tell the user once when everything left in a quest is theirs to do."""
        rows = [row for row in (macro.questObservations.get(questGiver) or []) if row["status"] != "complete"]
        if not rows or any(objective_allowed(row, macro.setdat) and not macro.questItemIsShort(row["id"])
                           and not leftToPlayer(row) for row in rows) \
                or all(row["status"] == "unknown" for row in rows):
            return
        names = [manual_objective_name(row["action"]) for row in rows]
        title = " & ".join(dict.fromkeys(row["title"] for row in rows))
        notice = (title, tuple(names))
        if macro.manualQuestNotices.get(questGiver) == notice:
            return
        macro.manualQuestNotices[questGiver] = notice
        macro.logger.webhook(f"{questGiver.title()} - {quest_title_label(title)}",
                             "Waiting on you for:\n" + "\n".join(names), "light blue",
                             ping_category="ping_quests", route_category="quests")

    askedForQuest = set()

    def handleQuest(questGiver, executeQuest=True, keepMenuOpen=False):
        nonlocal questScanScreens, questScanOcrCache, taskCompleted
        # Only Beesmas with no card still re-reads the log: a miss must not lock the giver out for the run.
        # askedForQuest + waiting below skips the visit without skipping later finds.
        reusable = questGiver in questCache and questCache[questGiver] is not None and not taskCompleted
        cached = reusable and not questReadStale(questGiver)
        previous = (questCache.get(questGiver), dict(macro.questCards.get(questGiver, {})),
                    macro.questObservations.get(questGiver))
        if cached:
            # The hour a finished quest was set aside for may have ended since the read.
            objectives = macro.pendingQuestRows(questGiver) if macro.questCards.get(questGiver) else questCache[questGiver]
        elif not executeQuest or questGiver not in macro.questCards:
            if questScanScreens is None:
                questScanScreens = macro.captureQuestScreenshots(keepOpen=keepMenuOpen)
                questScanOcrCache = {}
            objectives = macro.findQuest(questGiver, questScreens=questScanScreens, ocrCache=questScanOcrCache)
            if executeQuest and objectives is None:
                objectives = macro.findQuest(questGiver)
        else:
            objectives = macro.findQuest(questGiver)
        if reusable and not cached and objectives is None and questGiver not in missedRereads:
            # One missed reread isn't a reason to visit the giver: keep the last read until the next one
            missedRereads.add(questGiver)
            objectives, macro.questCards[questGiver], macro.questObservations[questGiver] = previous
        elif not cached:
            missedRereads.discard(questGiver)
        questCache[questGiver] = objectives
        if not cached:
            questReadAt[questGiver] = time.time()
        title = (getattr(macro, "_last_quest_title", {}) or {}).get(questGiver, "")
        cards = macro.questCards.get(questGiver, {})
        if macro.setdat.get("ignore_petal_quests", False) and title in HARDCODED_PETAL_IGNORE_TITLES:
            # Only a Beesmas quest beside the petal one is still worked on
            cards.pop(False, None)
            macro.questObservations[questGiver] = [row for row in (macro.questObservations.get(questGiver) or [])
                                                   if row["title"] in BEESMAS_QUESTS] or None
            if not macro.questObservations[questGiver]:
                return [], []
            objectives = macro.pendingQuestRows(questGiver)
        # Ask for the normal quest missing beside a Beesmas one: once per run, or when a timed bear's hour is up.
        # Only Beesmas leaves normals alone, so never visit just to fill that gap.
        normalMissing = (not macro.onlyBeesmasQuests(questGiver)
                         and cards.get(False, True) is None and cards.get(True) is not None and (
            time.time() - macro.getTiming(f"{questGiver.replace(' ', '_')}_quest_cd") >= 60 * 60
            if questGiver in ("brown bear", "black bear") else questGiver not in askedForQuest))
        waiting = objectives is None and [] in cards.values()  # finished, but set aside for now
        if objectives is None and questGiver in askedForQuest and macro.onlyBeesmasQuests(questGiver):
            waiting = True  # already asked; the quest log just could not be read
        # Talking with no Beesmas card accepts whatever the giver offers, often a normal quest.
        # Mark the giver asked and leave the log alone until a Beesmas card shows up (or needs handing in).
        if (executeQuest and macro.onlyBeesmasQuests(questGiver) and objectives is None
                and not waiting and not normalMissing):
            askedForQuest.add(questGiver)
            return [], []
        if executeQuest and ((not objectives and not waiting) or normalMissing) and canVisitQuestGiver(questGiver):
            if normalMissing:
                askedForQuest.add(questGiver)
            submitting = objectives == []
            taskCompleted = True
            freshQuestReads.clear()
            if macro.location.startswith(("center ", "place ")):
                macro.reset(convert=True)
            objectives = macro.getNewQuest(questGiver, submitting)
            questScanScreens = None  # the talk changed the log
            if objectives is False:
                # Stop or an unreachable giver aborted before the hand-in; keep
                # the cached quest and do not count it as completed.
                return [], []
            if macro.onlyBeesmasQuests(questGiver):
                askedForQuest.add(questGiver)
            declined = objectives == HAND_IN_DECLINED
            if declined:
                objectives = macro.setAsideDeclinedQuest(questGiver)
            if declined and not objectives:
                # The quest stays complete, so going back would only bring the same question.
                # Carry on with no objectives, which drops everything watched for this giver.
                skippedQuestGivers.add(questGiver)
                macro.questObservations[questGiver] = None
                objectives = []
            elif submitting and not declined:
                macro.hourlyReport.addHourlyStat("quests_completed", 1)
            # A fixed list of quests ended: the giver was reached and has nothing more to hand out.
            # Off in the profile after the last quest of its list. A Beesmas hand-in, or three hand-ins in a row,
            # that brought nothing only skips the giver for this run (a read can miss, a quest can be locked).
            if (objectives is None and questGiver in FIXED_LINE_GIVERS and not is_stopped()
                    and macro.findQuest(questGiver) is None and not is_stopped()
                    and [] not in macro.questCards.get(questGiver, {}).values()):
                emptyHandIns[questGiver] = emptyHandIns.get(questGiver, 0) + 1
                action = empty_hand_in_switch_off(title, list(quest_data[questGiver])[-1], submitting,
                                                  emptyHandIns[questGiver])
                if action:
                    switchOffQuestGiver(questGiver, persist=action == "off")
            else:
                emptyHandIns.pop(questGiver, None)
            questCache.pop(questGiver, None)
            macro.completedQuestWatchTasks.clear()
            macro.completedQuestWatchObjectives.clear()
        if disableManualOnlyBeesmasQuest(questGiver):
            if not macro.questObservations.get(questGiver):
                questCache.pop(questGiver, None)
                macro.questGatherInterruptMobs.pop(questGiver, None)
                for task, watchers in macro.questTaskWatchers.items():
                    macro.questTaskWatchers[task] = [watcher for watcher in watchers if watcher[0] != questGiver]
                return [], []
            objectives = macro.pendingQuestRows(questGiver)
            questCache[questGiver] = objectives
        noticeManualObjectives(questGiver)
        requiredTasks, feeds = [], []
        macro.questGatherInterruptMobs.pop(questGiver, None)
        for task, watchers in macro.questTaskWatchers.items():
            macro.questTaskWatchers[task] = [watcher for watcher in watchers if watcher[0] != questGiver]
        # Where both quests want the same thing, the normal one decides
        rowFor = {row["action"]: row for row in reversed(macro.questObservations.get(questGiver) or []) if row["status"] != "complete"}
        for objective in objectives or []:
            row = rowFor.get(objective)
            if row and leftToPlayer(row):
                continue
            kind, _, target = objective.partition("_")
            tasks = []
            if kind in ("loot", "nectar"):
                # In quest mode these run from the task queue, which needs the user's own server.
                for task in loot_tasks(row, savedSettings()) if row else ():
                    if task == "blender_quest_craft":
                        requiredTasks.append(task)
                    else:
                        macro.questTaskWatchers.setdefault(task, []).append((questGiver, objective))
                continue
            if kind == "kill":
                mob = kill_objective_mob(objective)
                mob = {"kingbeetle": "king_beetle", "tunnelbear": "tunnel_bear"}.get(mob, mob)
                if "ant" in mob and mob != "mantis":
                    tasks = ["ant_challenge", "ant_pass_dispenser"]
                else:
                    tasks = [mob]
                    if mob in regularMobData:
                        macro.questGatherInterruptMobs.setdefault(questGiver, set()).add(mob)
                watchTask = "kill_" + mob
            elif objective in ("collect_sprouts", "collect_moon-sprouts"):
                # Normal mode already runs the configured sprout task in the queue.
                if macro.setdat.get("macro_mode") == "quest":
                    tasks = ["sprouts"]
                watchTask = "collect_sprouts"
            elif kind == "collect" and target == "field-booster":
                tasks = ["field_booster"]
                watchTask = None
            elif kind == "collect":
                tasks = [target.replace("-", "_")]
                watchTask = "collect_" + tasks[0]
            elif kind == "feed" and macro.setdat.get("quest_feed_bees", True):
                amount, item = target.split("_", 1)
                feeds.append((item, 25 if amount == "*" else int(amount)))
                watchTask = "feed_" + item.replace(" ", "_")
            elif quest_uses_ant_challenge(objective, macro.setdat):
                tasks = ["ant_challenge", "ant_pass_dispenser"]
                watchTask = objective
            elif kind == "use" and target.endswith("jellybean") and macro.setdat.get("quest_use_jelly_beans"):
                tasks = ["jelly_beans"]
                watchTask = "use_jellybean"
            elif kind == "donate" and macro.setdat.get("quest_donate_wind_shrine"):
                macro.questTaskWatchers.setdefault("collect_wind_shrine", []).append((questGiver, objective))
                continue
            elif kind == "craft" and macro.setdat.get(QUEST_BLENDER_SETTING, "none") != "none":
                tasks = ["blender_quest_craft"]
                watchTask = None
            elif kind == "pairs" and macro.setdat.get("quest_play_memory_match"):
                for task in ("collect_memory_match", "collect_mega_memory_match", "collect_extreme_memory_match"):
                    macro.questTaskWatchers.setdefault(task, []).append((questGiver, objective))
                continue
            else:
                continue
            if row and row["title"] in BEESMAS_QUESTS and "ant_challenge" in tasks:
                tasks = [task for task in tasks if savedSettings().get(task)]
            requiredTasks.extend(tasks)
            if watchTask:
                macro.questTaskWatchers.setdefault(watchTask, []).append((questGiver, objective))
            if "ant_challenge" in tasks:
                for task in ("ant_challenge", "collect_ant_pass_dispenser"):
                    macro.questTaskWatchers.setdefault(task, []).append((questGiver, objective))
        return list(dict.fromkeys(requiredTasks)), feeds

    def questCraftRows():
        return macro.pendingQuestObjectives("craft") + [
            row for row in macro.pendingQuestObjectives("loot") if "blender_quest_craft" in loot_tasks(row, savedSettings())]

    def antChallengeReady():
        # Out of passes a moment ago: leave the loop free to wait or gather.
        return time.time() - macro.questCollectBackoff.get("ant_challenge", float("-inf")) >= 30 * 60

    def runQuestSupportTasks(giver, requiredTasks, supported):
        """
        Run non-gather quest requirements directly. Quest-only mode bypasses the
        normal priority queue, so enabling these settings is not enough there.
        """
        nonlocal taskCompleted
        for taskName in dict.fromkeys(requiredTasks):
            if passEnded() or giver not in quest_giver_order(macro.setdat):
                return
            if taskName in supported:
                continue
            supported.add(taskName)
            if taskName == "ant_challenge":
                if antChallengeReady():
                    runTask(macro.antChallenge, resetAfter=False)
                    taskCompleted = True
                continue

            if taskName in macroModule.collectData or taskName in macroModule.fieldBoosterData:
                if taskName in macro.collectCooldowns and macro.hasRespawned(taskName, macro.collectCooldowns[taskName]):
                    runTask(macro.collect, args=(taskName,))
                    taskCompleted = True
                continue

            if taskName == "sprouts":
                # With nothing to plant yet, leave the loop free to wait or gather.
                if macro.sproutBeansReady():
                    runTask(macro.collectSprouts, resetAfter=False)
                continue

            if taskName == "jelly_beans":
                # Rows backed off for a while are not worth a trip; leave the loop free to wait or gather.
                if macro.pendingJellyBeanRows():
                    runTask(macro.shareJellyBeans, resetAfter=False)
                    taskCompleted = True
                continue

            if taskName == "field_booster":
                # Any booster counts, so take whichever is off cooldown.
                ready = [name for name in macroModule.fieldBoosterData if macro.hasRespawned(name, macro.collectCooldowns[name])]
                if ready:
                    runTask(macro.collect, args=(ready[0],))
                    taskCompleted = True
                continue

            if taskName == "blender_quest_craft":
                rows = questCraftRows()
                blenderData = loadBlenderData()
                if rows and time.time() >= blenderData["collectTime"]:
                    craft = (macro.setdat[QUEST_BLENDER_SETTING], macro.questItemsLeft(rows[0]))
                    collectTimeBefore = blenderData["collectTime"]
                    runTask(macro.blender, args=(blenderData, craft))
                    # A craft that started moves the collect time; if it did not, leave the row alone for a while.
                    if loadBlenderData()["collectTime"] == collectTimeBefore:
                        macro.questItemShort[rows[0]["id"]] = time.time()
                    taskCompleted = True
                continue

            if taskName in ("king_beetle", "tunnel_bear"):
                if not macro.bossHeld(taskName) and macro.hasRespawned(taskName, bossCooldowns[taskName], applyMobRespawnBonus=True):
                    runTask(macro.kingBeetle if taskName == "king_beetle" else macro.tunnelBear)
                    taskCompleted = True
                continue

            if taskName in regularMobData:
                killedInAnyField = False
                for field in regularMobData[taskName]:
                    if ("killMob", (taskName, field)) not in skippedCalls and macro.hasMobRespawned(taskName, field):
                        runTask(macro.killMob, args=(taskName, field,), convertAfter=False)
                        killedInAnyField = True
                if killedInAnyField:
                    taskCompleted = True

    def runReadyQuestInterruptMobs():
        """Kill ready quest mobs before the normal task queue starts gathering."""
        readyMobs = []
        seenMobFields = set()
        for questGiver, mobs in macro.questGatherInterruptMobs.items():
            interruptKey = f"{questGiver.replace(' ', '_')}_quest_gather_interrupt"
            if not macro.setdat.get(interruptKey, False):
                continue
            for mob in mobs:
                for field in regularMobData.get(mob, []):
                    mobField = (mob, field)
                    if mobField in seenMobFields or not macro.hasMobRespawned(mob, field):
                        continue
                    seenMobFields.add(mobField)
                    readyMobs.append(mobField)

        if not readyMobs:
            return

        mobNames = ", ".join(sorted({mob.replace("_", " ").title() for mob, _ in readyMobs}))
        macro.logger.webhook("Quest mobs ready", f"Running before quest gathering: {mobNames}", "light blue")
        for mob, field in readyMobs:
            # Recheck because an earlier field run can update shared mob timings.
            if macro.hasMobRespawned(mob, field):
                runTask(macro.killMob, args=(mob, field), convertAfter=False)

    def viciousAttackAnnounced():
        """True for a while after the game said a Vicious Bee is attacking, whatever the time of day."""
        # Read once: the background reader can clear it at any moment.
        attackedAt = (getattr(macro, "_viciousAttackTarget", None) or (None, 0))[1]
        return bool(time.time() - attackedAt <= 180 and macro.vicFields and macro.stingerHuntOn())

    def viciousBeeIsOut():
        return viciousAttackAnnounced() or macro.stingerHuntDue() and macro.confirmNight()

    def modeRuns(taskId):
        return settingsManager.modeRunsTask(macro.setdat.get("macro_mode", "normal"), taskId)

    def get_task_list_order(settings):
        task_list = settings.get("task_list", None)
        if not isinstance(task_list, list):
            task_list = settings.get("task_queue", None)
        if not isinstance(task_list, list):
            task_list = settings.get("task_priority_order", [])
        return [key for key in task_list if gather_task_id(key, settings) and modeRuns(gather_task_id(key, settings))]

    def completedQuestGivers():
        """Givers whose last quest-menu read showed a quest with every objective complete, in giver order."""
        return [giver for giver in questGivers()
                if canVisitQuestGiver(giver) and macro.questObservations.get(giver) and macro.pendingQuestRows(giver) == []]

    def gatherObjectives():
        return [objective for giver in questGivers()
                for objective in (getattr(macro, "questObservations", {}).get(giver) or [])
                if is_gather_objective(objective, macro.setdat) and objective["status"] != "complete"
                and objective["id"] not in macro.deferredQuestObjectives and not macro.questItemIsShort(objective["id"])
                and not leftToPlayer(objective)
                # Item rows only need a trip while there is something to use.
                and (objective["kind"] != "use" or (objective["status"] == "incomplete" and macro.questItemsLeft(objective) > 0))]

    def questGathersSkipped():
        """Whether every quest gather left is in a field quests are keeping out of after a death."""
        objectives = gatherObjectives()
        return bool(objectives) and choose_quest_gather(objectives, macro.setdat, macro.questFieldSettings()) is None \
            and choose_quest_gather(objectives, macro.setdat, macro.fieldSettings) is not None

    def runQuestGathers():
        nonlocal questScanScreens, questScanOcrCache, taskCompleted
        # Scanning the quests again counts as a task, so it would keep the idle wait and cooldown gather from running.
        if not gatherObjectives() or questGathersSkipped():
            return []
        attempted = set()
        gathered = []
        currentField = None
        # With the quest menu kept open, a scan leaves it open for the gather it picks.
        keepMenuOpen = macro.setdat.get("quest_progress_watch", False)
        # Support tasks and quest claims may have changed progress since the first scan.
        questCache.clear()
        freshQuestReads.clear()
        questScanScreens = None
        macro.questReads = {}
        questScanOcrCache = {}
        taskCompleted = False
        def scanQuestProgress():
            for giver in questGivers():
                if canVisitQuestGiver(giver):
                    handleQuest(giver, executeQuest=False, keepMenuOpen=keepMenuOpen)

        runTask(scanQuestProgress, resetAfter=False, allowAFB=False)
        turnedIn = set()
        while run.value != 0 and not passEnded():
            # A finished quest is handed in before more gathering, including for the quest it hands out.
            for giver in completedQuestGivers():
                if giver in turnedIn:
                    continue
                turnedIn.add(giver)
                handed = runTask(handleQuest, args=(giver,), resetAfter=False, allowAFB=False)
                if handed is None:
                    continue  # interrupted; the finished quest is retried on the next pass
                requiredTasks, _ = handed
                switchOnQuestTasks(giver, requiredTasks)
                rememberQuestTasks(giver, requiredTasks)
                # The quest it handed out is new work: it keeps no skips and can be turned in later.
                for skipped in (attempted, macro.deferredQuestObjectives):
                    skipped.difference_update([objectiveId for objectiveId in skipped if objectiveId[0] == giver])
                if giver not in completedQuestGivers():
                    turnedIn.discard(giver)
            pending = [obj for obj in gatherObjectives() if obj["id"] not in attempted]
            selected = choose_quest_gather(pending, macro.setdat, macro.questFieldSettings(), currentField)
            if selected is None:
                break
            objective = selected["objective"]
            field = selected["field"]
            beforeGather = {giver: list(rows or []) for giver, rows in macro.questObservations.items()}
            runBeforeGather()
            macro.questGatherOutcome = None
            macro.logger.webhook("Quest gathering",
                f"{objective['giver'].title()}: {objective['action'].replace('_', ' ')} in {field.title()} "
                f"with {selected['settings']['shape']} ({macro.setdat.get('quest_scheduling', 'quest giver priority')})",
                "light blue", route_category="quests")
            affected = {obj["giver"] for obj in pending
                        if field in allowed_fields(obj, macro.setdat, macro.fieldSettings)}
            refreshedAt = None

            def noteAttempt():
                if macro.questGatherOutcome in ("complete", "skipped", "unreadable"):
                    attempted.add(objective["id"])
                else:
                    # A time/backpack limit finishes this shared attempt, never its objectives.
                    attempted.update(obj["id"] for obj in selected["objectives"])

            def refreshQuestProgress(keepOpen=keepMenuOpen):
                nonlocal refreshedAt
                screens = macro.captureQuestScreenshots(keepOpen=keepOpen)
                ocrCache = {}
                for giver in affected:
                    previous = macro.questObservations.get(giver) or beforeGather.get(giver, [])
                    found = None
                    try:
                        found = macro.findQuest(giver, questScreens=screens, logDetection=False, ocrCache=ocrCache)
                        if found is None:
                            found = macro.findQuest(giver, logDetection=False)
                    finally:
                        if found is None:
                            macro.questObservations[giver] = [{**obj, "status": "unknown"} for obj in previous]
                            macro.logger.webhook("Quest progress unreadable",
                                f"Could not refresh {giver.title()}. Remaining objectives will retry before gathering.",
                                "orange", route_category="quests")
                refreshedAt = time.time()

            def nextQuestField():
                """The field quests gather in next, or None when there is a trip to make first."""
                if tripBeforeNextGather():
                    return None
                noteAttempt()
                if affected:
                    refreshQuestProgress(keepOpen=False)
                if any(giver not in turnedIn for giver in completedQuestGivers()):
                    return None
                following = choose_quest_gather([obj for obj in gatherObjectives() if obj["id"] not in attempted],
                                                macro.setdat, macro.questFieldSettings(), field)
                return following and following["field"]

            runTask(macro.gather, args=(field, selected["settings"], objective, None, None, False, nextQuestField), resetAfter=False)
            if run.value == 0:
                break
            currentField = field
            if field not in gathered:
                gathered.append(field)
            noteAttempt()
            # A Reset on the way home gathers again after the quests were read
            if affected and (refreshedAt is None or macro.gatherCalledAt > refreshedAt):
                runTask(refreshQuestProgress, resetAfter=False, allowAFB=False)
            questCache.clear()
            freshQuestReads.clear()
            questScanScreens = None
            macro.questReads = {}
            questScanOcrCache = {}
        # Nothing was picked to use the menu a scan left open.
        if macro.questMenuOpen:
            runTask(macro.closeQuestMenu, resetAfter=False, allowAFB=False)
        return gathered

    # Grandmaster is the last tier, so a badge that has it isn't scanned again until the next start.
    finishedBadges = set()
    # Grandmaster claims that couldn't be confirmed. They get one more try in case the click missed.
    claimedGrandmasters = set()

    def handleBadge(badgeId):
        """Claim a badge tier if it's ready, then gather in its field per the Badges tab."""
        entry = get_badge(badgeId)
        display = entry["display_name"]
        field = resolve_gather_field(badgeId, macro.setdat.get("badge_honey_hive_color", "mixed"))
        until = macro.setdat.get("badge_gather_until", "time")
        overrides = gather_overrides(macro.setdat, entry, field)

        def scanAndClaim():
            """Returns the badge's state after claiming, or None if it can't be read."""
            info = macro.findBadge(badgeId, keepBadgeMenuOpen=True)
            if info is None:
                return
            beforeTier = info["tier"]
            confirmed = True
            if info["status"] == "claimable":
                info = macro.claimBadgeReward(badgeId, info)
                # Grandmaster stays Complete! after its claim, so it counts as finished.
                # A Hotshot claim can leave Grandmaster ready to claim, which isn't finished yet.
                if info["status"] == "claimable" and beforeTier == "grandmaster":
                    confirmed = badgeId in claimedGrandmasters
                    claimedGrandmasters.add(badgeId)
                    info = {**info, "status": "done"}
            if info["status"] == "done" and confirmed:
                finishedBadges.add(badgeId)
            macro.closeQuestMenu()
            macro.moveMouseToDefault()
            return info

        info = runTask(scanAndClaim, resetAfter=False, allowAFB=False, countsAsRun=False)
        if info is None:
            return
        if info["status"] == "not_found":
            macro.logger.webhook("Badge", f"{display} not found in the badge menu", "orange", "screen", route_category="badges")
            return
        if info["status"] == "done":
            macro.logger.webhook("Badge", f"{display} is complete" + (", so it won't be checked again until the next start" if badgeId in finishedBadges else ""), "light green", route_category="badges")
            return
        startTier = info["tier"]
        # Badge level gathers again, after each backpack, until the tier changes.
        for _ in range(40 if until == "badge_level" else 1):
            runBeforeGather()
            macro.logger.webhook("Badge gathering", f"{display} in {field.title()}", "light blue", route_category="badges")
            macro.badgeGatherSkipped = False
            runTask(macro.gather, args=(field, overrides, None, None, badgeId), resetAfter=False)
            # A skipped gather moves on to the next task instead of gathering again.
            if run.value == 0 or macro.badgeGatherSkipped:
                return
            info = runTask(scanAndClaim, resetAfter=False, allowAFB=False, countsAsRun=False)
            if run.value == 0 or info is None or info["status"] in ("not_found", "done") or info["tier"] != startTier:
                break

    lastProfileCheck = float("-inf")

    # (time, values) of the last buff bar reading that worked
    lastNectarRead = None

    def readNectar():
        '''Read the five nectars off the buff bar and keep them for the forecast, or None'''
        nonlocal lastNectarRead
        try:
            values = planterPlan.readNectar(macro.buffDetector)
            lastNectarRead = (time.time(), values)
        except Exception as error:
            terminal.warn(f"Could not read nectar: {error}")
            return None
        try:
            planterPlan.saveNectarReading(values)
        except Exception as error:
            terminal.warn(f"Could not save the nectar reading: {error}")
        return values

    def refreshNectarReading():
        '''Read again once the planters change or the saved reading is ten minutes old'''
        nonlocal plantersAtLastReading
        try:
            planters = planterPlan.placedPlanters(macro.setdat)
            reading = planterPlan.loadNectarReading()
            if planters != plantersAtLastReading or not reading or time.time() - reading["time"] >= 600:
                # a failed read is tried again after the next pass
                if readNectar() is not None:
                    plantersAtLastReading = planters
        except Exception as error:
            terminal.warn(f"Could not update the nectar forecast: {error}")

    def slotMayAct(slot, field, placing):
        '''Whether the slot's rule lets the macro harvest from it, or place into it, now'''
        rule = planterPlan.rule(macro.setdat, slot)
        if rule == "leftover":
            return not cooldownTaskReady(planters=False)
        if rule != "nectar":
            return True
        nectar = planterPlan.FIELD_NECTAR.get(field)
        # a waiting slot is asked every pass, and nectar barely moves in a minute
        if lastNectarRead and time.time() - lastNectarRead[0] < 60:
            values = lastNectarRead[1]
        else:
            values = readNectar()
        if values is None or nectar is None:
            # act on a failed read, but a threshold of 0 never places
            return not (placing and planterPlan.nectarThreshold(macro.setdat) <= 0)
        percent = values[nectar]
        if placing:
            try:
                percent += sum(gain for _, otherField, _, gain in planterPlan.placedPlanters(macro.setdat)
                               if planterPlan.FIELD_NECTAR.get(otherField) == nectar)
            except Exception as error:
                terminal.warn(f"Could not count the planted nectar: {error}")
        if percent < planterPlan.nectarThreshold(macro.setdat):
            return True
        if planterWaitUntil.get(slot, 0) <= time.time():
            macro.logger.webhook("", f"Planter slot {slot+1} is waiting: {nectar.title()} nectar is at {percent:.0f}%", "dark brown")
        planterWaitUntil[slot] = time.time() + 600
        return False

    def cooldownTaskReady(planters=True):
        nonlocal lastProfileCheck
        #gather polls this every pattern loop; rereading the profile files that often is wasted disk work
        if planters and time.monotonic() - lastProfileCheck >= 5:
            lastProfileCheck = time.monotonic()
            profile = settingsManager.loadMacroProfile()
            if (profile["profile"] != macro._loadedProfile["profile"]
                    or profile["settings"] != macro._loadedProfile["settings"]
                    or profile["fields"] != macro._loadedProfile["fields"]):
                return True
        with macro.timingSnapshot():
            if macro.hasScheduledRejoinArrived():
                return True
            mode = macro.setdat.get("macro_mode", "normal")
            if (mode not in ("quest", "alt") or macro.questTaskWatchers.get("mondo_buff")) and modeRuns("mondo_buff") and macro.setdat.get("mondo_buff", False) and macro.hasMondoRespawned():
                return True
            # A Stump gather taps its star in place, so the star doesn't end it
            if macro.stumpTapDue() and macro.status.value != "gather_stump":
                return True
            if mode not in ("bug", "boost", "resources") and any(
                (giver not in questCache
                 or ((mode == "quest" or "quest_" + giver.replace(" ", "_") in get_task_list_order(macro.setdat))
                     and (questReadStale(giver)
                          or (macro.questCards.get(giver) and macro.pendingQuestRows(giver) == []))))
                and canVisitQuestGiver(giver, macro.getTiming)
                for giver in questGivers()
            ):
                return True
            if (mode == "quest" and macro.setdat.get(QUEST_BLENDER_SETTING, "none") != "none"
                    and questCraftRows()):
                blender = loadBlenderData()
                if time.time() >= blender["collectTime"]:
                    return True
            tasks = macro.questTaskWatchers if mode == "quest" else get_task_list_order(macro.setdat)
            for task in tasks:
                if ruleBlocked(task) and questUsesOwnTask(task) if mode == "quest" else taskHeld(task):
                    continue
                if task.startswith("kill_"):
                    mob = task[5:]
                    if not macro.setdat.get(mob, False):
                        continue
                    if mob in regularMobData:
                        if any(macro.bugRunAllows(mob, field) and macro.hasMobRespawned(mob, field) for field in regularMobData[mob]):
                            return True
                    elif mob == "stump_snail" and macro.stumpSnailHeld():
                        continue
                    elif mob in bossCooldowns and not macro.bossHeld(mob) and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        return True
                elif task.startswith("collect_") and mode != "bug":
                    item = task[8:]
                    # Sprouts can end a cooldown gather, but shouldn't hold spare-time planters until the bean limit.
                    if item == "sprouts" and planters and macro.sproutBeansReady():
                        return True
                    # Quest mode only donates while a quest row can still use the item.
                    enabled = macro.setdat.get(item, False) and not (mode == "quest" and item == "wind_shrine")
                    if not (enabled or macro.questWantsCollect(item)) or macro.beesmasSkips(item):
                        continue
                    if item == "sticker_stack":
                        if macro.hasStickerStackRespawned():
                            return True
                    elif item in macro.collectCooldowns and macro.hasRespawned(item, macro.collectCooldowns[item]):
                        if item in macroModule.fieldBoosterData and not macro.hasRespawned("last_booster", macro.setdat["boost_seperate"]*60):
                            continue
                        if item != "wreath" or isBackpackReadyForWreath():
                            return True
                elif task == "blender" and mode == "normal":
                    if blenderDue(macro.setdat):
                        return True
                elif planters and task == "planters" and mode in ("normal", "quest") and macro.setdat.get("planters_mode", 0):
                    # Only skip the capped planter; other due planters may still cut the gather short
                    planterPlan.keepSetTimes(macro.setdat)
                    if macro.setdat["planters_mode"] == 1:
                        try:
                            manual = normalizeManualPlanterData(settingsManager.loadUserLiteral("manualplanters.txt"))
                        except Exception:
                            manual = emptyManualPlanterData()
                        if any(
                            planter
                            and planterTime() > harvest
                            and planterWaitUntil.get(slot, 0) <= time.time()
                            and taskFailures.get(("collectPlanter", (planter, field)), 0) < MAX_TASK_FAILURES
                            for slot, (planter, field, harvest) in enumerate(zip(
                                manual["planters"], manual["fields"], manual["harvestTimes"]
                            ))
                        ):
                            return True
                    else:
                        try:
                            data = settingsManager.loadUserJson("auto_planters.json")
                        except Exception:
                            data = {}
                        rows = data.get("planters", []) if isinstance(data, dict) else []
                        if not isinstance(rows, list):
                            rows = []
                        if any(
                            isinstance(planter, dict)
                            and planter.get("planter")
                            and planterTime() > planter.get("harvest_time", 0)
                            and planterWaitUntil.get(slot, 0) <= time.time()
                            and taskFailures.get(
                                ("collectPlanter", (planter.get("planter"), planter.get("field"))), 0
                            ) < MAX_TASK_FAILURES
                            for slot, planter in enumerate(rows)
                        ):
                            return True
            return False

    def clickWhileIdle(requireFocus=False):
        """Keep Roblox active during long cooldowns without reopening the quest menu."""
        nonlocal lastIdleClick
        if time.time() - lastIdleClick >= 60:
            if requireFocus and not virtual_display.active() and not appManager.isRobloxPlayerFocused():
                return
            # Stop or Pause can arrive while the focus query is running.
            if requireFocus and run.value in (0, 6):
                return
            mouse.click()
            lastIdleClick = time.time()

    def waitForReadyTask():
        nonlocal lastIdleClick
        if taskCompleted or run.value == 0:
            lastIdleClick = time.time()
            return
        field = macro.setdat.get("cooldown_field", "none")
        if field in macro.fieldSettings:
            runBeforeGather()
            # cooldownTaskReady only watches timers, so also watch for a rule letting one of these start again
            held = []
            if macro.setdat.get("macro_mode", "normal") not in ("quest", "bug"):
                held = [taskId for taskId in get_task_list_order(macro.setdat) if ruleBlocked(taskId) and (
                    (taskId.startswith("gather_") and gather_entries(macro.setdat, macro.fieldSettings, taskId[7:].replace("_", " ")))
                    or (taskId.startswith("badge_") and macro.setdat.get(setting_key(badge_id_from_task(taskId))))
                    or (taskId == "ant_challenge" and macro.setdat.get("ant_challenge")))]

            skipped = questGathersSkipped()

            def nextTaskReady():
                if skipped and not questGathersSkipped():
                    return True  # the field can be gathered in again
                return any(not taskHeld(taskId) for taskId in held) or cooldownTaskReady()

            macro.logger.webhook("Cooldown gathering", f"Waiting for tasks in {field.title()}.", "light blue", route_category="gathering")
            runTask(macro.gather, args=(field, {"infinite_gather": False, "plant_sprout": False}, None, nextTaskReady),
                    resetAfter=False, allowAFB=False)
            lastIdleClick = time.time()
            return
        if macro.location != "spawn":
            runTask(macro.reset, resetAfter=False, allowAFB=False)
        macro.set_task_status("waiting_for_task", activity="Waiting for next task")
        clickWhileIdle()
        time.sleep(1)

    lastGuiSignature = None

    def maybeRequestGuiRefresh(mode, status_value=None, alt_field=None, force=False):
        nonlocal lastGuiSignature
        profile = macro._loadedProfile if isinstance(macro._loadedProfile, dict) else {}
        signature = (profile.get("profile"), profile.get("settings"), profile.get("fields"), mode, status_value, alt_field)
        if force or lastGuiSignature != signature:
            lastGuiSignature = signature
            updateGUI.value = 1

    # Settings saved during a pass are taken up between its tasks, not only by the next pass
    settingsApplied = False
    passOver = False # the mode or profile changed, so the rest of this pass belongs to the old one
    taskDepth = 0 # tasks running inside one another; only between the outer ones do settings change

    def passEnded():
        """A task asked for by hand still runs after a mode or profile change."""
        return passOver and not activeRequests

    def takeSavedSettings():
        nonlocal settingsApplied, passOver
        if taskDepth:
            return
        changed, restart = macro.applySavedSettings()
        passOver = passOver or restart
        if changed:
            settingsApplied = True
            taskFailures.clear()
            planterWaitUntil.clear()
            ruleTracker.failures.clear()
            dropQuestsTurnedOff()

    def serveWhileWaiting():
        """Wait for the host of Alt mode, answering commands such as /finditem meanwhile."""
        if requestWaiting(planterCommandQueue):
            runTask(resetAfter=False, allowAFB=False)
        time.sleep(1)

    while True:
        # Wait while paused; on resume this puts Roblox back in place before the next task.
        wait_while_paused()
        if run.value == 0:
            break
        servePlayerList()

        skippedCalls.clear()
        # Set by each normal pass; the modes without a task queue have nothing to run first.
        runBeforeGather = lambda: None
        countedThisPass.clear()
        chainedKills.clear()
        questRequiredTasks.clear()
        questSwitchedOn.clear()
        gatheredEntries.clear()
        ruleTracker.pass_started()

        # Idle passes reuse the board until work or a settings change can affect it.
        reloaded = macro.checkAndReloadSettings()
        settingsChanged = reloaded or settingsApplied
        settingsApplied = passOver = False
        if reloaded: # a change taken up during the last pass has cleared these already
            taskFailures.clear()  # a changed planter or field is a different task
            planterWaitUntil.clear()
            ruleTracker.failures.clear()
        if settingsChanged:
            questCache.clear()
            macro.questObservations = {}
            freshQuestReads.clear()
        elif taskCompleted:
            # Keep only the givers read live since the last task; drop every other cached read.
            keptCache = {giver: questCache[giver] for giver in freshQuestReads
                         if questCache.get(giver)}
            keptObservations = {giver: macro.questObservations[giver] for giver in keptCache
                                if giver in macro.questObservations}
            questCache.clear()
            questCache.update(keptCache)
            macro.questObservations = keptObservations
            freshQuestReads.clear()
        for giver in list(macro.questObservations):
            if ruleBlocked("quest_" + giver.replace(" ", "_")):
                macro.questObservations.pop(giver)
                questCache.pop(giver, None)
        questScanScreens = None
        macro.questReads = {}
        questScanOcrCache = {}
        passHadTask = taskCompleted
        taskCompleted = False
        macro.questGatherInterruptMobs.clear()
        macro.questTaskWatchers.clear()
        macro.completedQuestWatchTasks.clear()
        macro.completedQuestWatchObjectives.clear()
        macro.deferredQuestObjectives.clear()

        currentMode = macro.setdat.get("macro_mode", "normal")
        if currentMode == "night":
            runTask(macro.nightHop, resetAfter=False, allowAFB=False)
            continue

        if currentMode == "alt":
            if not altHostAuthorized:
                status.value = "alt_waiting_for_host"
                maybeRequestGuiRefresh(currentMode, "alt_waiting_for_host", force=settingsChanged or passHadTask)
                serveWhileWaiting()
                continue
            # Webhook field changes are stored separately from the normal task
            # slots and only become active after a fresh host command.
            altField = str(macro.setdat.get("alt_mode_field") or "").strip().lower()
            if not altField:
                status.value = "alt_waiting_for_host"
                maybeRequestGuiRefresh(currentMode, "alt_waiting_for_host", force=settingsChanged or passHadTask)
                serveWhileWaiting()
                continue
            maybeRequestGuiRefresh(currentMode, status.value, altField, force=settingsChanged or passHadTask)
            runTask(macro.gather, args=(altField,), resetAfter=False, allowAFB=False)
            continue

        # A giver the Bees setting locks is dropped from the quest list, so say so once per bee count.
        if currentMode in ("normal", "quest"):
            bees = macro.setdat.get("bees", 50)
            for giver, needed in bee_locked_quest_givers(macro.setdat):
                if (giver, bees) not in warnedBeeLocked:
                    warnedBeeLocked.add((giver, bees))
                    macro.logger.webhook(f"{giver.title()} skipped",
                                         f"Needs {needed} bees, but Bees in Config is {bees}. Raise it if your hive has more.",
                                         "orange", route_category="quests")

        #run empty task
        #this is in case no other settings are selected
        runTask(resetAfter=False)

        maybeRequestGuiRefresh(currentMode, status.value, force=settingsChanged or passHadTask or taskCompleted)

        if currentMode == "field":
            # Field-only mode: skip all tasks except field gathering
            executedTasks = set()

            def fieldTasks():
                nonlocal priorityOrder
                priorityOrder = get_task_list_order(macro.setdat)
                # only the ones that are on, so an order naming nothing but turned-off gathers still falls back
                listed = [key for key in priorityOrder
                          if gather_entries(macro.setdat, macro.fieldSettings, queue_key=key, order=priorityOrder)]
                return listed or list(dict.fromkeys("gather_" + field.replace(" ", "_") for field, _ in
                                                    gather_entries(macro.setdat, macro.fieldSettings)))

            for taskId in ruledTasks(fieldTasks):
                fieldName = gather_task_id(taskId, macro.setdat)[7:].replace("_", " ")
                if gatherEntriesInTurn(fieldName, taskId, (fieldTasks, taskId)):
                    executedTasks.add(taskId)

            if not executedTasks and not taskCompleted and not passOver:
                if macro.location.startswith(("center ", "place ")):
                    runTask(macro.reset, resetAfter=False, allowAFB=False)
                clickWhileIdle(requireFocus=True)
                idle_wait(1.0, run)
            continue

        if currentMode == "quest":
            # Hand in every finished quest before starting work on any quest, new or old.
            questScanScreens = None
            claimed = [(giver, handleQuest(giver, executeQuest=True)) for giver in currentTasks(questGivers)
                       if canVisitQuestGiver(giver)]
            supported = set()  # two givers can want the same task; the quest log is only read again next pass
            for giver, (requiredTasks, feeds) in claimed:
                if giver not in quest_giver_order(macro.setdat):
                    continue  # turned off during the work for a giver before it
                switchOnQuestTasks(giver, requiredTasks)
                runQuestSupportTasks(giver, requiredTasks, supported)
                for item, quantity in feeds:
                    if giver in quest_giver_order(macro.setdat):
                        runTask(macro.feedBee, args=(item, quantity), resetAfter=False)
            if passOver:
                continue
            for name in QUEST_COLLECTS:
                if not passOver and macro.questWantsCollect(name) and macro.hasRespawned(name, macro.collectCooldowns[name]):
                    runTask(macro.collect, args=(name,))
                    macro.backOffFailedQuestCollect(name)
                    taskCompleted = True

        if macro.setdat.get("macro_mode", "normal") == "bug":
            # Bug-only mode: skip all tasks except kill tasks (including bosses)
            executedTasks = set()

            def bugTasks():
                nonlocal priorityOrder
                priorityOrder = get_task_list_order(macro.setdat)
                listed = []
                for taskId in priorityOrder:
                    if taskId == "ant_challenge":
                        if macro.setdat.get("ant_challenge", False) and antChallengeReady():
                            listed.append(taskId)
                    elif taskId == "stinger_hunt":
                        if macro.setdat.get("stinger_hunt", False):
                            listed.append(taskId)
                    elif taskId.startswith("kill_"):
                        if macro.setdat.get(taskId.replace("kill_", ""), False):
                            listed.append(taskId)
                # No fallback to auto-add mobs: only tasks present in priority order will run
                return listed

            for taskId in ruledTasks(bugTasks):
                if taskId in executedTasks:
                    continue

                if taskId == "ant_challenge":
                    runTask(macro.antChallenge, resetAfter=False)
                    executedTasks.add(taskId)
                    continue

                if taskId == "stinger_hunt":
                    if viciousBeeIsOut():
                        runTask(macro.stingerHunt, resetAfter=False)
                    executedTasks.add(taskId)
                    continue

                mob = taskId.replace("kill_", "")

                if mob == "coconut_crab":
                    if macro.setdat["coconut_crab"] and not macro.bossHeld(mob) and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        runTask(macro.coconutCrab)
                        executedTasks.add(taskId)
                    continue

                if mob == "king_beetle":
                    if macro.setdat["king_beetle"] and not macro.bossHeld(mob) and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        runTask(macro.kingBeetle)
                        executedTasks.add(taskId)
                    continue

                if mob == "tunnel_bear":
                    if macro.setdat["tunnel_bear"] and not macro.bossHeld(mob) and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        runTask(macro.tunnelBear)
                        executedTasks.add(taskId)
                    continue

                if mob == "stump_snail":
                    if macro.setdat["stump_snail"] and not macro.stumpSnailHeld() and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        runTask(macro.stumpSnail)
                        executedTasks.add(taskId)
                    continue

                if mob in regularMobData and macro.setdat.get(mob, False):
                    killedInAnyField = False
                    for field in regularMobData[mob]:
                        if ("killMob", (mob, field)) not in skippedCalls and macro.bugRunAllows(mob, field) and macro.hasMobRespawned(mob, field):
                            runTask(macro.killMob, args=(mob, field,), convertAfter=False)
                            killedInAnyField = True
                    if killedInAnyField:
                        executedTasks.add(taskId)

            if not passOver:
                waitForReadyTask()
            continue

        # Boost and Resources modes run only their own task types, so quests, planter gathers
        # and the old-order fallback below are skipped.
        taskTypeMode = macro.setdat.get("macro_mode", "normal") in ("boost", "resources")

        # Discover support tasks without claiming quests out of priority order.
        if not taskTypeMode and currentMode != "quest":
            for giver in questGivers():
                if canVisitQuestGiver(giver):
                    requiredTasks, _ = handleQuest(giver, executeQuest=False)
                    switchOnQuestTasks(giver, requiredTasks)
                    rememberQuestTasks(giver, requiredTasks)
            runReadyQuestInterruptMobs()

        def goToNextCycle(cycle, slot):
            for _ in range(8):
                cycle += 1
                if cycle > 5:
                    cycle = 1
                if macro.setdat[f"cycle{cycle}_{slot+1}_planter"] != "none" and macro.setdat[f"cycle{cycle}_{slot+1}_field"] != "none":
                    return cycle
            else: 
                return False

        # Field of the next manual planter after slot i, or "none". A slot with cycle 0 starts at
        # its first configured cycle. A wrong guess only costs a reset: the planters task resets
        # after the last placement.
        def nextPlanterField(i, planterData):
            for j in range(i + 1, 3):
                if planterData["planters"][j]:
                    continue
                else:
                    cycle = goToNextCycle(planterData["cycles"][j], j)
                if cycle and macro.setdat[f"cycle{cycle}_{j+1}_planter"] != "none" and macro.setdat[f"cycle{cycle}_{j+1}_field"] != "none":
                    return macro.setdat[f"cycle{cycle}_{j+1}_field"]
            return "none"

        def saveManualPlanterData(planterData):
            nonlocal planterDataRaw
            normalized = normalizeManualPlanterData(planterData)
            planterDataRaw = str(normalized)
            settingsManager.saveUserText("manualplanters.txt", planterDataRaw)
            return normalized

        def saveManualPlanterSlot(slot, planterData, **values):
            """Save one slot after a trip. The others are saved as the file has them now, so a slot cleared
            during the trip stays cleared."""
            try:
                raw = settingsManager.loadUserText("manualplanters.txt")
                planterData = normalizeManualPlanterData(ast.literal_eval(raw) if raw.strip() else None)
            except Exception as error:
                terminal.warn(f"Could not read the planter timers after a trip: {error}")
            for key, value in values.items():
                planterData[key][slot] = value
            return saveManualPlanterData(planterData)
        
        priorityOrder = get_task_list_order(macro.setdat)
        
        executedTasks = set()

        # Once a pass, the main asks the field alts to pre-pollinate for its next booster.
        def boosterDue(booster):
            return bool(macro.setdat.get(booster)
                        and macro.hasRespawned(booster, macro.collectCooldowns[booster])
                        and macro.hasRespawned("last_booster", macro.setdat["boost_seperate"]*60))

        for booster, colour in PREP_BOOSTERS if currentMode != "quest" else ():
            if not taskHeld("collect_" + booster) and boosterDue(booster):
                broadcast_to_field_alts(macro.setdat, PREP.format(colour))
                break
        
        planterDataRaw = None
        
        def executeTask(taskId):
            base = gather_task_id(taskId, macro.setdat)
            if taskId in executedTasks or ruleBlocked(base) or waitsForGather(base):
                return False
            return runRuledTask(taskId)

        def prepFieldAlts(taskId):
            """The PREP the pass held back while this booster waited for a gather."""
            for booster, colour in PREP_BOOSTERS:
                if taskId == "collect_" + booster and boosterDue(booster):
                    broadcast_to_field_alts(macro.setdat, PREP.format(colour))

        def queueBeforeGather():
            """Run the tasks set to go right before a gather, in list order."""
            nonlocal runBeforeGather
            # A badge gathers too, and must not start this round again from inside it.
            runBeforeGather = lambda: None
            for taskId in currentTasks(listedTasks):
                if run.value == 0 or not waitsForGather(taskId) or ruleBlocked(taskId):
                    continue
                executedTasks.discard(taskId)
                prepFieldAlts(taskId)
                runRuledTask(taskId)
                executedTasks.add(taskId)
            runBeforeGather = queueBeforeGather

        runBeforeGather = queueBeforeGather

        def runRuledTask(key):
            """Run one task from the queue and keep what its rules need to know."""
            nonlocal runningTask
            chainedKills.clear()
            taskId = gather_task_id(key, macro.setdat)
            rules = {} if isQuestRequired(taskId) else rulesFor(taskId)
            if not rules:
                outerTask, runningTask = runningTask, None
                result = dispatchTask(key)
                runningTask = outerTask
                return result
            collectName = taskId[8:] if taskId.startswith("collect_") else ""
            retries = collectName and ("max_retries" in rules or "retry_wait_mins" in rules)
            if retries:
                lastTiming = macro.getTiming(collectName)
                finishedCalls.clear()
            countedBefore, outerTask = countedRuns[taskId], runningTask
            runningTask = taskId
            result = dispatchTask(key)
            # A regular mob runs one field per call, and its limits count all of its fields as one run.
            if result and taskId.startswith("kill_") and taskId[5:] in regularMobData:
                for _ in regularMobData[taskId[5:]][1:]:
                    countedField = countedRuns[taskId]
                    if not dispatchTask(taskId) or countedRuns[taskId] == countedField:
                        break
            runningTask = outerTask
            if countedRuns[taskId] == countedBefore:
                return result
            recordRuleRun(taskId)
            # A collect that finished without starting its cooldown did not happen. One that gave up can save a wait of its own.
            collectCalls = {("collect", (collectName,)), ("collectStickerPrinter", ()), ("collectStickerSprout", ())}
            if retries and finishedCalls & collectCalls and not is_stopped():
                failed = macro.getTiming(collectName) == lastTiming or getattr(macro, "collectBackedOff", None) == collectName
                ruleTracker.record_result(taskId, failed, time.time())
                if failed and ruleTracker.failures[taskId][0] > rules.get("max_retries", float("inf")):
                    macro.logger.webhook("", f"{collectName.replace('_', ' ').title()} is out of retries, leaving it until the macro restarts", "orange")
            return result

        def dispatchTask(taskId):
            nonlocal planterDataRaw, questScanScreens

            if taskId.startswith("quest_"):
                giver = taskId[6:].replace("_", " ")
                if questGiverSkipped(giver) or giver not in quest_giver_order(macro.setdat) or not canVisitQuestGiver(giver):
                    return False
                # Other quests already known to be finished are handed in first, before any new quest's feeding.
                givers = list(dict.fromkeys([giver] + completedQuestGivers()))
                claimed = []
                questScanScreens = None
                for claimGiver in givers:
                    # A cache hit adds no read, so only a live read can be kept.
                    wasCached = questCache.get(claimGiver) is not None and not taskCompleted
                    claimed.append(handleQuest(claimGiver))
                    executedTasks.add("quest_" + claimGiver.replace(" ", "_"))
                    # Keep a giver's cached read across the next pass only if it was read live
                    # after the last task and no task, interrupt or claim has run since;
                    # a later giver's claim clears it.
                    if not wasCached and questCache.get(claimGiver):
                        freshQuestReads.add(claimGiver)
                for claimGiver, (requiredTasks, feeds) in zip(givers, claimed):
                    switchOnQuestTasks(claimGiver, requiredTasks)
                    rememberQuestTasks(claimGiver, requiredTasks)
                supported = set()
                for claimGiver, (requiredTasks, feeds) in zip(givers, claimed):
                    if claimGiver not in quest_giver_order(macro.setdat):
                        continue
                    for item, quantity in feeds:
                        if claimGiver in quest_giver_order(macro.setdat):
                            runTask(macro.feedBee, args=(item, quantity), resetAfter=False)
                    runQuestSupportTasks(claimGiver, [task for task in requiredTasks
                                                      if task in ("jelly_beans", "field_booster", "blender_quest_craft")],
                                         supported)
                return True

            if taskId.startswith("badge_"):
                badgeId = badge_id_from_task(taskId)
                if not macro.setdat.get(setting_key(badgeId)) or badgeId in finishedBadges:
                    return False
                handleBadge(badgeId)
                executedTasks.add(taskId)
                return True

            if taskId.startswith("collect_"):
                collectName = taskId.replace("collect_", "")

                if collectName == "sprouts":
                    # A task run with nothing to plant still counts as work, which would keep the cooldown field waiting.
                    if macro.sproutBeansReady():
                        if runTask(macro.collectSprouts, resetAfter=False):
                            executedTasks.add(taskId)
                            return True
                    return False

                if collectName == "sticker_sprout":
                    if macro.stickerSproutReady():
                        if runTask(macro.collectStickerSprout, resetAfter=False):
                            executedTasks.add(taskId)
                            return True
                    return False
                
                if collectName == "sticker_printer":
                    if macro.setdat["sticker_printer"] and macro.hasRespawned("sticker_printer", macro.collectCooldowns["sticker_printer"]):
                        runTask(macro.collectStickerPrinter)
                        executedTasks.add(taskId)
                        return True
                    return False
                
                if collectName == "sticker_stack":
                    if macro.setdat["sticker_stack"] and macro.hasStickerStackRespawned():
                        runTask(macro.collect, args=("sticker_stack",))
                        executedTasks.add(taskId)
                        return True
                    return False
                
                # Field boosters (handled separately due to gather logic)
                if collectName in ["blue_booster", "red_booster", "mountain_booster"]:
                    if collectName in macroModule.fieldBoosterData:
                        if macro.setdat[collectName] and macro.hasRespawned(collectName, macro.collectCooldowns[collectName]) and macro.hasRespawned("last_booster", macro.setdat["boost_seperate"]*60):
                            runBooster(collectName)
                            executedTasks.add(taskId)
                            return True
                    return False
                
                if collectName in macroModule.collectData:
                    if (macro.setdat[collectName] or macro.questWantsCollect(collectName)) and not macro.beesmasSkips(collectName) and macro.hasRespawned(collectName, macro.collectCooldowns[collectName]):
                        if collectName == "wreath" and not isBackpackReadyForWreath():
                            macro.logger.webhook("", "Honey Wreath ready, but backpack is not full yet. Deferring claim", "dark brown", "screen")
                            return False
                        runTask(macro.collect, args=(collectName,))
                        macro.backOffFailedQuestCollect(collectName)
                        executedTasks.add(taskId)
                        return True
            
            if taskId.startswith("kill_"):
                mob = taskId.replace("kill_", "")
                
                if mob == "coconut_crab":
                    if macro.setdat["coconut_crab"] and not macro.bossHeld(mob) and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        runTask(macro.coconutCrab)
                        executedTasks.add(taskId)
                        return True
                    return False
                

                # King Beetle respawns every 24 hours (20 hours 24 minutes with Gifted Vicious Bee)
                if mob == "king_beetle":
                    if macro.setdat["king_beetle"] and not macro.bossHeld(mob) and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        runTask(macro.kingBeetle)
                        executedTasks.add(taskId)
                        return True
                    return False

                # Tunnel Bear respawns every 48 hours (40 hours 48 minutes with Gifted Vicious Bee)
                if mob == "tunnel_bear":
                    if macro.setdat["tunnel_bear"] and not macro.bossHeld(mob) and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        runTask(macro.tunnelBear)
                        executedTasks.add(taskId)
                        return True
                    return False
                
                if mob == "stump_snail":
                    if macro.setdat["stump_snail"] and not macro.stumpSnailHeld() and macro.hasRespawned(mob, bossCooldowns[mob], applyMobRespawnBonus=True):
                        runTask(macro.stumpSnail)
                        executedTasks.add(taskId)
                        return True
                    return False
                
                if mob in regularMobData:
                    if macro.setdat[mob]:
                        # Check all fields for this mob and kill in each field where it has respawned
                        # We need to check ALL fields before moving to the next task
                        for f in regularMobData[mob]:
                            # a skipped mob is still alive, so leave it for the next pass
                            if ("killMob", (mob, f)) not in skippedCalls and macro.bugRunAllows(mob, f) and macro.hasMobRespawned(mob, f):
                                runTask(macro.killMob, args=(mob, f,), convertAfter=False)
                                # After killing in one field, return True to trigger re-check
                                # This allows the outer loop to iterate again and check remaining fields
                                return True
                        return False
                return False
            
            if taskId.startswith(("gather_", "slot:")):
                fieldName = gather_task_id(taskId, macro.setdat)[7:].replace("_", " ")

                # Check if this field is enabled in gather tab before quest planning
                entries = gather_entries(macro.setdat, macro.fieldSettings, fieldName, queue_key=taskId, order=priorityOrder)
                if taskId.startswith("slot:"):
                    unrun = waiting_entries(macro.setdat, gatheredEntries)
                    entries = [entry for entry in numbered_gather_entries(macro.setdat, macro.fieldSettings, fieldName,
                                                                          queue_key=taskId, order=priorityOrder) if entry[0] in unrun]
                if not entries:
                    return False

                # When a field is needed for an active quest, let the quest resolver handle it
                # in quest order instead of the global gather priority queue.
                if leftToQuests(fieldName):
                    return False

                fireflyField = macro.fireflyField(fieldName) if not is_field_alt(macro.setdat) else None
                if fireflyField:
                    macro.logger.webhook("Fireflies", f"Night: gathering in {fireflyField.title()} instead of {fieldName.title()}", "purple")
                    entries = gather_entries(macro.setdat, macro.fieldSettings, fireflyField)
                    fireflyTask = "gather_" + fireflyField.replace(" ", "_")
                    executedTasks.update(key for key in priorityOrder if gather_task_id(key, macro.setdat) == fireflyTask)
                if entries:
                    runBeforeGather()
                    if fireflyField:
                        # the entries the field stands in for have had their turn
                        unrun = waiting_entries(macro.setdat, gatheredEntries)
                        gatheredEntries.extend(
                            (number, entry_identity(macro.setdat, number)) for number, *_ in numbered_gather_entries(
                                macro.setdat, macro.fieldSettings, fieldName, queue_key=taskId, order=priorityOrder)
                            if number in unrun)
                        gatherEntriesInTurn(fireflyField, listed=(lambda: priorityOrder, taskId))
                    else:
                        gatherEntriesInTurn(fieldName, taskId, (lambda: priorityOrder, taskId))
                    executedTasks.add(taskId)
                    return True
                
                return False

            if taskId == "blender":
                blenderData = blenderDue(macro.setdat)
                if blenderData:
                    runTask(macro.blender, args=(blenderData,))
                    executedTasks.add(taskId)
                    return True
                return False
            
            if taskId == "planters":
                if not macro.setdat["planters_mode"]:
                    return False
                planterPlan.keepSetTimes(macro.setdat)
                
                if macro.setdat["planters_mode"] == 1:
                    # Re-read every pass: the GUI and Discord bot rewrite this file from
                    # their own processes (and the collect command from this one), so a
                    # cached copy would resurrect a slot that was just cleared.
                    with open(settingsManager.ensureUserFile("manualplanters.txt"), "r") as f:
                        planterDataRaw = f.read()
                    
                    if not planterDataRaw.strip():
                        planterData = emptyManualPlanterData()
                        for i in range(3):
                            if passEnded() or macro.setdat["planters_mode"] != 1:
                                break
                            # 0 starts at the first cycle configured for this slot.
                            nextCycle = goToNextCycle(0, i)
                            if not nextCycle:
                                continue
                            # A field holds one planter, so a slot whose first cycle reuses another
                            # slot's field or planter must wait for it like later cycles do.
                            fieldToPlace = macro.setdat[f"cycle{nextCycle}_{i+1}_field"]
                            otherSlotFields = planterData["fields"][:i] + planterData["fields"][i+1:]
                            if fieldToPlace in otherSlotFields:
                                continue
                            if macro.setdat[f"cycle{nextCycle}_{i+1}_planter"] in planterData["planters"]:
                                continue
                            if not slotMayAct(i, fieldToPlace, placing=True):
                                continue
                            nextField = nextPlanterField(i, planterData)
                            planter = runTask(macro.placePlanterInCycle, args = (i, nextCycle, nextField),resetAfter=False, allowAFB=False, capFailures=True)
                            if planter:
                                planterData = saveManualPlanterSlot(
                                    i, planterData, cycles=nextCycle, planters=planter[0], fields=planter[1], harvestTimes=planter[2],
                                    nectarEst=planterNectarPercent(planter[0], planter[1], planter[2] - planterTime()),
                                    gatherFields=planter[1] if planter[3] else "")
                        executedTasks.add(taskId)
                        return True
                    else:
                        try:
                            planterData = normalizeManualPlanterData(ast.literal_eval(planterDataRaw))
                        except Exception:
                            planterData = emptyManualPlanterData()
                            planterData = saveManualPlanterData(planterData)
                        for i in range(3):
                            if passEnded() or macro.setdat["planters_mode"] != 1:
                                break
                            if (planterData["planters"][i] and planterTime() > planterData["harvestTimes"][i]
                                    and slotMayAct(i, planterData["fields"][i], placing=False)):
                                if runTask(macro.collectPlanter, args=(planterData["planters"][i], planterData["fields"][i]), capFailures=True, resetAfter=False):
                                    planterData = saveManualPlanterSlot(i, planterData, harvestTimes=0, planters="", fields="", gatherFields="")
                                    updateGUI.value = 1
                        
                        for i in range(3):
                            if passEnded() or macro.setdat["planters_mode"] != 1:
                                break
                            cycle = planterData["cycles"][i]
                            if planterData["planters"][i]:
                                continue
                            nextCycle = goToNextCycle(cycle, i)
                            if not nextCycle:
                                continue
                            
                            planterToPlace = macro.setdat[f"cycle{nextCycle}_{i+1}_planter"]
                            otherSlotPlanters = planterData["planters"][:i] + planterData["planters"][i+1:]
                            if planterToPlace in otherSlotPlanters:
                                continue
                            
                            fieldToPlace = macro.setdat[f"cycle{nextCycle}_{i+1}_field"]
                            otherSlotFields = planterData["fields"][:i] + planterData["fields"][i+1:]
                            if fieldToPlace in otherSlotFields:
                                continue
                            if not slotMayAct(i, fieldToPlace, placing=True):
                                continue
                            
                            nextField = nextPlanterField(i, planterData)
                            planter = runTask(macro.placePlanterInCycle, args = (i, nextCycle, nextField),resetAfter=False, allowAFB=False, capFailures=True)
                            if planter:
                                planterData = saveManualPlanterSlot(
                                    i, planterData, cycles=nextCycle, planters=planter[0], fields=planter[1], harvestTimes=planter[2],
                                    nectarEst=planterNectarPercent(planter[0], planter[1], planter[2] - planterTime()),
                                    gatherFields=planter[1] if planter[3] else "")
                                updateGUI.value = 1
                        executedTasks.add(taskId)
                        return True
                
                elif macro.setdat["planters_mode"] == 2:
                    try:
                        with open(settingsManager.ensureUserFile("auto_planters.json"), "r") as f:
                            data = json.load(f)
                    except Exception:
                        data = {}

                    fieldToNectar = bonusLoot.FIELD_NECTAR

                    planterData = data.get("planters", [])
                    if not isinstance(planterData, list):
                        planterData = [settingsManager.emptyAutoPlanterSlot() for _ in range(3)]
                    nectarLastFields = data.get("nectar_last_field", {})
                    gatherFlag = data.get("gather", False)
                    fieldDegradation = data.get("field_degradation", {})

                    priorityMap = {}
                    nectarOrder = []
                    for i in range(5):
                        nectar = macro.setdat[f"auto_priority_{i}_nectar"]
                        if nectar == "none":
                            continue
                        priorityMap[nectar] = {
                            "min": float(macro.setdat[f"auto_priority_{i}_min"]),
                            "index": i,
                            "weight": max(0.5, 1.35 - (i * 0.12))
                        }
                        if nectar not in nectarOrder:
                            nectarOrder.append(nectar)

                    # Below 5, only the first N priority nectars get new planters
                    upkeepCount = max(1, min(5, int(macro.setdat["auto_upkeep_nectars"])))
                    upkeptNectars = set(nectarOrder[:upkeepCount]) if upkeepCount < 5 else None
                    # Degradation counts this many times worse when choosing a field, without changing grow times
                    degradationWeight = max(0.0, float(macro.setdat["auto_degradation_weight"]))

                    def getDecayedDegradationEntry(fieldName, defaultNow=None):
                        now = time.time() if defaultNow is None else defaultNow
                        rawEntry = fieldDegradation.get(fieldName, {})

                        if isinstance(rawEntry, dict):
                            hours = float(rawEntry.get("hours", rawEntry.get("value", 0) or 0))
                            updatedAt = float(rawEntry.get("updated_at", now) or now)
                        else:
                            hours = float(rawEntry or 0)
                            updatedAt = now

                        elapsedHours = max(0.0, (now - updatedAt) / 3600.0)
                        remainingHours = max(0.0, min(48.0, hours - elapsedHours))
                        return {
                            "hours": remainingHours,
                            "updated_at": now
                        }

                    def getPlanterRanking(field, planterName):
                        for planterObj in macroModule.autoPlanterRankings.get(field, []):
                            if planterObj["name"] == planterName:
                                return planterObj
                        return None

                    def getEffectiveNaturalGrowTimeSeconds(fieldName, planterObj):
                        return max(0.0, (planterObj["grow_time"] + getFieldDegradationHours(fieldName)) * 60 * 60)

                    def normalizeAutoPlanterSlot(slot):
                        normalized = settingsManager.emptyAutoPlanterSlot()
                        if isinstance(slot, dict):
                            for key in normalized:
                                normalized[key] = slot.get(key, normalized[key])

                        if normalized["field"]:
                            normalized["field"] = normalized["field"].replace("_", " ")
                        if normalized["planter"] and not normalized["nectar"]:
                            normalized["nectar"] = fieldToNectar.get(normalized["field"], "")

                        ranking = None
                        if normalized["planter"] and normalized["field"]:
                            ranking = getPlanterRanking(normalized["field"], normalized["planter"])

                        if normalized["planter"] and ranking:
                            if normalized["grow_duration"] <= 0:
                                normalized["grow_duration"] = ranking["grow_time"] * 60 * 60
                            if normalized["natural_grow_duration"] <= 0:
                                normalized["natural_grow_duration"] = ranking["grow_time"] * 60 * 60
                            if normalized["placed_time"] <= 0 and normalized["harvest_time"] > 0:
                                normalized["placed_time"] = max(0, normalized["harvest_time"] - normalized["grow_duration"])
                            if normalized["nectar_est_percent"] <= 0:
                                normalized["nectar_est_percent"] = planterPlan.estimateNectarGain(ranking, normalized["grow_duration"])

                        return normalized

                    degradationNow = time.time()
                    fieldDegradation = {fieldName: getDecayedDegradationEntry(fieldName, defaultNow=degradationNow)
                                        for fieldName in fieldToNectar}
                    planterData = [normalizeAutoPlanterSlot(slot) for slot in planterData[:3]]
                    while len(planterData) < 3:
                        planterData.append(settingsManager.emptyAutoPlanterSlot())
                    diskPlantersSnapshot = [dict(slot) for slot in planterData]

                    def syncAutoPlanterStateFromDisk():
                        """Adopt concurrent GUI/Discord gather toggles and clears of slots the macro has not touched."""
                        nonlocal gatherFlag
                        try:
                            with open(settingsManager.ensureUserFile("auto_planters.json"), "r") as f:
                                latestData = json.load(f)
                        except (OSError, ValueError, TypeError):
                            return
                        if not isinstance(latestData, dict):
                            return
                        # Only adopt a real bool; a missing or stringified flag must not clobber it
                        if isinstance(latestData.get("gather"), bool):
                            gatherFlag = latestData["gather"]
                        latestPlanters = latestData.get("planters")
                        if not isinstance(latestPlanters, list):
                            return
                        for idx in range(len(planterData)):
                            if idx >= len(latestPlanters) or idx >= len(diskPlantersSnapshot):
                                continue
                            if not isinstance(latestPlanters[idx], dict):
                                continue
                            if planterData[idx] == diskPlantersSnapshot[idx]:
                                # Normalize so a partial or underscore-form slot written by the
                                # GUI still has every key the harvest/placement loops index.
                                planterData[idx] = normalizeAutoPlanterSlot(latestPlanters[idx])
                                diskPlantersSnapshot[idx] = dict(planterData[idx])

                    def saveAutoPlanterData():
                        syncAutoPlanterStateFromDisk()
                        data = {
                            "planters": planterData,
                            "nectar_last_field": nectarLastFields,
                            "gather": gatherFlag,
                            "field_degradation": fieldDegradation
                        }
                        settingsManager.saveUserJson("auto_planters.json", data)
                        diskPlantersSnapshot[:] = [dict(slot) for slot in planterData]
                        updateGUI.value = 1

                    for nectarName in macroModule.nectarNames:
                        nectarLastFields.setdefault(nectarName, "")

                    currentNectarCache = {}

                    def getCurrentNectarPercent(nectar):
                        if not currentNectarCache:
                            try:
                                # looks again for the ones it missed, so a bad frame isn't planted for
                                currentNectarCache.update(planterPlan.readNectar(macro.buffDetector))
                            except Exception:
                                currentNectarCache.update(dict.fromkeys(macroModule.nectarNames, 0.0))
                            for name, percent in currentNectarCache.items():
                                terminal.info(f"Current {name} Nectar: {percent}%")
                        return currentNectarCache.get(nectar, 0.0)

                    def getPriorityInfo(nectar):
                        return priorityMap.get(nectar, {"min": 100.0, "index": len(priorityMap), "weight": 0.35})

                    def getEstimateNectarPercent(nectar):
                        return sum(
                            max(0, planter.get("nectar_est_percent", 0))
                            for planter in planterData
                            if planter["planter"] and planter.get("nectar") == nectar
                        )

                    def getTotalNectarPercent(nectar):
                        return getCurrentNectarPercent(nectar) + getEstimateNectarPercent(nectar)

                    def calculatePlacementPlan(fieldName, planterObj, nectar, projectedNectarPercent, now=None, alignedHarvestTime=None):
                        if now is None:
                            now = planterTime()
                        projectedNectarPercent = max(0.0, projectedNectarPercent)
                        alignedTime = None
                        minPercent = max(getPriorityInfo(nectar)["min"], projectedNectarPercent)
                        naturalGrowTimeSeconds = getEffectiveNaturalGrowTimeSeconds(fieldName, planterObj)
                        naturalGrowTimeHours = naturalGrowTimeSeconds / 3600.0

                        if macro.setdat["auto_planters_collect_auto"]:
                            nectarBonus = max(planterObj["nectar_bonus"], 0.1)
                            growBonus = max(planterObj["grow_bonus"], 0.1)
                            totalBonus = max(nectarBonus * growBonus, 0.1)
                            timeToCap = max(0.25, ((max(0, 100 - projectedNectarPercent) / nectarBonus) * 0.24) / growBonus)

                            if totalBonus < 1.2:
                                growTimeHours = min(timeToCap, 0.5)
                            elif minPercent > projectedNectarPercent and projectedNectarPercent <= 90:
                                if projectedNectarPercent > 20:
                                    bonusTime = (100 / projectedNectarPercent) * totalBonus
                                    growTimeHours = (((minPercent - projectedNectarPercent + bonusTime) / nectarBonus) * 0.24) / growBonus
                                elif projectedNectarPercent > 10:
                                    growTimeHours = min(naturalGrowTimeHours, 4)
                                else:
                                    growTimeHours = min(naturalGrowTimeHours, 2)
                            else:
                                growTimeHours = timeToCap

                            finalGrowTime = min(
                                naturalGrowTimeHours,
                                (growTimeHours + growTimeHours / totalBonus),
                                (timeToCap + timeToCap / totalBonus)
                            ) * 60 * 60
                            planterHarvestTime = now + finalGrowTime
                        elif macro.setdat["auto_planters_collect_full"]:
                            finalGrowTime = naturalGrowTimeSeconds
                            planterHarvestTime = now + finalGrowTime
                        else:
                            if alignedHarvestTime is not None:
                                # Keep the batch deadline chosen before placement, even when the
                                # placement finished after it, so the planter stays in the batch.
                                alignedTime = alignedHarvestTime
                                planterHarvestTime = alignedTime
                            else:
                                finalGrowTime = min(naturalGrowTimeHours, macro.setdat["auto_planters_collect_every"]) * 60 * 60
                                planterHarvestTime = now + finalGrowTime
                                for activePlanter in planterData:
                                    harvestTime = activePlanter["harvest_time"]
                                    # a slot's own schedule doesn't move the other slots
                                    if not activePlanter.get("scheduled") and harvestTime > now and planterHarvestTime > harvestTime:
                                        planterHarvestTime = harvestTime
                                        alignedTime = harvestTime
                            finalGrowTime = max(0, planterHarvestTime - now)

                        return {
                            "grow_duration": finalGrowTime,
                            "harvest_time": planterHarvestTime,
                            "placed_time": now,
                            "nectar_est_percent": planterPlan.estimateNectarGain(planterObj, finalGrowTime),
                            "natural_grow_duration": naturalGrowTimeSeconds,
                            "aligned_harvest_time": alignedTime
                        }

                    def sendNectarPercentageWebhook():
                        try:
                            try:
                                levels = planterPlan.readNectar(macro.buffDetector)
                            except Exception:
                                levels = {}
                            nectarPercentages = [(name, levels.get(name, 0.0)) for name in macroModule.nectarNames]

                            menuLines = [f"**{name.title()}**: {round(percent,1)}%" for name, percent in nectarPercentages]
                            menuText = "\n".join(menuLines)

                            try:
                                from modules.screen.screenshot import screenshotRobloxWindow
                                img = screenshotRobloxWindow()
                                img_path = "webhook_nectar.png"
                                try:
                                    from PIL import ImageDraw, ImageFont
                                    draw = ImageDraw.Draw(img)
                                    try:
                                        font = ImageFont.truetype("Arial.ttf", 20)
                                    except Exception:
                                        font = ImageFont.load_default()

                                    lines = [f"{name.title()}: {round(percent,1)}%" for name, percent in nectarPercentages]
                                    padding = 8
                                    try:
                                        line_h = font.getbbox("Tg")[3] + 4
                                        box_w = max(font.getbbox(line)[2] for line in lines) + padding * 2
                                    except AttributeError:
                                        line_h = font.getsize("Tg")[1] + 4
                                        box_w = max(font.getsize(line)[0] for line in lines) + padding * 2
                                    box_h = line_h * len(lines) + padding * 2
                                    left = img.width - box_w - 10  # the right side, clear of the buff bar
                                    draw.rectangle([(left, 10), (left + box_w, 10 + box_h)], fill=(0, 0, 0, 180))
                                    for idx, line in enumerate(lines):
                                        draw.text((left + padding, 10 + padding + idx * line_h), line, font=font, fill=(255, 255, 255))

                                    img.save(img_path)
                                    macro.logger.webhook("Nectar Percentages", menuText, "pink", imagePath=img_path)
                                except Exception:
                                    macro.logger.webhook("Nectar Percentages", menuText, "pink")
                            except Exception:
                                macro.logger.webhook("Nectar Percentages", menuText, "pink")
                        except Exception:
                            pass

                    def savePlacedPlanter(slot, field, planterObj, nectar, placementPlan, bonus=False):
                        planterData[slot] = {
                            "planter": planterObj["name"],
                            "nectar": nectar,
                            "field": field,
                            "harvest_time": placementPlan["harvest_time"],
                            "nectar_est_percent": placementPlan["nectar_est_percent"],
                            "placed_time": placementPlan["placed_time"],
                            "grow_duration": placementPlan["grow_duration"],
                            "natural_grow_duration": placementPlan["natural_grow_duration"],
                            "bonus": bonus,
                            "scheduled": bool(placementPlan.get("scheduled"))
                        }
                        planterReady = formatHMS(placementPlan["grow_duration"])
                        macro.logger.webhook("", f"Planter will be ready in: {planterReady}", "light blue")
                        nectarLastFields[nectar] = field
                        saveAutoPlanterData()
                        sendNectarPercentageWebhook()

                    def getFieldDegradationHours(fieldName):
                        entry = getDecayedDegradationEntry(fieldName)
                        fieldDegradation[fieldName] = entry
                        return entry["hours"]

                    def getNaturalPlanterProgress(planter):
                        if not planter["planter"]:
                            return 0.0
                        naturalGrowDuration = planter.get("natural_grow_duration", 0)
                        placedTime = planter.get("placed_time", 0)
                        if naturalGrowDuration > 0 and placedTime > 0:
                            return max(0.0, min(1.0, (planterTime() - placedTime) / naturalGrowDuration))
                        if planter["harvest_time"] <= planterTime():
                            return 1.0
                        return 0.0

                    def recordFieldDegradation(planter):
                        fieldName = planter.get("field")
                        planterName = planter.get("planter")
                        if not fieldName or not planterName:
                            return

                        ranking = getPlanterRanking(fieldName, planterName)
                        if not ranking:
                            return

                        naturalGrowHours = max(
                            ranking["grow_time"],
                            (planter.get("natural_grow_duration", 0) or 0) / 3600.0
                        )
                        progress = getNaturalPlanterProgress(planter)
                        degradationToAdd = 1.0 + (naturalGrowHours * max(0.0, progress))
                        currentHours = getFieldDegradationHours(fieldName)
                        fieldDegradation[fieldName] = {
                            "hours": min(48.0, currentHours + degradationToAdd),
                            "updated_at": time.time()
                        }

                    syncAutoPlanterStateFromDisk()
                    planterSlotsToHarvest = []
                    if macro.setdat["auto_planters_collect_auto"]:
                        for nectarName in macroModule.nectarNames:
                            matchingPlanters = [
                                (slot, planter)
                                for slot, planter in enumerate(planterData)
                                if planter["planter"] and planter.get("nectar") == nectarName and not (planter.get("bonus") and bonusLoot.enabled(macro.setdat))
                                and not planter.get("scheduled")
                            ]
                            if not matchingPlanters:
                                continue

                            currentNectarPercent = getCurrentNectarPercent(nectarName)
                            projectedNectarPercent = getTotalNectarPercent(nectarName)

                            if currentNectarPercent >= 99:
                                requiredProgress = 0.0
                            elif projectedNectarPercent >= 120:
                                requiredProgress = 0.55
                            elif currentNectarPercent >= 90 and projectedNectarPercent >= 110:
                                requiredProgress = 0.75
                            else:
                                continue

                            matchingPlanters = [
                                (slot, planter, getNaturalPlanterProgress(planter))
                                for slot, planter in matchingPlanters
                            ]
                            matchingPlanters.sort(key=lambda item: (-item[2], item[1]["harvest_time"]))
                            remainingProjected = projectedNectarPercent
                            targetProjected = max(getPriorityInfo(nectarName)["min"] + 5, 100)

                            for slot, planter, progress in matchingPlanters:
                                timeRemaining = max(0, planter["harvest_time"] - planterTime())
                                if currentNectarPercent < 99 and progress < requiredProgress and timeRemaining > 45 * 60:
                                    continue
                                planterSlotsToHarvest.append(slot)
                                remainingProjected -= max(0, planter.get("nectar_est_percent", 0))
                                if remainingProjected <= targetProjected:
                                    break

                    for slot, planter in enumerate(planterData):
                        if planter["planter"] and planterTime() > planter["harvest_time"]:
                            planterSlotsToHarvest.append(slot)

                    planterSlotsToHarvest = sorted(set(planterSlotsToHarvest))
                    for slot in planterSlotsToHarvest:
                        if passEnded() or macro.setdat["planters_mode"] != 2:
                            break
                        syncAutoPlanterStateFromDisk()
                        planter = planterData[slot]
                        if not planter.get("planter") or not planter.get("field"):
                            continue
                        if not slotMayAct(slot, planter["field"], placing=False):
                            continue
                        if runTask(macro.collectPlanter, args=(planter["planter"], planter["field"]), capFailures=True, resetAfter=False):
                            bonusLoot.trackHarvest(
                                planter["planter"],
                                planter["field"],
                                bonusLoot.fullyGrown(
                                    planter["planter"],
                                    planter["field"],
                                    planter["placed_time"],
                                    planter["natural_grow_duration"] or None,
                                ),
                                placedTime=planter["placed_time"],
                            )
                            recordFieldDegradation(planter)
                            planterData[slot] = settingsManager.emptyAutoPlanterSlot()
                            currentNectarCache.clear()
                            saveAutoPlanterData()

                    def maxAllowedPlanters(): # read at each use; a gather in between can save a new limit
                        enabled = sum(bool(macro.setdat.get("auto_planter_" + name.replace(" ", "_"))) for name in macroModule.allPlanters)
                        return min(enabled, macro.setdat["auto_max_planters"])

                    blockedPlacements = set()
                    blockedPlanters = set()
                    gameFull = False

                    syncAutoPlanterStateFromDisk()
                    # Planter drops claim open slots first and grow fully
                    openSlots = [idx for idx, planter in enumerate(planterData) if not planter["planter"]]
                    plantersPlaced = sum(bool(planter["planter"]) for planter in planterData)
                    numberToPlant = min(len(openSlots), maxAllowedPlanters() - plantersPlaced)
                    if bonusLoot.enabled(macro.setdat) and numberToPlant > 0:
                        occupiedFields = {planter["field"] for planter in planterData if planter["field"]}
                        occupiedPlanters = {bonusLoot.planterKey(planter["planter"]) for planter in planterData if planter["planter"]}
                        allowedPlanters = [name for name in macroModule.allPlanters
                                           if bonusLoot.planterEnabled(macro.setdat, name) and name not in occupiedPlanters
                                           and name not in missingDropPlanters]
                        disallowedFields = occupiedFields | {field for field in fieldToNectar
                                                             if not bonusLoot.fieldEnabled(macro.setdat, field)}
                        nectarHours = {nectar: min(100.0, getTotalNectarPercent(nectar)) * 0.24 for nectar in macroModule.nectarNames}
                        bonusPicks, lockedPlanters = bonusLoot.choosePicks(
                            macro.setdat, allowedPlanters, disallowedFields, numberToPlant, nectarHours, getFieldDegradationHours)
                        # the rest of the auto path names planters as the rankings do: "red clay"
                        blockedPlanters.update(name.replace("_", " ") for name in lockedPlanters)
                        for planterName, field in bonusPicks:
                            if passEnded() or macro.setdat["planters_mode"] != 2:
                                break
                            syncAutoPlanterStateFromDisk()
                            plantersPlaced = sum(bool(planter["planter"]) for planter in planterData)
                            if plantersPlaced >= maxAllowedPlanters():
                                break
                            # A concurrent clear can free slots, but a concurrent placement can also
                            # take the last one, so never let next() raise StopIteration here.
                            slot = next((idx for idx, planter in enumerate(planterData)
                                         if not planter["planter"] and slotMayAct(idx, field, placing=True)), None)
                            if slot is None:
                                continue
                            macro.logger.webhook("", f"Planting {planterName.replace('_', ' ').title()} in {field.title()} for a planter drop", "dark brown")
                            rankedName = planterName.replace("_", " ")
                            macro.lastPlanterPlacementFailure = None
                            if runTask(macro.placePlanter, args=(rankedName, field, False), resetAfter=True, convertAfter=False, allowAFB=False):
                                # runTask stamps completion before its reset and priority tasks.
                                now = getattr(macro, "lastTaskCompletedAt", None) or time.time()
                                placedDegradation = getDecayedDegradationEntry(field, defaultNow=now)["hours"]
                                growHours = bonusLoot.growHours(planterName, field, placedDegradation)
                                multiplier, growth = bonusLoot.GROWTH[(planterName, field)]
                                growSeconds = growHours * 3600
                                earliestHarvest = bonusLoot.earliestHarvestTime(planterName, field, now, growSeconds) if macro.setdat.get("planter_bonus_loot") else 0
                                # the drop cooldown runs in real time, the timer on the planter clock
                                placedAt = planterTime(now)
                                harvestTime = placedAt + max(growSeconds, earliestHarvest - now)
                                savePlacedPlanter(slot, field, {"name": rankedName}, fieldToNectar[field], {
                                    "grow_duration": harvestTime - placedAt,
                                    "harvest_time": harvestTime,
                                    "placed_time": placedAt,
                                    "nectar_est_percent": min(100.0, round(growth * multiplier / 0.24, 1)),
                                    "natural_grow_duration": growSeconds
                                }, bonus=True)
                                if gatherFlag and macro.setdat["planters_mode"] == 2:
                                    runTask(macro.gather, args=(field,), resetAfter=False)
                                    # The gather changes the buff bar, so the next placement
                                    # must not plan from the pre-gather nectar read.
                                    currentNectarCache.clear()
                                continue
                            failure = getattr(macro, "lastPlanterPlacementFailure", None)
                            if failure == "maxplanters":
                                gameFull = True
                                break
                            if failure == "missing_inventory":
                                blockedPlanters.add(rankedName)
                                missingDropPlanters.add(planterName)
                            else:
                                blockedPlacements.add((rankedName, field))

                    def getAvailableFields(occupiedFields):
                        return [
                            field for field in fieldToNectar
                            if macro.setdat.get(f"auto_field_{field.replace(' ', '_')}", False) and field not in occupiedFields
                        ]

                    def buildPlacementCandidates(occupiedFields, occupiedPlanters, protect=None):
                        candidates = []
                        for field in getAvailableFields(occupiedFields):
                            # a slot kept for protecting nectar only takes a nectar under the threshold
                            if protect is not None and protect.get(fieldToNectar[field], 0) >= planterPlan.nectarThreshold(macro.setdat):
                                continue
                            if upkeptNectars is not None and fieldToNectar[field] not in upkeptNectars:
                                continue
                            addedForField = 0
                            for planterObj in macroModule.autoPlanterRankings.get(field, []):
                                planterName = planterObj["name"]
                                if planterName in occupiedPlanters or planterName in blockedPlanters or (planterName, field) in blockedPlacements:
                                    continue

                                settingPlanter = planterName.replace(" ", "_")
                                if not macro.setdat.get(f"auto_planter_{settingPlanter}", False):
                                    continue
                                if not macro.setdat.get(f"auto_planter_{settingPlanter}_field_{field.replace(' ', '_')}", True):
                                    continue

                                candidates.append({
                                    "field": field,
                                    "nectar": fieldToNectar[field],
                                    "planter": planterName,
                                    "planter_obj": planterObj
                                })
                                addedForField += 1
                                if addedForField >= 4:
                                    break
                        return candidates

                    def evaluateCandidate(candidate, projectedNectarPercentages, availableFieldCounts):
                        nectar = candidate["nectar"]
                        priorityInfo = getPriorityInfo(nectar)
                        projectedPercent = projectedNectarPercentages[nectar]
                        if projectedPercent >= max(priorityInfo["min"] + 20, 110):
                            return None

                        placementPlan = calculatePlacementPlan(candidate["field"], candidate["planter_obj"], nectar, projectedPercent, now=planningNow)
                        if placementPlan["nectar_est_percent"] <= 0:
                            return None

                        deficitToMin = max(0.0, priorityInfo["min"] - projectedPercent)
                        if deficitToMin > 0:
                            needWeight = 1.0 + (deficitToMin / 18.0)
                        elif projectedPercent < 100:
                            needWeight = 0.45 + ((100 - projectedPercent) / 160.0)
                        else:
                            needWeight = max(0.05, 0.18 - ((projectedPercent - 100) / 120.0))

                        score = candidate["planter_obj"]["nectar_bonus"] * candidate["planter_obj"]["grow_bonus"]
                        score *= priorityInfo["weight"] * needWeight

                        if len(availableFieldCounts.get(nectar, ())) > 1 and nectarLastFields.get(nectar) == candidate["field"]:
                            score *= 0.97

                        degradationHours = getFieldDegradationHours(candidate["field"]) * degradationWeight
                        degradationPenalty = 1 / (1 + (degradationHours / 12.0))
                        score *= degradationPenalty
                        growHours = candidate["planter_obj"]["grow_time"]
                        score *= max(0.1, growHours / max(0.1, growHours + degradationHours))

                        return {
                            "score": score,
                            "plan": placementPlan
                        }

                    def findBestPlacements(slotsRemaining, occupiedFields, occupiedPlanters, projectedNectarPercentages, protect=None):
                        if slotsRemaining <= 0:
                            return 0.0, []

                        candidates = buildPlacementCandidates(occupiedFields, occupiedPlanters, protect)
                        if not candidates:
                            return 0.0, []

                        availableFieldCounts = {}
                        for candidate in candidates:
                            nectar = candidate["nectar"]
                            availableFieldCounts.setdefault(nectar, set()).add(candidate["field"])

                        scoredCandidates = []
                        for candidate in candidates:
                            evaluation = evaluateCandidate(candidate, projectedNectarPercentages, availableFieldCounts)
                            if evaluation and evaluation["score"] > 0:
                                scoredCandidates.append((evaluation["score"], candidate, evaluation["plan"]))

                        if not scoredCandidates:
                            return 0.0, []

                        # One planter grows the nectar a quest asks for
                        if any(action == "nectar_satisfying" for _, action in macro.questTaskWatchers.get("planters", ())) and not any(
                                fieldToNectar.get(field) == "satisfying" for field in occupiedFields):
                            scoredCandidates = [entry for entry in scoredCandidates if entry[1]["nectar"] == "satisfying"] or scoredCandidates
                        scoredCandidates.sort(key=lambda item: item[0], reverse=True)
                        scoredCandidates = scoredCandidates[:36]

                        bestScore = 0.0
                        bestPlacements = []

                        for score, candidate, placementPlan in scoredCandidates:
                            updatedProjected = projectedNectarPercentages.copy()
                            updatedProjected[candidate["nectar"]] += placementPlan["nectar_est_percent"]

                            futureScore, futurePlacements = findBestPlacements(
                                slotsRemaining - 1,
                                occupiedFields | {candidate["field"]},
                                occupiedPlanters | {candidate["planter"]},
                                updatedProjected
                            )

                            totalScore = score + futureScore
                            if totalScore > bestScore:
                                bestScore = totalScore
                                bestPlacements = [(candidate, placementPlan)] + futurePlacements

                        return bestScore, bestPlacements

                    declinedSlots = set()
                    while not gameFull and not passEnded() and macro.setdat["planters_mode"] == 2:
                        syncAutoPlanterStateFromDisk()
                        plantersPlaced = sum(bool(planter["planter"]) for planter in planterData)
                        if plantersPlaced >= maxAllowedPlanters():
                            break

                        openSlots = [idx for idx, planter in enumerate(planterData)
                                     if not planter["planter"] and idx not in declinedSlots]
                        if not openSlots:
                            break

                        slot = openSlots[0]
                        slotRule = planterPlan.rule(macro.setdat, slot)
                        if slotRule == "leftover" and not slotMayAct(slot, None, placing=True):
                            declinedSlots.add(slot)
                            continue

                        projectedNectarPercentages = {
                            nectarName: getTotalNectarPercent(nectarName)
                            for nectarName in macroModule.nectarNames
                        }
                        occupiedFields = {planter["field"] for planter in planterData if planter["field"]}
                        occupiedPlanters = {planter["planter"] for planter in planterData if planter["planter"]}
                        planningNow = planterTime()
                        _, plannedPlacements = findBestPlacements(
                            min(len(openSlots), maxAllowedPlanters() - plantersPlaced),
                            occupiedFields,
                            occupiedPlanters,
                            projectedNectarPercentages,
                            projectedNectarPercentages if slotRule == "nectar" else None
                        )

                        if not plannedPlacements:
                            if slotRule == "nectar":
                                declinedSlots.add(slot)
                                continue
                            break

                        candidate, placementPlan = plannedPlacements[0]
                        macro.logger.webhook(
                            "",
                            f"Auto-planter chose {candidate['planter'].title()} in {candidate['field'].title()} for {candidate['nectar'].title()}",
                            "dark brown"
                        )

                        # With a direct path to the next planter's field, stay here instead of resetting
                        stayInField = len(plannedPlacements) > 1 and not gatherFlag and bool(
                            macro.directPath(plannedPlacements[1][0]["field"], candidate["field"]))
                        # runTask can return without entering placePlanter (interrupt or skip),
                        # and then the failure below would be a stale one from an earlier
                        # placement. Clear it, as the bonus drop loop already does.
                        macro.lastPlanterPlacementFailure = None
                        if runTask(
                            macro.placePlanter,
                            args=(candidate["planter"], candidate["field"], False),
                            resetAfter=not stayInField,
                            convertAfter=False,
                            allowAFB=False
                        ):
                            # Re-plan at the confirmed placement time. Auto/full modes grow for
                            # their full duration from here, while collect-every keeps its
                            # absolute batch harvest time and only shortens this planter's
                            # remaining grow time and nectar estimate.
                            placedAt = planterTime(getattr(macro, "lastTaskCompletedAt", None))
                            placementPlan = calculatePlacementPlan(
                                candidate["field"],
                                candidate["planter_obj"],
                                candidate["nectar"],
                                projectedNectarPercentages[candidate["nectar"]],
                                now=placedAt,
                                alignedHarvestTime=placementPlan.get("aligned_harvest_time")
                            )
                            # planters may have been turned off during the placement; it is still Auto's
                            scheduled = planterPlan.scheduledHarvest(
                                {**macro.setdat, "planters_mode": 2}, slot, getattr(macro, "lastTaskCompletedAt", None))
                            if scheduled is not None:
                                growSeconds = max(0, scheduled - placedAt)
                                placementPlan.update(
                                    harvest_time=scheduled,
                                    scheduled=True,
                                    grow_duration=growSeconds,
                                    nectar_est_percent=planterPlan.estimateNectarGain(
                                        candidate["planter_obj"], min(growSeconds, placementPlan["natural_grow_duration"])),
                                )
                            savePlacedPlanter(slot, candidate["field"], candidate["planter_obj"], candidate["nectar"], placementPlan)
                            if gatherFlag and macro.setdat["planters_mode"] == 2:
                                runTask(macro.gather, args=(candidate["field"],), resetAfter=False)
                                # The gather changes the buff bar, so drop the cached read
                                # before the next placement.
                                currentNectarCache.clear()
                        else:
                            if stayInField and macro.location != "spawn":
                                macro.reset(convert=False)
                            failure = getattr(macro, "lastPlanterPlacementFailure", None)
                            if failure == "maxplanters":
                                # The game already has 3 planters out, so every other placement would fail too
                                break
                            if failure == "missing_inventory":
                                blockedPlanters.add(candidate["planter"])
                            else:
                                blockedPlacements.add((candidate["planter"], candidate["field"]))
                    
                    executedTasks.add(taskId)
                    return True
                
            if taskId == "ant_challenge":
                if macro.setdat["ant_challenge"] and antChallengeReady():
                    runTask(macro.antChallenge, resetAfter=False)
                    executedTasks.add(taskId)
                    return True
                return False
            
            # Special priority tasks (stinger_hunt, mondo_buff, auto_field_boost) are handled after each task, in runTask's #do priority tasks section
            return False

        if currentMode == "quest":
            runBeforeGather = lambda: None
            for taskId in currentTasks(listedTasks):
                if run.value != 0 and not ruleBlocked(taskId) and questUsesOwnTask(taskId):
                    runRuledTask(taskId)
                    # Harvesting leaves the player in the planter's field.
                    if taskId == "planters" and not is_stopped() and macro.location != "spawn":
                        runTask(macro.reset, resetAfter=False, allowAFB=False)
            if passOver:
                continue
            if run.value != 0 and (macro.questTaskWatchers.get("mondo_buff") or macro.stingerHuntDue()):
                # The check at the start of the pass came before the quests were read.
                runTask(resetAfter=False, allowAFB=False)
            if run.value != 0:
                runQuestGathers()
                if not passOver:
                    waitForReadyTask()
            continue

        # A stop requested earlier in this pass must not begin a pass of tasks.
        if run.value == 0:
            break
        if priorityOrder and len(priorityOrder) > 0:
            # Keep executing tasks until no more tasks can be executed
            # This ensures mobs check all fields before moving to next task
            maxIterations = len(priorityOrder) * 10  # Safety limit to prevent infinite loops
            iteration = 0
            while iteration < maxIterations and run.value != 0:
                iteration += 1
                anyTaskExecuted = False
                for taskId in priorityOrder:
                    if run.value == 0 or passOver:
                        break
                    if taskId in executedTasks:
                        continue
                    isRegularMobTask = taskId.startswith("kill_") and taskId.replace("kill_", "") not in ["coconut_crab", "stump_snail"]
                    taskExecuted = executeTask(taskId)
                    # Planters can leave the player in the last field when the next planter is a direct walk away
                    if taskId == "planters" and taskExecuted and not is_stopped():
                        refreshNectarReading()
                    if taskId == "planters" and taskExecuted and not is_stopped() and macro.location != "spawn":
                        runTask(macro.reset, resetAfter=False, allowAFB=False)
                    if taskExecuted:
                        anyTaskExecuted = True
                        # For regular mob kill tasks, don't mark as executed so they can be checked again in next iteration
                        # This allows checking all fields for the mob before moving on
                        if not isRegularMobTask:
                            executedTasks.add(taskId)
                    elif isRegularMobTask:
                        # Task couldn't be executed - mark as executed to avoid repeated attempts
                        executedTasks.add(taskId)
                    # For regular mob tasks, if we killed in any field, break to start next iteration
                    # This ensures we check all fields for the mob before moving to the next task
                    # The break causes the while loop to continue, which will re-check this mob
                    if passOver:
                        break
                    order = get_task_list_order(macro.setdat)
                    if order != priorityOrder:
                        priorityOrder = order # the next round follows the new list
                        # a slot is a place, which can hold another entry after a move
                        executedTasks.difference_update(key for key in order if key.startswith("slot:"))
                        break
                    if isRegularMobTask and anyTaskExecuted:
                        break
                if passOver:
                    break
                if not anyTaskExecuted:
                    break
        elif not taskTypeMode:
            # Fallback to old order if no priority order is set
            #collect
            for k, _ in macroModule.collectData.items():
                if macro.setdat[k] and not macro.beesmasSkips(k) and macro.hasRespawned(k, macro.collectCooldowns[k]):
                    if k == "wreath" and not isBackpackReadyForWreath():
                        macro.logger.webhook("", "Honey Wreath ready, but backpack is not full yet. Deferring claim", "dark brown", "screen")
                        continue
                    runTask(macro.collect, args=(k,))
            
            #blender
            blenderData = blenderDue(macro.setdat)
            if blenderData:
                runTask(macro.blender, args=(blenderData,))

        # A stop in the priority loop must not start the gathers and idle work below.
        if run.value == 0:
            break
        if passOver:
            continue

        if taskTypeMode:
            if taskCompleted:
                mouse.click()
            waitForReadyTask()
            continue

        allGatheredFields = runQuestGathers()
        if passOver:
            continue

        # Only an unreadable planter file is skipped. An error while gathering must reach macro().
        planterFields = []
        plantersMode = macro.setdat.get("planters_mode")
        if planterDataRaw and plantersMode == 1:
            try:
                planterFields += normalizeManualPlanterData(ast.literal_eval(planterDataRaw))["gatherFields"]
            except Exception:
                pass
        # Auto-planters: if global gather flag enabled, gather each cycle for any planted fields
        if macro.setdat.get("planters_mode") == 2 and not ruleBlocked("planters"):
            try:
                with open(settingsManager.ensureUserFile("auto_planters.json"), "r") as f:
                    auto_data = json.load(f)
                if auto_data.get("gather", False):
                    planterFields += [p.get("field", "") for p in auto_data.get("planters", [])]
            except Exception:
                pass
        for field in planterFields:
            if field and field not in allGatheredFields:
                runBeforeGather()
                runTask(macro.gather, args=(field,), resetAfter=False)
                allGatheredFields.append(field)
                # planters turned off or changed to the other mode leave the rest of these fields alone
                if passOver or macro.setdat.get("planters_mode") != plantersMode:
                    break

        if passOver:
            continue
        if taskCompleted:
            mouse.click()
        waitForReadyTask()
