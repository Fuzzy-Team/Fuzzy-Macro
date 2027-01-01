import contextlib
import threading
from datetime import datetime, timedelta, timezone
from PIL import Image
import modules.controls.mouse as mouse
import modules.misc.settingsManager as settingsManager
import modules.screen.ocr as ocr
from modules.controls.sleep import InterruptRequested, is_paused, is_stopped, pause_aware_time as time, paused_seconds, sleep, wait_while_paused
from modules.misc.docs import guide
from modules.reports import statistics
from modules.gather_session import field_pattern_variables, GatherPatternRunner
from modules.logging import terminal
import modules.macro.pattern_environment as patternEnvironment
from modules.macro.game_data import (
    LOOT_ALL_TOKENS,
    MOB_LOOT_IGNORED_TOKENS,
    MOB_LOOT_TOKEN_PRIORITY,
    mobRespawnTimes,
    regularMobQuantitiesInFields,
    regularMobTypesInFields,
)
from modules.screen.imageSearch import locateImageInScreen, locateImageOnScreen


#hopping stops starting new mondos at this minute of the hour
MONDO_HOP_UNTIL = 14.75


class MobMixin:
    mondoHopped = False

    def isMondoHopOn(self):
        return bool(self.setdat.get("mondo_buff_hop") and self.setdat["mondo_buff_loot"]
                    and not self.setdat["mondo_buff_damage"]
                    and self.setdat.get("macro_mode", "normal") not in ("quest", "alt"))

    def isMondoPrepWindow(self):
        #the last "mondo_prep_time" seconds before the hour, when mondo is about to spawn
        now = datetime.now(timezone.utc)
        seconds_to_hour = 3600 - (now.minute * 60 + now.second)
        return seconds_to_hour <= self.setdat["mondo_prep_time"]

    def hasMondoRespawned(self):
        #check if mondo can be collected (prep window before the hour, then the first 10mins)
        minute = self.getCurrentMinute()
        if self.isMondoHopOn():
            #hopping keeps looking for mondos until MONDO_HOP_UNTIL, and a mondo that was just done doesn't block the next server
            now = datetime.now(timezone.utc)
            return (now.minute + now.second/60 < MONDO_HOP_UNTIL or self.isMondoPrepWindow()) and self.hasRespawned("mondo", 20*60)
        #set respawn time to 20mins
        #mostly just to prevent the macro from going to mondo over and over again for the 10mins
        return (minute <= 10 or self.isMondoPrepWindow()) and self.hasRespawned("mondo", 20*60)

    #join a new public server and stay in it until the next mondo is done
    def mondoHop(self):
        self.mondoHopped = True
        servers = 0
        while not is_stopped():
            now = datetime.now(timezone.utc)
            if now.minute + now.second/60 >= MONDO_HOP_UNTIL:
                return False    #too late; the main loop takes us back to the private server
            servers += 1
            if self.rejoin(rejoinMsg=f"Mondo hop: joining a new public server ({servers})", usePrivateServer=False, returnOnSaving=True):
                #the rejoin can wait out an outage, and mondo despawns at minute 15
                return datetime.now(timezone.utc).minute < 15
        return False

    #after the last hopped mondo, go back to the private server (if there is one; otherwise stay where we are)
    def mondoHopReturn(self):
        if not self._getRejoinServerLinks(True):
            self.mondoHopped = False
            return False
        # Keep the hop state on a failed return so runTask() in macro_loop.py can retry mondoHopReturn().
        if not self.rejoin(rejoinMsg="Mondo hop: over, going back to the private server", allowPublicFallback=False):
            return False
        self.mondoHopped = False
        return True

    @contextlib.contextmanager
    def standingAtMondo(self):
        """Mark the fight or the wait next to Mondo, for the Fighting Mondo hotbar timer."""
        self.atMondo = True
        try:
            yield
        finally:
            self.atMondo = False

    #mayStay: with Walk to the Next Field on, the player can stay on mountain top for the next gather to glide on from
    def collectMondoBuff(self, deathRetries = 0, mayStay = False):
        knowsPlace = False
        self.set_task_status("mondo_buff", activity="mondo")
        self.logger.webhook("","Travelling: Mondo Buff","light blue")
        if getattr(self, "beesRestingAfterDeath", False) is True and hasattr(self, "waitForBeesAtHive"):
            if not self.waitForBeesAtHive(onlyAfterDeath=True):
                self.clear_task_status()
                return False
        if not self.travelViaCannon("Mondo Buff"):
            self.clear_task_status()
            return False
        if is_stopped():
            self.clear_task_status()
            return False
        self.keyboard.press("e")
        sleep(2.5)
        self.logger.webhook("","Collecting: Mondo Buff","yellow", "screen")
        self.keyboard.walk("w",1)
        self.keyboard.walk("d",3)
        #arrived before the hour: wait for mondo to spawn so the timers and 15min limit start from the spawn
        while self.isMondoPrepWindow() and not is_stopped():
            sleep(0.5)
        if is_stopped():
            self.clear_task_status()
            return False
        if self.setdat["mondo_buff_damage"]:
            mondo_buff_wait = self.setdat["mondo_buff_wait"]
            self.logger.webhook("", f"Damaging Mondo for {mondo_buff_wait:g} minutes", "yellow")
            # Damage mode leaves shift lock as found: live tests chased Mondo better
            # with it off than with the enable/disable pair.
            with self.standingAtMondo():
                result = self.mondoFight(datetime.now(timezone.utc) + timedelta(minutes=mondo_buff_wait))
            if is_stopped():
                self.clear_task_status()
                return False
            self.saveTiming("mondo")
            knowsPlace = result in ("defeated", "time")
            if result == "died":
                self.died = True
                if hasattr(self, "notePlayerDied"):
                    self.notePlayerDied()
                self.logger.webhook("", "Player Died", "red", "screen", ping_category="ping_character_deaths")
            elif self.mondoSeen:
                self.logger.webhook("","Collected: Mondo Buff","light green", ping_category="ping_mondo_buff")
            else:
                self.logger.webhook("", "Mondo: the mondo was never found", "red", "screen")
        elif self.setdat["mondo_buff_loot"]: # If looting is enabled, wait until mondo is defeated
            self.logger.webhook("", "Waiting for Mondo to be defeated", "light green")
            self.enableShiftLock() #moves slightly up (or down) when hitting wall, so this reduces that
            try:
                with self.standingAtMondo():
                    result = self.mondoFight()
            except BaseException:
                # A raise here (skip/reset interrupt, display or OCR error) would otherwise leave
                # Shift Lock on, since only the returns below turn it back off. Keep the original
                # error even if the press fails in this cleanup path.
                with contextlib.suppress(Exception):
                    self.releaseShiftLock()
                raise
            if result == "died":
                self.died = True
                if hasattr(self, "notePlayerDied"):
                    self.notePlayerDied()
                self.releaseShiftLock()
                self.logger.webhook("", "Player Died", "red", "screen", ping_category="ping_character_deaths")
                self.reset(convert=False)
                if is_stopped():
                    self.clear_task_status()
                    return
                # Go back for the buff after a death, up to 3 times (deathRetries counts them).
                if deathRetries >= 3:
                    self.logger.webhook("", "Mondo: died 3 times, giving up on this buff", "red")
                    self.saveTiming("mondo") # otherwise it is still due, and the tries start over
                    self.clear_task_status()
                    return
                self.collectMondoBuff(deathRetries=deathRetries + 1, mayStay=mayStay)
                return
            if result == "time": #mondo despawns after 15 minutes if not defeated in time
                self.keyboard.walk("s",1, False)
                self.keyboard.press(",")
                time.sleep(0.5)
                self.logger.webhook("", "Time Limit (15 minutes)\n Mondo may have despawned. Resetting", "light green", "screen")
                self.releaseShiftLock()
                self.saveTiming("mondo")
                self.reset(convert=True)
                return False
            if is_stopped():
                self.releaseShiftLock()   # the loot exits below turn Shift Lock off; a stop returns before them
                self.clear_task_status()
                return False
            if result == "defeated":
                # Damage-only Mondo runs leave without looting; only the loot path
                # treats the confirmed defeat as a boss kill.
                self.hourlyReport.addHourlyStat("bosses", 1)
                if not self.isMondoHopOn():
                    self.saveTiming("mondo")
                #loot
                lootPaused = paused_seconds()
                mondo_loot_times = self.setdat["mondo_loot_times"] #how many loops based on what the user inputted
                time.sleep(0.1)
                self.keyboard.walk("d",1,False)
                time.sleep(0.1)
                self.releaseShiftLock()
                self.keyboard.walk("s",3.15,False)
                self.logger.webhook("", "Looting: Mondo Chick", "yellow", "screen")
                if mondo_loot_times == 1:
                    self.logger.webhook("", "Looping 1 time", "light green")
                else:
                    self.logger.webhook("", f"Looping {mondo_loot_times} times", "light green")
                self.keyboard.walk("a",3.55)
                for step in "ws" * mondo_loot_times:
                    if is_stopped():
                        break
                    for looting in range(6):
                        if is_stopped():
                            break
                        self.keyboard.walk(step,0.20)
                        self.keyboard.walk("d",2.65)
                        self.keyboard.walk(step,0.20)
                        self.keyboard.walk("a",2.65)
                knowsPlace = paused_seconds() == lootPaused
            else:
                self.disableShiftLock()
                self.logger.webhook("", "Mondo: the fight ended without a confirmed defeat, skipping the loot", "red", "screen")
                if not self.isMondoHopOn():
                    self.saveTiming("mondo")
            if self.isMondoHopOn() and not is_stopped():
                now = datetime.now(timezone.utc)
                if now.minute + now.second/60 < MONDO_HOP_UNTIL:
                    self.logger.webhook("", "Mondo hop: this mondo is done, hopping to another server", "light blue")
                    self.clear_task_status()
                    return self.mondoHop()
                #too late for another mondo this hour
                self.saveTiming("mondo")
                if self.mondoHopped and self._getRejoinServerLinks(True):
                    self.clear_task_status()
                    return self.mondoHopReturn()
        else: #if loot off, just idle
            mondo_buff_wait = self.setdat["mondo_buff_wait"]
            mondo_buff_wait_label = f"{mondo_buff_wait:g}" if isinstance(mondo_buff_wait, float) else str(mondo_buff_wait)
            end_time = time.perf_counter() + mondo_buff_wait * 60  
            self.logger.webhook("", f"Collecting for: {mondo_buff_wait_label} minutes", "yellow")
            with self.standingAtMondo():
                # if collecting tokens produced by bees
                if self.setdat["mondo_collect_token"]:
                    self.enableShiftLock()
                    try:
                        while time.perf_counter() < end_time and not is_stopped():
                            self.keyboard.walk("a", 0.45)
                            for slowmove in range(9):
                                self.keyboard.walk("d", 0.048, False) #move JUST EVER SO SLIGHTLY, maybe bumps in to wall less
                                time.sleep(0.035) 
                            time.sleep(3) #longer since we are not detecting anything
                    except BaseException:
                        # a Skip or Reset ends the wait here, as in the fight above
                        with contextlib.suppress(Exception):
                            self.releaseShiftLock()
                        raise
                    self.disableShiftLock()
                else:
                    knowsPlace = mayStay and self.setdat.get("walk_between_fields", False)
                    pausedBefore = paused_seconds()
                    while knowsPlace and time.perf_counter() < end_time and not is_stopped():
                        time.sleep(1)
                        knowsPlace = not self.blueTextImageSearch("died")
                    time.sleep(max(0, end_time - time.perf_counter()))
                    knowsPlace = knowsPlace and paused_seconds() == pausedBefore # the player may have been moved
            if is_stopped():
                self.clear_task_status()
                return False
            self.saveTiming("mondo") 
            self.logger.webhook("","Collected: Mondo Buff","light green", ping_category="ping_mondo_buff")
        #done
        fought = self.setdat["mondo_buff_damage"] or self.setdat["mondo_buff_loot"]
        if not (mayStay and knowsPlace and self.canWalkOn() and self.waitWhereGlidesStart(fought)):
            self.reset(convert=True)
        if is_stopped():
            self.clear_task_status()
            return False
        return True

    #accept mob and field and return them in the format used for timings.txt file
    #mob_field, eg ladybug_strawberry
    #werewolf is an exception, just return "werewolf"
    def formatMobTimingName(self, mob, field):
        if mob == "werewolf": return mob
        return f"{mob}_{field}"

    def hasMobRespawned(self, mob, field, timing = None):
        return self.hasRespawned(self.formatMobTimingName(mob, field), mobRespawnTimes[mob], True, timing)

    # When the Stump Snail may be fought again after a fight ran out of time
    stumpSnailRetryAt = 0

    def stumpSnailHeld(self):
        return time.time() < self.stumpSnailRetryAt

    # A boss attempt that ends without a kill leaves the respawn timing alone, so the queue needs a hold of
    # its own or it would fight the boss again on every pass. Each failure in a row doubles the wait, so a
    # boss this hive cannot beat stops eating the macro's time.
    BOSS_RETRY_FIRST_WAIT = 30 * 60
    BOSS_RETRY_MAX_WAIT = 4 * 60 * 60

    def bossHeld(self, mob):
        """Whether an attempt that did not kill this boss still holds it back."""
        return time.time() < getattr(self, "bossRetryState", {}).get(mob, (0, 0))[1]

    def _setBossRetry(self, mob, killed):
        """Release the boss after a kill, or hold it for a wait that grows with each failed attempt."""
        state = dict(getattr(self, "bossRetryState", {}))
        if killed:
            state.pop(mob, None)
        else:
            failures = state.get(mob, (0, 0))[0]
            wait = min(self.BOSS_RETRY_FIRST_WAIT * 2 ** failures, self.BOSS_RETRY_MAX_WAIT)
            state[mob] = (failures + 1, time.time() + wait)
        self.bossRetryState = state

    def bugRunAllows(self, mob, field):
        """Whether the bug run kills this mob in this field: the field is picked for the mob, and its
        minimum time between kills has passed since it was last killed in any field.
        Quest kills don't use this."""
        fields = self.setdat.get(f"{mob}_fields")
        if isinstance(fields, list) and field not in fields:
            return False
        try:
            minGap = float(self.setdat.get(f"{mob}_min_kill_interval", 0) or 0) * 60
        except (TypeError, ValueError):
            minGap = 0
        if minGap > 0:
            timings = self.getTiming()
            lastKill = max((timings.get(self.formatMobTimingName(mob, f), 0) or 0
                            for f, mobs in regularMobTypesInFields.items() if mob in mobs), default=0)
            if time.time() - lastKill < minGap:
                return False
        return True

    #to be used by the mob run walk paths
    #returns a list of mobs that have respawned
    def getRespawnedMobs(self, field):
        mobs = regularMobTypesInFields[field]
        out = []
        for m in mobs:
            if (self.setdat[m] and self.bugRunAllows(m, field) and self.hasMobRespawned(m, field)
                    and not getattr(self, "chainKillHeld", lambda _mob: False)(m)):
                out.append(m)
        return out

    #check which mobs have respawned in the field and reset their timings
    #killed is False when the fight ended without a "Defeated" message: the timers restart but no bugs are counted
    def setMobTimer(self, field, killed=True):
        if not field in regularMobTypesInFields: return
        timings = self.getTiming()
        mobs = regularMobTypesInFields[field]
        for m in mobs:
            timingName = self.formatMobTimingName(m, field)
            if not timingName in timings:
                continue
            if self.hasMobRespawned(m, field, timings[timingName]):
                timings[timingName] = time.time()
                if killed:
                    self.hourlyReport.addHourlyStat("bugs", regularMobQuantitiesInFields[field][m])
                noteWork = getattr(self, "noteWork", None)
                if callable(noteWork):
                    noteWork(f"kill_{m}")
        settingsManager.saveDict(settingsManager.getUserDataPath("timings.txt"), timings)

    def defeatNamesOtherMob(self, mob, screen):
        """Whether no Defeated message in this frame can be this bug's: each one names another bug, such as a
        rhino beetle beaten on the way to a werewolf, or is a gift line that only looks like one, such as
        "+4 Pineapples (from Festive Gift)". Any other message that names no bug may be this one's, so it counts."""
        template = self.adjustImage("./images/blue", "defeated")
        height = template.shape[0]
        screen = screen.copy()
        for _ in range(3):  # the feed can hold a few messages at once
            match = self.blueTextImageSearch("defeated", screen=screen)
            if not match:
                break
            y = match[1][1]
            top = max(0, y - height // 2)
            line = slice(top, y + height * 3 // 2)
            blank = line
            gift = False
            try:
                # only this line is read, so other messages in the feed don't decide it
                read = ocr.ocrRead(Image.fromarray(screen[line].copy()), bgr=True)
                text = self.convertCyrillic("".join(item[1][0] for item in read).lower()).lower()  # it can add a capital B
                if "from" in text:
                    # the edges can hold part of the next message, so a gift is judged by the matched one alone:
                    # the text whose top is nearest the match, which can be half or twice the picture's size
                    rows = [(min(p[1] for p in item[0]), max(p[1] for p in item[0]), item[1][0]) for item in read]
                    start, end, _text = min(rows, key=lambda row: abs(row[0] - (y - top)))
                    message = "".join(row[2] for row in rows if row[0] < (start + end) / 2 < row[1]).lower()
                    # farther away, it's another message and the matched one couldn't be read
                    near = abs(start - (y - top)) <= height / 4
                    gift = near and "from" in message and "defeat" not in message
                    if gift:
                        blank = slice(y, top + int(end) + 1)
            except InterruptRequested:
                raise
            except Exception:
                return False
            text = "".join(filter(str.isalpha, text))
            named = [name for name in mobRespawnTimes if name in text]
            # bosses aren't in mobRespawnTimes, so look for the name itself
            if mob in text or not (named or gift):
                return False
            screen[blank] = 0  # look for the next message
        return True

    #background thread function to determine if player has defeated the mob
    #time limit of 20/30/40s depending on bee count
    def mobRunAttackingBackground(self, mob):
        st = time.time()
        pausedAtStart = paused_seconds()
        if self.setdat["bees"] > 40:
            timeout = 20
        elif self.setdat["bees"] > 30:
            timeout = 30
        else:
            timeout = 40

        while self.mobRunStatus == "attacking" and not is_stopped():
            if wait_while_paused():
                break
            screen = self.blueTextScreen()
            if is_stopped():
                break
            if self.blueTextImageSearch("died", screen=screen):
                self.mobRunStatus = "dead"
                break
            elif self.blueTextImageSearch("defeated", screen=screen) and not self.defeatNamesOtherMob(mob, screen):
                self.mobRunStatus = "looting"
                break
            elif time.time() - st - (paused_seconds() - pausedAtStart) > timeout:
                self.mobRunStatus = "timeout"
                break
            time.sleep(0.15)
        if is_stopped():
            self.mobRunStatus = "done"

    def tokenLinkLines(self):
        """The (height, score) of each Token Link message in the blue text area, top first, faint ones included."""
        template = self.adjustImage("./images/blue", "tokenlink")
        height = template.shape[0]
        screen = self.blueTextScreen().copy()
        lines = []
        for _ in range(6):  # the feed holds only a few messages
            match = locateImageInScreen(template, screen, self.TOKEN_LINK_FAINT, return_scale=True)
            if not match:
                break
            score, (_, y), scale = match
            lines.append((y, score))
            screen[y:y + int(round(height * scale))] = 0  # all of it, even a match scaled up, then the next one
        return sorted(lines)

    def followTokenLinks(self, known, lines):
        """Whether `lines` holds a Token Link message that isn't one of `known`, the heights seen on the last look,
        and the heights to remember. Messages only ever move up, so an older one is level with or below where it is
        now. A faint match keeps a known message known but never counts as a new one."""
        if known is None:  # already on screen when looting started
            return False, [y for y, _ in lines]
        slack = self.adjustImage("./images/blue", "tokenlink").shape[0] // 2
        known = sorted(known)
        heights, new = [], False
        for y, score in sorted(lines, key=lambda line: (line[1] < self.TOKEN_LINK_SURE, line[0])):
            older = next((i for i, old in enumerate(known) if old >= y - slack), None)
            if older is not None:
                known.pop(older)
            elif score >= self.TOKEN_LINK_SURE:
                new = True
            else:
                continue
            heights.append(y)
        return new, heights

    TOKEN_LINK_SURE = 0.8
    TOKEN_LINK_FAINT = 0.65

    #background thread to check if token link is collected or the macro runs out of time (max 20s)
    def mobRunLootingBackground(self):
        known = None
        st = time.time()
        pausedAtStart = paused_seconds()
        while (
            self.mobRunStatus == "looting"
            and not is_stopped()
            and time.time() - st - (paused_seconds() - pausedAtStart) < 20
        ):
            if wait_while_paused():
                break
            new, known = self.followTokenLinks(known, self.tokenLinkLines())
            if new:
                time.sleep(0.5)
                if is_stopped():
                    break
                self.logger.webhook("","Collected Token Link", "pink", "blue")
                break
            time.sleep(0.15)
        self.mobRunStatus = "done"

    #seconds the loot walk waits for a token to show, and for the next one once it has seen some
    LOOT_SIGHT_WAIT = 3
    LOOT_IGNORED_TOKENS = MOB_LOOT_IGNORED_TOKENS

    def mobLootTokens(self, mob):
        """The (preferred, ignored) token lists for a mob's loot: its saved ones, or the default order."""
        preferred = str(self.setdat.get(f"{mob}_loot_preferred_tokens", "") or "").strip()
        ignored = str(self.setdat.get(f"{mob}_loot_ignored_tokens", "") or "").strip()
        default = MOB_LOOT_TOKEN_PRIORITY.get(mob)
        if default and not preferred and not ignored:
            preferred = ",".join(default)
            ignored = ",".join(name for name in LOOT_ALL_TOKENS if name not in default)
        return preferred, ",".join(filter(None, (self.LOOT_IGNORED_TOKENS, ignored)))

    def lootBySight(self, field, mob=None):
        """Collect a kill's drops by walking to the tokens Fuzzy AI Gather sees, until none are left. Returns False
        (nothing walked or nothing seen) when AI loot is off, the token model isn't installed, or no token shows up,
        so the fixed loot walk runs instead. Ends with mobRunStatus "done" once it has collected what it saw,
        or straight away, returning True, when every token is unchecked for this mob."""
        if not self.setdat.get("bug_run_ai_loot", True):
            return False
        from modules.misc import ai_gather_common as agc
        if not any((agc.MODEL_DIR / name).exists() for name in ("token_detection_standard.onnx", "token_detection_standard.mlmodelc")):
            return False
        preferred, ignored = self.mobLootTokens(mob)
        if mob in MOB_LOOT_TOKEN_PRIORITY and not preferred:  # every token is unchecked: leave the loot
            self.mobRunStatus = "done"
            return True
        fieldSetting = {
            **self.fieldSettings.get(field, {}),
            "shape": "fuzzy_ai_gather", "size": "m", "width": 5, "field_drift_compensation": False,
            "fuzzy_ai_preferred_tokens": preferred, "fuzzy_ai_ignored_tokens": ignored,
            "fuzzy_ai_hive_color": "all",
        }
        runner = GatherPatternRunner(
            settingsManager.getProjectRoot(),
            "fuzzy_ai_gather",
            alert=lambda failedPattern, error: terminal.warn(f"Loot pattern {failedPattern} failed: {error}. Using the fixed loot walk."),
            fatal_exceptions=(InterruptRequested,),
        )
        self.gatherStartTiles = None
        nameSpace = {
            "self": self,
            "setPatternYaw": lambda targetYaw: None,
            "pattern_ai_warmup_only": True,
            **self.aiGatherPatternVariables(field, fieldSetting),
            "pattern_sprinkler_spots": [(0.0, 0.0)],  # no sprinkler is placed in a bug run
            **field_pattern_variables(fieldSetting),
            **vars(patternEnvironment),
        }
        try:
            runner.warmup(nameSpace)
            state = self._fuzzy_ai_gather_state
            if runner.active_pattern == "fuzzy_ai_gather" and not state.get("ready"):
                runner.mark_failed(state.get("error") or "initialisation failed")
            if runner.active_pattern != "fuzzy_ai_gather":
                return False
            self.configureAIGatherCamera()
            nameSpace["pattern_ai_warmup_only"] = False
            lastSeen = time.time()
            seen = False
            while self.mobRunStatus == "looting" and not is_stopped():
                if self.checkPauseAndWait():
                    break
                runner.run_cycle(nameSpace, owner=self)
                if runner.active_pattern != "fuzzy_ai_gather":
                    return False
                now = time.time()
                if state.get("latest_target") or state.get("locked_target"):
                    seen, lastSeen = True, now
                elif now - lastSeen >= self.LOOT_SIGHT_WAIT:
                    if not seen:
                        return False
                    self.mobRunStatus = "done"
                time.sleep(0.02)
            return True
        finally:
            self.keyboard.releaseMovement()
            runner.finish(nameSpace)

    def killMob(self, mob, field, walkPath = None):
        mobName = mob
        if mob == "rhinobeetle": mobName = "rhino beetle"
        self.set_task_status("bugrun", activity=mob, details=f"Attacking in {field.title()}")
        self.logger.webhook("","{}: {} ({})".format("Travelling" if walkPath is None else "Walking", mobName.title(),field.title()),"light blue")
        self.mobRunStatus = "attacking"
        attackThread = threading.Thread(target=self.mobRunAttackingBackground, args=(mob,))
        attackThread.daemon = True
        if walkPath is None:
            try:
                if hasattr(self, "waitForBeesAtHive"):
                    if not self.waitForBeesAtHive():
                        self.clear_task_status()
                        return
                else:
                    self.waitForBees()
                    if is_stopped():
                        self.clear_task_status()
                        return
                if not self.travelToField(field, f"{mobName.title()}"):
                    self.clear_task_status()
                    return
                if is_stopped():
                    self.clear_task_status()
                    return
                self.goToField(field, "north")
            except InterruptRequested:
                self.mobRunStatus = "done"
                self.clear_task_status()
                raise
            if is_stopped():
                self.clear_task_status()
                return
            #attack the mob
            attackThread.start()
        else:
            #attack the mob
            #attack thread will start in the path
            self.canDetectNight = False
            try:
                exec(walkPath)
            except InterruptRequested:
                self.mobRunStatus = "done"
                if attackThread.is_alive(): attackThread.join()
                self.clear_task_status()
                raise
            finally:
                self.canDetectNight = True
            if is_stopped():
                self.mobRunStatus = "done"
                if attackThread.is_alive(): attackThread.join()
                self.clear_task_status()
                return
        self.location = field
        self.logger.webhook("","Attacking: {} ({})".format(mobName.title(),field.title()),"dark brown")
        if walkPath is not None:
            getattr(self, "noteChainedKill", lambda _mob: None)(mob)
        
        st = time.time()
        def updateHourlyTime():
            self.hourlyReport.addHourlyStat("bug_run_time", time.time()-st)
        #move in squares to evade attacks
        #save the last entered side and front keys. This will be used for the looting pattern
        distance = 0.7
        lastSideKey = "d"
        lastFrontKey = "s"
        def dodgeWalk(k,t):
            nonlocal lastSideKey, lastFrontKey
            if k in ["w", "s"]: lastFrontKey = k
            elif k in ["a","d"]: lastSideKey = k
            self.keyboard.walk(k, t)
        walkPattern = (
            ("s", distance*1.2),
            ("a", distance*1.8),
            ("w", distance*1.2),
            ("d", distance*1.8),
        )
        try:
            while True:
                if is_stopped():
                    self.mobRunStatus = "done"
                    break
                if self.checkPauseAndWait():
                    # Stop was requested while paused
                    self.mobRunStatus = "done"
                    break
                for k, t in walkPattern:
                    if is_stopped():
                        self.mobRunStatus = "done"
                        break
                    dodgeWalk(k, t)
                    if self.mobRunStatus != "attacking": break
                if is_stopped() or self.mobRunStatus != "attacking": break
        except InterruptRequested:
            self.mobRunStatus = "done"
            if attackThread.is_alive(): attackThread.join()
            self.clear_task_status()
            raise

        attackThread.join()
        if is_stopped():
            self.clear_task_status()
            return
        if self.mobRunStatus == "dead":
            if hasattr(self, "notePlayerDied"):
                self.notePlayerDied()
            self.logger.webhook("","Player died", "red","screen", ping_category="ping_character_deaths")
            updateHourlyTime()
            self.clear_task_status()
            return
        elif self.mobRunStatus == "timeout":
            self.setMobTimer(field, killed=False)
            self.logger.webhook("","Could not kill {} in time. Maybe it hasn't respawned?".format(mobName.title()), "orange", "screen")
            updateHourlyTime()
            self.clear_task_status()
            return
        if self.mobRunStatus == "looting":  # the Defeated message was seen
            statistics.record("bug_fights_won", 1)
        try:
            time.sleep(1.5)
        except InterruptRequested:
            self.clear_task_status()
            raise
        if is_stopped():
            self.clear_task_status()
            return
        if not self.setdat.get(f"{mob}_loot", True):
            self.logger.webhook("", "Defeated: {} (loot collection off)".format(mobName.title()), "bright green", "screen")
            self.mobRunStatus = "done"
            self.setMobTimer(field)
            self.clear_task_status()
            updateHourlyTime()
            self.runPath(f"mob_runs/{field}", fileMustExist=False)
            return
        #loot
        self.logger.webhook("", "Looting: {}".format(mobName.title()), "bright green", "screen")
        #start another background thread to check for token link/time limit
        lootThread = threading.Thread(target=self.mobRunLootingBackground)
        lootThread.daemon = True
        lootThread.start()
        def lootPattern(f, s):
            if lastSideKey == "a":
                startSideKey = "d"
            elif lastSideKey == "d":
                startSideKey = "a"

            if lastFrontKey == "w":
                startFrontKey = "s"
            elif lastFrontKey == "s":
                startFrontKey = "w"

            while True:
                if self.checkPauseAndWait():
                    return  # Stop was requested
                for _ in range(2):
                    self.keyboard.walk(startFrontKey, 0.72*f)
                    if self.mobRunStatus == "done": return
                    self.keyboard.walk(startSideKey, 0.1*s)
                    if self.mobRunStatus == "done": return
                    self.keyboard.walk(lastFrontKey, 0.72*f)
                    if self.mobRunStatus == "done": return
                    self.keyboard.walk(startSideKey, 0.1*s)
                    if self.mobRunStatus == "done": return
                for _ in range(2):
                    self.keyboard.walk(startFrontKey, 0.72*f)
                    if self.mobRunStatus == "done": return
                    self.keyboard.walk(lastSideKey, 0.1*s)
                    if self.mobRunStatus == "done": return
                    self.keyboard.walk(lastFrontKey, 0.72*f)
                    if self.mobRunStatus == "done": return
                    self.keyboard.walk(lastSideKey, 0.1*s)
                    if self.mobRunStatus == "done": return
        try:
            if not self.lootBySight(field, mob):
                lootPattern(1.35, 2.5)
        except InterruptRequested:
            self.mobRunStatus = "done"
            if lootThread.is_alive(): lootThread.join()
            self.clear_task_status()
            raise
        if is_stopped():
            self.mobRunStatus = "done"
            lootThread.join()
            self.clear_task_status()
            return
        self.setMobTimer(field)
        self.clear_task_status()
        lootThread.join()
        if is_stopped():
            self.mobRunStatus = "done"
            return
        #check if there are paths for the macro to walk to other fields for mob runs
        #run a path in the field format
        updateHourlyTime()
        self.runPath(f"mob_runs/{field}", fileMustExist=False)


    def stumpSnail(self):
        sideTaskIntervalMinutes = self.setdat.get("stump_snail_balloon_interval", 0)
        try:
            sideTaskInterval = max(0, int(sideTaskIntervalMinutes)) * 60
        except (TypeError, ValueError):
            sideTaskInterval = 0
        try:
            # 0 lets the fight run until the snail dies
            maxFightTime = max(0, float(self.setdat.get("stump_snail_max_kill_time", 30) or 0)) * 60
        except (TypeError, ValueError):
            maxFightTime = 0
        convertWhenFull = self.setdat.get("stump_snail_convert", False)
        useAIGather = self.setdat.get("stump_snail_pattern", "click") == "ai gather"
        patternDuration = 120
        aiFight = None  # (runner, namespace) while Fuzzy AI Gather is running at the sprinkler

        def goToStump():
            for _ in range(3):
                if is_stopped():
                    return False
                if getattr(self, "beesRestingAfterDeath", False) is True and hasattr(self, "waitForBeesAtHive"):
                    if not self.waitForBeesAtHive(onlyAfterDeath=True):
                        return False
                if self.walksToField("stump"):
                    self.walkToRamp()
                elif not self.cannon():
                    return False
                self.logger.webhook("", "Travelling: Stump Snail", "light blue")
                self.goToField("stump")
                if is_stopped():
                    return False
                if self.placeSprinkler():
                    if is_stopped():
                        return False
                    # Set status to attacking for hotbar logic; resets clear it
                    self.set_task_status("attacking", activity="stump_snail")
                    return True
                if is_stopped():
                    return False
                self.logger.webhook("", "Failed to land in stump field", "red", "screen", ping_category="ping_critical_errors")
                self.reset()
                if is_stopped():
                    return False
            return False

        def runGatherPattern(patternName, field, duration):
            st = time.time()
            mouse.moveBy(10, 5)
            self.keyboard.releaseMovement()
            # patterns read the field's size, width and movement keys, as in a normal gather
            nameSpace = {
                **locals(),
                **field_pattern_variables(self.fieldSettings.get(field, {})),
                **vars(patternEnvironment),
                "setPatternYaw": lambda targetYaw: None,
            }
            patternRunner = GatherPatternRunner(
                settingsManager.getProjectRoot(),
                patternName,
                alert=lambda failedPattern, error: self.logger.webhook(
                    "Gather Pattern Failed",
                    f"{failedPattern}: {error}. Using e_lol for the rest of this side task." + guide("troubleshooting/gathering"),
                    "red",
                    ping_category="ping_critical_errors",
                ),
                fatal_exceptions=(InterruptRequested,),
            )
            try:
                while time.time() - st < duration:
                    if self.checkPauseAndWait():
                        break
                    mouse.mouseDown()
                    try:
                        patternRunner.run_cycle(nameSpace, owner=self)
                    except InterruptRequested:
                        raise
                    except Exception:
                        terminal.exception("The pattern failed during a fight")
                        break
                    mouse.mouseUp()
            finally:
                mouse.mouseUp()
                patternRunner.finish(nameSpace)

        def startAIFight():
            """Start Fuzzy AI Gather at the sprinkler just placed: it gathers in place, walks out for the
            stump field's wanted tokens and returns to the sprinkler. None if it can't run."""
            stump = self.fieldSettings["stump"]
            preset = stump.get("pattern_presets", {}).get("fuzzy_ai_gather", {})
            fieldSetting = {**stump, "shape": "fuzzy_ai_gather", **{k: preset[k] for k in ("size", "width", "field_drift_compensation") if k in preset}}
            # sprout idle square: stand at the sprinkler with tiny steps until a wanted token appears
            runner = GatherPatternRunner(
                settingsManager.getProjectRoot(),
                "fuzzy_ai_gather",
                alert=lambda failedPattern, error: self.logger.webhook(
                    "Gather Pattern Failed",
                    f"{failedPattern}: {error}. Clicking in place for the rest of the fight.",
                    "red",
                    ping_category="ping_critical_errors",
                ),
                fatal_exceptions=(InterruptRequested,),
            )
            self._fuzzy_ai_gather_state = {}  # the pattern tracks its position from this new sprinkler
            # no gather() ran here: the pattern starts at this sprinkler, not at a field start walk,
            # so an offset left by the previous gather would anchor the bounds check to the wrong point
            self.gatherStartTiles = None
            nameSpace = {
                "self": self,
                "setPatternYaw": lambda targetYaw: None,
                "pattern_ai_warmup_only": True,
                **self.aiGatherPatternVariables("stump", fieldSetting, sproutIdleSquare=True),
                **field_pattern_variables(fieldSetting),
                **vars(patternEnvironment),
            }
            try:
                runner.warmup(nameSpace)
                state = self._fuzzy_ai_gather_state
                if runner.active_pattern == "fuzzy_ai_gather" and not state.get("ready"):
                    runner.mark_failed(state.get("error") or "initialisation failed")
                if runner.active_pattern != "fuzzy_ai_gather":
                    runner.finish(nameSpace)
                    return None
                self.configureAIGatherCamera()
            except BaseException:
                runner.finish(nameSpace)
                raise
            nameSpace["pattern_ai_warmup_only"] = False
            return runner, nameSpace

        def fightStep():
            nonlocal aiFight, useAIGather
            if useAIGather and aiFight is None:
                aiFight = startAIFight()
                useAIGather = aiFight is not None
            if not useAIGather:
                mouse.click()
                return
            runner, nameSpace = aiFight
            mouse.mouseDown()
            try:
                runner.run_cycle(nameSpace, owner=self)
            finally:
                mouse.mouseUp()
            if runner.active_pattern != "fuzzy_ai_gather":
                endFight()
                useAIGather = False

        def endFight():
            """Release the mouse and stop the AI's scanner threads. Safe to call at any point, however the fight stops."""
            nonlocal aiFight
            mouse.mouseUp()
            if aiFight is not None:
                runner, nameSpace = aiFight
                aiFight = None
                self.keyboard.releaseMovement()
                runner.finish(nameSpace)

        def runSideTask():
            self.logger.webhook("", "Stump Snail: Running periodic side task", "dark brown")
            self.reset(convert=False)
            if is_stopped():
                return False
            if self.travelToField("pine tree", "Stump Snail side task", resetIfAway=False):
                self.goToField("pine tree")
                if is_stopped():
                    return False
                runGatherPattern("skillet", "pine tree", patternDuration)
                if is_stopped():
                    return False
                self.reset(convert=True)
                if is_stopped():
                    return False
            return goToStump()

        def runConvert():
            self.logger.webhook("", "Stump Snail: Backpack full, converting", "dark brown")
            self.reset(convert=True)
            if is_stopped():
                return False
            return goToStump()

        if not goToStump():
            return

        try:
            keepOldData = None
            fightStart = cycleStart = time.time()
            def fightTimedOut():
                return maxFightTime > 0 and time.time() - fightStart >= maxFightTime
            nextVisionCheck = 0.0
            while keepOldData is None and not is_stopped():
                backpackFull = False
                while True:
                    if self.checkPauseAndWait():
                        self.clear_task_status()
                        return
                    if is_stopped():
                        mouse.mouseUp()
                        self.clear_task_status()
                        return
                    fightStep()
                    now = time.time()
                    # A kill takes priority over leaving for a side task or timing out.
                    sideTaskDue = sideTaskInterval > 0 and now - cycleStart >= sideTaskInterval
                    if not useAIGather and now < nextVisionCheck and not sideTaskDue and not fightTimedOut():
                        continue
                    nextVisionCheck = now + 0.25
                    keepOldData = self.keepOldCheck()
                    if keepOldData is not None:
                        endFight()
                        break
                    if fightTimedOut():
                        break
                    backpackFull = convertWhenFull and self.getBackpack() >= 100
                    if backpackFull or sideTaskInterval <= 0 or time.time() - cycleStart >= sideTaskInterval:
                        mouse.mouseUp()
                        break

                if keepOldData is not None:
                    break
                if fightTimedOut():
                    # Not a kill, so no timing is saved. The snail waits as long as the fight lasted so other tasks get their turn.
                    self.stumpSnailRetryAt = time.time() + maxFightTime
                    self.logger.webhook("", f"Stump Snail: max fight time ({maxFightTime / 60:g} minutes) reached, leaving", "orange", "screen")
                    self.clear_task_status()
                    return
                # The sprinkler is replaced after a side task or convert, so the AI restarts there
                if sideTaskInterval > 0 and time.time() - cycleStart >= sideTaskInterval or backpackFull:
                    endFight()
                # The periodic side task already converts, so it covers a full backpack too
                if sideTaskInterval > 0 and time.time() - cycleStart >= sideTaskInterval:
                    if not runSideTask():
                        self.clear_task_status()
                        return
                    cycleStart = time.time()
                elif backpackFull and not runConvert():
                    self.clear_task_status()
                    return
        finally:
            endFight()  # also on stop or interrupt, so no keys or mouse button stay held
            self.set_task_status(None, update_presence=False)  # Reset status after attack
        if is_stopped():
            self.clear_task_status()
            return
        #handle the other stump snail
        self.hourlyReport.addHourlyStat("bosses", 1)
        self.logger.webhook("","Stump Snail Killed","bright green", "screen", ping_category="ping_mob_events")
        self.saveTiming("stump_snail")
        self._answerAmulet(self.setdat["stump_snail_amulet"], keepOldData)

        self.clear_task_status()

    def _answerAmulet(self, amulet, keepOldData):
        """Answer an open Keep Old / Replace popup the way the boss's Amulet setting says."""
        def keepOld():
            time.sleep(0.5)
            if is_stopped():
                return
            mouse.moveTo(*keepOldData)
            mouse.click()

        def replace():
            time.sleep(0.5) # as in keepOld: let the popup settle before clicking it
            if is_stopped():
                return
            replaceImg = self.adjustImage("./images/menu", "replace")
            x = self.robloxWindow.mx + self.robloxWindow.mw/2-300
            y = self.robloxWindow.my
            res = locateImageOnScreen(replaceImg, x, y, 650, self.robloxWindow.mh, 0.8)
            if is_stopped():
                return
            if res is not None:
                ix, iy = [j//self.robloxWindow.multi for j in res[1]]
                mouse.moveTo(x + ix + 5, y + iy + 5)
                mouse.click()
                return
            mouse.moveTo(keepOldData[0] + 170, keepOldData[1])
            mouse.click()
        if amulet == "keep":
            keepOld()
        elif amulet == "replace":
            replace()
        elif amulet == "stop":
            # Anti-AFK clicks must not land on the Keep Old / Replace buttons in the center
            self.moveMouseToDefault()
            while not is_stopped():
                if not self.keepOldCheck():
                    break
                if self.checkPauseAndWait():
                    break
                mouse.click()
        elif amulet == "wait for command":
            self.set_task_status("amulet_wait", update_presence=False)
            #wait for user to send command to bot
            self.moveMouseToDefault()
            while self.status.value == "amulet_wait" and not is_stopped():
                if self.checkPauseAndWait():
                    break
                mouse.click()
            if not is_stopped():
                if self.status.value == "amulet_keep":
                    keepOld()
                elif self.status.value == "amulet_replace":
                    replace()

    #implementation of natro's nm_loot function
    def nmLoot(self, length, reps, dirKey):
        for _ in range(reps):
            self.keyboard.tileWalk("w", length)
            self.keyboard.tileWalk(dirKey, 1.5)
            self.keyboard.tileWalk("s", length)
            self.keyboard.tileWalk(dirKey, 1.5)

    def coconutCrabBackground(self, stopEvent):
        while not stopEvent.is_set() and self.bossStatus is None:
            # While paused, defer screen capture/OCR; waiting on the event keeps stop responsive
            while is_paused() and not stopEvent.wait(0.25):
                pass
            if stopEvent.is_set() or self.bossStatus is not None:
                break
            screen = self.blueTextScreen()
            if stopEvent.is_set():
                return
            died = self.blueTextImageSearch("died", screen=screen)
            defeated = self.blueTextImageSearch("coconutcrab_defeat", 0.8, screen=screen)
            if stopEvent.is_set():
                return
            if died:
                self.died = True
            if defeated:
                self.bossStatus = "defeated"
            # OCR back to back would compete with the fight for CPU
            stopEvent.wait(0.25)

    def coconutCrab(self):
        self.set_task_status("coconut_crab", activity="coconut_crab")
        # One scan can read the death and the defeat message together, and the death is handled first, so a
        # defeat confirmed on any attempt has to outlive the retry that follows it.
        confirmedDefeat = False
        try:
            for attempt in range(2):
                if getattr(self, "beesRestingAfterDeath", False) is True and hasattr(self, "waitForBeesAtHive"):
                    if not self.waitForBeesAtHive(onlyAfterDeath=True):
                        if attempt > 0 and not is_stopped():
                            break
                        return
                travelled = self.travelToField("coconut", "Coconut Crab")
                if not travelled:
                    # An attempt that already fought still has to record its outcome when the trip back
                    # fails, or the boss is fought again on the next pass and a confirmed defeat is lost.
                    # A Stop still returns; even the defeat announcement must be skipped.
                    if attempt > 0 and not is_stopped():
                        break
                    return
                self.logger.webhook("","Travelling: Coconut Crab","light blue")
                self.goToField("coconut")
                if is_stopped():
                    return
                self.keyboard.walk("s", 1)
                self.keyboard.walk("d", 3)
                self.died = False
                self.bossStatus = None
                st = time.time()
                # Each attempt gets its own detection worker, so it never runs during cannon
                # travel or reset(), and a retry always has a live worker
                stopEvent = threading.Event()
                cocoThread = threading.Thread(target=self.coconutCrabBackground, args=(stopEvent,))
                cocoThread.daemon = True
                cocoThread.start()
                try:
                    while not is_stopped():
                        mouse.mouseDown()
                        #simplified version of natro's coco crab pattern
                        for i in range(2):
                            self.keyboard.walk("a",6, False)
                            self.keyboard.walk("d",6-i*1.8, False)
                        self.keyboard.walk("s",2)
                        time.sleep(4.5)
                        self.keyboard.walk("w",1)
                        mouse.mouseUp()
                        # Respect user-configurable max kill time (minutes)
                        max_kill_time = self.setdat.get("coconut_crab_max_kill_time", 15)
                        if self.bossStatus is None and not self.died and time.time() - st > max_kill_time * 60:
                            self.bossStatus = "timelimit"
                        if self.died or self.bossStatus is not None:
                            break
                finally:
                    stopEvent.set()
                    mouse.mouseUp()
                    # Bounded join so a stalled OCR call cannot block interrupt handling
                    cocoThread.join(timeout=5)

                if self.bossStatus == "defeated":
                    confirmedDefeat = True
                if is_stopped():
                    return
                if self.died:
                    if hasattr(self, "notePlayerDied"):
                        self.notePlayerDied()
                    self.logger.webhook("", "Died to Coconut Crab", "red", ping_category="ping_character_deaths")
                    if attempt == 0:
                        self.reset(convert=False)
                        if is_stopped():
                            return
                    self.died = False
                elif self.bossStatus is not None:
                    break
            if self.bossStatus == "timelimit":
                self.logger.webhook("", "Time Limit: Coconut Crab", "red", ping_category="ping_critical_errors")
            elif self.bossStatus == "defeated":
                self.hourlyReport.addHourlyStat("bosses", 1)
                if travelled:
                    self.keyboard.walk("a", 2)
                self.logger.webhook("", "Defeated: Coconut Crab", "bright green", "screen", ping_category="ping_mob_events")
                if travelled:
                    for direction in "da" * 3:
                        self.nmLoot(9, 4, direction)
        finally:
            mouse.mouseUp()
            self.clear_task_status()
        if is_stopped():
            return
        self.hourlyReport.addHourlyStat("bug_run_time", time.time()-st)
        if confirmedDefeat:
            self.saveTiming("coconut_crab")
        self._setBossRetry("coconut_crab", confirmedDefeat)
        self.reset()

    def _collectKingBeetleLoot(self):
        self.keyboard.walk("a", 1)
        self.keyboard.walk("w", 3)
        for i in range(3):
            self.keyboard.walk("a", 0.25)
            self.keyboard.walk("s", 2)
            self.keyboard.walk("a", 0.25)
            self.keyboard.walk("w", 2)
        sleep(1)

    def _collectTunnelBearLoot(self):
        self.keyboard.walk("d", 2.5)
        self.keyboard.walk("a", 5)
        sleep(1)

    def _runSimpleBoss(self, field, field_key, label, path, timeout, timing_key, collect_loot, amulet=None):
        st = time.time()
        for attempt in range(2):
            if getattr(self, "beesRestingAfterDeath", False) is True and hasattr(self, "waitForBeesAtHive"):
                if not self.waitForBeesAtHive(onlyAfterDeath=True):
                    if attempt > 0 and not is_stopped():
                        break
                    self.clear_task_status()
                    return
            travelled = self.travelToField(field, label)
            if not travelled:
                # An attempt that already fought still has to record its outcome when the trip back fails,
                # or the boss is fought again on the next pass.
                if attempt > 0:
                    break
                return
            self.logger.webhook("", f"Travelling: {label}", "light blue")
            self.goToField(field_key)
            if is_stopped():
                self.clear_task_status()
                return
            self.died = False
            self.bossStatus = None
            self.runPath(path)
            if is_stopped():
                self.clear_task_status()
                return
            deadline = time.time() + timeout

            while self.bossStatus is None and not self.died and not is_stopped():
                if time.time() >= deadline:
                    self.bossStatus = "timelimit"
                    break
                screen = self.blueTextScreen()
                # A rhino beetle can be beaten on the way to the boss, so its message doesn't end the fight.
                if self.blueTextImageSearch("defeated", screen=screen) and not self.defeatNamesOtherMob(timing_key.replace("_", ""), screen):
                    self.bossStatus = "defeated"
                    # Record the confirmed kill before reward collection can be interrupted.
                    self.hourlyReport.addHourlyStat("bosses", 1)
                    break
                if self.blueTextImageSearch("died", screen=screen):
                    self.died = True
                    break
                self.keyboard.walk("d", 0.25)
                sleep(0.75)

            if is_stopped():
                self.clear_task_status()
                return

            if self.bossStatus == "defeated":
                collect_loot()

            if self.died:
                if hasattr(self, "notePlayerDied"):
                    self.notePlayerDied()
                self.logger.webhook("", f"Died to {label}", "red", ping_category="ping_character_deaths")
                if attempt == 0:
                    self.reset(convert=False)
                    if is_stopped():
                        self.clear_task_status()
                        return
                self.died = False
            elif self.bossStatus is not None:
                break

        if is_stopped():
            self.clear_task_status()
            return
        if self.bossStatus == "timelimit":
            self.logger.webhook("", f"Time Limit: {label}", "red", "screen", ping_category="ping_critical_errors")
        elif self.bossStatus == "defeated":
            self.logger.webhook("", f"Defeated: {label}", "bright green", "screen", ping_category="ping_mob_events")
        self.hourlyReport.addHourlyStat("bug_run_time", time.time()-st)
        defeated = self.bossStatus == "defeated"
        if defeated:
            self.saveTiming(timing_key)
        self._setBossRetry(timing_key, defeated)
        if amulet is not None and travelled:
            if not defeated:
                # Stop during polling must count the fight for Task Rules even without a kill timing.
                getattr(self, "noteWork", lambda _name: None)(timing_key)
            # Only some kills drop an amulet. Check after a time limit too, in case the defeat message was missed.
            for _ in range(3):
                keepOldData = self.keepOldCheck()
                if keepOldData is not None:
                    if not defeated:
                        # The popup only opens for an amulet drop, so a kill happened even though
                        # the defeat message was not read. Saved before the popup is answered, so an
                        # interrupt while answering cannot lose the kill.
                        self.saveTiming(timing_key)
                        self._setBossRetry(timing_key, True)
                    self._answerAmulet(amulet, keepOldData)
                    break
                sleep(0.5)
            if is_stopped():
                self.clear_task_status()
                return
        self.reset()

    def kingBeetle(self):
        self._runSimpleBoss("blue flower", "blue_flower", "King Beetle", "boss/king_beetle", 15*60, "king_beetle", self._collectKingBeetleLoot,
                            amulet=self.setdat["king_beetle_amulet"])

    def tunnelBear(self):
        self._runSimpleBoss("pineapple", "pineapple", "Tunnel Bear", "boss/tunnel_bear", 150, "tunnel_bear", self._collectTunnelBearLoot)
