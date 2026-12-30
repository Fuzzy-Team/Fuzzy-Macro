import base64
import io
import re
import threading
import time
from difflib import SequenceMatcher

import cv2
from modules.misc.imageManipulation import average_hash
import numpy as np
from PIL import Image

import modules.controls.mouse as mouse
import modules.misc.appManager as appManager
from modules.macro.inventory import uncheckGridView
from modules.misc import messageBox
from modules.screen.imageSearch import templateMatch
from modules.screen.robloxWindow import RobloxWindowBounds
from modules.screen.screenshot import mssScreenshot, mssScreenshotNP


class AutoGiftedBasicBeeRunner:
    GIFTED_STAR_B64 = (
        "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAIAgMAAAC5YVYYAAAACVBMVEX9rDT+rDT/rDOj6H2ZAAAAFElEQVR42mNYtYoBgVYyrFoBYQMAf4AKnlh184sAAAAASUVORK5CYII="
    )
    MYTHIC_NAMES = {"buoyant", "fuzzy", "precise", "spicy", "tadpole", "vector"}
    LEGENDARY_NAMES = {"baby", "carpenter", "demon", "diamond", "lion", "music", "ninja", "shy"}
    KNOWN_BEE_NAMES = {
        "basic", "bomber", "brave", "bumble", "cool", "hasty", "looker", "rad", "rascal", "stubborn",
        "bubble", "bucko", "commander", "demo", "exhausted", "fire", "frosty", "honey", "rage", "riley",
        "baby", "carpenter", "demon", "diamond", "lion", "music", "ninja", "shy",
        "buoyant", "fuzzy", "precise", "spicy", "tadpole", "vector",
    }
    DISCORD_SEND_TIMEOUT = 60  # seconds for the bot to post the question before the bee is kept
    DISCORD_ANSWER_TIMEOUT = 600

    def __init__(self, event_callback=None):
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._pause_settings = self._default_pause_settings()
        self._status = self._fresh_status()
        self._roblox_window = None
        # Scroll steps from the top at which each item was last found, and the current step.
        self._cached_inventory_positions = {}
        self._cached_bottom_items = set()
        self._scroll_steps = None
        self._scroll_at_bottom = False
        self._scroll_focused_pos = None
        self._templates = {}
        self._inventory_open = False
        self._event_callback = event_callback
        self._final_event_sent = False
        # Shared with the Discord bot (set by gui.configureToolRuntime), like the SSA Roller's. The tool
        # writes "waiting:<n>" and the bot answers "sent:<n>", "failed:<n>", "keep:<n>" or "reroll:<n>";
        # "stopping:<n>" is Discord's /stop, and "closed:<n>" means the tool stopped waiting, so the bot
        # takes the buttons off the message.
        self.command = None
        self._prompt_id = 0

    def _default_pause_settings(self):
        return {
            "pause_on_gifted_basic": True,
            "pause_on_gifted_other": True,
            "pause_on_mythic": False,
            "pause_on_legendary": False,
            "pause_on_basic": False,
            "pause_on_other": False,
        }

    def _fresh_status(self):
        return {
            "running": False,
            "state": "idle",
            "message": "Ready",
            "result": "",
            "rolls": 0,
            "basic_eggs_used": 0,
            "royal_jellies_used": 0,
            "last_detected_text": "",
            "bee_slot_x": None,
            "bee_slot_y": None,
            "pause_on_gifted_basic": self._pause_settings["pause_on_gifted_basic"],
            "pause_on_gifted_other": self._pause_settings["pause_on_gifted_other"],
            "pause_on_mythic": self._pause_settings["pause_on_mythic"],
            "pause_on_legendary": self._pause_settings["pause_on_legendary"],
            "pause_on_basic": self._pause_settings["pause_on_basic"],
            "pause_on_other": self._pause_settings["pause_on_other"],
        }

    def get_status(self):
        with self._lock:
            return dict(self._status)

    def is_active(self):
        with self._lock:
            return bool(
                (self._thread and self._thread.is_alive())
                or self._status.get("running")
                or self._status.get("state") == "stopping"
            )

    def _update_status(self, **kwargs):
        with self._lock:
            self._status.update(kwargs)

    def _emit_event(self, event_name, **payload):
        if not self._event_callback:
            return
        try:
            return self._event_callback(event_name, payload)
        except Exception:
            pass

    def _emit_finished_once(self, result, message):
        with self._lock:
            if self._final_event_sent:
                return
            self._final_event_sent = True
        self._emit_event("finished", result=result, message=message)

    def start(self, capture_delay_seconds=3, run_state=3, pause_settings=None, stopped=lambda: False):
        capture_delay_seconds = int(capture_delay_seconds or 3)
        capture_delay_seconds = max(1, min(capture_delay_seconds, 10))

        thread_to_join = None
        with self._lock:
            if self._thread and not self._thread.is_alive():
                self._thread = None
            elif self._thread and self._stop_event.is_set():
                thread_to_join = self._thread
            elif self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tool is already running."}
            if run_state != 3:
                return {"ok": False, "message": "Stop the macro before starting this tool."}

        if thread_to_join:
            thread_to_join.join(timeout=0.5)

        with self._lock:
            if self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tool is still stopping. Try again in a moment."}
            if run_state != 3:
                return {"ok": False, "message": "Stop the macro before starting this tool."}
            merged_pause_settings = self._default_pause_settings()
            if isinstance(pause_settings, dict):
                for key in merged_pause_settings:
                    if key in pause_settings:
                        merged_pause_settings[key] = bool(pause_settings[key])
            merged_pause_settings["pause_on_gifted_basic"] = True
            self._pause_settings = merged_pause_settings
            self._stop_event.clear()
            if stopped():  # asked after the clear, which would otherwise erase that stop
                return {"ok": False, "message": "The tool was stopped before it could start."}
            self._final_event_sent = False
            self._cached_inventory_positions = {}
            self._cached_bottom_items = set()
            self._scroll_steps = None
            self._scroll_at_bottom = False
            self._scroll_focused_pos = None
            self._roblox_window = None
            self._inventory_open = False
            self._status = self._fresh_status()
            self._status.update(
                {
                    "running": True,
                    "state": "starting",
                    "message": "Preparing Roblox window.",
                    **self._pause_settings,
                }
            )
            self._thread = threading.Thread(
                target=self._run,
                args=(capture_delay_seconds,),
                daemon=True,
            )
            self._thread.start()

        self._emit_event("started", message="Tool started. Roblox will be focused automatically.")
        return {"ok": True, "message": "Tool started. Roblox will be focused automatically."}

    def stop(self):
        self._stop_event.set()
        thread = self._thread
        if thread and thread.is_alive():
            self._update_status(message="Stopping after the current step.")
            thread.join(timeout=0.5)
        return {"ok": True, "message": "Stop requested."}

    def _raise_if_stopped(self):
        if self._stop_event.is_set():
            raise RuntimeError("Stopped by user.")

    def _decode_template(self, encoded):
        img = Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGBA")
        if self._roblox_window and self._roblox_window.isRetina:
            img = img.resize((img.width * 2, img.height * 2), Image.Resampling.NEAREST)
        return img

    def _prepare_templates(self):
        self._templates = {
            "gifted_star_pil": self._decode_template(self.GIFTED_STAR_B64),
        }
        self._templates["gifted_star_cv2"] = cv2.cvtColor(
            np.array(self._templates["gifted_star_pil"]),
            cv2.COLOR_RGBA2BGR,
        )

    def _activate_roblox(self):
        if not appManager.isAppOpen("Roblox"):
            raise RuntimeError("Roblox is not open.")
        appManager.openApp("Roblox")
        time.sleep(0.5)
        self._roblox_window = RobloxWindowBounds()
        self._roblox_window.setRobloxWindowBounds()
        if self._roblox_window.mw <= 0 or self._roblox_window.mh <= 0:
            raise RuntimeError("Unable to detect the Roblox window.")
        self._prepare_templates()

    def _move_mouse_to_default(self):
        self._scroll_focused_pos = None
        mouse.moveTo(
            self._roblox_window.mx + 370,
            self._roblox_window.my + self._roblox_window.yOffset + 110,
        )

    def _toggle_inventory(self, mode):
        def click_inventory_button():
            mouse.moveTo(self._roblox_window.mx + 30, self._roblox_window.my + 113)
            time.sleep(0.1)
            mouse.moveBy(0, 3)
            time.sleep(0.1)
            mouse.click()
            time.sleep(0.1)

        if mode == "open":
            mouse.moveTo(self._roblox_window.mx + 245, self._roblox_window.my + 113)
            time.sleep(0.1)
            mouse.moveBy(0, 3)
            time.sleep(0.1)
            mouse.click()
            click_inventory_button()
            time.sleep(0.3)
            self._inventory_open = True
            self._scroll_steps = None
            self._scroll_at_bottom = False
            self._scroll_focused_pos = None
            uncheckGridView(self._roblox_window)
        else:
            click_inventory_button()
            self._inventory_open = False
        self._move_mouse_to_default()
        time.sleep(0.3)

    def _focus_inventory_scroll_area(self):
        target = (self._roblox_window.mx + 150, self._roblox_window.my + 300)
        if getattr(self, "_scroll_focused_pos", None) == target:
            return
        getattr(mouse, "teleport", mouse.moveTo)(*target)
        self._scroll_focused_pos = target
        time.sleep(0.02)

    def _scroll_inventory_to_top(self):
        self._focus_inventory_scroll_area()
        previous_hash = None
        unchanged = 0
        for _ in range(40):
            mouse.scroll(100)
            time.sleep(0.04)
            screen = cv2.cvtColor(
                mssScreenshotNP(self._roblox_window.mx, self._roblox_window.my + 100, 100, 200),
                cv2.COLOR_BGRA2RGB,
            )
            current_hash = average_hash(Image.fromarray(screen))
            if previous_hash is not None and previous_hash == current_hash:
                unchanged += 1
                if unchanged >= 3:
                    break
            else:
                unchanged = 0
            previous_hash = current_hash
        self._scroll_steps = 0
        self._scroll_at_bottom = False

    def _scroll_step_amount(self):
        # On Windows -2 is more than three wheel notches, which skips past several items at once.
        return -0.6 if getattr(mouse, "IS_WINDOWS", False) else -2

    def _scroll_inventory_down(self, steps=1):
        self._focus_inventory_scroll_area()
        mouse.scroll(steps * self._scroll_step_amount(), False)
        if self._scroll_steps is not None:
            self._scroll_steps += steps
        time.sleep(0.04)

    def _jump_inventory_steps(self, delta):
        """Move delta scroll notches rapidly without re-running OCR on each tick."""
        if not delta:
            return
        self._focus_inventory_scroll_area()
        direction = 1 if delta > 0 else -1
        amount = direction * self._scroll_step_amount()
        delay = 0.015 if getattr(mouse, "IS_WINDOWS", False) else 0.025
        for _ in range(abs(delta)):
            self._raise_if_stopped()
            mouse.scroll(amount, False)
            if self._scroll_steps is not None:
                self._scroll_steps += direction
            time.sleep(delay)

    def _normalize_text(self, text):
        lowered = (text or "").lower()
        collapsed = re.sub(r"[^a-z]", "", lowered)
        return lowered, collapsed

    def _word_tokens(self, text):
        return [token for token in re.findall(r"[a-z]+", (text or "").lower()) if token]

    def _similar(self, left, right):
        return SequenceMatcher(None, left, right).ratio()

    def _contains_fuzzy_token(self, tokens, target, threshold=0.8):
        for token in tokens:
            if token == target or self._similar(token, target) >= threshold:
                return True
        return False

    def _coordinate_scale(self):
        """OCR boxes are in screenshot pixels, which are twice the screen points the window
        bounds and the mouse use on Retina, so bbox coordinates must be divided by this."""
        return getattr(self._roblox_window, "multi", 1) or 1

    def _inventory_icon_point_from_bbox(self, bbox, crop_x, crop_y):
        multi = self._coordinate_scale()
        xs = [point[0] / multi for point in bbox]
        ys = [point[1] / multi for point in bbox]
        icon_center_y = int((min(ys) + max(ys)) / 2) + 18
        icon_x = max(12, int(min(xs)) - 100)
        return (
            (crop_x - self._roblox_window.mx) + icon_x,
            (crop_y - self._roblox_window.my) + icon_center_y,
        )

    def _get_inventory_search_region(self, whole_list=False):
        crop_x = self._roblox_window.mx + 55
        crop_y = self._roblox_window.my + 90
        crop_w = 210
        crop_h = max(self._roblox_window.mh - 180, 120)
        if not whole_list:
            crop_h = min(crop_h, 320)  # quicker to read, and still more than one scroll moves the list
        return crop_x, crop_y, crop_w, crop_h

    def _find_item_in_visible_inventory(self, item_name, whole_list=False):
        import modules.screen.ocr as ocr

        crop_x, crop_y, crop_w, crop_h = self._get_inventory_search_region(whole_list)
        inventory_image = mssScreenshot(crop_x, crop_y, crop_w, crop_h)
        entries = []
        for entry in ocr.ocrRead(inventory_image):
            if not entry or len(entry) < 2:
                continue
            bbox, data = entry
            _, normalized = self._normalize_text(data[0] if data else "")
            if normalized:
                entries.append((bbox, normalized))
        for bbox, normalized in entries:
            # The Windows text reader can return "Royal" and "Jelly" separately, so also check the whole line.
            line = self._text_line(entries, bbox)
            for text, box in ((normalized, bbox), ("".join(t for _, t in line), [p for b, _ in line for p in b])):
                if item_name in text or self._similar(text, item_name) > 0.78:
                    return self._inventory_icon_point_from_bbox(box, crop_x, crop_y)
        return None

    def _text_line(self, entries, bbox):
        """The entries level with bbox, left to right."""
        top, bottom = min(point[1] for point in bbox), max(point[1] for point in bbox)
        level = [
            (box, text) for box, text in entries if top < sum(point[1] for point in box) / len(box) < bottom
        ]
        return sorted(level, key=lambda entry: min(point[0] for point in entry[0]))

    def _find_item_after_scrolling(self, item_name):
        """Look once the list has stopped moving, so the drag can't pick up the item next to it."""
        time.sleep(0.3)
        self._raise_if_stopped()
        position = self._find_item_in_visible_inventory(item_name, whole_list=True)
        self._raise_if_stopped()
        return position

    def _find_item_in_inventory(self, item_name):
        if not self._inventory_open:
            self._toggle_inventory("open")
            time.sleep(0.3)

        self._scroll_focused_pos = None
        getattr(mouse, "teleport", mouse.moveTo)(self._roblox_window.mx + 312, self._roblox_window.my + 200)
        mouse.click()

        def found(position):
            if self._scroll_steps is not None:
                self._cached_inventory_positions[item_name] = self._scroll_steps
                bottom_items = getattr(self, "_cached_bottom_items", None)
                if bottom_items is not None:
                    if getattr(self, "_scroll_at_bottom", False):
                        bottom_items.add(item_name)
                    else:
                        bottom_items.discard(item_name)
            return position

        def forget_cached():
            self._cached_inventory_positions.pop(item_name, None)
            bottom_items = getattr(self, "_cached_bottom_items", None)
            if bottom_items is not None:
                bottom_items.discard(item_name)

        visible_position = self._find_item_in_visible_inventory(item_name, whole_list=True)
        if visible_position:
            return found(visible_position)

        # Jump straight to where the item was last found; move relatively when our current
        # offset is known and not clamped at the bottom, avoiding a full scroll back to the top.
        cached_steps = self._cached_inventory_positions.get(item_name)
        if cached_steps is not None:
            if cached_steps == 0:
                if self._scroll_steps != 0:
                    self._scroll_inventory_to_top()
                    time.sleep(0.12)
                    visible_position = self._find_item_in_visible_inventory(item_name, whole_list=True)
                    if visible_position:
                        return found(visible_position)
                forget_cached()
            else:
                can_jump_relative = (
                    self._scroll_steps is not None
                    and (not getattr(self, "_scroll_at_bottom", False) or cached_steps >= self._scroll_steps)
                )
                if can_jump_relative:
                    delta = cached_steps - self._scroll_steps
                else:
                    self._scroll_inventory_to_top()
                    time.sleep(0.12)
                    delta = cached_steps
                if delta != 0:
                    self._jump_inventory_steps(delta)
                    if delta > 0 and item_name in getattr(self, "_cached_bottom_items", ()):
                        self._scroll_at_bottom = True
                    visible_position = self._find_item_after_scrolling(item_name)
                    if visible_position:
                        return found(visible_position)
                forget_cached()

        self._scroll_inventory_to_top()
        time.sleep(0.12)

        visible_position = self._find_item_in_visible_inventory(item_name)
        if visible_position:
            return found(visible_position)

        previous_hash = None
        unchanged = 0

        for _ in range(180):
            self._raise_if_stopped()
            self._scroll_inventory_down()

            if self._find_item_in_visible_inventory(item_name):
                break

            scan = cv2.cvtColor(
                mssScreenshotNP(self._roblox_window.mx, self._roblox_window.my + 100, 100, 200),
                cv2.COLOR_BGRA2RGB,
            )
            current_hash = average_hash(Image.fromarray(scan))
            # One lagged frame looks like the end of the list, so wait for three.
            unchanged = unchanged + 1 if current_hash == previous_hash else 0
            if unchanged >= 3:
                self._scroll_at_bottom = True
                break
            previous_hash = current_hash

        # The last items never reach the top of the list, so this also looks further down.
        visible_position = self._find_item_after_scrolling(item_name)
        if not visible_position:
            # A slow game can show the item one scroll late, after it has already left the screen.
            self._scroll_inventory_down(-1)
            visible_position = self._find_item_after_scrolling(item_name)
        return found(visible_position) if visible_position else None

    def _drag_item_to_bee_slot(self, item_pos, bee_slot):
        self._scroll_focused_pos = None
        item_x = self._roblox_window.mx + item_pos[0]
        item_y = self._roblox_window.my + item_pos[1]
        mouse.moveTo(item_x, item_y)
        time.sleep(0.15)
        # Use the shared helpers so the press carries the click state macOS 27 needs, and so a
        # failed drag move cannot leave the button held.
        try:
            mouse.mouseDown()
            time.sleep(0.1)
            mouse.moveTo(int(bee_slot[0]), int(bee_slot[1]), delay=0.25)
            time.sleep(0.1)
        finally:
            mouse.mouseUp()

    def _get_confirm_prompt_ocr(self):
        import modules.screen.ocr as ocr

        x = self._roblox_window.mx + self._roblox_window.mw // 2 - 270
        y = self._roblox_window.my + self._roblox_window.mh // 2 - 60
        prompt_image = mssScreenshot(x, y, 580, 265)
        return x, y, ocr.ocrRead(prompt_image)

    def _bbox_center(self, bbox, offset_x, offset_y):
        multi = self._coordinate_scale()
        xs = [point[0] / multi for point in bbox]
        ys = [point[1] / multi for point in bbox]
        return offset_x + int((min(xs) + max(xs)) / 2), offset_y + int((min(ys) + max(ys)) / 2)

    def _find_confirm_prompt(self, ocr_result=None):
        entries = ocr_result[2] if ocr_result is not None else self._get_confirm_prompt_ocr()[2]
        raw_text = " ".join(entry[1][0] for entry in entries if entry and len(entry) > 1 and entry[1][0])
        _, collapsed = self._normalize_text(raw_text)
        tokens = self._word_tokens(raw_text)
        confirmation_words = {"sure", "confirm", "replace", "transform", "feed", "use", "using"}
        item_words = {"royal", "jelly", "basic", "egg"}
        has_confirmation_word = any(
            self._contains_fuzzy_token(tokens, word, 0.75) for word in confirmation_words
        )
        has_item_word = any(self._contains_fuzzy_token(tokens, word, 0.78) for word in item_words)
        has_yes_no = "yes" in collapsed or "no" in collapsed
        return (has_confirmation_word and has_item_word) or (has_yes_no and (has_confirmation_word or has_item_word))

    def _find_yes_button_ocr(self, ocr_result=None):
        x, y, entries = ocr_result if ocr_result is not None else self._get_confirm_prompt_ocr()
        for entry in entries:
            if not entry or len(entry) < 2:
                continue
            bbox, data = entry
            text = data[0] if data else ""
            _, collapsed = self._normalize_text(text)
            tokens = self._word_tokens(text)
            if collapsed == "yes" or self._contains_fuzzy_token(tokens, "yes", 0.8):
                return self._bbox_center(bbox, x, y)
        return None

    def _click_yes_button(self):
        self._scroll_focused_pos = None
        ocr_result = self._get_confirm_prompt_ocr()
        button_pos = self._find_yes_button_ocr(ocr_result=ocr_result)
        if not button_pos:
            if not self._find_confirm_prompt(ocr_result=ocr_result):
                return False
            button_pos = (
                self._roblox_window.mx + self._roblox_window.mw // 2 - 105,
                self._roblox_window.my + self._roblox_window.mh // 2 + 95,
            )
        if not button_pos:
            return False

        yes_x, yes_y = button_pos
        mouse.moveTo(yes_x, yes_y)
        time.sleep(0.1)
        mouse.moveBy(5, 5)
        time.sleep(0.05)
        mouse.click()
        return True

    def _wait_for_yes_and_click(self):
        for _ in range(10):
            self._raise_if_stopped()
            time.sleep(0.12)
            if not self._click_yes_button():
                continue
            for _ in range(8):
                self._raise_if_stopped()
                time.sleep(0.08)
                if not self._find_confirm_prompt():
                    return True
        return False

    def _match_template_on_image(self, image_pil, template_cv2, threshold):
        screen_bgr = cv2.cvtColor(np.array(image_pil.convert("RGB")), cv2.COLOR_RGB2BGR)
        if template_cv2.shape[0] > screen_bgr.shape[0] or template_cv2.shape[1] > screen_bgr.shape[1]:
            return False
        _, max_val, _, _ = templateMatch(template_cv2, screen_bgr)
        return max_val >= threshold

    def _should_pause_for(self, result_code):
        mapping = {
            "success": "pause_on_gifted_basic",
            "gifted_other": "pause_on_gifted_other",
            "mythic": "pause_on_mythic",
            "legendary": "pause_on_legendary",
        }
        setting = mapping.get(result_code)
        return bool(setting and self._pause_settings.get(setting))

    def _prompt_pause_decision(self, title, detected):
        """True stops the tool with the bee kept; only an explicit reroll, by either route, returns False."""
        command = getattr(self, "command", None)  # None until the app shares the bot's value
        decision = self._ask_discord(command, detected) if command is not None else None
        if decision is None:
            dialog = messageBox.msgBoxOkCancel(title, detected + "\nPress OK to keep it and stop, or Cancel to continue rerolling.")
            decision = (
                dialog is not False,  # None: the dialog could not be shown, so keep the bee
                "Stopped after a paused result was kept." if dialog else "Stopped and kept the bee because the dialog could not be shown.",
            )
        keep, reason = decision
        if keep:
            self._update_status(running=False, state="finished", result="stopped", message=reason)
        return keep

    def _ask_discord(self, command, detected):
        """Ask in Discord through the bot's shared value. Returns (keep, reason), or None when Discord can't
        carry the question and the local dialog has to ask instead. The bee is kept unless Discord says reroll."""
        with self._lock:
            self._prompt_id += 1
            prompt_id = self._prompt_id
        command.value = f"waiting:{prompt_id}"
        if self._emit_event("question", detected=detected, prompt_id=prompt_id) is not True:
            command.value = ""
            return None
        send_deadline = time.time() + self.DISCORD_SEND_TIMEOUT
        answer_deadline = None
        try:
            while True:
                self._raise_if_stopped()  # /stop, the Stop button and F3 end the wait with the bee kept
                state = command.value
                if state == f"stopping:{prompt_id}":
                    self._stop_event.set()  # Discord's /stop: the same as the Stop button
                    continue
                if state in (f"keep:{prompt_id}", f"reroll:{prompt_id}"):
                    return state.startswith("keep"), "Stopped after a paused result was kept."
                if state == f"failed:{prompt_id}":
                    return True, "Stopped and kept the bee because the question could not be sent to Discord."
                now = time.time()
                gave_up = None
                if answer_deadline is None:
                    if now >= send_deadline:
                        gave_up = "Stopped and kept the bee because the question could not be sent to Discord."
                    elif state == f"sent:{prompt_id}":
                        answer_deadline = now + self.DISCORD_ANSWER_TIMEOUT
                elif now >= answer_deadline:
                    gave_up = "Stopped and kept the bee because nobody answered in Discord."
                # An answer or a /stop that arrived since the read above wins: the next pass reads it.
                if gave_up and command.move(prompt_id, ("waiting", "sent"), "closed"):
                    return True, gave_up
                time.sleep(0.1)
        finally:
            command.move(prompt_id, ("waiting", "sent", "stopping", "failed"), "closed")  # never over an answer

    def _inspect_roll_result(self):
        import modules.screen.ocr as ocr

        region_x = self._roblox_window.mx + self._roblox_window.mw // 2 - 155
        region_y = self._roblox_window.my + self._roblox_window.yOffset + ((4 * self._roblox_window.mh) // 10 - 135)
        result_image = mssScreenshot(region_x, region_y, 310, 205)
        raw_text = " ".join(
            x[1][0] for x in ocr.ocrRead(result_image) if x and len(x) > 1 and x[1][0]
        )
        lowered, collapsed = self._normalize_text(raw_text)
        tokens = self._word_tokens(raw_text)
        has_gifted_star = self._match_template_on_image(result_image, self._templates["gifted_star_cv2"], 0.84)
        has_gifted_word = "gifted" in lowered or "gifted" in collapsed or self._contains_fuzzy_token(tokens, "gifted", 0.8)
        has_bee_word = "bee" in lowered or collapsed.endswith("bee") or self._contains_fuzzy_token(tokens, "bee", 0.72)
        has_known_bee_name = any(self._contains_fuzzy_token(tokens, name, 0.82) for name in self.KNOWN_BEE_NAMES)
        is_gifted = has_gifted_word and (has_bee_word or has_known_bee_name or has_gifted_star)
        is_basic = "basicbee" in collapsed or ("basic" in lowered and "bee" in lowered)
        is_mythic = "mythic" in lowered or any(name in collapsed for name in self.MYTHIC_NAMES)
        is_legendary = "legendary" in lowered or any(name in collapsed for name in self.LEGENDARY_NAMES)

        result = {
            "raw_text": raw_text.strip(),
            "next_item": "basicegg",
            "result_code": "other",
            "message": "",
            "is_gifted": is_gifted,
            "is_legendary": is_legendary,
        }

        if is_gifted and is_basic:
            result["result_code"] = "success"
            result["message"] = "Gifted Basic Bee detected."
            return result

        if is_mythic:
            result["result_code"] = "mythic"
            result["message"] = "Mythic bee detected."
            return result

        if is_gifted:
            result["result_code"] = "gifted_other"
            result["message"] = "Gifted non-Basic bee detected."
            return result

        if is_legendary:
            result["result_code"] = "legendary"
            result["message"] = "Legendary bee detected."
            return result

        if is_basic:
            result["result_code"] = "basic"
            result["message"] = "Basic Bee detected. Returning to Basic Eggs."
        else:
            result["message"] = "No Basic Bee detected. Returning to Basic Eggs."
        return result

    def _run(self, capture_delay_seconds):
        try:
            self._activate_roblox()
            self._update_status(state="positioning", message="Hover over the target bee slot in Roblox.")

            for remaining in range(capture_delay_seconds, 0, -1):
                self._raise_if_stopped()
                self._update_status(
                    message=f"Hover over the target bee slot. Capturing in {remaining}s."
                )
                time.sleep(1)

            bee_slot = mouse.getPos()
            self._update_status(
                state="rolling",
                message="Bee slot captured. Starting rolls.",
                bee_slot_x=int(bee_slot[0]),
                bee_slot_y=int(bee_slot[1]),
            )

            self._toggle_inventory("open")
            time.sleep(0.3)
            mouse.moveTo(self._roblox_window.mx + 312, self._roblox_window.my + 200)
            mouse.click()
            time.sleep(0.1)

            next_item = "royaljelly"

            while not self._stop_event.is_set():
                self._raise_if_stopped()
                item_name = next_item
                readable_name = "Basic Eggs" if item_name == "basicegg" else "Royal Jellies"
                self._update_status(message=f"Looking for {readable_name}.")
                item_position = self._find_item_in_inventory(item_name)
                if not item_position:
                    raise RuntimeError(f"Could not find {readable_name} in your inventory. You may have run out.")

                self._raise_if_stopped()
                self._update_status(message=f"Using {readable_name}.")
                self._drag_item_to_bee_slot(item_position, bee_slot)

                if not self._wait_for_yes_and_click():
                    raise RuntimeError("Could not find the confirmation prompt.")

                if item_name == "basicegg":
                    self._update_status(basic_eggs_used=self.get_status()["basic_eggs_used"] + 1)
                else:
                    self._update_status(royal_jellies_used=self.get_status()["royal_jellies_used"] + 1)
                self._update_status(rolls=self.get_status()["rolls"] + 1)

                if item_name == "basicegg":
                    time.sleep(0.75)
                    next_item = "royaljelly"
                    self._update_status(message="Basic Egg applied. Using Royal Jelly next.")
                    continue

                time.sleep(0.75)
                inspection = self._inspect_roll_result()
                self._update_status(
                    last_detected_text=inspection["raw_text"],
                    message=inspection["message"],
                )

                if inspection["result_code"] == "success":
                    if self._should_pause_for("success"):
                        if self._prompt_pause_decision("Auto Gifted Basic Bee Tool", "Gifted Basic Bee detected."):
                            return
                        inspection["next_item"] = "basicegg"
                        inspection["message"] = "Gifted Basic skipped. Returning to Basic Eggs."
                        self._update_status(message=inspection["message"])
                        next_item = inspection["next_item"]
                        continue
                    self._update_status(
                        running=False,
                        state="finished",
                        result="success",
                        message=inspection["message"],
                    )
                    return

                if inspection["result_code"] == "mythic":
                    if self._should_pause_for("mythic") or (
                        inspection["is_gifted"] and self._should_pause_for("gifted_other")
                    ):
                        if self._prompt_pause_decision("Auto Gifted Basic Bee Tool", "Mythic bee detected."):
                            return
                    inspection["next_item"] = "basicegg"
                    inspection["message"] = "Mythic skipped. Returning to Basic Eggs."
                    self._update_status(message=inspection["message"])

                if inspection["result_code"] == "legendary":
                    if self._should_pause_for("legendary"):
                        if self._prompt_pause_decision("Auto Gifted Basic Bee Tool", "Legendary bee detected."):
                            return
                    inspection["next_item"] = "basicegg"
                    inspection["message"] = "Legendary skipped. Returning to Basic Eggs."
                    self._update_status(message=inspection["message"])

                if inspection["result_code"] == "gifted_other":
                    if self._should_pause_for("gifted_other") or (
                        inspection["is_legendary"] and self._should_pause_for("legendary")
                    ):
                        if self._prompt_pause_decision("Auto Gifted Basic Bee Tool", "Gifted non-Basic bee detected."):
                            return
                    inspection["next_item"] = "basicegg"
                    inspection["message"] = "Gifted non-Basic skipped. Returning to Basic Eggs."
                    self._update_status(message=inspection["message"])

                next_item = inspection["next_item"]

            raise RuntimeError("Stopped by user.")
        except Exception as exc:
            result = "stopped" if self._stop_event.is_set() else "error"
            message = str(exc)
            if message == "Stopped by user.":
                result = "stopped"
            self._update_status(running=False, state="finished", result=result, message=message)
            self._emit_finished_once(result, message)
        finally:
            try:
                if self._inventory_open:
                    self._toggle_inventory("close")
            except Exception:
                pass
            try:
                mouse.mouseUp()
            except Exception:
                pass
            self._update_status(running=False)
            with self._lock:
                result = self._status.get("result", "")
                message = self._status.get("message", "Tool finished.")
                self._thread = None
            if result:
                self._emit_finished_once(result, message)
