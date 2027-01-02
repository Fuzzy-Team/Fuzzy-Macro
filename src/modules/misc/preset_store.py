"""The Macro Profile interface over two JSON files: a shareable preset and a private account.

Callers still see one dict of profile settings, general settings and fields. Which file each
setting is saved in comes from settings_split.
"""

from __future__ import annotations

import copy
import json
import os
from contextlib import contextmanager
from typing import NamedTuple

from .macro_profile import (
    MacroProfileStore,
    MacroProfileValidationError,
    _parse_setting,
    fileLock,
    readFile,
    repair_remembered,
)
from .settings_split import is_preset_setting

PRESET = "preset"
ACCOUNT = "account"
KINDS = (PRESET, ACCOUNT)


class Selection(NamedTuple):
    """The preset and account in use."""
    preset: str
    account: str

    def __str__(self):
        return self.preset if self.preset == self.account else f"{self.preset} + {self.account}"


def coerce(value, default):
    """A saved value in the type the macro expects. The app saves some numbers as text.
    Returns (value, whether it was unusable and replaced with the default)."""
    if isinstance(value, str):
        return _parse_setting(value.strip(), default)
    if isinstance(default, str):
        return "" if value is None else str(value), False
    return value, False


class PresetAccountStore(MacroProfileStore):
    """A MacroProfileStore whose "profile" argument is a Selection."""

    def __init__(self, presets_dir, accounts_dir, profile_defaults, general_defaults, field_defaults,
                 field_normalizer=None, entry_merger=None):
        super().__init__(os.path.dirname(os.path.abspath(presets_dir)), profile_defaults, general_defaults,
                         field_defaults, field_normalizer, entry_merger)
        self._dirs = {PRESET: os.path.abspath(presets_dir), ACCOUNT: os.path.abspath(accounts_dir)}
        self._docs = {}  # path -> (file stamp, document)

    def path(self, kind, name):
        safe = str(name).strip()
        if not safe or safe in (".", "..") or os.path.basename(safe) != safe or "\\" in safe:
            raise MacroProfileValidationError(kind, f"invalid {kind} name")
        return os.path.join(self._dirs[kind], f"{safe}.json")

    def read_document(self, kind, name):
        """The stored file with its settings in the types the macro expects, or None if missing.
        Cached until the file changes. Callers must not modify it."""
        path = self.path(kind, name)
        try:
            stat = os.stat(path)
        except FileNotFoundError:
            return None
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        cached = self._docs.get(path)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        document = json.loads(readFile(path).decode("utf-8-sig"))
        if not isinstance(document, dict) or not isinstance(document.get("settings", {}), dict):
            raise ValueError("expected an object")
        warnings = []
        settings = {}
        for key, value in document.get("settings", {}).items():
            default = self._general_defaults.get(key, self._profile_defaults.get(key))
            settings[key], invalid = coerce(value, default)
            if invalid:
                warnings.append(f"{kind} {name}: {key}={value!r} is not a valid value; using the default ({default!r})")
                settings[key] = copy.deepcopy(default)
        document = {**document, "settings": settings, "warnings": warnings}
        self._docs[path] = (stamp, document)
        return document

    def write_document(self, kind, name, document):
        path = self.path(kind, name)
        document = {key: value for key, value in document.items() if key != "warnings"}
        content = json.dumps(document, indent=1, ensure_ascii=False, default=list) + "\n"
        self._atomic_write(path, content.encode("utf-8"))
        self._docs.pop(path, None)

    def _editable(self, kind, name):
        document = self.read_document(kind, name)
        if document is None:
            return {"settings": {}}
        return {**document, "settings": dict(document["settings"])}

    def _read_settings(self, selection):
        errors, warnings, saved = {}, [], {}
        for kind, name in zip(KINDS, selection):
            try:
                document = self.read_document(kind, name)
            except Exception as exc:
                # Either file can hold both kinds of setting, so neither scope is safe to save.
                message = f"{kind} {name}: {exc}"
                errors[self.PROFILE_FILE] = errors[self.GENERAL_FILE] = message
                if kind == PRESET:
                    errors[self.FIELDS_FILE] = message
                continue
            if document is None:
                continue
            warnings.extend(document["warnings"])
            # A preset can be edited or imported, so it never supplies an account setting.
            saved.update((key, value) for key, value in document["settings"].items()
                         if is_preset_setting(key) == (kind == PRESET))
        profile_data, general_data = {}, {}
        for key, value in saved.items():
            data = general_data if key in self._general_defaults else profile_data
            data[key] = copy.deepcopy(value) if isinstance(value, (list, dict)) else value
        missing = []
        for data, defaults in ((profile_data, self._profile_defaults), (general_data, self._general_defaults)):
            absent = [key for key in defaults if key not in data]
            for key in absent:
                data[key] = copy.deepcopy(defaults[key])
            missing.append(bool(absent))
        profile_data["fields_remembered"] = repair_remembered(profile_data.get("fields_remembered"))
        changed = {self.PROFILE_FILE: missing[0], self.GENERAL_FILE: missing[1]}
        return profile_data, general_data, errors, changed, warnings

    def _read_fields_data(self, selection, errors):
        try:
            document = self.read_document(PRESET, selection.preset)
        except Exception as exc:
            errors[self.FIELDS_FILE] = f"preset {selection.preset}: {exc}"
            document = None
        if document is None or "fields" not in document:
            return self._normalize_fields(copy.deepcopy(self._field_defaults))
        if not isinstance(document["fields"], dict):
            errors[self.FIELDS_FILE] = f"preset {selection.preset}: fields must be an object"
            return self._normalize_fields(copy.deepcopy(self._field_defaults))
        path = self.path(PRESET, selection.preset)
        key = (self._docs[path][0], self._field_normalizer)
        cached = self._fields_norm_cache.get(path)
        if cached is None or cached[0] != key:
            cached = (key, *self._normalize_fields(copy.deepcopy(document["fields"])))
            self._fields_norm_cache[path] = cached
        return copy.deepcopy(cached[1]), cached[2]

    def _save(self, selection, filename, data, changed=None):
        if filename == self.FIELDS_FILE:
            document = self._editable(PRESET, selection.preset)
            document["fields"] = data
            self.write_document(PRESET, selection.preset, document)
            return
        general = filename == self.GENERAL_FILE
        for kind, name in zip(KINDS, selection):
            document = self._editable(kind, name)
            settings = {key: value for key, value in document["settings"].items()
                        if (key in self._general_defaults) != general}
            settings.update((key, value) for key, value in data.items()
                            if is_preset_setting(key) == (kind == PRESET))
            if settings != document["settings"] or not os.path.exists(self.path(kind, name)):
                document["settings"] = settings
                self.write_document(kind, name, document)

    def _save_initialized(self, selection, datas, errors, changed, pending):
        for filename, data in datas:
            if filename in errors:
                continue
            missing = any(not os.path.exists(self.path(kind, name)) for kind, name in zip(KINDS, selection))
            stored = filename != self.FIELDS_FILE or "fields" in self._editable(PRESET, selection.preset)
            if changed.get(filename) or missing or not stored:
                self._save(selection, filename, data)
        if pending:
            for kind, name in zip(KINDS, selection):
                document = self._editable(kind, name)
                document["migration"] = len(self.MIGRATIONS)
                self.write_document(kind, name, document)

    def _migrated_version(self, selection):
        # A preset can meet an account that is further behind, so a migration may run on it twice.
        versions = []
        for kind, name in zip(KINDS, selection):
            version = self._editable(kind, name).get("migration", 0)
            versions.append(version if isinstance(version, int) else 0)
        return min(versions)

    @contextmanager
    def _file_lock(self, selection):
        os.makedirs(self._profiles_dir, exist_ok=True)
        with fileLock(os.path.join(self._profiles_dir, ".presets.lock"), timeout=30):
            yield

    def token_rankings(self, preset):
        document = self.read_document(PRESET, preset)
        return copy.deepcopy(document.get("token_rankings")) if document else None

    def save_token_rankings(self, selection, rankings):
        with self._lock, self._file_lock(selection):
            document = self._editable(PRESET, selection.preset)
            document["token_rankings"] = rankings
            self.write_document(PRESET, selection.preset, document)
