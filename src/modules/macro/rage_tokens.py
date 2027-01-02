"""Walk to Rage Tokens during an Ant Challenge, without leaving the fighting spot's surroundings."""
import math

from modules.controls.sleep import is_stopped, sleep
from modules.misc import ai_gather_common as agc

TOKENS = ("Rage Token", "Duped Rage Token")
CONFIDENCE = 0.3
SPRINKLER_CONFIDENCE = 0.6
SPRINKLER_RANGE = 16.0
# tiles from the fighting spot, which is near the wall behind the player
SIDE = 6.0
AHEAD = 8.0
BEHIND = 0.5
ARRIVED = 0.3
DUPED_WAIT = 1.1       # a duplicated token triggers after a second under it
MAX_CORRECTION = 3.0   # a bigger one means the sprinkler seen is not ours


class RageTokenHunter:
    def __init__(self, viewport, keyboard):
        """Loads the AI Gather token models. Raises when they aren't installed or don't load."""
        if not any((agc.MODEL_DIR / f"token_detection_standard{end}").exists() for end in (".onnx", ".mlmodelc")) \
                or not agc.resolve_sprinkler_model(download=False)[0]:
            raise FileNotFoundError("the AI Gather models are not installed")
        self.runtime = agc.initialise_token_runtime(viewport, "auto", "rage_tokens", lambda _message: None)
        self.keyboard = keyboard
        self.x = self.y = 0.0   # tiles (right, ahead) walked from the fighting spot
        self.home = None        # where the sprinkler is seen from the fighting spot

    def start(self):
        """Call on the fighting spot, once the camera is set."""
        self.home = self._sprinkler()

    def close(self):
        session = self.runtime.get("capture", {}).get("session")
        if session is not None:
            session.close()

    def step(self):
        """Walk to the nearest Rage Token in reach, or back when there is none. Returns whether it walked."""
        target = self._nearest_token()
        if target:
            tx, ty, name = target
            self._walk(tx, ty)
            if name.startswith("Duped"):
                sleep(DUPED_WAIT)
            return True
        if math.hypot(self.x, self.y) <= ARRIVED:
            return False
        self._walk(-self.x, -self.y)
        self._correct_drift()
        return True

    def _nearest_token(self):
        frame, detections, _timings = agc.scan_token_frame(self.runtime, 0.02, CONFIDENCE)
        if frame is None:
            return None
        found = []
        for box, class_id, _confidence in detections:
            name = agc.LABELS_TOKENS.get(class_id)
            if name not in TOKENS:
                continue
            center = agc.model_point_to_capture(self.runtime, (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
            tx, ty = agc.relative_distance(*center, self.runtime["homography"])
            in_reach = abs(self.x + tx) <= SIDE and -BEHIND <= self.y + ty <= AHEAD
            if in_reach and math.hypot(tx, ty) > ARRIVED:
                found.append((math.hypot(tx, ty), tx, ty, name))
        return min(found)[1:] if found else None

    def _walk(self, tx, ty):
        moved_x, moved_y, _interrupted = agc.interruptible_movement(
            self.keyboard, tx, ty, "w", "s", "a", "d", should_stop=is_stopped)
        self.x += moved_x
        self.y += moved_y

    def _sprinkler(self):
        found = agc.find_sprinkler(self.runtime, confidence_threshold=SPRINKLER_CONFIDENCE,
                                   max_distance=SPRINKLER_RANGE)
        return found[:2] if found else None

    def _correct_drift(self):
        """Walks add up small errors. Where the sprinkler can be seen, line it up as it was at the start."""
        seen = self._sprinkler() if self.home else None
        if not seen:
            return
        tx, ty = seen[0] - self.home[0], seen[1] - self.home[1]
        if ARRIVED < math.hypot(tx, ty) <= MAX_CORRECTION:
            # this only puts the player back, so the tracked position stays where it is
            agc.interruptible_movement(self.keyboard, tx, ty, "w", "s", "a", "d", should_stop=is_stopped)
