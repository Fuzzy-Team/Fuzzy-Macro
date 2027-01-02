import ast
import copy
import filecmp
import os
import shutil
import json
import tempfile
import threading
from datetime import datetime
import re

from .macro_profile import (
    MacroProfileError,
    MacroProfileStore,
    MacroProfileValidationError,
    fileLock,
    format_settings,
    readFile,
    replaceFile,
    setting_problem,
    switch_entry_field,
    _parse_setting,
)

from modules.logging import terminal
from modules.misc import hive_colors
from .pattern_names import resolve_pattern_name
from .preset_store import ACCOUNT, KINDS, PRESET, PresetAccountStore, Selection, coerce
from .settings_split import is_preset_setting
from .settings_defaults import (
    AI_TOKEN_ORDERS,
    DEFAULT_AFB,
    DEFAULT_AI_PATTERN_PRESETS,
    DEFAULT_AUTO_PLANTERS,
    DEFAULT_BLENDER,
    DEFAULT_CURRENT_PROFILE,
    DEFAULT_FIELD_AI_PATTERN_PRESETS,
    DEFAULT_FIELDS,
    DEFAULT_FUZZY_AI_TOKEN_RANKING,
    DEFAULT_FUZZY_AI_TOKEN_RANKINGS,
    OLD_AI_TOKEN_RANKINGS,
    DEFAULT_GENERAL_SETTINGS,
    DEFAULT_HOTBAR_TIMINGS,
    DEFAULT_HOURLY_REPORT_HISTORY,
    DEFAULT_MANUAL_PLANTERS,
    DEFAULT_PROFILE_SETTINGS,
    DEFAULT_STICKER_STACK,
    DEFAULT_TIMINGS,
    FIELD_PATTERN_PRESETS_KEY,
    PATTERN_SCRIPTS,
)

presetName = DEFAULT_CURRENT_PROFILE
accountName = DEFAULT_CURRENT_PROFILE
# The same patterns as update.py's PATTERN_OVERWRITE_EXCEPTIONS. Importing that file here would load requests
# before the app can say what is wrong with a damaged package.
BUILT_IN_AI_PATTERNS = {"blooms_ai.py", "fuzzy_ai_gather.py", "red_ai_gather.py"}

_macro_profile_store = None
_app_run_state = None


def emptyAutoPlanterSlot():
    return {
        "planter": "",
        "nectar": "",
        "field": "",
        "harvest_time": 0,
        "nectar_est_percent": 0,
        "placed_time": 0,
        "grow_duration": 0,
        "natural_grow_duration": 0,
        "bonus": False,
        # placed for a schedule, so auto early harvest leaves it alone
        "scheduled": False,
    }

def loadCurrentProfile():
    """Load the selected preset and account from persistent storage"""
    global presetName, accountName
    try:
        if os.path.exists(SELECTION_FILE):
            saved = json.loads(readFile(SELECTION_FILE, "r"))
            if os.path.isfile(_itemPath(PRESET, saved.get("preset"))):
                presetName = saved["preset"]
            if os.path.isfile(_itemPath(ACCOUNT, saved.get("account"))):
                accountName = saved["account"]
    except Exception as e:
        terminal.warn(f"Could not load the selected preset and account: {e}")

def saveCurrentProfile():
    """Save the selected preset and account to persistent storage"""
    try:
        _writeJsonFile(SELECTION_FILE, {"preset": presetName, "account": accountName})
    except Exception as e:
        terminal.warn(f"Could not save the selected preset and account: {e}")

def currentSelection():
    return Selection(presetName, accountName)

# Get the project root directory (4 levels up from this file: src/modules/misc/settingsManager.py)
def getProjectRoot():
    """Get the project root directory path"""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# The selected preset and account
SELECTION_FILE = os.path.join(getProjectRoot(), "src", "data", "user", "selection.json")
# Left by versions that used profiles; only read to convert them
CURRENT_PROFILE_FILE = os.path.join(getProjectRoot(), "src", "data", "user", "current_profile.txt")
FUZZY_AI_TOKEN_RANKINGS_FILE = os.path.join(getProjectRoot(), "src", "data", "user", "fuzzy_ai_token_rankings.json")

# Runtime files that describe one Roblox account's progress, so each account keeps its own
ACCOUNT_DATA_FILES = (
    "timings.txt", "AFB.txt", "blender.txt", "sticker_stack.txt", "hotbar_timings.txt", "manualplanters.txt",
    "auto_planters.json", "planter_bonus_loot.json", "planter_clock.json", "planter_clock.json.lock",
    "planter_schedule.json", "nectar_reading.json", "task_rule_history.json",
    "hotbar_uses.txt", "hotbar_buff_tool_timings.txt", "pattern_trips.json", "walk_check.json",
)

# Helper functions for common paths
def getProfilesDir():
    """The profiles of earlier versions, converted once and then left alone"""
    return os.path.join(getProjectRoot(), "settings", "profiles")

def getPresetsDir():
    return os.path.join(getProjectRoot(), "settings", "presets")

def getAccountsDir():
    return os.path.join(getProjectRoot(), "settings", "accounts")

def _itemsDir(kind):
    if kind not in KINDS:
        raise MacroProfileValidationError("kind", "choose preset or account")
    return getPresetsDir() if kind == PRESET else getAccountsDir()

def _itemPath(kind, name):
    return os.path.join(_itemsDir(kind), f"{name}.json")

def _getMacroProfileStore():
    global _macro_profile_store
    if _macro_profile_store is None:
        _macro_profile_store = PresetAccountStore(
            getPresetsDir(),
            getAccountsDir(),
            getDefaultProfileSettings(),
            getDefaultGeneralSettings(),
            loadDefaultFields(),
            field_normalizer=normalizeFieldSettings,
            entry_merger=mergeGatherEntry,
        )
    return _macro_profile_store

def _isValidProfileName(name):
    try:
        _getMacroProfileStore().path(PRESET, name)
        return True
    except MacroProfileValidationError:
        return False

def _newProfileNameError(name):
    if not _isValidProfileName(name):
        return "Invalid name"
    if name.startswith("."):
        return "Name cannot start with a dot"
    return None

def initializeMacroProfile(selection=None):
    """Create missing files and run pending migrations for a preset and account."""
    if selection is None:
        loadCurrentProfile()
    return _getMacroProfileStore().initialize(selection or currentSelection())

def loadMacroProfile(selection=None):
    """Return {profile, settings, fields, errors, warnings} without changing files.

    Without a selection, the selected one is re-read first so a switch made by another
    process (the GUI or the Discord bot) is seen.
    """
    if selection is None:
        loadCurrentProfile()
    return _getMacroProfileStore().load(selection or currentSelection())

def applyMacroProfileChange(scope, setting, value):
    """Apply one validated change and return a structured result for the GUI."""
    loadCurrentProfile()
    try:
        _getMacroProfileStore().apply_change(currentSelection(), scope, setting, value)
        return {"ok": True}
    except MacroProfileValidationError as exc:
        return {"ok": False, "error": exc.as_dict()}
    except MacroProfileError as exc:
        return {"ok": False, "error": {"setting": setting, "reason": str(exc)}}

def getUserDataDir():
    """Get the runtime user data directory path."""
    return os.path.join(getProjectRoot(), "src", "data", "user")

def getAccountDataDir(name):
    return os.path.join(getUserDataDir(), "accounts", name)

def getUserDataPath(filename):
    """Get an absolute path under the runtime user data directory."""
    if filename not in ACCOUNT_DATA_FILES:
        return os.path.join(getUserDataDir(), filename)
    directory = getAccountDataDir(accountName)
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, filename)

def modeRunsTask(mode, taskId):
    """Boost and Resources modes run only some task types from the task list; other modes run everything."""
    if mode == "boost":
        return taskId.startswith("gather_") or taskId in (
            "auto_field_boost", "collect_blue_booster", "collect_red_booster", "collect_mountain_booster", "guiding_star_tap")
    if mode == "resources":
        return taskId.startswith(("kill_", "collect_")) or taskId in ("ant_challenge", "stinger_hunt", "mondo_buff")
    return True

def getDefaultProfileSettings():
    """Return a deep copy of hardcoded profile settings defaults."""
    return copy.deepcopy(DEFAULT_PROFILE_SETTINGS)

def getDefaultGeneralSettings():
    """Return a deep copy of hardcoded general settings defaults."""
    return copy.deepcopy(DEFAULT_GENERAL_SETTINGS)

def getSettingsDir():
    """Get the settings directory path"""
    return os.path.join(getProjectRoot(), "settings")

def getPatternsDir():
    """Get the patterns directory path"""
    return os.path.join(getProjectRoot(), "settings", "patterns")

def getFuzzyAIModelPath(model_filename):
    """Get the fixed fuzzy AI model path under src/data/models."""
    return os.path.join(getProjectRoot(), "src", "data", "models", model_filename)

def loadDefaultFields():
    """Load default field settings from hardcoded defaults."""
    return copy.deepcopy(DEFAULT_FIELDS)

# Settings files are small but read constantly (timings.txt alone is read dozens of times per
# gather cycle), so an unchanged file reuses its last parse. Saves drop the entry, and a file
# rewritten by another process still misses because replacing it gives it a new inode.
_READ_CACHE = {}  # abspath -> (file stamp, parsed settings)


