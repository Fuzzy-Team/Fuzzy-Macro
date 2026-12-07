# target_sense: Precision, Scorching Star and X-Flame boosting. The pattern runs once per
# gather cycle with its state in globals. Each cycle checks the buffs; a search thread looks
# for targets on every frame, and the walk turns toward the newest one as soon as it is seen.
# With no target on screen a cycle is one pass of the token octagons, which every few octagons
# give way to a goo-spreading diamond (or to standing at the sprinkler while its timer runs).
# The decision table, timers, colours and X-Flame spin follow the original pattern.
# Timer lengths come from Windows timing and are unverified on macOS.
import re
import threading
import time
from collections import Counter

import cv2
import numpy as np
from PIL import Image

from modules.controls.sleep import is_paused, is_stopped
from modules.misc.sense_patterns import (
    SensePattern, SenseStopped, detour, find_targets, pixel_search,
)
from modules.screen.imageSearch import captureRegionBGR, locateImageInScreen
from modules.screen.ocr import ocrRead

# The original matched these icons exactly; Fuzzy matches by similarity, which approximates that.
# They are crops of a few pixels captured on Windows, so a match on macOS is not guaranteed.
ICON_THRESHOLD = 0.8
PRECISION_ICONS = ("./images/buffs/precision_8x", "./images/buffs/precision_9x",
                   "./images/buffs/precision_10x")
X_FLAME_ICON = "./images/buffs/x_flame"
SCORCHING_ICON = "./images/buffs/scorching_icon"
# The stack count sits under its icon: (x, y) offset from the icon's top-left, then width and height.
COUNT_BOX = (0, 7, 19, 12)
COUNT_READS = 2
OCR_DIGITS = str.maketrans("OoIl", "0011")

# Timer names follow the original. A timer exists while now < its end time.
PRECISION_SECONDS = {"rose": 54.842, "strawberry": 52.842, "mushroom": 46.842}
PRECISION_DEFAULT_SECONDS = 56.842
SCORCHING_STAR_SECONDS = 45
SCORCHING_STAR_COOLDOWN = 60
X_FLAME_COOLDOWN = 20
NEW_X_FLAME_SECONDS = 3     # The original used 5.2 with Flame Fuel; that icon is not in the reference, so never
BAG_FULL_SECONDS = 10
TARGETS_GRACE_SECONDS = 8 / 60   # The original used 8 frames, and a timer of 8 / max framerate (default 60)

# Lengths are in tiles, times in seconds. A token link restarts the octagon timer and makes the
# 3rd and 7th octagons count; the goo diamond timer starts when the diamond does.
GOO_SPREAD_LENGTH = 3.0
TOKEN_FREQUENCY = 3.0
SPREAD_GOO_FREQUENCY = 3.0
TOKEN_LINK_SECONDS = 5          # a link message seen again inside this time is the same link
TOKEN_LINK_NEW_ROW = 25         # unless it sits this many px below the last one
OCTAGONS_BEFORE_GOO = 4
TOKEN_DIAMETERS = (5.92, 2.96, 8.87, 11.83, 6.28, 3.33, 9.24, 12.2)
# Screen-direction keys in a circle, and the point of each heading on an octagon of diameter 1
# (x right, y down). The goo diamond uses every second heading, starting at the second.
HEADINGS = (("D",), ("S", "D"), ("S",), ("A", "S"), ("A",), ("W", "A"), ("W",), ("W", "D"))
CORNERS = ((0, -.5), (.354, -.354), (.5, 0), (.354, .354), (0, .5), (-.354, .354), (-.5, 0),
           (-.354, -.354))

# A cycle chasing targets ends after this long, so the gather can check its time limit and
# backpack and the buffs are read again.
CYCLE_SECONDS = 1
# The search thread looks at most this often.
SEARCH_TICK = 0.01
AVOID_RADIUS = 2.2

# Sprinkler colours by fog level, with the safety distances (fractions of the window height)
# and the blob length each table is searched with. While Beesmas is on, honeystorm has its
# own colour; otherwise it falls inside the white fog range, and the third colour is snowstorm.
# source: the original also lists a fifth Beesmas colour for a weather it never handles, so it is left out.
SPRINKLER_COLOURS = ((0x00D7FF, 0x02D9FF), (0x07D6FF, 0x37DAFF), (0x71DAFE, 0x9BE5FF))
SPRINKLER_SAFETIES = (0.003, 0.003, 0.006)
SPRINKLER_BLOB_SAFETIES = (0.001, 0.001, 0.003)
SPRINKLER_BLOB_LENGTH = 0.02
BEESMAS_SPRINKLER_COLOURS = ((0x00D7FF, 0x02D9FF), (0x07D6FF, 0x37D7FF), (0x16D7FE, 0x49DCFF),
                             (0x71DAFE, 0x9BE5FF))
