import re
import cv2
import numpy as np
import modules.controls.mouse as mouse
import modules.screen.ocr as ocr
from modules.controls.sleep import is_stopped, pause_aware_time as time, sleep
from modules.misc.badgeData import FIELD_BADGES, get_badge
from modules.macro.inventory import uncheckGridView
from modules.misc.imageManipulation import average_hash
from PIL import Image
from modules.screen.screenshot import mssScreenshotNP, mssScreenshotPillowRGBA

BADGE_TIERS = ("grandmaster", "hotshot", "master", "junior", "cadet", "ace")
BADGE_TITLE_NAMES = frozenset(name.lower() for name in FIELD_BADGES.values()) | {
    "goo", "honey", "quest", "battle", "ability", "playtime", "sticker stack", "hive combo",
}

CLAIM_TEXT = re.compile(r"complete|\bcollect\b")


def _readBadgeText(image, multi):
    """OCR part of the badge list. Vision's fast mode misreads the small text at its normal size
    ("Grandmast4r") and drops "Ace", so enlarge it there and scale the boxes back."""
    scale = 3 / multi if ocr.visionLevel == "fast" else 1
    if scale <= 1:
        return ocr.ocrRead(image)
    enlarged = image.resize((int(image.width * scale), int(image.height * scale)), Image.LANCZOS)
    return [([[value / scale for value in point] for point in bbox] if len(bbox) >= 4 else bbox, line)
            for bbox, line in ocr.ocrRead(enlarged)]


def _tierIn(text):
    """The tier named in lowercase text. OCR can garble the end of "grandmaster" or split it into "grand master"."""
    if "grandmast" in text.replace(" ", ""):
        return "grandmaster"
    return next((name for name in BADGE_TIERS if name in text), None)


def _titleCandidates(ocrBoxes):
    """Yield (text, y) for each OCR box, joined with the boxes to its right on the same row.
    The badge name and its tier can be separate labels, so OCR returns them as separate boxes."""
    boxes = []
    for bbox, (text, _conf) in ocrBoxes:
        # ocrRead returns [[[""], ["", 0]]] when the OCR engine fails, which has no box points
        if len(bbox) < 4:
            continue
        xs, ys = [point[0] for point in bbox], [point[1] for point in bbox]
        boxes.append((min(xs), min(ys), max(ys), text))
    boxes.sort(key=lambda box: box[0])
    for i, (_x, top, bottom, text) in enumerate(boxes):
        row = [text]
        for _x2, top2, bottom2, text2 in boxes[i + 1:]:
            if abs((top + bottom) - (top2 + bottom2)) / 2 < min(bottom - top, bottom2 - top2) / 2:
                row.append(text2)
        yield " ".join(row), int(top)