def _writeAtomic(path, content):
    """Write to a temp file then replace, so a reader or a kill mid-write never sees a truncated file."""
    abs_path = os.path.abspath(path)
    directory = os.path.dirname(abs_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".settings_", suffix=".tmp", dir=directory or None)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        replaceFile(tmp_path, abs_path)
        _READ_CACHE.pop(abs_path, None)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise

def _writeTextFile(path, content):
    _writeAtomic(path, content if content.endswith("\n") or content == "" else content + "\n")

def _writeLiteralFile(path, value):
    _writeTextFile(path, str(value))

def _writeJsonFile(path, value):
    _writeAtomic(path, json.dumps(value, indent=3) + "\n")

def ensureUserFile(filename):
    """Create a single runtime user file from hardcoded defaults if missing."""
    path = getUserDataPath(filename)
    if os.path.exists(path):
        return path

    os.makedirs(getUserDataDir(), exist_ok=True)
    writers = {
        "timings.txt": lambda: saveDict(path, copy.deepcopy(DEFAULT_TIMINGS)),
        "AFB.txt": lambda: saveDict(path, copy.deepcopy(DEFAULT_AFB)),
        "blender.txt": lambda: _writeLiteralFile(path, copy.deepcopy(DEFAULT_BLENDER)),
        "sticker_stack.txt": lambda: _writeTextFile(path, str(DEFAULT_STICKER_STACK)),
        "hotbar_timings.txt": lambda: _writeLiteralFile(path, copy.deepcopy(DEFAULT_HOTBAR_TIMINGS)),
        "manualplanters.txt": lambda: _writeTextFile(path, DEFAULT_MANUAL_PLANTERS),
        "auto_planters.json": lambda: _writeJsonFile(path, copy.deepcopy(DEFAULT_AUTO_PLANTERS)),
        "planter_bonus_loot.json": lambda: _writeJsonFile(path, {}),
        "planter_clock.json": lambda: _writeJsonFile(path, {}),
        "planter_schedule.json": lambda: _writeJsonFile(path, {}),
        "nectar_reading.json": lambda: _writeJsonFile(path, {}),
        "alt_buff_states.txt": lambda: _writeLiteralFile(path, {}),
        "hourly_report_history.txt": lambda: _writeLiteralFile(path, copy.deepcopy(DEFAULT_HOURLY_REPORT_HISTORY)),
        "last_roblox_player.txt": lambda: _writeTextFile(path, ""),
    }
    writer = writers.get(filename)
    if writer is None:
        raise ValueError(f"No hardcoded default registered for user file: {filename}")
    writer()
    return path

def ensureDefaultPatterns():
    """Copy shipped patterns missing from settings/patterns.

    The built-in AI patterns must match the modules they import, so an older copy of one is replaced,
    as the updater does. Every other existing file is left alone.
    """
    defaults_dir = os.path.join(getSettingsDir(), "defaults", "patterns")
    patterns_dir = getPatternsDir()
    if not os.path.isdir(defaults_dir):
        return
    os.makedirs(patterns_dir, exist_ok=True)
    for filename in os.listdir(defaults_dir):
        if os.path.splitext(filename)[1].lower() not in (".py", ".ahk"):
            continue
        source = os.path.join(defaults_dir, filename)
        target = os.path.join(patterns_dir, filename)
        if not os.path.exists(target):
            shutil.copy2(source, target)
        elif filename in BUILT_IN_AI_PATTERNS and os.path.getmtime(source) > os.path.getmtime(target):
            try:
                if not filecmp.cmp(source, target, shallow=False):
                    shutil.copy2(source, target + ".new") # a copy cut short must not replace the working one
                    os.replace(target + ".new", target)
            except OSError as e:
                terminal.warn(f"Could not update the built-in pattern {filename}: {e}")

def _legacyStore(profiles_dir):
    return MacroProfileStore(profiles_dir, getDefaultProfileSettings(), getDefaultGeneralSettings(),
                             loadDefaultFields(), field_normalizer=normalizeFieldSettings,
                             entry_merger=mergeGatherEntry)

def _readLegacyProfile(path):
    """One old profile folder, upgraded to the current settings. Works on a copy: the folder is never changed."""
    with tempfile.TemporaryDirectory() as work:
        copied = os.path.join(work, "profile")
        shutil.copytree(path, copied)
        shared_general = os.path.join(getSettingsDir(), "generalsettings.txt")
        own_general = os.path.join(copied, "generalsettings.txt")
        if not os.path.exists(own_general) and os.path.exists(shared_general):
            shutil.copy2(shared_general, own_general)
        profile = _legacyStore(work).initialize("profile")
    if profile["errors"]:
        raise MacroProfileError("; ".join(profile["errors"]))
    return profile

def _writeNewPair(selection, profile, rankings):
    """Write a new preset and account from one profile's settings. Neither may already exist."""
    store = _getMacroProfileStore()
    documents = {kind: {"migration": len(MacroProfileStore.MIGRATIONS), "settings": {}} for kind in KINDS}
    for key, value in {**profile["profile_settings"], **profile["general_settings"]}.items():
        documents[PRESET if is_preset_setting(key) else ACCOUNT]["settings"][key] = value
    documents[PRESET]["fields"] = profile["fields"]
    documents[PRESET]["token_rankings"] = rankings
    try:
        for kind, name in zip(KINDS, selection):
            store.write_document(kind, name, documents[kind])
    except Exception:
        for kind, name in zip(KINDS, selection):
            if os.path.exists(store.path(kind, name)):
                os.remove(store.path(kind, name))
        raise

def convertProfiles():
    """Turn each old profile into a preset and an account of the same name, once. The profile
    folders and the shared progress files are copied from, never changed."""
    profiles_dir = getProfilesDir()
    if not os.path.isdir(profiles_dir):
        return
    names = sorted(name for name in os.listdir(profiles_dir)
                   if os.path.isdir(os.path.join(profiles_dir, name)) and not name.startswith("."))
    done_path = os.path.join(getSettingsDir(), "converted_profiles.json")
    os.makedirs(getSettingsDir(), exist_ok=True)
    with fileLock(done_path + ".lock", timeout=30):
        done = json.loads(readFile(done_path, "r")) if os.path.exists(done_path) else []
        pending = [name for name in names if name not in done]
        if not pending:
            return
        try:
            rankings = json.loads(readFile(FUZZY_AI_TOKEN_RANKINGS_FILE, "r"))
        except (OSError, ValueError):
            rankings = copy.deepcopy(DEFAULT_FUZZY_AI_TOKEN_RANKINGS)
        converted = []
        for name in pending:
            try:
                if not any(os.path.exists(_itemPath(kind, name)) for kind in KINDS):
                    profile = _readLegacyProfile(os.path.join(profiles_dir, name))
                    for filename in ACCOUNT_DATA_FILES:
                        shared = os.path.join(getUserDataDir(), filename)
                        if os.path.isfile(shared):
                            os.makedirs(getAccountDataDir(name), exist_ok=True)
                            shutil.copy2(shared, os.path.join(getAccountDataDir(name), filename))
                    _writeNewPair(Selection(name, name), profile, rankings)
                    terminal.info(f"Converted profile '{name}' into a preset and an account")
                converted.append(name)
            except Exception as e:
                terminal.warn(f"Could not convert profile '{name}', it is left as it was: {e}")
        _writeJsonFile(done_path, done + converted)
        if not os.path.exists(SELECTION_FILE):
            try:
                selected = readFile(CURRENT_PROFILE_FILE, "r").strip()
            except OSError:
                selected = ""
            if selected not in converted:
                selected = DEFAULT_CURRENT_PROFILE if DEFAULT_CURRENT_PROFILE in converted or not converted else converted[0]
            _writeJsonFile(SELECTION_FILE, {"preset": selected, "account": selected})

def ensureRuntimeData():
    """Create runtime directories, convert old profiles and add missing seed files."""
    global presetName, accountName
    os.makedirs(getUserDataDir(), exist_ok=True)
    ensureDefaultPatterns()
    convertProfiles()

    # Fresh install, or the selected one is gone: pick an existing one, else create "default".
    loadCurrentProfile()
    selected = {}
    for kind, name in zip(KINDS, currentSelection()):
        existing = listItems(kind)
        if name not in existing and existing:
            name = DEFAULT_CURRENT_PROFILE if DEFAULT_CURRENT_PROFILE in existing else existing[0]
        selected[kind] = name
    presetName, accountName = selected[PRESET], selected[ACCOUNT]
    saveCurrentProfile()

    for filename in (
        "timings.txt",
        "AFB.txt",
        "blender.txt",
        "sticker_stack.txt",
        "hotbar_timings.txt",
        "manualplanters.txt",
        "auto_planters.json",
        "hourly_report_history.txt",
    ):
        ensureUserFile(filename)

def saveUserSettingsFile(filename, data):
    saveDict(getUserDataPath(filename), data)

def loadUserJson(filename):
    path = ensureUserFile(filename)
    return json.loads(readFile(path, "r"))

def saveUserJson(filename, data):
    _writeJsonFile(getUserDataPath(filename), data)

def loadUserText(filename):
    path = ensureUserFile(filename)
    return readFile(path, "r")

def saveUserText(filename, text):
    _writeTextFile(getUserDataPath(filename), str(text))