BEESMAS_SPRINKLER_SAFETIES = (0.003, 0.003, 0.004, 0.006)
BEESMAS_SPRINKLER_BLOB_SAFETIES = (0.001, 0.001, 0.002, 0.003)
BEESMAS_SPRINKLER_BLOB_LENGTH = 0.001

field_yaws = {
    "pepper": 2,
    "rose": 0,
    "strawberry": 2,
}


def timer_running(name):
    return boost["timers"].get(name, 0) > time.monotonic()


def start_timer(name, seconds):
    boost["timers"][name] = time.monotonic() + seconds


def stop_timer(name):
    boost["timers"].pop(name, None)


def stack_priority(scorching, x_flame):
    """While Scorching Star is off cooldown it is being built. The goal for its stack count is
    a line over the X-Flame count (0 to 25): stack 1 to stack 2, capped below stack 3, or
    stack 5 to stack 6. Above the goal only precise targets are taken, within the acceptable
    range under it marks and hits alternate, and further under it hits are chased."""
    stack = lambda n: self.setdat[f"target_sense_scorch_stack{n}"]
    margin = self.setdat["target_sense_acceptable_range"]
    first = x_flame * (stack(2) - stack(1)) * 0.04 + stack(1)
    second = x_flame * (stack(6) - stack(5)) * 0.04 + stack(5)
    if scorching > first and scorching < stack(3) or scorching > second:
        return "only_prec"
    if scorching > first - margin and scorching < stack(3) or scorching > second - margin:
        if timer_running("no_hit"):
            return "marks"
        if not timer_running("get_hit"):
            restart_hit_cycle()
        return "hits!o"
    if timer_running("no_hit"):
        return "hits!o"
    if not timer_running("get_hit"):
        restart_hit_cycle()
    return "only_hit"


def target_priority():
    """Which targets to chase, from which timers are running (the decision table, in
    order). Falling through to the last rule starts the no-hits and hits timers.
    Returns 'hit', 'prec', 'x_flame', 'marks', 'only_prec', 'hits!o' or 'only_hit'."""
    if timer_running("full_bag"):
        return "hit"
    if not timer_running("precision"):
        return "prec"
    if not timer_running("scorching_star_cd"):
        return stack_priority(boost["scorching_count"], boost["x_flame_count"])
    if (timer_running("build_flames")
            and timer_running("new_x_flame")):
        return "x_flame"
    if timer_running("get_targets"):
        return "marks"
    if timer_running("scorching_star") or not timer_running("x_flame_cd"):
        return "only_prec"
    if timer_running("no_hit"):
        return "hits!o"
    if timer_running("get_hit"):
        return "marks"
    restart_hit_cycle()
    return "marks"


def restart_hit_cycle():
    no_hits = self.setdat["target_sense_no_hits_until"]
    start_timer("no_hit", no_hits)
    start_timer("get_hit", no_hits + self.setdat["target_sense_hits_until"])


def nearest(points, centre):
    return min(points, key=lambda p: (p[0] - centre[0]) ** 2 + (p[1] - centre[1]) ** 2)


def choose_targets(priority, orange, violet, green, purple, hit_waiting, size):
    """The target table. Each target is an (x, y) or None. Returns the targets to chase
    and the ones to steer around. Orange and violet are the Precision and mark tokens;
    green and purple are the hit tokens."""
    width, height = size
    hits = [p for p in (green, purple) if p]
    precise = [p for p in (orange, violet) if p]
    if priority == "hit":
        if hit_waiting and hits and precise:
            # source: both distances are measured from the window's top-left corner
            centre = (width * 0.5, height * 0.5)
            far = (height * 0.3) ** 2
            hit_x, hit_y = nearest(hits, centre)
            precise_x, precise_y = nearest(precise, centre)
            if hit_x ** 2 + hit_y ** 2 > far or precise_x ** 2 + precise_y ** 2 > far:
                return hits, []
            return precise, []
        return hits or precise, []
    if priority == "prec":
        return precise or hits, []
    if priority == "only_prec":
        return precise, []
    if priority == "only_hit":
        return hits, [p for p in (orange,) if p]
    if priority == "marks":
        return [p for p in (violet,) if p], [p for p in (orange,) if p]
    if priority == "hits!o":
        return hits or [p for p in (violet,) if p], [p for p in (orange,) if p]
    return [], []   # x_flame: the move below is the whole behaviour


