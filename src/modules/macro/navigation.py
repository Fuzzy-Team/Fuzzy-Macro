import os
import sys
import numpy as np
import modules.controls.mouse as mouse
import modules.misc.appManager as appManager
# path files run by runPath use time and sleep
from modules.controls.sleep import is_stopped, pause_aware_time as time, paused_seconds, sleep  # noqa: F401
from modules.misc.docs import guide
from modules.macro.game_data import (
    fieldFaceNorthKeys,
    HIVE_HUB_PLACE_ID,
    REJOIN_COLOR_PERCENT,
    REJOIN_COLOR_TOLERANCE,
    hiveHubStartLocationOffsets,
)
# Custom paths run with this module's globals.
from modules.screen.color_check import get_sample_colors, percent_pixels_similar_to_color  # noqa: F401
from modules.screen.screenshot import mssScreenshotNP

#the paths/field_to_field routes that a gather may use to walk on to the next field, with their length in tiles.
#Not listed: Coconut and Pepper, pairs too far apart to beat a reset, and pairs without a walk that arrives every time
FIELD_WALKS = {
    "pine tree": {"rose": 100, "pumpkin": 38.5, "cactus": 44.5},
    "rose": {"sunflower": 46},
    "spider": {"mushroom": 36.5, "bamboo": 45.5, "strawberry": 64},
    "strawberry": {"mushroom": 40, "spider": 45, "cactus": 83},
    "cactus": {"pumpkin": 28.5, "pine tree": 45, "strawberry": 33.5, "rose": 95},
    "pumpkin": {"cactus": 33, "pine tree": 34.5, "strawberry": 71},
    "stump": {"pineapple": 46},
    "bamboo": {"dandelion": 103, "strawberry": 105, "spider": 46.5, "blue flower": 42.5, "mushroom": 103},
    "blue flower": {"dandelion": 58, "mushroom": 92},
    "mushroom": {"dandelion": 33.5, "sunflower": 50, "blue flower": 90.5},
    "dandelion": {"mushroom": 33.5, "blue flower": 58},
    "clover": {"dandelion": 50},
    "sunflower": {"dandelion": 59, "mushroom": 37.5},
}
#the tiles of paths/planter_to_center, from where a planter was placed. Planters without a path are placed at the center
PLANTER_TO_CENTER = {
    "bamboo": 21.5,
    "blue flower": 23,
    "mushroom": 19,
    "pine tree": 19.5,
    "pumpkin": 18.5,
    "rose": 18,
    "spider": 19,
    "strawberry": 17.5,
    "sunflower": 17.5,
}
#the planter spot in Cactus is at an open edge, so the player isn't always in the same place after it
NO_PLANTER_WALKS = frozenset({"cactus"})
#the same for paths/place_to_field, from where the player stands after a task that isn't a gather
PLACE_WALKS = {
    "treat dispenser": {"pineapple": 25},
    "blueberry dispenser": {"blue flower": 38},
    "mother bear": {"sunflower": 20},
    "black bear": {"sunflower": 32, "dandelion": 61, "mushroom": 64},
    "panda bear": {"blue flower": 14},
    "mondo": {"mountain top": 27.5},
    "mountain booster": {"mountain top": 34},
}
#the fields that paths/place_to_field/mondo glides to, and where else those glides can start from
GLIDES = ("bamboo", "blue flower", "clover", "dandelion", "mushroom", "spider", "strawberry", "sunflower")
GLIDE_STARTS = {"mondo": [], "mountain top": ["field_to_field/mountain top/glide start"],
                "mountain booster": ["place_to_field/mountain booster/glide start"]}
