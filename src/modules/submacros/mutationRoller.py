import math
import re
import threading
import time

import pyautogui as pag

import modules.controls.mouse as mouse
import modules.misc.appManager as appManager
from modules.misc.imageManipulation import adjustImage
from modules.screen.imageSearch import locateImageOnScreen
from modules.screen.screenshot import mssScreenshot
from modules.submacros.autoGiftedBasicBee import AutoGiftedBasicBeeRunner

# name: (can be flat, can be percent)
MUTATION_TYPES = {
    "Ability Rate": (False, True),
    "Gather Amount": (True, True),
    "Convert Amount": (True, True),
    "Instant Conversion": (False, True),
    "Critical Chance": (False, True),
    "Attack": (True, True),
    "Energy": (False, True),
    "Movespeed": (True, False),
}
MAX_MINIMUM = 1000000
MAX_ROLLS = 1000000
MAX_NEONBERRIES = 1000
CAPTURE_DELAY = 3  # seconds to hover over the bee before its slot is captured
SETTLE_AFTER_ROLL = 0.75  # seconds for the new result to appear after confirming
READ_TIMEOUT = 8.0  # seconds without a readable result before the tool stops
NEON_INTERVAL = 11 * 60  # seconds between Neonberries


# ------------------------------ OCR parsing --------------------------------

def _compact(text):
    return re.sub(r"[^a-z0-9+%.,]", "", str(text).lower())


_TYPES_BY_LABEL = {_compact(name): name for name in MUTATION_TYPES}
_AMOUNT_FIRST = re.compile(r"^([0-9]{1,6}(?:[.,][0-9]{1,2})?)(%?)([a-z]+)$")
_NAME_FIRST = re.compile(r"^([a-z]+)\+?([0-9]{1,6}(?:[.,][0-9]{1,2})?)(%?)$")
_LABEL_ALIASES = {"beeabilityrate": "abilityrate", "critchance": "criticalchance"}


def _lines(entries):
    """OCR entries as (left, top, right, bottom, text, confidence); malformed entries are dropped."""
    lines = []
    for entry in entries or []:
        try:
            bbox, (text, confidence) = entry[0], entry[1]
            xs = [point[0] for point in bbox]
            ys = [point[1] for point in bbox]
            if isinstance(text, str) and text.strip():
                lines.append((min(xs), min(ys), max(xs), max(ys), text, confidence))
        except (TypeError, IndexError, ValueError):
            continue
    return lines


def _usable(line):
    try:
        return line[5] is None or 0.5 <= float(line[5]) <= 1
    except (TypeError, ValueError):
        return False


def _is_mutation_value(label):
    """True for a line like "+5% Ability Rate" whose name is a known mutation, however the heading read."""
    value = label[1:] if label.startswith("+") else label
    match = _AMOUNT_FIRST.match(value)
    name = match.group(3) if match else None
    if not match:
        match = _NAME_FIRST.match(value)
        name = match.group(1) if match else None
    return name is not None and _LABEL_ALIASES.get(name, name) in _TYPES_BY_LABEL


def parse_mutation(entries):
    """Read the Mutation block of a bee result.
    Returns ("present", (name, value, percent)), ("absent", None) when the bee result
    is on screen without a mutation, or ("unknown", None) when it can't be read."""
    unknown = ("unknown", None)
    heading = None
    uncertain = bee_visible = False
    lines = _lines(entries)
    for line in lines:
        label = _compact(line[4])
        if label == "mutation":
            if heading or not _usable(line):
                return unknown
            heading = line
        elif "mutation" in label or label.startswith("mutat") or _is_mutation_value(label):
            uncertain = True
        if "bee" in label and _usable(line):
            bee_visible = True
    if not heading:
        return unknown if uncertain or not bee_visible else ("absent", None)

    left, top, right, bottom = heading[:4]
    width, height = right - left, bottom - top
    rows = []
    for line in lines:
        if line is heading or line[0] < left - width * 0.3 or line[2] > left + width * 1.3 \
                or line[1] < top + height * 0.65 or line[3] > top + height * 6:
            continue
        if not _usable(line):
            return unknown
        rows.append(line)
    rows.sort(key=lambda line: (line[1], line[0]))
    value = "".join(_compact(line[4]) for line in rows)
    if value.startswith("+"):
        value = value[1:]
    match = _AMOUNT_FIRST.match(value)
    if match:
        amount, unit, name = match.groups()
    else:
        match = _NAME_FIRST.match(value)
        if not match:
            return unknown
        name, amount, unit = match.groups()
    name = _TYPES_BY_LABEL.get(_LABEL_ALIASES.get(name, name))
    percent = unit == "%"
    if not name or not MUTATION_TYPES[name][1 if percent else 0]:
        return unknown
    number = float(amount.replace(",", "."))
    if number <= 0:
        return unknown
    return "present", (name, number, percent)