def sprinkler_colour_index(shot, yaw, beesmas, limit=3):
    """The first sprinkler colour (up to index limit) found on screen, or None."""
    return sprinkler_hit(shot, yaw, beesmas, limit)[0]


def sprinkler_hit(shot, yaw, beesmas, limit=3):
    """(colour index, (x, y)) of the first sprinkler colour (up to index limit) found on
    screen, or (None, None)."""
    height = shot.shape[0]
    sign = -1 if yaw in (2, 6) else 1   # source: the checks run the other way for yaw 2 and 6
    if beesmas:
        colours, safeties, blob_safeties = (BEESMAS_SPRINKLER_COLOURS, BEESMAS_SPRINKLER_SAFETIES,
                                            BEESMAS_SPRINKLER_BLOB_SAFETIES)
        blob_length = BEESMAS_SPRINKLER_BLOB_LENGTH
    else:
        colours, safeties, blob_safeties = (SPRINKLER_COLOURS, SPRINKLER_SAFETIES,
                                            SPRINKLER_BLOB_SAFETIES)
        blob_length = SPRINKLER_BLOB_LENGTH
    for index, colour in enumerate(colours[:limit + 1]):
        point = pixel_search(shot, colour, sign * height * safeties[index], height * blob_length,
                             height * 0.16, -sign * height * blob_safeties[index])
        if point:
            return index, point
    return None, None


def read_fog(shot, yaw, new_shot, beesmas):
    """The fog level from the sprinkler's colour, or None if it is not on screen. Any fog above 0
    is searched again on a fresh capture (new_shot()) for a colour at or below that level. Without
    Beesmas the third colour first reads as fog 3, like the original, so it settles on 2 and
    fog 3 only stands if that second look finds nothing."""
    index = sprinkler_colour_index(shot, yaw, beesmas)
    if index is None:
        return None
    fog = 3 if index == 2 and not beesmas else index
    if fog:
        again = sprinkler_colour_index(new_shot(), yaw, beesmas, fog)
        if again is not None:
            fog = again
    return fog