#places with a route to the Red Cannon through the Blue Portal, which takes about PORTAL_SECONDS to reach any field
PORTAL_STARTS = ("blueberry dispenser",)
PORTAL_SECONDS = 13
#places to stay at after a task, because there is a way on from them
SHORTCUT_PLACES = frozenset(PORTAL_STARTS) | frozenset(PLACE_WALKS)
#a reset takes about 8 seconds and the cannon and its flight about 10 more, so a longer walk isn't worth it
LONGEST_WALK_SECONDS = 15
GLIDE_SPEED = 70 #studs/s in the game's glider script. It doesn't change with movespeed
GLIDE_HEADINGS = ("s", "sw", "w", "nw", "n", "ne", "e", "se") #one "." apart


class NavigationMixin:
    #run a path. Choose automater over python if it exists
    #file must exist: if set to False, will not attempt to run the file if it doesnt exist
    def runPath(self, name, fileMustExist = True):
        ws = self.setdat["movespeed"]  # read by path files
        path = f"../paths/{name}"
        if sys.platform == "darwin" and os.path.exists(path+".workflow"):
            os.system(f"/usr/bin/automator {path}.workflow")
        else:
            pyPath = f"{path}.py"
            if not fileMustExist and not os.path.isfile(pyPath): return
            # A path may set result when its caller needs a success value.
            namespace = locals()
            with open(pyPath) as path_file:
                exec(path_file.read(), globals(), namespace)
            return namespace.get("result")

    def faceDirection(self, field, dir):
        keys = fieldFaceNorthKeys[field]
        if dir == "from north": #back to how the player faces after landing in the field
            keys = ["." if x == "," else "," for x in keys or []]
        elif dir == "south": #invert the keys
            if keys is None:
                keys = ["."]*4
            elif len(keys) == 4:
                keys = None
            else:
                keys = ["." if x == "," else "," for x in keys]
        
        if keys is not None:
            for k in keys:
                self.keyboard.press(k)

    #run the path to go to a field
    #faceDir what direction to face after landing in a field (default, north, south)
    #returns False if the field couldn't be reached (joining Hive Hub failed)
    def goToField(self, field, faceDir = "default", startLocation = "center", usePrivateServer = None):
        # Accept a string or a list/tuple of tokens/words and normalize to a
        # single field name (e.g. ["blue", "flower"] -> "blue flower").
        if isinstance(field, (list, tuple)):
            field = " ".join([str(f) for f in field])

        # Normalize field name to handle both space and underscore formats
        normalized_field = str(field).replace('_', ' ').strip()
        self.location = normalized_field
        if normalized_field == "hive hub":
            startLocation = str(startLocation or "center").replace("_", " ").strip().lower()
            if startLocation not in hiveHubStartLocationOffsets:
                startLocation = "center"
            if not self.rejoin(
                rejoinMsg="Travelling: Hive Hub",
                placeId=HIVE_HUB_PLACE_ID,
                claimHive=False,
                usePrivateServer=bool(self.setdat.get("hive_hub_private_server", False)) if usePrivateServer is None else usePrivateServer,
            ):
                self.location = "spawn"
                return False
            # rejoin() resets location to "spawn"; we are in Hive Hub now.
            self.location = normalized_field
            if is_stopped():
                return False
            #HIVE HUB PATH
            self.enableShiftLock()
            try:
                for key, seconds in (
                    ("w", 6),
                    ("d", 0.5),
                    ("w", 1.25),
                    ("a", 0.5),
                ):
                    if is_stopped():
                        return False
                    self.keyboard.press(key, seconds)
                for key in (".", ".", "o", "o", "o", "o"):
                    if is_stopped():
                        return False
                    self.keyboard.press(key)
                for key, seconds in hiveHubStartLocationOffsets[startLocation]:
                    if is_stopped():
                        return False
                    self.keyboard.press(key, seconds)
                if is_stopped():
                    return False
            finally:
                self.releaseShiftLock()
            return True
        #walked fields start at the foot of the ramp (see travelToField) instead of at the cannon
        if self.runPath(f"{'ramp' if self.walksToField(normalized_field) else 'cannon'}_to_field/{normalized_field}") is False:
            return False
        if is_stopped():
            return False
        if faceDir != "default":
            self.faceDirection(normalized_field, faceDir)
        return True

    #after a planter is placed the player stands at its spot and location is "planter <field>".
    #paths/field_to_field/<from>/<to>.py starts at the center of <from> and ends in <to>, facing north all the way
    def directPath(self, field, start=None):
        """The route to the next planter's field from the planter in start, or the last one placed. None when going home
        first is faster or the only way."""
        if not self.setdat.get("walk_between_fields", False):
            return None
        if start is None:
            if not self.location.startswith("planter "):
                return None
            start = self.location[len("planter "):]
        tiles = FIELD_WALKS.get(start, {}).get(field)
        if tiles is None or {start, field} & NO_PLANTER_WALKS or (f"planter {start}", field) in self.failedFieldWalks:
            return None
        if not self.walkIsWorthIt(PLANTER_TO_CENTER.get(start, 0) + tiles):
            return None
        return f"field_to_field/{start}/{field}"

    def walkDirectToField(self, field):
        """Walk from the planter spot to the center of its field, then straight to another field. Ends facing north.
        False when stopped, or paused on the way, as the player may have been moved."""
        start = self.location[len("planter "):]
        pausedBefore = paused_seconds()
        self.location = field
        for route in ([f"planter_to_center/{start}"] if start in PLANTER_TO_CENTER else []) + [f"field_to_field/{start}/{field}"]:
            self.runPath(route)
            if is_stopped():
                return False
        return paused_seconds() == pausedBefore

    def walkIsWorthIt(self, tiles, limit=LONGEST_WALK_SECONDS):
        """Whether a walk takes at most limit seconds at the current movespeed."""
        try:
            speed = float(self.setdat.get("movespeed", 28) or 28)
        except (TypeError, ValueError):
            speed = 28.0
        return speed > 0 and tiles * 4 / speed <= limit

    #(start, field) walks that didn't end in the field, so each is only tried once per run
    failedFieldWalks = frozenset()
    walksInARow = 0 #gathers reached by walking on since the last trip from the hive
    stayedAt = (None, 0) #the location stayAt() was called with, and how long the macro had been paused by then
    collectSteps = 0 #steps collect() took past the end of its path to find the prompt

    def stayAt(self, location):
        """Stay where a task ended, for the next gather to go on from there."""
        self.location = location
        self.stayedAt = (location, paused_seconds())

    def movedSinceStay(self):
        """Whether the player died, or may have been moved during a pause, after stayAt()."""
        location, paused = self.stayedAt
        return self.location.startswith(("center ", "place ", "planter ")) and bool(
            (location == self.location and paused_seconds() > paused) or self.diedAwayFromHive())

    def diedAwayFromHive(self):
        """Whether the player just died. The message is only there for a few seconds, and after it the hive's prompt shows."""
        return bool(self.blueTextImageSearch("died") or self.isMakeHoneyPrompt())

    def awayForWalk(self):
        """The place or field the player stayed at to walk on from, or None."""
        kind, _, start = self.location.partition(" ")
        return start if kind in ("center", "place") else None

    def fieldWalk(self, field):
        """The fastest routes to run one after the other to a field from where the last task ended, at a place or the center
        of a field. Empty for the same field. None when going home first is faster or the only way."""
        start = self.awayForWalk()
        if start is None or (start, field) in self.failedFieldWalks:
            return None
        if start == field:
            return []
        if start in GLIDE_STARTS and field in GLIDES:
            return [*GLIDE_STARTS[start], f"place_to_field/mondo/{field}"]
        atPlace = self.location.startswith("place ")
        portal = atPlace and start in PORTAL_STARTS and field != "hive hub" and not self.walksToField(field)
        tiles = (PLACE_WALKS if atPlace else FIELD_WALKS).get(start, {}).get(field)
        if tiles is not None and self.walkIsWorthIt(tiles, PORTAL_SECONDS if portal else LONGEST_WALK_SECONDS):
            return [f"{'place' if atPlace else 'field'}_to_field/{start}/{field}"]
        if portal:
            return [f"to_cannon/{start}", f"cannon_to_field/{field}"]
        return None

    def glide(self, *legs):
        """Jump off a ledge facing south and fly legs of (heading, studs), then drop. Ends facing north."""
        facing = 0
        def turnTo(heading):
            nonlocal facing
            turn = (GLIDE_HEADINGS.index(heading) - facing + 4) % 8 - 4
            for _ in range(abs(turn)):
                self.keyboard.press("." if turn > 0 else ",")
            facing += turn
        try:
            self.keyboard.keyDown("w", False)
            self.keyboard.slowPress("space")
            sleep(0.4) #the glider only opens once the player is falling
            self.keyboard.slowPress("space")
            end = time.time()
            for heading, studs in legs:
                turnTo(heading)
                end += studs / GLIDE_SPEED #the turns count too, as the glider flies on
                sleep(end - time.time())
                if is_stopped():
                    return
            self.keyboard.slowPress("space")
        finally:
            self.keyboard.keyUp("w", False)
        if is_stopped():
            return
        sleep(1.5)
        if is_stopped():
            return
        turnTo("n")

    def walkToNextField(self, routes, field):
        """Run routes from fieldWalk(). Ends like goToField(). False when stopped or a route missed a prompt."""
        self.location = field
        for route in routes:
            if self.runPath(route) is False or is_stopped():
                return False
        #the cannon lands facing the default way already. Walks and glides end facing north
        if not (routes and routes[-1].startswith("cannon_to_field/")):
            self.faceDirection(field, "from north")
        return not is_stopped()

    def moveMouseToDefault(self):
        # On macOS, touching the top of the screen can leave Roblox's fullscreen bar stuck open over the
        # honey and pollen counters. Moving onto the bar and off again closes it.
        if sys.platform == "darwin":
            mouse.moveTo(self.robloxWindow.mx+370, self.robloxWindow.my+10)
        mouse.moveTo(self.robloxWindow.mx+370, self.robloxWindow.my+self.robloxWindow.yOffset+110)

    def _stepCamera(self, target, current, low, high, upKey, downKey):
        try:
            target = int(target)
        except (TypeError, ValueError):
            target = 0
        target = max(low, min(high, target))
        try:
            current = int(current)
        except (TypeError, ValueError):
            current = 0

        delta = target - current
        if delta == 0:
            return target
        key = upKey if delta > 0 else downKey
        for _ in range(abs(delta)):
            try:
                self.keyboard.keyDown(key, False)
                time.sleep(0.01)
            finally:
                self.keyboard.keyUp(key, False)
            time.sleep(0.01)
        return target

    def setCameraPitch(self, target_pitch, current_pitch=0):
        """
        Adjust camera pitch with PageUp/PageDown.
        Higher pitch = look up. Practical range: about -6..3.
        """
        return self._stepCamera(target_pitch, current_pitch, -6, 3, "pageup", "pagedown")

    def setCameraZoom(self, target_zoom, current_zoom=0):
        """
        Adjust camera zoom with I/O. Higher zoom = more zoomed out (O).
        Range 0..5.
        """
        return self._stepCamera(target_zoom, current_zoom, 0, 5, "o", "i")

    #Mushroom is reached on foot from the ramp. The cannon lands in the wrong place.
    #Other fields walk too when Walk to Fields is on and they have a ramp path.
    def walksToField(self, field):
        field = str(field).replace("_", " ").strip()
        return field == "mushroom" or (
            self.setdat.get("walk_to_fields", False)
            and os.path.isfile(f"../paths/ramp_to_field/{field}.py")
        )

    #get ready for goToField: the cannon, or the foot of the ramp when the field is walked to
    #walk: go to the ramp whatever the field is, for places outside the fields that have their own ramp path
    def travelToField(self, field, context="Travel", resetIfAway=True, convertOnReset=False, walk=False):
        if not walk and not self.walksToField(field):
            return self.travelViaCannon(context, resetIfAway, convertOnReset)
        if resetIfAway and self.location != "spawn":
            self.logger.webhook("", f"Returning to hive before {context.lower()}", "light blue")
            if not self.reset(convert=convertOnReset):
                return False
        self.lineUpWithRamp()
        return not is_stopped()

    #walk from the hive to the foot of the ramp (distances in tiles)
    def walkToRamp(self):
        if self.cannonFromHive:
            self.keyboard.tileWalk("w", 5)
            self.keyboard.tileWalk("d", 9.2 * self.setdat["hive_number"] - 4)
        else:
            #reset couldn't find the hive and left us in front of slot 3, already a little forward
            self.keyboard.tileWalk("w", 1.4)
            self.keyboard.tileWalk("d", 9.2 * 3 - 4)

    #the walking routes start at the side of the ramp. Haste that runs out on the way stops the walk short of it,
    #so keep walking against it
    def lineUpWithRamp(self):
        self.walkToRamp()
        self.keyboard.tileWalk("d", 5)

    def cannon(self, allowHiveResync = True, allowRejoin = True):
        def detect_rejoin_mode_color():
            try:
                if not appManager.isAppFocused("Roblox"):
                    return None
                percent_threshold = REJOIN_COLOR_PERCENT
                color_tolerance = REJOIN_COLOR_TOLERANCE
                sample_colors = get_sample_colors()
                if not sample_colors:
                    return None
                arr = mssScreenshotNP(
                    int(self.robloxWindow.mx),
                    int(self.robloxWindow.my),
                    int(self.robloxWindow.mw),
                    int(self.robloxWindow.mh),
                )
                if arr is None or arr.ndim != 3 or arr.shape[2] < 3:
                    return None
                rgb = arr[..., :3][..., ::-1]
                small = rgb[::max(1, rgb.shape[0] // 120), ::max(1, rgb.shape[1] // 120), :].astype(np.int32)
                total = small.shape[0] * small.shape[1]
                if not total:
                    return None
                tol2 = int(color_tolerance) * int(color_tolerance)
                for col in sample_colors:
                    delta = small - np.array(col, dtype=np.int32)
                    dist2 = np.sum(delta * delta, axis=2, dtype=np.int64)
                    pct = float(np.sum(dist2 <= tol2)) / float(total)
                    if pct >= percent_threshold:
                        return col
            except Exception:
                pass
            return None

        try:
            max_attempts = int(self.setdat.get("max_cannon_attempts", 3))
        except (TypeError, ValueError):
            max_attempts = 3
        max_attempts = max(1, max_attempts)
        try:
            hive_resync_attempts = int(self.setdat.get("cannon_hive_resync_attempts", 0))
        except (TypeError, ValueError):
            hive_resync_attempts = 0
        hive_resync_attempts = max(0, hive_resync_attempts)
        if hive_resync_attempts >= max_attempts:
            hive_resync_attempts = max(0, max_attempts - 1)
        first_attempt_color = None
        for i in range(max_attempts):
            self.walkToRamp()
            #one more second toward the ramp so the jump lands on it
            self.keyboard.walk("d", 1)
            #jump onto the ramp and keep walking right until the cannon prompt shows
            try:
                self.keyboard.keyDown("d", False)
                self.keyboard.keyDown("space", False)
                time.sleep(0.1)
                self.keyboard.keyUp("space", False)
                self.keyboard.tileWait(2)
                self.keyboard.keyDown("w", False)
                self.keyboard.tileWait(1.5)
                self.keyboard.keyUp("w", False)
                foundCannon = False
                startTime = time.time()
                lastJump = startTime
                while time.time() - startTime < 20:
                    pauseStart = time.time()
                    wasPaused = self.run is not None and self.run.value == 6
                    if self.checkPauseAndWait():
                        return False
                    if wasPaused:
                        startTime += time.time() - pauseStart
                        lastJump = time.time()
                        self.keyboard.keyDown("d", False)
                    if self.isBesideEImage("cannon"):
                        foundCannon = True
                        break
                    #the prompt shows about 2 seconds after a jump that landed on the ramp. Without it the jump
                    #missed and the character is pressed against the ramp, so jump again
                    if time.time() - lastJump > 3:
                        self.keyboard.keyDown("space", False)
                        time.sleep(0.1)
                        self.keyboard.keyUp("space", False)
                        lastJump = time.time()
            finally:
                for key in ("space", "w", "d"):
                    self.keyboard.keyUp(key, False)
            #check the cannon wasn't overrun
            if foundCannon:
                for _ in range(9):
                    time.sleep(0.5)
                    if self.isBesideEImage("cannon"):
                        return True
                    self.keyboard.tileWalk("a", 1.5)
            lastAttempt = hive_resync_attempts if allowHiveResync and hive_resync_attempts else max_attempts
            help_line = guide("troubleshooting/wrong-place") if i + 1 >= lastAttempt else ""
            self.logger.webhook("Notice", f"Could not find cannon (attempt {i + 1}/{max_attempts}){help_line}", "orange", "screen")
            detected_color = detect_rejoin_mode_color()
            if allowHiveResync and hive_resync_attempts and i + 1 >= hive_resync_attempts:
                if self.resyncHiveSlotFromHive():
                    return self.cannon(allowHiveResync=False, allowRejoin=allowRejoin)
                self.logger.webhook("", "Hive slot recheck failed; rejoining", "orange", "screen")
                if allowRejoin and self.rejoin():
                    return self.cannon(allowHiveResync=False, allowRejoin=False)
                return False

            if i < max_attempts - 1:
                first_attempt_color = detected_color
                if detected_color is not None:
                    retries_left = max_attempts - (i + 1)
                    retry_label = "time" if retries_left == 1 else "times"
                    self.logger.webhook("", f"Detected light/dark-mode screen while searching for cannon. Resetting and retrying cannon search ({retries_left} {retry_label} remaining).", "orange", "screen")
                self.reset(convert=False)
                continue

            if detected_color is not None and first_attempt_color is not None and tuple(detected_color) == tuple(first_attempt_color):
                self.logger.webhook("", "Detected the same light/dark-mode color again after reset while searching for cannon. Rejoining.", "orange", "screen")
            elif detected_color is not None:
                self.logger.webhook("", "Detected light/dark-mode screen again while searching for cannon. Rejoining.", "orange", "screen")
            self.logger.webhook(
                "Notice",
                f"Failed to reach cannon after {max_attempts} attempts" + ("; rejoining" if allowRejoin else "; aborting travel"),
                "red",
                ping_category="ping_critical_errors",
            )
            if allowRejoin and self.rejoin():
                return self.cannon(allowHiveResync=False, allowRejoin=False)
            return False

    def travelViaCannon(self, context="Travel", resetIfAway=True, convertOnReset=False):
        if resetIfAway and self.location != "spawn":
            self.logger.webhook("", f"Returning to hive before {context.lower()}", "light blue")
            if not self.reset(convert=convertOnReset):
                return False
        if self.cannon():
            return True
        if is_stopped():
            return False
        self.logger.webhook(
            f"{context}: aborted",
            "Could not confirm cannon access before travel",
            "red",
            "screen",
            ping_category="ping_critical_errors",
        )
        return False

    #pause-aware movement hold for the given milliseconds
    def sleepMSMove(self, key, time):
        if is_stopped():
            return
        self.keyboard.press(key, time/1000)
