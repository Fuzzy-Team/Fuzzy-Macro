"""Red AI Gather: gathers in the fields it is turned on for, in place of the pattern picked for them."""
from pathlib import Path

from modules.misc import hive_colors, pilot_features, settingsManager
from modules.quest_planning import FIELDS

from . import logic, vision

ID = "red_ai"
PATTERN = "red_ai_gather"
PLAN = logic.Plan()
# (default, lowest, highest) of a number, or the default of a switch
SETTINGS = {
    "enabled": False,
    "width": (5, 1, vision.MAX_WIDTH),
    "red_ai_precision_stacks": (PLAN.stacks, 1, 10),
    "red_ai_precision_seconds": (int(PLAN.refresh_at), 0, 55),
    "red_ai_purple_only": PLAN.far_only,
    "red_ai_stand_on_targets": False,
    "red_ai_star_refresh": PLAN.star_refresh,
    "red_ai_star_purple": (PLAN.star_far, 0, 3),
    "red_ai_star_marks": (PLAN.star_marks, 0, 3),
}


def _clean(key, value):
    """The value as the setting may be saved, or its default when it can't be read."""
    kind = SETTINGS[key]
    if isinstance(kind, bool):
        return value if isinstance(value, bool) else kind
    default, low, high = kind
    try:
        return min(high, max(low, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return default


def _fieldName(field):
    name = str(field).replace("_", " ").strip().lower()
    return name if name in FIELDS and name != "hive hub" else None


def _savedFields():
    fields = pilot_features.loadSettings(ID).get("fields")
    return fields if isinstance(fields, dict) else {}


def _fieldSettings(field):
    saved = _savedFields().get(field)
    saved = saved if isinstance(saved, dict) else {}
    return {key: _clean(key, saved.get(key)) for key in SETTINGS}


def load(field):
    """One field's settings for the panel. supported is False where Red AI can't run."""
    profile = pilot_features.currentProfile()
    name = _fieldName(field)
    return {"profile": profile, "field": name, "supported": name is not None,
            "settings": _fieldSettings(name) if name else {}}


def save(field, key, value, profile):
    name = _fieldName(field)
    if name is None or key not in SETTINGS:
        raise ValueError("Unknown Red AI setting")
    fields = _savedFields()
    saved = fields.get(name) if isinstance(fields.get(name), dict) else {}
    pilot_features.saveSettings(ID, {"fields": {**fields, name: {**saved, key: _clean(key, value)}}}, profile)
    return load(name)


def gatherPattern(field, fieldSetting):
    """The core asks this before each gather that uses the field's own settings."""
    name = _fieldName(field)
    if name is None or fieldSetting.get("plant_sprout"):
        return None
    settings = _fieldSettings(name)
    if not settings["enabled"]:
        return None
    ranking = settingsManager.loadFuzzyAITokenRanking(name, "red")
    return pilot_features.GatherPattern(
        name=PATTERN,
        path=str(Path(__file__).with_name("pattern.py")),
        # The camera and the walking directions the model's distances are measured for, and a red hive's tokens
        # whatever the hive color setting is. None of this is saved to the field.
        settings={
            "start_location": "center", "distance": 1, "size": "m", "width": settings["width"], "turn": "none",
            "invert_lr": False, "invert_fb": False, "shift_lock": False, "field_drift_compensation": True,
            "fuzzy_ai_preferred_tokens": ranking["preferred_tokens"],
            "fuzzy_ai_ignored_tokens": ranking["ignored_tokens"],
            "fuzzy_ai_hive_color": "red",
        },
        variables={
            "pattern_red_ai_logic": logic,
            "pattern_red_ai_vision": vision,
            "pattern_red_ai_plan": {key: value for key, value in settings.items() if key.startswith("red_ai_")},
            "pattern_stand_on_targets": settings["red_ai_stand_on_targets"],
            "pattern_backpack_limit": fieldSetting.get("backpack", 100),
            "pattern_field_axis_aligned": name != "stump",  # the stump is round, so it has no sides to keep to
        },
    )


ACTIONS = {"load": load, "save": save}
