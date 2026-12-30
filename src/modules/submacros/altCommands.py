"""What an alt does with the host's Alt Sync commands, whether they come by Discord or the link."""
import json
import time

from modules.logging import terminal
from modules.misc import settingsManager
from modules.submacros.tadAltSync import record_alt_buff_state, record_material_request


def parse_tad_alt_sync_command(content: str):
    """Parse the webhook commands emitted by the Alt Sync tool."""
    command = str(content or "").strip()
    lowered = command.lower()
    if lowered == "?help":
        return "help", None
    if lowered == "?start":
        return "start", None
    if lowered == "?stop":
        return "stop", None

    buff_parts = lowered.split()
    if len(buff_parts) == 3 and buff_parts[0] == "?buff" and buff_parts[2] in ("on", "off"):
        return "set_buff_state", (buff_parts[1], buff_parts[2] == "on")

    prefix = "?set fieldname1 "
    if lowered.startswith(prefix):
        field = " ".join(command[len(prefix):].strip().lower().replace("_", " ").split())
        if field:
            return "set_field_1", field
    settings_prefix = "?set altgathersettings "
    if lowered.startswith(settings_prefix):
        payload = command[len(settings_prefix):].strip()
        if payload:
            return "set_alt_gather_settings", payload
    return None, None


def normalize_tad_alt_gather_settings(payload):
    if not isinstance(payload, dict):
        return {}
    out = {}
    bool_keys = ("shift_lock", "field_drift_compensation", "invert_lr", "invert_fb", "goo")
    for key in bool_keys:
        if isinstance(payload.get(key), bool):
            out[key] = payload[key]
    enums = {
        "size": {"xs", "s", "m", "l", "xl"},
        "turn": {"none", "left", "right"},
        "start_location": {"center", "upper right", "right", "lower right", "bottom", "lower left", "left", "upper left", "top"},
    }
    for key, allowed in enums.items():
        value = str(payload.get(key, "")).strip().lower()
        if value in allowed:
            out[key] = value
    ranges = {"width": (1, 8), "turn_times": (1, 4), "distance": (1, 10), "goo_interval": (3, 300)}
    for key, (minimum, maximum) in ranges.items():
        value = payload.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            out[key] = max(minimum, min(maximum, value))
    shape = str(payload.get("shape", "")).strip()
    if shape and len(shape) <= 64:
        out["shape"] = shape
    return out


def apply_alt_command(action, value, run):
    """Start, stop or set the field. True if the profile's settings changed."""
    if action == "stop":
        if run.value != 3:
            run.value = 0
    elif action == "start":
        if run.value == 3:
            run.value = 1
    elif action == "set_field_1":
        if value not in settingsManager.loadFields():
            terminal.warn(f"Ignored Alt Sync field: {value}")
            return False
        settingsManager.ensureGatherEntry(2)
        # the entry takes the new field's settings, not the ones it had for the old field
        settingsManager.setGatherEntryField(0, value, restore=False)
        settingsManager.saveProfileSetting("alt_mode_field", value)
        settingsManager.saveProfileSetting("alt_mode_field_pending", True)
        return True
    elif action == "set_alt_gather_settings":
        try:
            payload = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        gather_settings = normalize_tad_alt_gather_settings(payload)
        field = str(settingsManager.loadSettings().get("alt_mode_field", "") or "").strip()
        valid_fields = settingsManager.loadFields()
        if field not in valid_fields or not gather_settings:
            return False
        field_settings = dict(valid_fields[field])
        # saveField brings back what the alt last used with this pattern, so the host's choices go in there too.
        shape = gather_settings.get("shape", field_settings.get("shape"))
        presets = field_settings.pop("pattern_presets", None) or {}
        field_settings.update({**presets.get(shape, {}), **gather_settings, "infinite_gather": True})
        field_settings["pattern_presets"] = {**presets, shape: dict(field_settings)}
        settingsManager.saveField(field, field_settings)
    return False


def handle_linked_command(command, run):
    """A command from a linked host. False refuses it, so the host reports the alt as not updated."""
    settings = settingsManager.loadAllSettings()
    if settings.get("macro_mode") != "alt":
        return False
    if command.strip().lower() == "?materials":
        if run.value == 2:
            record_material_request(settings, None, time.time(), linked=True)
        return True
    action, value = parse_tad_alt_sync_command(command)
    if action == "set_buff_state":
        record_alt_buff_state(*value)
    elif action in ("start", "stop", "set_field_1", "set_alt_gather_settings"):
        apply_alt_command(action, value, run)
    else:
        return False
    return True
