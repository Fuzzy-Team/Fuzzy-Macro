"""Star Shower: find where the stars will land on the field, and choose which one to stand under next.

Before each star lands, the game shows a bright green disk on the ground where it will land. Standing on the disk when
the star lands catches it. Positions are in tiles, right and forward, like the rest of AI gathering.
"""
import math
import threading

try:
    import cv2
    import numpy as np
except Exception:  # the AI patterns report missing packages themselves
    cv2 = np = None

# Measured in recordings of the game, by another project. Not checked in Fuzzy's own recordings yet.
DISK_RADIUS = 0.95  # 3.8 studs. The disk of a falling coconut is 10.8 studs, so it doesn't match.
FALL_SECONDS = 2.8  # from the disk showing to the star landing

# The view of the field from above that the disks are searched in.
CELL = 0.2  # tiles
SIDE, AHEAD, BEHIND = 16.0, 16.0, 9.0  # how far it reaches from the player
DISK_SCALES = (0.8, 1.0, 1.25)  # the view isn't exact, so a disk can look smaller or bigger
MIN_VISIBLE = 0.6  # how much of the disk must be on the screen
MIN_FILL = 0.5  # bees, tokens and the player cover part of it
MAX_AROUND = 0.35  # more green around it than this is something bigger, such as a coconut's disk
MIN_CONTRAST = 0.4
MAX_JOINED = 3  # disks. A joined green area bigger than this is a coconut's disk, even when only its edge is on the screen

SAME_DISK = 1.0  # tiles between two looks at the same disk
SIGHTINGS = 2  # before a disk counts
LOST_SECONDS = 0.8  # a disk not seen for this long, while its place is on the screen, is gone
LINGER_SECONDS = 1.5  # a disk that is still there this long after its star should have landed is something else
IGNORE_SECONDS = 30.0  # and nothing in that place counts until it's been gone this long
STAND_WITHIN = 0.4  # tiles from the middle of the disk
CAUGHT_AFTER = 0.2  # stay this long after the star should have landed
WAIT_AFTER = 0.6  # and up to this long while the disk still shows
SPARE_SECONDS = 0.1  # get there this long before


def _kernel(inner, outer):
    size = int(math.ceil(outer / CELL))
    y, x = np.mgrid[-size:size + 1, -size:size + 1] * CELL
    distance = np.hypot(x, y)
    return ((distance >= inner) & (distance <= outer)).astype(np.float32)


_kernels = []


def _disk_kernels():
    if not _kernels:
        for scale in DISK_SCALES:
            radius = DISK_RADIUS * scale
            _kernels.append((_kernel(0, radius), _kernel(radius * 1.1, radius * 1.45)))
    return _kernels


def find_disks(frame, homography):
    """The landing disks in the frame, as (right, forward) tiles from the player."""
    width, height = int(2 * SIDE / CELL), int((AHEAD + BEHIND) / CELL)
    # The homography gives tiles right and backward. This one gives cells from the view's top left corner.
    to_cells = np.array([[1 / CELL, 0, SIDE / CELL], [0, 1 / CELL, AHEAD / CELL], [0, 0, 1]])
    warp = to_cells.dot(homography)
    view = cv2.warpPerspective(frame, warp, (width, height)).astype(np.int16)
    blue, green, red = view[..., 0], view[..., 1], view[..., 2]
    lime = ((green >= 240) & (green - red >= 90) & (green - blue >= 128)).astype(np.uint8)
    disk_cells = math.pi * (DISK_RADIUS / CELL) ** 2
    if lime.sum() < disk_cells * 0.2:
        return []
    _, areas, stats, _ = cv2.connectedComponentsWithStats(lime, connectivity=8)
    big = stats[:, cv2.CC_STAT_AREA] > disk_cells * MAX_JOINED
    big[0] = False  # everything that isn't green
    near_big = cv2.dilate(big[areas].astype(np.uint8), np.ones((3, 3), np.uint8), iterations=int(DISK_RADIUS / CELL)) > 0
    lime = lime.astype(np.float32)
    shown = cv2.warpPerspective(np.ones(frame.shape[:2], np.float32), warp, (width, height), flags=cv2.INTER_NEAREST)

    def fill(kernel):
        seen = cv2.filter2D(shown, -1, kernel, borderType=cv2.BORDER_CONSTANT)
        return cv2.filter2D(lime, -1, kernel, borderType=cv2.BORDER_CONSTANT) / np.maximum(seen, 1), seen / kernel.sum()

    best = np.zeros((height, width), np.float32)
    for disk, around in _disk_kernels():
        inside, visible = fill(disk)
        outside, _ = fill(around)
        contrast = inside - outside
        matches = (
            (visible >= MIN_VISIBLE) & (inside >= MIN_FILL) & (outside <= MAX_AROUND) & (contrast >= MIN_CONTRAST)
        )
        best = np.maximum(best, np.where(matches, contrast, 0))

    best[near_big] = 0

    disks = []
    while True:
        row, column = np.unravel_index(int(best.argmax()), best.shape)
        if best[row, column] <= 0:
            return disks
        right, forward = (column + 0.5) * CELL - SIDE, AHEAD - (row + 0.5) * CELL
        disks.append((float(right), float(forward)))
        cv2.circle(best, (int(column), int(row)), int(math.ceil(DISK_RADIUS / CELL)), 0.0, -1)


