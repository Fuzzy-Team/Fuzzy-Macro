import re
import sys
from difflib import SequenceMatcher
import cv2
import numpy as np
import modules.controls.mouse as mouse
import modules.controls.sleep as sleepModule
import modules.misc.settingsManager as settingsManager
from modules.controls.sleep import InterruptRequested, is_stopped, pause_aware_time as time
from modules.hive_acquisition import confirm_claim, DetectionAfterWalkError
from modules.logging import terminal
from modules.macro.game_data import hiveWallLower, hiveWallUpper, resetKernel, resetLower1, resetLower2, resetUpper1, resetUpper2
from modules.misc.imageManipulation import pillowToCv2
from modules.screen import ocr
from modules.screen.imageSearch import locateImageOnScreen
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP
from modules.screen import virtual_display
from modules.screen.virtual_display import DisplayError
from mss.exception import ScreenShotError

_PROMPT_CAPTURE_ERRORS = (cv2.error, OSError, RuntimeError, ValueError, ScreenShotError)


# How long a slow Esc menu gets to show the respawn box
RESPAWN_BOX_WAIT = 4


def formatHoney(n):
    """1234567890 -> '1.235B'"""
    for size, suffix in ((10**15, "Qa"), (10**12, "T"), (10**9, "B"), (10**6, "M"), (10**3, "K")):
        if n >= size:
            return f"{n / size:.3f}".rstrip("0").rstrip(".") + suffix
    return str(n)


def convertReport(duration, limit, startHoney=0, endHoney=0, exact=False):
    """The title and lines of the webhook after converting. limit: the convert limit in minutes when
    that ended it, or None. startHoney and endHoney are 0 when the balloon's honey is not known.
    exact: write the balloon's honey out in full instead of as 41.554B."""
    title = f"Stopped converting at the {limit} min limit" if limit is not None else "Finished converting"
    lines = []
    if startHoney and endHoney >= startHoney:
        made = endHoney - startHoney
        lines.append(f"Honey made from the balloon: {f'{made:,}' if exact else formatHoney(made)}")
        lines.append(f"Your honey went from {startHoney:,} to {endHoney:,}")
        if limit is not None:
            lines.append("The balloon isn't finished. The number on it is the honey still left in it.")
    return f"{title} (Time: {duration})", lines


def nothingToConvert(prompt):
    """Whether the hive's prompt asks for pollen, like "To Make Honey, Collect Pollen From Flowers"."""
    return "stop" not in prompt and "making" not in prompt and any(word in prompt for word in ("pollen", "flower", "field"))


def hiveRedMask(hsv):
    """Bright pure red, the claim arrows' heads. Hive faces are more orange (hue 4-7) and avatar parts are dimmer."""
    return cv2.inRange(hsv, np.array([0, 130, 200]), np.array([3, 255, 255]))


# Windows: points on the claim arrow that runs from spawn to hive 6, in window heights (x from the centre, y from the top).
# Measured at 1024x768; the same line at 1366x768.
PAD6_ARROW_POINTS = ((-0.651, 0.235), (-0.5625, 0.2734), (-0.4974, 0.3014), (-0.4063, 0.3411))


