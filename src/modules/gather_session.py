"""Gather session pattern execution and failure policy."""

import dis
import os
from collections import deque

from modules.controls.keyboard import keyboard
from modules.controls.sleep import paused_seconds


AI_PATTERNS = {"fuzzy_ai_gather", "blooms_ai"}
FALLBACK_PATTERN = "e_lol"
# Keys are lowercase filenames without extensions. Unlisted patterns work everywhere.
PATTERN_FIELDS = {
    "pineskirt": {"pine tree"},
    "bamb_dupe": {"bamboo"},
    "bambe": {"bamboo"},
    "bambootiquev2": {"bamboo"},
    "hive_hub": {"hive hub"},
    "pine_dupe": {"pine tree"},
    "pine_drift": {"pine tree"},
    "pepper_sense": {"pepper"},
    "rose_sense": {"rose"},
    "strabry_sense": {"strawberry"},
    "target_sense": {"pepper", "rose", "strawberry"},
    "general_booster": {
        "sunflower", "dandelion", "mushroom", "blue flower", "clover",
        "strawberry", "spider", "bamboo", "pineapple", "stump", "cactus",
        "pumpkin", "pine tree", "rose", "mountain top", "pepper", "coconut",
    },
}


def pattern_supports_field(pattern, field):
    fields = PATTERN_FIELDS.get(str(pattern).lower())
    return fields is None or str(field).lower().replace("_", " ") in fields


PATTERN_SIZES = {"xs": 0.25, "s": 0.5, "m": 1, "l": 1.5, "xl": 2}


def field_pattern_variables(field_setting):
    """Names a gather pattern reads for a field: movement keys (with its invert settings) and size."""
    fwdkey, leftkey, backkey, rightkey = "w", "a", "s", "d"
    invert_lr = bool(field_setting.get("invert_lr", False))
    invert_fb = bool(field_setting.get("invert_fb", False))
    sizeword = field_setting.get("size", "m")
    return {
        "fwdkey": fwdkey,
        "leftkey": leftkey,
        "backkey": backkey,
        "rightkey": rightkey,
        "rotleft": ",",
        "rotright": ".",
        "rotup": "pageup",
        "rotdown": "pagedown",
        "zoomin": "i",
        "zoomout": "o",
        "sc_space": "space",
        "tcfbkey": backkey if invert_fb else fwdkey,
        "afcfbkey": fwdkey if invert_fb else backkey,
        "tclrkey": rightkey if invert_lr else leftkey,
        "afclrkey": leftkey if invert_lr else rightkey,
        "facingcorner": 0,
        "sizeword": sizeword,
        "size": PATTERN_SIZES.get(sizeword, 1),
        "width": field_setting.get("width", 1),
        "alignment": field_setting.get("alignment", 0),
        "repetitions": field_setting.get("repetitions", 1),
    }


# Gather controls and the pattern variables that use them. A control is shown only for patterns that read one of its names.
PATTERN_CONTROL_VARIABLES = {
    "size": ("size", "sizeword"),
    "width": ("width",),
    "alignment": ("alignment",),
    "repetitions": ("repetitions",),
}


def pattern_controls(path):
    """The gather controls a pattern file reads, or None when that can't be told
    (not Python, doesn't compile, or reads the whole field settings)."""
    if not str(path).lower().endswith(".py"):
        return None
    try:
        with open(path, encoding="utf-8") as pattern_file:
            code = compile(pattern_file.read(), path, "exec")
    except Exception:
        return None
    # A name counts as read when the pattern loads it before assigning its own value.
    names = set()
    stored = set()
    for instruction in dis.get_instructions(code):
        if instruction.opname == "STORE_NAME":
            stored.add(instruction.argval)
        elif instruction.opname == "LOAD_NAME" and instruction.argval not in stored:
            names.add(instruction.argval)
    pending = [const for const in code.co_consts if hasattr(const, "co_code")]
    while pending:
        current = pending.pop()
        names.update(instruction.argval for instruction in dis.get_instructions(current)
                     if instruction.opname in ("LOAD_GLOBAL", "LOAD_NAME") and instruction.argval not in stored)
        pending.extend(const for const in current.co_consts if hasattr(const, "co_code"))
    if "fieldSetting" in names:
        return None
    return [control for control, variables in PATTERN_CONTROL_VARIABLES.items() if names.intersection(variables)]