class BadgeMixin:
    """The badge menu is the 4th top icon (inventory, quests, stickers, badges)."""

    def toggleBadge(self):
        mouse.moveTo(self.robloxWindow.mx+180, self.robloxWindow.my+113)
        time.sleep(0.1)
        mouse.moveBy(0, 3)
        time.sleep(0.1)
        mouse.click()
        # Shares the quest menu's open flag: closeQuestMenu closes whichever panel is up.
        self.questMenuOpen = not self.questMenuOpen
        self.questMenuStep = None
        self.questGiverSteps = {}
        time.sleep(0.3)
        if self.questMenuOpen:
            uncheckGridView(self.robloxWindow)
        mouse.moveTo(self.robloxWindow.mx+312, self.robloxWindow.my+200)
        mouse.click()

    def captureBadgeWatchScreen(self):
        """Capture the visible badge list without scrolling or toggling its UI."""
        return mssScreenshotPillowRGBA(
            self.robloxWindow.mx,
            self.robloxWindow.my + 150,
            300,
            max(1, self.robloxWindow.mh - 150),
        )

    def _badgeStripHash(self):
        strip = mssScreenshotNP(self.robloxWindow.mx, self.robloxWindow.my + 150, 300, min(100, self.robloxWindow.mh - 150))
        return average_hash(Image.fromarray(cv2.cvtColor(strip, cv2.COLOR_BGRA2GRAY)))

    def _scrollBadgeMenu(self, direction, maxSteps=200, delay=0.06):
        """Scroll until the list stops moving. Yields after every notch."""
        prevHash = None
        for _ in range(maxSteps):
            if is_stopped():
                return
            if direction == "top":
                mouse.scroll(100)
            else:
                mouse.scroll(-1, True)
            time.sleep(delay)
            currentHash = self._badgeStripHash()
            if prevHash is not None and prevHash == currentHash:
                return
            prevHash = currentHash
            yield True

    def _parseBadgeStatus(self, text, titleText=None):
        """Return (status, tier) from the OCR text under a badge title."""
        lowered = self.convertCyrillic((text or "").lower())
        titleLowered = self.convertCyrillic((titleText or "").lower())
        # The current title owns the tier. Reading it from the whole section can
        # pick up the next badge's title when OCR drops that row's "Badge" word.
        tier = _tierIn(titleLowered) or _tierIn(lowered)
        # A finished Grandmaster badge shows its total. Clicking it only toggles the badge over the player's head.
        if tier == "grandmaster" and "complete" in lowered and "total" in lowered:
            return "done", tier
        # A finished tier's bar reads Collect in the redesigned menu and Complete! in the old one.
        # The old menu's Grandmaster stays Complete! after the claim.
        if CLAIM_TEXT.search(lowered):
            return "claimable", tier
        return "incomplete", tier

    def findBadge(self, badgeName, badgeScreens=None, keepBadgeMenuOpen=False, logDetection=True):
        """
        Find a badge in the badge menu.
        Returns {status: incomplete|claimable|done|not_found, tier, click_x, click_y, display_name}.
        badgeScreens reuses captured screens instead of opening and scrolling the menu.
        """
        entry = get_badge(badgeName)
        displayName = entry["display_name"] if entry else str(badgeName).replace("_", " ").title()
        searchName = displayName.lower()
        multi = self.robloxWindow.multi

        def matchTitle(screen):
            best = None
            titleYs = []
            rawBoxes = _readBadgeText(screen, multi)
            for text, yPos in _titleCandidates(rawBoxes):
                line = self.convertCyrillic(text.lower().strip())
                # "Badge Bonus: Honey At Hive" is the row's description, not the Honey badge.
                if not line or "bonus" in line:
                    continue
                tier = _tierIn(line)
                titleName = next((name for name in BADGE_TITLE_NAMES if line.startswith(name)), None)
                isTitle = titleName is not None and ("badge" in line or tier is not None or line == titleName)
                # A row title carries a badge name plus either the word "Badge"
                # or a tier, or is just the name when OCR drops a short tier like
                # "Ace". This keeps body text and wrapped lines from ending the
                # current row early, while unranked titles and titles where OCR
                # drops "Badge" still count.
                if isTitle:
                    titleYs.append(yPos)
                if searchName in line and (("badge" in line) or isTitle):
                    if best is None or yPos < best[1]:
                        best = (line, yPos)
            if best is None:
                return None
            # The next badge title starts the next row; keep it out of this row's OCR and green-bar scan.
            nextTitleY = min((y for y in titleYs if y > best[1] + int(30 * multi)), default=None)
            return best + (nextTitleY, rawBoxes)

        def readSection(screen, titleY, nextTitleY=None, titleText=None, rawBoxes=None):
            bottom = titleY + int(160 * multi)
            if nextTitleY is not None:
                bottom = min(bottom, nextTitleY)
            sectionBottom = min(screen.height, bottom)
            section = screen.crop((0, titleY, screen.width, sectionBottom))
            if rawBoxes is None:
                sectionBoxes = _readBadgeText(section, multi)
            else:
                sectionBoxes = []
                for bbox, line in rawBoxes:
                    if len(bbox) < 4:
                        continue
                    ys = [point[1] for point in bbox]
                    centerY = (min(ys) + max(ys)) / 2
                    if titleY <= centerY < sectionBottom:
                        adjusted = [[point[0], point[1] - titleY] for point in bbox]
                        sectionBoxes.append((adjusted, line))
            boxes = [(bbox, self.convertCyrillic(t.lower().strip())) for bbox, (t, _c) in sectionBoxes]
            text = " ".join(line for _, line in boxes)
            status, tier = self._parseBadgeStatus(text, titleText)
            # Click the Collect or Complete! text to claim. The bar is green, and so can be the badge's icon and tier,
            # so the centre of the green area is only a fallback.
            # Both coordinates are screenshot pixels, like click_x/click_y in the returned dict.
            clickX, clickY = int(150 * multi), titleY + int(90 * multi)
            rgb = np.array(section.convert("RGB")).astype(int)
            green = (rgb[:, :, 1] > 140) & (rgb[:, :, 1] > rgb[:, :, 0] + 30) & (rgb[:, :, 1] > rgb[:, :, 2] + 30)
            completeBox = next((bbox for bbox, line in boxes if CLAIM_TEXT.search(line) and len(bbox) >= 4), None)
            if completeBox is not None:
                clickX = int(sum(point[0] for point in completeBox) / len(completeBox))
                clickY = titleY + int(sum(point[1] for point in completeBox) / len(completeBox))
            elif green.sum() > 80:
                rows, cols = np.where(green)
                clickX, clickY = int(cols.mean()), titleY + int(rows.mean())
            return status, tier, clickX, clickY

        def readResult(screen, match):
            status, tier, clickX, clickY = readSection(screen, match[1], match[2], match[0], match[3])
            if logDetection:
                imgPath = "latest-badge.png"
                screen.crop((0, max(0, match[1] - 10), screen.width, min(screen.height, match[1] + int(180 * multi)))).convert("RGB").save(imgPath)
                self.logger.webhook("Badge", f"{displayName}: {status}" + (f" ({tier})" if tier else ""),
                                    "dark brown", imagePath=imgPath, route_category="badges")
            return {"status": status, "tier": tier, "click_x": clickX, "click_y": clickY, "display_name": displayName}

        manageUi = badgeScreens is None
        if manageUi:
            self.toggleInventory("close")
            if is_stopped():
                return None
            self.toggleBadge()
            for _ in self._scrollBadgeMenu("top", delay=0.08):
                pass
            sleep(0.4)

        result = None
        screens = iter(badgeScreens) if badgeScreens is not None else None
        scroller = None
        while result is None and not is_stopped():
            if screens is not None:
                screen = next(screens, None)
            else:
                screen = self.captureBadgeWatchScreen()
            if screen is None:
                break
            match = matchTitle(screen)
            # A title at the bottom edge hides its tier and progress bar, so keep scrolling until the whole badge shows.
            # The list ends 90 points above the bottom of the window.
            cutOff = bool(match) and screens is None and match[1] + int(200 * multi) > screen.height
            if match and not cutOff:
                if screens is None:
                    # The list keeps sliding after the last scroll, so read where the badge stops.
                    sleep(0.4)
                    settled = self.captureBadgeWatchScreen()
                    settledMatch = matchTitle(settled)
                    if settledMatch:
                        screen, match = settled, settledMatch
                result = readResult(screen, match)
                break
            if screens is None:
                scroller = scroller or self._scrollBadgeMenu("bottom")
                if next(scroller, None) is None:
                    # End of the list: this is as much of the badge as can be shown.
                    if match:
                        result = readResult(screen, match)
                    break

        if result is None:
            result = {"status": "not_found", "tier": None, "click_x": 150, "click_y": 200, "display_name": displayName}
            # A stop mid-scroll ends the search early, which isn't a real "not found".
            if logDetection and not is_stopped():
                self.logger.webhook("Badge", f"{displayName}: not found", "orange", "screen", route_category="badges")

        if manageUi and not keepBadgeMenuOpen and not is_stopped():
            self.toggleBadge()
            self.moveMouseToDefault()
        return result

    def claimBadgeReward(self, badgeName, badgeInfo):
        """Click a claimable badge's green bar in the open menu, then return its refreshed state."""
        if badgeInfo.get("status") != "claimable":
            return badgeInfo
        multi = self.robloxWindow.multi
        info = badgeInfo
        for _ in range(2):
            # click_x/click_y are screenshot pixels, which are multi times larger than screen points on Retina.
            mouse.moveTo(self.robloxWindow.mx + int(info["click_x"] / multi), self.robloxWindow.my + 150 + int(info["click_y"] / multi))
            time.sleep(0.1)
            mouse.moveBy(0, 1)
            time.sleep(0.1)
            mouse.click()
            time.sleep(0.6)
            info = self.findBadge(badgeName, badgeScreens=[self.captureBadgeWatchScreen()], logDetection=False)
            # The old menu's Grandmaster stays Complete! after its claim.
            if info["status"] != "claimable" or info["tier"] != badgeInfo["tier"] or info["tier"] == "grandmaster":
                self.logger.webhook("Badge Claim", f"Claimed {badgeInfo['display_name']} reward", "light green", "screen", route_category="badges")
                return info
        self.logger.webhook("Badge Claim", f"Couldn't claim {badgeInfo['display_name']} reward", "orange", "screen", route_category="badges")
        return info