def mutation_matches(mutation, rules):
    """True when the mutation satisfies any rule; no rules means any mutation does."""
    name, value, percent = mutation
    if not rules:
        return True
    return any(
        rule["name"] == name and (rule["min"] == 0 or (rule["percent"] == percent and value >= rule["min"]))
        for rule in rules
    )


def describe(mutation):
    name, value, percent = mutation
    return "+{:g}{} {}".format(value, "%" if percent else "", name)


def normalize_config(raw):
    """Validate the settings from the UI. Raises ValueError with a message for the user."""
    raw = raw or {}
    rules = []
    for entry in raw.get("mutations") or []:
        name = entry.get("name")
        if not name:
            continue
        if name not in MUTATION_TYPES:
            raise ValueError("Unknown mutation: {}.".format(name))
        if any(rule["name"] == name for rule in rules):
            raise ValueError("Each mutation can only be picked once.")
        try:
            minimum = float(entry.get("min") or 0)
        except (TypeError, ValueError):
            raise ValueError("Min must be a number.")
        percent = bool(entry.get("percent"))
        if not math.isfinite(minimum) or minimum < 0 or minimum > MAX_MINIMUM:
            raise ValueError("Min for {} must be between 0 and {}.".format(name, MAX_MINIMUM))
        if minimum > 0 and not MUTATION_TYPES[name][1 if percent else 0]:
            raise ValueError("{} can't be {}; clear its min or pick the other form.".format(name, "percent" if percent else "flat"))
        rules.append({"name": name, "min": minimum, "percent": percent})
    try:
        rolls = int(raw.get("rolls") or 0)
        neon_limit = int(raw.get("neon_limit") or 0)
    except (TypeError, ValueError):
        raise ValueError("Roll and Neonberry limits must be whole numbers.")
    if not 1 <= rolls <= MAX_ROLLS:
        raise ValueError("Set a Royal Jelly roll limit between 1 and {}.".format(MAX_ROLLS))
    neon = bool(raw.get("neon"))
    if neon and not 1 <= neon_limit <= MAX_NEONBERRIES:
        raise ValueError("Set a Neonberry limit between 1 and {}.".format(MAX_NEONBERRIES))
    return {"mutations": rules, "rolls": rolls, "neon": neon, "neon_limit": neon_limit}


# -------------------------------- Runner -----------------------------------

