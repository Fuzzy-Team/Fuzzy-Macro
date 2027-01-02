"""Mondo Chick: finding its health bar, walking to it and fighting it until it is defeated."""
import cv2
import numpy as np
import modules.controls.mouse as mouse
from datetime import datetime, timezone
from modules.controls.sleep import is_stopped, pause_aware_time as time, paused_seconds
from modules.screen.imageSearch import captureLogicalBGR

HEALTH_RED = 0x6B131A
HEALTH_GREEN = 0x1FE744
SPRINKLER = 0x01D8FF
BOULDER_LEFT = 6            # tiles from the wall where the player arrives to the boulder left of it
LOST_AFTER = 60             # seconds without the health bar before giving up on this mondo
# The search for a lost bar as (keys, tiles): a growing diamond that ends where it began. It stays within about
# 6 tiles of there, and mountain top reaches 6.75 tiles each side of its middle. Every leg runs a little long or short, by
# more at high speeds, so each direction is walked as many times as its opposite and the errors cancel out.
SEARCH_LEGS = ((("a", "s"), 2), (("s", "d"), 4), (("d", "w"), 3), (("d", "w"), 3),
               (("w", "a"), 4), (("w", "a"), 4), (("a", "s"), 4), (("s", "d"), 4))
STEP_LEFT = 2.3             # seconds to the left when the first sprinkler isn't in the field
RED_ONLY_AFTER = 10         # seconds of looking for red and green before only red is looked for
# After the bar is seen, the walk aims this far (right, down) from it. At loop 200-202 it changes,
# and at 202 the counter starts again.
AIM = {200: (7.5, 1.7), 201: (7.5, 0.3), 202: (9.7, 1)}


def _colorMask(frame, color, variation=0, run=0):
    """Pixels of the colour, keeping only those that also continue for run pixels below them."""
    bgr = np.array([color & 255, color >> 8 & 255, color >> 16 & 255])
    hits = cv2.inRange(frame, np.clip(bgr - variation, 0, 255).astype(np.uint8),
                       np.clip(bgr + variation, 0, 255).astype(np.uint8))
    if run > 0:
        kernel = np.ones((int(run) + 1, 1), np.uint8)
        hits = cv2.erode(hits, kernel, anchor=(0, 0), borderType=cv2.BORDER_CONSTANT, borderValue=0)
    return hits > 0


def _firstInMask(hits, rightToLeft=False):
    """First set pixel of a colour mask, scanning rows from the top and each row left to right (or
    right to left)."""
    if rightToLeft:
        hits = hits[:, ::-1]
    first = int(hits.argmax())
    if not hits.flat[first]:
        return None
    row, col = divmod(first, hits.shape[1])
    return (hits.shape[1] - 1 - col if rightToLeft else col), row


def _middle(points):
    points = [point for point in points if point]
    if not points:
        return None
    return sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points)