def gather_entries(settings, field_settings, field=None):
    """Enabled gather-list entries as (field, settings) in list order, optionally only those in one field.
    An entry's own settings win; keys it doesn't have come from its field's settings."""
    fields = list(settings.get("fields", []))
    enabled = list(settings.get("fields_enabled", []))
    saved = settings.get("fields_settings") or []
    entries = []
    for index, name in enumerate(fields):
        name = str(name).replace("_", " ")
        if index >= len(enabled) or not enabled[index] or (field is not None and name != field):
            continue
        own = saved[index] if index < len(saved) and isinstance(saved[index], dict) else {}
        entries.append((name, {**field_settings.get(name, {}), **own}))
    return entries


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def convert_due(settings, backpack, minutes_since_convert):
    """Whether a finished gather should go back to convert.

    At or above the maximum backpack % it always converts (0 means every gather). Below it,
    it converts only after the minimum minutes, once the maximum minutes have passed since the
    last convert (0 turns this off) and the backpack is at least the minimum %."""
    max_backpack = _number(settings.get("convert_max_backpack", 0))
    if backpack >= max_backpack:
        return True
    if minutes_since_convert < _number(settings.get("convert_min_minutes", 0)):
        return False
    max_minutes = _number(settings.get("convert_max_minutes", 0))
    return 0 < max_minutes <= minutes_since_convert and backpack >= _number(settings.get("convert_min_backpack", 0))


class HeldCondition:
    """Reports when a condition has held, without a break, for a number of seconds (0 or less never fires)."""

    def __init__(self, seconds):
        self.seconds = _number(seconds)
        self._since = None

    def update(self, held, now):
        if not held:
            self._since = None
            return False
        if self._since is None:
            self._since = now
        return self.seconds > 0 and now - self._since >= self.seconds


