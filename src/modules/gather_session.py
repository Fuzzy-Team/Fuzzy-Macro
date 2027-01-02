"""Gather session pattern execution and failure policy."""

import ast
import os
import re

from modules.controls.keyboard import keyboard
from modules.controls.sleep import paused_seconds
from modules.misc.pattern_names import resolve_pattern_name
from modules.misc.settings_defaults import DEFAULT_AI_PATTERN_PRESETS, PATTERN_SCRIPTS
from modules.misc.settingsManager import mergeGatherEntry
from modules.quest_planning import AI_PATTERN_FIELDS, FIELDS


FALLBACK_PATTERN = "e_lol"
# Keys are lowercase filenames without extensions. Unlisted patterns work everywhere.
PATTERN_FIELDS = {
    "pineskirt": {"pine tree"},
    "bamb_dupe": {"bamboo"},
    "bambe": {"bamboo", "spider"},
    "bambootiquev2": {"bamboo"},
    "hive_hub": {"hive hub"},
    "pine_dupe": {"pine tree"},
    "pine_drift": {"pine tree"},
    "pepper_sense": {"pepper"},
    "rose_sense": {"rose"},
    "smoll_cactus": {"cactus"},
    "strabry_sense": {"strawberry"},
    "target_sense": {"pepper", "rose", "strawberry"},
    **{pattern: set(fields) for pattern, fields in AI_PATTERN_FIELDS.items()},
    "general_booster": set(FIELDS),
}


def pattern_supports_field(pattern, field):
    fields = PATTERN_FIELDS.get(str(pattern).lower())
    return fields is None or str(field).lower().replace("_", " ") in fields


def ai_state_name(pattern):
    """The macro attribute an AI pattern's file keeps its state in. Its global has the same name in capitals."""
    return f"_{PATTERN_SCRIPTS.get(pattern, pattern)}_state"


PATTERN_SIZES = {"xs": 0.25, "s": 0.5, "m": 1, "l": 1.5, "xl": 2}


def field_pattern_variables(field_setting):
    """Names a gather pattern reads for a field: movement, camera and zoom keys (with its invert settings), size, width, alignment and repetitions."""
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


# the names above that carry each setting on the Gather page
PATTERN_SETTING_NAMES = {
    "size": {"size", "sizeword"},
    "width": {"width"},
    "alignment": {"alignment"},
    "repetitions": {"repetitions"},
    "invert_lr": {"invert_lr", "tclrkey", "afclrkey"},
    "invert_fb": {"invert_fb", "tcfbkey", "afcfbkey"},
}


def unused_pattern_settings(source):
    """The settings a pattern's code never reads, or [] when its code can't tell."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    read, own = set(), set()
    for statement in tree.body:
        names = set()
        for node in ast.walk(statement):
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store):
                names.add(node.id)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                names.update(re.findall(r"\w+", node.value))  # globals().get("size")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in ("exec", "eval"):
                    return []
                # other code gets every name and may read any of them
                for argument in node.args + [keyword.value for keyword in node.keywords]:
                    if (isinstance(argument, ast.Call) and isinstance(argument.func, ast.Name)
                            and argument.func.id in ("globals", "locals", "vars")):
                        return []
        if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Constant):
            # the pattern sets its own value before reading the one from the settings
            own.update(target.id for target in statement.targets
                       if isinstance(target, ast.Name) and target.id not in read)
        read |= names
    return [setting for setting, names in PATTERN_SETTING_NAMES.items() if not names & (read - own)]


def gather_task_id(key, settings):
    """A separately ordered slot still uses its field's rules and mode filters."""
    if not key.startswith("slot:"):
        return key
    index = key[5:]
    fields = settings.get("fields", [])
    if not index.isdecimal() or int(index) >= len(fields):
        return ""
    return "gather_" + fields[int(index)].replace(" ", "_")


def gather_entries(settings, field_settings, field=None, *, queue_key=None, order=()):
    """numbered_gather_entries without the numbers."""
    return [entry[1:] for entry in numbered_gather_entries(settings, field_settings, field, queue_key=queue_key, order=order)]


def numbered_gather_entries(settings, field_settings, field=None, *, queue_key=None, order=()):
    """Enabled gather-list entries as (number, field, settings) in list order, optionally only those in one field.
    An entry's own settings win; keys it doesn't have come from its field's settings."""
    fields = list(settings.get("fields", []))
    enabled = list(settings.get("fields_enabled", []))
    saved = settings.get("fields_settings") or []
    entries = []
    for index, name in enumerate(fields):
        name = str(name).replace("_", " ")
        if index >= len(enabled) or not enabled[index] or (field is not None and name != field):
            continue
        if queue_key is not None:
            slot = f"slot:{index}"
            # Old profiles group all copies under the field. A moved copy runs only at its own slot.
            if (slot if slot in order else "gather_" + name.replace(" ", "_")) != queue_key:
                continue
        own = saved[index] if index < len(saved) and isinstance(saved[index], dict) else {}
        entries.append((index, name, mergeGatherEntry(name, field_settings.get(name, {}), own)))
    return entries


def entry_identity(settings, index):
    """What tells a gather-list entry from the others wherever it is moved to: its field and own settings."""
    saved = settings.get("fields_settings") or []
    own = saved[index] if index < len(saved) and isinstance(saved[index], dict) else {}
    return str(settings.get("fields", [])[index]).replace("_", " "), dict(own)


def waiting_entries(settings, gathered):
    """Numbers of the gather-list entries still to run, given the (number, identity) of those gathered already."""
    enabled = list(settings.get("fields_enabled", []))
    # switched on first, so a gather is not counted against a switched off twin
    left = {index: entry_identity(settings, index) for index in sorted(
        range(len(settings.get("fields", []))), key=lambda i: not (i < len(enabled) and enabled[i]))}
    moved, edited = [], []
    for number, entry in gathered:
        if left.get(number) == entry:  # still in its place, which tells it from an identical twin
            del left[number]
        else:
            moved.append(entry)
    for entry in moved:
        index = next((index for index, other in left.items() if other == entry), None)
        if index is None:
            edited.append(entry)
        else:
            del left[index]
    for field, _own in edited:  # its settings were changed since, so any entry of the field will do
        index = next((index for index, other in left.items() if other[0] == field), None)
        left.pop(index, None)
    return set(left)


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
        self.active_pattern = str(selected_pattern)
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

    def warmup(self, namespace, owner=None):
        """Run an AI pattern's existing warmup without changing its implementation.
        Returns the pattern the gather should use."""
        try:
            self._run(self.active_pattern, namespace)
            error = self._ai_runtime_error(namespace, owner)
            if error:
                raise RuntimeError(error)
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
        self._alert(failed_pattern, str(error))

    def _ai_runtime_error(self, namespace, owner):
        if self.active_pattern not in DEFAULT_AI_PATTERN_PRESETS:
            return ""
        attribute_name = ai_state_name(self.active_pattern)
        state = namespace.get(attribute_name.upper())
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
        filename = f"{PATTERN_SCRIPTS.get(name, name)}.py"
        try:
            filenames = os.listdir(directory)
        except OSError:
            # Let stat report the original path's error if the directory can't be listed.
            filenames = ()
        return os.path.join(directory, resolve_pattern_name(filename, filenames) or filename)
