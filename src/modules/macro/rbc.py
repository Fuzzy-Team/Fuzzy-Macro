import os
import threading
from collections import Counter
from types import SimpleNamespace

import cv2
from PIL import Image

import modules.controls.mouse as mouse
import modules.misc.settingsManager as settingsManager
import modules.rbc_rules as rules
import modules.screen.ocr as ocr
from modules.controls.sleep import is_stopped, pause_aware_time as time
from modules.macro.game_data import regularMobTypesInFields
from modules.screen.screenshot import mssScreenshotNP
from modules.submacros.tadAltSync import enabled_alt_webhooks

# The task is due again this long after it found no Robo Pass, or once the free dispenser gave one
RETRY_WITHOUT_PASS = 4 * 60 * 60
PASS_PURCHASE_INTERVAL = 24 * 60 * 60
PANEL_CHECK_SECONDS = 5
SETUP_SECONDS = 6 * 60  # reading the window can take 3 seconds on Windows
SNAPSHOTS_KEPT = 20

# A Yes is only clicked when the box it is in says one of these
START_QUESTION = ("pass",)
BUY_QUESTION = ("ticket",)
QUIT_QUESTION = ("quit", "leave", "giveup", "endthechallenge", "endyourchallenge")
SHOP_BUTTONS = ("craft", "craftitem", "buy", "purchase")
HASTY_BEE_SPEED = 1.15

# A round lasts 5 minutes and the hive only has a few bees, so nothing else may cut in
CHALLENGE_SETTINGS = {
    "Auto_Field_Boost": False,
    "stinger_hunt": False,
    "mondo_buff": False,
    "sticker_stack": False,
    "stump_tap": False,
    "pine_tap": False,
    "wreath": False,
    "inactive_honey_reset": False,
    "quest_progress_watch": False,
    "badge_progress_watch": False,
    "convert_balloon": "never",
    "convert_max_backpack": 0,
    "bees": 50,  # only used for how long to wait for the bees to come out
}
GATHER_SETTINGS = {
    "infinite_gather": False,
    "plant_sprout": False,
    "skip_travel": False,
    "honey_wreath_return": False,
    "return": "reset",
}


