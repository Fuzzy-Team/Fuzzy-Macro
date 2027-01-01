"""Glider and cannon flight model for path tests.

Physics equations and measured field boundaries are adapted from TabbyMacro
(world/body.go and world/studio/map-studs.json, GPL-3.0).
Coordinates are studs in map space: x = east, z = south, h = height (1 tile = 4 studs).
"""
import math
import random
from types import SimpleNamespace

from modules.macro import navigation

FIELDS = {
    "bamboo": (53.1, 210.1, -60.2, 12.4),
    "blue flower": (61.2, 233.8, 67.6, 129.5),
    "cactus": (-255.0, -120.0, -136.5, -60.2),
    "clover": (100.6, 210.1, 133.5, 256.4),
    "coconut": (-315.1, -190.0, 426.4, 512.5),
    "dandelion": (-103.0, 41.9, 187.8, 260.4),
    "mountain top": (28.9, 125.8, -220.3, -107.8),
    "mushroom": (-155.0, -23.1, 65.3, 160.4),
    "pepper": (-530.8, -446.1, 483.3, 592.3),
    "pine tree": (-374.8, -281.9, -245.0, -123.5),
    "pineapple": (230.2, 321.7, -252.2, -159.3),
    "pumpkin": (-255.0, -121.8, -216.3, -147.7),
    "rose": (-390.9, -266.2, 91.8, 172.5),
    "spider": (-98.9, 14.1, -58.9, 40.7),
    "strawberry": (-222.7, -133.9, -61.1, 45.6),
    "sunflower": (-254.6, -170.2, 110.6, 244.3),
    "stump": (382.0, 462.0, -204.0, -124.0),
}

PLACES = {
    "mondo": ((41.0, -122.0), 4),
    "mountain booster": ((-38.5, -177.2), 4),
    "red booster": ((-317.9, 248.8), 4),
    "treat dispenser": ((199.2, -112.7), 0),
    "blueberry dispenser": ((291.0, 136.6), 2),
    "mother bear": ((-175.4, 98.1), 0),
    "black bear": ((-253.4, 304.3), 4),
    "panda bear": ((106.4, 59.8), 2),
}

HEIGHTS = {
    "pine tree": 64, "pumpkin": 64, "cactus": 64, "mountain top": 173, "pineapple": 64,
    "strawberry": 17, "spider": 17, "bamboo": 17, "rose": 17,
    "sunflower": 1, "mushroom": 1, "blue flower": 1, "dandelion": 1, "clover": 31, "stump": 92,
    "coconut": 115, "pepper": 135,
}
CANNON = (-237.8, 350.2, 13.0)
DEFAULT_PHYSICS = dict(
    vx=148.5, vz=-260.5, vh=283.0, wait=0.02, drag=0.05,
    glide=75.0, turn=4.0, sink=4.6, coast=5.33, fall=7.33,
)
DIRECTIONS = {"w": (0, 1), "s": (0, -1), "a": (-1, 0), "d": (1, 0)}
PAUSE = 0.1


def field_center(field):
    x0, x1, z0, z1 = FIELDS[field]
    return (x0 + x1) / 2, (z0 + z1) / 2


def field_margin(field, x, z):
    """Distance in studs inside the nearest edge of field (negative if outside)."""
    x0, x1, z0, z1 = FIELDS[field]
    return min(x - x0, x1 - x, z - z0, z1 - z)


def ground_for(field):
    h = HEIGHTS[field]
    def ground(x, z):
        # Mountain Top plateau holds the player up until they step off its south edge
        if z < -108 and 24 <= x <= 126:
            return 173
        return h
    return ground