class MutationRollerRunner(AutoGiftedBasicBeeRunner):
    """Uses Royal Jelly on the bee under the cursor until its mutation matches the filter."""

    def _fresh_status(self):
        return {
            "running": False,
            "state": "idle",
            "message": "Ready",
            "result": "",
            "rolls": 0,
            "neonberries": 0,
            "mutation": "",
            "last_detected_text": "",
            "bee_slot_x": None,
            "bee_slot_y": None,
        }

    def start(self, config, run_state=3):
        if run_state != 3:
            return {"ok": False, "message": "Stop the macro before starting this tool."}
        try:
            config = normalize_config(config)
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        with self._lock:
            if self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tool is already running."}
            self._stop_event.clear()
            self._final_event_sent = False
            self._roblox_window = None
            self._inventory_open = False
            self._status = self._fresh_status()
            self._status.update(running=True, state="starting", message="Preparing Roblox window.")
            self._thread = threading.Thread(target=self._run, args=(config,), daemon=True)
            self._thread.start()
        self._emit_event("started", message="Tool started. Roblox will be focused automatically.")
        return {"ok": True, "message": "Tool started. Roblox will be focused automatically."}

    def stop(self):
        # keep the final message of a finished run
        if self.is_active():
            return super().stop()
        return {"ok": True, "message": "Stop requested."}

    def _finish(self, result, message):
        self._update_status(running=False, state="finished", result=result, message=message)
        self._emit_finished_once(result, message)

    def _check_window(self):
        if not appManager.isAppOpen("Roblox") or appManager.getWindowSize("roblox roblox") != self._window_bounds:
            raise RuntimeError("The Roblox window changed. Start the tool again and re-select the bee.")

    def _use_item(self, item, label):
        position = self._find_item_in_inventory(item)
        if not position:
            raise RuntimeError("You ran out of {}.".format(label))
        self._check_window()  # the search can scroll for a while; don't drag onto a moved window
        self._drag_item_to_bee_slot(position, self._bee_slot)

    def _roll(self):
        self._update_status(message="Using Royal Jelly.")
        self._use_item("royaljelly", "Royal Jellies")
        if not self._wait_for_yes_and_click():
            raise RuntimeError("Could not find the Royal Jelly confirmation prompt. Stopped without rolling again.")
        self._update_status(rolls=self.get_status()["rolls"] + 1)

    def _feed_neonberry(self):
        self._update_status(message="Feeding a Neonberry.")
        self._use_item("neonberry", "Neonberries")
        window = self._roblox_window
        button = adjustImage("./images/menu", "feed", window.display_type)
        x = window.mx + (54 * window.mw) // 100 - 300
        y = window.my + window.yOffset + (46 * window.mh) // 100 - 59
        found = None
        for _ in range(10):
            self._raise_if_stopped()
            time.sleep(0.2)
            found = locateImageOnScreen(button, x, y, 300, 120, 0.75)
            if found:
                break
        if not found:
            raise RuntimeError("Could not find the Neonberry feed menu. Stopped without rolling.")
        button_x, button_y = [value // window.multi for value in found[1]]
        mouse.moveTo(x + button_x + 150, y + button_y + 8)  # quantity box
        time.sleep(0.1)
        for _ in range(2):
            mouse.click()
            time.sleep(0.02)
        pag.write("1")
        mouse.moveTo(x + button_x, y + button_y)
        time.sleep(0.1)
        for _ in range(2):
            mouse.click()
            time.sleep(0.02)
        for _ in range(10):
            self._raise_if_stopped()
            time.sleep(0.2)
            if not locateImageOnScreen(button, x, y, 300, 120, 0.75):
                self._update_status(neonberries=self.get_status()["neonberries"] + 1)
                return
        raise RuntimeError("The Neonberry feed was not confirmed. Stopped without rolling.")

    def _read_panel(self):
        import modules.screen.ocr as ocr

        window = self._roblox_window
        image = mssScreenshot(
            window.mx + int(window.mw * 0.2), window.my + int(window.mh * 0.15),
            int(window.mw * 0.6), int(window.mh * 0.8),
        )
        entries = ocr.ocrRead(image)
        self._update_status(last_detected_text=" | ".join(line[4] for line in _lines(entries)))
        return parse_mutation(entries)

    def _await_mutation(self):
        """Read the result until two reads agree. Raises if that doesn't happen in time."""
        end = time.time() + READ_TIMEOUT
        last = None
        while time.time() < end:
            self._raise_if_stopped()
            result = self._read_panel()
            if result[0] != "unknown":
                if result == last:
                    return result
                last = result
            else:
                last = None
            time.sleep(0.15)
        raise RuntimeError("Could not read the mutation. Stopped without rolling again; check the bee result.")

    def _run(self, config):
        try:
            self._activate_roblox()
            self._window_bounds = appManager.getWindowSize("roblox roblox")
            for remaining in range(CAPTURE_DELAY, 0, -1):
                self._raise_if_stopped()
                self._update_status(state="positioning", message="Hover over the bee. Capturing in {}s.".format(remaining))
                time.sleep(1)
            self._bee_slot = mouse.getPos()
            self._update_status(
                state="rolling", message="Bee captured. Starting rolls.",
                bee_slot_x=int(self._bee_slot[0]), bee_slot_y=int(self._bee_slot[1]),
            )

            next_neon = 0
            while True:
                self._raise_if_stopped()
                self._check_window()
                status = self.get_status()
                if status["rolls"] >= config["rolls"]:
                    self._finish("stopped", "Royal Jelly roll limit reached.")
                    return
                if config["neon"] and time.time() >= next_neon:
                    if status["neonberries"] >= config["neon_limit"]:
                        self._finish("stopped", "Neonberry limit reached.")
                        return
                    self._feed_neonberry()
                    next_neon = time.time() + NEON_INTERVAL
                self._roll()
                self._update_status(message="Reading the result.")
                time.sleep(SETTLE_AFTER_ROLL)
                kind, mutation = self._await_mutation()
                self._update_status(mutation=describe(mutation) if mutation else "None")
                if mutation and mutation_matches(mutation, config["mutations"]):
                    self._finish("success", "Match found: {}. The bee result is left open.".format(describe(mutation)))
                    return
        except Exception as exc:
            message = str(exc)
            stopped = self._stop_event.is_set() or message == "Stopped by user."
            self._finish("stopped" if stopped else "error", "Stopped by user." if stopped else message)
        finally:
            try:
                mouse.mouseUp()
            except Exception:
                pass  # releasing is best effort; the run is already over
            self._update_status(running=False)
            with self._lock:
                self._thread = None
