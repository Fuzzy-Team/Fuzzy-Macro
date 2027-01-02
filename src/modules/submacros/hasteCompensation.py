import base64
import itertools
import sys
import time
import cv2
import numpy as np
from PIL import Image
from functools import lru_cache
from io import BytesIO
from modules import bitmap_matcher
from modules.screen import windows_scale
from modules.screen.robloxWindow import RobloxWindowBounds
from modules.screen.screenshot import mssScreenshotPillowRGBA
from modules.reports.buffs import NATRO_BUFF_CHARACTER_TEMPLATES


def _halfSize(image):
    h, w = image.shape[:2]
    return cv2.resize(image[:h // 2 * 2, :w // 2 * 2], (w // 2, h // 2), interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=1)
def _scaledBearMorphs():
    return [_halfSize(np.asarray(Image.open(f"images/buffs/bearmorph{i}-retina.png").convert("RGB")))
            for i in range(1, 7)]


@lru_cache(maxsize=1)
def scaledDigits():
    return [np.asarray(Image.open(f"images/buffs/counts/{i}-retina.png").convert("L")) for i in range(10)]


@lru_cache(maxsize=1)
def _scaledCountTemplates():
    # Shrinking a capture blends the white digits with their dark outline. Match the two together,
    # ignoring the buff artwork beyond the outline. Each digit can start on either half of a pixel.
    digits = [image > 0 for image in scaledDigits()]
    glyphs = list(enumerate(digits[2:], 2))
    for value in range(10, 17):  # Hive combos can raise the Red Boost cap to 16
        first, last = digits[1], digits[value - 10]
        # The second 1 is narrower than a 0, leaving a wider gap. Too close and 11 fits inside 10.
        gaps = (5, 7, 9) if value == 11 else (3, 5, 7)
        for gap in gaps:
            pair = np.zeros((first.shape[0], first.shape[1] + gap + last.shape[1]), bool)
            pair[:, :first.shape[1]] = first
            pair[:last.shape[0], -last.shape[1]:] = last
            glyphs.append((value, pair))

    templates = []
    for value, glyph in glyphs:
        for dy, dx in itertools.product((0, 1), repeat=2):
            ink = np.pad(glyph, ((4 + dy, 4), (4 + dx, 4))).astype(np.float32)
            outline = _halfSize(cv2.dilate(ink, np.ones((5, 5), np.uint8)))
            mask = outline >= 0.6
            x, y, w, h = cv2.boundingRect(mask.astype(np.uint8))
            area = np.s_[y:y+h, x:x+w]
            weight = mask[area].astype(np.float32)
            weight /= weight.sum()
            grey = _halfSize(ink)[area] / np.maximum(outline[area], 1e-6)
            centered = grey - (grey * weight).sum()
            kernel = centered * weight / np.sqrt((centered ** 2 * weight).sum())
            templates.append((value, weight, kernel))
    return templates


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
        self.windowsDigitTemplates = []
        self._lastSteadyHaste = 0
        self._lastSteadyIcons = 0
        self._lastSteadyTime = 0.0
        self._scaledBearChecked = float("-inf")
        self._scaledBearSpeed = 0
        # Coconut Haste Surge lasts 2s and now uses the same buff icon as Haste, so a second
        # haste icon is the signal. Hold the +10 for the full surge even if that icon is missed.
        self._coconutHasteUntil = 0.0
        self._coconutHasteSeenAt = float("-inf")
        if sys.platform == "win32" and not self.robloxWindow.isRetina:
            self.hasteFigure = self._loadHasteFigure()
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
            fgNorm = fg / fg.sum()
            ringNorm = ring / ring.sum()
            bgNorm = bg / bg.sum()
            whiteKernel = (fgNorm - 0.6 * ringNorm - 0.3 * bgNorm).astype(np.float32)
            templates.append((
                value,
                fgNorm,
                ringNorm,
                bgNorm,
                whiteKernel,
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
        if windows_scale.current() > 1:
            return self.readScaledCount(screen, hasteX, maxCount=12)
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

    @staticmethod
    def _cropTile(screen, x0, y0, x1, y1, dtype=None):
        """Extract a clamped RGB slice [y0:y1, x0:x1] before converting a PIL screen to numpy."""
        if isinstance(screen, Image.Image):
            w, h = screen.size
            cx0 = min(w, max(0, int(x0)))
            cy0 = min(h, max(0, int(y0)))
            cx1 = w if x1 is None else min(w, max(cx0, int(x1)))
            cy1 = h if y1 is None else min(h, max(cy0, int(y1)))
            if cx1 <= cx0 or cy1 <= cy0:
                return np.empty((0, 0, 3), dtype=dtype or np.uint8)
            arr = np.asarray(screen.crop((cx0, cy0, cx1, cy1)), dtype=dtype)
            return arr[:, :, :3]
        arr = np.asarray(screen)
        h, w = arr.shape[:2]
        cx0 = min(w, max(0, int(x0)))
        cy0 = min(h, max(0, int(y0)))
        cx1 = w if x1 is None else min(w, max(cx0, int(x1)))
        cy1 = h if y1 is None else min(h, max(cy0, int(y1)))
        tile = arr[cy0:cy1, cx0:cx1, :3]
        return tile.astype(dtype, copy=False) if dtype is not None else tile

    def readScaledCount(self, screen, left, maxCount=13):
        """Count on a low-cap buff in the shrunk Windows view, or one if no number matches."""
        tile = self._cropTile(screen, left + 8, 22, left + 42, 45).min(axis=2).astype(np.float32)
        squared = tile * tile
        scores = {}
        for value, weight, kernel in _scaledCountTemplates():
            if value > maxCount or tile.shape[0] < weight.shape[0] or tile.shape[1] < weight.shape[1]:
                continue
            # Normalise only over the digit and its outline, with a contrast floor to reject faint shapes.
            mean = cv2.matchTemplate(tile, weight, cv2.TM_CCORR)
            variance = cv2.matchTemplate(squared, weight, cv2.TM_CCORR) - mean ** 2
            score = cv2.matchTemplate(tile, kernel, cv2.TM_CCORR) / np.sqrt(np.maximum(variance, 40 ** 2))
            scores[value] = max(scores.get(value, -1), score.max())
        if not scores:
            return 1
        best = max(scores, key=scores.get)
        if scores[best] < 0.65:
            return 1
        # A single digit can match inside a two-digit count. Prefer the pair if nearly as good.
        if 2 <= best <= 6 and scores.get(10 + best, 0) >= max(0.65, scores[best] - 0.15):
            return 10 + best
        return best

    def readStandardCount(self, screen, hasteX):
        """The number is 12 pixels tall at the bottom of the icon, with a dark outline that parts it from the white icon."""
        tile = self._cropTile(screen, hasteX, 25, hasteX + 38, 42)
        if tile.size == 0:
            return 1
        white = (tile.min(axis=2) >= 190).astype(np.uint8)
        #the x in front of the number is 9 tall
        return self._countFromDigits(self._findDigits(white, (11, 13), 10, 20), self.digitMasks, 4)

    def readRetinaCount(self, screen, hasteX):
        """The number is drawn in #f3f3f3, a shade the icon itself doesn't use."""
        tile = self._cropTile(screen, hasteX, 0, hasteX + 76, None, dtype=np.int16)
        if tile.size == 0:
            return 1
        white = (np.abs(tile - 243).max(axis=2) <= 1).astype(np.uint8)
        #the x in front of the number is lower
        return self._countFromDigits(self._findDigits(white, (20, 27), 22, 60), self.countBitmaps, 8)

    def readStackCount(self, screen, tileLeft, unmarked=None):
        """A buff's stack count from the digits on its tile, or None when they don't settle it.
        screen is the buff bar, and counts go up to 13. unmarked is returned for a tile with no number on it."""
        if self.robloxWindow.isRetina:
            tile = self._cropTile(screen, tileLeft, 0, tileLeft + 76, None, dtype=np.int16)
            white = (np.abs(tile - 243).max(axis=2) <= 1).astype(np.uint8) if tile.size else np.empty((0, 0), dtype=np.uint8)
            digits, masks, oneWidth, minArea = (
                self._findDigits(white, (20, 27), 22, 60) if white.size else [],
                self.countBitmaps, 8, 60,
            )
        elif windows_scale.current() > 1:
            count = self.readScaledCount(screen, tileLeft)
            if count != 1:
                return count
            digits, minArea = [], 20
        else:
            tile = self._cropTile(screen, tileLeft, 25, tileLeft + 38, 42)
            white = (tile.min(axis=2) >= 190).astype(np.uint8) if tile.size else np.empty((0, 0), dtype=np.uint8)
            digits, masks, oneWidth, minArea = (
                self._findDigits(white, (11, 13), 10, 20) if white.size else [],
                self.digitMasks, 4, 20,
            )
        # A far looser white than the digits are read with, so a number dimmed or blurred past reading
        # isn't taken for a tile without one.
        if not digits and unmarked is not None:
            scale = 2 if self.robloxWindow.isRetina else 1
            bottom = self._cropTile(screen, tileLeft, 25 * scale, tileLeft + 38 * scale, 42 * scale, dtype=np.int16)
            if bottom.size == 0:
                return unmarked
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
        roi = self._cropTile(screen, iconX + 21, 23, iconX + 40, 44)
        if roi.size == 0:
            return 1
        white = ((roi.min(axis=2) >= 160) & (np.ptp(roi, axis=2) <= 45)).astype(np.float32)
        dark = (roi.max(axis=2) <= 135).astype(np.float32)

        bestCount = 1
        bestScore = float("-inf")
        for entry in self.windowsDigitTemplates:
            if len(entry) == 5:
                value, fg, ring, _bg, whiteKernel = entry
            else:
                value, fg, ring, bg = entry
                whiteKernel = (fg - 0.6 * ring - 0.3 * bg).astype(np.float32)
            th, tw = fg.shape
            if roi.shape[0] < th or roi.shape[1] < tw:
                continue
            score = (
                cv2.matchTemplate(white, whiteKernel, cv2.TM_CCORR)
                + cv2.matchTemplate(dark, ring, cv2.TM_CCORR)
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
        tile = self._cropTile(screen, left, 0, left + 38 * scale, None)
        if tile.size == 0:
            return False
        tile = tile.mean(axis=2)
        headSlice = tile[33 * scale:36 * scale, 6 * scale:11 * scale]
        aboveSlice = tile[21 * scale:25 * scale, 3 * scale:13 * scale]
        if headSlice.size == 0 or aboveSlice.size == 0:
            return False
        head = np.median(headSlice)
        above = np.median(aboveSlice)
        return bool(head <= 60 and above - head >= 25)

    def isShadedWhite(self, screen, x, y):
        """Whether the white below (x, y) shades off steadily, as a white wall or sign does.
        An icon's white is one shade down to its bottom edge or its figure, however little of it is left."""
        scale = int(self.robloxWindow.multi)
        column = np.asarray(screen.crop((x, y, x + 10, 42 * scale)), dtype=np.int16)[:, :, :3]
        # a few rows can differ by a level without being a wall, so it has to go on for a while
        return (len(column) >= 8 * scale and np.abs(np.diff(column, axis=0)).max() <= 2
                and np.abs(column[-1] - column[0]).max() >= 5)

    def buffVariance(self):
        if self.robloxWindow.isRetina:
            return 20
        return 42 if windows_scale.current() > 1 else 4

    def _bearMorphSpeed(self, screen, scaled):
        if scaled:
            # Shrinking blends the single-row bitmaps away. The full icons cost more to search,
            # so don't repeat the search on every movement poll.
            now = time.monotonic()
            if now - self._scaledBearChecked >= 1:
                strip = cv2.cvtColor(np.asarray(screen), cv2.COLOR_RGBA2RGB)
                found = any(cv2.matchTemplate(strip, icon, cv2.TM_CCOEFF_NORMED).max() >= 0.78
                            for icon in _scaledBearMorphs()
                            if strip.shape[0] >= icon.shape[0] and strip.shape[1] >= icon.shape[1])
                self._scaledBearSpeed = 4 if found else 0
                self._scaledBearChecked = now
            return self._scaledBearSpeed
        # on Windows these one-row bitmaps also match scenery; the buff is only ever on the icons' bottom row
        bearArea = screen if self.hasteFigure is None else screen.crop((0, 41, screen.width, 42))
        for img in self.bearMorphs:
            if bitmap_matcher.find_bitmap_cython(bearArea, img, variance=30):
                return 4
        return 0

    #similar to natro's implementation for haste detection
    def getHaste(self):
        screen = self.screenshotBuff()
        scaled = self.hasteFigure is not None and windows_scale.current() > 1
        haste = 0
        icons = self.findHasteIcons(screen) if self.hasteFigure is not None else []

        if self.hasteFigure is None:
            x = 0
            # white hives, walls and name tags just above and below the icons match too, so only search the icons' own rows
            scale = int(self.robloxWindow.multi)
            iconRows = screen.crop((0, 4 * scale, screen.width, 42 * scale))
            #locate haste. It shares the same color as melody
            for _ in range(3):
                res = bitmap_matcher.find_bitmap_cython(iconRows, self.hasteBitmap, x=x, variance=0)
                if not res:
                    break
                x = res[0]
                #can't find melody, so its haste
                if not (bitmap_matcher.find_bitmap_cython(screen, self.melodyBitmap, x=x+2, w=16*self.robloxWindow.multi, variance=2)
                        or self.isFadedMelody(screen, x)
                        or self.isShadedWhite(screen, x, res[1] + 4 * scale)):
                    icons.append(res[0])
                #skip this buff, whether it is melody or haste
                x+= 40*self.robloxWindow.multi

        #haste found, get count. Coconut Haste looks the same without a number and can come first
        for hasteX in icons:
            if self.hasteFigure is not None and not scaled:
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
        
        bearmorphSpeed = self._bearMorphSpeed(screen, scaled)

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
        buffVariance = self.buffVariance()
        if bitmap_matcher.find_bitmap_cython(screen, self.oilBitmap, variance=buffVariance):
            speedMultiplier *= 1.2
        if bitmap_matcher.find_bitmap_cython(screen, self.smoothieBitmap, variance=buffVariance):
            speedMultiplier *= 1.25
            
        
        return (self.baseMoveSpeed + bearmorphSpeed + coconutHasteSpeed) * (1 + (0.1 * haste)) * speedMultiplier