_USER_LITERAL_CACHE = {}
_USER_LITERAL_CACHE_LOCK = threading.Lock()


def _cloneLiteral(value):
    if isinstance(value, dict):
        return {k: copy.deepcopy(v) if isinstance(v, (list, dict, set)) else v for k, v in value.items()}
    if isinstance(value, (list, set)):
        return copy.deepcopy(value)
    return value


def loadUserLiteral(filename):
    path = ensureUserFile(filename)
    try:
        stat = os.stat(path)
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    except OSError:
        stamp = None
    if stamp is not None:
        with _USER_LITERAL_CACHE_LOCK:
            cached = _USER_LITERAL_CACHE.get(path)
        if cached is not None and cached[0] == stamp:
            return _cloneLiteral(cached[1])
    raw = readFile(path, "r").strip()
    if not raw:
        value = [] if filename in ("manualplanters.txt", "hourly_report_history.txt") else None
    else:
        value = ast.literal_eval(raw)
    if stamp is not None:
        with _USER_LITERAL_CACHE_LOCK:
            _USER_LITERAL_CACHE[path] = (stamp, value)
        return _cloneLiteral(value)
    return value


def saveUserLiteral(filename, value):
    path = getUserDataPath(filename)
    _writeLiteralFile(path, value)
    with _USER_LITERAL_CACHE_LOCK:
        _USER_LITERAL_CACHE.pop(path, None)

def _defaultsForSettingsPath(path):
    """Resolve hardcoded defaults for known settings-style files."""
    name = os.path.basename(path)
    if name == "settings.txt":
        return getDefaultProfileSettings()
    if name == "generalsettings.txt":
        return getDefaultGeneralSettings()
    if name == "timings.txt":
        return copy.deepcopy(DEFAULT_TIMINGS)
    if name == "AFB.txt":
        return copy.deepcopy(DEFAULT_AFB)
    return None

def _stripAIGatherFieldKeys(settings):
    return {key: value for key, value in settings.items() if not str(key).startswith("fuzzy_ai_")}

def _buildDefaultAIPatternPreset(pattern, settings=None, field_name=None):
    """Build a starter AI pattern preset, keeping field-specific gather limits."""
    preset = {**_fieldSettingsWithoutPatternPresets(settings), **DEFAULT_AI_PATTERN_PRESETS[pattern]}
    # A field already on this pattern has the user's own values for it.
    if (settings or {}).get("shape") != pattern:
        preset.update(DEFAULT_FIELD_AI_PATTERN_PRESETS.get(field_name, {}).get(pattern, {}))
    return preset

def _ensureDefaultAIPatternPresets(settings, field_name=None):
    """Insert the default AI pattern presets when a field is missing them."""
    presets = _getFieldPatternPresets(settings)
    missing = [pattern for pattern in DEFAULT_AI_PATTERN_PRESETS if pattern not in presets]
    if not missing:
        return settings

    ensured = dict(settings)
    for pattern in missing:
        presets[pattern] = _buildDefaultAIPatternPreset(pattern, ensured, field_name)
    ensured[FIELD_PATTERN_PRESETS_KEY] = presets
    return ensured

def normalizeFieldSettings(field_name, settings, default_fields=None):
    """Merge bundled defaults into a field settings object."""
    if default_fields is None:
        default_fields = loadDefaultFields()

    normalized = {}

    default_field_settings = default_fields.get(field_name)
    normalized.update(
        _stripAIGatherFieldKeys(_fieldSettingsWithoutPatternPresets(default_field_settings))
    )
    normalized.update(
        _stripAIGatherFieldKeys(_fieldSettingsWithoutPatternPresets(settings))
    )

    # Merge pattern presets. Settings win. Do not inherit bundled AI pattern presets
    # onto existing fields — ensure builds those from the field's current values.
    default_presets = {
        pattern: preset
        for pattern, preset in _getFieldPatternPresets(default_field_settings).items()
        if pattern not in DEFAULT_AI_PATTERN_PRESETS
    }
    settings_presets = _getFieldPatternPresets(settings)
    merged_presets = {**default_presets, **settings_presets}
    if merged_presets:
        normalized[FIELD_PATTERN_PRESETS_KEY] = merged_presets

    ensured = _ensureDefaultAIPatternPresets(normalized, field_name)
    coerced = _coerceNestedValues(ensured)
    if isinstance(ensured.get("shape"), str):
        coerced["shape"] = ensured["shape"]
    coerced_presets = coerced.get(FIELD_PATTERN_PRESETS_KEY)
    ensured_presets = ensured.get(FIELD_PATTERN_PRESETS_KEY)
    if isinstance(coerced_presets, dict) and isinstance(ensured_presets, dict):
        for preset_name, preset in coerced_presets.items():
            orig_preset = ensured_presets.get(preset_name)
            if isinstance(preset, dict) and isinstance(orig_preset, dict) and isinstance(orig_preset.get("shape"), str):
                preset["shape"] = orig_preset["shape"]
    return coerced

def _getFieldPatternPresets(settings):
    if not isinstance(settings, dict):
        return {}
    presets = settings.get(FIELD_PATTERN_PRESETS_KEY, {})
    if isinstance(presets, dict):
        return {
            str(pattern): dict(preset)
            for pattern, preset in presets.items()
            if isinstance(preset, dict)
        }
    return {}

def _fieldSettingsWithoutPatternPresets(settings):
    if not isinstance(settings, dict):
        return {}
    return {
        key: value
        for key, value in settings.items()
        if key != FIELD_PATTERN_PRESETS_KEY
    }

def _saveFieldPatternPreset(presets, pattern, settings):
    if not pattern:
        return
    preset = _fieldSettingsWithoutPatternPresets(settings)
    preset["shape"] = pattern
    presets[pattern] = preset

def _applyFieldPatternPresets(existing_settings, incoming_settings):
    incoming_shape = incoming_settings.get("shape")
    existing_shape = existing_settings.get("shape")

    presets = _getFieldPatternPresets(existing_settings)
    presets.update(_getFieldPatternPresets(incoming_settings))
    for pattern in DEFAULT_AI_PATTERN_PRESETS:
        if pattern not in presets:
            presets[pattern] = _buildDefaultAIPatternPreset(pattern, incoming_settings)

    if existing_shape and existing_shape != incoming_shape:
        _saveFieldPatternPreset(presets, existing_shape, existing_settings)

    if existing_shape != incoming_shape and incoming_shape in presets:
        merged_settings = {
            **incoming_settings,
            **presets[incoming_shape],
            "shape": incoming_shape,
        }
    else:
        merged_settings = dict(incoming_settings)

    _saveFieldPatternPreset(presets, incoming_shape, merged_settings)
    merged_settings[FIELD_PATTERN_PRESETS_KEY] = presets
    return merged_settings

def _fieldSettingsWithCurrentPatternPreset(settings):
    exported_settings = dict(settings)
    presets = _getFieldPatternPresets(exported_settings)
    current_shape = exported_settings.get("shape")

    if current_shape in presets:
        exported_settings[FIELD_PATTERN_PRESETS_KEY] = {
            current_shape: dict(presets[current_shape])
        }
    else:
        exported_settings.pop(FIELD_PATTERN_PRESETS_KEY, None)

    return exported_settings

def _tokenRankingDefaults():
    return {
        "preferred_tokens": DEFAULT_FUZZY_AI_TOKEN_RANKING["preferred_tokens"],
        "ignored_tokens": DEFAULT_FUZZY_AI_TOKEN_RANKING["ignored_tokens"],
    }

def loadFuzzyAITokenRankings(strict=False):
    """Load the selected preset's per-field AI token rankings."""
    try:
        data = _getMacroProfileStore().token_rankings(presetName)
        if isinstance(data, dict):
            return data
        if strict and data is not None:
            raise ValueError("AI token rankings must be a JSON object")
    except Exception as e:
        if strict:
            raise
        terminal.warn(f"Could not load AI token rankings: {e}")
    return copy.deepcopy(DEFAULT_FUZZY_AI_TOKEN_RANKINGS)

def saveFuzzyAITokenRankings(data):
    _getMacroProfileStore().save_token_rankings(currentSelection(), data)

def _extractFuzzyAITokenRanking(rankings, field_name, color="all"):
    color = str(color or "all").strip().lower()
    field_rankings = rankings.get(field_name, {})
    is_hive = color in hive_colors.HIVE_COLORS
    defaults = hive_colors.preset_ranking(color) if is_hive else _tokenRankingDefaults()
    if not isinstance(field_rankings, dict):
        field_rankings = {}

    # Existing files stored one flat ranking per field.
    flat = "preferred_tokens" in field_rankings or "ignored_tokens" in field_rankings
    if is_hive:
        ranking = None if flat else field_rankings.get(color)
        if not isinstance(ranking, dict):
            return defaults
    elif flat:
        ranking = field_rankings
    else:
        ranking = field_rankings.get("standard", {})
    if not isinstance(ranking, dict):
        ranking = {}
    preferred_tokens = ranking.get("preferred_tokens")
    ignored_tokens = ranking.get("ignored_tokens")
    if not isinstance(preferred_tokens, str):
        preferred_tokens = defaults["preferred_tokens"]
    if not isinstance(ignored_tokens, str):
        ignored_tokens = defaults["ignored_tokens"]
    # The UI always saves every token to one of the two lists, so both empty
    # means the entry is unconfigured/corrupt. Keep a single empty list intact.
    if preferred_tokens == "" and ignored_tokens == "":
        return defaults
    saved = {"preferred_tokens": preferred_tokens, "ignored_tokens": ignored_tokens}
    return defaults if not is_hive and saved in OLD_AI_TOKEN_RANKINGS else saved

