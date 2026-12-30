import base64
import itertools
import sys
import time
import cv2
import numpy as np
from PIL import Image
from io import BytesIO
from modules import bitmap_matcher
from modules.screen.robloxWindow import RobloxWindowBounds
from modules.screen.screenshot import mssScreenshotPillowRGBA
from modules.reports.buffs import NATRO_BUFF_CHARACTER_TEMPLATES

class HasteCompensationRevamped():
    def __init__(self, robloxWindow: RobloxWindowBounds, baseMoveSpeed):
        self.robloxWindow = robloxWindow
        self.baseMoveSpeed = baseMoveSpeed

        self.countBitmaps = self._loadCountBitmaps()
        self.bearMorphs = []
        self.hasteBitmap = Image.new('RGBA', (10, 1), '#f0f0f0ff')
        self.melodyBitmap = Image.new('RGBA', (3, 2), '#2b2b2bff')
        #Natro's oil and super smoothie buff icons (one-pixel colour strips)
        self.oilBitmap = self._loadNatroBuffBitmap("iVBORw0KGgoAAAANSUhEUgAAABQAAAABBAMAAAAsvJMWAAAALVBMVEVKRDlNRjlXTTpgVDtwXjhzXzV5ZDaDaziefjutiT3Gm0LWp0XsuEv8xE/+xlCsCySdAAAAFklEQVR4AQELAPT/AO7bl1MQACRorO4cdQTqnFFEXAAAAABJRU5ErkJggg==")
        self.smoothieBitmap = self._loadNatroBuffBitmap("iVBORw0KGgoAAAANSUhEUgAAABgAAAABBAMAAAA2gHOYAAAAMFBMVEVKRDlKRTlYTjpjVjtvXjh1YDV2YTV5YzeNcjmkgzywiz3PokTotUr0vk36w0/+xlDRVtQJAAAAGElEQVR4AQENAPL/AP7JcxAAAAACRWir3x4xBISoIvpcAAAAAElFTkSuQmCC")

        if self.robloxWindow.isRetina:
            for i in range(6):
                self.bearMorphs.append(Image.open(f"./images/buffs/bearmorph{i+1}-retina.png").convert('RGBA'))

            self.hastePlus = Image.open("./images/buffs/haste+-retina.png").convert('RGBA')
        else:
            #base64 images taken directly from natro macro
            #https://github.com/NatroTeam/NatroMacro/blob/main/lib/Walk.ahk

            self.bearMorphs.append(bitmap_matcher.create_bitmap_from_base64("iVBORw0KGgoAAAANSUhEUgAAAAwAAAABBAMAAAAYxVIKAAAAD1BMVEUwLi1STEihfVWzpZbQvKTt7OCuAAAAEklEQVR4AQEHAPj/ACJDEAE0IgLvAM1oKEJeAAAAAElFTkSuQmCC"))
            self.bearMorphs.append(bitmap_matcher.create_bitmap_from_base64("iVBORw0KGgoAAAANSUhEUgAAAA4AAAABBAMAAAAcMII3AAAAFVBMVEUwLi1TTD9lbHNmbXN5enW5oXHQuYJDhTsuAAAAE0lEQVR4AQEIAPf/ACNGUQAVZDIFbwFmjB55HwAAAABJRU5ErkJggg=="))
            self.bearMorphs.append(bitmap_matcher.create_bitmap_from_base64("iVBORw0KGgoAAAANSUhEUgAAABAAAAABBAMAAAAlVzNsAAAAGFBMVEUwLi1VU1G9u7m/vLXAvbbPzcXg3dfq6OXkYMPeAAAAFElEQVR4AQEJAPb/AENWchABJ2U0CO4B3TmcTKkAAAAASUVORK5CYII="))
            self.bearMorphs.append(bitmap_matcher.create_bitmap_from_base64("iVBORw0KGgoAAAANSUhEUgAAAA4AAAABBAMAAAAcMII3AAAAElBMVEUwLi1JSUqOlZy0vMbY2dnc3NtuftTJAAAAE0lEQVR4AQEIAPf/AFVDIQASNFUFhQFVdZ1AegAAAABJRU5ErkJggg=="))
            self.bearMorphs.append(bitmap_matcher.create_bitmap_from_base64("iVBORw0KGgoAAAANSUhEUgAAAA4AAAABBAMAAAAcMII3AAAAFVBMVEUwLi1TTD+zjUy0jky8l1W5oXHevny+g95vAAAAE0lEQVR4AQEIAPf/ACNGUQAVZDIFbwFmjB55HwAAAABJRU5ErkJggg=="))
            self.bearMorphs.append(bitmap_matcher.create_bitmap_from_base64("iVBORw0KGgoAAAANSUhEUgAAABAAAAABBAMAAAAlVzNsAAAAJFBMVEVBNRlDNxtTRid8b0avoG69r22+sG7Qw4PRw4Te0Jbk153m2Z5VNHxxAAAAFElEQVR4AQEJAPb/AFVouTECSnZVDPsCv+2QpmwAAAAASUVORK5CYII="))

            self.hastePlus = Image.new('RGBA', (20, 1), '#eddb4cff')

        # On Windows a plain white line also matches hive art, pads and name tags far from the buffs,
        # so haste is recognised by the running figure on its icon instead.
        self.hasteFigure = None
        # elsewhere the white line is searched for, and the figure only rules out plain scenery
        self.runnerFigure = self._loadHasteFigure()
        self.windowsDigitTemplates = []
        self._lastSteadyHaste = 0
        self._lastSteadyIcons = 0
        self._lastSteadyTime = 0.0
        # Coconut Haste Surge lasts 2s and now uses the same buff icon as Haste, so a second
        # haste icon is the signal. Hold the +10 for the full surge even if that icon is missed.
        self._coconutHasteUntil = 0.0
        self._coconutHasteSeenAt = float("-inf")
        if sys.platform == "win32" and not self.robloxWindow.isRetina:
            self.hasteFigure = self.runnerFigure
            self.windowsDigitTemplates = self._loadWindowsDigitTemplates()

    def _loadWindowsDigitTemplates(self):
        kernel = np.ones((3, 3), np.uint8)
        templates = []
        for value in range(2, 11):
            alpha = np.asarray(
                Image.open(f"./images/buffs/counts/{value}.png").convert("RGBA"),
                dtype=np.float32,
            )[:, :, 3] / 255.0
            ys, xs = np.nonzero(alpha > 0.2)
            crop = alpha[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            padded = np.pad(crop, 4, mode="constant")
            scaled = cv2.resize(padded, (0, 0), fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            fgMask = (scaled >= 0.45).astype(np.uint8)
            ringMask = cv2.dilate(fgMask, kernel) & (1 - fgMask)
            bgMask = (scaled < 0.2).astype(np.uint8)
            fg = fgMask.astype(np.float32)
            ring = ringMask.astype(np.float32)
            bg = bgMask.astype(np.float32)
            templates.append((
                value,
                fg / fg.sum(),
                ring / ring.sum(),
                bg / bg.sum(),
            ))
        return templates

    def _loadHasteFigure(self):
        icon = np.asarray(Image.open("./images/buffs/haste-icon-windows.png").convert("RGB"), dtype=np.int16)
        figure = ((icon.max(axis=2) - icon.min(axis=2) <= 8) & (icon.mean(axis=2) < 185)).astype(np.uint8)
        kernel = np.ones((3, 3), np.uint8)
        body = cv2.erode(figure, kernel)
        surround = cv2.dilate(figure, kernel, iterations=3) & (1 - cv2.dilate(figure, kernel))
        for mask in (body, surround):
            mask[18:, 12:] = 0  # the stack count is drawn over the lower right
            mask[[0, -1], :] = 0
            mask[:, [0, -1]] = 0
        bodyY, bodyX = np.nonzero(body)
        return bodyY, bodyX, icon[bodyY, bodyX].mean(axis=1), np.nonzero(surround)

    def findHasteIcons(self, screen):
        """Left edges of the haste icons in the buff strip, left to right."""
        strip = np.asarray(screen, dtype=np.int16)[:, :, :3]
        bodyY, bodyX, shade, (surroundY, surroundX) = self.hasteFigure

        # the white time-left bar ends sharply at the bottom of the icon (rows 37-46 as the icon pops in)
        barBand = strip[37:48]
        white = np.zeros((barBand.shape[0], barBand.shape[1] + 1), np.int32)
        np.cumsum(np.abs(barBand - 240).max(axis=2) <= 2, axis=1, out=white[:, 1:])
        share = (white[:, 36:] - white[:, 2:-34]) / 34
        xs = np.nonzero((share[:-1] - share[1:]).max(axis=0) >= 0.5)[0]
        xs = xs[xs <= strip.shape[1] - 38]
        if not xs.size:
            return []

        tops = np.array([3, 4, 5])[:, None, None]
        columns = xs[None, :, None]
        pixels = strip[tops + bodyY, columns + bodyX]
        grey = pixels.mean(axis=3)
        neutral = np.ptp(pixels, axis=3) <= 14
        # the unfilled part of the icon is dimmed, which darkens the figure slightly
        dim = np.clip(np.median(grey - shade, axis=2, keepdims=True), -26, 8)
        bodyFit = (neutral & (np.abs(grey - shade - dim) <= 12)).mean(axis=2)
        level = np.median(grey, axis=2)[:, :, None, None]
        around = strip[tops + surroundY, columns + surroundX]
        outline = (np.abs(around - level).max(axis=3) > 18).mean(axis=2)
        # Melody can match just under half the body. Between 38 px slots, a dimmed runner
        # still matches about 69%, but partial silhouettes can reach 66%.
        onGrid = np.minimum(xs % 38, -xs % 38) <= 2
        minBodyFit = np.where(onGrid, 0.5, 0.67)
        score = np.where((bodyFit >= minBodyFit) & (outline >= 0.8), bodyFit + outline, 0).max(axis=0)

        icons = []
        for i in np.argsort(-score):
            if not score[i]:
                break
            if all(abs(int(xs[i]) - x) >= 20 for x in icons):
                icons.append(int(xs[i]))
        # A second icon means Coconut Haste Surge, so there they all have to be on a slot: parts of two
        # neighbouring buffs can pass for a runner between them.
        if len(icons) > 1:
            icons = [x for x in icons if min(x % 38, -x % 38) <= 2]
        return sorted(icons)

    def mayBeHaste(self, screen, lineX, lineY):
        """False only where the white line clearly isn't the haste icon's. Plain scenery has the line too,
        but its white runs on below where an icon ends, and there is no running figure near it."""
        scale = int(self.robloxWindow.multi)
        line = lineX // scale
        # an icon cut off by the edge of the screen shows too little of the figure to tell
        if line < 38 or (line + 38) * scale > screen.width:
            return True
        # an icon's white ends in an edge, at its bottom or at the figure. A wall behind the buffs only shades off,
        # and on a perfectly flat white an icon can't be told apart
        below = np.asarray(screen.crop((lineX, lineY, lineX + 10, 45 * scale)), dtype=np.int16)[:, :, :3]
        if not 0 < np.abs(np.diff(below, axis=0)).max(initial=0) <= 2:
            return True
        # the line is nearly always at the icon's left edge, which is quick to check, but it can be anywhere along
        # the icon, or just before it on a white background
        return (self._hasRunner(screen, np.arange(line - 4, line + 5))
                or self._hasRunner(screen, np.arange(line - 36, line + 40)))

    def _hasRunner(self, screen, lefts):
        """Whether the running figure fits an icon at any of the left edges, in points."""
        scale = int(self.robloxWindow.multi)
        bodyY, bodyX, shade, (surroundY, surroundX) = self.runnerFigure
        area = screen.crop((int(lefts[0]) * scale, 0, (int(lefts[-1]) + 38) * scale, 45 * scale))
        strip = np.asarray(area, dtype=np.int16)[::scale, ::scale, :3]

        tops = np.arange(2, 7)[:, None, None]
        columns = (lefts - lefts[0])[None, :, None]
        pixels = strip[tops + bodyY, columns + bodyX]
        grey = pixels.mean(axis=3)
        difference = grey - shade
        # the icon dims from the top as haste runs out, so each row of the figure has its own brightness
        rows, firsts = np.unique(bodyY, return_index=True)
        dim = np.empty_like(difference)
        level = np.empty(difference.shape[:2] + (len(rows),))
        for i, (start, end) in enumerate(zip(firsts, [*firsts[1:], len(bodyY)])):
            dim[:, :, start:end] = np.median(difference[:, :, start:end], axis=2, keepdims=True)
            level[:, :, i] = np.median(grey[:, :, start:end], axis=2)
        body = ((np.ptp(pixels, axis=3) <= 14) & (np.abs(difference - np.clip(dim, -60, 20)) <= 12)).mean(axis=2)
        nearestRow = np.abs(surroundY[:, None] - rows[None, :]).argmin(axis=1)
        around = strip[tops + surroundY, columns + surroundX]
        outline = (np.abs(around - level[:, :, nearestRow, None]).max(axis=3) > 18).mean(axis=2)
        # real icons score 0.29 or more, even popping in, and scenery 0.14 at most
        return bool(np.any((body >= 0.2) & (outline >= 0.5)))

    def _loadNatroBuffBitmap(self, encoded):
        bitmap = bitmap_matcher.create_bitmap_from_base64(encoded)
        if self.robloxWindow.isRetina:
            bitmap = bitmap.resize((bitmap.width * 2, bitmap.height * 2), Image.Resampling.NEAREST)
        return bitmap

    def _loadCountBitmaps(self):
        def digitMasks(suffix):
            return {
                value: np.asarray(Image.open(f"images/buffs/counts/{value}{suffix}.png").convert("L")) > 0
                for value in (0, *range(2, 10))
            }

        if self.robloxWindow.isRetina:
            return digitMasks("-retina")
        self.digitMasks = digitMasks("-standard")

        bitmaps = []
        for value in range(2, 11):
            templateDigit = 1 if value == 10 else value
            raw = base64.b64decode(NATRO_BUFF_CHARACTER_TEMPLATES[templateDigit])
            img = Image.open(BytesIO(raw)).convert("RGBA")
            bitmaps.append(img)
        return bitmaps

    def screenshotBuff(self):
        return mssScreenshotPillowRGBA(
            self.robloxWindow.mx, self.robloxWindow.my + self.robloxWindow.yOffset + 33,
            self.robloxWindow.mw, 48,
        )

    def readHasteCount(self, screen, hasteX):
        """Stack count on the haste icon whose left edge is hasteX. An icon without a number is one stack."""
        if self.robloxWindow.isRetina:
            return self.readRetinaCount(screen, hasteX)
        count = self.readStandardCount(screen, hasteX)
        if count != 1:
            return count
        # The game's old number font. These bitmaps are only parts of digits, so they also match inside the new ones.
        iconWidth = 38*self.robloxWindow.multi
        for i, img in enumerate(self.countBitmaps):
            found = bitmap_matcher.find_bitmap_cython(screen, img, x=hasteX, w=iconWidth, variance=0)
            if not found:
                continue
            count = i+2
            # A hive combo raises the cap to 12. The "10" bitmap is only its 1, which is also in 11 and 12.
            if count in (2, 10):
                tens = self.countBitmaps[-1]
                if count == 2:
                    if bitmap_matcher.find_bitmap_cython(screen, tens, x=hasteX, w=found[0]-hasteX, variance=0):
                        return 12
                else:
                    afterTens = found[0]+tens.width
                    if bitmap_matcher.find_bitmap_cython(screen, tens, x=afterTens, w=hasteX+iconWidth-afterTens, variance=0):
                        return 11
            return count
        return 1

    def readStandardCount(self, screen, hasteX):
        """The number is 12 pixels tall at the bottom of the icon, with a dark outline that parts it from the white icon."""
        tile = np.asarray(screen)[25:42, hasteX:hasteX + 38, :3]
        white = (tile.min(axis=2) >= 190).astype(np.uint8)
        #the x in front of the number is 9 tall
        return self._countFromDigits(self._findDigits(white, (11, 13), 10, 20), self.digitMasks, 4)

    def readRetinaCount(self, screen, hasteX):
        """The number is drawn in #f3f3f3, a shade the icon itself doesn't use."""
        tile = np.asarray(screen, dtype=np.int16)[:, hasteX:hasteX + 76, :3]
        white = (np.abs(tile - 243).max(axis=2) <= 1).astype(np.uint8)
        #the x in front of the number is lower
        return self._countFromDigits(self._findDigits(white, (20, 27), 22, 60), self.countBitmaps, 8)

    def readStackCount(self, screen, tileLeft, unmarked=None):
        """A buff's stack count from the digits on its tile, or None when they don't settle it.
        screen is the buff bar, and counts go up to 13. unmarked is returned for a tile with no number on it."""
        if self.robloxWindow.isRetina:
            tile = np.asarray(screen, dtype=np.int16)[:, tileLeft:tileLeft + 76, :3]
            white = (np.abs(tile - 243).max(axis=2) <= 1).astype(np.uint8)
            digits, masks, oneWidth, minArea = self._findDigits(white, (20, 27), 22, 60), self.countBitmaps, 8, 60
        else:
            tile = np.asarray(screen)[25:42, tileLeft:tileLeft + 38, :3]
            white = (tile.min(axis=2) >= 190).astype(np.uint8)
            digits, masks, oneWidth, minArea = self._findDigits(white, (11, 13), 10, 20), self.digitMasks, 4, 20
        # A far looser white than the digits are read with, so a number dimmed or blurred past reading
        # isn't taken for a tile without one.
        if not digits and unmarked is not None:
            scale = 2 if self.robloxWindow.isRetina else 1
            bottom = np.asarray(screen)[25 * scale:42 * scale, tileLeft:tileLeft + 38 * scale, :3].astype(np.int16)
            low = bottom.min(axis=2)
            if ((low >= 150) & (bottom.max(axis=2) - low <= 50)).sum() < minArea:
                return unmarked
        if len(digits) == 1:
            count = self._countFromDigits(digits, masks, oneWidth)
            # a digit that looks most like a 0 is the end of an x10 whose 1 was missed, not the next closest digit
            if count == 1 or (count != 8 and self._closestDigit(digits[0], masks) == 0):
                return None
            return count
        # two digits are 10 to 13, and there is no 1 or 3 to tell 13 apart, so only 10, 11 and 12 are settled here
        if len(digits) != 2 or digits[0].shape[1] > oneWidth:
            return None
        if digits[1].shape[1] <= oneWidth:
            return 11
        last = self._closestDigit(digits[1], masks)
        return 10 + last if last in (0, 2) else None

    def _findDigits(self, white, heights, maxWidth, minArea):
        """Masks of the digits in white, left to right."""
        count, labels, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=8)
        digits = []
        for i in range(1, count):
            x, y, w, h, area = stats[i]
            if heights[0] <= h <= heights[1] and w <= maxWidth and area >= minArea:
                digits.append((x, labels[y:y+h, x:x+w] == i))
        return [digit for _, digit in sorted(digits, key=lambda found: found[0])]

    def _countFromDigits(self, digits, masks, oneWidth):
        if not digits:
            return 1
        if len(digits) > 1:
            #a hive combo raises the cap from 10 to 12
            if digits[-1].shape[1] <= oneWidth:
                return 11
            return 12 if self._closestDigit(digits[-1], {value: masks[value] for value in (0, 2)}) == 2 else 10
        #only an 8 has two closed loops, and at normal size it can look closer to the 3
        background = (~np.pad(digits[0], 1)).astype(np.uint8)
        if cv2.connectedComponents(background, connectivity=4)[0] == 4: #the digit itself, around it, and its two loops
            return 8
        return self._closestDigit(digits[0], {value: mask for value, mask in masks.items() if value}) or 1

    def _closestDigit(self, digit, masks):
        """The same digit is drawn a little differently depending on where the icon is, so the closest one counts."""
        digit = np.pad(digit, 1)

        def difference(template):
            best = 1.0
            for top, left in itertools.product(range(3), repeat=2):
                shifted = np.pad(template, ((top, 0), (left, 0)))
                h, w = np.maximum(digit.shape, shifted.shape)
                a, b = (np.pad(d, ((0, h - d.shape[0]), (0, w - d.shape[1]))) for d in (digit, shifted))
                best = min(best, (a ^ b).sum() / (a | b).sum())
            return best

        differences = {value: difference(template) for value, template in masks.items()}
        closest = min(differences, key=differences.get)
        return closest if differences[closest] < 0.45 else None

    def readWindowsStackCount(self, screen, iconX):
        """Read the anti-aliased white-on-dark stack digit on a Windows buff tile."""
        strip = np.asarray(screen)[:, :, :3]
        h, w = strip.shape[:2]
        y0, y1 = 23, min(h, 44)
        x0, x1 = max(0, iconX + 21), min(w, iconX + 40)
        if y1 <= y0 or x1 <= x0:
            return 1

        roi = strip[y0:y1, x0:x1]
        white = ((roi.min(axis=2) >= 160) & (np.ptp(roi, axis=2) <= 45)).astype(np.float32)
        dark = (roi.max(axis=2) <= 135).astype(np.float32)

        bestCount = 1
        bestScore = float("-inf")
        for value, fg, ring, bg in self.windowsDigitTemplates:
            th, tw = fg.shape
            if roi.shape[0] < th or roi.shape[1] < tw:
                continue
            score = (
                cv2.matchTemplate(white, fg, cv2.TM_CCORR)
                + cv2.matchTemplate(dark, ring, cv2.TM_CCORR)
                - 0.6 * cv2.matchTemplate(white, ring, cv2.TM_CCORR)
                - 0.3 * cv2.matchTemplate(white, bg, cv2.TM_CCORR)
            )
            candidate = float(score.max())
            if candidate > bestScore:
                bestScore = candidate
                bestCount = value
        return bestCount if bestScore >= 1.15 else 1

    def isFadedMelody(self, screen, left):
        """Whether the icon at left is Melody with little time left. Its note is dimmed then, so the exact colour isn't there.
        The round head at the lower left of the note is still dark, with something lighter above it. Haste has neither there."""
        scale = max(1, int(self.robloxWindow.multi))
        tile = np.asarray(screen)[:, left:left + 38 * scale, :3].mean(axis=2)
        head = np.median(tile[33 * scale:36 * scale, 6 * scale:11 * scale])
        above = np.median(tile[21 * scale:25 * scale, 3 * scale:13 * scale])
        return bool(head <= 60 and above - head >= 25)

    #similar to natro's implementation for haste detection
    def getHaste(self):
        screen = self.screenshotBuff()
        haste = 0
        icons = self.findHasteIcons(screen) if self.hasteFigure is not None else []

        x = 0
        # white hives, walls and name tags just above and below the icons match too, so only search the icons' own rows
        scale = int(self.robloxWindow.multi)
        iconRows = screen.crop((0, 4 * scale, screen.width, 42 * scale))
        #locate haste. It shares the same color as melody
        for _ in range(3 if self.hasteFigure is None else 0):
            res = bitmap_matcher.find_bitmap_cython(iconRows, self.hasteBitmap, x=x, variance=0)
            if not res:
                break
            x = res[0]
            #can't find melody, so its haste
            if not (bitmap_matcher.find_bitmap_cython(screen, self.melodyBitmap, x=x+2, w=16*self.robloxWindow.multi, variance=2)
                    or self.isFadedMelody(screen, x)) and self.mayBeHaste(screen, x, res[1] + 4 * scale):
                icons.append(res[0])
            #skip this buff, whether it is melody or haste
            x+= 40*self.robloxWindow.multi

        #haste found, get count. Coconut Haste looks the same without a number and can come first
        for hasteX in icons:
            if self.hasteFigure is not None:
                count = self.readStandardCount(screen, hasteX)
                if count == 1:
                    count = self.readWindowsStackCount(screen, hasteX)
            else:
                count = self.readHasteCount(screen, hasteX)
            haste = max(haste, count)
        hasteIcons = len(icons)
        # Two haste icons means Coconut Haste Surge is up. Remember that before the brief
        # miss-hold below, which can restore an older icon count for stack reading only.
        seenCoconutHaste = hasteIcons >= 2

        if self.hasteFigure is not None:
            now = time.monotonic()
            if haste < self._lastSteadyHaste and now - self._lastSteadyTime < 0.3:
                haste = self._lastSteadyHaste
                # Remember the last icon count actually seen, so a later miss does not go back to an older count.
                self._lastSteadyIcons = hasteIcons or self._lastSteadyIcons
                hasteIcons = self._lastSteadyIcons
            else:
                self._lastSteadyHaste = haste
                self._lastSteadyIcons = hasteIcons
                self._lastSteadyTime = now
        
        #search for bear morphs
        bearmorphSpeed = 0
        # on Windows these one-row bitmaps also match scenery; the buff is only ever on the icons' bottom row
        bearArea = screen if self.hasteFigure is None else screen.crop((0, 41, screen.width, 42))
        for img in self.bearMorphs:
            if bitmap_matcher.find_bitmap_cython(bearArea, img, variance=30):
                bearmorphSpeed = 4
                break

        # Coconut Haste Surge adds +10 flat for 2s and uses the same icon as Haste. Hold the
        # bonus from its first detection, without restarting it on every speed poll. Speed isn't read
        # while standing still, so after a gap longer than a surge the icons belong to a new one.
        now = time.monotonic()
        if seenCoconutHaste and now - self._coconutHasteSeenAt > 2.0 and now >= self._coconutHasteUntil:
            self._coconutHasteUntil = now + 2.0
        self._coconutHasteSeenAt = now if seenCoconutHaste else float("-inf")
        coconutHasteSpeed = 10 if seenCoconutHaste or now < self._coconutHasteUntil else 0

        #search for haste+
        hastePlus = bool(bitmap_matcher.find_bitmap_cython(screen, self.hastePlus, variance=20 if self.robloxWindow.isRetina else 2))
        #haste+ doubles movespeed; it is not another 10 haste stacks
        speedMultiplier = 2 if hastePlus else 1

        #oil and super smoothie multiply movespeed on top of haste and bear morphs
        buffVariance = 20 if self.robloxWindow.isRetina else 4
        if bitmap_matcher.find_bitmap_cython(screen, self.oilBitmap, variance=buffVariance):
            speedMultiplier *= 1.2
        if bitmap_matcher.find_bitmap_cython(screen, self.smoothieBitmap, variance=buffVariance):
            speedMultiplier *= 1.25
            
        
        return (self.baseMoveSpeed + bearmorphSpeed + coconutHasteSpeed) * (1 + (0.1 * haste)) * speedMultiplier