class StuckWatch:
    """Tells a blocked character from a walking one while a movement key is held.

    update() takes how much the view changed since the last sample (None when no key is held or the
    gather is paused). The usual change while walking is the median of recent samples of at least
    min_motion, so time spent blocked never lowers it. A sample is still when the change is under
    still_ratio of that, so the cut needs no fixed pixel value. It never fires before a walk has been seen.
    Each time the view stays still for `seconds` it returns the next step: jump, turn, then reset.
    The steps start over once the character has moved freely for `seconds`."""

    STEPS = ("jump", "turn", "reset")

    def __init__(self, seconds=4, still_ratio=0.2, min_motion=2.0, memory=120):
        self._still = HeldCondition(seconds)
        self._moving = HeldCondition(seconds)
        self.still_ratio = still_ratio
        self.min_motion = min_motion
        self._changes = deque(maxlen=memory)
        self._step = 0

    def usual_change(self):
        ordered = sorted(self._changes)
        return ordered[len(ordered) // 2] if ordered else 0.0

    def update(self, change, now):
        if change is None:
            self._still.update(False, now)
            self._moving.update(False, now)
            return None
        if change >= self.min_motion:
            self._changes.append(change)
        usual = self.usual_change()
        still = usual > 0 and change < usual * self.still_ratio
        if self._moving.update(not still and usual > 0, now):
            self._step = 0
        if not self._still.update(still, now):
            return None
        self._still.update(False, now)
        step = self.STEPS[self._step]
        self._step = min(self._step + 1, len(self.STEPS) - 1)
        return step


class GatherSession:
    """Owns a Gather Session's clock, pattern execution, and cleanup."""

    def __init__(self, pattern_runner, now):
        self.pattern_runner = pattern_runner
        self._now = now
        self._started_at = None
        self._paused_at_start = 0.0
        self._cleanup = []
        self._finished = False

    def start(self, started_at=None):
        self._started_at = self._now() if started_at is None else started_at
        self._paused_at_start = paused_seconds()

    def elapsed(self):
        """Seconds since start, leaving out time spent paused. Time stands still during a pause."""
        if self._started_at is None:
            self.start()
        return self._now() - self._started_at - (paused_seconds() - self._paused_at_start)

    def run_cycle(self, namespace, owner=None):
        return self.pattern_runner.run_cycle(namespace, owner)

    def add_cleanup(self, callback):
        if callable(callback):
            self._cleanup.append(callback)

    def finish(self, namespace):
        """Run the pattern's and the session's cleanup once, however the gather ended."""
        if self._finished:
            return
        self._finished = True
        first_error = None
        try:
            self.pattern_runner.finish(namespace)
        except Exception as exc:
            first_error = exc
        for callback in reversed(self._cleanup):
            try:
                callback()
            except Exception as exc:
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error


class GatherPatternRunner:
    """Runs one session's selected pattern and owns its permanent fallback."""

    def __init__(self, project_root, selected_pattern, alert, fatal_exceptions=()):
        self._project_root = os.path.abspath(project_root)
        self._patterns_dir = os.path.join(self._project_root, "settings", "patterns")
        self._defaults_dir = os.path.join(self._project_root, "settings", "defaults", "patterns")
        self._alert = alert
        self._fatal_exceptions = fatal_exceptions
        self.selected_pattern = str(selected_pattern)
        self.active_pattern = self.selected_pattern
        self._alerted = False
        self._fallback_active = False
        self._code_cache = {}

    def run_cycle(self, namespace, owner=None):
        """Run one pattern cycle, falling back to e_lol for this session on failure.
        Returns the pattern that ran."""
        try:
            self._run(self.active_pattern, namespace)
            error = self._ai_runtime_error(namespace, owner)
            if error:
                raise RuntimeError(error)
        except self._fatal_exceptions:
            raise
        except Exception as exc:
            if self.active_pattern == FALLBACK_PATTERN:
                raise
            keyboard.releaseMovement()
            self._activate_fallback(self.active_pattern, exc)
            self._run(FALLBACK_PATTERN, namespace)
        return self.active_pattern

    def warmup(self, namespace):
        """Run an AI pattern's existing warmup without changing its implementation.
        Returns the pattern the gather should use."""
        try:
            self._run(self.active_pattern, namespace)
        except self._fatal_exceptions:
            raise
        except Exception as exc:
            self._activate_fallback(self.active_pattern, exc)
        return self.active_pattern

    def mark_failed(self, error):
        """Record a warmup failure before the first gather cycle."""
        if self.active_pattern != FALLBACK_PATTERN:
            self._activate_fallback(self.active_pattern, error)

    def finish(self, namespace):
        callback = namespace.get("onGatherEnd")
        if callable(callback):
            callback()

    def _run(self, pattern, namespace):
        # the fallback runs the shipped e_lol, so a broken edit of e_lol can't break it too
        directory = self._defaults_dir if pattern == FALLBACK_PATTERN and self._fallback_active else self._patterns_dir
        path = self._path(directory, pattern)
        stat = os.stat(path)
        signature = (stat.st_mtime_ns, stat.st_size)
        cached = self._code_cache.get(path)
        if cached is None or cached[0] != signature:
            with open(path) as pattern_file:
                code = compile(pattern_file.read(), path, "exec")
            self._code_cache[path] = (signature, code)
        else:
            code = cached[1]
        exec(code, namespace)

    def _activate_fallback(self, failed_pattern, error):
        self.active_pattern = FALLBACK_PATTERN
        self._fallback_active = True
        if self._alerted:
            return
        self._alerted = True
        self._alert(failed_pattern, str(error))

    def _ai_runtime_error(self, namespace, owner):
        if self.active_pattern not in AI_PATTERNS:
            return ""
        state_names = {
            "fuzzy_ai_gather": ("_FUZZY_AI_GATHER_STATE", "_fuzzy_ai_gather_state"),
            "blooms_ai": ("_BLOOMS_AI_STATE", "_blooms_ai_state"),
        }
        global_name, attribute_name = state_names[self.active_pattern]
        state = namespace.get(global_name)
        if not isinstance(state, dict) and owner is not None:
            state = getattr(owner, attribute_name, {})
        if not isinstance(state, dict) or state.get("ready"):
            return ""
        return str(state.get("error", "") or "")

    @staticmethod
    def _path(directory, pattern):
        name = os.path.basename(str(pattern))
        if name != pattern or name in ("", ".", ".."):
            raise ValueError("invalid pattern name")
        return os.path.join(directory, f"{name}.py")