class Body:
    G = 196.2

    def __init__(self, physics=DEFAULT_PHYSICS, at=CANNON, turned=4, ground=0.0, movespeed=29.0):
        self.p = physics
        self.x, self.z, self.h = float(at[0]), float(at[1]), float(at[2])
        self.t = 0.0
        self.keys = set()
        self.turned = turned
        self.fly = 0
        self.taps = 0
        self.v = [0.0, 0.0, 0.0]
        self.ground = ground
        self.air = False
        self.ws = float(movespeed)
        self.face = None
        self.clock = 0.0
        self.down = None

    def heading(self):
        r = sum(DIRECTIONS[k][0] for k in self.keys)
        u = sum(DIRECTIONS[k][1] for k in self.keys)
        n = math.hypot(r, u)
        if n == 0:
            return None
        a = -math.radians(45 * self.turned)
        r /= n
        u /= n
        east = r * math.cos(a) - u * math.sin(a)
        north = r * math.sin(a) + u * math.cos(a)
        return (east, -north)

    def step(self, dt):
        p = self.p
        self.t += dt
        d = self.heading()
        if self.fly == 1:
            self.clock += dt
            if self.clock >= p["wait"]:
                self.fly = 2
                self.v = [p["vx"], p["vz"], p["vh"]]
            return
        if self.fly in (2, 3):
            if d:
                self.face = d
            if self.fly == 2:
                self.v[2] -= self.G * dt
                q = math.exp(-p.get("drag", 0.0) * dt)
                self.v[0] *= q
                self.v[1] *= q
            else:
                k = 1 - math.exp(-p["turn"] * dt)
                c = 1 - math.exp(-p["coast"] * dt)
                n = math.hypot(self.v[0], self.v[1])
                to = (self.v[0] / n * p["glide"], self.v[1] / n * p["glide"]) if n else (0.0, 0.0)
                tr = c
                if self.face:
                    to = (self.face[0] * p["glide"], self.face[1] * p["glide"])
                if d:
                    tr = k
                self.v[0] += (to[0] - self.v[0]) * tr
                self.v[1] += (to[1] - self.v[1]) * tr
                self.v[2] += (-p["sink"] - self.v[2]) * k
        elif self.air:
            k = math.exp(-p["fall"] * dt)
            t = (d[0] * self.ws, d[1] * self.ws) if d else (0.0, 0.0)
            self.v[0] = t[0] + (self.v[0] - t[0]) * k
            self.v[1] = t[1] + (self.v[1] - t[1]) * k
            self.v[2] -= self.G * dt
        else:
            if d:
                self.x += d[0] * self.ws * dt
                self.z += d[1] * self.ws * dt
            return
        self.x += self.v[0] * dt
        self.z += self.v[1] * dt
        self.h += self.v[2] * dt
        g = self.ground(self.x, self.z) if callable(self.ground) else self.ground
        if self.v[2] < 0 and self.h <= g:
            self.h = g
            self.air = False
            self.fly = 0
            self.down = self.down or (self.x, self.z, self.t)
            self.v = [0.0, 0.0, 0.0]

    def wait(self, sec):
        if sec <= 0:
            return
        n = max(1, round(sec / 0.005))
        for _ in range(n):
            self.step(sec / n)

    def space(self):
        if self.fly in (2, 3):
            self.taps += 1
            if self.taps == 2:
                self.fly = 3
            elif self.taps > 2:
                self.fly = 0
                self.air = True
        elif self.fly == 0 and self.air:
            self.fly = 3
            self.taps = 2
        elif self.fly == 0:
            self.air = True
            self.v = [0.0, 0.0, 77.0]
            d = self.heading()
            self.v[0], self.v[1] = (d[0] * self.ws, d[1] * self.ws) if d else (0.0, 0.0)

    def down_key(self, key):
        if key == "space":
            self.space()
        elif key in DIRECTIONS:
            self.keys.add(key)
        elif key == ".":
            self.turned += 1
        elif key == ",":
            self.turned -= 1
        elif key == "e" and self.fly == 0 and math.hypot(self.x - CANNON[0], self.z - CANNON[1]) < 20:
            self.fly = 1
            self.taps = 0
            self.clock = 0.0

    def up_key(self, key):
        self.keys.discard(key)


class Pilot(navigation.NavigationMixin):
    """Runs Fuzzy path files and NavigationMixin.glide() against a Body."""

    def __init__(self, body, monkeypatch):
        self.body = body
        self.keyboard = self
        self.jumps = 0
        monkeypatch.setattr(navigation, "is_stopped", lambda: False)
        monkeypatch.setattr(navigation, "sleep", body.wait)
        monkeypatch.setattr(navigation, "time", SimpleNamespace(time=lambda: body.t, sleep=body.wait))

    def keyDown(self, key, pause=True):
        self.body.down_key(key)
        self.body.wait(PAUSE if pause else 0.002)

    def keyUp(self, key, pause=True):
        self.body.up_key(key)
        self.body.wait(PAUSE if pause else 0.002)

    def press(self, key, duration=0.02):
        self.body.down_key(key)
        self.body.wait(duration)
        self.body.up_key(key)

    def slowPress(self, key):
        if key == "space":
            self.jumps += 1
        self.body.down_key(key)
        self.body.wait(PAUSE + 0.08)
        self.body.up_key(key)
        self.body.wait(PAUSE)

    def walk(self, key, seconds, haste=True, **_):
        self.body.keys.add(key)
        self.body.wait(seconds * 28.0 / self.body.ws)
        self.body.up_key(key)

    def tileWalk(self, key, tiles, haste=True):
        self.body.keys.add(key)
        self.body.wait(tiles * 4.0 / self.body.ws)
        self.body.up_key(key)

    def multiTileWalk(self, keys, tiles, haste=True):
        self.body.keys |= set(keys)
        self.body.wait(tiles * 4.0 / self.body.ws)
        for key in keys:
            self.body.up_key(key)


def run_routes(paths_root, routes, body, monkeypatch):
    pilot = Pilot(body, monkeypatch)
    ns = {"self": pilot, "sleep": body.wait, "time": SimpleNamespace(sleep=body.wait, time=lambda: body.t)}
    for route in routes:
        exec((paths_root / f"{route}.py").read_text(encoding="utf-8"), ns)
    return pilot


def glide_samples(count=40, seed=1):
    rng = random.Random(seed)
    return [
        (
            dict(DEFAULT_PHYSICS, glide=rng.gauss(75.0, 2.5), turn=rng.uniform(3.2, 5.5), sink=rng.uniform(4.0, 12.0)),
            (rng.gauss(43.0, 8.0), rng.gauss(-123.0, 6.0)),
            rng.uniform(28.0, 38.0),
        )
        for _ in range(count)
    ]
