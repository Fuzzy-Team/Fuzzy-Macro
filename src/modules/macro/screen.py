import cv2
import math
import re
import numpy as np
from difflib import SequenceMatcher
from PIL import Image
import modules.controls.mouse as mouse
import modules.screen.ocr as ocr
from modules.controls.sleep import InterruptRequested, is_stopped, pause_aware_time as time
from modules.logging import terminal
from modules.macro.game_data import allPlanters, cyrillicToLatin
from modules.misc.imageManipulation import adjustImage
from modules.screen.imageSearch import captureRegionBGR, locateImageInScreen, locateImageOnScreen, locateTransparentImage, locateTransparentImageOnScreen
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP
from modules.submacros.backpack import bpc


class ScreenMixin:
    def readBlueText(self, includePopups=False):
        try:
            text = ocr.readBlueText(self.robloxWindow, includePopups).lower()
        except Exception:
            text = ""
        if includePopups:
            # blueSproutMessageInfo() reuses the last read, and a popup can name a player with "sprout" in their name.
            return text
        self._lastBlueText = (time.monotonic(), getattr(self, "serverGeneration", 0), text)
        return text

    def adjustImage(self, path, imageName):
        return adjustImage(path, imageName, self.robloxWindow.display_type)

    def getBackpack(self):
        return bpc(self.robloxWindow.mx+(self.robloxWindow.mw//2+59+3), self.robloxWindow.my+self.robloxWindow.yOffset+6)

    def isActiveHoney(self):
        try:
            x = int(self.robloxWindow.mx + self.robloxWindow.mw//2 - 90)
            y = int(self.robloxWindow.my + self.robloxWindow.yOffset)
            screen = mssScreenshotNP(x, y, 70, 34)
            target_bgr = np.array([128, 226, 255], dtype=np.int16)
            diff = np.abs(screen[:, :, :3].astype(np.int16) - target_bgr)
            if np.any(np.all(diff <= 20, axis=2)):
                return True

            if int(self.setdat.get("bees", 50)) < 25:
                x = int(self.robloxWindow.mx + self.robloxWindow.mw//2 + 210)
                screen = mssScreenshotNP(x, y, 70, 34)
                white_diff = np.abs(screen[:, :, :3].astype(np.int16) - 255)
                return bool(np.any(np.all(white_diff <= 20, axis=2)))
        except Exception:
            return False
        return False

    def convertCyrillic(self, original):
        return "".join(cyrillicToLatin.get(x, x) for x in original)

    def _besideEPromptRect(self, scaleTop=False):
        rw = self.robloxWindow
        try:
            uiScale = float(getattr(rw, "uiScale", 1.0) or 1.0)
        except (TypeError, ValueError):
            uiScale = 1.0
        if not math.isfinite(uiScale) or uiScale <= 1.0:
            return rw.mx + (rw.mw // 2 - 200), rw.my + rw.yOffset + 34, 400, 140
        halfW = int(round(200 * uiScale))
        height = int(round(140 * uiScale))
        left = max(0, rw.mw // 2 - halfW)
        width = min(halfW * 2, max(1, rw.mw - left))
        rawTop = int(round((rw.yOffset + 34) * uiScale)) if scaleTop else (rw.yOffset + 34)
        top = max(0, min(rawTop, max(0, rw.mh - 1)))
        capHeight = min(height, max(1, rw.mh - top))
        return rw.mx + left, rw.my + top, width, capHeight

    def getTextBesideE(self):
        img = mssScreenshot(*self._besideEPromptRect(scaleTop=True))
        lines = [self.convertCyrillic(x[1][0].lower()) for x in ocr.ocrRead(img)]
        #the ONNX reader can put the big "E" key between the two lines of a long prompt, in the middle of a planter's name
        return ''.join([line for line in lines if line.strip() != "e"])

    def isBesideE(self, includeList = [], excludeList = [], log=False):
        text = self.getTextBesideE()

        if log: terminal.debug(f"output text: {text}")
        for i in excludeList:
            if i in text: return False
        for i in includeList:
            if i in text:  return text
        return False

    def _compactPromptText(self, text):
        return ''.join(ch for ch in str(text or "").lower() if ch.isalnum())

    def _findNearWord(self, haystack, needle):
        '''Return the (start, end) of an exact or one-character-off needle, else None.'''
        if not needle or len(haystack) < len(needle):
            return None
        if needle in haystack:
            start = haystack.find(needle)
            return start, start + len(needle)
        if len(needle) < 5:
            return None
        allowed = (len(needle) - 1) / len(needle)
        best = None
        for start in range(len(haystack) - len(needle) + 1):
            window = haystack[start:start + len(needle)]
            if SequenceMatcher(None, window, needle).ratio() < allowed:
                continue
            # SequenceMatcher can match a shifted substring; prefer the window
            # whose characters line up with the needle, which is the OCR typo.
            aligned = sum(a == b for a, b in zip(window, needle))
            if best is None or aligned > best[0]:
                best = (aligned, (start, start + len(needle)))
        return best[1] if best else None

    def _ambiguousWithAnotherPlanter(self, candidate, target):
        '''True when a one-typo candidate is also a one-typo match for a different planter name,
        e.g. "tickerplanter" is one character from both "ticket" and "sticker".'''
        for name in allPlanters:
            other = self._compactPromptText(name)
            if "planter" not in other:
                other += "planter"
            if other == target or abs(len(candidate) - len(other)) > 1:
                continue
            if SequenceMatcher(None, candidate, other).ratio() >= 1 - (1 / len(other)):
                return True
        return False

    def isSpecificPlanterPrompt(self, planter, promptText=None):
        promptText = self.getTextBesideE() if promptText is None else promptText
        compactPrompt = self._compactPromptText(promptText)
        compactPlanter = self._compactPromptText(planter)
        if not compactPrompt:
            return False
        if not compactPlanter:
            return (self._findNearWord(compactPrompt, "harvest") is not None
                    and self._findNearWord(compactPrompt, "planter") is not None)
        target = compactPlanter if "planter" in compactPlanter else f"{compactPlanter}planter"
        harvest = self._findNearWord(compactPrompt, "harvest")
        if not harvest:
            return False
        remainder = compactPrompt[harvest[1]:]
        if remainder.startswith("the"):
            remainder = remainder[3:]
        #words can sit between the verb and the name ("Harvest the Plastic Planter"), but the
        #name must start there: an extra leading letter would turn "sticker" into "ticket"
        position = remainder.find(target)
        if position >= 0:
            prefix = remainder[:position]
            if prefix in ("", "the", "your", "a", "an") or prefix.lstrip("x").isdigit():
                return True
        #1x OCR can drop or add one character: allow one length either side, but always keep the
        #same first letter so a shifted window can't turn another planter's name into this one
        allowed = 1 - (1 / len(target))
        for length in (len(target) - 1, len(target), len(target) + 1):
            candidate = remainder[:length]
            if len(candidate) != length or candidate[0] != target[0]:
                continue
            if (SequenceMatcher(None, candidate, target).ratio() >= allowed
                    and not self._ambiguousWithAnotherPlanter(candidate, target)):
                return True
        return False

    def isBesideEImage(self, name, screen=None):
        try:
            uiScale = float(getattr(self.robloxWindow, "uiScale", 1.0) or 1.0)
        except (TypeError, ValueError):
            uiScale = 1.0
        if not math.isfinite(uiScale) or uiScale <= 0:
            uiScale = 1.0
        if screen is None:
            x, y, w, h = self._besideEPromptRect()
            if uiScale == 1.0:
                template = self.adjustImage("./images/menu", name)
                return locateTransparentImageOnScreen(template, x, y, w, h, 0.75)
            screen = mssScreenshotNP(x, y, w, h)
        elif uiScale == 1.0:
            template = self.adjustImage("./images/menu", name)
            return locateTransparentImage(template, screen, 0.75)

        template = adjustImage("./images/menu", name, self.robloxWindow.display_type, scale=uiScale)
        match = locateTransparentImage(template, screen, 0.75)
        if match is not None:
            return match
        # Fall back to 1x if Windows scale changed without restarting Roblox or a DPI override is active.
        return locateTransparentImage(self.adjustImage("./images/menu", name), screen, 0.75)

    def isMakeHoneyPrompt(self, log=False):
        if self.isBesideEImage("makehoney"):
            return True
        text = self.getTextBesideE()
        if log: terminal.debug(f"output text: {text}")
        return "make" in text and "honey" in text

    def _clickYesByColor(self, screen, detectOnly=False, clickOnce=False, handIn=False, questionScreen=None):
        """
        Fallback for Yes/No dialogs: click the green Yes button by color.
        Yes is always the left green button; No is red on the right.
        """
        x = self.robloxWindow.mx + self.robloxWindow.mw // 2 - 270
        y = self.robloxWindow.my + self.robloxWindow.mh // 2 - 60
        hsv = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
        # BSS Yes button greens (covers both bright and darker confirmation shades)
        mask = cv2.inRange(hsv, (35, 60, 35), (95, 255, 255))
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        minArea = 800 * (self.robloxWindow.multi ** 2)
        candidates = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < minArea:
                continue
            bx, by, bw, bh = cv2.boundingRect(contour)
            # Button-like aspect: wider than tall
            if bw < bh:
                continue
            candidates.append((bx, by, bw, bh, area))
        if not candidates:
            return False
        # Prefer the leftmost green button (Yes), ignoring any larger background greens
        candidates.sort(key=lambda c: (c[0], -c[4]))
        bx, by, bw, bh, _ = candidates[0]
        # Must sit on the left half of the captured dialog region (Yes is always left of No)
        if (bx + bw // 2) > screen.shape[1] // 2:
            return False
        if detectOnly:
            return True
        return self._clickYesAt(
            x + (bx + bw // 2) // self.robloxWindow.multi,
            y + (by + bh // 2) // self.robloxWindow.multi,
            clickOnce,
            handIn=handIn,
            questionScreen=questionScreen,
        )

    def _clickYesAt(self, x, y, clickOnce=False, nudge=(2, 2), handIn=False, questionScreen=None):
        # handIn: the player allows it and the quest visit itself is answering its own box
        # None, not False: the button is there and was left alone, which callers must not read as "no box"
        if not handIn and self._isQuestHandInBox(screen=questionScreen):
            return None
        # Standalone commands have no run to stop, so only honor stop during a macro run
        if self.run is not None and is_stopped():
            return False
        mouse.moveTo(x, y)
        time.sleep(0.2)
        if self.run is not None and is_stopped():
            return False
        mouse.moveBy(*nudge)
        time.sleep(0.1)
        # A timer can click Yes while a quest visit is under way on another thread
        if not handIn and getattr(self, "talkingToQuestGiver", False):
            return None
        if self.run is not None and is_stopped():
            return False
        for _ in range(1 if clickOnce else 2):
            if self.run is not None and is_stopped():
                return False
            mouse.click()
        return True

    #click the yes popup
    #if detect is set to true, the macro will check if the yes button is there
    #if detectOnly is set to true, the macro will not click
    #returns None when Yes is showing but was not pressed, since it might hand in the player's items
    def clickYes(self, detect = False, detectOnly = False, clickOnce=False):
        yesImg = self.adjustImage("./images/menu", "yes")
        multi = self.robloxWindow.multi
        x = self.robloxWindow.mx+self.robloxWindow.mw//2-270
        y = self.robloxWindow.my+self.robloxWindow.mh//2-60
        if not detectOnly:
            time.sleep(0.4)
        if self.run is not None and is_stopped():
            return False
        threshold = 0
        if detect or detectOnly: threshold = 0.75
        question_screen = None
        if detectOnly:
            button_raw = mssScreenshotNP(x, y, 580, 265)
        else:
            # Capture the question above the buttons in the same frame so _readYesBox doesn't recapture.
            raw_screen = mssScreenshotNP(x, self.robloxWindow.my + self.robloxWindow.mh // 2 - 180, 580, 385)
            top_crop = int(120 * multi)
            left_crop = int(70 * multi)
            right_crop = int(470 * multi)
            expected_h = int(385 * multi)
            expected_w = int(580 * multi)
            if (
                raw_screen is not None
                and raw_screen.ndim >= 2
                and raw_screen.shape[0] >= expected_h
                and raw_screen.shape[1] >= expected_w
            ):
                button_raw = raw_screen[top_crop:]
                question_screen = raw_screen[:, left_crop:right_crop]
            elif raw_screen is not None:
                button_raw = mssScreenshotNP(x, y, 580, 265)
            else:
                button_raw = None
        bgr_screen = cv2.cvtColor(button_raw, cv2.COLOR_BGRA2BGR) if (button_raw is not None and button_raw.ndim == 3 and button_raw.shape[2] == 4) else button_raw
        res = locateImageInScreen(yesImg, bgr_screen, threshold) if bgr_screen is not None else None
        # Template match can land on the No button under some Retina/scale mismatches.
        # Yes is always left of center in this search region — reject right-side hits.
        matchOk = False
        bestX = bestY = None
        if res is not None:
            bestX, bestY = [v // multi for v in res[1]]
            if bestX <= 580 // 2:
                matchOk = True
        if not matchOk:
            return self._clickYesByColor(
                detectOnly=detectOnly,
                clickOnce=clickOnce,
                screen=bgr_screen,
                questionScreen=question_screen,
            )
        if detectOnly: return True
        # Nudge into the Yes button body (template is only the "Y") without reaching No
        return self._clickYesAt(bestX+x, bestY+y, clickOnce, nudge=(15, 5), questionScreen=question_screen)

    def _readYesBox(self, screen=None):
        """The text of a Yes/No box in lower case, or "" when it can't be read."""
        # Tall enough for the question above the buttons, and narrow enough to leave out the quest log beside it
        # One missed read must not look like a missing box, which can switch a collectible off
        for attempt in range(3):
            try:
                if attempt == 0 and screen is not None:
                    shot = screen
                else:
                    shot = mssScreenshotNP(self.robloxWindow.mx + self.robloxWindow.mw // 2 - 200,
                                           self.robloxWindow.my + self.robloxWindow.mh // 2 - 180, 400, 385)
                if shot.ndim == 3 and shot.shape[2] == 4:
                    rgb = cv2.cvtColor(shot, cv2.COLOR_BGRA2RGB)
                elif shot.ndim == 3 and shot.shape[2] == 3:
                    rgb = cv2.cvtColor(shot, cv2.COLOR_BGR2RGB)
                else:
                    rgb = shot
                image = Image.fromarray(rgb)
                text = " ".join(line[1][0] for line in ocr.ocrRead(image)).lower().strip()
            except InterruptRequested:
                raise
            except Exception:
                text = ""
            if text:
                return text
            time.sleep(0.3)
        return ""

    def _isQuestHandInBox(self, screen=None):
        """Whether Yes would hand the player's stickers or items to a quest giver. True when it can't be told."""
        if getattr(self, "talkingToQuestGiver", False):
            return True
        text = self._readYesBox(screen=screen)
        # Single words, so line order does not matter. A box that reads as nothing is not safe either.
        # Any part of "<bear> will take these ... to complete the quest" is enough, as a read can miss lines
        if not text or any(word in text for word in ("quest", "complete", "will take", "take these")):
            return True
        # A bear's name alone counts too, except in Sticker Stack's "Add <name> Sticker?", as some names have Bear in them
        return "bear" in text and not ("add " in text and any(word in text for word in ("sticker", "skin", "voucher")))

    def acceptHandIn(self, questGiver):
        """Press Yes on this giver's own "will take these ... to complete the quest" box, and nothing else."""
        # A giver's ordinary dialogue says "quest" too, and only a Yes/No box has a No
        if not self._noButton():
            return False
        multi = self.robloxWindow.multi
        name = questGiver.replace(" ", "")
        for _ in range(3):
            # The question is read from the same frame the button is taken from
            shot = mssScreenshotNP(self.robloxWindow.mx + self.robloxWindow.mw // 2 - 270,
                                   self.robloxWindow.my + self.robloxWindow.mh // 2 - 180, 580, 385)
            frame = cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR)
            try:
                image = Image.fromarray(cv2.cvtColor(frame[:, 70 * multi:470 * multi], cv2.COLOR_BGR2RGB))
                lines = sorted(ocr.ocrRead(image), key=lambda line: (line[0][0][1], line[0][0][0]))
                text = re.sub("[^a-z]", "", "".join(line[1][0] for line in lines).lower())
            except InterruptRequested:
                raise
            except Exception:
                text = ""
            if f"{name}willtake" in text and "tocompletethequest" in text:
                if not self._clickYesByColor(frame[120 * multi:], clickOnce=True, handIn=True):
                    return False
                time.sleep(0.7)
                # Only the colour says that was Yes, so a box still up means it wasn't
                return not self._noButton()
            time.sleep(0.3)
        return False

    def _noButton(self):
        """Screen position of the red No of a Yes/No box, or None when no box is showing."""
        noImg = self.adjustImage("./images/menu", "no")
        x = self.robloxWindow.mx + self.robloxWindow.mw/2-300
        y = int(self.robloxWindow.my + self.robloxWindow.mh*0.35)
        res = locateImageOnScreen(noImg, x, y, 650, max(1, int(self.robloxWindow.mh*0.45)), 0.8, prescreen=True)
        if not res:
            return None
        x2, y2 = [j//self.robloxWindow.multi for j in res[1]]
        return x+x2, y+y2

    def _clickNoAt(self, position):
        mouse.moveTo(*position)
        time.sleep(0.08)
        mouse.moveBy(1,1)
        time.sleep(0.1)
        if is_stopped():
            return False
        mouse.click()
        return True

    def clickNo(self):
        """Click the red No of a Yes/No box, which never spends anything. False when no No is on screen."""
        position = self._noButton()
        if not position:
            return False
        return self._clickNoAt(position)

    def _okButton(self):
        """Screen position of the green OK of a message such as "The trade was canceled", or None when there is none.
        Resetting doesn't close it. It is a blue box with a darker panel for the text and one button in the middle below that."""
        window, multi = self.robloxWindow, self.robloxWindow.multi
        x = window.mx + window.mw // 2 - 300
        y = int(window.my + window.mh * 0.35)
        screen = captureRegionBGR(x, y, 600, max(1, int(window.mh * 0.45)))
        hsv = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
        # All contours, as the box can have grass all around it
        buttons, _ = cv2.findContours(cv2.inRange(hsv, (45, 110, 70), (80, 255, 200)), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for button in buttons:
            left, top, width, height = cv2.boundingRect(button)
            right, bottom = left + width, top + height
            if height < 20 * multi or not 2 * height < width < 6 * height or cv2.contourArea(button) < 0.85 * width * height:
                continue
            if abs((left + right) / 2 - 300 * multi) > 10 * multi: # Yes and No are beside the middle
                continue
            gap, side = height // 8, width // 3
            if top < height or left < side + gap:
                continue
            frame = cv2.inRange(hsv[top + gap:bottom - gap], (100, 130, 215), (118, 255, 255))
            panel = cv2.inRange(hsv[top - height:top - height // 2, left:right], (100, 120, 110), (118, 255, 205))
            if (frame[:, left - gap - side:left - gap].mean() < 240 or frame[:, right + gap:right + gap + side].mean() < 240
                    or panel.mean() < 150): # the text can reach into the panel's part
                continue
            # Two letters on their own are sometimes not read at all, but a longer word is, and then it is some other button
            try:
                lines = ocr.ocrRead(Image.fromarray(cv2.cvtColor(screen[top:bottom, left:right], cv2.COLOR_BGR2RGB)))
            except InterruptRequested:
                raise
            except Exception:
                lines = []
            if len("".join(line[1][0] for line in lines).replace(" ", "")) <= 2:
                return x + (left + right) // 2 // multi, y + (top + bottom) // 2 // multi
        return None

    def clickOK(self):
        """Close a message that only has an OK button. False when there is none."""
        position = self._okButton()
        if not position:
            return False
        self.logger.webhook("", "Closing a message with an OK button", "orange", "screen")
        return self._clickNoAt(position)

    def clearBlockingPopups(self):
        """Answer No to a Yes/No box nothing asked for, so the next task isn't stuck behind it.
        Only runs where no task is waiting on an answer, so never while the macro means to click Yes."""
        self.clickOK()
        position = self._noButton()
        if not position:
            return
        if not self.clickYes(detectOnly=True):
            return
        if "clickNo" in self.__dict__ or type(self).clickNo is not ScreenMixin.clickNo:
            clicked = self.clickNo()
        else:
            clicked = self._clickNoAt(position)
        if clicked:
            self.logger.webhook("", "Answered No to a Yes/No box nothing asked for", "orange", "screen")

    def blueTextScreen(self):
        """Screenshot the blue text area once, to check several messages against the same frame."""
        return captureRegionBGR(*self._blueTextRegion())

    def _blueTextRegion(self):
        w = self.robloxWindow
        return w.mx+(w.mw*3/4), w.my+(w.mh*3/5), w.mw/4, w.mh-w.mh*3/5

    def blueTextImageSearch(self, text, threshold=0.7, screen=None):
        target = self.adjustImage("./images/blue", text)
        if text == "died":
            return self._findDeathMessage(target, threshold, self.blueTextScreen() if screen is None else screen)
        if screen is None:
            return locateImageOnScreen(target, *self._blueTextRegion(), threshold)
        return locateImageInScreen(target, screen, threshold)

    def _findDeathMessage(self, target, threshold, screen):
        """The picture is a yellow face and "You die", so other lines that start with a yellow face come close to it, such as
        "Bumble Bee is out of energy! It's going to sleep." The matched line is read too, and skipped when it says
        something else. One that can't be read counts as a death."""
        for _ in range(12):  # more messages than the feed can hold at once
            match = locateImageInScreen(target, screen, threshold, return_scale=True)
            if not match:
                return None
            score, (x, y), scale = match
            if score >= 0.85:  # a real one scores about 0.9 until it fades, the others up to about 0.75
                return score, (x, y)
            height, width = (round(size * scale) for size in target.shape[:2])
            line = slice(max(0, y - height // 4), y + height * 5 // 4)
            try:
                # from the first letter on, without the face
                read = ocr.ocrRead(Image.fromarray(screen[line, x + width // 4:].copy()), bgr=True)
                text = self.convertCyrillic("".join(item[1][0] for item in read)).lower()
            except InterruptRequested:
                raise
            except Exception as error:
                terminal.warn(f"Could not read a message that looks like a death, so it counts as one: {error}")
                return score, (x, y)
            text = "".join(filter(str.isalpha, text))
            if (len(text) < 4 or "died" in text or text.startswith("youd")
                    or SequenceMatcher(None, "youdied", text[:7]).ratio() >= 0.6):
                terminal.info(f'Death message (match {score:.2f}): "{text}"')
                return score, (x, y)
            screen = screen.copy()
            screen[y:y + height] = 0  # look for the next message
        return None

    def gummyBeeWantsGumdrops(self):
        """Whether the mint "The Gummy Bee wants Gumdrops" bar is showing, which the game shows when the character touches Gummy Bee.
        It stays for about 4 seconds, so it doesn't prove the character is still there."""
        image = np.asarray(mssScreenshotNP(*(int(x) for x in self._blueTextRegion()))).astype(np.int16)
        blue, green, red = image[..., 0], image[..., 1], image[..., 2]
        mint = (green >= 200) & (red <= 140) & (blue >= 110) & (blue <= 210) & (green - blue >= 50)
        # The game draws the bar about 340 pixels wide whatever the window size, or twice that on a Retina screen.
        # Only the few rows above its text have no gaps, so find its sides from those.
        height, width = mint.shape
        line = min(int(250 * self.robloxWindow.multi), width * 3 // 4)
        solid = cv2.erode(mint.astype(np.uint8), np.ones((1, line), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        columns = np.flatnonzero(solid.any(axis=0))
        if not len(columns):
            return False
        sides = slice(max(0, columns[0] - line // 2), columns[-1] + line // 2)
        rows = np.flatnonzero(mint[:, sides].mean(axis=1) >= 0.5)
        for block in np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1):
            if len(block) < 3 or len(block) > height // 6:
                continue # a stray line, or something bigger than a message
            bar = image[block[0]:block[-1] + 1, sides, :3]
            if (bar.max(axis=2) < 80).mean() > 0.03: # black text
                return True
        return False

    def touchingGummyBee(self, timeout=0.8):
        """Wait for the Gummy Bee message, which can take a moment while the character is still landing."""
        end = time.monotonic() + timeout
        while not is_stopped():
            if self.gummyBeeWantsGumdrops():
                return True
            if time.monotonic() >= end:
                break
            time.sleep(0.05)
        if is_stopped():
            return False
        text = self.readBlueText() # in case this screen shows the bar in another colour
        return "gummy" in text and "wants" in text and "gumdrop" in text

    #returns the coordinates of the keep old text
    def keepOldCheck(self):
        noImg = self.adjustImage("./images/menu", "keep") #yes/no popup
        x = self.robloxWindow.mx + self.robloxWindow.mw/2-300
        y = self.robloxWindow.my
        res = locateImageOnScreen(noImg, x, y, 650, self.robloxWindow.mh, 0.8, prescreen=True)
        if res:
            ix, iy = [j//self.robloxWindow.multi for j in res[1]]
            return x+ix+5, y+iy+5

    #convert bss' cooldown text into seconds
    #brackets: account for brackets in the text, where the cooldown value is between said brackets
    def cdTextToSecs(self, rawText, brackets, defaultTime=0):
        if brackets:
            closePos = rawText.rfind(")")
            #get cooldown if close bracket is present or not
            if closePos >= 0:
                cooldownRaw = rawText[rawText.rfind("(")+1:closePos]
            elif "(" in rawText:
                cooldownRaw = rawText.split("(")[1]
            else:
                cooldownRaw = rawText
        else:
            cooldownRaw = rawText
        #clean it up, extract only valid characters
        cooldownRaw = ''.join([x for x in cooldownRaw if x.isdigit() or x == ":" or x == "s"])
        cooldownSeconds = None

        def extractNumFromText(text):
            return ''.join(filter(str.isdigit, text))
        
        #convert time to seconds
        validTime = True
        if ":" in cooldownRaw:
            times = cooldownRaw.split(":")
            cooldownSeconds = 0
            for i,e in enumerate(times[::-1]):
                num = extractNumFromText(e)
                if not num:
                    validTime = False
                    break
                cooldownSeconds += int(num) * 60**i

        elif cooldownRaw.count("s") == 1: #only seconds
            num = extractNumFromText(cooldownRaw)
            if not num:
                validTime = False
            cooldownSeconds = int(num) if num else None
        else:
            validTime = False
        
        if not validTime or (defaultTime and cooldownSeconds > defaultTime):
            cooldownSeconds = defaultTime

        return cooldownSeconds