class RoboBearMixin:
    rbcRecord = None  # the challenge in progress, kept so a Reset picks it up again
    _rbcAltField = None
    _rbcAtRoboBear = False  # still standing where the last talk with Robo Bear left the player

    def roboBearChallengeDue(self):
        """False only while there is no Robo Pass left and nowhere to get one."""
        noPassAt = self.getTiming("robo_bear_challenge") or 0
        freePassAt = self.getTiming("robo_pass_dispenser") or 0
        return freePassAt > noPassAt or self.hasRespawned("robo_bear_challenge", RETRY_WITHOUT_PASS)

    def roboBearChallenge(self):
        saved, savedMobs = self.setdat, getattr(self, "questGatherInterruptMobs", {})
        self.setdat = {**saved, **CHALLENGE_SETTINGS}
        self.questGatherInterruptMobs = {}
        self.set_task_status("robo_bear_challenge", activity="robo bear challenge")
        try:
            for _ in range(max(1, min(20, int(saved.get("rbc_runs", 1) or 1)))):
                if is_stopped() or not self._playChallenge():
                    break
        finally:
            self.setdat, self.questGatherInterruptMobs = saved, savedMobs
            self._rbcSetSpeed(None)
            self.clear_task_status()
            if self._rbcAltField is not None:
                self._rbcAltField = None
                # After Stop the alts stay where they are
                if not is_stopped():
                    self.tadAltSync.initialize_alts()

    def _rbcSetSpeed(self, record):
        """The challenge swaps the hive out, so Hasty Bee's speed is gone until it is picked. None restores."""
        normal = getattr(self, "_rbcNormalSpeed", None)
        if normal is None:
            if record is None or not self.setdat.get("rbc_hasty_bee", False):
                return
            normal = self._rbcNormalSpeed = (self.keyboard.ws, self.keyboard.hasteCompensation.baseMoveSpeed)
        slower = 1 if record is None or "hasty" in record.bees else HASTY_BEE_SPEED
        self.keyboard.ws, self.keyboard.hasteCompensation.baseMoveSpeed = (speed / slower for speed in normal)
        if record is None:
            self._rbcNormalSpeed = None

    # Reading the screen

    def _rbcCapture(self, x, y, w, h):
        """A BGR capture of a region given in points from the Roblox window's top left, kept inside the window."""
        window = self.robloxWindow
        x, y = max(0, int(x)), max(0, int(y))
        w, h = int(min(w, window.mw - x)), int(min(h, window.mh - y))
        return cv2.cvtColor(mssScreenshotNP(window.mx + x, window.my + y, w, h), cv2.COLOR_BGRA2BGR), x, y

    def _rbcTitle(self, image, minWidth, maxWidth, minHeight, maxHeight):
        """(x, y, w, h) in points of a green title bar in a capture, or None."""
        multi = self.robloxWindow.multi
        mask = cv2.inRange(cv2.cvtColor(image, cv2.COLOR_BGR2HSV), (48, 100, 170), (68, 255, 245))
        for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            x, y, w, h = [value / multi for value in cv2.boundingRect(contour)]
            if minWidth <= w <= maxWidth and minHeight <= h <= maxHeight and cv2.contourArea(contour) > 0.6 * w * h * multi ** 2:
                return x, y, w, h
        return None

    def _rbcRead(self, image, scale=1.0, enlarge=False):
        """Text lines of a BGR image. `scale` is the image's pixels per challenge window pixel."""
        if enlarge:
            image = cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            scale *= 2
        lines = []
        for row in ocr.ocrRead(Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))):
            box, text = row[0], row[1][0]
            if text and len(box) >= 3:
                lines.append(rules.Line(self.convertCyrillic(text), round((box[0][0] + box[2][0]) / 2 / scale),
                                        round((box[0][1] + box[2][1]) / 2 / scale)))
        return lines

    def readChallengeWindow(self):
        """The quest, bee or upgrade window as a rules.Screen, or None when it isn't open."""
        window = self.robloxWindow
        image, left, top = self._rbcCapture(window.mw // 2 - 480, window.mh // 2 - 330, 960, 620)
        title = self._rbcTitle(image, 440, 640, 55, 90)
        if title is None:
            return None
        x, y, w, _ = title
        size = w / rules.TITLE_WIDTH  # points per challenge window pixel
        multi = window.multi
        # The Cogs count is left of the window. The list of active upgrades on the right isn't needed.
        cropLeft = max(0, int((x - 205 * size) * multi))
        crop = image[int(y * multi):int((y + 520 * size) * multi), cropLeft:int((x + w + 5) * multi)]
        self._rbcOrigin = (left + x, top + y, size)
        shift = (x * multi - cropLeft) / (size * multi)
        screen = rules.parse_screen([line._replace(x=line.x - shift) for line in self._rbcRead(crop, size * multi)])
        for upgrade in screen.upgrades:
            if upgrade.cost is None:
                # The Windows text reader can miss a lone digit unless it is enlarged
                pixels = size * multi
                boxLeft, boxWidth = rules.UPGRADE_COST_BOX
                boxLeft, boxTop = int((boxLeft + shift) * pixels), int((upgrade.y - 15) * pixels)
                box = crop[boxTop:boxTop + int(30 * pixels), boxLeft:boxLeft + int(boxWidth * pixels)]
                upgrade.cost = rules.upgrade_cost(self._rbcRead(box, pixels, enlarge=True))
        return screen

    def readRoundPanel(self):
        """The round panel at the right edge, or None when no challenge is running. Its lines are relative to
        the panel's top left."""
        window = self.robloxWindow
        image, left, top = self._rbcCapture(window.mw - 330, window.mh * 0.2, 330, window.mh * 0.6)
        title = self._rbcTitle(image, 170, 260, 30, 55)
        if title is None:
            return None
        x, y, w, h = title
        multi = window.multi
        crop = image[int((y + h) * multi):int((y + rules.PANEL_HEIGHT) * multi), int(x * multi):int((x + w) * multi)]
        lines = self._rbcRead(crop, multi, enlarge=multi == 1)
        status, objectives = rules.parse_round(lines)
        found, seconds = rules.find_line(lines, "round"), rules.seconds_left(lines)
        return SimpleNamespace(
            status=status, objectives=objectives, seconds=seconds, cogs=rules.panel_cogs(lines),
            blank=status == "unknown" and seconds is None,
            round=rules.parse_number(found.text) if found else None, quit=rules.find_line(lines, "quit"),
            origin=(left + x, top + y + h, 1))

    def _rbcMiddle(self):
        """Text in the middle and lower part of the window, where dialogue, prompts and rewards show."""
        window = self.robloxWindow
        image, left, top = self._rbcCapture(window.mw * 0.2, window.mh * 0.15, window.mw * 0.6, window.mh * 0.8)
        self._rbcOrigin = (left, top, 1)
        return self._rbcRead(image, window.multi)

    def _rbcClick(self, x, y, origin=None):
        """Click a point given in the coordinates of the last read."""
        if self.checkPauseAndWait():
            return
        left, top, size = origin or self._rbcOrigin
        mouse.moveTo(int(self.robloxWindow.mx + left + x * size), int(self.robloxWindow.my + top + y * size))
        time.sleep(0.15)
        mouse.moveBy(2, 2)
        time.sleep(0.1)
        mouse.click()
        time.sleep(0.2)
        self.moveMouseToDefault()

    def _rbcLog(self, text, color="light blue", screen=False):
        extra = ("screen",) if screen else ()
        self.logger.webhook("Robo Bear Challenge", text, color, *extra, route_category="activities")

    def _rbcSnapshot(self):
        """Save what is on screen, so an unexpected one can be looked at. The path, or "" when it couldn't be saved."""
        try:
            folder = settingsManager.getUserDataPath("rbc_snapshots")
            os.makedirs(folder, exist_ok=True)
            window = self.robloxWindow
            image = self._rbcCapture(0, 0, window.mw, window.mh)[0]
            path = os.path.join(folder, time.strftime("%Y-%m-%d_%H-%M-%S") + ".png")
            Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)).save(path)
            for old in sorted(name for name in os.listdir(folder) if name.endswith(".png"))[:-SNAPSHOTS_KEPT]:
                os.remove(os.path.join(folder, old))
            return path
        except Exception as error:
            print(f"Robo Bear Challenge: could not save a screenshot ({error})")
            return ""

    def _rbcProblem(self, text, color="orange"):
        path = self._rbcSnapshot()
        self._rbcLog(f"{text}. Screenshot saved to {path}" if path else text, color, screen=True)

    # A whole challenge

    def _rbcOptions(self):
        settings = self.setdat
        color = settings.get("rbc_hive_color", "white")
        color = color if color in rules.DEFAULT_BEES else "white"
        fields = {"red": "rose", "blue": "pine tree", "white": "pumpkin"}
        for name in fields:
            chosen = str(settings.get(f"rbc_field_{name}", "")).replace("_", " ")
            if chosen in rules.FIELD_COLORS:
                fields[name] = chosen
        return SimpleNamespace(
            color=color, fields=fields,
            target=min(rules.MAX_TARGET_ROUND, max(1, int(settings.get("rbc_target_round", 5) or 5))),
            bees=rules.parse_priority(settings.get("rbc_bee_priority"), rules.BEES, rules.DEFAULT_BEES[color]),
            upgrades=rules.parse_priority(settings.get("rbc_upgrade_priority"), rules.UPGRADES, rules.default_upgrades(color)),
            lock=bool(settings.get("rbc_lock_upgrades", True)),
            keepCogs=max(0, int(settings.get("rbc_keep_cogs", 0) or 0)),
            drive=str(settings.get("rbc_drive", "none")).lower(),
            buyDrives=bool(settings.get("rbc_buy_drives", False)),
            useDrives=str(settings.get("rbc_use_drives", "never")).lower(),
            digitalRerolls=max(0, int(settings.get("rbc_digital_rerolls", 0) or 0)),
        )

    def _playChallenge(self):
        """Play one challenge, or finish the one in progress. False when no further one should be started."""
        options = self._rbcOptions()
        panel = self.readRoundPanel()
        setupOpen = False
        if panel is None:
            self.rbcRecord = None
            if self.setdat.get("rbc_clear_mobs", False):
                self._clearChallengeMobs(options)
            setupOpen = self._openChallenge()
            if not setupOpen:
                # Not again straight away, or every loop would walk back to the same problem
                if not is_stopped():
                    self.saveTiming("robo_bear_challenge")
                return False
        if self.rbcRecord is None:
            self.rbcRecord = rules.RunRecord(started=time.time())
        record = self.rbcRecord
        if panel is not None and panel.round:
            record.rounds = max(record.rounds, panel.round - 1)

        # Every pass is one round. The spare passes are for reads and walks that failed.
        done = False
        for _ in range(options.target + 5):
            if is_stopped():
                return False
            if not setupOpen:
                status = self._playRound(record, options)
                if status == "stopped":
                    return False
                if status != "complete":
                    record.failed = status == "failed"
                    record.result = "Round failed" if record.failed else "Challenge ended"
                    if not record.failed:
                        self._rbcProblem("The round panel is gone or shows something unexpected")
                    break
                if not self._talkToRoboBear():
                    record.result = "Could not get back to Robo Bear"
                    break
            screen = self._settledWindow()
            finished = screen.round - 1 if screen is not None and screen.round else None
            if not setupOpen:
                # A misread round number can't be trusted over the count
                counted = record.rounds + 1
                record.rounds = finished if finished in (counted - 1, counted + 1) else counted
            elif finished:
                record.rounds = finished  # a challenge that was already under way
            setupOpen = False
            done = record.rounds >= options.target
            if not self._setUpRound(record, options, spend=not done):
                record.result = "The round could not be set up"
                break
            if done:
                # Only a started round has a Quit button, and the shop still takes the Cogs that are left
                record.result = f"Reached round {options.target}"
                if options.buyDrives and options.drive in rules.DRIVES:
                    self._rbcSetSpeed(record)
                    self._buyDrives(record, options)
                break
        normal = record.failed or done
        if not normal:
            record.result += ". Not starting another challenge for 4 hours"
        self._endChallenge(record, options)
        if not normal and not is_stopped():
            # Something went wrong, so don't spend another pass on it for a while
            self.saveTiming("robo_bear_challenge")
        return normal and not is_stopped()

    def _endChallenge(self, record, options):
        if is_stopped():
            return
        self._quitChallenge()
        self._rbcSetSpeed(None)
        self._closeRewards()
        self.location = "quest"  # the next task returns to the hive first
        self._rbcLog(record.summary(time.time(), options.target), "red" if record.failed else "bright green", screen=True)
        self.rbcRecord = None

    # Getting in

    def _clearChallengeMobs(self, options):
        """Kill the mobs that are out in the challenge's fields, so they don't attack during a round."""
        for field in dict.fromkeys(options.fields.values()):
            for mob in regularMobTypesInFields.get(field, []):
                if is_stopped():
                    return
                if self.hasMobRespawned(mob, field):
                    self.killMob(mob, field)
                    self.reset(convert=False)

    def _openChallenge(self):
        """Open the first quest choice, getting a Robo Pass if there is none. False when that failed."""
        for attempt in range(2):
            opened = self._talkToRoboBear()
            if opened or is_stopped():
                return opened
            if opened is None:
                return False
            if attempt == 0 and not self._getRoboPass():
                break
        if not is_stopped():
            self._rbcLog("No Robo Pass left", "orange")
        return False

    def _talkToRoboBear(self):
        """True once the challenge window is open, False without a Robo Pass, None when it didn't work."""
        try:
            return self._visitRoboBear()
        finally:
            # Items and Yes boxes are left alone while this is set
            self.talkingToQuestGiver = False

    def _visitRoboBear(self):
        if not self.goToQuestGiver("robo bear", "Robo Bear Challenge"):
            return None
        deadline = time.time() + 40
        noPassReads = 0
        while time.time() < deadline:
            if self.checkPauseAndWait():
                return None
            if self.readChallengeWindow() is not None:
                self._rbcAtRoboBear = True
                return True
            step, line = rules.dialogue_step(self._rbcMiddle())
            noPassReads = noPassReads + 1 if step == "no pass" else 0
            if step == "start" or noPassReads >= 2:
                self._rbcClick(line.x, line.y)
                if noPassReads >= 2:
                    return False
            elif step == "continue":
                self.clickdialog()
            elif step is None:
                self._rbcConfirm(START_QUESTION)  # spending a pass can ask for a Yes
            time.sleep(0.7)
        self._rbcProblem("Robo Bear's challenge window did not open")
        return None

    def _rbcConfirm(self, about):
        """Click the Yes of a box that asks about one of these words. Found by its text: Robo Bear's stand is as
        green as the button."""
        lines = self._rbcMiddle()
        text = rules.compact(" ".join(line.text for line in lines))
        if not any(word in text for word in about):
            return False
        yes = next((line for line in lines if rules.compact(line.text) == "yes"), None)
        if yes:
            self._rbcClick(yes.x, yes.y)
        return bool(yes)

    def _getRoboPass(self):
        """Take the free pass if it's ready, or buy with tickets if that's on. True if there may be a pass now."""
        if self.hasRespawned("robo_pass_dispenser", self.collectCooldowns.get("robo_pass_dispenser", 22 * 60 * 60)):
            before = self.getTiming("robo_pass_dispenser")
            self.collect("robo_pass_dispenser")
            if self.getTiming("robo_pass_dispenser") != before:
                return True
        amount = int(self.setdat.get("rbc_buy_passes", 0) or 0)
        if amount > 0 and not is_stopped() and self.hasRespawned("rbc_bought_passes", PASS_PURCHASE_INTERVAL):
            return self._buyRoboPasses(min(amount, 10)) > 0
        return False

    def _buyRoboPasses(self, amount):
        if not self.travelViaCannon("Robo Pass Dispenser"):
            return 0
        self.location = "collect"
        self.runPath("collect/buy_robo_pass")
        bought = 0
        while bought < amount and not is_stopped():
            # Never press E without the 50 ticket prompt in front of the player
            if not rules.is_paid_pass_prompt(self.getTextBesideE()):
                break
            # Saved before the first press, so a Stop or crash can't lead to buying twice in a day
            if bought == 0:
                self.saveTiming("rbc_bought_passes")
            self.keyboard.press("e")
            time.sleep(1)
            self._rbcConfirm(BUY_QUESTION)
            time.sleep(0.7)
            if rules.purchase_refused(self.readBlueText()):
                break
            bought += 1
        if bought:
            self._rbcLog(f"Asked the dispenser for {bought} Robo Pass{'es' if bought > 1 else ''} at {rules.PASS_TICKETS} "
                         "tickets each", "bright green", screen=True)
        else:
            self._rbcProblem("Could not buy a Robo Pass")
        return bought

    # Between rounds

    def _settledWindow(self, timeout=20):
        """The challenge window once two reads in a row agree, or None when it closed."""
        last = None
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.checkPauseAndWait():
                return None
            screen = self.readChallengeWindow()
            if screen is None and self.readRoundPanel() is not None:
                return None
            if screen is not None and screen.state != "unknown" and last is not None and screen.key() == last.key():
                return screen
            last = screen
            time.sleep(0.3)
        return None

    def _setUpRound(self, record, options, spend=True):
        """Pick the quest, bees and upgrades, then start the round. With spend off, no Cogs are used."""
        deadline = time.time() + SETUP_SECONDS
        misses, lastKey, same, closed = Counter(), None, 0, 0
        bought = picked = None  # what the last click should have done
        while time.time() < deadline:
            screen = self._settledWindow()
            if is_stopped():
                return False
            if screen is None:
                if self.readRoundPanel() is None:
                    closed += 1
                    if closed >= 3:
                        break
                    continue
                if picked:
                    record.bees.append(picked)
                return True
            key = screen.key()
            if picked and key != lastKey:
                record.bees.append(picked)
            if bought:
                if screen.cogs is not None and record.cogs is not None and screen.cogs < record.cogs:
                    record.upgrades.append(bought)
                    record.locked.discard(bought)
                else:
                    misses[bought] += 1
            bought = picked = None
            same = same + 1 if key == lastKey else 0
            if same >= 5:
                break
            lastKey = key
            if screen.cogs is not None:
                record.cogs = screen.cogs

            if screen.state == "quests":
                action, index = rules.choose_quest(screen.quests, options.color, screen.rerolls_left)
                self._rbcClick(*(rules.REROLL_BUTTON if action == "reroll" else rules.QUEST_CARD_CENTERS[index]))
            elif screen.state == "bees":
                if spend and self._wantsDigitalReroll(screen, record, options):
                    record.bee_rerolls += 1
                    self._rbcClick(*rules.REROLL_BUTTON)
                else:
                    picked, x, y = rules.choose_bee(screen.bees, options.bees)
                    self._rbcClick(x, y)
            else:
                action = upgrade = None
                if spend and screen.cogs is not None:
                    action, upgrade = rules.choose_upgrade(screen.upgrades, options.upgrades, screen.cogs, options.keepCogs,
                                                           [name for name in misses if misses[name] > 1],
                                                           record.locked, options.lock)
                if action == "buy":
                    bought = upgrade.name
                    self._rbcClick(upgrade.x, upgrade.y + rules.UPGRADE_BODY_DY)
                elif action == "lock":
                    record.locked.add(upgrade.name)
                    self._rbcClick(rules.UPGRADE_LOCK_X, upgrade.y + rules.UPGRADE_LOCK_DY)
                else:
                    self._rbcClick(*rules.START_BUTTON)
            time.sleep(0.8)
        self._rbcProblem("The challenge window shows something unexpected or is not responding", "red")
        return False

    def _wantsDigitalReroll(self, screen, record, options):
        return (options.useDrives == "with digital bee" and "digital" not in record.bees
                and all(bee[0] != "digital" for bee in screen.bees) and record.bee_rerolls < options.digitalRerolls
                and None not in (screen.cogs, screen.reroll_cost) and screen.reroll_cost <= screen.cogs - options.keepCogs)

    # During a round

    def _panelStatus(self):
        """The round panel, read a few times before it counts as gone."""
        for _ in range(4):
            panel = self.readRoundPanel()
            if panel is not None or self.checkPauseAndWait():
                return panel
            time.sleep(1.5)
        return None

    def _playRound(self, record, options):
        """Work on the round's quest: "complete", "failed", "ended" or "stopped"."""
        deadline = time.time() + rules.ROUND_SECONDS + 15
        blank = 0
        self._rbcSetSpeed(record)
        drivesUsed = record.drives_used
        self._useDrive(record, options)
        if record.drives_used != drivesUsed:
            self._rbcAtRoboBear = False  # a drive may move the player
        while True:
            panel = self._panelStatus()
            if is_stopped():
                return "stopped"
            if panel is None:
                return "ended"
            if panel.cogs is not None:
                record.cogs = panel.cogs
            if panel.status in ("complete", "failed"):
                return panel.status
            if panel.status == "rewards":
                return "ended"
            if time.time() > deadline:
                # A failed round ends the challenge and takes the panel with it, so this one was finished
                return "complete"
            if panel.seconds == 0 or panel.blank:
                blank += 1
                if blank >= 4:
                    return "complete"
                time.sleep(2)
                continue
            blank = 0
            job = rules.next_objective(panel.objectives, options.fields, options.color)
            # An unreadable quest still gets pollen from the hive's own color
            objective, field = job or (rules.Objective("other"), options.fields[options.color])
            self._sendAltsToChallengeField(field)
            settings = dict(GATHER_SETTINGS)
            route = None
            if self.setdat.get("rbc_direct_routes", False):
                settings.update({"return": "stay", "start_location": "center"})  # the walks start mid-field
                if objective.kind not in ("convert", "honey"):
                    route = self._rbcRoute(field)
            self._rbcAtRoboBear = False
            if route:
                settings["direct_route"] = route
            elif self.location != "spawn" and not self.reset(convert=objective.kind in ("convert", "honey")):
                return "stopped"
            self.gather(field, settings, stopWhen=_RoundWatch(self, options, field, deadline))

    def _rbcRoute(self, field):
        """The paths that walk to a field from here, or None to go by the hive."""
        if self._rbcAtRoboBear and self.location == "quest":
            route = ["rbc/robo bear/rose"] + ([] if field == "rose" else [f"rbc/rose/{field}"])
        else:
            route = [f"rbc/{self.location}/{field}"]
        return route if all(os.path.isfile(f"../paths/{name}.py") for name in route) else None

    def rbcGlide(self, *keys):
        """Jump and open the glider while holding these movement keys."""
        try:
            for key in keys:
                self.keyboard.keyDown(key)
            time.sleep(0.05)
            self.keyboard.slowPress("space")
            time.sleep(0.3)
            self.keyboard.slowPress("space")
            time.sleep(0.8)
        finally:
            for key in keys:
                self.keyboard.keyUp(key)

    def _sendAltsToChallengeField(self, field):
        if not self.setdat.get("rbc_sync_alts", False) or field == self._rbcAltField or not enabled_alt_webhooks(self.setdat):
            return
        self._rbcAltField = field
        # Moving alts waits for their restart, which would cost round time here
        threading.Thread(target=self.tadAltSync.sync_to_boost, args=(field,), kwargs={"extend_with_glitter": False},
                         daemon=True).start()

    # Drives

    def _useDrive(self, record, options):
        if options.drive not in rules.DRIVES:
            return
        lastRound = options.useDrives == "last round" and record.rounds + 1 >= options.target
        if not lastRound and not (options.useDrives == "with digital bee" and "digital" in record.bees):
            return
        if self.useItemInInventory(f"{options.drive} drive"):
            record.drives_used += 1

    def _buyDrives(self, record, options):
        """Spend the Cogs that are left on drives. Starts in front of Robo Bear, whose shop is up the ladder."""
        panel = self._panelStatus()
        cogs = panel.cogs if panel else None
        if not cogs or cogs < rules.DRIVE_COST:
            return
        self.runPath("quests/robo bear shop")
        if not self.isBesideE(["shop"]):
            self._rbcProblem("Could not reach Robo Bear's shop")
            return
        self.keyboard.press("e")
        time.sleep(1.5)
        while cogs >= rules.DRIVE_COST:
            if self.checkPauseAndWait():
                return
            lines = self._rbcMiddle()
            text = rules.compact(" ".join(line.text for line in lines))
            # With two buttons there's no telling which item each one buys, and a Robux box has a Buy button too
            buttons = [line for line in lines if rules.compact(line.text) in SHOP_BUTTONS]
            if len(buttons) != 1 or f"{options.drive}drive" not in text or "cog" not in text or "robux" in text:
                self._rbcProblem(f"Not buying: the shop screen isn't a clear {options.drive.title()} Drive offer")
                break
            self._rbcClick(buttons[0].x, buttons[0].y)
            time.sleep(1.5)
            panel = self.readRoundPanel()
            now = panel.cogs if panel else None
            if now is None or now > cogs - rules.DRIVE_COST:
                self._rbcProblem("Could not confirm the drive was bought, so not buying more")
                break
            cogs = now
            record.drives_bought += 1
        self.keyboard.press("e")
        time.sleep(0.5)

    # Ending

    def _quitChallenge(self):
        """Quit a challenge that is still running, which pays out its rewards."""
        for _ in range(3):
            panel = self.readRoundPanel()
            if panel is None or panel.quit is None or is_stopped():
                return
            self._rbcClick(panel.quit.x, panel.quit.y, panel.origin)
            time.sleep(1)
            if not self._rbcConfirm(QUIT_QUESTION):
                self.clickYes(detect=True)  # only ever right after pressing Quit
            time.sleep(2)
        if self.readRoundPanel() is not None and not is_stopped():
            self._rbcProblem("Could not quit the challenge", "red")

    def _closeRewards(self):
        """Take the rewards and keep the current Cog Amulet."""
        clear = 0
        for _ in range(12):
            if self.checkPauseAndWait() or clear >= 3:
                return
            keepOld = self.keepOldCheck()
            if keepOld:
                self._rbcLog("Keeping the old Cog Amulet", screen=True)
                mouse.moveTo(*keepOld)
                time.sleep(0.2)
                mouse.click()
                clear = 0
            else:
                lines = self._rbcMiddle()
                button = rules.find_line(lines, "claim") or rules.find_line(lines, "collectreward")
                clear = 0 if button else clear + 1
                if button:
                    self._rbcClick(button.x, button.y)
            time.sleep(1)


class _RoundWatch:
    """Ends a gather when its round is over or the next objective needs another field."""

    endMessage = ("Robo Bear Challenge", "This field is done.")

    def __init__(self, macro, options, field, deadline):
        self.macro, self.options, self.field, self.deadline = macro, options, field, deadline
        self.nextRead = self.missing = self.blank = 0

    def __call__(self):
        now = time.time()
        if now > self.deadline:
            return True
        if now < self.nextRead:
            return False
        self.nextRead = now + PANEL_CHECK_SECONDS
        panel = self.macro.readRoundPanel()
        if panel is None:
            # Another window can cover the panel for a moment
            self.missing += 1
            return self.missing >= 4
        self.missing = 0
        self.blank = self.blank + 1 if panel.blank else 0
        if self.blank >= 3 or panel.status in ("complete", "failed", "rewards") or panel.seconds == 0:
            return True
        job = rules.next_objective(panel.objectives, self.options.fields, self.options.color)
        return job is not None and job[1] != self.field