def loadFuzzyAITokenRanking(field_name, color="all"):
    """A field's ranking for a hive colour. A colour never saved starts from its preset."""
    return _extractFuzzyAITokenRanking(loadFuzzyAITokenRankings(), field_name, color)

def saveFuzzyAITokenRanking(field_name, ranking, color="all"):
    color = str(color or "all").strip().lower()
    # Refuse to overwrite all fields/colors with defaults if the file cannot be read or parsed.
    rankings = loadFuzzyAITokenRankings(strict=True)
    current = _extractFuzzyAITokenRanking(rankings, field_name, color)
    field_rankings = rankings.get(field_name, {})
    if not isinstance(field_rankings, dict):
        field_rankings = {}
    if "preferred_tokens" in field_rankings or "ignored_tokens" in field_rankings:
        field_rankings = {"standard": field_rankings}
    if isinstance(ranking, dict):
        if "preferred_tokens" in ranking and ranking["preferred_tokens"] is not None:
            current["preferred_tokens"] = str(ranking["preferred_tokens"])
        if "ignored_tokens" in ranking and ranking["ignored_tokens"] is not None:
            current["ignored_tokens"] = str(ranking["ignored_tokens"])
    field_rankings[color if color in hive_colors.HIVE_COLORS else "standard"] = current
    rankings[field_name] = field_rankings
    saveFuzzyAITokenRankings(rankings)
    return current

def getMacroVersion():
    """Get the macro version from version.txt file"""
    try:
        version_file = os.path.join(getProjectRoot(), "src", "webapp", "version.txt")
        if os.path.exists(version_file):
            with open(version_file, "r") as f:
                version = f.read().strip()
                return version if version else "1.0"
    except Exception as e:
        terminal.warn(f"Could not read version.txt: {e}")
    return "1.0"

def listItems(kind):
    """The names of all presets or all accounts"""
    directory = _itemsDir(kind)
    if not os.path.isdir(directory):
        return []
    return sorted(name[:-len(".json")] for name in os.listdir(directory)
                  if name.endswith(".json") and not name.startswith("."))

def loadAccountValues(key, default):
    """One setting's saved value in every account. Raises if an account can't be read."""
    for name in listItems(ACCOUNT):
        settings = json.loads(readFile(_itemPath(ACCOUNT, name)).decode("utf-8-sig"))["settings"]
        value, invalid = coerce(settings.get(key, default), default)
        if invalid:
            raise ValueError(f"{key}={settings[key]!r} in account {name}")
        yield value

def getCurrentProfile():
    """The selected preset and account as one label. It changes when either does."""
    return str(currentSelection())

def getCurrentPreset():
    return presetName

def getCurrentAccount():
    return accountName

def getSelection():
    loadCurrentProfile()
    return {"preset": presetName, "account": accountName, "label": str(currentSelection())}

def setAppRunState(run_state):
    """Give switchItem the app process's run value; other processes leave it unset."""
    global _app_run_state
    _app_run_state = run_state

def switchItem(kind, name):
    """Switch to a different preset or account"""
    global presetName, accountName
    if not _isValidProfileName(name):
        return False, f"Invalid {kind} name"
    if name not in listItems(kind):
        return False, f"{kind.title()} '{name}' not found"

    loadCurrentProfile()
    previous = currentSelection()
    if kind == PRESET:
        presetName = name
    else:
        accountName = name
    try:
        # Switching is the explicit repair/migration point for the selection.
        _getMacroProfileStore().initialize(currentSelection())
    except Exception:
        presetName, accountName = previous
        raise
    saveCurrentProfile()
    settings = loadAllSettings()
    from modules.submacros.tadAltSync import app_sync, enabled_alt_webhooks, host_sync
    sync = app_sync()
    run_value = _app_run_state.value if _app_run_state is not None else None
    pending = sync is not None and (sync.stop_init_pending or sync.manual_send_pending)
    replace = (
        run_value in (0, 3)
        and pending
        and str(settings.get("macro_mode", "normal") or "normal").strip().lower() != "alt"
    )
    # A Stop restart that already sent ?stop must not be left stopped when nothing will start those
    # targets again: Alt Mode never runs initialize_alts, and a replacement only commands the new
    # profile's webhooks. Start the old targets again, restart-only so they keep their field.
    # A webhook URL identifies the alt: a reused alt number with a new URL is a different target, and
    # two numbers on one URL are the same alt and must not be started twice.
    stranded = []
    restart_delay = 0.0
    stopped_targets = []
    if sync is not None:
        if sync.stop_init_pending:
            stopped_targets.extend(enabled_alt_webhooks(sync.settings))
        if sync.manual_send_pending:
            # A normal-mode manual send that already sent ?stop is stranded too: the worker skips its own
            # recovery for that mode, and Alt Mode startup never initializes the alts.
            stopped_targets.extend(sync.manual_stopped_targets)
    if stopped_targets:
        restart_delay = max(0.0, float(sync.settings.get("tad_alt_restart_delay", 10) or 0))
        # Only a replacement starts the new profile's targets; Alt Mode runs no replacement at all.
        new_urls = {url for _, url in enabled_alt_webhooks(settings)} if replace else set()
        seen = set()
        for number, url in stopped_targets:
            if url in new_urls or url in seen:
                continue
            seen.add(url)
            stranded.append((number, url))
    sync = host_sync(settings)
    sync.cancel()
    if replace:
        # Mark the replacement so a further switch during its delay can replace it again.
        sync.initialize_alts(stop_pending=True)
    sync.restart_after_cancel(stranded, restart_delay)

    return True, f"Switched to {kind}: {name}"

def createItem(kind, name):
    """Create a new preset or account from the default settings."""
    name = name.strip().replace(' ', '_').lower()
    if not name:
        return False, "Name cannot be empty"
    error = _newProfileNameError(name)
    if error:
        return False, error
    if os.path.exists(_itemPath(kind, name)):
        return False, f"{kind.title()} '{name}' already exists"
    try:
        settings = {key: value for key, value in {**getDefaultProfileSettings(), **getDefaultGeneralSettings()}.items()
                    if is_preset_setting(key) == (kind == PRESET)}
        document = {"settings": settings}
        if kind == ACCOUNT:
            document["migration"] = len(MacroProfileStore.MIGRATIONS)
        if kind == PRESET:
            document["fields"] = loadDefaultFields()
            document["token_rankings"] = copy.deepcopy(DEFAULT_FUZZY_AI_TOKEN_RANKINGS)
        _getMacroProfileStore().write_document(kind, name, document)
        return True, f"Created {kind}: {name}"
    except Exception as e:
        return False, f"Failed to create {kind}: {str(e)}"

def deleteItem(kind, name):
    """Delete a preset or account (not the selected or the last one)"""
    if not _isValidProfileName(name):
        return False, f"Invalid {kind} name"
    loadCurrentProfile()
    if name == (presetName if kind == PRESET else accountName):
        return False, f"Cannot delete the {kind} in use"
    existing = listItems(kind)
    if name not in existing:
        return False, f"{kind.title()} '{name}' not found"
    if len(existing) <= 1:
        return False, f"Cannot delete the only remaining {kind}"
    try:
        os.remove(_itemPath(kind, name))
        if kind == ACCOUNT:
            shutil.rmtree(getAccountDataDir(name), ignore_errors=True)
        return True, f"Deleted {kind}: {name}"
    except Exception as e:
        return False, f"Failed to delete {kind}: {str(e)}"

def duplicateItem(kind, source_name, new_name):
    """Copy a preset or account under a new name"""
    new_name = new_name.strip().replace(' ', '_').lower()
    if not new_name:
        return False, "New name cannot be empty"
    if not _isValidProfileName(source_name):
        return False, f"Invalid {kind} name"
    error = _newProfileNameError(new_name)
    if error:
        return False, error
    if not os.path.exists(_itemPath(kind, source_name)):
        return False, f"{kind.title()} '{source_name}' not found"
    if os.path.exists(_itemPath(kind, new_name)):
        return False, f"{kind.title()} '{new_name}' already exists"
    try:
        shutil.copy2(_itemPath(kind, source_name), _itemPath(kind, new_name))
        if kind == ACCOUNT and os.path.isdir(getAccountDataDir(source_name)):
            shutil.rmtree(getAccountDataDir(new_name), ignore_errors=True)
            shutil.copytree(getAccountDataDir(source_name), getAccountDataDir(new_name))
        return True, f"Duplicated {kind} '{source_name}' as '{new_name}'"
    except Exception as e:
        return False, f"Failed to duplicate {kind}: {str(e)}"

def readSettingsFile(path, defaults=None):
    """readSettingsFile, reusing the parse of a file that has not changed since the last read."""
    key = os.path.abspath(path)
    try:
        stat = os.stat(key)
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    except OSError:
        return _readSettingsFileUncached(path, defaults)  # missing: recreated from defaults below
    cached = _READ_CACHE.get(key)
    if cached is None or cached[0] != stamp:
        cached = (stamp, _readSettingsFileUncached(path, defaults))
        _READ_CACHE[key] = cached
    return {name: copy.deepcopy(value) if isinstance(value, (list, dict, set)) else value
            for name, value in cached[1].items()}