def pad6ArrowHeadHidden(bgr, windowWidth, windowHeight, bandX, bandY):
    """True when hive 6's arrowhead can't be seen but its arrow's thin red line is on three of those points
    (another player's balloon can cover one).
    The head is off the left edge at 4:3, and behind the menu icons in the top left (which keep their pixel
    size, ending about 330 across and 150 down) in short windows. At 1080 high it is below them."""
    headX, headY = windowWidth / 2 - 0.8026 * windowHeight, 0.168 * windowHeight
    if headX >= 330 or (headX >= 0 and headY >= 160):  # in view, so it is found the usual way
        return False
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    red = cv2.inRange(hsv, np.array([0, 150, 170]), np.array([9, 255, 255])) > 0
    thickness = max(3, round(0.0117 * windowHeight))  # 9 px at 768
    seen = 0
    for x, y in PAD6_ARROW_POINTS:
        column = round(windowWidth / 2 + x * windowHeight) - bandX
        row = round(y * windowHeight) - bandY
        if not (0 <= column < red.shape[1] and 2 * thickness <= row < red.shape[0] - 2 * thickness):
            continue
        onLine = red[row - thickness // 2:row + thickness // 2 + 1, column]
        above = red[row - 2 * thickness, column]
        below = red[row + 2 * thickness, column]
        seen += bool(onLine.mean() >= 0.7 and not above and not below)
    return seen >= 3


def _restore_reset_state_on_interrupt(func):
    """Restore reset state if an interrupt escapes before a normal reset return."""
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except InterruptRequested:
            self.canDetectNight = True
            self.clear_task_status()
            raise

    wrapper.__name__ = func.__name__
    wrapper.__doc__ = func.__doc__
    return wrapper


RESETS_WITHOUT_HIVE_LIMIT = 3 #resets in a row that don't end at the player's hive before the macro rejoins


class HiveMixin:
    #None on a server joined without claiming a hive, where missing it is expected
    resetsWithoutHive = 0
    conversions = 0 #finished conversions, for the "after converting" task rule
    lastResetTime = 0 #when the character last reset, which empties the backpack without making honey
    startHoneyUnchecked = False #True from reading the session's starting honey until the hive is reached

    def isBalloonEveryDue(self):
        conv_setting = str(self.setdat.get("convert_balloon", "")).lower().replace(" ", "_")
        return conv_setting == "every" and self.hasRespawned("convert_balloon", int(self.setdat.get("convert_balloon_every", 30))*60)

    def noteHiveSeen(self):
        if self.resetsWithoutHive is not None:
            self.resetsWithoutHive = 0

    def convert(self, bypass = False, forced_convert_balloon=None, honeyAtClaim=None):
        return bool(self._tryConvert(bypass, forced_convert_balloon, honeyAtClaim))

    def checkStartHoney(self):
        if self.startHoneyUnchecked:
            try:
                self.hourlyReport.checkStartHoney(self.getSettledHoney(agreedOnly=True))
                self.startHoneyUnchecked = False
            except InterruptRequested:
                raise
            except Exception:
                terminal.exception("Could not check the starting honey")

    def _tryConvert(self, bypass=False, forced_convert_balloon=None, honeyAtClaim=None):
        """Only a missing initial prompt returns None. A later failure can reset or rejoin.
        honeyAtClaim is the honey when the hive was claimed, if that just happened."""
        self.location = "spawn"
        self.checkStartHoney()
        if not bypass and not self.isBesideEImage("makehoney"):
            self.alreadyConverted = False
            return None
        if not bypass:
            self.noteHiveSeen()
        # Pressing E adds honey, so a check that failed can't be repeated after it
        self.startHoneyUnchecked = False
        # Read before pressing E: afterwards, a bag that just emptied looks the same
        alreadyEmpty = honeyAtClaim is not None and nothingToConvert(self.getTextBesideE())
        for _ in range(0 if alreadyEmpty else 3):  #must always be an odd number
            self.keyboard.press("e", 0.08)
            time.sleep(1)
            if self.isBesideE(["stop", "making"], ["make"], log=True): 
                break
        else:
            # Right after a claim the player can be just off the front of the pad, where there is no prompt and E
            # does nothing. With pollen left, honey still trickles in, so nothing below notices until the time
            # limit. Step forward until a honey prompt shows. Resetting instead would throw the pollen away.
            if bypass and not alreadyEmpty and sys.platform == "win32":
                for step in range(5):
                    prompt = self.getTextBesideE()
                    if any(word in prompt for word in ("mak", "stop", "pollen", "flower", "field")):
                        break
                    if step < 4:
                        self.walkStuds("w", 4)
                        time.sleep(0.5)

        self.set_task_status("converting", activity="converting")
        st = time.time()
        self.logger.webhook("", "Converting", "brown", "screen")
        self.alreadyConverted = True
        self.converting = True
        self.convertingBalloon = False #a night check can start this conversion inside another one
        liveGatherReport = None
        liveBalloonReport = None
        boosting = False #Auto Field Boost can take the player away from the balloon, until the hive is converting again
        try:
            # Honey only rises while converting, so the balance here is a floor for every later
            # read: a balloon start that lost digits sits below it and cannot report more than the
            # whole conversion earned.
            honeyAtConvertStart = self.getHoney()
            self.useQuestItems("convert")
            if self.liveGatherReportEnabled():
                liveGatherReport = self.createLiveGatherReport("conversion_events")
                liveGatherReport.start("converting", "", lambda: time.time() - st, activity="Converting")

            conv_setting = str(self.setdat.get("convert_balloon", "")).lower().replace(" ", "_")
            convertBalloon = (conv_setting == "always") or \
                    self.isBalloonEveryDue() or \
                    (conv_setting != "never" and forced_convert_balloon is True)
        
            if conv_setting == "balloon_blessing":
                convertBalloon = self.hasRespawned(
                    "convert_balloon", int(self.setdat.get("convert_balloon_always_after", 50)) * 60
                )
                if not convertBalloon:
                    blessing = self.buffDetector.getBuffsWithImage({"blessing": ["top", True, True]})[0]
                    try:
                        blessingVal = float(blessing)
                        convertBalloon = blessingVal > 0 and blessingVal >= float(self.setdat.get("convert_balloon_min_blessing", 0))
                    except (TypeError, ValueError):
                        # An unreadable stack leaves conversion to the timer.
                        convertBalloon = False

            convertedBackpack = False
            backpackEmptySince = None
            timedOut = False
            balloonStartHoney = 0
            inactiveHoneyChecks = 0

            watchNight = self.enableNightDetection or self.stingerHuntOn()
            if watchNight:
                self.keyboard.press(",")
        
            while True:
                if self.checkPauseAndWait():
                    # Stop was requested while paused
                    self.clear_task_status()
                    self.hourlyReport.addHourlyStat("converting_time", time.time()-st)
                    return False
            
                text = self.getTextBesideE()
                if "stop" in text or "making" in text:
                    boosting = False #back at the hive and converting
                if nothingToConvert(text):
                    break
                alreadyEmpty = False
                if "make" in text and not "stop" in text:
                    self.keyboard.press("e", 0.08)
                    time.sleep(2)

                if self.setdat.get("inactive_honey_reset", False) and time.time() - st > 60:
                    if self.isInactiveHoneyResetPaused():
                        inactiveHoneyChecks = 0
                    else:
                        inactiveHoneyChecks = 0 if self.isActiveHoney() else inactiveHoneyChecks + 1
                        if inactiveHoneyChecks > 30:
                            self.logger.webhook("Converting: interrupted", "Inactive Honey Reset (Beta)", "orange", "screen")
                            self.clear_task_status()
                            if liveGatherReport:
                                liveGatherReport.stop()
                                liveGatherReport = None
                            if liveBalloonReport:
                                liveBalloonReport.stop()
                                liveBalloonReport = None
                            if watchNight:
                                self.keyboard.press(".")
                            self.converting = False
                            try:
                                self.hourlyReport.addHourlyStat("converting_time", time.time()-st)
                            finally:
                                # A failed report save must not skip the reset that recovers the stalled convert.
                                self.reset(convert=False)
                            return False

                # Clicking during conversion keeps the equipped tool active. Allow users
                # to leave it idle while they are at their hive instead.
                if not self.setdat.get("disable_tool_at_hive", False):
                    mouse.click()

                self.useInventoryTimers()

                if self.stingerHuntDue():
                    self.hourlyReport.addHourlyStat("converting_time", time.time()-st)
                    if liveGatherReport:
                        liveGatherReport.stop()
                        liveGatherReport = None
                    if liveBalloonReport:
                        liveBalloonReport.stop()
                        liveBalloonReport = None
                    self.keyboard.press(".")
                    self.converting = False
                    if self.confirmNight():
                        if self.stingerHunt(forced_convert_balloon=forced_convert_balloon):
                            return True
                    if self.cannonFromHive:
                        return self.convert(forced_convert_balloon=forced_convert_balloon)
                    return self.reset(convert=True, forced_convert_balloon=forced_convert_balloon)

                if not convertedBackpack:
                    backpack = 0
                    for _ in range(4):
                        backpack = self.getBackpack()
                        if backpack: break #stop checking this iteration
                    if backpack:
                        # A colour gap can read as empty for a moment; discard any
                        # empty-window evidence and start the check again next iteration.
                        backpackEmptySince = None
                        balloonStartHoney = 0
                    else:
                        # getBackpack reads 0 for the last <5% and for colour gaps. Wait for
                        # that tail and the last bee flights to roll into the honey counter,
                        # and for the hive prompt to confirm that conversion is actually running.
                        # No honey is sampled during the wait: an OCR spike in any one of those
                        # reads would raise every later end read below it. The start is taken
                        # once, when the balloon is confirmed.
                        if "stop" not in text and "making" not in text:
                            # The convert prompt is inactive, so the five-second wait starts again.
                            backpackEmptySince = None
                        elif backpackEmptySince is None:
                            backpackEmptySince = time.time()
                        if backpackEmptySince is not None and time.time() - backpackEmptySince >= 5.0 and ("stop" in text or "making" in text):
                            convertedBackpack = True
                            if not convertBalloon:
                                break
                            # Honey only rises while converting, so keep the middle of the reads
                            # at or above the balance from before the conversion: lower reads lost
                            # a digit, and the middle drops a lone extra-digit spike. A start of
                            # 0 means every read failed, and the line stays out rather than report
                            # a guessed number.
                            startReadings = []
                            for i in range(3):
                                if i:
                                    time.sleep(0.15)
                                honey = self.getHoney()
                                if honey and honey >= honeyAtConvertStart:
                                    startReadings.append(honey)
                            balloonStartHoney = sorted(startReadings)[(len(startReadings) - 1) // 2] if startReadings else 0
                            self.logger.webhook("", "Converting Balloon", "light blue")
                            self.convertingBalloon = True
                            if liveGatherReport:
                                liveBalloonReport = self.createLiveBalloonReport("conversion_events")
                                liveBalloonReport.start("converting balloon", "", lambda: time.time() - st,
                                                        is_paused=lambda: boosting or (self.run is not None and self.run.value == 6),
                                                        activity="Converting Balloon")
                max_convert_time = self.setdat.get("max_convert_time", 5)
                if time.time()-st > max_convert_time*60:
                    timeout_msg = f"Converting timeout ({max_convert_time}mins max)"
                    self.logger.webhook("", timeout_msg, "orange", "screen")

                    behavior = self.setdat.get("convert_timeout_behavior", "move on").lower()
                    if behavior == "rejoin":
                        if liveGatherReport:
                            liveGatherReport.stop()
                            liveGatherReport = None
                        if liveBalloonReport:
                            liveBalloonReport.stop()
                            liveBalloonReport = None
                        rejoined = False
                        try:
                            rejoined = self.rejoin(rejoinMsg=timeout_msg)
                        finally:
                            # the rejoin left the hive and reset the camera, so skip the finish steps.
                            self.clear_task_status()
                            self.hourlyReport.addHourlyStat("converting_time", time.time()-st)
                            if not rejoined or is_stopped():
                                self.alreadyConverted = False
                        # True stops callers from retrying the convert after a successful rejoin.
                        if rejoined and not is_stopped():
                            self.alreadyConverted = True
                            return True
                        return False

                    # Default behavior is "move on"
                    timedOut = True
                    break

                if self.setdat["Auto_Field_Boost"] and not self.AFBLIMIT and not self.afb:
                    #glitter is not up, but dice is
                    if self.AFBDiceReady() and not self.AFBglitter and not self.failed:
                        self.cAFBDice = True
                        self.logger.webhook("Rebuffing","AFB", "brown")
                        boosting = True
                        time.sleep(1)
                        self.AFB()
                        self.cAFBDice = False
                        self.logger.webhook("", "Still converting", "brown")
                    #glitter is up, g
                    elif self.AFBGlitterReady(30) and self.AFBglitter and not self.failed and not self.afb: #if used dice before
                        self.clear_task_status()
                        self.cAFBglitter = True
                        self.logger.webhook("Converting: interrupted","AFB", "orange")
                        boosting = True
                        time.sleep(1)
                        self.AFB()
                        self.AFBglitter = False
                        self.cAFBglitter = False
                        self.logger.webhook("", "Continuing conversion", "brown")
                        self.set_task_status("converting", activity="converting")
                    if not self.converting: break

            if convertBalloon:
                self.saveTiming("convert_balloon")
                # A timed-out conversion leaves the balloon unfinished, so it doesn't reset the emergency ping.
                if not timedOut: self.balloonConvertedAt = time.time()
            self.clear_task_status()
            if liveGatherReport:
                liveGatherReport.stop()
                liveGatherReport = None
            if liveBalloonReport:
                liveBalloonReport.stop()
                liveBalloonReport = None
            endHoney = balloonBlessing = 0
            if convertBalloon and convertedBackpack:
                # One read can gain a digit (a spike) or lose one, and either lands in the balloon
                # total. Read a few times and keep the middle of the readings that are at least the
                # start: honey only rises while converting, so a lower read failed, and the middle
                # drops a lone spike.
                endReadings = []
                if balloonStartHoney:
                    for i in range(3):
                        if i:
                            time.sleep(0.15)
                        honey = self.getHoney()
                        if honey >= balloonStartHoney:
                            endReadings.append(honey)
                endHoney = sorted(endReadings)[(len(endReadings) - 1) // 2] if endReadings else 0
                # The buff bar keeps the Balloon Blessing the balloon converted with.
                balloonBlessing = self.buffDetector.getBuffsWithImage({"blessing": ["top", True, True]})[0]
            title, lines = convertReport(self.convertSecsToMinsAndSecs(time.time()-st), max_convert_time if timedOut else None,
                                         balloonStartHoney, endHoney, self.setdat.get("convert_exact_honey", False))
            try:
                if float(balloonBlessing) > 0:
                    lines.append(f"Balloon Blessing x{balloonBlessing}")
            except (TypeError, ValueError):
                pass
            self.logger.webhook(title, "\n".join(lines), "brown", "screen", ping_category="ping_conversion_events")
            # The wait is for the last of the pollen. Honey can still come in after the prompt asks for pollen.
            wait = 0 if alreadyEmpty and self.readHoney() == honeyAtClaim else self.setdat["convert_wait"]
            if (wait):
                self.logger.webhook("", f'Waiting for an additional {wait} seconds', "light green")
            time.sleep(wait)

            if watchNight:
                self.keyboard.press(".")
            self.converting = False
            if not timedOut:
                self.lastConvertTime = time.time()
                self.conversions += 1
            # reset() clears this, and one can run during the conversion (Glitter ran out and sent the
            # player back to the hive). The bag is converted now, so the next gather must not wait for
            # the bees again.
            self.alreadyConverted = True
            self.hourlyReport.addHourlyStat("converting_time", time.time()-st)
            return True
        finally:
            if liveGatherReport:
                liveGatherReport.stop()
            if liveBalloonReport:
                liveBalloonReport.stop()
            self.converting = False
            self.convertingBalloon = False

    # set when a reset worked although the respawn box was never read, as in a Roblox that isn't in English
    respawnButtonUnreadable = False

    def _respawnButton(self):
        """Screen position of Respawn in Roblox's "Are you sure you want to respawn your character?" box, or None."""
        window = self.robloxWindow
        x, y = window.mx + window.mw // 2 - 350, window.my + window.mh // 2 - 220
        try:
            lines = ocr.ocrRead(mssScreenshot(x, y, 700, 440))
        except InterruptRequested:
            raise
        except Exception:
            return None
        words = [(re.sub("[^a-z]", "", line[1][0].lower()), line[0]) for line in lines]
        if not any("areyousure" in word for word, _ in words):
            return None
        for word, box in words:
            # Windows reads the small button text loosely ("Rcspown"); "Don't Respawn" is the one with "don"
            if len(word) <= 9 and "don" not in word and SequenceMatcher(None, word, "respawn").ratio() >= 0.6:
                xs, ys = [point[0] for point in box], [point[1] for point in box]
                return (int(x + (min(xs) + max(xs)) / 2 / window.multi),
                        int(y + (min(ys) + max(ys)) / 2 / window.multi))
        return None

    def _waitForRespawnButton(self):
        start = pressed = time.time()
        while not is_stopped():
            button = self._respawnButton()
            if button or time.time() - start >= RESPAWN_BOX_WAIT:
                return button
            if time.time() - pressed >= 1: # the Esc menu ignores R until it has loaded
                self.keyboard.press('r')
                pressed = time.time()
            time.sleep(0.1)
        return None

    @_restore_reset_state_on_interrupt
    def reset(self, hiveCheck = False, convert = True, AFB = False, forced_convert_balloon = False):
        def _finish_reset(result):
            self.canDetectNight = True
            self.clear_task_status()
            return result

        if is_stopped():
            return _finish_reset(False)
        #a route can reset from inside its walk
        if sleepModule.walkCheck:
            sleepModule.walkCheck.cancel()
        self.closeQuestMenu()
        self.alreadyConverted = False
        self.keyboard.releaseMovement()

        # Show that we're returning to hive while performing reset actions
        try:
            self.set_task_status("travelling_hive", activity="travelling", field="hive")
        except Exception:
            pass

        #reset until player is at hive
        for i in range(5):
            if is_stopped():
                return _finish_reset(False)
            self.logger.webhook("", f"Resetting character, Attempt: {i+1}", "orange")
            self.canDetectNight = False
            st = time.time()
            closeImg = self.adjustImage("./images/menu", "close") #sticker printer
            if locateImageOnScreen(closeImg, self.robloxWindow.mx+(self.robloxWindow.mw/4), self.robloxWindow.my+(100), self.robloxWindow.mw/4, self.robloxWindow.mh/3.5, 0.7, prescreen=True):
                if is_stopped():
                    return _finish_reset(False)
                self.keyboard.press("e")
            
            mmImg = self.adjustImage("./images/menu", "mmopen") #memory match
            if locateImageOnScreen(mmImg, self.robloxWindow.mx+(self.robloxWindow.mw/4), self.robloxWindow.my+(self.robloxWindow.mh/4), self.robloxWindow.mw/4, self.robloxWindow.mh/3.5, 0.8, prescreen=True):
                if is_stopped():
                    return _finish_reset(False)
                # The board's type isn't known here; close the popup instead of
                # solving it with the wrong reward list. The reset keys below use ESC too.
                self.keyboard.press("esc")
                time.sleep(0.3)

            blenderImg = self.adjustImage("./images/menu", "blenderclose") #blender
            if locateImageOnScreen(blenderImg, self.robloxWindow.mx+(self.robloxWindow.mw/4), self.robloxWindow.my+(self.robloxWindow.mh/5), self.robloxWindow.mw/7, self.robloxWindow.mh/4, 0.8, prescreen=True):
                self.closeBlenderGUI()
            
            self.clickdialog(mustFindDialog=True)

            # Keep old and yes/no are searched in a middle-lower band, 35% to 80% of window height.
            # keepOldCheck() is untouched; its other callers still search the full height.
            keepOldImg = self.adjustImage("./images/menu", "keep") #keep old / replace popup
            x = self.robloxWindow.mx + self.robloxWindow.mw/2-300
            y = int(self.robloxWindow.my + self.robloxWindow.mh*0.35)
            h = max(1, int(self.robloxWindow.mh*0.45))
            res = locateImageOnScreen(keepOldImg, x, y, 650, h, 0.8, prescreen=True)
            keepOld = None
            if res:
                ix, iy = [j//self.robloxWindow.multi for j in res[1]]
                keepOld = (x+ix+5, y+iy+5)
            if keepOld is not None:
                time.sleep(0.1)
                mouse.moveTo(*keepOld)
                time.sleep(0.2)
                mouse.click()

            self.clickNo() #yes/no popup
            self.clickOK() #message with only an OK button

            stickerBookImg = self.adjustImage("./images/menu", "stickerbookclose") #sticker book
            x = self.robloxWindow.mx+250
            y = self.robloxWindow.my+110
            # the close button reaches 90 pixels below the top of this area (the Sticker Book opened from the inventory sits lower)
            res = locateImageOnScreen(stickerBookImg, x, y, 100, 100, 0.8, prescreen=True)
            if res:
                if is_stopped():
                    return _finish_reset(False)
                x2, y2 = [j//self.robloxWindow.multi for j in res[1]]
                mouse.moveTo(x+x2, y+y2)
                time.sleep(0.08)
                mouse.moveBy(1,3)
                time.sleep(0.1)
                mouse.click()

            popupSeconds = time.time() - st

            # ensure movement is released immediately before pressing reset keys
            if is_stopped():
                return _finish_reset(False)
            self.keyboard.releaseMovement()
            time.sleep(0.15)
            clickedRespawn = False
            for _ in range(2):
                self.keyboard.press('esc')
                time.sleep(0.3)
                self.keyboard.press('r')
                time.sleep(0.25)
                # Which button Roblox highlights varies, so click Respawn when the box can be read
                button = None if self.respawnButtonUnreadable else self._waitForRespawnButton()
                if button:
                    clickedRespawn = True
                    self._clickNoAt(button)
                    time.sleep(0.4)
                    break
                self.keyboard.press('w')
                time.sleep(0.25)
                self.keyboard.press('enter')
                time.sleep(0.4)
            # If an earlier death's rest window already elapsed before this unrelated reset,
            # clear the flag so a non-death reset isn't treated as a fresh post-death wait.
            if getattr(self, "beesRestingAfterDeath", False) is True:
                prev_rest = getattr(self, "lastBeeRestTime", 0) or 0
                stale_secs = getattr(self, "BEE_DEATH_STALE_SECS", 30)
                if prev_rest > 0 and time.time() - prev_rest >= stale_secs:
                    self.beesRestingAfterDeath = False
            self.moveMouseToDefault()
            
            emptyHealth = self.adjustImage("./images/menu", "emptyhealth_new")
            healthBar = False #check if the health bar appears when the player resets. For some reason, the empty health bar doesnt always appear
            st = time.time()
            #wait for empty health bar to appear
            while time.time() - st < 3: 
                if locateImageOnScreen(emptyHealth, self.robloxWindow.mx+(self.robloxWindow.mw-150), self.robloxWindow.my, 150, 60, 0.8):
                    healthBar = True
                    break
                time.sleep(0.05)
            if healthBar: #check if the health bar has b detected. If it hasnt, just wait for a flat time
                #if the empty health bar disappears, player has respawned
                st = time.time()
                while time.time() - st < 8:
                    if not locateImageOnScreen(emptyHealth, self.robloxWindow.mx+(self.robloxWindow.mw-150), self.robloxWindow.my, 150, 60, 0.6):
                        time.sleep(0.5)
                        break
                    time.sleep(0.05)
            else:
                time.sleep(8-3)
            if healthBar and not clickedRespawn:
                self.respawnButtonUnreadable = True

            terminal.info(f"Reset: checked for open menus in {terminal.duration(popupSeconds)}"
                          f"{'' if healthBar else ', empty health bar not seen'}")
            self.keyboard.releaseMovement()

            if is_stopped():
                return _finish_reset(False)

            if AFB: 
                self.logger.webhook("", f"AFB: Cooldown: {self.setdat['AFB_wait']} seconds", "dark brown")
                time.sleep(self.setdat["AFB_wait"])
                self.died = False

            if is_stopped():
                return _finish_reset(False)

            self.robloxWindow.setRobloxWindowBounds()

            self.canDetectNight = True
            self.location = "spawn"
            self.lastResetTime = time.time()
            #detect if player is at hive. Spin a max of 4 times
            atHive = self.spinToFaceHive()
            if atHive:
                self.turnFromHiveSide()

            self.keyboard.releaseMovement()
            if is_stopped():
                return _finish_reset(False)
            for _ in range(8):
                if is_stopped():
                    return _finish_reset(False)
                self.keyboard.press("o")
            if atHive:
                self.noteHiveSeen()
                self.cannonFromHive = True
                result = True
                if convert:
                    if is_stopped():
                        return _finish_reset(False)
                    result = bool(self.convert(forced_convert_balloon=forced_convert_balloon))
                self.keyboard.releaseMovement()
                return _finish_reset(result)
            else:
                self.keyboard.walk("w", 5)
                result = True
                #the game can move the player to another server with no disconnect message, where no hive is theirs
                if self.resetsWithoutHive is not None:
                    self.resetsWithoutHive += 1
                lastChance = (self.resetsWithoutHive or 0) >= RESETS_WITHOUT_HIVE_LIMIT
                #before rejoining, walk to the hive even when not converting, in case only the respawn pad was missed
                if convert or lastChance:
                    if is_stopped():
                        return _finish_reset(False)
                    self.cannonFromHive = True
                    self.keyboard.walk("s", 0.55)
                    if self.setdat["hive_number"] < 3:
                        dir = "d"
                    else:
                        dir = "a"
                    if is_stopped():
                        return _finish_reset(False)
                    self.walkHiveSlots(dir, abs(self.setdat["hive_number"]-3))
                    if is_stopped():
                        return _finish_reset(False)
                    if convert:
                        result = bool(self.convert(forced_convert_balloon=forced_convert_balloon))
                    #one failed image check isn't enough to rejoin
                    if not convert or (lastChance and self.resetsWithoutHive):
                        for _ in range(3):
                            time.sleep(0.4)
                            if self.isMakeHoneyPrompt():
                                self.noteHiveSeen()
                                if convert:
                                    result = bool(self.convert(bypass=True, forced_convert_balloon=forced_convert_balloon))
                                break
                    #convert() and the prompt check clear the count when the hive is there
                    if lastChance and self.resetsWithoutHive and not is_stopped():
                        self.resetsWithoutHive = 0
                        result = bool(self.rejoin(
                            rejoinMsg=f"No hive after {RESETS_WITHOUT_HIVE_LIMIT} resets, rejoining to claim one",
                            forced_convert_balloon=forced_convert_balloon))
                else:
                    self.keyboard.walk("s", 0.15)
                    self.cannonFromHive = False
            self.keyboard.releaseMovement()
            return _finish_reset(result)
        
        else:
            self.logger.webhook("", "Unable to detect that player respawned at hive", "orange", "screen")
            return _finish_reset(False)

    def spinToFaceHive(self):
        """Spin the camera up to 4 times until the hive's respawn pad or balloon shows at the bottom of the screen."""
        for i in range(4):
            terminal.debug(f"Looking for the hive, camera turn {i+1}")
            if self.hivePadShowing():
                return True
            #failed to detect, spin
            for _ in range(4):
                self.keyboard.press(".")
            # A half turn takes a moment to finish. Checking sooner reads the old view, so a correct turn
            # looks like a miss and the next spin undoes it.
            time.sleep(0.35)
        return False

    def hivePadShowing(self):
        """A pet, tokens or bees can cover the middle of the pad, so also look beside it. Other places have white
        there too, so that only counts between the hive's yellow walls."""
        if self.hivePadInStrip(200):
            return True
        walls = self.hiveWalls()
        return walls is not None and min(walls) > 0.08 and self.hivePadInStrip(self.robloxWindow.mh//2)

    def hivePadInStrip(self, width):
        """Whether the pad or balloon shows in the middle `width` pixels of the window's bottom edge."""
        window = self.robloxWindow
        screen = pillowToCv2(mssScreenshot(window.mx+(window.mw-width)//2, window.my+(window.mh-10), width, 10))
        hsl = cv2.cvtColor(screen, cv2.COLOR_BGR2HLS)
        mask = cv2.bitwise_or(cv2.inRange(hsl, resetLower1, resetUpper1), cv2.inRange(hsl, resetLower2, resetUpper2))
        return bool(cv2.erode(mask, resetKernel).any())

    def turnFromHiveSide(self):
        """Face the hive when the player respawned sideways to it. The pad looks the same from every side, and half
        turns never fix this view. Facing the hive shows its yellow walls on both sides, sideways only on one."""
        key = self.hiveSideTurn()
        if key is None:
            return
        time.sleep(0.3)
        if is_stopped() or self.hiveSideTurn() != key: # bees flying past can hide a wall for a moment
            return
        terminal.info("Respawned sideways to the hive, turning to face it")
        for _ in range(2):
            if is_stopped():
                return
            self.keyboard.press(key)
        time.sleep(0.35)

    def hiveSideTurn(self):
        """The camera key that turns toward the hive, or None unless the view is clearly sideways to it."""
        walls = self.hiveWalls()
        if walls is None or max(walls) < 0.3 or min(walls) > 0.08:
            return None
        key = "," if walls[0] > walls[1] else "."
        # Hives 1 and 6 have a neighbour on one side only, and a hive skin can cover their own yellow walls.
        # Facing the hive then shows a wall on just that side, like a sideways view does.
        if (self.setdat["hive_number"], key) in ((1, ","), (6, ".")):
            return None
        return key

    def hiveWalls(self):
        """How much of the view left and right of the player is a hive's yellow wall, from 0 to 1."""
        window = self.robloxWindow
        # The game sizes its view by the window's height, so measure from the middle of the window in heights
        width, height, top = int(window.mh*0.35), int(window.mh*0.38), int(window.my+window.mh*0.12)
        middle, offset = window.mx+window.mw/2, window.mh*0.25
        if offset+width > window.mw/2:
            return None  # too narrow to show the walls
        walls = []
        for x in (middle-offset-width, middle+offset):
            hsv = cv2.cvtColor(pillowToCv2(mssScreenshot(int(x), top, width, height)), cv2.COLOR_BGR2HSV)
            walls.append(cv2.inRange(hsv, hiveWallLower, hiveWallUpper).mean()/255)
        left, right = walls
        terminal.debug(f"Hive walls beside the player: {left:.0%} left, {right:.0%} right")
        return walls

    def walkHiveSlots(self, direction, slots):
        for _ in range(max(0, int(slots))):
            self.keyboard.tileWalk(direction, self.hiveSlotTiles)
            time.sleep(0.25)

    def _hiveAcquisitionControlStatus(self):
        return "stopped" if self.checkPauseAndWait() else "running"

    def stepBackOntoHivePad(self):
        self.keyboard.tileWalk("s", 1.7)
        time.sleep(0.1)

    # Hive path distances are in studs; 1 tile == 4 studs.
    _STUDS_PER_TILE = 4.0

    # Spawn → hive pad walks (overlap async+sync legs, then a short nudge).
    # Values: (async_key, async_studs, sync_key, sync_studs, nudge_key, nudge_studs)
    # hive_3 is a single Forward walk (async_key is None).
    _HIVE_SPAWN_PATHS = {
        1: ("w", 82, "d", 96, "d", 4),
        2: ("d", 50, "w", 75, "w", 4),
        3: (None, 0, "w", 58, "w", 4),
        4: ("a", 50, "w", 75, "w", 4),
        5: ("w", 82, "a", 100, "a", 4),
        6: ("w", 82, "a", 132, "a", 4),
    }

    def walkStuds(self, key, studs):
        studs = float(studs or 0)
        if studs <= 0 or not key:
            return
        self.keyboard.tileWalk(key, studs / self._STUDS_PER_TILE)

    def stepBackAfterClaim(self):
        # On Windows the walk ends no more than about 4 studs inside the front of the pad, so this step
        # often took the player off it, where the convert that follows can't start.
        if sys.platform != "win32":
            # convert(bypass=True) skips its makehoney template gate and presses E blind, so
            # step off only when the make-honey text prompt is not showing.
            promptVisible = False
            stopped = False
            for attempt in range(3):
                if self._hiveAcquisitionControlStatus() == "stopped":
                    stopped = True
                    break
                try:
                    promptVisible = bool(self.isBesideE(["make"], ["stop"]))
                except (InterruptRequested, virtual_display.DisplayError):
                    raise
                except Exception:
                    promptVisible = False
                if promptVisible:
                    break
                if attempt < 2:
                    time.sleep(0.2)
            if not promptVisible and not stopped:
                stopped = self._hiveAcquisitionControlStatus() == "stopped"
            terminal.debug(f"Step back after claim: Make Honey prompt visible={promptVisible} (stopped={stopped})")
            if not promptVisible and not stopped:
                self.walkStuds("s", 4)

    def walkStudsAsyncThen(self, async_key, async_studs, sync_key, sync_studs):
        """Walk two keys at once for the shorter leg, then finish the longer leg alone."""
        overlap = min(async_studs, sync_studs)
        try:
            self.keyboard.keyDown(async_key, False)
            self.keyboard.keyDown(sync_key, False)
            self.keyboard.tileWait(overlap / self._STUDS_PER_TILE)
            if async_studs <= sync_studs:
                self.keyboard.keyUp(async_key, False)
                remaining = sync_studs - overlap
                if remaining > 0:
                    self.keyboard.tileWait(remaining / self._STUDS_PER_TILE)
            else:
                self.keyboard.keyUp(sync_key, False)
                remaining = async_studs - overlap
                if remaining > 0:
                    self.keyboard.tileWait(remaining / self._STUDS_PER_TILE)
        finally:
            try:
                self.keyboard.keyUp(async_key, False)
            finally:
                self.keyboard.keyUp(sync_key, False)

    def walkSpawnToHiveSlot(self, slot):
        """Walk from spawn to the given hive pad using _HIVE_SPAWN_PATHS."""
        path = self._HIVE_SPAWN_PATHS[int(slot)]
        async_key, async_studs, sync_key, sync_studs, _, _ = path
        if async_key:
            self.walkStudsAsyncThen(async_key, async_studs, sync_key, sync_studs)
        else:
            self.walkStuds(sync_key, sync_studs)
        time.sleep(0.3)

    def nudgeHiveCheckpoint(self, slot):
        path = self._HIVE_SPAWN_PATHS[int(slot)]
        _, _, _, _, nudge_key, nudge_studs = path
        self.walkStuds(nudge_key, nudge_studs)
        time.sleep(0.25)

    def _captureBesideEPrompt(self):
        return mssScreenshotNP(*self._besideEPromptRect())

    def _tryCaptureBesideEPrompt(self):
        try:
            return self._captureBesideEPrompt()
        except DisplayError:
            raise
        except _PROMPT_CAPTURE_ERRORS:
            return None

    def _claimHivePromptVisibleState(self, walking=False, screen=None, *, share_capture=True):
        """Return (visible, used_ocr) so callers skip stale pre-OCR frames."""
        if share_capture and screen is None and walking and sys.platform == "win32":
            screen = self._tryCaptureBesideEPrompt()
        try:
            if self.isBesideEImage("claimhive", screen=screen):
                return True, False
        except Exception:
            pass
        # On Windows a text read takes about a second, long enough to walk past an open pad. While
        # walking, only read when the E key is up and the images haven't shown that the hive is taken.
        # A standing check always reads, since a Roblox pop-up can cover the E key and part of the prompt.
        if walking and sys.platform == "win32":
            if self.occupiedHiveImageVisible(screen=screen) or not self.isBesideEImage("ebutton", screen=screen):
                return False, False
            # Stand still for the read. Walking on, the player reaches the next pad, and the next step
            # takes that pad's prompt for the one it is leaving, so every pad after it is counted wrong.
            self.keyboard.releaseMovement()
        return bool(self.isBesideE(["claim"], ["send", "trad", "trade"], log=True)), True

    def claimHivePromptVisible(self, walking=False, screen=None):
        return self._claimHivePromptVisibleState(walking=walking, screen=screen)[0]

    def occupiedHiveImageVisible(self, screen=None):
        for name in ("sendtrade", "tradedisabled", "tradelocked"):
            try:
                if self.isBesideEImage(name, screen=screen):
                    return True
            except Exception:
                pass
        return False

    def occupiedHivePromptVisible(self, walking=False, screen=None, *, share_capture=True):
        if share_capture and screen is None and walking and sys.platform == "win32":
            screen = self._tryCaptureBesideEPrompt()
        if self.occupiedHiveImageVisible(screen=screen):
            return True
        if walking and sys.platform == "win32":
            if not self.isBesideEImage("ebutton", screen=screen):
                return False
            self.keyboard.releaseMovement()
        return bool(self.isBesideE(["send", "trad", "trade"], ["claim"], log=True))

    def anyHivePromptVisible(self, walking=False):
        claim, _ = self._claimHivePromptVisibleState(walking, share_capture=False)
        return claim or self.occupiedHivePromptVisible(walking, share_capture=False)

    def hivePromptKind(self, walking=False):
        """Return the currently observed hive-prompt type, if any."""
        screen = self._tryCaptureBesideEPrompt() if walking and sys.platform == "win32" else None
        claim_visible, used_ocr = self._claimHivePromptVisibleState(walking, screen=screen)
        if claim_visible:
            return "claim"
        if self.occupiedHivePromptVisible(walking, screen=None if used_ocr else screen):
            return "occupied"
        return None

    def waitForHivePrompt(self, slot, max_attempts=3):
        """Wait for a hive prompt and return its type; nudge as needed."""
        time.sleep(0.2)
        for attempt in range(max(1, int(max_attempts))):
            if self._hiveAcquisitionControlStatus() == "stopped":
                return None
            prompt = self.hivePromptKind()
            if prompt:
                return prompt
            if attempt + 1 >= max_attempts:
                break
            self.nudgeHiveCheckpoint(slot)
        return self.hivePromptKind()

    def tryClaimHiveSlot(self, slot, excluded_slots=None, prompt_confirmed=False):
        """Claim ``slot`` when its Claim prompt has just been observed.

        Prompt recognition can flicker while the player is crossing a hive pad.
        Callers that have already seen the Claim prompt pass ``prompt_confirmed``
        so a missed second screenshot cannot make us walk away from an open hive.
        """
        excluded_slots = excluded_slots or set()
        self.keyboard.keyUp("a", False)
        self.keyboard.keyUp("d", False)
        if slot in excluded_slots:
            return 0
        if not prompt_confirmed and not self.claimHivePromptVisible():
            return 0
        accepted = confirm_claim(
            press_claim=lambda: self.keyboard.press("e"),
            claim_prompt_visible=self.claimHivePromptVisible,
            control_status=self._hiveAcquisitionControlStatus,
            wait=time.sleep,
        )
        return slot if accepted else 0

    def moveToNextHiveSlot(self, slot, direction, excluded_slots=None):
        """Leave the current pad and stop when the next hive prompt appears."""
        excluded_slots = excluded_slots or set()
        prompt = None
        leftPad = False
        deadline = time.monotonic() + 10

        def reachedPad():
            nonlocal leftPad, prompt
            if self._hiveAcquisitionControlStatus() == "stopped" or time.monotonic() >= deadline:
                return True
            if not leftPad:
                leftPad = not self.anyHivePromptVisible(walking=True)
            else:
                prompt = self.hivePromptKind(walking=True)
            if sys.platform == "win32" and not prompt:
                self.keyboard.keyDown(direction, False)  # a text read stops the walk
            return bool(prompt)

        try:
            self.keyboard.keyDown(direction, False)
            # A missed prompt must not carry the player across several pads while counting only one.
            if sys.platform == "win32":
                # Windows releases movement for OCR, so elapsed time includes standing still.
                while not reachedPad():
                    time.sleep(0.01)
            else:
                self.keyboard.tileWait(self.hiveSlotTiles, until=reachedPad)
        finally:
            try:
                self.keyboard.keyUp("a", False)
            finally:
                self.keyboard.keyUp("d", False)
        time.sleep(0.1)
        if self._hiveAcquisitionControlStatus() == "stopped":
            return 0
        # Out of time while still on the old pad, as after a pause: its prompt is not the next hive's.
        if not prompt and (leftPad or time.monotonic() < deadline):
            prompt = self.hivePromptKind()
        if prompt == "claim":
            self.logger.webhook("", f"Hive {slot} detected as available", "light green")
            return self.tryClaimHiveSlot(slot, excluded_slots, prompt_confirmed=True)
        if prompt == "occupied":
            self.logger.webhook("", f"Hive {slot} occupied", "dark brown")
        else:
            self.logger.webhook("", f"Hive {slot} prompt not seen", "orange")
        return 0

    def scanHivesForClaim(self, start_slot, excluded_slots=None):
        """
        From start_slot, search toward hive 1 (red cannon), then reverse toward hive 6.
        Prefers the open slot closest to the red cannon when the preferred pad is taken.
        """
        excluded_slots = excluded_slots or set()
        start_slot = max(1, min(6, int(start_slot)))
        # Direction -1 walks Right (d) and decrements slot; +1 walks Left (a) and increments.
        check_direction = -1
        checking_hive = start_slot
        checked_hives = 1
        check_skip = 0

        while checked_hives < 6:
            if self._hiveAcquisitionControlStatus() == "stopped":
                return 0
            if checking_hive == 1 and check_direction == -1:
                check_direction = 1
                check_skip = checked_hives

            if check_direction == 1:
                direction = "a"
                checking_hive += 1
            else:
                direction = "d"
                checking_hive -= 1

            if checking_hive < 1 or checking_hive > 6:
                break

            claimed = self.moveToNextHiveSlot(checking_hive, direction, excluded_slots)
            if claimed:
                return claimed

            if check_skip == 0:
                checked_hives += 1
            else:
                check_skip -= 1

        return 0

    def claimHiveByCheckMethod(self, preferred_slot, excluded_slots=None):
        """Walk spawn → preferred hive, claim it, or scan neighboring pads if taken."""
        excluded_slots = set(excluded_slots or set())
        preferred_slot = max(1, min(6, int(preferred_slot)))
        self.logger.webhook("", f"Walking spawn → hive {preferred_slot} (check)", "light blue")
        self.spinToFaceHive()
        self.walkSpawnToHiveSlot(preferred_slot)
        prompt = self.waitForHivePrompt(preferred_slot, max_attempts=3)
        if not prompt:
            for _ in range(3):
                self.stepBackOntoHivePad()
                time.sleep(0.35)
                prompt = self.hivePromptKind()
                if prompt:
                    break
            else:
                return 0

        claimed = self.tryClaimHiveSlot(
            preferred_slot, excluded_slots, prompt_confirmed=(prompt == "claim")
        )
        if claimed:
            self.logger.webhook("", f"Hive {claimed} detected as available", "light green")
            self.stepBackAfterClaim()
            return claimed

        if self.occupiedHivePromptVisible():
            self.logger.webhook("", f"Hive {preferred_slot} occupied", "dark brown")
        # Preferred taken/excluded, or prompt was ambiguous — scan toward cannon first.
        return self.scanHivesForClaim(preferred_slot, excluded_slots)

    def captureHiveBand(self):
        """BGR screenshot of the strip of the screen that holds the six hive pads, or None."""
        x = int(self.robloxWindow.mx + self.robloxWindow.mw * 0.01)
        y = int(self.robloxWindow.my + self.robloxWindow.mh * 0.12)
        w = int(self.robloxWindow.mw * 0.98)
        h = int(self.robloxWindow.mh * 0.32)
        if w < 60 or h < 40:
            return None
        try:
            return cv2.cvtColor(mssScreenshotNP(x, y, w, h), cv2.COLOR_BGRA2BGR)
        except Exception:
            return None

    def detectOpenHiveSlotsFromSpawn(self):
        """
        From spawn (zoomed out + pitched up), find unclaimed hive slots.

        Every open pad gets a red arrow from the player to the pad, with its head
        on the pad's disk. Screen left→right is slots 6..1, evenly spaced, so the
        slot is whichever pad the arrowhead (the top of a thin red stroke) is on.
        Returns [] when no arrow is seen, which makes the caller check slots instead.
        """
        bgr = self.captureHiveBand()
        if bgr is None:
            return []
        band_h, band_w = bgr.shape[:2]
        mask = hiveRedMask(cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

        # Pad centers as a fraction of the band width (measured at 1920x1080).
        first_pad, pad_pitch = 0.0393, 0.1526
        # On Windows the 3D view scales with the window height around its centre, so use the band a 16:9 window
        # of this height would have. At 4:3, pad 1 was rejected, pad 5 read as 6, and pad 6 is out of view.
        view_w, view_left = band_w, 0.0
        if sys.platform == "win32":
            view_w = band_w * (16 * self.robloxWindow.mh) / (9 * self.robloxWindow.mw)
            view_left = (band_w - view_w) / 2
        min_area = 0.00004 * view_w ** 2  # small enough for a head half-covered by another player
        max_stroke = 0.013 * view_w  # arrows are ~12px at 1881px wide; hive faces and rims are far thicker

        num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        slots = set()
        for i in range(1, num):
            area = int(stats[i, cv2.CC_STAT_AREA])
            length = float(np.hypot(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]))
            if area < min_area or area / length > max_stroke:
                continue
            ys, xs = np.where(labels == i)
            top = int(np.argmin(ys))
            # the head sits on the disk row, which skips red hive faces at the top edge and stray red lower down
            if not 0.08 * band_h <= ys[top] <= 0.28 * band_h:
                continue
            pad = ((xs[top] - view_left) / view_w - first_pad) / pad_pitch
            if 0 <= round(pad) <= 5 and abs(pad - round(pad)) < 0.4:
                slots.add(6 - round(pad))
        if sys.platform == "win32" and pad6ArrowHeadHidden(
                bgr, self.robloxWindow.mw, self.robloxWindow.mh,
                int(self.robloxWindow.mw * 0.01), int(self.robloxWindow.mh * 0.12)):
            slots.add(6)
        return sorted(slots)

    def confirmOpenHiveSlots(self):
        """A passing red object can look like an arrowhead in a single frame."""
        first = set(self.detectOpenHiveSlotsFromSpawn())
        time.sleep(0.12)
        second = set(self.detectOpenHiveSlotsFromSpawn())
        if first == second:
            return sorted(first)
        time.sleep(0.12)
        third = set(self.detectOpenHiveSlotsFromSpawn())
        return sorted((first & second) | ((first | second) & third))

    def chooseDetectedHiveSlot(self, available_slots, preferred_slot, excluded_slots=None):
        excluded_slots = set(excluded_slots or set())
        open_slots = sorted(
            slot for slot in available_slots
            if 1 <= int(slot) <= 6 and int(slot) not in excluded_slots
        )
        if not open_slots:
            return 0
        preferred_slot = max(1, min(6, int(preferred_slot)))
        if preferred_slot in open_slots:
            return preferred_slot
        # Closest to red cannon = lowest hive number.
        return min(open_slots)

    def walkBetweenHiveSlotsForClaim(self, from_slot, to_slot, excluded_slots=None):
        """Walk pad-to-pad from from_slot toward to_slot; claim if an open prompt appears."""
        excluded_slots = set(excluded_slots or set())
        from_slot = max(1, min(6, int(from_slot)))
        to_slot = max(1, min(6, int(to_slot)))
        if from_slot == to_slot:
            return 0
        step = 1 if to_slot > from_slot else -1
        direction = "a" if step > 0 else "d"
        slot = from_slot
        while slot != to_slot:
            slot += step
            claimed = self.moveToNextHiveSlot(slot, direction, excluded_slots)
            if claimed:
                return claimed
        return 0

    def claimHiveByDetectMethod(self, preferred_slot=1, excluded_slots=None):
        """
        Zoom out and pitch up, find open hives from spawn, then walk to a
        detected pad and claim it. Returns the claimed slot, 0 if no pad on the
        row could be claimed, or None if nothing was detected from spawn.
        """
        excluded_slots = set(excluded_slots or set())
        preferred_slot = max(1, min(6, int(preferred_slot)))
        self.logger.webhook("", "Detecting Hive", "dark brown")

        # Face the hives before the camera changes, since the check reads the normal view.
        self.spinToFaceHive()

        # Zoom out so all six pads (and their claim arrows) fit on screen.
        zoom = pitch = 0
        try:
            zoom = self.setCameraZoom(5, 0)
            pitch = self.setCameraPitch(2, 0)
            time.sleep(0.35)

            available = self.confirmOpenHiveSlots()
            # Some Windows joins start with the camera facing straight away from the hives, and the spin check
            # above never matches at spawn. A pad is always open here, so seeing none means look behind.
            if not available and sys.platform == "win32":
                for turn in range(2): # turn round, and back again if that shows nothing either
                    for _ in range(4):
                        self.keyboard.press(".")
                    if turn:
                        break
                    time.sleep(0.35)
                    available = self.confirmOpenHiveSlots()
                    if available:
                        self.logger.webhook("", "The camera faced away from the hives; turned it round", "dark brown")
                        break
            if available:
                self.logger.webhook(
                    "",
                    f"Open hives from spawn: {', '.join(str(s) for s in available)}",
                    "dark brown",
                )
            else:
                self.logger.webhook("", "no open hives were detected from spawn", "orange")

            target = self.chooseDetectedHiveSlot(available, preferred_slot, excluded_slots)
        except BaseException:
            # leave the camera as the slot check expects it
            try:
                self.setCameraPitch(0, pitch)
                self.setCameraZoom(0, zoom)
            except Exception:
                pass
            raise
        if target:
            self.logger.webhook("", f"Selecting hive {target} from spawn detection", "dark brown")
            self.setCameraPitch(0, pitch)
            self.setCameraZoom(0, zoom)
            time.sleep(0.15)
            try:
                self.walkSpawnToHiveSlot(target)
                prompt = self.waitForHivePrompt(target, max_attempts=3)
                if not prompt:
                    for _ in range(3):
                        self.stepBackOntoHivePad()
                        time.sleep(0.35)
                        prompt = self.hivePromptKind()
                        if prompt:
                            break
                claimed = self.tryClaimHiveSlot(
                    target, excluded_slots, prompt_confirmed=(prompt == "claim")
                )
                if claimed:
                    self.stepBackAfterClaim()
                    return claimed

                # First pick was wrong/occupied — try other spawn-detected pads before a full scan.
                failed = {target}
                if self.occupiedHivePromptVisible():
                    self.logger.webhook("", f"Hive {target} occupied after walk", "orange")
                else:
                    self.logger.webhook("", f"Hive {target} prompt missing after walk", "orange")

                current = target
                while True:
                    nxt = self.chooseDetectedHiveSlot(
                        available, preferred_slot, excluded_slots | failed
                    )
                    if not nxt:
                        break
                    self.logger.webhook(
                        "",
                        f"Trying next detected hive {nxt} (from {current})",
                        "dark brown",
                    )
                    claimed = self.walkBetweenHiveSlotsForClaim(current, nxt, excluded_slots | failed)
                    if claimed:
                        self.stepBackAfterClaim()
                        return claimed
                    failed.add(nxt)
                    current = nxt

                # The player is on the hive row now, so check the remaining pads from here.
                self.logger.webhook("", "Scanning remaining hives", "dark brown")
                return self.scanHivesForClaim(current, excluded_slots | failed)
            except (InterruptRequested, virtual_display.DisplayError):
                raise
            except Exception as exc:
                raise DetectionAfterWalkError(exc) from exc

        self.logger.webhook("", "Spawn detection found no claimable hive", "red")
        self.setCameraPitch(0, pitch)
        self.setCameraZoom(0, zoom)
        return None  # still at spawn: Hive Acquisition falls back to checking slots

    def resyncHiveSlotFromHive(self):
        self.logger.webhook("", "Rechecking hive slot before rejoining", "dark brown", "screen")
        if not self.reset(convert=False):
            return False

        def alignWithCannonSideFromHive():
            self.setRobloxWindowInfo()
            self.keyboard.walk("w", 0.8)
            self.keyboard.walk("d", 1.2 * 6)

        def isHivePromptVisible():
            return self.isMakeHoneyPrompt(log=True) or self.isBesideE(["claim", "hive", "send", "trad", "trade", "has"], log=True)

        def stopAndCheckHiveSlot():
            time.sleep(0.4)
            for _ in range(3):
                if self.isMakeHoneyPrompt(log=True):
                    return True
                time.sleep(0.25)
            return False

        alignWithCannonSideFromHive()
        for _ in range(4):
            time.sleep(0.4)
            if isHivePromptVisible():
                break
            self.stepBackOntoHivePad()
        else:
            self.logger.webhook("", "Could not find hive prompts while rechecking hive slot", "orange", "screen")
            return False

        hiveNumber = 0
        for slot in range(1, 7):
            if slot > 1:
                self.walkHiveSlots("a", 1)
            if stopAndCheckHiveSlot():
                hiveNumber = slot
                break

        if hiveNumber == 0:
            self.logger.webhook("", "Could not find Make Honey while rechecking hive slot", "orange", "screen")
            return False

        self.noteHiveSeen()
        self.setdat["hive_number"] = hiveNumber
        settingsManager.saveGeneralSetting("hive_number", hiveNumber)
        self.cannonFromHive = True
        self.logger.webhook("", f"Updated hive slot to {hiveNumber}; retrying cannon", "bright green", "screen")
        return True
