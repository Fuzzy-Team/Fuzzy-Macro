"""Flies NavigationMixin.glide() in tests, without the game.

The glider's speeds are the ones in the game's own script, and the places were measured on the game's map in Roblox
Studio. Studs, with x to the east, z to the south and heights up. 1 tile = 4 studs.
"""
import math
from types import SimpleNamespace

from modules.macro import navigation

# west, east, north and south edge, and the height of the ground
FIELDS = {
    "bamboo": (52, 208, -64, 8, 17),
    "blue flower": (60, 232, 64, 132, 1),
    "cactus": (-256, -124, -140, -68, 65),
    "clover": (104, 208, 136, 252, 30),
    "dandelion": (-104, 40, 184, 256, 1),
    "mountain top": (28, 124, -224, -112, 173),
    "mushroom": (-156, -28, 64, 156, 1),
    "pine tree": (-376, -284, -252, -128, 65),
    "pineapple": (188, 320, -256, -164, 65),
    "pumpkin": (-256, -124, -220, -152, 65),
    "rose": (-392, -268, 88, 168, 17),
    "spider": (-100, 12, -68, 36, 17),
    "strawberry": (-224, -136, -64, 40, 17),
    "stump": (372, 472, -228, -120, 93),
    "sunflower": (-252, -172, 108, 240, 1),
}
# the middle of each place's platform, and how many right turns from facing south the player is when it is reached
PLACES = {
    "black bear": ((-256.1, 296.9), 0),
    "blueberry dispenser": ((308.6, 136.3), -2),
    "mother bear": ((-186.3, 87.5), 4),
    "mountain booster": ((-39.4, -189.4), 0),
    "panda bear": ((104.1, 48.2), -2),
    "red booster": ((-315.2, 243.4), 0),
    "treat dispenser": ((193.4, -123.9), 4),
}
# the gap between the boulder and the wall on the south side of Mountain Top, where every glide starts
GLIDE_START = (13, -100)
GLIDER_SPEED, GLIDER_SINK = 70, 24
GRAVITY, JUMP_SPEED, WALK_SPEED = 196.2, 50, 29
KEY_PAUSE = 0.1
HEADINGS = {"w": (0, 1), "s": (0, -1), "a": (1, 0), "d": (-1, 0)}  # facing south


def center(field):
    west, east, north, south, _ = FIELDS[field]
    return (west + east) / 2, (north + south) / 2


def margin(field, x, z):
    """Studs to the nearest edge of the field, negative outside it."""
    west, east, north, south, _ = FIELDS[field]
    return min(x - west, east - x, z - north, south - z)


class Flyer(navigation.NavigationMixin):
    """A player on Mountain Top who is also the keyboard of glide()."""

    def __init__(self, monkeypatch, field, at=GLIDE_START, speed=GLIDER_SPEED, sink=GLIDER_SINK, turnTime=0.1):
        self.keyboard = self
        self.x, self.z = at
        self.height, self.ground = FIELDS["mountain top"][4], FIELDS[field][4]
        self.speed, self.sink, self.turnTime = speed, sink, turnTime
        self.up = 0.0
        self.now = 0.0
        self.turned = self.jumps = 0
        self.held = set()
        self.inAir = self.gliding = False
        self.flying = (0.0, 1.0)
        monkeypatch.setattr(navigation, "is_stopped", lambda: False)
        monkeypatch.setattr(navigation, "sleep", self.wait)
        monkeypatch.setattr(navigation, "time", SimpleNamespace(time=lambda: self.now))

    def heading(self):
        east, south = (sum(HEADINGS[key][axis] for key in self.held) for axis in (0, 1))
        size = math.hypot(east, south) or 1
        angle = math.radians(45 * self.turned)
        return ((east * math.cos(angle) - south * math.sin(angle)) / size,
                (east * math.sin(angle) + south * math.cos(angle)) / size)

    def step(self, seconds):
        self.now += seconds
        east, south = self.heading()
        if self.gliding:
            # the player turns toward the new heading, and the glider flies where the player looks
            if east or south:
                share = 1 - math.exp(-seconds / self.turnTime)
                east, south = (old + (new - old) * share for old, new in zip(self.flying, (east, south)))
                size = math.hypot(east, south) or 1
                self.flying = east / size, south / size
            east, south = self.flying
            speed, self.up = self.speed, -self.sink
        else:
            speed = WALK_SPEED
            if self.inAir:
                self.up -= GRAVITY * seconds
        self.x += east * speed * seconds
        self.z += south * speed * seconds
        if self.inAir:
            self.height += self.up * seconds
            if self.height <= self.ground:
                self.height, self.up = self.ground, 0.0
                self.inAir = self.gliding = False

    def wait(self, seconds):
        steps = max(1, round(seconds / 0.005))
        for _ in range(steps if seconds > 0 else 0):
            self.step(seconds / steps)

    def keyDown(self, key, pause=True):
        if key == "space":
            self.jumps += 1
            if self.gliding:
                self.gliding = False
            elif not self.inAir:
                self.inAir, self.up = True, JUMP_SPEED
            elif self.up < 0:  # the game ignores it while the player is still going up
                self.gliding, self.flying = True, self.heading()
        elif key in HEADINGS:
            self.held.add(key)
        else:
            self.turned += {".": 1, ",": -1}[key]
        self.wait(KEY_PAUSE if pause else 0)

    def keyUp(self, key, pause=True):
        self.held.discard(key)
        self.wait(KEY_PAUSE if pause else 0)

    def press(self, key, delay=0.02):
        self.keyDown(key, False)
        self.wait(delay)
        self.keyUp(key, False)

    def slowPress(self, key):
        self.keyDown(key)
        self.wait(0.08)
        self.keyUp(key)