def _readSettingsFileUncached(path, defaults=None):
    if not os.path.exists(path):
        resolved = defaults if defaults is not None else _defaultsForSettingsPath(path)
        if resolved is not None:
            data = copy.deepcopy(resolved)
            saveDict(path, data)
            return data
        raise FileNotFoundError(f"[Errno 2] No such file or directory: {path!r}")

    raw = readFile(path, "r")

    # If `max_convert_time=` was accidentally concatenated onto the previous line,
    # insert a newline before it so it becomes its own setting line.
    raw = re.sub(r'(?<!\n)max_convert_time=', r'\nmax_convert_time=', raw)

    data = []
    for y in raw.split("\n"):
        line = y.strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if not key.strip():
            continue
        data.append([key.strip(), value.strip()])
    resolved_defaults = defaults if defaults is not None else _defaultsForSettingsPath(path)
    out = {}
    for k, v in data:
        parsed = _parseSettingValue(v)
        # Keep string-typed settings as strings (tokens, snowflake IDs, URLs, etc.)
        # even when the raw value looks numeric.
        if resolved_defaults is not None:
            default_val = resolved_defaults.get(k)
            if isinstance(default_val, str) and not isinstance(parsed, str):
                parsed = "" if parsed is None else v  # as written: 20.30 is not 20.3
        out[k] = parsed
    return out

def _parseSettingValue(value):
    """Parse a settings-file value while preserving unquoted strings."""
    try:
        return ast.literal_eval(value)
    except Exception:
        if value.isdecimal():  # isdigit() also accepts "²", which int() can't read
            return int(value)
        if value.replace(".", "", 1).isdecimal():
            return float(value)
        return value

def _coerceScalarValue(value):
    """Normalize numeric strings loaded from legacy profile files."""
    if isinstance(value, str):
        return _parseSettingValue(value)
    return value

