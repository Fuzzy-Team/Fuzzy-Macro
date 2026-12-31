import os
from typing import Dict, List, Tuple, Set, Optional

import cv2
import numpy as np
from PIL import Image

import modules.controls.mouse as mouse
from modules.controls.sleep import is_stopped, pause_aware_time as time, paused_seconds, wait_while_paused
from modules.logging import terminal
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP
from modules.screen.ocr import ocrRead, readBlueText
from modules.misc.imageManipulation import adjustImage
from modules.screen.imageSearch import locateImageOnScreen
from modules.screen.robloxWindow import RobloxWindowBounds

# reward icons, one folder per memory match type: <type>/<reward name>.webp
REWARD_TEMPLATE_DIR = "./images/memorymatch"

class MemoryMatch:
    """Memory Match game solver with lag compensation."""
    
    TILE_SIZE = (50, 30)
    TILE_OFFSET = (-30, -20)
    GRID_OFFSETS = {
        "extreme": (40, 0),
        "winter": (40, 0),
        "default": (0, 0)
    }
    GRID_SIZES = {
        "extreme": (5, 4),
        "winter": (5, 4),
        "default": (4, 4)
    }
    MAX_WAIT_TIME = 3.0
    # A mismatched tile is only fully open for about half a second, so two looks must fit well inside that.
    TILE_LOOK_GAP = 0.1
    # Average colour difference between two tiles. The same reward stays under 4, different ones start at about 9.
    SAME_FACE_LIMIT = 6
    # A face-down tile is one flat colour. An open one is far above this.
    FLAT_TILE_SPREAD = 6
    CLICK_DELAY = 0.3
    MOVE_DELAY = 0.2
    TURN_DELAY = 0.8
    MOUSE_MOVE_OFFSET = 190
    MIN_ATTEMPTS = 3
    MAX_ATTEMPTS = 10
    DEFAULT_ATTEMPTS = 10
    REWARD_MATCH_THRESHOLD = 0.58
    
    def __init__(self, robloxWindow: RobloxWindowBounds):
        self.robloxWindow = robloxWindow
        # The face of every tile read so far in the current game, by tile index.
        self.faces: Dict[int, np.ndarray] = {}
        # Optional templates for identifying selected reward types (loaded lazily per mode).
        self.reward_templates_by_type = {}
        self.reward_templates = {}
        # Whether the last attempt count came from OCR or the DEFAULT_ATTEMPTS fallback.
        self.used_default_attempts = False

    def _click_tile(self, x: int, y: int) -> None:
        if wait_while_paused() or is_stopped():
            return
        mouse.moveTo(x, y, self.MOVE_DELAY)
        time.sleep(self.CLICK_DELAY)
        if is_stopped():
            return
        mouse.click()

    def _open_tile(self, x: int, y: int, first: Optional[Tuple[int, int]] = None) -> Tuple[bool, Optional[Image.Image]]:
        """Click a tile. Returns whether it opened, and its face if that could be read.

        `first` is where the first tile of the turn is, when this is the second one.
        """
        # A tile still showing from the last turn ignores the click, so let it close first.
        self._wait_until_face_down(x, y)
        for _ in range(2):  # a click the game missed leaves the tile face down, so click once more
            self._click_tile(x, y)
            if is_stopped():
                return False, None
            time.sleep(0.1)
            if wait_while_paused() or is_stopped():
                return False, None
            # Move the mouse out of the way
            mouse.moveTo(self.robloxWindow.mx + self.robloxWindow.mw // 2,
                         self.robloxWindow.my + self.robloxWindow.mh // 2 - self.MOUSE_MOVE_OFFSET)
            opened, tile_image = self._read_face(x, y)
            if opened or is_stopped():
                return opened, tile_image
            # The first tile only closes after a second one opened, so this click did count and both have closed since.
            # Another click would start the next turn.
            if first is not None and self._is_face_down(self._capture_tile(*first)):
                return True, None
        terminal.debug("The tile never opened", "memory")
        return False, None

    def _wait_until_face_down(self, x: int, y: int) -> bool:
        """Give a tile a second to close. Returns whether it did."""
        for _ in range(20):
            if wait_while_paused() or is_stopped():
                break
            if self._is_face_down(self._capture_tile(x, y)):
                return True
            time.sleep(0.05)
        return False

    def _read_face(self, x: int, y: int) -> Tuple[bool, Optional[Image.Image]]:
        """Wait for a tile to flip over and hold still. Returns whether it opened, and its face once two looks agree."""
        start_time = time.time()
        opened = False
        previous = None
        while not is_stopped() and time.time() - start_time < self.MAX_WAIT_TIME:
            paused_before = paused_seconds()
            if wait_while_paused():
                break
            tile_image = self._capture_tile(x, y)
            if self._is_face_down(tile_image):
                if opened and previous is None:
                    break  # it closed again before two looks agreed
                previous = None
                time.sleep(0.05)
            else:
                opened = True
                face = self._face(tile_image)
                if previous is not None and self._is_same_face(face, previous):
                    return True, tile_image
                previous = face
                time.sleep(self.TILE_LOOK_GAP)
            # Time spent paused is not spent waiting for the flip, so it doesn't count against MAX_WAIT_TIME.
            start_time += paused_seconds() - paused_before
        return opened, None

    def _is_face_down(self, tile_image: Image.Image) -> bool:
        pixels = np.asarray(tile_image.convert("RGB")).reshape(-1, 3)
        return bool(pixels.std(axis=0).max() < self.FLAT_TILE_SPREAD)

    def _face(self, tile_image: Image.Image) -> np.ndarray:
        """A small colour copy of a tile, to compare it with others. Red and Blue Extract only differ in colour."""
        return np.asarray(tile_image.convert("RGB").resize((10, 6), Image.BOX)).astype(int)

    def _is_same_face(self, face_a: np.ndarray, face_b: np.ndarray) -> bool:
        return bool(np.abs(face_a - face_b).mean() < self.SAME_FACE_LIMIT)

    def _is_pair(self, a: int, b: int) -> bool:
        """Return whether two tiles are known to hold the same reward."""
        return a in self.faces and b in self.faces and self._is_same_face(self.faces[a], self.faces[b])

    def _capture_tile(self, x: int, y: int) -> Image.Image:
        offset_x, offset_y = self.TILE_OFFSET
        width, height = self.TILE_SIZE
        return mssScreenshot(x + offset_x, y + offset_y, width, height)

    def _get_reward_templates(self, mm_type: str) -> Dict[str, List[Tuple[int, int, np.ndarray]]]:
        """Reward name to the sizes of its icon that tiles are matched against."""
        if mm_type in self.reward_templates_by_type:
            return self.reward_templates_by_type[mm_type]
        templates = self.reward_templates_by_type[mm_type] = {}
        type_dir = os.path.join(REWARD_TEMPLATE_DIR, mm_type)
        if not os.path.isdir(type_dir):
            return templates
        for filename in sorted(os.listdir(type_dir)):
            reward, ext = os.path.splitext(filename)
            if ext.lower() != ".webp":
                continue
            try:
                image = Image.open(os.path.join(type_dir, filename)).convert("RGBA")
                template = cv2.cvtColor(np.array(image), cv2.COLOR_RGBA2BGRA)
            except Exception as e:
                terminal.warn(f"Failed to load reward template '{reward}': {e}", "memory")
                continue
            templates[reward] = self._prepare_template_variants(template)
        return templates

    def _classify_reward(self, tile_image: Image.Image) -> Optional[str]:
        """Classify a flipped tile against known reward templates."""
        if not self.reward_templates:
            return None

        tile_gray = cv2.cvtColor(np.array(tile_image.convert("RGB")), cv2.COLOR_RGB2GRAY)
        best_reward = None
        best_score = 0.0

        for reward, variants in self.reward_templates.items():
            score = self._template_score(tile_gray, variants)
            if score > best_score:
                best_reward = reward
                best_score = score

        if best_score >= self.REWARD_MATCH_THRESHOLD:
            terminal.debug(f"Classified reward '{best_reward}' with score {best_score:.2f}", "memory")
            return best_reward
        return None

    def _prepare_template_variants(self, template: np.ndarray) -> List[Tuple[int, int, np.ndarray]]:
        coords = cv2.findNonZero(template[:, :, 3])
        if coords is not None:
            x, y, w, h = cv2.boundingRect(coords)
            template = template[y:y + h, x:x + w]
        template_bgr = cv2.cvtColor(template, cv2.COLOR_BGRA2BGR)
        template_gray = cv2.cvtColor(template_bgr, cv2.COLOR_BGR2GRAY)
        variants = []
        for target_h in (16, 20, 24, 28, 32):
            scale = target_h / template_gray.shape[0]
            target_w = int(template_gray.shape[1] * scale)
            if target_w < 8 or target_h < 8:
                continue
            resized = cv2.resize(template_gray, (target_w, target_h), interpolation=cv2.INTER_AREA)
            variants.append((target_w, target_h, resized))
        return variants

    def _template_score(self, tile_bgr: np.ndarray, variants: List[Tuple[int, int, np.ndarray]]) -> float:
        """Return the best template-match score for a template inside a tile (accepts 2D grayscale or 3D BGR)."""
        tile_gray = tile_bgr if tile_bgr.ndim == 2 else cv2.cvtColor(tile_bgr, cv2.COLOR_BGR2GRAY)
        best = 0.0
        max_h, max_w = tile_gray.shape[:2]
        for target_w, target_h, resized in variants:
            if target_w > max_w or target_h > max_h:
                continue
            res = cv2.matchTemplate(tile_gray, resized, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(res)
            if np.isfinite(max_val):
                best = max(best, float(max_val))
        return best

    def _get_grid_configuration(self, mm_type: str) -> Tuple[List[Tuple[int, int]], Tuple[int, int], Tuple[int, int]]:
        """Get grid coordinates, size, and offsets based on memory match type."""
        grid_size = self.GRID_SIZES.get(mm_type, self.GRID_SIZES["default"])
        
        offset_x, offset_y = self.GRID_OFFSETS.get(mm_type, self.GRID_OFFSETS["default"])
        
        middle_x = self.robloxWindow.mx + self.robloxWindow.mw // 2
        middle_y = self.robloxWindow.my + self.robloxWindow.mh // 2
        
        # The game shuffles the rewards, so opening the tiles in order is as good as any other way.
        grid_coords = []
        for j in range(1, grid_size[1] + 1):
            y = middle_y - 200 + 80 * j
            for i in range(1, grid_size[0] + 1):
                x = middle_x - 200 + 80 * i
                grid_coords.append((x, y))
        
        return grid_coords, grid_size, (offset_x, offset_y)

    def _read_chances(self, middle_x: int, middle_y: int, offset_x: int) -> Optional[int]:
        """Read the number of attempts shown next to the board, or None if unreadable."""
        try:
            cap = mssScreenshot(middle_x - 275 - offset_x, middle_y - 146, 100, 100)
            return int(''.join([x[1][0] for x in ocrRead(cap) if x[1][0].isdigit()]))
        except Exception as e:
            terminal.warn(f"Error reading attempts: {e}")
            return None

    def _is_last_chance(self, middle_x: int, middle_y: int, offset_x: int, current_attempt: int, attempts: int,
                        used_default_attempts: bool, min_attempts: int) -> bool:
        """Return whether this turn is the last one, reading the count again in case the first read was too high."""
        if current_attempt + 1 >= attempts:
            return True
        chances_left = self._read_chances(middle_x, middle_y, offset_x)
        if wait_while_paused() or is_stopped():
            return False
        return chances_left == 1 or (chances_left is None and used_default_attempts and current_attempt + 1 >= min_attempts)

    def _get_attempts_count(self, middle_x: int, middle_y: int, offset_x: int) -> int:
        """Read the number of attempts from the screen.

        Sets `used_default_attempts` so callers know whether the count came from
        OCR or fell back to DEFAULT_ATTEMPTS.
        """
        attempts_ocr = self._read_chances(middle_x, middle_y, offset_x)
        if attempts_ocr is not None and self.MIN_ATTEMPTS <= attempts_ocr <= self.MAX_ATTEMPTS:
            terminal.debug(f"Number of attempts: {attempts_ocr}")
            self.used_default_attempts = False
            return attempts_ocr
        self.used_default_attempts = True
        return self.DEFAULT_ATTEMPTS

    def solveMemoryMatch(self, mm_type: str, preferred_rewards: Optional[List[str]] = None,
                         disabled_rewards: Optional[List[str]] = None) -> bool:
        """Solve the memory match game.

        Every turn opens a new tile. If its mate was seen before, that one is opened next,
        otherwise another new tile. A pair that is known at the start of a turn is claimed first.

        Disabled rewards come first: a known pair of one is never claimed, not even on
        the last chance or when every tile is flipped. Preferred rewards only rank the
        pairs that are left. A reward the templates cannot name is never disabled.
        The last chance goes to a pair skipped earlier, unless a preferred tile still
        waits for its mate, which the next new tile could be.

        Returns True when the board finished (the result was seen or the board was
        confirmed closed), False when it was left open.
        """
        grid_coords, grid_size, (offset_x, offset_y) = self._get_grid_configuration(mm_type)
        self.faces = {}
        raw_preferred = set(self._normalize_reward_name(x) for x in (preferred_rewards or []))
        raw_disabled = set(self._normalize_reward_name(x) for x in (disabled_rewards or []))
        if raw_preferred or raw_disabled:
            self.reward_templates = self._get_reward_templates(mm_type)
            preferred_rewards = raw_preferred.intersection(self.reward_templates.keys())
            disabled_rewards = raw_disabled.intersection(self.reward_templates.keys())
            preferred_rewards -= disabled_rewards
        else:
            self.reward_templates = {}
            preferred_rewards = set()
            disabled_rewards = set()
        classify_rewards = bool(preferred_rewards or disabled_rewards)
        
        opened: Set[int] = set()
        claimed: Set[int] = set()
        tile_rewards: List[Optional[str]] = [None] * (grid_size[0] * grid_size[1])
        
        middle_x = self.robloxWindow.mx + self.robloxWindow.mw // 2
        middle_y = self.robloxWindow.my + self.robloxWindow.mh // 2
        if wait_while_paused() or is_stopped():
            return False
        attempts = self._get_attempts_count(middle_x, middle_y, offset_x)
        used_default_attempts = self.used_default_attempts
        if is_stopped():
            return False

        # Base attempts are guaranteed (5 for extreme/winter, 3 otherwise). When OCR
        # cannot read the count we fall back to DEFAULT_ATTEMPTS, so the board must be
        # re-verified once the base attempts are used. A valid OCR count already
        # includes badge bonuses, so it can be trusted without the board check.
        min_attempts = 5 if mm_type in ("extreme", "winter") else 3
        
        def position(index: int) -> Tuple[int, int]:
            x, y = grid_coords[index]
            return x - offset_x, y - offset_y

        def open_tile(index: int, first: Optional[int] = None) -> bool:
            did_open, tile_image = self._open_tile(*position(index), None if first is None else position(first))
            opened.add(index)
            # A face that could not be read is not remembered, so it can't be taken for the mate of another one.
            if tile_image is not None:
                self.faces[index] = self._face(tile_image)
                if classify_rewards:
                    tile_rewards[index] = self._classify_reward(tile_image)
            return did_open

        def is_last_chance() -> bool:
            return self._is_last_chance(middle_x, middle_y, offset_x, current_attempt, attempts, used_default_attempts, min_attempts)

        won = False
        shut = 0  # tiles that never opened
        current_attempt = 0
        while current_attempt < attempts and not is_stopped():
            terminal.debug(f"Attempt {current_attempt}")

            # Only the fallback count can outlast the real board, so verify it is
            # still open before clicking any tile. Trust a valid OCR count directly.
            if used_default_attempts and current_attempt >= min_attempts:
                game_active = self._check_game_active()
                if is_stopped():
                    break
                if not game_active:
                    break
            
            unopened = [i for i in range(len(grid_coords)) if i not in opened]
            pair = self._find_known_pair(tile_rewards, preferred_rewards, disabled_rewards, claimed)
            if pair is None:
                pair = self._find_known_pair(tile_rewards, preferred_rewards, disabled_rewards, claimed, any_reward=True)
                # With every tile opened there is nothing left to save the chances for.
                if pair is not None and unopened:
                    preferred_waits = any(reward in preferred_rewards and i not in claimed for i, reward in enumerate(tile_rewards))
                    if preferred_waits or not is_last_chance():
                        pair = None
                    if is_stopped():
                        break

            if pair is not None:
                first = pair[0]
            elif unopened:
                first = unopened[0]
            else:
                # Only disabled or unread tiles are left. Spend the remaining chances on two different
                # rewards: the mismatch ends the board without claiming a disabled pair, instead of leaving
                # it open for the reset path to re-solve with a guessed attempt count.
                first = next((i for i in self.faces if self._find_other(i, claimed) is not None), None)
                if first is None:
                    break
            did_open = open_tile(first)
            if is_stopped():
                break
            if not did_open:
                # Try another tile instead. When that keeps failing, the clicks don't arrive.
                claimed.add(first)
                shut += 1
                if shut >= 3:
                    break
                continue
            time.sleep(self.TURN_DELAY)
            if is_stopped():
                break

            unopened = [i for i in unopened if i != first]
            second = next((i for i in range(len(grid_coords)) if i != first and i not in claimed and self._is_pair(first, i)), None)
            if second is not None and (
                self._is_disabled_pair(tile_rewards[first], tile_rewards[second], disabled_rewards)
                or not (pair is not None or not unopened
                        or self._should_claim_match(tile_rewards[first], tile_rewards[second], preferred_rewards)
                        or is_last_chance())
            ):
                second = None
            if is_stopped():
                break
            if second is None:
                second = unopened[0] if unopened else self._find_other(first, claimed)
            while second is not None and not open_tile(second, first) and not is_stopped():
                claimed.add(second)
                shut += 1
                second = next((i for i in unopened if i not in claimed), None) if shut < 3 else None
            if second is None or is_stopped():
                break
            current_attempt += 1
            time.sleep(self.TURN_DELAY)
            # Tiles that match stay open. Their faces can't tell, because the game enlarges them for a moment.
            # After the last chance the game shows every tile.
            matched = current_attempt < attempts and not self._wait_until_face_down(*position(first))
            if is_stopped():
                break
            if matched:
                terminal.debug(f"Matched tiles {first} & {second}: {tile_rewards[first]}", "memory")
                claimed.update((first, second))
            # After each match attempt, do a quick check for winnings/payout UI
            won = self._winnings_visible()
            if won:
                break

        finished = won
        if not finished and not is_stopped():
            finished = self._wait_for_winnings_text()
        # A missed result text can still be a win, but only a board confirmed closed counts as finished.
        if not finished and not is_stopped():
            finished = self._board_confirmed_closed()
        return finished

    def _winnings_visible(self) -> bool:
        try:
            txt = readBlueText(self.robloxWindow).lower()
            if "winner" in txt or "better luck" in txt or "next time" in txt:
                return True
        except Exception:
            pass
        try:
            bx = int(self.robloxWindow.mx + self.robloxWindow.mw * 3 / 4)
            by = int(self.robloxWindow.my + self.robloxWindow.mh * 2 / 3)
            bw = int(self.robloxWindow.mw // 4)
            bh = int(self.robloxWindow.mh // 6)
            screen_np = mssScreenshotNP(bx, by, bw, bh)
            bgr = cv2.cvtColor(screen_np, cv2.COLOR_BGRA2BGR)
            hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
            lower_y = np.array([15, 90, 90])
            upper_y = np.array([40, 255, 255])
            mask = cv2.inRange(hsv, lower_y, upper_y)
            ratio = np.count_nonzero(mask) / (mask.size if mask.size else 1)
            if ratio > 0.03:
                return True
        except Exception:
            pass
        return False

    def _wait_for_winnings_text(self) -> bool:
        """Wait for the board's result text or payout background to appear."""
        found = False
        for _ in range(6):
            if wait_while_paused() or is_stopped():
                return False
            if self._winnings_visible():
                found = True
                break
            time.sleep(0.4)
            if is_stopped():
                return False
        if not is_stopped():
            time.sleep(0.2)
        return found

    def _check_game_active(self) -> bool:
        """Return whether the memory match board is still on screen."""
        if wait_while_paused() or is_stopped():
            return False
        mm_img = adjustImage("./images/menu", "mmopen", self.robloxWindow.display_type)
        return bool(locateImageOnScreen(
            mm_img, 
            self.robloxWindow.mx + self.robloxWindow.mw / 4, 
            self.robloxWindow.my + self.robloxWindow.mh / 4, 
            self.robloxWindow.mw / 4, 
            self.robloxWindow.mh / 3.5, 
            0.8
        ))

    def _board_confirmed_closed(self) -> bool:
        """Return True only when two board checks, a short wait apart, both see no board.

        One false read can be a transient miss while the board is still open, so a
        single false must not end the game. The caller reads this as "the board
        finished"; a low OCR chance count leaves the board open and returns False.
        """
        if is_stopped() or self._check_game_active():
            return False
        time.sleep(self.TURN_DELAY)
        return not is_stopped() and not self._check_game_active()

    def _normalize_reward_name(self, reward: str) -> str:
        return str(reward).strip().lower().replace("_", " ")

    def _is_disabled_pair(self, reward_a: Optional[str], reward_b: Optional[str], disabled_rewards: Set[str]) -> bool:
        """Return whether either side of a known pair is a disabled reward."""
        return reward_a in disabled_rewards or reward_b in disabled_rewards

    def _should_claim_match(self, reward_a: Optional[str], reward_b: Optional[str], preferred_rewards: Set[str]) -> bool:
        """Return whether a known matching pair should be claimed now."""
        if not preferred_rewards:
            return True
        if reward_a in preferred_rewards or reward_b in preferred_rewards:
            return True
        # Avoid only when at least one side was recognized as a non-preferred reward.
        # If both sides are unknown, fall back to normal match behavior.
        return reward_a is None and reward_b is None

    def _find_known_pair(self, tile_rewards: List[Optional[str]], preferred_rewards: Set[str], disabled_rewards: Set[str],
                         claimed: Set[int], any_reward: bool = False) -> Optional[Tuple[int, int]]:
        """Find two unclaimed tiles known to match, a preferred reward first. Without `any_reward`, only a pair worth claiming now. Never a disabled one."""
        left = [i for i in self.faces if i not in claimed]
        pairs = [
            (a, b) for n, a in enumerate(left) for b in left[n + 1:]
            if self._is_pair(a, b) and not self._is_disabled_pair(tile_rewards[a], tile_rewards[b], disabled_rewards)
            and (any_reward or self._should_claim_match(tile_rewards[a], tile_rewards[b], preferred_rewards))
        ]
        return min(pairs, key=lambda pair: tile_rewards[pair[0]] not in preferred_rewards, default=None)

    def _find_other(self, index: int, claimed: Set[int]) -> Optional[int]:
        """Find an unclaimed tile known to hold another reward than this one."""
        if index in claimed:
            return None
        return next((i for i in self.faces if i != index and i not in claimed and not self._is_pair(i, index)), None)