class MondoMixin:
    def mondoFrame(self):
        window = self.robloxWindow
        return captureLogicalBGR(window.mx, window.my, window.mw, window.mh)

    def mondoHealthBar(self, frame, withGreen):
        """The health bar's position as the middle of what is found scanning from the left and from
        the right. Red wins; green is only used when asked and there is no red."""
        run = int(frame.shape[0] * 0.002)
        def both(color):
            # One colour mask serves both scan directions.
            mask = _colorMask(frame, color, run=run)
            return _middle([_firstInMask(mask), _firstInMask(mask, rightToLeft=True)])
        return both(HEALTH_RED) or (both(HEALTH_GREEN) if withGreen else None)

    def mondoSprinkler(self):
        return _firstInMask(_colorMask(self.mondoFrame(), SPRINKLER, 8))

    def mondoGoTo(self, x, y, offsetX=0, offsetY=0):
        """Walk to the screen point plus an offset in tiles: the diagonal and the straight part,
        in the order that keeps the path shortest."""
        window = self.robloxWindow
        w, h = window.mw, window.mh
        factor = (24.4 - 5.8 * (y / h or 0.001)) / h    # the camera looks down, so a pixel is longer near the top
        dx = (x - w * 0.5) * factor + offsetX
        dy = (y - h * 0.5) * factor + offsetY
        if abs(dx) < 0.1 and abs(dy) < 0.1:
            return
        keyX, keyY = ("d" if dx > 0 else "a"), ("s" if dy > 0 else "w")
        (major, long), (minor, short) = (((keyX, abs(dx)), (keyY, abs(dy))) if abs(dx) > abs(dy)
                                         else ((keyY, abs(dy)), (keyX, abs(dx))))
        keyboard = self.keyboard
        try:
            if short * 1.414 > long - short:
                keyboard.keyDown(major, False)
                keyboard.keyDown(minor, False)
                keyboard.tileWait(short * 1.414)
                keyboard.keyUp(minor, False)
                keyboard.tileWait(long - short)
            else:
                keyboard.keyDown(major, False)
                keyboard.tileWait(long - short)
                if is_stopped():    # a Stop ends the wait early, so don't press the second key
                    return
                keyboard.keyDown(minor, False)
                keyboard.tileWait(short * 1.414)
        finally:
            keyboard.keyUp(major, False)
            keyboard.keyUp(minor, False)

    mondoSprinklerLeft = None   # tiles left of where the player arrived. None when there is no sprinkler

    def waitWhereGlidesStart(self, fought=True):
        """Go to where the glides of paths/place_to_field/mondo start, facing south. False when the way there isn't known."""
        pausedBefore = paused_seconds()
        left = 0
        if fought:
            sprinkler = None if self.mondoSprinklerLeft is None else self.mondoSprinkler()
            if not sprinkler or is_stopped():
                return False
            self.mondoGoTo(*sprinkler)
            left = self.mondoSprinklerLeft
        # line up against the boulder and the wall, then go out through the gap between them
        tiles = BOULDER_LEFT - left
        for key, distance in (("a" if tiles > 0 else "d", abs(tiles)), ("w", 15), ("s", 1), ("d", 8), ("w", 3.5)):
            if is_stopped():
                return False
            self.keyboard.tileWalk(key, distance)
        if is_stopped() or paused_seconds() != pausedBefore or self.blueTextImageSearch("died"):
            return False
        self.stayAt("place mondo")
        return True

    def mondoMouse(self, y):
        """Move the mouse to an empty spot. With Shift Lock on that can turn the camera, and a glide from here
        needs it to face south."""
        if not (getattr(self, "_shiftLockSent", False) and self.setdat.get("walk_between_fields", False)):
            mouse.moveTo(self.robloxWindow.mx + 350, self.robloxWindow.my + y)

    def mondoFight(self, endTime=None):
        """Attack mondo until it is defeated. Mondo is found by its health bar and walked up to; when
        the bar is lost a small search runs around the spot, then again from the sprinkler. Returns
        why it ended: "defeated", "time" (minute 15 or endTime), "died", "lost" (the bar was not found
        for too long) or "stopped".
        self.mondoSeen says whether mondo or its message was seen."""
        self.mondoSeen = False
        pausedSeen = paused_seconds()
        self.mondoMouse(120)
        mouse.mouseDown()
        try:
            steppedLeft = 0
            anchored = self.placeSprinkler()    # to come back to when the search wanders off
            # placeSprinkler reported not in field, so step left once and retry. A live test on the
            # real game showed a 2.3 s walk fixes it.
            if anchored is False and not is_stopped():
                self.keyboard.walk("a", STEP_LEFT)
                anchored = self.placeSprinkler()
                steppedLeft = STEP_LEFT * 7     # tiles
            self.mondoSprinklerLeft = steppedLeft if anchored else None
            startedAt = lastSeen = time.monotonic()
            loops = leg = 0
            offsetX, offsetY = AIM[202]
            while not is_stopped():
                if self.checkPauseAndWait():
                    break
                if paused_seconds() > pausedSeen:   # a pause, even one waited out mid-walk, releases the mouse
                    paused, pausedSeen = paused_seconds() - pausedSeen, paused_seconds()
                    mouse.moveTo(self.robloxWindow.mx + 350, self.robloxWindow.my + 120)
                    mouse.mouseDown()
                    self.mondoSprinklerLeft = None      # the camera may have been turned, so no glide from here
                    lastSeen = min(time.monotonic(), lastSeen + paused)     # only the pause doesn't count
                loops += 1
                screen = self.blueTextScreen()
                # "Mantis" can match the picture of "Mondo", so the message itself is read too
                if (self.blueTextImageSearch("defeated", screen=screen) and self.blueTextImageSearch("mondo", screen=screen)
                        and not self.defeatNamesOtherMob("mondo", screen)):
                    self.mondoSeen = True
                    return "defeated"
                if self.blueTextImageSearch("died", screen=screen):
                    return "died"
                now = datetime.now(timezone.utc)
                if time.monotonic() - lastSeen > LOST_AFTER:
                    return "lost"
                if now.minute + now.second / 60 >= 15 or (endTime and now > endTime):
                    return "time"
                lookingForGreen = time.monotonic() - startedAt < RED_ONLY_AFTER
                bar = self.mondoHealthBar(self.mondoFrame(), lookingForGreen)
                if bar:
                    self.mondoSeen = True
                    lastSeen = time.monotonic()
                    leg = 0
                    if loops < 200:
                        offsetX, offsetY = AIM[202]
                    elif loops in AIM:
                        offsetX, offsetY = AIM[loops]
                    self.mondoGoTo(*bar, offsetX, offsetY)
                else:
                    self.keyboard.multiTileWalk(*SEARCH_LEGS[leg])
                    leg = (leg + 1) % len(SEARCH_LEGS)
                    # nothing around here, so search from the sprinkler, unless the minute ran out on that leg
                    lost = time.monotonic() - lastSeen - (paused_seconds() - pausedSeen)
                    if leg == 0 and anchored and not is_stopped() and lost <= LOST_AFTER:
                        sprinkler = self.mondoSprinkler()
                        if sprinkler and not is_stopped():
                            self.mondoGoTo(*sprinkler)
                if loops >= 202:
                    loops = 0
                if now.minute + now.second / 60 < 0.1:
                    lastSeen = time.monotonic()     # the hour has just started and mondo has not spawned yet
            return "stopped"
        finally:
            # Release before the camera nudge can raise (a fail-safe or display error
            # here would otherwise leave the left button held).
            try:
                if not is_stopped():
                    self.mondoMouse(150)
            finally:
                mouse.mouseUp()