def _coerceNestedValues(value):
    if isinstance(value, dict):
        return {k: _coerceNestedValues(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_coerceNestedValues(v) for v in value]
    return _coerceScalarValue(value)

def saveDict(path, data):
    out = format_settings(data)
    # Ensure file ends with a newline to avoid accidental concatenation
    if not out.endswith("\n"):
        out = out + "\n"
    _writeAtomic(path, out)

#update one property of a setting
def saveSettingFile(setting,value, path):
    #get the dictionary, creating from defaults when possible
    data = readSettingsFile(path) if os.path.exists(path) else (_defaultsForSettingsPath(path) or {})
    data[setting] = value
    saveDict(path, data)

def loadFields():
    loadCurrentProfile()
    return _getMacroProfileStore().load(currentSelection())["fields"]

def saveField(field, settings):
    existingSettings = loadFields().get(field, {})
    normalizedSettings = normalizeFieldSettings(field, settings)
    mergedSettings = _applyFieldPatternPresets(existingSettings, normalizedSettings)
    _getMacroProfileStore().save_field(currentSelection(), field, mergedSettings)

def mergeGatherEntry(field, shared, own):
    """A gather-list entry's own settings over its field's settings (shared)."""
    entry = {**shared, **own}
    if FIELD_PATTERN_PRESETS_KEY in own:
        # An entry saved before a pattern had starting settings for this field gets them from the field
        presets = {
            pattern: preset for pattern, preset in _getFieldPatternPresets(shared).items()
            if pattern in DEFAULT_FIELD_AI_PATTERN_PRESETS.get(field, {}) and pattern != own.get("shape")
        }
        entry[FIELD_PATTERN_PRESETS_KEY] = {**presets, **_getFieldPatternPresets(own)}
    return entry

def loadGatherEntry(index):
    """One gather-list entry's settings (index from 0), over its field's settings for keys it lacks."""
    loadCurrentProfile()
    profile = _getMacroProfileStore().load(currentSelection())
    settings = profile["profile_settings"]
    if not isinstance(index, int) or not 0 <= index < len(settings["fields"]):
        raise MacroProfileError(f"Gather field {index + 1 if isinstance(index, int) else index} no longer exists")
    field = settings["fields"][index]
    saved = settings.get("fields_settings") or []
    own = saved[index] if index < len(saved) and isinstance(saved[index], dict) else {}
    return mergeGatherEntry(field, profile["fields"].get(field, {}), own)

def saveGatherEntry(index, field, settings):
    existing = loadGatherEntry(index)
    merged = _applyFieldPatternPresets(existing, normalizeFieldSettings(field, settings))
    _getMacroProfileStore().save_gather_entry(currentSelection(), index, field, merged)

def resetGatherEntry(index, field, settings):
    """Replace a gather-list entry's settings outright, dropping its saved pattern presets."""
    loadCurrentProfile()
    _getMacroProfileStore().save_gather_entry(currentSelection(), index, field, normalizeFieldSettings(field, settings))

def updateGatherEntrySetting(index, field, setting_key, setting_value, extend=False):
    """Update one setting on a gather-list entry under lock, preserving concurrent edits.
    extend=True creates the entry's turned-off sunflower placeholder slots in the same save."""
    loadCurrentProfile()
    def apply_setting(existing):
        updated = {**existing, setting_key: setting_value}
        return _applyFieldPatternPresets(existing, normalizeFieldSettings(field, updated))
    _getMacroProfileStore().update_gather_entry(currentSelection(), index, field, apply_setting, extend=extend)

def saveBasicGatherSlot(
    index,
    expected_field,
    requested_field,
    task_enabled,
    shift_lock=None,
    field_drift_compensation=None,
    allow_extend=False,
):
    """Save the Basic gather form atomically so failed validation leaves no placeholder slots."""
    loadCurrentProfile()
    _getMacroProfileStore().save_basic_gather_slot(
        currentSelection(),
        index,
        expected_field,
        requested_field,
        task_enabled,
        shift_lock=shift_lock,
        field_drift_compensation=field_drift_compensation,
        allow_extend=allow_extend,
    )

MIN_GATHER_ENTRIES = 1  # as in gather.js

def setGatherEntryField(index, field, current=None, allow_extend=False, restore=True):
    """Point a gather-list entry at another field. It gets back the settings it last had there, or
    starts from that field's settings if it had none or restore is off.
    Refused if current is given and the entry is no longer in that field."""
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        raise MacroProfileValidationError("fields", "invalid gather slot index")
    loadCurrentProfile()
    profile = _getMacroProfileStore().load(currentSelection())
    if field not in profile["fields"]:
        raise MacroProfileValidationError("fields", f"unknown field {field}")

    def changes(settings):
        fields = list(settings.get("fields") or [])
        enabled = list(settings.get("fields_enabled") or [])
        entries = list(settings.get("fields_settings") or [])
        if index >= len(fields):
            if not allow_extend or (current is not None and current != "sunflower"):
                if current is not None:
                    raise MacroProfileError(f"Gather field {index + 1} is no longer {current}")
                raise MacroProfileError(f"Gather field {index + 1} no longer exists")
        elif current is not None and fields[index] != current:
            raise MacroProfileError(f"Gather field {index + 1} is no longer {current}")
        size = max(len(fields), index + 1)
        result = {}
        if len(fields) < size:
            fields.extend(["sunflower"] * (size - len(fields)))
        if len(enabled) < size:
            enabled.extend([False] * (size - len(enabled)))
            result["fields_enabled"] = enabled[:size]
        entries.extend({} for _ in range(size - len(entries)))
        remembered = list(settings.get("fields_remembered") or [])
        entries[index] = switch_entry_field(remembered, index, fields[index], entries[index], field,
                                            profile["fields"], restore)
        fields[index] = field
        result["fields"] = fields
        result["fields_remembered"] = remembered
        result["fields_settings"] = entries[:size]
        return result

    _getMacroProfileStore().apply_changes(currentSelection(), "profile", changes)

def ensureGatherEntry(index):
    """Add gather-list entries, turned off, up to this one."""
    def changes(settings):
        fields = list(settings.get("fields") or [])
        if index < len(fields):
            return {}
        size = index + 1
        enabled = list(settings.get("fields_enabled") or [])
        entries = list(settings.get("fields_settings") or [])
        return {
            "fields": fields + ["sunflower"] * (size - len(fields)),
            "fields_enabled": enabled + [False] * (size - len(enabled)),
            "fields_settings": entries + [{} for _ in range(size - len(entries))],
        }

    loadCurrentProfile()
    _getMacroProfileStore().apply_changes(currentSelection(), "profile", changes)

def addGatherEntry():
    """Add a gather-list entry in pine tree, turned off. Returns how many entries there are."""
    loadCurrentProfile()
    pine_tree = _getMacroProfileStore().load(currentSelection())["fields"]["pine tree"]
    count = 0

    def changes(settings):
        nonlocal count
        fields = list(settings.get("fields") or [])
        count = len(fields) + 1

        def padded(setting, filler, new):
            values = list(settings.get(setting) or [])[:len(fields)]
            return values + [copy.deepcopy(filler) for _ in range(len(fields) - len(values))] + [new]

        return {
            "fields": fields + ["pine tree"],
            "fields_enabled": padded("fields_enabled", False, False),
            "fields_settings": padded("fields_settings", {}, pine_tree),
            "fields_remembered": padded("fields_remembered", {}, {}),
        }

    _getMacroProfileStore().apply_changes(currentSelection(), "profile", changes)
    return count

def _rearrangeGatherEntries(index, current, to=None, profile=None):
    """Move a gather-list entry to another place, or remove it if to is None. Everything saved by position
    goes with it, including its own place in the task order. Returns how many entries there are."""
    loadCurrentProfile()
    name = currentSelection()
    if profile and profile != str(name):
        raise MacroProfileError(f"The profile is now {name}, not {profile}")
    count = 0

    def changes(settings):
        nonlocal count
        fields = settings.get("fields") or []
        if not isinstance(index, int) or not 0 <= index < len(fields) or fields[index] != current:
            raise MacroProfileError(f"The field to {'remove' if to is None else 'move'} is no longer {current}")
        places = list(range(len(fields)))
        places.remove(index)
        if to is None:
            if len(fields) <= MIN_GATHER_ENTRIES:
                raise MacroProfileError("The gather list needs at least one field")
        elif isinstance(to, int) and 0 <= to < len(fields):
            places.insert(to, index)
        else:
            raise MacroProfileError("That place is not in the gather list")
        count = len(places)
        result = {}
        for setting, filler in (("fields", None), ("fields_enabled", False), ("fields_settings", {}), ("fields_remembered", {})):
            values = settings.get(setting) or []
            result[setting] = [values[i] if i < len(values) else copy.deepcopy(filler) for i in places]
        order = settings.get("task_priority_order") or []
        slots = {f"slot:{old}": f"slot:{new}" for new, old in enumerate(places)}
        if any(task.startswith("slot:") for task in order):
            result["task_priority_order"] = [slots.get(task, task) for task in order
                                             if not task.startswith("slot:") or task in slots]
        return result

    _getMacroProfileStore().apply_changes(name, "profile", changes)
    return count

def removeGatherEntry(index, current, profile=None):
    """Remove a gather-list entry. Refused if it is no longer in the current field, too few would be left,
    or profile is given and another one is in use."""
    return _rearrangeGatherEntries(index, current, profile=profile)

def moveGatherEntry(index, current, to, profile=None):
    """Move a gather-list entry to another place. Refused if it is no longer in the current field,
    or profile is given and another one is in use."""
    return _rearrangeGatherEntries(index, current, to, profile)

def updateGatherEntries(field, changes):
    """Apply the same setting changes to every gather-list entry in a field, as well as its field settings."""
    loadCurrentProfile()
    profile = _getMacroProfileStore().load(currentSelection())

    def entryChanges(settings):
        entries = list(settings.get("fields_settings") or [])
        for index, name in enumerate(settings["fields"]):
            if name == field and index < len(entries) and entries[index]:
                entries[index] = {**entries[index], **changes}
        remembered = [{**kept, field: {**kept[field], **changes}} if kept.get(field) else kept
                      for kept in settings.get("fields_remembered") or []]
        return {"fields_settings": entries, "fields_remembered": remembered}

    _getMacroProfileStore().apply_changes(currentSelection(), "profile", entryChanges)
    saveField(field, {**profile["fields"][field], **changes})

def exportFieldSettings(field_name, entry_index=None):
    """Export field settings (or one gather-list entry's) as JSON string with metadata"""
    fields_data = loadFields()
    if field_name in fields_data:
        source = fields_data[field_name] if entry_index is None else loadGatherEntry(entry_index)
        field_settings = _fieldSettingsWithCurrentPatternPreset(source)
        export_data = {
            "metadata": {
                "field_name": field_name,
                "macro_version": getMacroVersion(),
                "export_date": datetime.now().isoformat()
            },
            "settings": field_settings
        }
        return json.dumps(export_data, indent=2)
    else:
        raise ValueError(f"Field '{field_name}' not found in current profile")

def _mergeGatherImport(existing, settings, supplied):
    shape = settings.get("shape")
    if "shape" not in supplied:
        # Normalization filled in the field's default, which the import never asked for.
        shape = existing.get("shape", shape)
    presets = _getFieldPatternPresets(settings)
    supplied_presets = _getFieldPatternPresets(supplied)
    preset_name = shape
    old_name = supplied.get("shape")
    if shape not in supplied_presets and isinstance(old_name, str) and MacroProfileStore.PATTERN_RENAMES.get(old_name) == shape:
        preset_name = old_name
    supplied_preset = presets[preset_name] if preset_name in supplied_presets else {}

    saved_presets = _getFieldPatternPresets(existing)
    remembered = saved_presets.get(shape, presets.get(shape, {}))
    if existing.get("shape") == shape:
        remembered = {**remembered, **_fieldSettingsWithoutPatternPresets(existing)}

    # Normalization adds default presets for patterns the JSON doesn't have; the slot keeps its own.
    presets.update({pattern: preset for pattern, preset in saved_presets.items() if pattern not in supplied_presets})
    # Normalization fills gaps; only keys present in the JSON should override a preset.
    merged = {
        **settings,
        **remembered,
        **supplied_preset,
        **{key: value for key, value in settings.items() if key in supplied},
        "shape": shape,
        FIELD_PATTERN_PRESETS_KEY: presets,
    }
    _saveFieldPatternPreset(presets, shape, merged)
    return _applyFieldPatternPresets(existing, merged)

def importFieldSettings(field_name, json_settings, entry_index=None):
    """Import field settings (or one gather-list entry's) from JSON string with backward compatibility"""
    try:
        data = json.loads(json_settings)
        
        # Handle new format with metadata
        if isinstance(data, dict) and "metadata" in data and "settings" in data:
            settings = data["settings"]
            metadata = data.get("metadata", {})
            exported_field = metadata.get("field_name", "unknown")
            macro_version = metadata.get("macro_version", "unknown")
        # Handle old format (direct settings object)
        else:
            settings = data
            exported_field = "unknown"
            macro_version = "unknown"
        
        if not isinstance(settings, dict):
            raise ValueError("Invalid JSON format: expected object")

        imported_token_ranking = None
        if "fuzzy_ai_preferred_tokens" in settings or "fuzzy_ai_ignored_tokens" in settings:
            imported_token_ranking = {
                "preferred_tokens": settings.get("fuzzy_ai_preferred_tokens"),
                "ignored_tokens": settings.get("fuzzy_ai_ignored_tokens"),
            }

        supplied = settings
        # Patterns exported before 1.5.1 have no sprinkler spread, so the field keeps its own.
        existing = loadFields().get(field_name, {}) if entry_index is None else loadGatherEntry(entry_index)
        kept = {key: existing[key] for key in ("spread_sprinklers", "sprinkler_spacing") if key in existing}
        settings = normalizeFieldSettings(field_name, {**kept, **supplied})

        # Check for missing patterns and replace with defaults
        missing_patterns = []
        warnings = []
        available_patterns = getAvailablePatterns()

        if "shape" in settings:
            requested_pattern = settings["shape"]
            if isinstance(requested_pattern, str):
                requested_pattern = MacroProfileStore.PATTERN_RENAMES.get(requested_pattern, requested_pattern)
            settings["shape"] = requested_pattern
            installed_pattern = resolve_pattern_name(requested_pattern, available_patterns)
            # Gather recognises the AI patterns by their exact ID.
            if installed_pattern is not None and installed_pattern.lower() in DEFAULT_AI_PATTERN_PRESETS:
                settings["shape"] = installed_pattern.lower()
            if installed_pattern is None:
                # Replace with first available pattern (default)
                default_pattern = available_patterns[0] if available_patterns else "cornerxe_lol"
                settings["shape"] = default_pattern
                missing_patterns.append(f"'{requested_pattern}' → '{default_pattern}'")

        if settings.get("shape") in DEFAULT_AI_PATTERN_PRESETS:
            token_model = getFuzzyAIModelPath("token_detection_standard.mlmodelc")
            token_model_onnx = getFuzzyAIModelPath("token_detection_standard.onnx")
            sprinkler_model = getFuzzyAIModelPath("sprinkler_detection_standard.mlmodelc")
            sprinkler_model_onnx = getFuzzyAIModelPath("sprinkler_detection_standard.onnx")
            if settings.get("shape") in AI_TOKEN_ORDERS and not os.path.exists(token_model) and not os.path.exists(token_model_onnx):
                warnings.append("Missing token model: src/data/models/token_detection_standard.mlmodelc or src/data/models/token_detection_standard.onnx")
            if settings.get("shape") == "blooms_ai":
                selected_blooms_model = str(loadAllSettings().get("blooms_ai_model", "Standard")).strip().lower()
                size = selected_blooms_model if selected_blooms_model in ("standard", "light", "mini") else "standard"
                blooms_coreml = f"bloom_detection_{size}.mlmodelc"
                blooms_onnx = f"bloom_detection_{size}.onnx"
                if not os.path.exists(getFuzzyAIModelPath(blooms_coreml)) and not os.path.exists(
                    getFuzzyAIModelPath(blooms_onnx)
                ):
                    warnings.append(
                        f"Missing BloomsAI model: src/data/models/{blooms_coreml} or src/data/models/{blooms_onnx}"
                    )
            if not os.path.exists(sprinkler_model) and not os.path.exists(sprinkler_model_onnx):
                warnings.append("Missing sprinkler model: src/data/models/sprinkler_detection_standard.mlmodelc or src/data/models/sprinkler_detection_standard.onnx")

        if entry_index is None:
            saveField(field_name, settings)
        else:
            loadCurrentProfile()
            _getMacroProfileStore().update_gather_entry(
                currentSelection(), entry_index, field_name,
                lambda existing: _mergeGatherImport(existing, settings, supplied),
            )
        if imported_token_ranking is not None:
            saveFuzzyAITokenRanking(field_name, imported_token_ranking)

        result = {
            "success": True,
            "missing_patterns": missing_patterns,
            "warnings": warnings,
            "imported_from_field": exported_field,
            "macro_version": macro_version
        }
        return result

    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON format: {str(e)}")

def _isPlanterSettingKey(key):
    """Return True when a profile setting belongs to the planters tab."""
    if key in {
        "planters_mode",
        "planters_mode_before_off",
        "manual_planters_collect_every",
        "manual_planters_collect_full",
        "manual_planters_check",
        "planters_collect_loot",
        "planter_timers_hold",
        "planters_fast_paths",
        "planter_monthly_waxes",
        "planter_bonus_loot",
        "planter_drops_after_nectar",
        "auto_planters_collect_every",
        "auto_planters_collect_full",
        "auto_planters_collect_auto",
        "auto_planters_check",
        "auto_max_planters",
        "auto_degradation_weight",
        "auto_upkeep_nectars",
        "auto_preset",
    }:
        return True

    if re.match(r"^cycle\d+_\d+_(planter|field|gather|glitter)$", key):
        return True

    if re.match(r"^auto_priority_\d+_(nectar|min)$", key):
        return True

    return (
        key.startswith("planter_slot")
        or key in ("planter_rule_nectar", "planter_schedule_restart", "planter_drop_order")
        or key.startswith("auto_field_")
        or key.startswith("auto_planter_")
        or key.startswith("planter_hotbar_")
    )

def _readAutoPlanterGatherFlag():
    try:
        with open(getUserDataPath("auto_planters.json"), "r") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return bool(data.get("gather", False))
    except Exception:
        pass
    return False

def _writeAutoPlanterGatherFlag(value):
    path = getUserDataPath("auto_planters.json")
    try:
        with open(path, "r") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}

    data["gather"] = bool(value)
    _writeAtomic(path, json.dumps(data, indent=3))