def on_screen(right, forward, homography, width, height):
    """Whether a disk that far from the player would be in the view searched for disks."""
    if abs(right) > SIDE - DISK_RADIUS or not DISK_RADIUS - BEHIND <= forward <= AHEAD - DISK_RADIUS:
        return False
    inverse = np.linalg.inv(homography)
    x, y, w = inverse.dot((right, -forward, 1.0))
    return bool(w * inverse[2, 2] > 0 and 0 <= x / w < width and 0 <= y / w < height)


def walk_length(dx, dy):
    """Tiles walked to get there. Walks go diagonally first and then straight."""
    dx, dy = abs(dx), abs(dy)
    return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)


class StarShower:
    """The disks on the field. The scanner adds what it sees while the pattern asks where to stand.

    Positions here never move. The caller takes the anchor shift, which moves the tracked position, out of them."""

    def __init__(self):
        self._lock = threading.Lock()
        self._disks = []
        self._last_view = None
        self.version = 0  # changes when a disk is confirmed or goes away

    def see(self, disks, when, in_view=lambda x, y: True):
        """Add the disks seen in a frame taken at when. in_view(x, y) is whether a disk at that place would show."""
        with self._lock:
            unmatched = list(disks)
            for disk in self._disks:
                whole = in_view(disk["x"], disk["y"])
                if not whole:
                    disk["looked"] = when  # it may still be there
                near = min(unmatched, key=lambda at: math.hypot(at[0] - disk["x"], at[1] - disk["y"]), default=None)
                if near is None or math.hypot(near[0] - disk["x"], near[1] - disk["y"]) > SAME_DISK:
                    continue
                unmatched.remove(near)
                if whole:  # the middle of what still shows is not the middle of the disk
                    # A disk is seen more exactly from nearby, so newer looks count more.
                    disk["x"] += (near[0] - disk["x"]) * 0.5
                    disk["y"] += (near[1] - disk["y"]) * 0.5
                disk["seen"] = disk["looked"] = when
                disk["sightings"] += 1
                if disk["sightings"] == SIGHTINGS:
                    self.version += 1
            for x, y in unmatched:
                # A disk that wasn't there a moment ago is new. One that just came into view may be about to go.
                new = self._last_view is not None and self._last_view(x, y)
                self._disks.append({
                    "x": x, "y": y, "earliest": when + FALL_SECONDS if new else when, "lands": when + FALL_SECONDS,
                    "seen": when, "looked": when, "sightings": 1,
                })
            self._last_view = in_view
            kept = []
            for disk in self._disks:
                if disk["seen"] - disk["lands"] > LINGER_SECONDS:
                    keep = when - disk["seen"] <= IGNORE_SECONDS
                else:
                    keep = when - disk["looked"] <= LOST_SECONDS and when - max(disk["lands"], disk["seen"]) <= WAIT_AFTER
                if keep:
                    kept.append(disk)
            if any(disk["sightings"] >= SIGHTINGS for disk in self._disks if disk not in kept):
                self.version += 1
            self._disks = kept

    def next_spot(self, x, y, speed, now, allowed):
        """Where to stand next from (x, y) to catch the most stars, or None. speed is in tiles a second.
        allowed((x, y)) returns the spot to stand on for a disk, or None when it's outside the field."""
        with self._lock:
            disks = [dict(disk) for disk in self._disks if disk["sightings"] >= SIGHTINGS]
        stops = []
        for disk in disks:
            spot = allowed((disk["x"], disk["y"]))
            if spot is None:
                continue
            lands = disk["lands"]
            if disk["earliest"] < lands:
                if now >= disk["earliest"] and now - disk["looked"] > CAUGHT_AFTER:
                    continue  # it has landed
                lands = min(lands, (max(now, disk["earliest"]) + lands) / 2)  # halfway is the best guess
            leave = lands + CAUGHT_AFTER
            if now >= leave:
                # Wait for the disk to go away, but not for long.
                if now >= lands + WAIT_AFTER or now - disk["seen"] > CAUGHT_AFTER:
                    continue
                leave = now
            stops.append((lands, leave, spot))
        if not stops or speed <= 0:
            return None
        stops.sort()

        def seconds(start, end):
            length = walk_length(end[0] - start[0], end[1] - start[1])
            return max(0.0, length - STAND_WITHIN) / speed

        # The most stars that can still be caught after each stop, working back from the last one.
        after = [None] * len(stops)
        for index in reversed(range(len(stops))):
            _, leave, spot = stops[index]
            best = (0, 0.0)
            for later in range(index + 1, len(stops)):
                walk = seconds(spot, stops[later][2])
                if leave + walk + SPARE_SECONDS <= stops[later][0]:
                    best = max(best, (after[later][0] + 1, after[later][1] - walk))
            after[index] = best
        choices = []
        for index, (lands, _, spot) in enumerate(stops):
            walk = seconds((x, y), spot)
            if walk == 0 or now + walk <= lands:
                choices.append((after[index][0] + 1, after[index][1] - walk, -index))
        if not choices:
            return None
        return stops[-max(choices)[2]][2]