class TargetSense(SensePattern):
    """The Sense engine's input and pause helpers. Each cycle runs the buff watcher, then
    walks toward what the search thread last saw."""

    search_thread = None
    search_error = None
    # (frame number, target or None, points to avoid), written by the search thread only
    found = (0, None, [])

    def run(self):
        try:
            window = self.macro.robloxWindow
            self.w, self.h = window.mw, window.mh
            if self.search_error:
                error, self.search_error = self.search_error, None
                raise error
            self.look()
            self.scan()
            self.priority = target_priority()
            if self.priority == "x_flame" and boost["timers"]["new_x_flame"] != boost["x_flame_window"]:
                boost["x_flame_window"] = boost["timers"]["new_x_flame"]
                self.x_flame()
            shot = self.screenshot()
            seen = read_fog(shot, self.yaw, self.screenshot, self.macro.beesmas)
            if seen is not None:
                if boost["last_fog"] == seen:   # a change counts once it is seen twice in a row
                    boost["fog"] = seen
                boost["last_fog"] = seen
            self.start_search()
            if self.found[1]:
                route["after_target"] = True
                self.chase()
            else:
                self.sweep()
            self.hold()
        except SenseStopped:
            self.finish()
        except Exception:
            self.finish()   # the gather falls back to another pattern: don't leave keys held
            raise

    def finish(self):
        """Stop the search thread and let go of every key. Runs when the gather ends."""
        thread, self.search_thread = self.search_thread, None
        if thread:
            thread.stopping = True
            thread.join(1)
        super().finish()

    # --- the buff watcher ---

    def bar_icons(self):
        """The Scorching Star and X-Flame icons in the bar above the hotbar (520 x 26 px, 128 px
        above the bottom), as {name: (x, y)} top-left corners in screen pixels."""
        self.idle()
        window = self.macro.robloxWindow
        left, top = window.mx + round(self.w * 0.5 - 260), window.my + self.h - 128
        shot = captureRegionBGR(left, top, 520, 26)
        scale = shot.shape[1] / 520   # 2 on a retina display
        icons = {}
        for name, path in (("scorching", SCORCHING_ICON), ("x_flame", X_FLAME_ICON)):
            match = locateImageInScreen(path, shot, ICON_THRESHOLD, scales=[1.0])
            if match:
                icons[name] = (left + match[1][0] / scale, top + match[1][1] / scale)
        return icons

    def read_count(self, name, icon):
        """The stack count under an icon, or None if no digits were read. The box is read
        COUNT_READS times; the leading digit most reads agree on wins, then the longest read,
        then the most confident one. A box that looks the same as last time keeps that count."""
        x, y = icon
        dx, dy, width, height = COUNT_BOX
        region = (round(x + dx), round(y + dy), width, height)
        candidates = []
        for i in range(COUNT_READS):
            self.idle()
            crop = captureRegionBGR(*region)
            if i == 0:
                last = boost["count_reads"].get(name)
                if last and np.array_equal(last[0], crop):
                    return last[1]
                first_crop = crop
            for _, (text, confidence) in ocrRead(Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))):
                digits = re.sub("[^0-9]", "", text.translate(OCR_DIGITS))
                if digits:
                    candidates.append((digits, len(digits), digits[0], float(confidence)))
        if not candidates:
            return None
        lead = Counter(c[2] for c in candidates).most_common(1)[0][0]
        count = int(max((c for c in candidates if c[2] == lead), key=lambda c: (c[1], c[3]))[0])
        boost["count_reads"][name] = (first_crop, count)
        return count

    def scan(self):
        """The bag, then the Precision, Scorching Star and X-Flame icons start, restart and
        stop the timers."""
        # full_bag runs for 10 s once the bag is full or nothing is being collected. The original
        # ends the gather when it runs out; Fuzzy's gather ends on its own backpack limit.
        full = self.macro.getBackpack() >= fieldSetting["backpack"]
        collecting = not full and self.pixel(round(self.w * 0.5 + 256), 39,
                                             round(self.w * 0.5 + 276), 44, 0xFFFFFF, 5)
        if full or not collecting:
            if not boost["bag_timer_started"]:
                start_timer("full_bag", BAG_FULL_SECONDS)
                boost["bag_timer_started"] = True
        else:
            stop_timer("full_bag")
            boost["bag_timer_started"] = False

        # Scorching Star's and X-Flame's icons sit in the bar above the hotbar while they are
        # ready, with their stack counts under them. When an icon goes, that ability is on
        # cooldown and its count starts again from 0.
        icons = self.bar_icons()
        if "scorching" in icons:
            for name in ("scorching_star_cd", "scorching_star", "get_targets", "build_flames"):
                stop_timer(name)
            boost["scorching_ready"] = True
            count = self.read_count("scorching", icons["scorching"])
            if count is not None:   # a failed read keeps the last count
                boost["scorching_count"] = count
        elif boost["scorching_ready"]:
            boost["scorching_ready"] = False
            start_timer("scorching_star_cd", SCORCHING_STAR_COOLDOWN)
            start_timer("scorching_star", SCORCHING_STAR_SECONDS)
            start_timer("get_targets", self.macro.setdat["target_sense_scorch_get_marks"])
            start_timer("build_flames", self.macro.setdat["target_sense_build_flames"])
            boost["scorching_count"] = 0

        if "x_flame" in icons:
            stop_timer("x_flame_cd")
            boost["x_flame_ready"] = True
            count = self.read_count("x_flame", icons["x_flame"])
            if count is not None:
                boost["x_flame_count"] = count
        elif boost["x_flame_ready"]:
            boost["x_flame_ready"] = False
            start_timer("x_flame_cd", X_FLAME_COOLDOWN)
            start_timer("new_x_flame", NEW_X_FLAME_SECONDS)
            boost["x_flame_count"] = 0

        # A new Token Link message restarts the octagon timers and the red hit cycle. The same
        # message seen again is told apart by its row: a newer one sits lower on screen.
        link = self.macro.blueTextImageSearch("tokenlink", 0.8)
        if link:
            row = link[1][1] / self.macro.robloxWindow.multi
            if not timer_running("token_link_found") or row > boost["link_row"] + TOKEN_LINK_NEW_ROW:
                start_timer("token_link_found", TOKEN_LINK_SECONDS)
                start_timer("token_link_found_recently", TOKEN_FREQUENCY * 1.5)
                start_timer("recollect_tokens", TOKEN_FREQUENCY)
                restart_hit_cycle()
            boost["link_row"] = row

        # The original restarts the Precision timer on every look that finds the icon.
        if any(self.icon_visible(path, ICON_THRESHOLD) for path in PRECISION_ICONS):
            seconds = PRECISION_SECONDS.get(str(field).replace("_", " ").lower(), PRECISION_DEFAULT_SECONDS)
            start_timer("precision", seconds - self.macro.setdat["target_sense_refresh_precision"])

    # --- the target finder ---

    def screenshot(self):
        self.idle()
        return self.capture()

    def capture(self):
        """The Roblox window as a BGR array in window pixels."""
        window = self.macro.robloxWindow
        shot = captureRegionBGR(window.mx, window.my, self.w, self.h)
        if shot.shape[:2] != (self.h, self.w):
            shot = cv2.resize(shot, (self.w, self.h), interpolation=cv2.INTER_NEAREST_EXACT)
        return shot

    def pick(self, priority, shot):
        """The target to walk to, or None, and the points to steer around."""
        now = time.monotonic()
        found = find_targets(shot, priority not in ("marks", "only_prec"), boost["fog"],
                             timer_running("scorching_star"))
        if any(found.values()):
            boost["targets_until"] = now + TARGETS_GRACE_SECONDS
            if not boost["hit_wait_started"]:
                boost["hit_wait_started"] = True
                start_timer("hit_wait", self.macro.setdat["target_sense_hit_wait"])
        elif now >= boost["targets_until"]:
            # nothing in sight for a moment: the no-hits and hits cycle starts over
            boost["hit_wait_started"] = False
            stop_timer("no_hit")
            stop_timer("get_hit")
        points, avoid = choose_targets(priority, found["orange"], found["violet"], found["green"],
                                       found["purple"], timer_running("hit_wait"), (self.w, self.h))
        if not points:
            return None, avoid
        return nearest(points, (self.w * 0.5, self.h * 0.5)), avoid

    def start_search(self):
        if self.search_thread is None or not self.search_thread.is_alive():
            self.found = (0, None, [])
            self.search_thread = threading.Thread(target=self.search, daemon=True)
            self.search_thread.stopping = False
            self.search_thread.start()

    def search(self):
        """The search thread: on every frame, pick a target with the priority the last buff
        check chose. The walk re-plans from each new frame."""
        thread = threading.current_thread()
        try:
            while not thread.stopping and not is_stopped():
                if is_paused():
                    time.sleep(0.1)
                    continue
                started = time.monotonic()
                target, avoid = self.pick(self.priority, self.capture())
                self.found = (self.found[0] + 1, target, avoid)
                time.sleep(max(0, started + SEARCH_TICK - time.monotonic()))
        except Exception as error:
            self.search_error = error   # the next cycle raises it, so the gather falls back
        finally:
            self.found = (self.found[0] + 1, None, [])

    # --- moving ---

    def hold(self, *letters):
        """Hold exactly these screen-direction keys (W A S D), releasing the rest."""
        keep = {letter.lower() for letter in letters}
        script = [f"{key.upper()}-" for key in "wasd" if key in self.held and key not in keep]
        script += [f"{letter}+" for letter in letters if letter.lower() not in self.held]
        self.keys(" ".join(script))

    def tiles(self, x, y):
        """Screen pixels to tiles from the player, for the camera pitch it gathers
        at: the camera looks down at an angle, so a pixel is longer near the top."""
        scale = y / self.h or 0.001
        factor = (24.4 - 5.8 * scale) / self.h
        return (x - self.w * 0.5) * factor, (y - self.h * 0.5) * factor

    def chase(self):
        """Walk to the newest target. Each new frame from the search thread replaces the walk
        with one planned from that frame, keeping keys that stay the same held. Ends at the
        target, when no target is in sight, or after CYCLE_SECONDS."""
        end = time.monotonic() + CYCLE_SECONDS
        frame, target, avoid = self.found
        while target:
            newer = lambda: self.found[0] != frame or time.monotonic() >= end
            if self.go_to(target, avoid, newer) or time.monotonic() >= end:
                return
            frame, target, avoid = self.found

    def go_to(self, target, avoid, until=None):
        """Short walk: the diagonal and the straight part, in the order the original picks,
        steering around the points to avoid. until() ends it early; returns False when it did."""
        return self.walk_to(self.tiles(*target), avoid, until)

    def walk_to(self, goal, avoid, until=None):
        """go_to for a point already in tiles from the player."""
        if abs(goal[0]) < 0.1 and abs(goal[1]) < 0.1:
            return True
        waypoints = [goal]
        obstacles = sorted((self.tiles(*spot) for spot in avoid),
                           key=lambda o: o[0] ** 2 + o[1] ** 2, reverse=True)
        for obstacle in obstacles:
            waypoint = detour(waypoints[0], obstacle, AVOID_RADIUS)
            if waypoint:
                waypoints.insert(0, waypoint)
        here = (0, 0)
        for waypoint in waypoints:
            dx, dy = waypoint[0] - here[0], waypoint[1] - here[1]
            here = waypoint
            if abs(dx) < 0.1 and abs(dy) < 0.1:
                continue
            key_x, key_y = ("D" if dx > 0 else "A"), ("S" if dy > 0 else "W")
            (major, long), (minor, short) = (((key_x, abs(dx)), (key_y, abs(dy))) if abs(dx) > abs(dy)
                                              else ((key_y, abs(dy)), (key_x, abs(dx))))
            diagonal = ((major, minor), short * 1.414)
            straight = ((major,), long - short)
            for letters, tiles in ((diagonal, straight) if short * 1.414 > long - short else (straight, diagonal)):
                if tiles <= 0:
                    continue
                self.hold(*letters)
                if not self.walk(tiles, until):
                    return False
        return True

    # --- no target: octagons for tokens, a diamond for goo ---

    def sweep(self):
        """One pass of the no-target route. Tokens are the default; once enough octagons are
        done inside the token timer it spreads goo (when its timer allows it) or, if not, goes
        back to the sprinkler. Each pass walks a corner of the shape or two legs of it."""
        if route["octagons"] >= OCTAGONS_BEFORE_GOO and timer_running("recollect_tokens"):
            route["token_active"] = False
            route["token_pass"] = 0
            if route["goo_pass"] or not timer_running("respread_goo"):
                self.spread_goo()
            else:
                self.stand_at_sprinkler()
        else:
            route["goo_active"] = False
            route["goo_pass"] = 0
            self.collect_tokens()

    def sprinkler_point(self):
        """The sprinkler's position on screen, or None. A miss lets go of the keys."""
        for _ in range(2):
            point = sprinkler_hit(self.screenshot(), self.yaw, self.macro.beesmas)[1]
            if point:
                return point
        self.hold()
        return None

    def walk_from_sprinkler(self, point, offset, avoid):
        """Walk to the spot offset (tiles) from the sprinkler seen at point."""
        goal = self.tiles(*point)
        self.walk_to((goal[0] + offset[0], goal[1] + offset[1]), avoid)

    def legs(self, first, second, tiles):
        """Two straight legs; a target seen after the first skips the second."""
        self.hold(*first)
        self.walk(tiles)
        if self.found[1] is None:
            self.hold(*second)
            self.walk(tiles)

    def stand_at_sprinkler(self):
        route["goo_active"] = False
        route["goo_pass"] = 0
        route["after_target"] = False
        point = self.sprinkler_point()
        if point:
            self.walk_from_sprinkler(point, (0, 0), [])

    def spread_goo(self):
        """One pass of the goo diamond. Every fourth pass (and the first one after chasing a
        target) goes to the next corner of the diamond around the sprinkler instead of walking
        two of its edges. Without a sprinkler in sight it walks the edges from where it is."""
        if not route["goo_active"]:
            start_timer("respread_goo", SPREAD_GOO_FREQUENCY)
        if route["goo_pass"] == 4:
            route["goo_pass"] = 0
        found = None
        if route["after_target"] or not route["goo_pass"]:
            route["after_target"] = False
            found = self.sprinkler_point()
            corner = CORNERS[route["goo_heading"] * 2 + 1]
            offset = (GOO_SPREAD_LENGTH * corner[0], GOO_SPREAD_LENGTH * corner[1])
            route["goo_heading"] = (route["goo_heading"] + 1) % 4
            if found:
                self.walk_from_sprinkler(found, offset, self.found[2])
            elif not route["goo_active"]:
                self.walk_to(offset, [])
        if route["goo_pass"] or not found:
            heading = route["goo_heading"] * 2 + 1
            route["goo_heading"] = (route["goo_heading"] + 1) % 4
            self.legs(HEADINGS[heading], HEADINGS[(heading + 2) % 8], GOO_SPREAD_LENGTH * 0.5)
        route["goo_active"] = True
        route["goo_pass"] += 1

    def collect_tokens(self):
        """One pass of a token octagon. The first pass of each octagon picks its size and goes
        to its next corner around the sprinkler; the other seven walk two edges each."""
        if not route["token_active"]:
            start_timer("recollect_tokens", TOKEN_FREQUENCY)
            route["octagons"] = 0
        if route["token_pass"] == 8:
            route["token_pass"] = 0
        if route["token_pass"] == 0:
            route["last_diameter"] = route["diameter"]
            route["diameter"] += 1
            route["octagons"] += 1
            linked = timer_running("token_link_found_recently")
            if route["diameter"] == 3 and not linked:
                route["diameter"] = 4
                route["octagons"] += 1
            if route["diameter"] == 7 and not linked:
                route["diameter"] = 0
                route["octagons"] += 1
            if route["diameter"] == 8:
                route["diameter"] = 0
        found = None
        if route["after_target"] or not route["token_pass"]:
            route["after_target"] = False
            found = self.sprinkler_point()
            diameter = TOKEN_DIAMETERS[route["diameter"]]
            if found:
                route["token_heading"] = (route["token_heading"] + 1) % 8
                corner = CORNERS[route["token_heading"]]
                route["token_x"], route["token_y"] = corner[0] * diameter, corner[1] * diameter
                self.walk_from_sprinkler(found, (route["token_x"], route["token_y"]), self.found[2])
            elif not route["token_active"]:
                self.walk_to((route["token_x"], route["token_y"]), self.found[2])
            else:
                # no sprinkler: move by what the corner changes by when the size changes
                corner = CORNERS[route["token_heading"]]
                last = TOKEN_DIAMETERS[route["last_diameter"]]
                route["token_heading"] = (route["token_heading"] + 1) % 8
                self.walk_to((route["token_x"] - corner[0] * last, route["token_y"] - corner[1] * last), [])
        if route["token_pass"] or not found:
            heading = route["token_heading"]
            route["token_heading"] = (heading + 1) % 8
            self.legs(HEADINGS[heading], HEADINGS[(heading + 1) % 8],
                      TOKEN_DIAMETERS[route["diameter"]] * 0.202)
        route["token_active"] = True
        route["token_pass"] += 1

    def x_flame(self):
        """X-Flame move: the camera turns left eight times (one full circle) in
        pairs, with two steps back between them. The original has this move but the source that
        calls it is missing from the reference; it runs once per new X-Flame window."""
        def turns(count):
            for i in range(count):
                if i:
                    self.wait_ms(50)
                self.idle()
                self.macro.keyboard.press(rotleft)

        def step_back():
            self.hold("S")
            self.walk(0.6)
            self.hold()

        self.hold()
        self.wait_ms(500)
        turns(2)
        step_back()
        self.wait_ms(450)
        turns(2)
        self.wait_ms(450)
        turns(2)
        step_back()
        self.wait_ms(450)
        turns(2)


if "boost" not in globals():
    boost = {"timers": {}, "bag_timer_started": False, "scorching_ready": True,
             "x_flame_ready": True, "scorching_count": 0, "x_flame_count": 0, "count_reads": {},
             "x_flame_window": None, "fog": 0, "last_fog": 0,
             "targets_until": 0, "hit_wait_started": False, "link_row": 0}
if "route" not in globals():
    # The route's state. A pass count of 0 is the pass that goes to the sprinkler; "heading"
    # is the corner of the shape the next pass uses. The first octagon offset is (1, 1) until
    # a sprinkler sets it.
    route = {"goo_heading": 0, "goo_pass": 0, "goo_active": False,
             "token_heading": 0, "token_pass": 0, "token_active": False,
             "diameter": 0, "last_diameter": 0, "octagons": 0, "token_x": 1, "token_y": 1,
             "after_target": False}

yaw = field_yaws.get(str(field).replace("_", " ").lower(), 0)
setPatternYaw(yaw)
if "sense" not in globals():
    sense = TargetSense(self, tcfbkey, tclrkey, afcfbkey, afclrkey, rotup, sc_space)
    sense.yaw = yaw
sense.run()


def onGatherEnd():
    sense.finish()