def exportPlanterSettings():
    """Export planter profile settings as JSON string with metadata."""
    settings = loadSettings()
    planter_settings = {
        key: value
        for key, value in settings.items()
        if _isPlanterSettingKey(key)
    }

    export_data = {
        "metadata": {
            "settings_type": "planters",
            "macro_version": getMacroVersion(),
            "export_date": datetime.now().isoformat()
        },
        "settings": planter_settings,
        "user_settings": {
            "auto_planters_gather": _readAutoPlanterGatherFlag()
        }
    }
    return json.dumps(export_data, indent=2)

def importPlanterSettings(json_settings):
    """Import planter settings from JSON string with backward compatibility."""
    try:
        data = json.loads(json_settings)

        if isinstance(data, dict) and "metadata" in data and "settings" in data:
            settings = data["settings"]
            user_settings = data.get("user_settings", {})
            metadata = data.get("metadata", {})
            macro_version = metadata.get("macro_version", "unknown")
        else:
            settings = data
            user_settings = data if isinstance(data, dict) else {}
            macro_version = "unknown"

        if not isinstance(settings, dict):
            raise ValueError("Invalid JSON format: expected object")

        # text stays as written: coercing would turn the set time "20.30" into 20.3
        defaults = getDefaultProfileSettings()
        planter_settings = {
            key: value if isinstance(value, str) and isinstance(defaults.get(key), str) else _coerceNestedValues(value)
            for key, value in settings.items()
            if _isPlanterSettingKey(key)
        }

        if not planter_settings and "auto_planters_gather" not in user_settings:
            raise ValueError("No planter settings found in JSON")

        if planter_settings:
            saveDictProfileSettings(planter_settings)

        if isinstance(user_settings, dict) and "auto_planters_gather" in user_settings:
            _writeAutoPlanterGatherFlag(user_settings["auto_planters_gather"])

        return {
            "success": True,
            "imported_settings_count": len(planter_settings),
            "macro_version": macro_version
        }

    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON format: {str(e)}")

def getAvailablePatterns():
    """Get list of available pattern names"""
    patterns_dir = getPatternsDir()
    if os.path.exists(patterns_dir):
        files = sorted(os.listdir(patterns_dir))
        python_patterns = {os.path.splitext(filename)[0].lower() for filename in files if filename.lower().endswith(".py")}
        out = {}
        for filename in files:
            root, ext = os.path.splitext(filename)
            ext_lower = ext.lower()
            if ext_lower not in (".py", ".ahk"):
                continue
            # an imported .ahk pattern sits beside the .py it was converted to
            if ext_lower == ".ahk" and root.lower() in python_patterns:
                continue
            out.setdefault(root.lower(), root)
        for name, script in PATTERN_SCRIPTS.items():
            if script in out:
                out[name] = name
        return sorted(out.values(), key=str.lower)
    return []

def saveProfileSetting(setting, value):
    loadCurrentProfile()
    _getMacroProfileStore().apply_change(currentSelection(), "profile", setting, value)

def saveProfileSettingIfCurrent(profile, setting, value):
    """Save only if `profile` is the selected profile, re-read from disk (another process may have switched it). Returns whether it saved."""
    loadCurrentProfile()
    if str(currentSelection()) != profile:
        return False
    _getMacroProfileStore().apply_change(currentSelection(), "profile", setting, value)
    return True

def addToProfileList(profile, setting, values):
    """Add the missing values to a list in the named profile, keeping what was saved there since it was loaded."""
    def merge(current):
        saved = current.get(setting)
        saved = list(saved) if isinstance(saved, list) else []
        return {setting: saved + [value for value in values if value not in saved]}
    _getMacroProfileStore().apply_changes(profile, "profile", merge)

def saveDictProfileSettings(dict, expected_profile=None, scope="profile"):
    loadCurrentProfile()
    target = currentSelection()
    if expected_profile is not None and str(target) != expected_profile:
        raise MacroProfileError("The preset or account changed. Reopen the settings and try again.")
    _getMacroProfileStore().apply_changes(target, scope, dict)

#increment a setting, and return all settings after the change
def incrementProfileSetting(setting, incrValue):
    current = loadSettings()
    if setting not in current:
        raise MacroProfileValidationError(setting, "unknown setting")
    return _getMacroProfileStore().apply_change(currentSelection(), "profile", setting, current[setting] + incrValue)

def saveGeneralSetting(setting, value):
    loadCurrentProfile()
    _getMacroProfileStore().apply_change(currentSelection(), "general", setting, value)

def loadSettings():
    loadCurrentProfile()
    return _getMacroProfileStore().load_settings(currentSelection())["profile_settings"]

#return a dict containing all settings except field (general, profile, planters)
def loadAllSettings():
    loadCurrentProfile()
    return _getMacroProfileStore().load_settings(currentSelection())["settings"]

def isSensitiveSetting(key, value):
    key = str(key)
    return (
        key in ("discord_bot_token", "webhook_link", "field_alt_webhook", "pattern_sync_webhook")
        or (key.startswith("tad_alt_") and key.endswith("_webhook"))
        or "private_server_link" in key
        or (key.startswith("route_") and str(value).strip().startswith("https://"))
    )

def _withoutLinks(value):
    """value with any text holding a web address blanked: no preset setting needs one."""
    if isinstance(value, dict):
        return {key: _withoutLinks(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_withoutLinks(item) for item in value]
    if isinstance(value, str) and re.search(r"(?i)https?:|roblox:|discord(app)?\.(com|gg)", value):
        return ""
    return value

def _patternNames(value, found):
    """Every gather pattern a preset's settings or fields name."""
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key) == "shape" or str(key).endswith(("_pattern", "_shape")):
                if isinstance(item, str):
                    found.add(item.lower())
            _patternNames(item, found)
    elif isinstance(value, list):
        for item in value:
            _patternNames(item, found)
    return found

def _customPatterns(names):
    """{filename: source} for the named patterns that didn't ship with the macro or were edited."""
    patterns = {}
    directory = getPatternsDir()
    for filename in sorted(os.listdir(directory)) if os.path.isdir(directory) else []:
        root, extension = os.path.splitext(filename)
        if extension.lower() not in (".py", ".ahk") or root.lower() not in names:
            continue
        source = readFile(os.path.join(directory, filename)).decode("utf-8")
        shipped = os.path.join(getSettingsDir(), "defaults", "patterns", filename)
        if not os.path.exists(shipped) or readFile(shipped).decode("utf-8").splitlines() != source.splitlines():
            patterns[filename] = source
    return patterns

