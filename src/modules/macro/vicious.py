from datetime import datetime, timedelta
from difflib import SequenceMatcher
import json
import os
import time as raw_time
import modules.controls.mouse as mouse
from modules.controls.sleep import check_run_state, is_paused, is_stopped, pause_aware_time as time, sleep, wait_while_paused
from modules.logging.log import finishMessages
from modules.macro.game_data import MAIN_GAME_PLACE_ID
from modules.macro.rejoin import backOnline, waitOutOffline
from modules.macro.vicious_sense import SenseFight
from modules.server_list import HopHistory, ServerList, ServerListError

SERVER_HOP_STAY_SECONDS = 15  # time to look around before the next hop when not waiting for night
SERVER_HOP_MAX_FAILURES = 5


class ViciousMixin:
    def recordVicStat(self, name, amount=1):
        if self.setdat.get("macro_mode") == "vic":
            self.hourlyReport.addHourlyStat("vic_" + name, amount)

    def viciousWalk(self, keys, tiles):
        try:
            for key in keys:
                self.keyboard.keyDown(key, False)
            self.keyboard.tileWait(tiles)
        finally:
            for key in keys:
                self.keyboard.keyUp(key, False)


    def viciousKillPattern(self):
        """Fight for 12 cycles (~40s) in self.viciousField.

        Dying means the bee is still alive, so after returning to the same
        field a fresh 12 cycles start. A full window without a death or a
        defeat means the bee is gone, as before.
        """
        while True:
            died = False
            for _ in range(12):
                for key in "wasd":
                    if self.checkPauseAndWait():
                        return False
                    self.viciousWalk(key, 4)
                    sleep(0.8)
                    # Same blue-text "died" check as the other fights; chat is
                    # never read for deaths, so old "You died" lines can't retrigger.
                    if self.blueTextImageSearch("died", screen=self.blueTextScreen()):
                        died = True
                        self.recordVicStat("deaths")
                        break
                if died:
                    break
                if self.checkIfViciousDied():
                    self.viciousRecordDefeat()
                    return True
            if not died:
                return False
            # A kill announced right before the death still counts.
            if self.checkIfViciousDied():
                self.viciousRecordDefeat()
                return True
            if not self.viciousReturnToField():
                return False


    def viciousFight(self):
        """The fight in self.viciousField: target sense when it is turned on, else the fixed pattern."""
        self.viciousFighting = True
        try:
            return self.viciousSenseFight() if self.setdat.get("mob_target_sense") else self.viciousKillPattern()
        finally:
            self.viciousFighting = False


    def viciousRecordDefeat(self):
        self.hourlyReport.addHourlyStat("vicious_bees", 1)
        self.recordVicStat("defeats")
        self.recordVicStat("stingers", getattr(self, "_viciousRewardAmount", 0))


    def viciousSenseFight(self):
        """Fight in self.viciousField with target sense. Like viciousKillPattern: a death means the
        bee is still alive, so after returning to the field a fresh fight starts. Ending without a
        death or a defeat means the bee is gone."""
        lastDeathCheck = lastDefeatCheck = time.time()

        def check():
            nonlocal lastDeathCheck, lastDefeatCheck
            now = time.time()
            if now - lastDeathCheck >= 1:
                lastDeathCheck = now
                if self.blueTextImageSearch("died", screen=self.blueTextScreen()):
                    return "died"
            if now - lastDefeatCheck >= 5:
                lastDefeatCheck = now
                self.keyboard.releaseMovement()
                if self.checkIfViciousDied():
                    return "defeated"
            return None

        try:
            while True:
                outcome = SenseFight(self, self.viciousField, check).run()
                if outcome == "defeated":
                    self.viciousRecordDefeat()
                    return True
                if outcome != "died":
                    return False
                self.recordVicStat("deaths")
                # A kill announced right before the death still counts.
                if self.checkIfViciousDied():
                    self.viciousRecordDefeat()
                    return True
                if not self.viciousReturnToField():
                    return False
        finally:
            self.viciousResetCamera()


    #from the hive: walk to the ramp, or take the cannon without hopping servers if it fails
    def viciousTravel(self, field):
        if self.walksToField(field):
            self.walkToRamp()
            return not is_stopped()
        return self.cannon(allowHiveResync=False, allowRejoin=False)

    def viciousResetCamera(self):
        """Restore the pitch expected by hive reset and normal travel."""
        for _ in range(10):
            self.keyboard.press("pageup")
        for _ in range(4):
            self.keyboard.press("pagedown")


    def viciousReturnToField(self):
        """After dying mid fight, walk back to the same field on this server."""
        field = self.viciousField
        self.keyboard.releaseMovement()
        self.logger.webhook("Vic Hop", f"Died fighting the Vicious Bee in {field.title()}, returning to the same field", "red", "screen", ping_category="ping_character_deaths")
        if self.checkPauseAndWait():
            return False
        self.set_task_status("stinger_hunt", activity=field.title())
        # cannon(allowRejoin=False): a failed cannon must not hop to another server.
        self.viciousResetCamera()
        if not (self.reset(convert=False) and self.viciousTravel(field)):
            self.logger.webhook("Vic Hop", f"Could not return to {field.title()} after dying, ending the hunt", "orange", "screen", ping_category="ping_vicious_bee")
            return False
        if not self.goToField(field, "north"):
            return False
        self.recordVicStat("returns")
        self.logger.webhook("Vic Hop", f"Back in {field.title()}, fighting the Vicious Bee again", "yellow", "screen", ping_category="ping_vicious_bee")
        return True


    def detectViciousAnnouncement(self, text, now):
        """Remember a live attack notification, never old chat history."""
        import re
        # The popup can wrap between any two words and the lines are joined with no space. The Windows reader
        # also often takes the final "!" for a letter, so nothing is required after "field". Numbers floating in
        # the field can land between the lines. Player names have up to 20 letters, so a longer gap or the start of
        # another message means the popup's field was misread, and the field further on belongs to that message.
        # Only whole phrases count as another message, because a player can be called WindyBee123.
        match = re.search(r"vicious\s*bee\s*is\s*attacking\s*((?:(?!vicious\s*bee\s*(?:is\s*attacking|has\s*been|defeated)|found\s*windy\s*bee|sprout\s*(?:has\s*)?appeared|planted\s*an?\s*\w+\s*sprout)[^:]){1,30}?)[\s\d]*in[\s\d]*the[\s\d]*(pepper|mountain[\s\d]*top|spider|cactus|rose|clover)[\s\d]*(?:field|patch)", text.lower())
        calls = re.findall(r"vicious[\s\d]*bee[\s\d]*(is[\s\d]*attacking|has[\s\d]*been[\s\d]*defeated)", text.lower())
        defeats = sum(call.endswith("defeated") for call in calls)
        # Only a defeat that was not there last time ends a fight: the popup reads above the corner messages,
        # so a new attack can sit above the defeat of the bee before it.
        defeated = defeats > getattr(self, "_viciousDefeatsShown", 0) and calls[-1].endswith("defeated")
        self._viciousDefeatsShown = defeats
        if defeated:
            self._viciousAttackTarget = None
        if match is None:
            self._viciousLastAttack = None
            return
        player = re.sub(r"[\s\d]+", "", match.group(1))
        field = "mountain top" if match.group(2).startswith("mountain") else match.group(2)
        # The popup and the corner message are the same attack, but the reader can spell the player slightly differently in each.
        last = getattr(self, "_viciousLastAttack", None)
        if last is None or last[1] != field or (last[0] != player and SequenceMatcher(None, last[0], player).ratio() < 0.75):
            if not defeated and (self.viciousSearchesAllFields() or field in self.vicFields or (field == "clover" and self.vicFields)):
                self._viciousAttackTarget = (field, now)
        self._viciousLastAttack = (player, field)

    def viciousFightAnnouncedField(self):
        target = getattr(self, "_viciousAttackTarget", None)
        self._viciousAttackTarget = None
        if target is None or time.time() - target[1] > 180:
            return None
        field = target[0]
        if not self.viciousSearchesAllFields() and field not in self.vicFields and not (field == "clover" and self.vicFields):
            return None
        if self.checkPauseAndWait():
            return False
        if time.time() - target[1] > 180:
            return None
        self.recordVicStat("sightings")
        self.viciousField = field
        if self.linkHandOff("vicious", field):
            return True
        self.set_task_status("stinger_hunt", activity=field.title())
        self.logger.webhook("Vicious Bee", f"Attack announced in {field.title()}, travelling to fight", "yellow", "screen", ping_category="ping_vicious_bee")
        result = self.viciousTravelAndFight(field)
        if result is None:
            return False
        self.viciousNoteFight(result)
        return result

    def viciousTravelAndFight(self, field):
        """From anywhere in the server, travel to the field and fight the bee there. None if the field wasn't reached."""
        self.viciousActivateChat()
        self._viciousAnnouncementBaseline = self._viciousAnnouncementCounts()
        self.ensure_shift_lock_off(reason="Travel to announced Vicious Bee")
        self.viciousResetCamera()
        if not self.reset(convert=False) or not self.viciousTravel(field):
            return None
        if not self.goToField(field, "north"):
            return None
        result = self.viciousFight()
        # the caller decides whether a loss holds the next hop: a linked fight doesn't
        self.viciousReportFight("Vicious Bee", result, note=False)
        return result

    def viciousReportFight(self, title, result, note=True):
        self.logger.webhook(title, "Vicious Bee defeated" if result else "Vicious Bee hunt ended without a confirmed defeat", "light green" if result else "orange", "screen", ping_category="ping_vicious_bee")
        if note:
            self.viciousNoteFight(result)

    def viciousApproach(self, approach):
        self.viciousActivateChat()
        self._viciousAnnouncementBaseline = self._viciousAnnouncementCounts()
        result = self.runPath(approach)
        self.viciousReportFight("Vic Hop", result)
        return result

    def viciousNoteFight(self, result):
        """A fight that ends without a defeat holds the next Vic Hop for the back-off."""
        if not result and self.setdat.get("macro_mode") == "vic":
            self.vicBackoffUntil = time.time() + max(0, int(self.setdat.get("vic_hop_loss_backoff_secs", 60) or 0))

    def viciousServerTimeUp(self):
        """True once a Vic Hop server has had its minutes. Checked between fields, never during a fight."""
        minutes = float(self.setdat.get("vic_hop_minutes_per_server", 10) or 0)
        return self.setdat.get("macro_mode") == "vic" and minutes > 0 and time.time() - self.vicServerStart >= minutes * 60

    def viciousBudgetWait(self):
        """Vic Hop Mode: hold the next hop through the back-off after a lost fight, and once the night's hop budget is spent.
        A night runs from noon to noon. Returns False if the macro was stopped meanwhile."""
        if self.setdat.get("macro_mode") != "vic":
            return True
        def waitUntil(until):
            while time.time() < until:
                # sleep() returns early on stop without telling the caller, so check is_stopped() to end the wait.
                if self.checkPauseAndWait() or is_stopped() or self.linkJobWaiting():
                    return False
                sleep(min(5, until - time.time()))
            return True
        if self.vicBackoffUntil > time.time():
            self.logger.webhook("Vic Hop", f"Lost the fight, waiting {int(self.vicBackoffUntil - time.time())}s before the next hop", "orange", "screen")
            if not waitUntil(self.vicBackoffUntil):
                return False
        def nightKey():
            return (datetime.now() - timedelta(hours=12)).strftime("%Y-%m-%d")
        if self.vicHops[0] != nightKey():
            self.vicHops = (nightKey(), 0)
        limit = int(self.setdat.get("vic_hop_per_night", 0) or 0)
        if limit and self.vicHops[1] >= limit:
            now = datetime.now()
            noon = now.replace(hour=12, minute=0, second=0, microsecond=0)
            if noon <= now:
                noon += timedelta(days=1)
            self.logger.webhook("Vic Hop", f"Used all {limit} night servers for tonight, waiting until noon", "orange", "screen")
            if not waitUntil(time.time() + (noon - now).total_seconds()):
                return False
            self.vicHops = (nightKey(), 0)
        return True

    def viciousSearchRoute(self):
        # Camera sensitivity and key-delay defaults for the Vicious route.
        self.setdat.setdefault("vicious_camera_sensitivity", 1)
        self.setdat.setdefault("vicious_key_delay_ms", 20)
        def search(field, approach):
            result = self.viciousFightAnnouncedField()
            if result is not None:
                return result
            if self.viciousServerTimeUp():
                self.logger.webhook("Vic Hop", f"{self.setdat.get('vic_hop_minutes_per_server', 10)} minutes in this server, moving on", "dark brown", "screen")
                return False
            if self.linkJobWaiting():
                return False  # leave this server for the handed-off one
            self.set_task_status("stinger_hunt", activity=field)
            self.viciousField = field.replace(" back", "").lower()
            if not self.viciousSearchesAllFields() and self.viciousField not in self.vicFields:
                return None
            if not self.detectViciousBee():
                self.logger.webhook("Vic Hop", f"{field}: no Vicious Bee detected", "dark brown", "screen")
                return None
            self.recordVicStat("sightings")
            if self.linkHandOff("vicious", self.viciousField):
                return True
            self.logger.webhook("Vic Hop", f"Vicious Bee detected in {field}, approaching", "yellow", "screen", ping_category="ping_vicious_bee")
            return self.viciousApproach(approach)
        result = self.viciousFightAnnouncedField()
        if result is not None:
            return result
        self.logger.webhook("Vic Hop", "Hive ready, checking fields starting with Pepper", "dark brown", "screen")
        self.runPath("vic/travel/hive_to_pepper")
        result = search("Pepper", "vic/kill_vic/pepper")
        if result is not None:
            return result
        if not self.runPath("vic/travel/pepper_to_mountain_top"):
            return False
        result = self.viciousFightAnnouncedField()
        if result is not None:
            return result
        # Detect before rotating toward the next field.
        enabled = self.viciousSearchesAllFields() or "mountain top" in self.vicFields
        found = enabled and self.detectViciousBee()
        self.keyboard.press(".")
        sleep(0.05)
        if found:
            self.recordVicStat("sightings")
            self.viciousField = "mountain top"
            if self.linkHandOff("vicious", self.viciousField):
                return True
            self.logger.webhook("Vic Hop", "Vicious Bee detected in Mountain Top, approaching", "yellow", "screen", ping_category="ping_vicious_bee")
            return self.viciousApproach("vic/kill_vic/mountain top")
        self.logger.webhook("Vic Hop", "Mountain Top: no Vicious Bee detected", "dark brown", "screen")
        self.runPath("vic/travel/mountain_top_to_edge")
        self.runPath("vic/travel/edge_to_spider")
        result = search("Spider", "vic/kill_vic/spider")
        if result is not None:
            return result
        self.runPath("vic/travel/spider_to_cactus")
        for key, count in (("pagedown", 10), ("pageup", 2)):
            for _ in range(count):
                self.keyboard.press(key)
                sleep((10 + self.setdat["vicious_key_delay_ms"]) / 1000)
        result = search("Cactus", "vic/kill_vic/cactus")
        if result is not None:
            return result
        for _ in range(5):
            self.keyboard.press("pagedown", (10 + self.setdat["vicious_key_delay_ms"]) / 1000)
            sleep((10 + self.setdat["vicious_key_delay_ms"]) / 1000)
        result = search("Cactus back", "vic/kill_vic/cactus")
        if result is not None:
            return result
        self.runPath("vic/travel/cactus_to_rose")
        result = search("Rose", "vic/kill_vic/rose")
        if result is None:
            self.disableShiftLock()
            self.logger.webhook("Vic Hop", "Finished checking fields, no Vicious Bee found", "dark brown", "screen")
        return result or False


    def viciousJump(self):
        try:
            self.keyboard.keyDown("space", False)
            sleep(0.05)
        finally:
            self.keyboard.keyUp("space", False)


    def viciousActivateGlider(self):
        self.viciousJump()
        sleep(0.3)
        self.viciousJump()


    def viciousRotateCamera(self, direction, amount, sensitivity):
        """Rotate the mouse camera using the actual in-game sensitivity."""
        import math
        if sensitivity <= 0:
            raise ValueError("Camera sensitivity must be positive")
        delta = math.floor(amount / sensitivity + 0.5)
        dx, dy = {"down": (0, -delta), "left": (-delta, 0)}[direction]
        win = self.robloxWindow
        # Retry after a pause rather than holding the right button until resume.
        while not wait_while_paused():
            mouse.moveTo(win.mx + win.mw / 2, win.my + win.mh / 2)
            if not mouse.virtual_display.input_allowed("pointer"):
                if is_paused():
                    continue
                return
            mouse.pynputMouse.press(mouse.Button.right)
            try:
                # Not pause-aware: a pause or Stop must not find the right button still held.
                raw_time.sleep(0.1)
                if not mouse.virtual_display.active() and any(check_run_state()):
                    continue
                turned = mouse.rightDragBy(dx, dy)
                raw_time.sleep(0.1)
            finally:
                mouse.pynputMouse.release(mouse.Button.right)
            if turned is not False or not is_paused():
                return


    def viciousRecoverCannon(self, frame=None):
        """Check the reference Fire prompt before recovering through the hive."""
        from modules.screen.ocr import ocrRead
        from modules.screen.screenshot import mssScreenshot
        if frame is None:
            win = self.robloxWindow
            frame = mssScreenshot(win.mx, win.my, win.mw, win.mh)
        if any("Fire" in item[1][0] for item in ocrRead(frame)):
            return True
        self.disableShiftLock()
        self.viciousResetCamera()
        if not self.reset(convert=False):
            return False
        for _ in range(6):
            self.keyboard.press("o")
            sleep((10 + self.setdat.get("vicious_key_delay_ms", 20)) / 1000)
        if not self.viciousHiveToCannon():
            return False
        self.enableShiftLock()
        for _ in range(2):
            self.keyboard.press(",")
            sleep((10 + self.setdat.get("vicious_key_delay_ms", 20)) / 1000)
        return True


    def viciousBitmapPosition(self, name, region, tolerance):
        import cv2
        from modules.macro.events import vicious_bitmap_position
        from modules.screen.screenshot import mssScreenshotNP
        frame = mssScreenshotNP(*region)[:, :, :3]
        frame = cv2.resize(frame, (region[2], region[3]), interpolation=cv2.INTER_AREA)
        return vicious_bitmap_position(frame, name, tolerance)


    def viciousActivateChat(self):
        win = self.robloxWindow
        point = self.viciousBitmapPosition("chatclosed", (win.mx, win.my, 200, 100), 25)
        if point is not None:
            self._viciousOpenedChat = (win.mx + point[0], win.my + point[1])
            mouse.moveTo(*self._viciousOpenedChat)
            sleep(0.05)
            try:
                mouse.mouseDown()
                sleep(0.06)
            finally:
                mouse.mouseUp()
            sleep(0.2)
        mouse.moveTo(win.mx + 350, win.my + 100)
        if point is not None:
            sleep(0.1)
            mouse.click()
        width, height = self.robloxWindow.mw, self.robloxWindow.mh
        for x, y in ((1465, 162), (1467, 165)):
            mouse.moveTo(win.mx + int(x * width / 1920 + 0.5), win.my + int(y * height / 1080 + 0.5))
            sleep(0.05)


    def viciousHiveToRamp(self):
        self.viciousWalk("w", 5)
        self.viciousWalk("d", 9.2 * self.setdat["hive_number"] - 4)


    def viciousHiveToCannon(self):
        try:
            attempts = max(1, int(self.setdat.get("max_cannon_attempts", 3)))
        except (TypeError, ValueError):
            attempts = 3
        for attempt in range(attempts):
            if self.checkPauseAndWait():
                return False
            self.viciousHiveToRamp()
            self.viciousJump()
            self.viciousWalk("d", 3)
            self.viciousWalk("wd", 1.7)
            win = self.robloxWindow
            region = (win.mx + win.mw // 2 - 200, win.my, 400, 125)
            for _ in range(10):
                self.viciousWalk("d", 1.5)
                if self.viciousBitmapPosition("redcannon", region, 2) is None:
                    continue
                for _ in range(9):
                    sleep(0.5)
                    if self.viciousBitmapPosition("redcannon", region, 2) is not None:
                        sleep(1)
                        return True
                    self.viciousWalk("a", 1.5)
            if attempt + 1 < attempts:
                self.viciousResetCamera()
                if not self.reset(convert=False):
                    return False
        return False


    def _viciousAnnouncementCounts(self, frame=None, includePopup=False):
        """Count system announcements so old chat cannot confirm a new fight. includePopup also counts the attack popup."""
        import cv2
        import re
        from PIL import Image
        from modules.screen.ocr import ocrRead
        from modules.screen.screenshot import mssScreenshotNP
        if frame is None:
            win = self.robloxWindow
            half_w = win.mw // 2
            # The popup sits at the right edge, between 48% and 67% of the window height.
            readH = win.mh * 7 // 10 if includePopup else win.mh // 2
            region = mssScreenshotNP(win.mx + half_w, win.my, win.mw - half_w, readH)
            # Resizing just this region preserves the full-frame grid only at integral scale.
            size = (readH, win.mw - half_w)
            if region.shape[:2] in (size, (2 * size[0], 2 * size[1])):
                region = cv2.resize(region, size[::-1], interpolation=cv2.INTER_AREA)[:, :, :3]
            else:
                frame = mssScreenshotNP(win.mx, win.my, win.mw, win.mh)
                frame = cv2.resize(frame, (win.mw, win.mh), interpolation=cv2.INTER_AREA)
        if frame is not None:
            height, width = frame.shape[:2]
            region = frame[:height * 7 // 10 if includePopup else height // 2, width // 2:, :3]

        def readLines(area):
            readable = cv2.resize(area, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            image = Image.fromarray(cv2.cvtColor(readable, cv2.COLOR_BGR2RGB))
            # An empty read comes back as a placeholder row with no box, so skip rows without text.
            return sorted((item for item in ocrRead(image) if item[1][0]), key=lambda item: (min(point[1] for point in item[0]), min(point[0] for point in item[0])))

        counts = {"vicsummon": 0, "vicdead": 0}
        defeat_lines = reward_lines = 0
        reward_amount = 0
        kill_ys = []
        rewards = []
        field = getattr(self, "viciousField", None)

        def isNextLine(box, other):
            """Whether other is directly below box, so a timer or chat line nearby isn't taken for the rest of a wrapped line."""
            (left, right), (top, bottom) = [(min(values), max(values)) for values in zip(*box)]
            (otherLeft, otherRight), (otherTop, _) = [(min(values), max(values)) for values in zip(*other)]
            return (top + bottom) / 2 < otherTop <= 2 * bottom - top and otherLeft < right and left < otherRight

        def isAttack(items, index):
            text = " ".join(items[index][1][0].lower().split())
            # The attack popup wraps onto a second line holding the player and field, and a long name pushes the field onto a third.
            box = items[index][0]
            for _ in range(2):
                if "vicious bee is attacking" not in text or re.search(r"in\s*the\b.*(?:field|patch)", text):
                    break
                nextLine = next((other for other in items[index + 1:] if isNextLine(box, other[0])), None)
                if nextLine is None:
                    break
                box = nextLine[0]
                text += " " + " ".join(nextLine[1][0].lower().split())
            # Warning icons can OCR as L, TA, or other short prefixes, after the "[" that now opens system chat lines.
            # Colons identify player chat rather than a system announcement.
            if not re.match(r"^(?!.*:).{0,5}(?:gifted\s+)?vicious bee is attacking", text):
                return False
            return field is None or bool(re.search(r"in\s*the\s*" + r"\s*".join(map(re.escape, field.split())), text))

        if includePopup:
            # Read on its own: Apple Vision often skips the popup's small text in a larger busy area.
            readTop = win.mh if frame is None else height
            popup = readLines(region[readTop * 45 // 100:, region.shape[1] // 2:])
            counts["vicsummon"] += sum(isAttack(popup, index) for index in range(len(popup)))
            region = region[:readTop // 2]
        items = readLines(region)
        for index, item in enumerate(items):
            text = " ".join(item[1][0].lower().split())
            counts["vicsummon"] += isAttack(items, index)
            if re.match(r"^(?!.*:).{0,5}(?:gifted\s+)?vicious bee (?:has been )?defeated\b", text):
                defeat_lines += 1
                kill_ys.append(min(point[1] for point in item[0]))
            if re.match(r"^\W*\+\s*\d+\s+stingers?\s*\(from vicious bee\b", text):
                reward_lines += 1
                amount = int(re.search(r"\+\s*(\d+)", text).group(1))
                y = min(point[1] for point in item[0])
                kill_ys.append(y)
                rewards.append((y, amount))
                reward_amount += amount
        counts["vicdead"] = max(defeat_lines, reward_lines)
        counts["stingers"] = reward_amount
        counts["bottom"] = max(kill_ys, default=-1)
        counts["rewards"] = rewards
        return counts

    def viciousNotification(self, name, frame=None):
        counts = self._viciousAnnouncementCounts(frame, includePopup=name == "vicsummon")
        count = counts[name]
        if name == "vicsummon":
            # The model has already found a bee; accept this field's attack
            # even if it started before the approach snapshot.
            return count > 0
        baseline = getattr(self, "_viciousAnnouncementBaseline", {})
        # Old chat lines only move upward. Half a line allows for OCR jitter.
        floor = baseline.get("bottom", -1) + 12
        fresh_rewards = [amount for y, amount in counts["rewards"] if y > floor]
        self._viciousRewardAmount = sum(fresh_rewards) if fresh_rewards else max(0, counts["stingers"] - baseline.get("stingers", 0))
        return count > baseline.get(name, 0) or counts["bottom"] > floor


    def checkIfVicSummoned(self, frame=None):
        if frame is None:
            self.viciousActivateChat()
        return self.viciousNotification("vicsummon", frame)


    def checkIfViciousDied(self, frame=None):
        if frame is None:
            self.viciousActivateChat()
        return self.viciousNotification("vicdead", frame)


    def _loadViciousModel(self):
        from modules.misc import ort_backend
        from modules.misc.modelManager import MODEL_DIR, VICIOUS_MODEL, ensure_missing_models

        if not hasattr(self, "_viciousModel"):
            result = ensure_missing_models((VICIOUS_MODEL,))
            if result["failures"]:
                raise RuntimeError(f"Could not download Vicious Bee model: {result['failures']}")
            self._viciousModel = ort_backend.read_net(os.path.join(MODEL_DIR, VICIOUS_MODEL))

    def detectViciousBee(self, frame=None):
        """Detect Vicious Bee in a BGRA frame, or capture the Roblox client."""
        import cv2
        import numpy as np
        from modules.misc import ort_backend
        from modules.screen.screenshot import mssScreenshotNP
        self._loadViciousModel()
        if frame is None:
            ort_backend.wait_turn(self._viciousModel)
            win = self.robloxWindow
            frame = mssScreenshotNP(win.mx, win.my, win.mw, win.mh)
        resized = cv2.resize(frame, (736, 736), interpolation=cv2.INTER_LINEAR)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGRA2RGB)
        tensor = np.expand_dims(np.transpose(rgb.astype(np.float16) / 255.0, (2, 0, 1)), 0)
        model = self._viciousModel
        model.setInput(tensor.astype(np.float32))
        output = np.squeeze(model.forward())
        scores = np.max(output[4:, :], axis=0)
        mask = scores > 0.4
        if not np.any(mask):
            return False
        cx, cy, width, height = output[:4, mask]
        boxes = np.stack((cx - width / 2, cy - height / 2, width, height), axis=1)
        return len(cv2.dnn.NMSBoxes(boxes.tolist(), scores[mask].tolist(), 0.4, 0.5)) > 0


    def viciousSearchesAllFields(self):
        """Vic Hop Mode and quest vic hops fight in every field; Stinger Hunt only in its chosen fields."""
        return self.setdat.get("macro_mode", "normal") == "vic" or self.questVicHopped or bool(self.linkJob)

    def viciousHop(self):
        """Run one server search; the main loop reloads settings between hops."""
        if self.checkPauseAndWait():
            return
        try:
            self._loadViciousModel()
        except Exception as exc:
            from modules.controls.sleep import InterruptRequested
            if isinstance(exc, InterruptRequested):
                raise
            self.logger.webhook("Vic Hop", f"Could not load Vicious Bee detection model: {exc}", "red", "screen")
            if self.questVicHopped:
                # A quest's hop must not stop the whole macro; leave its Vicious rows alone for a while.
                # The flag stays set so the main loop rejoins the home server, as an earlier hop may have left us in a public one.
                for objective in self.pendingQuestObjectives("vicious"):
                    self.questItemShort[objective["id"]] = time.time()
            elif self.run is not None:
                finishMessages()
                self.run.value = 0
            return
        self._viciousAttackTarget = None
        self._viciousOpenedChat = None
        self._viciousLastAttack = None
        if not self.viciousBudgetWait():
            return
        if not self.rejoin(rejoinMsg="Vic Hop", usePrivateServer=False, nightOnly=True):
            return
        #only night servers count toward the budget; daytime ones are left straight away
        self.vicHops = (self.vicHops[0], self.vicHops[1] + 1)
        self.vicServerStart = time.time()
        if self.checkPauseAndWait():
            return
        stats = self.hourlyReport.hourlyReportStats
        if not stats["start_time"]:
            self.hourlyReport.setSessionStats(stats["start_honey"], time.time())
        if not stats["start_honey"]:
            honey = self.getHoney()
            if honey > 0:
                self.hourlyReport.setSessionStats(honey, stats["start_time"])
        try:
            self.viciousSearchRoute()
        finally:
            self._viciousAttackTarget = None
            point = self._viciousOpenedChat
            self._viciousOpenedChat = None
            if not is_stopped():
                if point is not None:
                    mouse.moveTo(*point)
                    mouse.click()
                self.ensure_shift_lock_off(reason="Vic Hop cleanup")


    def nightHop(self):
        """Join one public server; stop the macro there if it is night."""
        if os.environ.get("FUZZY_SERVER_HOP"):
            return self.serverHop(json.loads(os.environ["FUZZY_SERVER_HOP"]))
        if self.checkPauseAndWait():
            return
        if self.rejoin(rejoinMsg="Night Hop", usePrivateServer=False, nightOnly=True, claimHive=False):
            self.logger.webhook("Night Hop", "Found a night server", "bright green", "screen", ping_category="ping_night")
            # Stopping ends this process, so give the queued message time to send first.
            finishMessages()
            if self.run is not None:
                self.run.value = 0

    def serverHop(self, options):
        """Tools tab Server Hop: join one emptiest or fullest public server per call, up to the hop limit."""
        if self.checkPauseAndWait():
            return
        if not hasattr(self, "_serverHopList"):
            self._serverHopList = ServerList(MAIN_GAME_PLACE_ID)
            self._serverHopFailures = 0
        history = HopHistory()
        # saved, so a restart after a disconnect keeps counting against the same limit
        hops = history.hops(options["run"])
        limit, stopAtNight = options["limit"], options["stopAtNight"]

        def finish(message, color="orange", ping=None):
            history.setProgress(options["run"], hops, message, done=True)
            self.logger.webhook("Server Hop", message, color, "screen", ping_category=ping)
            # Stopping ends this process, so give the queued message time to send first.
            finishMessages()
            if self.run is not None:
                self.run.value = 0

        def failed(reason, wait):
            self._serverHopFailures += 1
            if self._serverHopFailures >= SERVER_HOP_MAX_FAILURES:
                finish(f"Gave up after {SERVER_HOP_MAX_FAILURES} failures in a row. {reason}", "red")
                return
            history.setProgress(options["run"], hops, reason)
            self.logger.webhook("Server Hop", reason, "orange")
            self._serverHopWait(wait)

        if hops >= limit:
            finish(f"Reached the limit of {limit} hops")
            return
        history.setProgress(options["run"], hops, f"Joining server {hops + 1} of {limit}")
        try:
            target = self._serverHopList.findTarget(options["order"], history.excluded())
        except ServerListError as error:
            if not waitOutOffline(self): # an outage isn't one of the failures in a row
                failed(str(error), max(error.retryAfter, 15))
            return
        backOnline(self)
        if target is None:
            finish("No other public server with room to hop to")
            return
        serverId = target["id"]
        message = f"Server Hop: {target['playing']}/{target['maxPlayers']} players"
        joined = self.rejoin(rejoinMsg=message, usePrivateServer=False, claimHive=False, nightOnly=stopAtNight, serverId=serverId)
        if is_stopped():
            return
        if not self.lastJoinLoaded:
            if self.joinWasSaving:
                # The kick was about the server before this one, so this one can be picked again.
                failed("The game was still saving on the last server, trying again", 2)
                return
            history.markFailed(serverId)
            failed("Couldn't join that server, trying another", 2)
            return
        self._serverHopFailures = 0
        hops += 1
        history.markVisited(serverId)
        if stopAtNight and joined:
            finish("Found a night server", "bright green", "ping_night")
        elif hops >= limit:
            if stopAtNight:
                finish(f"No night server in {hops} hops")
            else:
                finish("Hopped to a new server" if limit == 1 else f"Finished {hops} hops", "bright green")
        else:
            history.setProgress(options["run"], hops, f"Joined {hops} of {limit} servers")
            if not stopAtNight:
                self._serverHopWait(SERVER_HOP_STAY_SECONDS)

    def _serverHopWait(self, seconds):
        until = time.time() + seconds
        while time.time() < until:
            # sleep() returns early on stop without telling the caller, so check is_stopped() to end the wait.
            if self.checkPauseAndWait() or is_stopped():
                return
            sleep(min(1, max(0, until - time.time())))

    def stingerHunt(self, forced_convert_balloon=False):
        if not self.vicFields:
            self.night = False
            return False
        started = time.time()
        self._viciousOpenedChat = None
        self.set_task_status("stinger_hunt", activity="stinger_hunt")
        try:
            try:
                self._loadViciousModel()
            except Exception as exc:
                from modules.controls.sleep import InterruptRequested
                if isinstance(exc, InterruptRequested):
                    raise
                self.logger.webhook("Stinger Hunt", f"Could not load Vicious Bee detection model: {exc}", "orange", "screen")
                return False
            if self.location != "spawn":
                self.viciousResetCamera()
                if not self.reset(convert=False):
                    return False
            self.viciousSearchRoute()
        finally:
            self._viciousAttackTarget = None
            self.night = False
            point = self._viciousOpenedChat
            self._viciousOpenedChat = None
            self.hourlyReport.addHourlyStat("bug_run_time", time.time() - started)
            if not is_stopped():
                self.viciousResetCamera()
                if point is not None:
                    mouse.moveTo(*point)
                    mouse.click()
                # This can re-raise a pending interrupt during its pause-aware wait.
                # All state cleanup above is already complete.
                self.ensure_shift_lock_off(reason="Stinger Hunt cleanup")
        return bool(self.reset(forced_convert_balloon=forced_convert_balloon))