def exportPreset(name):
    """A preset as shareable JSON: (True, content, filename) or (False, error). No account setting is read."""
    try:
        if name not in listItems(PRESET):
            return False, f"Preset '{name}' not found"
        store = _getMacroProfileStore()
        # an account that doesn't exist, so only the preset's own file and the defaults are read
        profile = store.load(Selection(name, ".none"))
        if profile["errors"]:
            return False, f"Failed to export preset: {'; '.join(profile['errors'])}"
        settings = {key: _withoutLinks(value) for key, value in profile["settings"].items() if is_preset_setting(key)}
        fields = _withoutLinks(profile["fields"])
        content = json.dumps({
            "format": "fuzzy-preset",
            "preset_name": name,
            "export_date": datetime.now().isoformat(),
            "version": getMacroVersion(),
            "migration": store.read_document(PRESET, name).get("migration", 0),
            "settings": settings,
            "fields": fields,
            "token_rankings": _withoutLinks(store.token_rankings(name) or {}),
            "patterns": _customPatterns(_patternNames({"settings": settings, "fields": fields}, set())),
        }, indent=2, ensure_ascii=False)
        return True, content, f"preset_{name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    except Exception as e:
        return False, f"Failed to export preset: {str(e)}"

def exportDebugSettings():
    """The selected preset and account for a debug report, with webhooks, tokens and server links removed."""
    loadCurrentProfile()
    profile = _getMacroProfileStore().load(currentSelection())
    settings = {key: "" if isSensitiveSetting(key, value) else value for key, value in profile["settings"].items()}
    return json.dumps({"preset": presetName, "account": accountName, "version": getMacroVersion(),
                       "settings": settings, "fields": profile["fields"]}, indent=2, ensure_ascii=False)

def importProfileContent(json_content, new_profile_name=None, allow_patterns=False):
    """Import a shared preset, or a profile exported by an earlier version.

    Returns (success, message). A preset that adds patterns returns (False, message, filenames)
    until it is imported again with allow_patterns, since patterns are code that will run here."""
    try:
        import_data = json.loads(json_content)
        if isinstance(import_data, dict) and import_data.get("format") == "fuzzy-preset":
            return _importPreset(import_data, new_profile_name, allow_patterns)
        return _importProfileData(import_data, new_profile_name)
    except json.JSONDecodeError:
        return False, "Invalid JSON content"
    except Exception as e:
        return False, f"Failed to import profile: {str(e)}"

def importNatroConfig(ini_content, new_profile_name=None):
    """Import a Natro Macro nm_config.ini as a new preset and account. Returns (success, message)."""
    from modules.misc import natro_import
    try:
        if "[Gather]" not in ini_content or "FieldName1" not in ini_content:
            return False, "This isn't a Natro settings file (settings/nm_config.ini)"
        import_data, notes = natro_import.convert(ini_content)
        success, message = _importProfileData(import_data, new_profile_name or "natro")
        if success:
            message += ". Webhook and server links aren't copied: paste them in yourself"
            if notes:
                message += ". Not carried over: " + "; ".join(notes)
        return success, message
    except Exception as e:
        return False, f"Failed to import the Natro settings: {str(e)}"

def _hidesSettingSplit(value):
    """Whether max_convert_time= (where the reader starts a new line) surfaces once nested text is decoded."""
    for _ in range(10):
        if "max_convert_time=" in str(value):
            return True
        decoded = _coerceNestedValues(value)
        # text that decodes to a list or object prints the same but still has to be looked into
        if type(decoded) is type(value) and str(decoded) == str(value):
            return False
        value = decoded
    return True

def _importedSettingProblem(key, value):
    """(problem, private) for an imported entry, judged in every form it can be read back as.

    Each rewrite of the file can strip another layer of quoting, so one parse is not enough."""
    default = DEFAULT_GENERAL_SETTINGS.get(key, DEFAULT_PROFILE_SETTINGS.get(key))
    if _hidesSettingSplit(value):
        return "value cannot contain another setting", False
    for _ in range(10):
        problem = setting_problem(key, value)
        if not problem and isinstance(value, str) and value.splitlines() not in ([], [value]):
            problem = "value cannot contain line breaks"
        if problem:
            return problem, False
        if isSensitiveSetting(key, value):
            return None, True
        parsed = _parse_setting(str(value).strip(), default)[0]
        if key == "quest_beesmas_off_tasks" and not isinstance(parsed, list):
            return "expected a list of tasks", False
        if str(parsed) == str(value):
            return None, False
        value = parsed
    return "value is wrapped too many times", False

def _checkImportedSettings(entries, skipped):
    """The entries an imported profile may set. Unusable ones are added to skipped."""
    accepted = {}
    for key, value in entries.items():
        problem, private = _importedSettingProblem(key, value)
        if problem:
            skipped.append(repr(key)[:40])
        elif not private:
            accepted[key] = value
    return accepted

def _importName(kinds, name):
    """(name, problem) for something about to be imported."""
    name = (name or "").strip().replace(' ', '_').lower()
    if not name:
        return name, "Name cannot be empty"
    error = _newProfileNameError(name)
    if error:
        return name, error
    for kind in kinds:
        if os.path.exists(_itemPath(kind, name)):
            return name, f"{kind.title()} '{name}' already exists"
    return name, None

def _checkImportedFields(fields, skipped):
    if not isinstance(fields, dict):
        skipped.append("'fields'")
        return {}
    bad = [name for name, value in fields.items() if _hidesSettingSplit({name: value})]
    skipped.extend(repr(name)[:40] for name in bad)
    return {name: value for name, value in fields.items() if name not in bad}

def _skippedNote(skipped):
    if not skipped:
        return ""
    more = f" and {len(skipped) - 5} more" if len(skipped) > 5 else ""
    return f". Left out invalid settings: {', '.join(skipped[:5])}{more}"

def _importPreset(data, new_name, allow_patterns):
    name, error = _importName((PRESET,), new_name)
    if error:
        return False, error
    if not isinstance(data.get("settings"), dict):
        return False, "Invalid import file: missing 'settings'"
    patterns = data.get("patterns") or {}
    if not isinstance(patterns, dict):
        return False, "Invalid import file: bad 'patterns'"
    new_patterns, kept = {}, []
    for filename, source in patterns.items():
        if (not isinstance(source, str) or os.path.basename(filename) != filename or "\\" in filename
                or filename.startswith(".") or os.path.splitext(filename)[1].lower() not in (".py", ".ahk")):
            return False, "Invalid import file: bad pattern"
        path = os.path.join(getPatternsDir(), filename)
        if not os.path.exists(path):
            new_patterns[filename] = source
        elif readFile(path).decode("utf-8", errors="replace").splitlines() != source.splitlines():
            kept.append(filename)
    if new_patterns and not allow_patterns:
        return False, "This preset adds gather patterns", sorted(new_patterns)

    skipped = []
    # a shared file sets preset settings only, whatever else it holds
    settings = _checkImportedSettings(
        {key: value for key, value in data["settings"].items() if is_preset_setting(key)}, skipped)
    document = {
        "migration": data.get("migration") if isinstance(data.get("migration"), int) else 0,
        "settings": _withoutLinks(settings),
        "fields": _withoutLinks(_checkImportedFields(data.get("fields"), skipped)),
    }
    if isinstance(data.get("token_rankings"), dict):
        document["token_rankings"] = data["token_rankings"]
    for filename, source in new_patterns.items():
        _writeAtomic(os.path.join(getPatternsDir(), filename), source)
    _getMacroProfileStore().write_document(PRESET, name, document)

    message = f"Preset imported as '{name}'"
    if kept:
        message += f". Kept your own version of: {', '.join(sorted(kept))}"
    return True, message + _skippedNote(skipped)

def _importProfileData(import_data, new_profile_name=None):
    """Turn a profile exported by an earlier version into a preset and an account of one name."""
    try:
        required_keys = ["profile_name", "settings", "fields", "generalsettings"]
        for key in required_keys:
            if key not in import_data:
                return False, f"Invalid import file: missing '{key}' key"

        name, error = _importName(KINDS, new_profile_name)
        if error:
            return False, error

        # Imported files never set webhooks, tokens, or server links; defaults fill them in
        skipped = []
        settings_data = _checkImportedSettings(import_data["settings"], skipped)
        generalsettings_data = _checkImportedSettings(import_data["generalsettings"], skipped)
        # field settings are copied into settings.txt, so they must survive being written there
        fields_data = _checkImportedFields(import_data["fields"], skipped)

        # Build it as an old profile folder, so it is upgraded like an installed one
        with tempfile.TemporaryDirectory() as work:
            store = _legacyStore(work)
            store._write_file(os.path.join(work, "settings.txt"), settings_data)
            store._write_file(os.path.join(work, "fields.txt"), fields_data, fields=True)
            store._write_file(os.path.join(work, "generalsettings.txt"), generalsettings_data)
            profile = _readLegacyProfile(work)
        _writeNewPair(Selection(name, name), profile, copy.deepcopy(DEFAULT_FUZZY_AI_TOKEN_RANKINGS))

        return True, f"Imported preset and account '{name}'" + _skippedNote(skipped)

    except Exception as e:
        return False, f"Failed to import profile: {str(e)}"

# Seed runtime/profile files when the module is imported; initializing also loads the current profile
ensureRuntimeData()
# Create missing files and run pending migrations (once per profile after an update).
try:
    initializeMacroProfile()
except Exception as exc:
    terminal.warn(f"Could not initialize preset and account '{currentSelection()}': {exc}")

def clearFile(filePath):
    directory = os.path.dirname(os.path.abspath(filePath))
    if directory:
        os.makedirs(directory, exist_ok=True)
    _writeAtomic(filePath, "")
