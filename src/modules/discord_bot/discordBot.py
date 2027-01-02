import discord
from discord.ext import commands
from modules.discord_bot import legacyCommands
if legacyCommands.IS_LEGACY:
    # discord.py 1.x (Python 3.7): run slash commands as prefix commands
    legacyCommands.install()
    slashCommands = legacyCommands.app_commands
else:
    from discord import app_commands as slashCommands
import io
from modules.misc.formatting import timestampedEmbedText
import subprocess
import sys
import os
import re
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone
import json
import ast
import math
from types import SimpleNamespace
import threading
import time
from urllib.parse import parse_qs, urlsplit
from typing import List, Optional, Dict, Tuple
from modules.controls.sleep import INTERRUPT_SKIP, INTERRUPT_RESET, INTERRUPT_AFB_REROLL, INTERRUPT_COLLECT_PLANTER, INTERRUPT_FIND_ITEM, INTERRUPT_RUN_TASK

from modules.macro.game_data import blenderMaterials, blenderQueue, blenderRecipes
from modules.misc import hotbar_limit
from modules.misc.badgeData import FIELD_BADGES, setting_key as badge_setting_key
from modules.misc.docs import docsUrl
from modules.misc import settingsManager
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS, DEFAULT_PROFILE_SETTINGS
from modules.logging import webhook as logWebhook
from modules.logging import app_log, terminal
from modules.misc.planter_clock import planterTime
from modules.macro.planter_plan import dueTimes
from modules.submacros.tadAltSync import record_alt_buff_state, record_material_request
from modules.misc.cooldowns import get_cooldown_rows, reset_cooldown
from modules.misc.task_requests import MAX_GATHER_MINUTES, find_task, mob_back_at, requestable_tasks
from modules.submacros import patternSync
from modules.submacros.tadAltSync import field_alt_update, is_field_alt
from modules.gather_session import gather_entries, gather_task_id
from modules.quest_planning import FIELDS

# Global settings cache to avoid frequent file reads
_settings_cache = {}
_cache_timestamp = 0
_cache_duration = 5  # seconds


def parse_standby_duration(value: Optional[str]):
    """Return a standby duration in seconds, or a human-readable error.

    ``None`` means an indefinite standby. Accepted examples are ``30m``,
    ``2h``, and ``1h 30m``. Keeping this parser independent of Discord makes
    the command straightforward to test.
    """
    if value is None or not str(value).strip():
        return None, None

    text = str(value).strip().lower()
    if not re.fullmatch(r"(?:[0-9]+\s*[smhd]\s*)+", text):
        return None, "Use a duration such as `30m`, `2h`, or `1h 30m`."

    matches = re.findall(r"([0-9]+)\s*([smhd])", text)
    # Reject oversized numbers before int conversion, including on Python 3.7.
    if any(len(amount.lstrip("0")) > 6 for amount, _ in matches):
        return None, "Standby duration cannot exceed 7 days."

    unit_seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    seconds = sum(int(amount.lstrip("0") or "0") * unit_seconds[unit] for amount, unit in matches)
    if seconds <= 0:
        return None, "Standby duration must be greater than zero."
    if seconds > 7 * 86400:
        return None, "Standby duration cannot exceed 7 days."
    return seconds, None


def format_standby_duration(seconds):
    if seconds is None:
        return "until you disable it"
    parts = []
    for label, size in (("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1)):
        amount, seconds = divmod(int(seconds), size)
        if amount:
            parts.append(f"{amount} {label}{'s' if amount != 1 else ''}")
    return " ".join(parts) or "0 seconds"


def response_footer():
    return f"Fuzzy Macro - Version {settingsManager.getMacroVersion()}"



def _apply_embed_footer(embed):
    if embed is None or not hasattr(embed, "set_footer"):
        return embed

    footer = response_footer()
    existing_footer = getattr(getattr(embed, "footer", None), "text", None)
    if existing_footer:
        if "Fuzzy Macro - Version" not in existing_footer:
            embed.set_footer(text=f"{existing_footer} | {footer}")
    else:
        embed.set_footer(text=footer)
    return embed


def _build_response_embed(content=None):
    embed = discord.Embed(color=0x00ff00)
    if content is not None:
        embed.description = str(content)
    else:
        embed.title = "Fuzzy Macro"
    return _apply_embed_footer(embed)


def _merge_content_into_embed(kwargs, content):
    if content is None:
        return

    embed = kwargs.get("embed")
    if embed is None and kwargs.get("embeds"):
        embed = kwargs["embeds"][0]
    if embed is None:
        kwargs["embed"] = _build_response_embed(content)
        return

    content = str(content)
    existing_description = getattr(embed, "description", None)
    if existing_description:
        embed.description = f"{content}\n\n{existing_description}"
    else:
        embed.description = content


def _format_bot_response(args, kwargs, add_default_content=True):
    args = list(args)

    if "embed" in kwargs:
        kwargs["embed"] = _apply_embed_footer(kwargs["embed"])
    if "embeds" in kwargs and kwargs["embeds"]:
        kwargs["embeds"] = [_apply_embed_footer(embed) for embed in kwargs["embeds"]]

    has_embed = kwargs.get("embed") is not None or bool(kwargs.get("embeds"))
    if not has_embed:
        if args:
            kwargs["embed"] = _build_response_embed(args.pop(0))
        elif "content" in kwargs:
            content = kwargs.pop("content")
            kwargs["embed"] = _build_response_embed(content)
        elif add_default_content:
            kwargs["embed"] = _build_response_embed()
    else:
        if args:
            _merge_content_into_embed(kwargs, args.pop(0))
        if "content" in kwargs:
            _merge_content_into_embed(kwargs, kwargs.pop("content"))

    return tuple(args), kwargs


def _patch_discord_response_footers(response_class=None):
    # the class the bot's commands reply through: Discord's own, or the prefix-command adapter
    response_class = response_class or discord.InteractionResponse
    if not getattr(response_class, "_fuzzy_footer_patched", False):
        original_send_message = response_class.send_message
        original_edit_message = response_class.edit_message

        async def send_message_with_footer(self, *args, **kwargs):
            args, kwargs = _format_bot_response(args, kwargs)
            return await original_send_message(self, *args, **kwargs)

        async def edit_message_with_footer(self, *args, **kwargs):
            args, kwargs = _format_bot_response(args, kwargs, add_default_content=False)
            return await original_edit_message(self, *args, **kwargs)

        response_class.send_message = send_message_with_footer
        response_class.edit_message = edit_message_with_footer
        response_class._fuzzy_footer_patched = True

    if not getattr(discord.Webhook, "_fuzzy_footer_patched", False):
        original_webhook_send = discord.Webhook.send

        async def webhook_send_with_footer(self, *args, **kwargs):
            args, kwargs = _format_bot_response(args, kwargs)
            return await original_webhook_send(self, *args, **kwargs)

        discord.Webhook.send = webhook_send_with_footer
        discord.Webhook._fuzzy_footer_patched = True

    if not getattr(discord.Message, "_fuzzy_footer_patched", False):
        original_message_edit = discord.Message.edit

        async def message_edit_with_footer(self, *args, **kwargs):
            args, kwargs = _format_bot_response(args, kwargs, add_default_content=False)
            return await original_message_edit(self, *args, **kwargs)

        discord.Message.edit = message_edit_with_footer
        discord.Message._fuzzy_footer_patched = True

def get_cached_settings():
    """Get settings with caching to improve performance"""
    global _settings_cache, _cache_timestamp
    current_time = time.time()

    if current_time - _cache_timestamp > _cache_duration or not _settings_cache:
        _settings_cache = settingsManager.loadAllSettings()
        _cache_timestamp = current_time

    return _settings_cache

def clear_settings_cache():
    """Clear the settings cache"""
    global _settings_cache, _cache_timestamp
    _settings_cache = {}
    _cache_timestamp = 0


def _has_video_stream_key(stream_url):
    """True only when a stream URL carries the key that opens the screen stream."""
    if not stream_url:
        return False
    parts = urlsplit(stream_url)
    path = parts.path.rstrip("/") or "/"
    if path == "/report" or path.startswith("/report/"):
        return False
    return bool(parse_qs(parts.query).get("k"))


TAD_ALT_SYNC_HELP_TEXT = (
    "`?stop` - Stop the alt macro before changing fields.\n"
    "`?set FieldName1 <field>` - Set the alt's first configured field slot.\n"
    "`?set AltGatherSettings <json>` - Apply the host's Default Alt Field gather preset.\n"
    "`?start` - Start the alt macro after its field is updated.\n"
    "`?buff <gummyball|boost> <on|off>` - Fuzzy hosts only, to alts and field alts: the host's buff state, used by hotbar slots set to Use When Main: Gummyball or Main: Field Boost. "
    "Repeated while active and dropped by the alt after 90 seconds of silence.\n"
    "`?help` - Show this Alt Sync compatibility help.\n\n"
    "These compatibility commands are accepted only from Discord webhook messages. "
    "Alt Sync sends them in the order `?stop`, `?set`, then `?start`; Fuzzy must receive the field authorization before starting. "
    "The host sends that sequence with its default field at startup and whenever the boost field changes. "
    "It also sends the default field when no boost is detected and when the host stops. "
    "When Glitter Extending is enabled, the host uses Glitter shortly before the boost expires (Glitter Lead Time) and keeps the alt in the boost field for a second boost duration. "
    "On each alt, select **Alt Mode**; it remains idle until a fresh host field command arrives, then gathers that field indefinitely."
)

# A /help embed field holds at most 1024 characters, so it carries this short version.
TAD_ALT_SYNC_HELP_SUMMARY = (
    "`?stop`, `?set`, `?start` and `?buff` are accepted from Discord webhook messages sent by Alt Sync "
    "or a Fuzzy host, to run this macro as an alt. Send `?help` in the channel for the full list."
)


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

AUTO_PLANTER_OPTIONS = [
    ("paper", "auto_planter_paper", "Paper"),
    ("ticket", "auto_planter_ticket", "Ticket"),
    ("festive", "auto_planter_festive", "Festive"),
    ("sticker", "auto_planter_sticker", "Sticker"),
    ("plastic", "auto_planter_plastic", "Plastic"),
    ("candy", "auto_planter_candy", "Candy"),
    ("red_clay", "auto_planter_red_clay", "Red Clay"),
    ("blue_clay", "auto_planter_blue_clay", "Blue Clay"),
    ("tacky", "auto_planter_tacky", "Tacky"),
    ("pesticide", "auto_planter_pesticide", "Pesticide"),
    ("heat_treated", "auto_planter_heat-treated", "Heat-Treated"),
    ("hydroponic", "auto_planter_hydroponic", "Hydroponic"),
    ("petal", "auto_planter_petal", "Petal"),
    ("planter_of_plenty", "auto_planter_planter_of_plenty", "Planter Of Plenty"),
]

# Inventory item names for /finditem, shown as Discord suggestions. From Natro Macro's /finditem list
# (unchanged since 2024) plus Sticker Planter.
FIND_ITEM_NAMES = [
    "Cog", "Ticket", "Sprinkler Builder", "Beequip Case", "Gumdrops", "Coconut", "Stinger", "Snowflake",
    "Micro Converter", "Honeysuckle", "Whirligig", "Field Dice", "Smooth Dice", "Loaded Dice", "Jelly Beans",
    "Red Extract", "Blue Extract", "Glitter", "Glue", "Oil", "Enzymes", "Tropical Drink", "Purple Potion",
    "Super Smoothie", "Marshmallow Bee", "Sprout", "Magic Bean", "Festive Bean", "Cloud Vial", "Night Bell",
    "Box O Frogs", "Ant Pass", "Broken Drive", "7 Pronged Cog", "Robo Pass", "Translator", "Spirit Petal",
    "Present", "Treat", "Star Treat", "Atomic Treat", "Sunflower Seed", "Strawberry", "Pineapple",
    "Blueberry", "Bitterberry", "Neonberry", "Moon Charm", "Gingerbread Bear", "Aged Gingerbread Bear",
    "White Drive", "Red Drive", "Blue Drive", "Glitched Drive", "Comforting Vial", "Invigorating Vial",
    "Motivating Vial", "Refreshing Vial", "Satisfying Vial", "Pink Balloon", "Red Balloon", "White Balloon",
    "Black Balloon", "Soft Wax", "Hard Wax", "Caustic Wax", "Swirled Wax", "Turpentine", "Paper Planter",
    "Ticket Planter", "Festive Planter", "Plastic Planter", "Candy Planter", "Red Clay Planter",
    "Blue Clay Planter", "Tacky Planter", "Pesticide Planter", "Heat Treated Planter", "Hydroponic Planter",
    "Petal Planter", "The Planter Of Plenty", "Sticker Planter", "Basic Egg", "Silver Egg", "Gold Egg",
    "Diamond Egg", "Mythic Egg", "Star Egg", "Gifted Silver Egg", "Gifted Gold Egg", "Gifted Diamond Egg",
    "Gifted Mythic Egg", "Royal Jelly", "Star Jelly", "Bumble Bee Egg", "Bumble Bee Jelly", "Rage Bee Jelly",
    "Shocked Bee Jelly",
]

DISCORD_COMMAND_PERMISSION_CATEGORIES = {
    "public_info": {
        "label": "Public Info",
        "setting": "discord_permission_public_info_ids",
        "commands": ["help", "ping"],
    },
    "observation": {
        "label": "Observation",
        "setting": "discord_permission_observation_ids",
        "commands": ["battery", "cooldowns", "logs", "materialsneeded", "nectar", "performance", "plantertimers", "players", "screenshot", "status", "tasklist"],
    },
    "macro_control": {
        "label": "Macro Control",
        "setting": "discord_permission_macro_control_ids",
        "commands": ["panel", "pause", "rejoin", "resume", "skipserver", "start", "stop"],
    },
    "task_interrupts": {
        "label": "Task Interrupts",
        "setting": "discord_permission_task_interrupt_ids",
        "commands": ["amulet", "collectplanter", "cooldownreset", "finditem", "gather", "planterreset", "reroll", "reset", "runtask", "skip", "ssa", "usehotbar"],
    },
    "configuration": {
        "label": "Configuration",
        "setting": "discord_permission_configuration_ids",
        "commands": [
            "collectible", "collectibles", "disablegoo", "disabletask", "enablegoo", "enabletask", "field", "fields",
            "goostatus", "hiveslot", "macromode", "mob", "mobs", "movetask", "planters", "quest",
            "quests", "setmaxplanters", "setplantermode", "setting", "settings", "shiftlock", "swapfield",
        ],
    },
    "system_actions": {
        "label": "System Actions",
        "setting": "discord_permission_system_action_ids",
        "commands": ["close", "mute", "unmute"],
    },
    "profile_access": {
        "label": "Profile Access",
        "setting": "discord_permission_profile_access_ids",
        "commands": ["backupserver", "privateserver", "swapprofile"],
    },
    "streaming": {
        "label": "Streaming",
        "setting": "discord_permission_streaming_ids",
        "commands": ["stream", "streamurl"],
    },
    "reports": {
        "label": "Reports",
        "setting": "discord_permission_reports_ids",
        "commands": ["hourlyreport", "session", "interactivereport"],
    },
}

def _canonicalize_planter_name(name: str) -> str:
    if not name:
        return ""
    return str(name).strip().lower().replace("-", "_").replace(" ", "_")


def _format_planter_name(name: str) -> str:
    canonical = _canonicalize_planter_name(name)
    for option_canonical, _, display_name in AUTO_PLANTER_OPTIONS:
        if option_canonical == canonical:
            return display_name
    return canonical.replace("_", " ").title() if canonical else ""


def _format_planter_time(seconds_remaining: float) -> str:
    if seconds_remaining <= 0:
        return "Ready!"

    seconds_remaining = int(seconds_remaining)
    hours = seconds_remaining // 3600
    minutes = (seconds_remaining % 3600) // 60
    seconds = seconds_remaining % 60

    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def _load_manual_planter_data() -> Dict:
    manual_data = {"planters": [], "fields": [], "harvestTimes": []}
    try:
        raw = settingsManager.loadUserText("manualplanters.txt").strip()
        if not raw:
            return manual_data
        parsed = ast.literal_eval(raw)
        if isinstance(parsed, dict):
            manual_data.update(parsed)
    except Exception:
        pass
    return manual_data


def _load_auto_planter_data() -> Dict:
    auto_data = {"planters": []}
    try:
        parsed = settingsManager.loadUserJson("auto_planters.json")
        if isinstance(parsed, dict):
            auto_data.update(parsed)
    except Exception:
        pass
    return auto_data


def _get_enabled_manual_planters(settings: Dict) -> List[str]:
    enabled_planters = []
    for cycle in range(1, 6):
        for slot in range(1, 4):
            planter = settings.get(f"cycle{cycle}_{slot}_planter", "none")
            canonical = _canonicalize_planter_name(planter)
            if canonical and canonical != "none" and canonical not in enabled_planters:
                enabled_planters.append(canonical)
    return enabled_planters


def _get_enabled_auto_planters(settings: Dict) -> List[str]:
    enabled_planters = []
    for canonical, setting_key, _ in AUTO_PLANTER_OPTIONS:
        if settings.get(setting_key, False):
            enabled_planters.append(canonical)
    return enabled_planters


def _get_active_planter_choices(settings: Dict) -> List[Tuple[str, int]]:
    return [(target["canonical"], target["index"]) for target in _get_active_planter_targets(settings)]


def _get_active_planter_targets(settings: Dict) -> List[Dict]:
    mode = int(settings.get("planters_mode", 0) or 0)
    targets = []

    if mode == 1:
        enabled_manual = set(_get_enabled_manual_planters(settings))
        manual_data = _load_manual_planter_data()
        fields = manual_data.get("fields", [])
        for index, planter in enumerate(manual_data.get("planters", [])):
            canonical = _canonicalize_planter_name(planter)
            if canonical and canonical in enabled_manual and canonical not in [target["canonical"] for target in targets]:
                targets.append({
                    "canonical": canonical,
                    "index": index,
                    "mode": mode,
                    "planter": planter,
                    "field": fields[index] if index < len(fields) else "",
                })
    elif mode == 2:
        enabled_auto = set(_get_enabled_auto_planters(settings))
        auto_data = _load_auto_planter_data()
        for index, planter_slot in enumerate(auto_data.get("planters", [])):
            planter_name = planter_slot.get("planter", "") if isinstance(planter_slot, dict) else ""
            canonical = _canonicalize_planter_name(planter_name)
            if canonical and canonical in enabled_auto and canonical not in [target["canonical"] for target in targets]:
                targets.append({
                    "canonical": canonical,
                    "index": index,
                    "mode": mode,
                    "planter": planter_name,
                    "field": planter_slot.get("field", ""),
                })

    return targets


def _get_active_planter_timers(settings: Dict) -> Tuple[int, List[Dict]]:
    mode = int(settings.get("planters_mode", 0) or 0)
    timers = []
    current_time = planterTime()

    if mode == 1:
        manual_data = _load_manual_planter_data()
        planters = manual_data.get("planters", [])
        fields = manual_data.get("fields", [])
        harvest_times = manual_data.get("harvestTimes", [])
        due = dueTimes(settings, [(planter, harvest_times[index] if index < len(harvest_times) else 0, False)
                                  for index, planter in enumerate(planters)])

        for index, planter in enumerate(planters):
            if not planter:
                continue
            timers.append({
                "planter": planter,
                "field": fields[index] if index < len(fields) else "",
                "remaining": due[index] - current_time,
            })
    elif mode == 2:
        auto_data = _load_auto_planter_data()
        slots = [slot if isinstance(slot, dict) else {} for slot in auto_data.get("planters", [])]
        due = dueTimes(settings, [(slot.get("planter"), slot.get("harvest_time", 0), slot.get("bonus"))
                                  for slot in slots])
        for index, planter_slot in enumerate(slots):
            if not planter_slot.get("planter"):
                continue
            timers.append({
                "planter": planter_slot.get("planter", ""),
                "field": planter_slot.get("field", ""),
                "remaining": due[index] - current_time,
            })

    return mode, timers


def _reset_planter_timer_by_name(settings: Dict, planter_name: str) -> Tuple[bool, str]:
    canonical = _canonicalize_planter_name(planter_name)
    mode = int(settings.get("planters_mode", 0) or 0)

    if mode == 0:
        return False, "❌ Planters are currently disabled."

    active_choices = _get_active_planter_choices(settings)
    target_index = next((index for name, index in active_choices if name == canonical), None)

    if target_index is None:
        return False, f"❌ No active timer was found for {_format_planter_name(planter_name)}."

    if mode == 1:
        manual_data = _load_manual_planter_data()
        if target_index >= len(manual_data.get("planters", [])):
            return False, "❌ Manual planter data is out of sync."
        manual_data["planters"][target_index] = ""
        if target_index < len(manual_data.get("fields", [])):
            manual_data["fields"][target_index] = ""
        if target_index < len(manual_data.get("gatherFields", [])):
            manual_data["gatherFields"][target_index] = ""
        if target_index < len(manual_data.get("harvestTimes", [])):
            manual_data["harvestTimes"][target_index] = 0
        try:
            settingsManager.saveUserText("manualplanters.txt", str(manual_data))
        except Exception as error:
            return False, f"❌ Failed to reset planter timer: {error}"
    elif mode == 2:
        auto_data = _load_auto_planter_data()
        planters = auto_data.get("planters", [])
        if target_index >= len(planters) or not isinstance(planters[target_index], dict):
            return False, "❌ Auto planter data is out of sync."
        cleared_slot = dict(planters[target_index])
        planters[target_index] = {
            "planter": "",
            "nectar": "",
            "field": "",
            "harvest_time": 0,
            "nectar_est_percent": 0,
            "placed_time": 0,
            "grow_duration": 0,
            "natural_grow_duration": 0,
        }
        try:
            settingsManager.saveUserJson("auto_planters.json", auto_data)
        except Exception as error:
            return False, f"❌ Failed to reset planter timer: {error}"
        from modules.macro import planter_bonus_loot as planterBonusLoot
        planterBonusLoot.trackCollectedSlot(cleared_slot)

    clear_settings_cache()
    mode_name = "manual" if mode == 1 else "auto"
    return True, f"✅ Reset {_format_planter_name(planter_name)} planter timer in {mode_name} mode."

def update_setting(setting_key, value):
    """Update a specific setting"""
    try:
        settingsManager.saveGeneralSetting(setting_key, value)
        clear_settings_cache()
        return True, f"✅ Successfully updated {setting_key} to {value}"
    except Exception as e:
        return False, f"❌ Error updating setting: {str(e)}"

def _recent_log_chunks(entries, limit=5500):
    """The newest log lines as embed field values. Discord allows 1024 characters a field and 6000 an embed."""
    lines = []
    for entry in reversed(entries):
        line = f"`{entry.get('time', 'Unknown')}` **{entry.get('title', 'Unknown')}**"
        if entry.get("desc"):
            line += f" - {entry['desc']}"
        line = " ".join(line.split())
        if len(line) > 1024:
            line = line[:1021] + "..."
        limit -= len(line) + 1
        if limit < 0:
            break
        lines.insert(0, line)
    chunks = []
    for line in lines:
        if chunks and len(chunks[-1]) + 1 + len(line) <= 1024:
            chunks[-1] += "\n" + line
        else:
            chunks.append(line)
    return chunks

def _set_gather_slot_field(slot_index, field, current=None, allow_extend=False):
    """Point a gather slot at another field. The slot takes its settings for that field, not the old field's."""
    try:
        if current is None:
            settingsManager.ensureGatherEntry(slot_index)
        settingsManager.setGatherEntryField(slot_index, field, current, allow_extend=allow_extend)
        clear_settings_cache()
        return True, f"✅ Gather {slot_index + 1} is now {field.title()}"
    except Exception as e:
        clear_settings_cache()
        return False, f"❌ Error updating field: {str(e)}"

def _field_picker_is_noop(slot_index, slot_exists, picked, current_field):
    """Whether choosing picked in a field picker that opened on current_field changes nothing.
    The picker can be stale: desktop may have changed or removed the slot since it opened, so the
    slot as it is saved right now decides, not what the picker showed."""
    if picked != current_field:
        return False
    try:
        stored = list(settingsManager.loadSettings().get("fields") or [])
    except (OSError, ValueError, settingsManager.MacroProfileError):
        return False
    if slot_index < len(stored):
        return stored[slot_index] == picked
    # An unsaved slot was shown as its placeholder field. Choosing it again is still nothing to save,
    # unless the picker was opened for a slot that has since been removed.
    return not slot_exists

def _detect_shift_lock_state_with_retries():
    from modules.screen.robloxWindow import RobloxWindowBounds
    from modules.screen.shiftLock import detect_shift_lock, detect_shift_lock_with_retries

    def detect():
        roblox_window = RobloxWindowBounds()
        roblox_window.setRobloxWindowBounds()
        return detect_shift_lock(roblox_window)

    return detect_shift_lock_with_retries(detect, log_failures=True)

def _keys_would_miss_roblox():
    """Bring Roblox to the front for a key press. Returns why that failed, or None when keys reach it."""
    from modules.misc import appManager
    from modules.submacros.player_list import focusRoblox
    if not appManager.isAppOpen("roblox"):
        return "Roblox isn't open, so no key was pressed."
    if not focusRoblox(trustDisplay=False):
        return "Could not bring Roblox to the front, so no key was pressed."
    return None

def _press_shift_lock_input():
    """Returns why the key was not pressed, or None. The screen was read since the last check, which takes a while."""
    from modules.controls.keyboard import keyboard
    missed = _keys_would_miss_roblox()
    if missed is None:
        keyboard.pagPress("shift")
        time.sleep(0.35)
    return missed

def _set_shift_lock_mode(mode: str):
    desired_states = {"on": True, "off": False}

    if mode == "toggle":
        before = None
        try:
            before = _detect_shift_lock_state_with_retries()
        except Exception:
            pass

        missed = _press_shift_lock_input()
        if missed:
            return f"❌ {missed}"

        after = None
        try:
            after = _detect_shift_lock_state_with_retries()
        except Exception:
            pass

        if before and after and before.get("state") is not None and after.get("state") is not None:
            state_text = "on" if after["state"] else "off"
            return f"✅ Sent shift input. Shift lock is now {state_text}."
        return "✅ Sent shift input to toggle shift lock."

    desired_state = desired_states[mode]
    attempts = 0
    last_detection = None

    while attempts < 2:
        try:
            last_detection = _detect_shift_lock_state_with_retries()
        except Exception:
            last_detection = None

        if last_detection and last_detection.get("state") is desired_state:
            return f"✅ Shift lock is already {'on' if desired_state else 'off'}."

        missed = _press_shift_lock_input()
        if missed and attempts:
            return "⚠️ Pressed Shift once, but could not check the result. Roblox is no longer in front."
        if missed:
            return f"❌ {missed}"
        attempts += 1

        try:
            last_detection = _detect_shift_lock_state_with_retries()
        except Exception:
            last_detection = None

        if last_detection and last_detection.get("state") is desired_state:
            return f"✅ Shift lock turned {'on' if desired_state else 'off'}."

    if last_detection and last_detection.get("state") is not None:
        state_text = "on" if last_detection["state"] else "off"
        return f"⚠️ Sent shift input, but shift lock still appears {state_text}."
    return "⚠️ Sent shift input, but I could not verify the shift lock state afterwards."

def _read_performance():
    """Machine and macro CPU/RAM. Blocks for one second to sample CPU, so run it in an executor."""
    import psutil
    from modules.misc.diagnostics import isPython, readUsage
    # The bot's parent is the GUI process. Its Python children are the macro and the
    # multiprocessing manager. The eel Chrome window is a child too, so it is left out.
    gui = psutil.Process(os.getppid())
    # The macro process restarts on every Start/Stop, so a process can exit mid-sample; skip it.
    macro = []
    for p in [gui] + gui.children():
        try:
            if (p is gui or isPython(p)) and readUsage(p):
                macro.append(p)
        except psutil.NoSuchProcess:
            pass  # exited before sampling started
    system_cpu = psutil.cpu_percent(interval=1)
    macro_cpu = macro_ram = 0
    for p in macro:
        usage = readUsage(p)
        if usage:  # None when it exited during the sample
            macro_cpu += usage[0]
            macro_ram += usage[1]
    ram = psutil.virtual_memory()
    # per-process CPU is out of one core; divide so it is on the same 0-100 scale as the machine
    return system_cpu, ram.total - ram.available, ram.total, ram.percent, macro_cpu / (psutil.cpu_count() or 1), macro_ram


def _build_logger_embed(data):
    title, desc = timestampedEmbedText(data.get("title", "") or "", data.get("desc", "") or "", data.get("time", ""), data.get("time_format", 24))
    color = int(str(data.get("color", "FFFFFF")).replace("#", ""), 16)
    embed = discord.Embed(title=title, description=desc, color=color)
    for field in data.get("fields") or []:
        embed.add_field(name=field["name"], value=field["value"], inline=field.get("inline", False))
    if data.get("imagePath"):
        embed.set_image(url="attachment://screenshot.png")
    return embed


# A stop alert's buttons are left up for an hour: after that the alert is old news, so they are taken off
# instead of failing when pressed
STOP_ALERT_BUTTON_SECONDS = 3600


async def answer_unserved_player_requests(bot, requests, state):
    """The macro only takes /players requests while it runs, so answer the ones a stop or pause left waiting."""
    if state not in (3, 6) or requests is None or requests.empty():
        return
    from modules.submacros.player_list import takeRequests
    from modules.screen import virtual_display
    status = "stopped" if state == 3 else "paused"
    # /players is refused on the virtual display until the macro runs
    again = "once the macro is running" if virtual_display.active() else "to get it now"
    for channel_id in takeRequests(requests):
        try:
            channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
            await channel.send(f"❌ The macro {status} before it could send the player list. Use the players command again {again}.")
        except Exception as e:
            terminal.warn(f"Could not answer a players request in channel {channel_id}: {e}")


# A start waits up to 15 s for a tool to finish its step, so the reply follows it for longer.
START_OUTCOME_SECONDS = 25.0
START_OUTCOME_POLL = 0.5
# Discord drops an embed whose field is longer than 1024 characters
REASON_FIELD_LIMIT = 980


def last_stop(remote_state, notBefore=0.0):
    """(reason, time) the app recorded for its last stop or refused start, or ("", 0.0) when it
    recorded none since `notBefore`. The app records the reason before it publishes the stopped
    state, so a reason from before then belongs to an earlier stop."""
    if remote_state is None:
        return "", 0.0
    reason = str(getattr(remote_state, "reason", "") or "")
    at = float(getattr(remote_state, "at", 0.0) or 0.0)
    if not reason or at < notBefore:
        return "", 0.0
    return reason, at


def waiting_for(remote_state, run_value):
    """What the macro is waiting for, or "" when it is waiting for nothing."""
    if remote_state is None:
        return ""
    if run_value == 1:
        if getattr(remote_state, "waitingTool", False):
            return "A tool still finishing its current step"
    elif run_value in (2, 4, 6):
        if getattr(remote_state, "signInPending", False):
            return "You to sign in to Roblox, so the rejoin can continue"
    return ""


# One worker, so a slow webhook doesn't hold up the bot's other messages and refused ones stay in order
_fallbackExecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="webhook-fallback")
# The executor's queue has no limit, so a rate-limited webhook would pile up messages and their screenshots
_FALLBACK_LIMIT = 100
_fallbackSlots = threading.BoundedSemaphore(_FALLBACK_LIMIT)


def _queue_fallback(data):
    """Hand a refused message to the one fallback worker, unless too many are already waiting."""
    if not _fallbackSlots.acquire(blocking=False):
        terminal.warn("Discord fallback webhook queue is full. Dropping refused message.")
        return False
    try:
        sent = _fallbackExecutor.submit(send_with_fallback_webhook, data)
    except RuntimeError:  # the app is closing
        _fallbackSlots.release()
        return False
    sent.add_done_callback(lambda _: _fallbackSlots.release())
    return sent


def send_with_fallback_webhook(data):
    """Send a message Discord refused from the bot through the user's webhook, then delete its temporary image."""
    imagePath = data.get("imagePath")
    try:
        if logWebhook.webhook(data["fallback_webhook"], data["title"], data["desc"], data["time"], data["color"],
                              imagePath if os.path.exists(imagePath or "") else None,
                              data["ping_user_id"], data["time_format"], data["fields"]):
            terminal.info("Sent it through the webhook instead")
    finally:
        if data.get("_temporaryImage"):
            try:
                os.remove(data["_temporaryImage"])
            except OSError:
                pass


def discordBot(token, run, status, skipTask, recentLogs=None, pin_requests=None, updateGUI=None, discord_message_queue=None, planter_command_queue=None, stream_control_queue=None, skipServer=None, standby_command_queue=None, standby_state=None, ssa_command=None, command_style="slash", refreshTasks=None, player_list_queue=None, remote_state=None, bee_command=None):
    # "fuzz!" commands replace "/" commands: always on discord.py 1.x, by choice on newer installs
    prefixMode = legacyCommands.uses_prefix(command_style)
    _patch_discord_response_footers(legacyCommands.InteractionResponse if prefixMode else None)
    app_commands = legacyCommands.app_commands if prefixMode else slashCommands
    # message_content is the only privileged intent the bot needs; asking for all of
    # them stops the bot from starting unless every one is enabled in the developer portal
    intents = discord.Intents.default()
    if not legacyCommands.IS_LEGACY:
        # discord.py 1.x has no message_content intent (it always sends message text)
        intents.message_content = True
    if prefixMode:
        bot = legacyCommands.make_bot(intents)
        legacyCommands.attach(bot)
    else:
        bot = commands.Bot(command_prefix="fuzz!", intents=intents)
    
    def _parse_allowed_discord_ids(value):
        if value is None:
            return set()
        if isinstance(value, (list, tuple, set)):
            raw_items = value
        else:
            raw_value = str(value).strip()
            if not raw_value:
                return set()
            try:
                parsed = ast.literal_eval(raw_value)
                raw_items = parsed if isinstance(parsed, (list, tuple, set)) else [parsed]
            except Exception:
                raw_items = raw_value.split(",")

        allowed_ids = set()
        for item in raw_items:
            item_text = str(item).strip()
            if item_text.startswith("<@") and item_text.endswith(">"):
                item_text = item_text.strip("<@!>")
            if item_text:
                allowed_ids.add(item_text)
        return allowed_ids

    async def _send_permission_denied(interaction, category_key):
        label = DISCORD_COMMAND_PERMISSION_CATEGORIES.get(category_key, {}).get("label", category_key)
        message = (f"❌ You do not have permission to use this command. Required category: **{label}**.\n"
                   f"To allow it, add the ID `{interaction.user.id}` to that box in the macro's Config tab, under Bot Command Permissions.")
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    bot_owner_ids = set()

    async def load_bot_owners():
        """Whoever made the bot in Discord's developer portal, or the members of the team that did."""
        if bot_owner_ids:
            return
        try:
            info = await bot.application_info()
            people = info.team.members if info.team else [info.owner]
            bot_owner_ids.update(str(person.id) for person in people)
        except Exception:
            terminal.exception("Could not look up the Discord bot's owner; only listed users can use its commands")

    def _user_can_use_permission_category(interaction, category_key):
        category = DISCORD_COMMAND_PERMISSION_CATEGORIES.get(category_key)
        if not category:
            return False

        if str(interaction.user.id) in bot_owner_ids:
            return True
        settings = get_cached_settings()
        allowed_ids = _parse_allowed_discord_ids(settings.get(category["setting"], ""))
        if not allowed_ids:
            # /help and /ping are harmless; everything else is for the owner until others are listed.
            return category_key == "public_info"
        return str(interaction.user.id) in allowed_ids

    def requires_discord_permission(category_key):
        async def predicate(interaction):
            if _user_can_use_permission_category(interaction, category_key):
                return True
            await _send_permission_denied(interaction, category_key)
            return False
        return app_commands.check(predicate)

    @bot.tree.error
    async def on_app_command_error(interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            return
        terminal.warn(f"Discord command error: {error}")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(f"❌ Command failed: {str(error)}", ephemeral=True)
            else:
                await interaction.response.send_message(f"❌ Command failed: {str(error)}", ephemeral=True)
        except Exception:
            pass

    @bot.event
    async def on_ready():
        await load_bot_owners()
        terminal.info("Discord bot is ready")
        app_log.tell("Discord bot", "Connected.", "bright green", every=3600)
        if not prefixMode:
            bot.add_view(ControlPanel())  # answers the panels posted before this start, so before the slow sync
        try:
            synced = await bot.tree.sync()
            terminal.info(f"Synced {len(synced)} commands")
        except Exception:
            terminal.exception("Could not sync the slash commands")
        # Set bot presence/status (include macro version from version.txt)
        try:
            status_name = f"Fuzzy Macro v{settingsManager.getMacroVersion()}!"
            await bot.change_presence(activity=discord.Game(name=status_name))
        except Exception as e:
            terminal.warn(f"Failed to set Discord status: {e}")
        
        # on_ready runs again after a reconnect, so start only one consumer
        # for each shared queue.
        if pin_requests is not None and not getattr(bot, "_fuzzy_pin_task_started", False):
            bot._fuzzy_pin_task_started = True
            bot.loop.create_task(process_pin_requests())
        if discord_message_queue is not None and not getattr(bot, "_fuzzy_message_task_started", False):
            bot._fuzzy_message_task_started = True
            bot.loop.create_task(process_discord_messages())

    async def handle_pattern_sync(sync_message):
        """Pattern Sync: save arrivals and gos for the macro, and on the main, answer arrivals with a go."""
        settings = get_cached_settings()
        if not patternSync.enabled(settings):
            return
        try:
            await asyncio.get_running_loop().run_in_executor(None, patternSync.record, sync_message)
        except OSError as error:
            terminal.warn(f"Could not save a pattern sync message: {error}")
            return
        if sync_message[0] == "arrived" and patternSync.is_coordinator(settings):
            await coordinate_pattern_sync(sync_message[2], True)

    async def coordinate_pattern_sync(field, arrival):
        settings = get_cached_settings()
        try:
            go, check_in = await asyncio.get_running_loop().run_in_executor(None, patternSync.coordinate, settings, field, arrival)
        except OSError as error:
            terminal.warn(f"Could not read the pattern sync wait: {error}")
            return
        if go:
            await asyncio.get_running_loop().run_in_executor(None, patternSync.post, settings, patternSync.go_message(field))
        elif check_in is not None:
            # the go goes out at the timeout even if the other alts never arrive
            asyncio.get_running_loop().call_later(
                max(0.05, check_in), lambda: asyncio.ensure_future(coordinate_pattern_sync(field, False))
            )

    @bot.event
    async def on_message(message):
        action, value = parse_tad_alt_sync_command(message.content)

        # Help is safe for normal users to request. The commands that mutate
        # macro state remain restricted to Discord webhook messages.
        if action == "help" and (not message.author.bot or message.webhook_id is not None):
            embed = discord.Embed(
                title="Alt Sync Commands",
                description=TAD_ALT_SYNC_HELP_TEXT,
                color=0x0099ff,
            )
            await message.channel.send(embed=_apply_embed_footer(embed))
            return

        if message.webhook_id is not None:
            if message.content.strip().lower() == "?materials":
                if run.value == 2:
                    # discord.py 1.x gives UTC without a timezone, which timestamp() would read as local time
                    created = message.created_at.replace(tzinfo=timezone.utc).timestamp()
                    record_material_request(settingsManager.loadAllSettings(), message.webhook_id, created)
                return
            sync_message = patternSync.parse(message.content)
            if sync_message is not None:
                await handle_pattern_sync(sync_message)
                return
            # A field alt follows the main's messages from the field alt webhook.
            if is_field_alt(get_cached_settings()):
                if action == "set_buff_state":
                    record_alt_buff_state(*value)
                    return
                settings = settingsManager.loadSettings()
                update = field_alt_update(message.content, settings, time.time())
                if update is not None:
                    if update.get("main_boosted_field", "") and update["main_boosted_field"] not in settingsManager.loadFields():
                        terminal.warn(f"Ignored field alt message for an unknown field: {message.content}")
                        return
                    settingsManager.saveDictProfileSettings(update)
                    clear_settings_cache()
                    return
            # Only an alt takes commands from the host's webhook.
            if get_cached_settings().get("macro_mode") != "alt":
                return
            if action == "stop":
                if run.value != 3:
                    run.value = 0
                return
            if action == "start":
                if run.value == 3:
                    run.value = 1
                return
            if action == "set_buff_state":
                record_alt_buff_state(*value)
                return
            if action == "set_field_1":
                valid_fields = settingsManager.loadFields()
                if value not in valid_fields:
                    terminal.warn(f"Ignored Alt Sync field: {value}")
                    return
                settingsManager.ensureGatherEntry(2)
                # the entry takes the new field's settings, not the ones it had for the old field
                settingsManager.setGatherEntryField(0, value, restore=False)
                settingsManager.saveProfileSetting("alt_mode_field", value)
                settingsManager.saveProfileSetting("alt_mode_field_pending", True)
                clear_settings_cache()
                return
            if action == "set_alt_gather_settings":
                try:
                    payload = json.loads(value)
                except (TypeError, ValueError, json.JSONDecodeError):
                    return
                gather_settings = normalize_tad_alt_gather_settings(payload)
                field = str(settingsManager.loadSettings().get("alt_mode_field", "") or "").strip()
                valid_fields = settingsManager.loadFields()
                if field not in valid_fields or not gather_settings:
                    return
                field_settings = dict(valid_fields[field])
                # saveField brings back what the alt last used with this pattern, so the host's choices go in there too.
                shape = gather_settings.get("shape", field_settings.get("shape"))
                presets = field_settings.pop("pattern_presets", None) or {}
                field_settings.update({**presets.get(shape, {}), **gather_settings, "infinite_gather": True})
                field_settings["pattern_presets"] = {**presets, shape: dict(field_settings)}
                settingsManager.saveField(field, field_settings)
                return

        await bot.process_commands(message)

    async def process_discord_messages():
        """Process outbound logger messages routed through the bot."""
        while True:
            try:
                await asyncio.sleep(1)
                await answer_unserved_player_requests(bot, player_list_queue, getattr(run, "value", None))
                while discord_message_queue and not discord_message_queue.empty():
                    try:
                        data = discord_message_queue.get_nowait()
                        fallback = None
                        try:
                            fallback = await send_logger_message(data)
                        finally:
                            if data.get("_temporaryImage"):
                                try:
                                    os.remove(data["_temporaryImage"])
                                except OSError:
                                    pass  # the copy is already gone
                            # a closing app waits for this
                            if fallback:
                                fallback.add_done_callback(lambda _: discord_message_queue.task_done())
                            else:
                                discord_message_queue.task_done()
                    except Exception as e:
                        terminal.warn(f"Error processing Discord logger message: {e}")
            except Exception as e:
                terminal.warn(f"Error in process_discord_messages loop: {e}")
                await asyncio.sleep(1)

    async def send_logger_message(data):
        channel_id = str(data.get("channel_id", "")).strip()
        bee_prompt = data.get("_beePrompt")
        if not channel_id.isdigit():
            terminal.warn(f"Invalid Discord channel route: {channel_id}")
            if bee_prompt is not None:
                _set_bee_prompt_state(bee_prompt, "failed")
            return
        channel = None
        content = None
        if data.get("ping_user_id"):
            content = f"<@{data.get('ping_user_id')}>"
        if bee_prompt is not None and prefixMode:
            # Prefix mode has no buttons (see legacyCommands), so the question names the text commands that answer it.
            detected = str(data.get("desc", "")).partition("\n")[0]
            data = dict(data, desc=f"{detected}\nAnswer with `{legacyCommands.PREFIX}bee keep {bee_prompt}` to keep it and stop, "
                                  f"or `{legacyCommands.PREFIX}bee reroll {bee_prompt}` to continue rerolling.")
        embed = _build_logger_embed(data)
        image_path = data.get("imagePath")
        file_obj = None
        if bee_prompt is not None and bee_command is None:
            # Nothing could pass an answer to the tool, so the tool keeps the bee instead.
            _set_bee_prompt_state(bee_prompt, "failed")
            return
        bee_view = None
        try:
            channel = bot.get_channel(int(channel_id)) or await bot.fetch_channel(int(channel_id))
            if image_path and os.path.exists(image_path):
                file_obj = discord.File(image_path, filename="screenshot.png")
            options = {}
            # A stop alert gets Start again / Dismiss buttons (discord.py 1.x has none)
            if data.get("_stopAlert") is not None and not prefixMode:
                options["view"] = StopAlertView()
            # the SSA Roller's manual review message gets Approve/Deny buttons (discord.py 1.x has none)
            if data.get("title") == "SSA Roller Review" and not prefixMode:
                options["view"] = SsaReviewView()
            elif bee_prompt is not None and not prefixMode:
                bee_view = BeePromptView(bee_prompt)
                options["view"] = bee_view
            message = await channel.send(content=content, embed=embed, file=file_obj, **options)
        except Exception as e:
            what = " ".join(f"{data.get('title', '')} {data.get('desc', '')}".split())[:80]
            terminal.warn(f"Discord logger send error: {e} (channel #{getattr(channel, 'name', '?')} {channel_id}, message: {what})")
            if isinstance(e, (discord.Forbidden, discord.NotFound)):
                app_log.tell("Discord bot", f"It can't post in #{getattr(channel, 'name', None) or channel_id}. Check that the channel exists and that the bot may post there.", "orange", every=3600)
            if bee_prompt is not None:
                bee_prompt_messages.pop(str(bee_prompt), None)
                bee_prompt_resolved.pop(str(bee_prompt), None)
                _set_bee_prompt_state(bee_prompt, "failed")
            # Only a refusal is certain not to have posted; after a timeout this could send it twice.
            # A message with buttons is not copied to a webhook: the copy could not be answered.
            if data.get("fallback_webhook") and bee_prompt is None and isinstance(e, (discord.Forbidden, discord.NotFound)):
                fallback = _queue_fallback(dict(data))
                if fallback:
                    data.pop("_temporaryImage", None)  # the fallback deletes the copy once it has sent it
                    return fallback
        else:
            if isinstance(options.get("view"), StopAlertView):
                options["view"].message = message
            if "_streamGeneration" in data and pin_requests is not None:
                pin_requests.confirm(data["_streamGeneration"], message.channel.id, message.id)
            if bee_prompt is not None:
                if prefixMode:
                    bee_prompt_messages[str(bee_prompt)] = message  # a text command edits it, as a button press would
                _set_bee_prompt_state(bee_prompt, "sent")
                asyncio.get_running_loop().create_task(close_bee_prompt(message, bee_prompt, view=bee_view))

    async def process_pin_requests():
        while True:
            await asyncio.sleep(1)
            try:
                receipt = pin_requests.pending()
                if receipt:
                    await pin_stream_message(receipt)
                    pin_requests.finish(receipt)
            except Exception:
                terminal.exception("Could not process the stream pin request")

    def _isStreamLink(message):
        return any((embed.title or "").endswith("] Stream Started") and
                   (embed.description or "").startswith("Stream URL: https://") for embed in message.embeds)

    async def pin_stream_message(receipt):
        _, channel_id, message_id = receipt
        try:
            channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
            message = await channel.fetch_message(message_id)
            if not _isStreamLink(message):
                # A webhook that isn't Discord's can answer with any message's ID.
                terminal.warn("The posted stream link was not found, so nothing was pinned")
                return
        except discord.Forbidden:
            terminal.warn("Stream link posted, but the bot cannot read it to pin it. "
                          "Check View Channel and Read Message History for the bot in the stream channel.")
            return
        except Exception:
            terminal.exception("Could not find the stream message to pin")
            return

        # The old links no longer work. They go first because a channel at its pin limit refuses new pins.
        try:
            for old in await channel.pins():
                # Leave other senders' links and newer announcements alone.
                if old.id >= message_id or old.author.id != message.author.id:
                    continue
                if not _isStreamLink(old):
                    continue
                if pin_requests.pending() != receipt:
                    return
                try:
                    await old.unpin()
                except Exception:
                    terminal.warn(f"Could not unpin old stream message {old.id}")
        except Exception:
            terminal.exception("Could not check previous stream pins")

        try:
            if pin_requests.pending() != receipt:
                return
            await message.pin()
            if pin_requests.pending() != receipt:
                await message.unpin()  # the stream stopped or restarted while Discord was pinning it
        except Exception:
            terminal.exception("Could not pin the stream message")

    def _parse_id_list(value: Optional[str]) -> List[int]:
        if not value:
            return []
        parts = [p.strip() for p in value.replace(";", ",").split(",") if p.strip()]
        ids = []
        for part in parts:
            if part.isdigit():
                ids.append(int(part))
        return ids

    def _is_authorized_interaction(interaction: discord.Interaction, requester_id: Optional[int]) -> Tuple[bool, Optional[str]]:
        if requester_id is not None and interaction.user and interaction.user.id != requester_id:
            return False, "This settings panel is tied to the user who opened it."

        owner_id = os.getenv("DISCORD_OWNER_ID")
        if owner_id and owner_id.isdigit():
            if not interaction.user or interaction.user.id != int(owner_id):
                return False, "You are not authorized to use this settings panel."
            return True, None

        role_ids = _parse_id_list(os.getenv("DISCORD_ALLOWED_ROLE_IDS"))
        if role_ids:
            if not interaction.user or not hasattr(interaction.user, "roles"):
                return False, "You are not authorized to use this settings panel."
            for role in interaction.user.roles:
                if role.id in role_ids:
                    return True, None
            return False, "You are not authorized to use this settings panel."

        return True, None

    QUEST_SETTINGS = [
        ("polar_bear_quest", "Polar Bear"),
        ("brown_bear_quest", "Brown Bear"),
        ("black_bear_quest", "Black Bear"),
        ("honey_bee_quest", "Honey Bee"),
        ("bucko_bee_quest", "Bucko Bee"),
        ("riley_bee_quest", "Riley Bee"),
        ("panda_bear_quest", "Panda Bear"),
        ("science_bear_quest", "Science Bear"),
        ("mother_bear_quest", "Mother Bear"),
        ("onett_quest", "Onett"),
        ("spirit_bear_quest", "Spirit Bear"),
        ("quest_progress_watch", "Keep Quest Menu Open"),
    ]

    COLLECTIBLE_SETTINGS = [
        ("wealth_clock", "Wealth Clock"),
        ("honey_dispenser", "Honey Dispenser"),
        ("blueberry_dispenser", "Blueberry Dispenser"),
        ("strawberry_dispenser", "Strawberry Dispenser"),
        ("coconut_dispenser", "Coconut Dispenser"),
        ("royal_jelly_dispenser", "Royal Jelly Dispenser"),
        ("ant_pass_dispenser", "Ant Pass Dispenser"),
        ("buy_ant_pass", "Buy Ant Pass"),
        ("robo_pass_dispenser", "Robo Pass Dispenser"),
        ("treat_dispenser", "Treat Dispenser"),
        ("glue_dispenser", "Glue Dispenser"),
        ("memory_match", "Memory Match"),
        ("mega_memory_match", "Mega Memory Match"),
        ("extreme_memory_match", "Extreme Memory Match"),
        ("winter_memory_match", "Winter Memory Match"),
        ("honeystorm", "Honey Storm"),
        ("wind_shrine", "Wind Shrine"),
        ("sprouts_enable", "Sprouts"),
        ("sticker_sprout_watch", "Sticker Sprout"),
        ("sticker_printer", "Sticker Printer"),
        ("sticker_stack", "Sticker Stack"),
        ("blue_booster", "Blue Booster"),
        ("red_booster", "Red Booster"),
        ("mountain_booster", "Mountain Booster"),
    ]

    BEESMAS_SETTINGS = [
        ("stockings", "Stockings"),
        ("wreath", "Wreath"),
        ("feast", "Feast"),
        ("gingerbread", "Gingerbread"),
        ("samovar", "Samovar"),
        ("snow_machine", "Snow Machine"),
        ("lid_art", "Lid Art"),
        ("candles", "Candles"),
        ("gummy_beacon", "Gummy Beacon"),
    ]

    BADGE_SETTINGS = [(badge_setting_key(badge), label) for badge, label in {**FIELD_BADGES, "goo": "Goo", "honey": "Honey"}.items()]

    MOB_SETTINGS = [
        ("ladybug", "Ladybug"),
        ("rhinobeetle", "Rhinobeetle"),
        ("scorpion", "Scorpion"),
        ("mantis", "Mantis"),
        ("spider", "Spider"),
        ("werewolf", "Werewolf"),
        ("coconut_crab", "Coconut Crab"),
        ("king_beetle", "King Beetle"),
        ("tunnel_bear", "Tunnel Bear"),
        ("stump_snail", "Stump Snail"),
    ]

    MACRO_MODE_OPTIONS = [
        ("normal", "Normal"),
        ("alt", "Alt"),
        ("quest", "Quests"),
        ("field", "Field"),
        ("bug", "Bug Runs"),
        ("boost", "Boost"),
        ("resources", "Resources"),
    ]

    SETTINGS_CATEGORIES = {
        "fields": "Fields (Gather slots)",
        "macro_mode": "Macro Mode",
        "quests": "Quests",
        "collectibles": "Collectibles",
        "beesmas": "Beesmas",
        "mobs": "Mobs",
        "badges": "Badges",
        "utility": "Utility",
        "hive_slot": "Hive Slot",
    }

    UTILITY_TASK_SETTINGS = [
        ("blender", "Blender"),
        ("planters", "Planters"),
        ("ant_challenge", "Ant Challenge"),
        ("stinger_hunt", "Stinger Hunt"),
        ("mondo_buff", "Mondo Buff"),
        ("auto_field_boost", "Auto Field Boost"),
    ]

    # categories that are a list of on/off switches
    TOGGLE_CATEGORIES = {
        "quests": QUEST_SETTINGS,
        "collectibles": COLLECTIBLE_SETTINGS,
        "beesmas": BEESMAS_SETTINGS,
        "mobs": MOB_SETTINGS,
        "badges": BADGE_SETTINGS,
        "utility": UTILITY_TASK_SETTINGS,
    }

    FIELD_SECTION_OPTIONS = [
        ("basic", "Basic"),
        ("pattern", "Pattern"),
        ("until", "Gather Until"),
        ("goo", "Goo"),
        ("start", "Start"),
    ]

    RETURN_OPTIONS = [
        ("reset", "Reset (loses pollen)"),
        ("walk", "Walk"),
        ("rejoin", "Rejoin"),
        ("whirligig", "Whirligig"),
    ]

    START_LOCATION_OPTIONS = [
        ("center", "Center"),
        ("upper right", "Upper Right"),
        ("right", "Right"),
        ("lower right", "Lower Right"),
        ("bottom", "Bottom"),
        ("lower left", "Lower Left"),
        ("left", "Left"),
        ("upper left", "Upper Left"),
        ("top", "Top"),
    ]

    def _get_task_list_order(settings: Dict) -> List[str]:
        task_list = settings.get("task_list", None)
        if isinstance(task_list, list):
            return task_list
        task_queue = settings.get("task_queue", None)
        if isinstance(task_queue, list):
            return task_queue
        return settings.get("task_priority_order", []) or []

    def _is_task_toggle_enabled(task_id: str, settings: Dict) -> bool:
        if task_id.startswith("quest_"):
            quest_key = f"{task_id.replace('quest_', '')}_quest"
            return bool(settings.get(quest_key, False))

        if task_id.startswith("badge_"):
            return bool(settings.get(f"{task_id.replace('badge_', '')}_badge", False))

        if task_id.startswith("collect_"):
            collect_key = task_id.replace("collect_", "")
            # These tasks are enabled by a feature setting, not a setting named after the task.
            if collect_key == "sprouts":
                collect_key = "sprouts_enable"
            elif collect_key == "sticker_sprout":
                collect_key = "sticker_sprout_watch"
            return bool(settings.get(collect_key, False))

        if task_id.startswith("kill_"):
            mob_key = task_id.replace("kill_", "")
            return bool(settings.get(mob_key, False))

        if task_id.startswith("gather_"):
            field_name = task_id.replace("gather_", "").replace("_", " ")
            fields = settings.get("fields", [])
            fields_enabled = settings.get("fields_enabled", [])
            for i, configured_field in enumerate(fields):
                if configured_field == field_name:
                    return i < len(fields_enabled) and bool(fields_enabled[i])
            return False

        if task_id == "blender":
            return bool(settings.get("blender_enable", False))
        if task_id == "planters":
            return bool(settings.get("planters_mode", 0))
        if task_id == "ant_challenge":
            return bool(settings.get("ant_challenge", False))
        if task_id == "stinger_hunt":
            return bool(settings.get("stinger_hunt", False))
        if task_id == "mondo_buff":
            return bool(settings.get("mondo_buff", False))
        if task_id == "auto_field_boost":
            return bool(settings.get("Auto_Field_Boost", settings.get("auto_field_boost", False)))

        return bool(settings.get(task_id, False))

    def _task_toggle_change(task_id: str, enabled: bool, settings: Dict) -> Optional[Dict]:
        """The settings to save that turn a task on or off, or None when a gather_ task names a field that is not in the gather list."""
        if task_id.startswith("quest_"):
            quest_key = f"{task_id.replace('quest_', '')}_quest"
            return {quest_key: enabled}

        if task_id.startswith("badge_"):
            return {f"{task_id.replace('badge_', '')}_badge": enabled}

        if task_id.startswith("collect_"):
            collect_key = task_id.replace("collect_", "")
            # These tasks are enabled by a feature setting, not a setting named after the task.
            if collect_key == "sprouts":
                collect_key = "sprouts_enable"
            elif collect_key == "sticker_sprout":
                collect_key = "sticker_sprout_watch"
            return {collect_key: enabled}

        if task_id.startswith("kill_"):
            mob_key = task_id.replace("kill_", "")
            return {mob_key: enabled}

        if task_id.startswith("gather_"):
            field_name = task_id.replace("gather_", "").replace("_", " ")
            fields = settings.get("fields", [])
            fields_enabled = list(settings.get("fields_enabled", []))
            for i, configured_field in enumerate(fields):
                if configured_field == field_name:
                    while i >= len(fields_enabled):
                        fields_enabled.append(False)
                    fields_enabled[i] = enabled
                    return {"fields_enabled": fields_enabled}
            return None

        if task_id == "blender":
            return {"blender_enable": enabled}
        if task_id == "planters":
            # turning them back on brings back Manual or Auto, whichever was chosen
            current_mode = settings.get("planters_mode", 0)
            if enabled:
                return {"planters_mode": current_mode or settings.get("planters_mode_before_off") or 1}
            return {"planters_mode": 0}
        if task_id == "ant_challenge":
            return {"ant_challenge": enabled}
        if task_id == "stinger_hunt":
            return {"stinger_hunt": enabled}
        if task_id == "mondo_buff":
            return {"mondo_buff": enabled}
        if task_id == "auto_field_boost":
            return {"Auto_Field_Boost": enabled}

        return {task_id: enabled}

    def _refresh_app():
        """Make the app show a setting changed here."""
        if updateGUI is not None:
            updateGUI.value = 1

    async def _save_toggles(changes) -> bool:
        """Save all changed settings in one write, off the event loop. changes can be a function, as in apply_changes."""
        if not changes:
            return True
        # /swapprofile can run before the save does, and the changes are for the profile they were made from
        profile = settingsManager.getCurrentProfile()
        try:
            await asyncio.get_running_loop().run_in_executor(None, settingsManager.saveDictProfileSettings, changes, profile)
            _refresh_app()
            return True
        except Exception:
            return False
        finally:
            clear_settings_cache()  # after a refused save too, or a panel keeps showing the old profile

    def _is_category_item_on(category_key: str, key: str, settings: Dict) -> bool:
        # utility lists task ids, the other categories list setting keys
        if category_key == "utility":
            return _is_task_toggle_enabled(key, settings)
        return bool(settings.get(key, False))

    def _build_status_embed(category_key: str, settings: Dict, status_message: Optional[str] = None) -> discord.Embed:
        title = f"Settings: {SETTINGS_CATEGORIES.get(category_key, 'Settings')}"
        embed = discord.Embed(title=title, color=0x00ff00)

        if category_key == "fields":
            embed.add_field(name="Gather Slots", value="Use the Gather slot panel", inline=False)
            embed.add_field(name="Controls", value="Basic, Pattern, Gather Until, Goo, Start", inline=False)

        elif category_key == "macro_mode":
            current_mode = settings.get("macro_mode", "normal")
            mode_name = dict(MACRO_MODE_OPTIONS).get(current_mode, current_mode)
            embed.add_field(name="Current", value=mode_name, inline=False)

        elif category_key in TOGGLE_CATEGORIES:
            enabled = []
            disabled = []
            for key, label in TOGGLE_CATEGORIES[category_key]:
                (enabled if _is_category_item_on(category_key, key, settings) else disabled).append(f"• {label}")
            embed.add_field(name="Enabled", value="\n".join(enabled) or "None", inline=False)
            embed.add_field(name="Disabled", value="\n".join(disabled) or "None", inline=False)

        elif category_key == "hive_slot":
            if settings.get("always_rejoin", True):
                embed.add_field(name="Preferred", value=str(settings.get("preferred_hive_slot", "Unknown")), inline=True)
                embed.add_field(name="Claimed", value=str(settings.get("hive_number", "Unknown")), inline=True)
            else:
                embed.add_field(name="Hive Slot", value=str(settings.get("hive_number", "Unknown")), inline=True)

        if status_message:
            embed.set_footer(text=status_message)

        return embed

    def _build_overview_embed(settings: Dict) -> discord.Embed:
        embed = discord.Embed(title="Settings Panel", color=0x00ff00)
        field_list = settings.get("fields", [])
        fields_enabled = settings.get("fields_enabled", [])
        enabled_fields = 0
        for i in range(min(len(field_list), len(fields_enabled))):
            if fields_enabled[i]:
                enabled_fields += 1
        embed.add_field(
            name="Fields",
            value=f"Enabled: {enabled_fields}/{len(field_list)}",
            inline=False,
        )

        current_mode = settings.get("macro_mode", "normal")
        embed.add_field(
            name="Macro Mode",
            value=dict(MACRO_MODE_OPTIONS).get(current_mode, current_mode),
            inline=False,
        )

        for category_key, items in TOGGLE_CATEGORIES.items():
            enabled_count = sum(_is_category_item_on(category_key, key, settings) for key, _ in items)
            embed.add_field(
                name=SETTINGS_CATEGORIES[category_key],
                value=f"Enabled: {enabled_count}/{len(items)}",
                inline=False,
            )

        embed.add_field(
            name="Hive Slot",
            value=str(settings.get("hive_number", "Unknown")),
            inline=False,
        )

        embed.set_footer(text="Select a category to update settings.")
        return embed

    def _get_field_slots(settings: Dict) -> Tuple[List[str], List[bool]]:
        fields = list(settings.get("fields", []))
        fields_enabled = list(settings.get("fields_enabled", []))
        slot_count = max(3, len(fields), len(fields_enabled))
        while len(fields) < slot_count:
            fields.append("sunflower")
        while len(fields_enabled) < slot_count:
            fields_enabled.append(False)
        return fields, fields_enabled

    def _load_field_map() -> Dict:
        try:
            return settingsManager.loadFields()
        except Exception:
            return {}

    def _load_slot_field_data(slot_index: int, field_name: str) -> Dict:
        """The settings the macro uses for a gather slot, or its field's settings if the slot isn't saved yet."""
        try:
            return dict(settingsManager.loadGatherEntry(slot_index))
        except Exception:
            return dict(_load_field_map().get(field_name, {}))

    def _normalize_return_value(value: str) -> str:
        if not value:
            return "walk"
        normalized = str(value).lower().strip()
        if "reset" in normalized:
            return "reset"
        if "rejoin" in normalized:
            return "rejoin"
        if "whirligig" in normalized or "whirl" in normalized:
            return "whirligig"
        return "walk"

    def _normalize_start_location(value: str) -> str:
        if not value:
            return "center"
        normalized = str(value).lower().strip()
        valid_values = {option_value for option_value, _ in START_LOCATION_OPTIONS}
        return normalized if normalized in valid_values else "center"

    def _save_slot_field_setting(slot_index: int, setting_key: str, setting_value, expected_field: Optional[str] = None, allow_extend: Optional[bool] = None) -> Tuple[bool, str]:
        settings = get_cached_settings()
        raw_fields = list(settings.get("fields") or [])
        fields, _ = _get_field_slots(settings)
        if slot_index < 0 or slot_index >= len(fields):
            return False, "Invalid gather slot."
        field_name = expected_field or fields[slot_index]
        can_extend = (slot_index >= len(raw_fields)) if allow_extend is None else bool(allow_extend)
        try:
            # The placeholder slots and the setting land in one locked save that is refused as a whole
            # when a settings file can't be read, so no placeholder is left behind by a failed update.
            settingsManager.updateGatherEntrySetting(slot_index, field_name, setting_key, setting_value, extend=can_extend)
            clear_settings_cache()
            _refresh_app()
            return True, f"Updated {setting_key} for Gather {slot_index + 1}."
        except Exception as e:
            clear_settings_cache()
            return False, f"Failed to update field setting: {str(e)}"

    def _stale_slot_field_message(slot_index: int, field_name: str, slot_exists: bool) -> Optional[str]:
        """A refusal message when the slot no longer holds the field its form was opened for, else None.

        The bot's settings cache can be older than an edit made on the desktop, so the slot is read as it
        is saved right now and the cache is dropped first so nothing later in the submit sees the old list.
        An unsaved slot is shown as its sunflower placeholder and may still be created."""
        clear_settings_cache()
        try:
            stored_fields = list(settingsManager.loadSettings().get("fields") or [])
        except (OSError, ValueError, settingsManager.MacroProfileError):
            return "Failed to load current field settings."
        if slot_index < len(stored_fields):
            if stored_fields[slot_index] == field_name:
                return None
            return f"Gather {slot_index + 1} is no longer {field_name.title()}. Please reopen the form."
        if slot_exists or field_name != "sunflower":
            return f"Gather {slot_index + 1} no longer exists. Please reopen the form."
        return None

    def _parse_required_bool(value: str, field_label: str) -> Tuple[Optional[bool], Optional[str]]:
        normalized = str(value).strip().lower()
        if normalized in {"1", "true", "yes", "y", "on", "enabled"}:
            return True, None
        if normalized in {"0", "false", "no", "n", "off", "disabled"}:
            return False, None
        return None, f"Invalid value for {field_label}. Use one of: true, false, yes, no, on, off, 1, 0."

    def _parse_required_int(value: str, field_label: str, min_value: Optional[int] = None, max_value: Optional[int] = None) -> Tuple[Optional[int], Optional[str]]:
        try:
            parsed = int(float(str(value).strip()))
        except Exception:
            return None, f"Invalid value for {field_label}. Enter a number."

        if min_value is not None and parsed < min_value:
            return None, f"Invalid value for {field_label}. Must be >= {min_value}."
        if max_value is not None and parsed > max_value:
            return None, f"Invalid value for {field_label}. Must be <= {max_value}."

        return parsed, None

    def _parse_required_float(value: str, field_label: str, min_value: Optional[float] = None, max_value: Optional[float] = None) -> Tuple[Optional[float], Optional[str]]:
        try:
            parsed = float(str(value).strip())
        except Exception:
            return None, f"Invalid value for {field_label}. Enter a number."

        if not math.isfinite(parsed):
            return None, f"Invalid value for {field_label}. Enter a number."
        if min_value is not None and parsed < min_value:
            return None, f"Invalid value for {field_label}. Must be >= {min_value}."
        if max_value is not None and parsed > max_value:
            return None, f"Invalid value for {field_label}. Must be <= {max_value}."

        return parsed, None

    def _build_fields_slot_embed(slot_index: int, section_key: str, settings: Dict, status_message: Optional[str] = None) -> discord.Embed:
        fields, fields_enabled = _get_field_slots(settings)
        field_name = fields[slot_index] if slot_index < len(fields) else "sunflower"
        field_data = _load_slot_field_data(slot_index, field_name)
        section_label = dict(FIELD_SECTION_OPTIONS).get(section_key, section_key.title())

        embed = discord.Embed(title=f"Fields: Gather {slot_index + 1} · {section_label}", color=0x00ff00)
        embed.add_field(name="Task Enabled", value="Yes" if fields_enabled[slot_index] else "No", inline=True)
        embed.add_field(name="Field", value=field_name.title(), inline=True)

        if section_key == "basic":
            embed.add_field(name="Shift Lock", value="Yes" if field_data.get("shift_lock", False) else "No", inline=True)
            embed.add_field(name="Drift Compensation", value="Yes" if field_data.get("field_drift_compensation", False) else "No", inline=True)
        elif section_key == "pattern":
            embed.add_field(name="Shape", value=str(field_data.get("shape", "e_lol")), inline=True)
            embed.add_field(name="Size", value=str(field_data.get("size", "m")).upper(), inline=True)
            embed.add_field(name="Width", value=str(field_data.get("width", 3)), inline=True)
            embed.add_field(name="Invert L/R", value="Yes" if field_data.get("invert_lr", False) else "No", inline=True)
            embed.add_field(name="Invert F/B", value="Yes" if field_data.get("invert_fb", False) else "No", inline=True)
            embed.add_field(name="Turn", value=str(field_data.get("turn", "none")).title(), inline=True)
            embed.add_field(name="Turn Times", value=str(field_data.get("turn_times", 1)), inline=True)
        elif section_key == "until":
            embed.add_field(name="Mins", value=str(field_data.get("mins", 8)), inline=True)
            embed.add_field(name="Backpack %", value=str(field_data.get("backpack", 95)), inline=True)
            embed.add_field(name="Return", value=_normalize_return_value(str(field_data.get("return", "walk"))).title(), inline=True)
            embed.add_field(name="Whirligig Fallback", value="Yes" if field_data.get("use_whirlwig_fallback", False) else "No", inline=True)
        elif section_key == "goo":
            embed.add_field(name="Use Goo", value="Yes" if field_data.get("goo", False) else "No", inline=True)
            embed.add_field(name="Goo Interval", value=f"{field_data.get('goo_interval', 3)}s", inline=True)
        elif section_key == "start":
            start_location = _normalize_start_location(str(field_data.get("start_location", "center")))
            embed.add_field(name="Start Location", value=start_location.title(), inline=True)
            embed.add_field(name="Distance", value=str(field_data.get("distance", 1)), inline=True)

        embed.set_footer(text=status_message or "Choose a section to control more settings.")
        return embed

    async def _update_fields_message(
        interaction: discord.Interaction,
        slot_index: int,
        section_key: str,
        status_message: Optional[str] = None,
        dropdown_key: Optional[str] = None,
        source_channel_id: Optional[int] = None,
        source_message_id: Optional[int] = None,
    ):
        settings = get_cached_settings()
        # a slot removed in the GUI since the panel opened falls back to the last one
        slot_index = min(slot_index, len(_get_field_slots(settings)[0]) - 1)
        view = FieldsPanelView(
            slot_index=slot_index,
            section_key=section_key,
            requester_id=interaction.user.id,
            dropdown_key=dropdown_key,
        )
        embed = _build_fields_slot_embed(slot_index, section_key, settings, status_message=status_message)

        if source_channel_id and source_message_id:
            try:
                channel = interaction.client.get_channel(source_channel_id)
                if channel is None:
                    channel = await interaction.client.fetch_channel(source_channel_id)
                message = await channel.fetch_message(source_message_id)
                await message.edit(embed=embed, view=view)
                ack_text = status_message or "Updated fields settings."
                if interaction.response.is_done():
                    await interaction.followup.send(ack_text, ephemeral=True)
                else:
                    await interaction.response.send_message(ack_text, ephemeral=True)
                return
            except Exception:
                pass

        try:
            await interaction.response.edit_message(embed=embed, view=view)
            return
        except Exception:
            pass

        try:
            if getattr(interaction, "message", None):
                await interaction.message.edit(embed=embed, view=view)
                if not interaction.response.is_done() and status_message:
                    await interaction.response.send_message(status_message, ephemeral=True)
                return
        except Exception:
            pass

        if interaction.response.is_done():
            await interaction.followup.send(status_message or "Updated fields settings.", ephemeral=True)
        else:
            await interaction.response.send_message(status_message or "Updated fields settings.", ephemeral=True)

    async def _update_category_message(interaction: discord.Interaction, category_key: str, status_message: Optional[str] = None):
        if category_key == "fields":
            await _update_fields_message(interaction, slot_index=0, section_key="basic", status_message=status_message)
            return
        settings = get_cached_settings()
        view = SettingsCategoryView(category_key, requester_id=interaction.user.id)
        embed = _build_status_embed(category_key, settings, status_message=status_message)
        await interaction.response.edit_message(embed=embed, view=view)

    def _format_task_name(task_id: str) -> str:
        if task_id.startswith("quest_"):
            return f"Quest: {task_id.replace('quest_', '').replace('_', ' ').title()}"
        if task_id.startswith("badge_"):
            return f"Badge: {task_id.replace('badge_', '').replace('_', ' ').title()}"
        if task_id.startswith("collect_"):
            return f"Collect: {task_id.replace('collect_', '').replace('_', ' ').title()}"
        if task_id.startswith("kill_"):
            return f"Kill: {task_id.replace('kill_', '').replace('_', ' ').title()}"
        if task_id.startswith("gather_"):
            return f"Gather: {task_id.replace('gather_', '').replace('_', ' ').title()}"
        if task_id.startswith("feed_bee_"):
            return f"Feed Bee: {task_id.replace('feed_bee_', '').replace('_', ' ').title()}"

        special_names = {
            "blender": "Blender",
            "planters": "Planters",
            "ant_challenge": "Ant Challenge",
            "stinger_hunt": "Stinger Hunt",
            "mondo_buff": "Mondo Buff",
            "auto_field_boost": "Auto Field Boost",
        }
        return special_names.get(task_id, task_id.replace("_", " ").title())

    def _is_task_enabled(task_id: str, settings: Dict) -> bool:
        macro_mode = settings.get("macro_mode", "normal")

        if macro_mode == "alt":
            return False
        if macro_mode == "field" and not task_id.startswith("gather_"):
            return False
        if macro_mode == "quest" and not task_id.startswith("quest_"):
            return False
        if macro_mode == "bug" and not (task_id.startswith("kill_") or task_id in ("ant_challenge", "stinger_hunt")):
            return False
        if not settingsManager.modeRunsTask(macro_mode, task_id):
            return False

        if task_id.startswith("gather_"):
            # One priority task represents all slots for that field, unlike a slot toggle.
            # Boost and Field mode pick their gathers from the same task list, so they need the same rule.
            field_name = task_id[7:].replace("_", " ")
            return any(
                enabled and configured_field == field_name
                for configured_field, enabled in zip(settings.get("fields", []), settings.get("fields_enabled", []))
            )

        return _is_task_toggle_enabled(task_id, settings)

    def _get_enabled_task_order(settings: Dict) -> List[Tuple[str, str]]:
        """The tasks in the order they run, each as its key in the saved order and its task ID.
        A field with entries in more than one place is in it more than once, under different keys."""
        task_list_order = _get_task_list_order(settings)
        enabled_tasks = []
        for key in task_list_order:
            task_id = gather_task_id(key, settings)
            # an entry with its own place in the order isn't part of its field's task
            if task_id.startswith("gather_") and not gather_entries(settings, {}, queue_key=key, order=task_list_order):
                continue
            if _is_task_enabled(task_id, settings):
                enabled_tasks.append((key, task_id))

        macro_mode = settings.get("macro_mode", "normal")

        if macro_mode == "alt":
            alt_field = str(
                settings.get("alt_mode_field")
                or settings.get("tad_alt_default_field", "pine tree")
            ).replace(" ", "_")
            return [(f"gather_{alt_field}", f"gather_{alt_field}")]

        if enabled_tasks:
            return list(dict.fromkeys(enabled_tasks))

        if macro_mode == "field":
            fields = settings.get("fields", [])
            fields_enabled = settings.get("fields_enabled", [])
            for i, field_name in enumerate(fields):
                if i < len(fields_enabled) and fields_enabled[i]:
                    enabled_tasks.append(f"gather_{field_name.replace(' ', '_')}")

        if macro_mode == "quest":
            for quest_key, _ in QUEST_SETTINGS:
                if quest_key.endswith("_quest") and settings.get(quest_key, False):
                    quest_name = quest_key.replace("_quest", "")
                    enabled_tasks.append(f"quest_{quest_name}")

        if macro_mode == "bug":
            for mob_key, _ in MOB_SETTINGS:
                if settings.get(mob_key, False):
                    enabled_tasks.append(f"kill_{mob_key}")
            if settings.get("ant_challenge", False):
                enabled_tasks.append("ant_challenge")
            if settings.get("stinger_hunt", False):
                enabled_tasks.append("stinger_hunt")
        return [(task_id, task_id) for task_id in dict.fromkeys(enabled_tasks)]

    def _normalize_current_task_to_priority_task(current_task: str, settings: Dict, queue_order: List[str]) -> Optional[str]:
        if not current_task:
            return None

        if current_task in queue_order:
            return current_task

        current_task_slug = current_task.lower().replace(" ", "_")
        if current_task_slug in queue_order:
            return current_task_slug

        if current_task.startswith("planter_") and "planters" in queue_order:
            return "planters"

        if current_task.startswith("travelling_"):
            travelling_target = current_task_slug.replace("travelling_", "")
            gather_candidate = f"gather_{travelling_target}"
            if gather_candidate in queue_order:
                return gather_candidate

        kill_candidate = f"kill_{current_task}"
        if kill_candidate in queue_order:
            return kill_candidate

        collect_candidate = f"collect_{current_task}"
        if collect_candidate in queue_order:
            return collect_candidate

        return None

    class SettingsBaseView(discord.ui.View):
        def __init__(self, requester_id: Optional[int], timeout: int = 300):
            super().__init__(timeout=timeout)
            self.requester_id = requester_id

        async def interaction_check(self, interaction: discord.Interaction) -> bool:
            allowed, message = _is_authorized_interaction(interaction, self.requester_id)
            if not allowed:
                if interaction.response.is_done():
                    await interaction.followup.send(message, ephemeral=True)
                else:
                    await interaction.response.send_message(message, ephemeral=True)
                return False
            return True

    class CategorySelect(discord.ui.Select):
        def __init__(self):
            options = [
                discord.SelectOption(label=label, value=key)
                for key, label in SETTINGS_CATEGORIES.items()
            ]
            super().__init__(placeholder="Choose a settings category", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            category_key = self.values[0]
            if category_key == "fields":
                await _update_fields_message(interaction, slot_index=0, section_key="basic")
                return
            settings = get_cached_settings()
            view = SettingsCategoryView(category_key, requester_id=interaction.user.id)
            embed = _build_status_embed(category_key, settings)
            await interaction.response.edit_message(embed=embed, view=view)

    class BackButton(discord.ui.Button):
        def __init__(self):
            super().__init__(label="Back", style=discord.ButtonStyle.secondary)

        async def callback(self, interaction: discord.Interaction):
            settings = get_cached_settings()
            view = SettingsHomeView(requester_id=interaction.user.id)
            embed = _build_overview_embed(settings)
            await interaction.response.edit_message(embed=embed, view=view)

    class RefreshButton(discord.ui.Button):
        def __init__(self, category_key: str):
            self.category_key = category_key
            super().__init__(label="Refresh", style=discord.ButtonStyle.secondary)

        async def callback(self, interaction: discord.Interaction):
            await _update_category_message(interaction, self.category_key, status_message="Refreshed settings.")

    class OpenFieldsPanelButton(discord.ui.Button):
        def __init__(self):
            super().__init__(label="Open Gather Panel", style=discord.ButtonStyle.primary)

        async def callback(self, interaction: discord.Interaction):
            await _update_fields_message(interaction, slot_index=0, section_key="basic")

    class FieldsSlotSelect(discord.ui.Select):
        def __init__(self, current_slot: int):
            options = []
            slot_count = len(_get_field_slots(get_cached_settings())[0])
            for slot_index in range(min(slot_count, 25)):
                options.append(
                    discord.SelectOption(
                        label=f"Gather {slot_index + 1}",
                        value=str(slot_index),
                        default=(slot_index == current_slot),
                    )
                )
            super().__init__(placeholder="Choose gather slot", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            slot_index = int(self.values[0])
            section_key = self.view.section_key
            dropdown_key = self.view.dropdown_key
            await _update_fields_message(interaction, slot_index=slot_index, section_key=section_key, dropdown_key=dropdown_key)

    class FieldsSectionSelect(discord.ui.Select):
        def __init__(self, current_section: str):
            options = []
            for section_key, section_label in FIELD_SECTION_OPTIONS:
                options.append(
                    discord.SelectOption(
                        label=section_label,
                        value=section_key,
                        default=(section_key == current_section),
                    )
                )
            super().__init__(placeholder="Choose field section", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            section_key = self.values[0]
            slot_index = self.view.slot_index
            dropdown_key = "shape" if section_key == "pattern" else None
            await _update_fields_message(interaction, slot_index=slot_index, section_key=section_key, dropdown_key=dropdown_key)

    class FieldNameSelect(discord.ui.Select):
        def __init__(self, current_field: str, slot_exists: bool = True):
            self.current_field = current_field
            self.slot_exists = slot_exists
            field_map = _load_field_map()
            field_names = sorted(field_map.keys()) or [current_field]
            if current_field not in field_names:
                field_names.insert(0, current_field)
            options = [
                discord.SelectOption(label=name.title(), value=name, default=(name == current_field))
                for name in field_names[:25]
            ]
            super().__init__(placeholder="Set field", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            slot_index = self.view.slot_index
            if _field_picker_is_noop(slot_index, self.slot_exists, self.values[0], self.current_field):
                success, message = True, f"Gather {slot_index + 1} is already {self.values[0].title()}."
            else:
                # A stale picker is refused by the expected-field check and the message refreshes from live settings.
                success, message = _set_gather_slot_field(
                    slot_index,
                    self.values[0],
                    current=self.current_field,
                    allow_extend=not self.slot_exists,
                )
                if success:
                    _refresh_app()
            await _update_fields_message(interaction, slot_index=slot_index, section_key=self.view.section_key, status_message=message, dropdown_key=self.view.dropdown_key)

    class FieldReturnSelect(discord.ui.Select):
        def __init__(self, current_return: str):
            normalized = _normalize_return_value(current_return)
            options = [
                discord.SelectOption(label=label, value=value, default=(value == normalized))
                for value, label in RETURN_OPTIONS
            ]
            super().__init__(placeholder="Return method", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            success, message = _save_slot_field_setting(self.view.slot_index, "return", self.values[0], expected_field=self.view.field_name)
            await _update_fields_message(interaction, slot_index=self.view.slot_index, section_key=self.view.section_key, status_message=(message if success else "Failed to update return method."), dropdown_key=self.view.dropdown_key)

    class FieldStartLocationSelect(discord.ui.Select):
        def __init__(self, current_location: str):
            normalized = _normalize_start_location(current_location)
            options = [
                discord.SelectOption(label=label, value=value, default=(value == normalized))
                for value, label in START_LOCATION_OPTIONS
            ]
            super().__init__(placeholder="Start location", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            success, message = _save_slot_field_setting(self.view.slot_index, "start_location", self.values[0], expected_field=self.view.field_name)
            await _update_fields_message(interaction, slot_index=self.view.slot_index, section_key=self.view.section_key, status_message=(message if success else "Failed to update start location."), dropdown_key=self.view.dropdown_key)

    class FieldDistanceSelect(discord.ui.Select):
        def __init__(self, current_distance):
            current = str(int(float(current_distance))) if str(current_distance).replace('.', '', 1).isdigit() else str(current_distance)
            options = [
                discord.SelectOption(label=str(v), value=str(v), default=(str(v) == current))
                for v in range(1, 11)
            ]
            super().__init__(placeholder="Start distance", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            success, message = _save_slot_field_setting(self.view.slot_index, "distance", int(self.values[0]), expected_field=self.view.field_name)
            await _update_fields_message(interaction, slot_index=self.view.slot_index, section_key=self.view.section_key, status_message=(message if success else "Failed to update start distance."), dropdown_key=self.view.dropdown_key)

    class RefreshFieldsButton(discord.ui.Button):
        def __init__(self, slot_index: int, section_key: str):
            self.slot_index = slot_index
            self.section_key = section_key
            super().__init__(label="Refresh", style=discord.ButtonStyle.secondary)

        async def callback(self, interaction: discord.Interaction):
            await _update_fields_message(interaction, self.slot_index, self.section_key, status_message="Refreshed fields settings.")

    class BasicFieldModal(discord.ui.Modal, title="Edit Basic Field Settings"):
        def __init__(self, slot_index: int, section_key: str, field_name: str, task_enabled: bool, shift_lock: bool, drift: bool, source_channel_id: Optional[int] = None, source_message_id: Optional[int] = None, slot_exists: bool = True):
            super().__init__()
            self.slot_index = slot_index
            self.section_key = section_key
            self.source_channel_id = source_channel_id
            self.source_message_id = source_message_id
            self.slot_exists = slot_exists
            self.field_name = str(field_name).strip().lower()
            self.field_name_input = discord.ui.TextInput(label="Field Name", default=field_name, required=True, max_length=32)
            self.task_enabled_input = discord.ui.TextInput(label="Enable Task (true/false)", default=str(task_enabled), required=True, max_length=8)
            self.shift_lock_input = discord.ui.TextInput(label="Shift Lock (true/false)", default=str(shift_lock), required=True, max_length=8)
            self.drift_input = discord.ui.TextInput(label="Drift Compensation (true/false)", default=str(drift), required=True, max_length=8)
            self.add_item(self.field_name_input)
            self.add_item(self.task_enabled_input)
            self.add_item(self.shift_lock_input)
            self.add_item(self.drift_input)

        async def on_submit(self, interaction: discord.Interaction):
            field_map = _load_field_map()
            requested_field = str(self.field_name_input.value).strip().lower()

            if requested_field not in field_map:
                await interaction.response.send_message(f"Unknown field '{requested_field}'.", ephemeral=True)
                return

            task_enabled_value, task_enabled_error = _parse_required_bool(self.task_enabled_input.value, "Enable Task")
            shift_lock_value, shift_lock_error = _parse_required_bool(self.shift_lock_input.value, "Shift Lock")
            drift_value, drift_error = _parse_required_bool(self.drift_input.value, "Drift Compensation")

            validation_errors = [e for e in [task_enabled_error, shift_lock_error, drift_error] if e]
            if validation_errors:
                await interaction.response.send_message("\n".join(validation_errors), ephemeral=True)
                return

            try:
                live_settings = settingsManager.loadSettings()
            except (OSError, ValueError, settingsManager.MacroProfileError):
                await interaction.response.send_message("Failed to load current field settings.", ephemeral=True)
                return
            raw_fields = list(live_settings.get("fields") or [])
            if (self.slot_exists and self.slot_index >= len(raw_fields)) or (
                self.slot_index < len(raw_fields) and raw_fields[self.slot_index] != self.field_name
            ):
                await interaction.response.send_message(
                    f"Gather {self.slot_index + 1} is no longer {self.field_name.title()}. Please reopen the form.",
                    ephemeral=True,
                )
                return

            field_changed = requested_field != self.field_name
            initial_shift_lock, _ = _parse_required_bool(self.shift_lock_input.default, "Shift Lock")
            initial_drift, _ = _parse_required_bool(self.drift_input.default, "Drift Compensation")
            shift_lock_changed = shift_lock_value != initial_shift_lock
            drift_changed = drift_value != initial_drift

            # When the slot moves to a new field, an untouched input still
            # contains the old field's value; do not overwrite the new field.
            shift_lock_arg = None if (field_changed and not shift_lock_changed) else bool(shift_lock_value)
            drift_arg = None if (field_changed and not drift_changed) else bool(drift_value)
            save_failed = False
            try:
                settingsManager.saveBasicGatherSlot(
                    self.slot_index,
                    self.field_name,
                    requested_field,
                    bool(task_enabled_value),
                    shift_lock=shift_lock_arg,
                    field_drift_compensation=drift_arg,
                    allow_extend=not self.slot_exists,
                )
                clear_settings_cache()
                _refresh_app()
            except (OSError, ValueError, settingsManager.MacroProfileError):
                clear_settings_cache()
                save_failed = True

            preserved_flags = []
            if field_changed:
                if not shift_lock_changed:
                    preserved_flags.append("Shift Lock")
                if not drift_changed:
                    preserved_flags.append("Drift Compensation")
            if save_failed:
                status_message = "Some basic settings failed to update."
            elif preserved_flags:
                status_message = (
                    f"Updated basic settings. Kept {requested_field.title()}'s existing "
                    + " and ".join(preserved_flags) + "."
                )
            else:
                status_message = "Updated basic settings."
            await _update_fields_message(
                interaction,
                slot_index=self.slot_index,
                section_key=self.section_key,
                status_message=status_message,
                source_channel_id=self.source_channel_id,
                source_message_id=self.source_message_id,
            )

    class PatternFlagsModal(discord.ui.Modal, title="Edit Pattern Flags"):
        def __init__(self, slot_index: int, section_key: str, field_data: Dict, field_name: str, slot_exists: bool, source_channel_id: Optional[int] = None, source_message_id: Optional[int] = None):
            super().__init__()
            self.slot_index = slot_index
            self.section_key = section_key
            self.field_name = field_name
            self.slot_exists = slot_exists
            self.source_channel_id = source_channel_id
            self.source_message_id = source_message_id
            self.invert_lr_input = discord.ui.TextInput(label="Invert L/R (true/false)", default=str(bool(field_data.get("invert_lr", False))), required=True, max_length=8)
            self.invert_fb_input = discord.ui.TextInput(label="Invert F/B (true/false)", default=str(bool(field_data.get("invert_fb", False))), required=True, max_length=8)
            self.add_item(self.invert_lr_input)
            self.add_item(self.invert_fb_input)

        async def on_submit(self, interaction: discord.Interaction):
            invert_lr_value, invert_lr_error = _parse_required_bool(self.invert_lr_input.value, "Invert L/R")
            invert_fb_value, invert_fb_error = _parse_required_bool(self.invert_fb_input.value, "Invert F/B")
            validation_errors = [e for e in [invert_lr_error, invert_fb_error] if e]
            if validation_errors:
                await interaction.response.send_message("\n".join(validation_errors), ephemeral=True)
                return

            stale_message = _stale_slot_field_message(self.slot_index, self.field_name, self.slot_exists)
            if stale_message:
                await interaction.response.send_message(stale_message, ephemeral=True)
                return

            results = [
                _save_slot_field_setting(self.slot_index, "invert_lr", bool(invert_lr_value), expected_field=self.field_name),
                _save_slot_field_setting(self.slot_index, "invert_fb", bool(invert_fb_value), expected_field=self.field_name),
            ]
            status_message = "Updated pattern flags." if all(success for success, _ in results) else "Some pattern flags failed to update."
            await _update_fields_message(
                interaction,
                slot_index=self.slot_index,
                section_key=self.section_key,
                status_message=status_message,
                dropdown_key="shape",
                source_channel_id=self.source_channel_id,
                source_message_id=self.source_message_id,
            )

    class UntilFieldModal(discord.ui.Modal, title="Edit Gather Until Settings"):
        def __init__(self, slot_index: int, section_key: str, field_data: Dict, field_name: str, slot_exists: bool, source_channel_id: Optional[int] = None, source_message_id: Optional[int] = None):
            super().__init__()
            self.slot_index = slot_index
            self.section_key = section_key
            self.field_name = field_name
            self.slot_exists = slot_exists
            self.source_channel_id = source_channel_id
            self.source_message_id = source_message_id
            self.mins_input = discord.ui.TextInput(label="Mins", default=str(field_data.get("mins", 8)), required=True, max_length=4)
            self.backpack_input = discord.ui.TextInput(label="Backpack %", default=str(field_data.get("backpack", 95)), required=True, max_length=4)
            self.whirl_fallback_input = discord.ui.TextInput(label="Whirligig Fallback (true/false)", default=str(bool(field_data.get("use_whirlwig_fallback", False))), required=True, max_length=8)
            self.add_item(self.mins_input)
            self.add_item(self.backpack_input)
            self.add_item(self.whirl_fallback_input)

        async def on_submit(self, interaction: discord.Interaction):
            mins_value, mins_error = _parse_required_float(self.mins_input.value, "Mins", min_value=0)
            backpack_value, backpack_error = _parse_required_int(self.backpack_input.value, "Backpack %", min_value=1, max_value=100)
            whirl_fallback_value, whirl_fallback_error = _parse_required_bool(self.whirl_fallback_input.value, "Whirligig Fallback")
            validation_errors = [e for e in [mins_error, backpack_error, whirl_fallback_error] if e]
            if validation_errors:
                await interaction.response.send_message("\n".join(validation_errors), ephemeral=True)
                return

            # The GUI stores mins as a float; keep fractional values instead of truncating them.
            mins_setting = int(mins_value) if mins_value.is_integer() else mins_value
            stale_message = _stale_slot_field_message(self.slot_index, self.field_name, self.slot_exists)
            if stale_message:
                await interaction.response.send_message(stale_message, ephemeral=True)
                return

            results = [
                _save_slot_field_setting(self.slot_index, "mins", mins_setting, expected_field=self.field_name),
                _save_slot_field_setting(self.slot_index, "backpack", int(backpack_value), expected_field=self.field_name),
                _save_slot_field_setting(self.slot_index, "use_whirlwig_fallback", bool(whirl_fallback_value), expected_field=self.field_name),
            ]
            status_message = "Updated gather-until settings." if all(success for success, _ in results) else "Some gather-until settings failed to update."
            await _update_fields_message(
                interaction,
                slot_index=self.slot_index,
                section_key=self.section_key,
                status_message=status_message,
                source_channel_id=self.source_channel_id,
                source_message_id=self.source_message_id,
            )

    class GooFieldModal(discord.ui.Modal, title="Edit Goo Settings"):
        def __init__(self, slot_index: int, section_key: str, field_data: Dict, field_name: str, slot_exists: bool, source_channel_id: Optional[int] = None, source_message_id: Optional[int] = None):
            super().__init__()
            self.slot_index = slot_index
            self.section_key = section_key
            self.field_name = field_name
            self.slot_exists = slot_exists
            self.source_channel_id = source_channel_id
            self.source_message_id = source_message_id
            self.goo_input = discord.ui.TextInput(label="Use Goo (true/false)", default=str(bool(field_data.get("goo", False))), required=True, max_length=8)
            self.interval_input = discord.ui.TextInput(label="Goo Interval Seconds", default=str(field_data.get("goo_interval", 3)), required=True, max_length=4)
            self.add_item(self.goo_input)
            self.add_item(self.interval_input)

        async def on_submit(self, interaction: discord.Interaction):
            goo_value, goo_error = _parse_required_bool(self.goo_input.value, "Use Goo")
            interval_value, interval_error = _parse_required_int(self.interval_input.value, "Goo Interval Seconds", min_value=3)

            validation_errors = [e for e in [goo_error, interval_error] if e]
            if validation_errors:
                await interaction.response.send_message("\n".join(validation_errors), ephemeral=True)
                return

            stale_message = _stale_slot_field_message(self.slot_index, self.field_name, self.slot_exists)
            if stale_message:
                await interaction.response.send_message(stale_message, ephemeral=True)
                return

            results = [
                _save_slot_field_setting(self.slot_index, "goo", bool(goo_value), expected_field=self.field_name),
                _save_slot_field_setting(self.slot_index, "goo_interval", int(interval_value), expected_field=self.field_name),
            ]
            status_message = "Updated goo settings." if all(success for success, _ in results) else "Some goo settings failed to update."
            await _update_fields_message(
                interaction,
                slot_index=self.slot_index,
                section_key=self.section_key,
                status_message=status_message,
                source_channel_id=self.source_channel_id,
                source_message_id=self.source_message_id,
            )

    class PatternDropdownSettingSelect(discord.ui.Select):
        def __init__(self, current_key: str):
            options = [
                discord.SelectOption(label="Shape", value="shape", default=(current_key == "shape")),
                discord.SelectOption(label="Shape (more)", value="shape_more", default=(current_key == "shape_more")),
                discord.SelectOption(label="Size", value="size", default=(current_key == "size")),
                discord.SelectOption(label="Width", value="width", default=(current_key == "width")),
                discord.SelectOption(label="Turn", value="turn", default=(current_key == "turn")),
                discord.SelectOption(label="Turn Times", value="turn_times", default=(current_key == "turn_times")),
            ]
            super().__init__(placeholder="Pattern dropdown setting", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            setting_key = self.values[0]
            await _update_fields_message(
                interaction,
                slot_index=self.view.slot_index,
                section_key=self.view.section_key,
                dropdown_key=setting_key,
            )

    class PatternDropdownValueSelect(discord.ui.Select):
        def __init__(self, setting_key: str, field_data: Dict):
            current_value = str(field_data.get(setting_key, ""))
            if setting_key in {"shape", "shape_more"}:
                # Discord selects hold 25 options, so shapes beyond 25 live under "Shape (more)".
                current_value = str(field_data.get("shape", ""))
                patterns = settingsManager.getAvailablePatterns()
                values = (patterns[25:50] if setting_key == "shape_more" else patterns[:25]) or ["e_lol"]
                options = [discord.SelectOption(label=v, value=v, default=(v == current_value)) for v in values]
            elif setting_key == "size":
                options = [
                    discord.SelectOption(label=s.upper(), value=s, default=(s == current_value.lower()))
                    for s in ["xs", "s", "m", "l", "xl"]
                ]
            elif setting_key == "width":
                options = [
                    discord.SelectOption(label=str(v), value=str(v), default=(str(v) == current_value))
                    for v in range(1, 9)
                ]
            elif setting_key == "turn":
                turn_value = current_value.lower() if current_value else "none"
                options = [
                    discord.SelectOption(label="None", value="none", default=(turn_value == "none")),
                    discord.SelectOption(label="Left", value="left", default=(turn_value == "left")),
                    discord.SelectOption(label="Right", value="right", default=(turn_value == "right")),
                ]
            else:
                options = [
                    discord.SelectOption(label=str(v), value=str(v), default=(str(v) == current_value))
                    for v in [1, 2, 3, 4]
                ]

            self.setting_key = setting_key
            super().__init__(placeholder="Pattern dropdown value", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            raw_value = self.values[0]
            save_value = raw_value
            save_key = "shape" if self.setting_key == "shape_more" else self.setting_key
            if save_key in {"width", "turn_times"}:
                save_value = int(raw_value)
            success, message = _save_slot_field_setting(self.view.slot_index, save_key, save_value, expected_field=self.view.field_name)
            await _update_fields_message(
                interaction,
                slot_index=self.view.slot_index,
                section_key=self.view.section_key,
                status_message=(message if success else f"Failed to update {save_key}."),
                dropdown_key=self.setting_key,
            )

    class EditBasicFormButton(discord.ui.Button):
        def __init__(self, slot_index: int, section_key: str):
            self.slot_index = slot_index
            self.section_key = section_key
            super().__init__(label="Edit Basic Form", style=discord.ButtonStyle.primary)

        async def callback(self, interaction: discord.Interaction):
            settings = get_cached_settings()
            fields, fields_enabled = _get_field_slots(settings)
            field_name = fields[self.slot_index]
            field_data = _load_slot_field_data(self.slot_index, field_name)
            slot_exists = self.slot_index < len(settings.get("fields") or [])
            await interaction.response.send_modal(
                BasicFieldModal(
                    slot_index=self.slot_index,
                    section_key=self.section_key,
                    field_name=field_name,
                    task_enabled=fields_enabled[self.slot_index],
                    shift_lock=bool(field_data.get("shift_lock", False)),
                    drift=bool(field_data.get("field_drift_compensation", False)),
                    source_channel_id=interaction.channel_id,
                    source_message_id=(interaction.message.id if interaction.message else None),
                    slot_exists=slot_exists,
                )
            )

    class EditFormButton(discord.ui.Button):
        def __init__(self, label: str, modal_class, slot_index: int, section_key: str):
            self.modal_class = modal_class
            self.slot_index = slot_index
            self.section_key = section_key
            super().__init__(label=label, style=discord.ButtonStyle.primary)

        async def callback(self, interaction: discord.Interaction):
            settings = get_cached_settings()
            fields, _ = _get_field_slots(settings)
            field_name = fields[self.slot_index]
            field_data = _load_slot_field_data(self.slot_index, field_name)
            slot_exists = self.slot_index < len(settings.get("fields") or [])
            await interaction.response.send_modal(
                self.modal_class(
                    self.slot_index,
                    self.section_key,
                    field_data,
                    field_name,
                    slot_exists,
                    source_channel_id=interaction.channel_id,
                    source_message_id=(interaction.message.id if interaction.message else None),
                )
            )

    class FieldsPanelView(SettingsBaseView):
        def __init__(self, slot_index: int, section_key: str, requester_id: Optional[int], dropdown_key: Optional[str] = None):
            super().__init__(requester_id=requester_id)
            self.slot_index = slot_index
            self.section_key = section_key
            self.dropdown_key = dropdown_key

            settings = get_cached_settings()
            fields, _ = _get_field_slots(settings)
            field_name = fields[slot_index]
            self.field_name = field_name  # what the panel shows; a save is refused if the slot has moved on
            field_data = _load_slot_field_data(slot_index, field_name)

            self.add_item(FieldsSlotSelect(current_slot=slot_index))
            self.add_item(FieldsSectionSelect(current_section=section_key))

            if section_key == "basic":
                self.add_item(FieldNameSelect(current_field=field_name, slot_exists=slot_index < len(settings.get("fields") or [])))
                self.add_item(EditBasicFormButton(slot_index=slot_index, section_key=section_key))
            elif section_key == "pattern":
                current_pattern_key = dropdown_key or "shape"
                self.add_item(PatternDropdownSettingSelect(current_key=current_pattern_key))
                self.add_item(PatternDropdownValueSelect(setting_key=current_pattern_key, field_data=field_data))
                self.add_item(EditFormButton("Edit Pattern Form", PatternFlagsModal, slot_index, section_key))
            elif section_key == "until":
                self.add_item(FieldReturnSelect(current_return=str(field_data.get("return", "walk"))))
                self.add_item(EditFormButton("Edit Until Form", UntilFieldModal, slot_index, section_key))
            elif section_key == "goo":
                self.add_item(EditFormButton("Edit Goo Form", GooFieldModal, slot_index, section_key))
            elif section_key == "start":
                self.add_item(FieldStartLocationSelect(current_location=str(field_data.get("start_location", "center"))))
                self.add_item(FieldDistanceSelect(current_distance=field_data.get("distance", 1)))

            self.add_item(RefreshFieldsButton(slot_index=slot_index, section_key=section_key))
            self.add_item(BackButton())

    class MacroModeSelect(discord.ui.Select):
        def __init__(self, settings: Dict):
            current = settings.get("macro_mode", "normal")
            options = []
            for value, label in MACRO_MODE_OPTIONS:
                options.append(discord.SelectOption(label=label, value=value, default=(value == current)))
            super().__init__(placeholder="Select macro mode", min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            mode = self.values[0]
            success, message = update_setting("macro_mode", mode)
            if success and updateGUI is not None:
                updateGUI.value = 1
            status_message = message if success else "Failed to update macro mode."
            await _update_category_message(interaction, "macro_mode", status_message=status_message)

    class ToggleSettingsSelect(discord.ui.Select):
        def __init__(self, settings: Dict, setting_items: List[Tuple[str, str]], placeholder: str):
            options = []
            for key, label in setting_items:
                is_enabled = settings.get(key, False)
                options.append(discord.SelectOption(label=label, value=key, default=is_enabled))
            super().__init__(
                placeholder=placeholder,
                min_values=0,
                max_values=len(options),
                options=options,
            )
            self.setting_items = setting_items

        async def callback(self, interaction: discord.Interaction):
            selected = set(self.values)
            settings = get_cached_settings()
            changes = {key: key in selected for key, _ in self.setting_items if bool(settings.get(key, False)) != (key in selected)}
            ok = await _save_toggles(changes)
            status_message = "Updated settings." if ok else "Failed to update settings."
            await _update_category_message(interaction, self.view.category_key, status_message=status_message)

    class UtilityToggleSelect(discord.ui.Select):
        def __init__(self, settings: Dict):
            options = []
            for task_id, label in UTILITY_TASK_SETTINGS:
                options.append(
                    discord.SelectOption(
                        label=label,
                        value=task_id,
                        default=_is_task_toggle_enabled(task_id, settings),
                    )
                )
            super().__init__(placeholder="Select enabled utility tasks", min_values=0, max_values=len(options), options=options)

        async def callback(self, interaction: discord.Interaction):
            selected = set(self.values)
            settings = dict(get_cached_settings())
            changes = {}
            for task_id, _ in UTILITY_TASK_SETTINGS:
                enabled = task_id in selected
                change = _task_toggle_change(task_id, enabled, settings)
                if change and _is_task_toggle_enabled(task_id, settings) != enabled:
                    changes.update(change)
                    settings.update(change)
            ok = await _save_toggles(changes)
            status_message = "Updated utility settings." if ok else "Failed to update utility settings."
            await _update_category_message(interaction, "utility", status_message=status_message)

    class HiveSelect(discord.ui.Select):
        def __init__(self, settings: Dict, setting_key: str, placeholder: str, failure_message: str):
            self.setting_key = setting_key
            self.failure_message = failure_message
            current = settings.get(setting_key, 1)
            options = []
            for slot in range(1, 7):
                options.append(discord.SelectOption(label=str(slot), value=str(slot), default=(slot == current)))
            super().__init__(placeholder=placeholder, min_values=1, max_values=1, options=options)

        async def callback(self, interaction: discord.Interaction):
            slot = int(self.values[0])
            success, message = update_setting(self.setting_key, slot)
            if success and updateGUI is not None:
                updateGUI.value = 1
            status_message = message if success else self.failure_message
            await _update_category_message(interaction, "hive_slot", status_message=status_message)

    class SettingsHomeView(SettingsBaseView):
        def __init__(self, requester_id: Optional[int]):
            super().__init__(requester_id=requester_id)
            self.add_item(CategorySelect())

    class SettingsCategoryView(SettingsBaseView):
        def __init__(self, category_key: str, requester_id: Optional[int]):
            super().__init__(requester_id=requester_id)
            self.category_key = category_key
            settings = get_cached_settings()

            if category_key == "fields":
                self.add_item(OpenFieldsPanelButton())
            elif category_key == "macro_mode":
                self.add_item(MacroModeSelect(settings))
            elif category_key == "quests":
                self.add_item(ToggleSettingsSelect(settings, QUEST_SETTINGS, "Select enabled quests"))
            elif category_key == "collectibles":
                self.add_item(ToggleSettingsSelect(settings, COLLECTIBLE_SETTINGS, "Select enabled collectibles"))
            elif category_key == "beesmas":
                self.add_item(ToggleSettingsSelect(settings, BEESMAS_SETTINGS, "Select enabled Beesmas tasks"))
            elif category_key == "mobs":
                self.add_item(ToggleSettingsSelect(settings, MOB_SETTINGS, "Select enabled mobs"))
            elif category_key == "badges":
                self.add_item(ToggleSettingsSelect(settings, BADGE_SETTINGS, "Select enabled badges"))
            elif category_key == "utility":
                self.add_item(UtilityToggleSelect(settings))
            elif category_key == "hive_slot":
                # With Always Rejoin off the macro never claims a hive at startup, so set the owned slot instead of a preferred one
                if settings.get("always_rejoin", True):
                    # hive_number is the slot the macro has claimed; this picks the one it should claim
                    self.add_item(HiveSelect(settings, "preferred_hive_slot", "Select preferred hive slot", "Failed to update hive slot."))
                else:
                    # this is the slot the macro walks from
                    self.add_item(HiveSelect(settings, "hive_number", "Select the hive slot you own", "Failed to update the hive slot."))

            self.add_item(RefreshButton(category_key))
            self.add_item(BackButton())

    @bot.tree.command(name = "ping", description = "Check if the bot is online")
    @requires_discord_permission("public_info")
    async def ping(interaction: discord.Interaction):
        await interaction.response.send_message("Pong!")
    
    async def _screenshot_file():
        def _screenshot():
            from modules.screen.screenshot import screenshotRobloxWindow
            return screenshotRobloxWindow()

        img = await asyncio.get_running_loop().run_in_executor(None, _screenshot)
        imageBinary = io.BytesIO()
        # JPEG encodes a full-size capture in milliseconds where PNG took seconds here.
        def _encode():
            (img if img.mode == "RGB" else img.convert("RGB")).save(imageBinary, "JPEG", quality=90)
        await asyncio.get_running_loop().run_in_executor(None, _encode)
        imageBinary.seek(0)
        return discord.File(fp=imageBinary, filename="screenshot.jpg")

    @bot.tree.command(name = "screenshot", description = "Send a screenshot of your screen")
    @requires_discord_permission("observation")
    async def screenshot(interaction: discord.Interaction):
        await interaction.response.defer()
        await interaction.followup.send(file=await _screenshot_file())

    @bot.tree.command(name="players", description="Send a picture of the player list in your server")
    @requires_discord_permission("observation")
    async def players(interaction: discord.Interaction):
        """Running macro: queue it, the macro posts it at a safe point. Stopped or paused: capture here."""
        busy = "Macro is starting, stopping or reconnecting. Try again in a moment."
        if run.value not in (2, 3, 6):
            await interaction.response.send_message(busy)
            return
        await interaction.response.defer()
        try:
            from modules.misc import appManager
            loop = asyncio.get_running_loop()
            if not await loop.run_in_executor(None, appManager.isAppOpen, "roblox"):
                await interaction.followup.send("❌ Roblox isn't open, so there is no player list to show.")
                return
            state = run.value  # it can change while the two calls above wait
            if state not in (2, 3, 6):
                await interaction.followup.send(busy)
                return
            if state == 2:
                player_list_queue.put(interaction.channel_id)
                await interaction.followup.send("The macro will post the player list here once it is between tasks or gather patterns. This can take a few minutes.")
                return
            status = "stopped" if state == 3 else "paused"
            def toolRunning():
                return bool(getattr(remote_state, "toolRunning", False))
            if toolRunning():
                await interaction.followup.send("❌ A tool is running, and opening Roblox's menu would send its clicks there. Try again once the tool has stopped.")
                return
            from modules.screen import virtual_display
            # Only the macro process knows when its keys may go to the virtual display
            if virtual_display.active():
                await interaction.followup.send(f"❌ Macro is {status}. With the virtual display on, the player list can only be sent while the macro is running.")
                return
            from modules.submacros.player_list import capturePlayerList
            message, images = await loop.run_in_executor(None, capturePlayerList, lambda: run.value == state and not toolRunning())
            if not images:
                await interaction.followup.send(f"❌ Macro was {status}. {message}")
                return
            files = []
            for number, image in enumerate(images, 1):
                imageBinary = io.BytesIO()
                await loop.run_in_executor(None, lambda: image.convert("RGB").save(imageBinary, "JPEG", quality=90))
                imageBinary.seek(0)
                files.append(discord.File(fp=imageBinary, filename=f"players{number}.jpg"))
            await interaction.followup.send(f"Macro is {status}. {message}", files=files)
        except Exception as e:
            await interaction.followup.send(f"❌ Error getting the player list: {str(e)}")

    async def start_macro(interaction, reply, finish=None):
        """/start's work, which the Start again and panel buttons do as well. `reply` sends its first answer,
        and `finish` its last one when that should not replace the whole message."""
        if run.value != 3:
            await reply("Macro is not fully stopped yet")
            return
        if bee_command is not None and bee_command.value.startswith("stopping:"):
            await reply(
                "The macro did not start: Auto Gifted Basic Bee is still stopping. Try again in a moment."
            )
            return
        prompt_id = open_bee_prompt_id()
        if prompt_id is not None:
            how = f"{legacyCommands.PREFIX}bee keep {prompt_id} or {legacyCommands.PREFIX}bee reroll {prompt_id}" if prefixMode else "Keep the bee or Reroll"
            await reply(
                f"The macro did not start: Auto Gifted Basic Bee is waiting for an answer in Discord ({how})."
            )
            return
        requestedAt = time.time()
        run.value = 1
        await reply("Starting Macro")
        # The app takes the request on its next pass and can still refuse it, so the reply
        # follows the outcome rather than leaving "Starting Macro" as the last word.
        deadline = time.monotonic() + START_OUTCOME_SECONDS
        while True:
            if run.value == 2:
                outcome = "The macro is running."
                break
            if run.value == 3:
                # Only a reason recorded since this request explains this refusal
                outcome = "The macro did not start: " + (last_stop(remote_state, requestedAt)[0] or "Stopped")[:REASON_FIELD_LIMIT]
                break
            if time.monotonic() >= deadline:
                outcome = f"The macro is still starting. Check what it is waiting for with {legacyCommands.PREFIX if prefixMode else '/'}status."
                break
            await asyncio.sleep(START_OUTCOME_POLL)
        if finish is not None:
            await finish(outcome)
        elif prefixMode:
            # A prefix command's reply is an ordinary message it cannot edit
            await interaction.followup.send(outcome)
        else:
            await interaction.edit_original_response(embed=_build_response_embed(outcome))

    class StopAlertButton(discord.ui.Button):
        def __init__(self, action, label, style):
            super().__init__(label=label, style=style)
            self.action = action

        async def callback(self, interaction: discord.Interaction):
            if self.view.answered:
                await interaction.response.send_message("The buttons under this alert were already used.", ephemeral=True)
                return
            if not _user_can_use_permission_category(interaction, "macro_control"):
                await _send_permission_denied(interaction, "macro_control")
                return
            # before the first await, so a second press arriving meanwhile is refused above
            self.view.answered = True
            if self.action == "start":
                await start_macro(interaction, lambda text: interaction.response.edit_message(content=text, view=None))
            else:
                await interaction.response.edit_message(view=None)

    class StopAlertView(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=STOP_ALERT_BUTTON_SECONDS)
            self.answered = False
            self.message = None  # the posted alert, set once it is sent
            self.add_item(StopAlertButton("start", "Start again", discord.ButtonStyle.success))
            self.add_item(StopAlertButton("dismiss", "Dismiss", discord.ButtonStyle.secondary))

        async def on_timeout(self):
            if self.message is None:
                return
            try:
                await self.message.edit(view=None)
            except discord.HTTPException as e:  # the alert was deleted, or Discord refused the edit
                terminal.warn(f"Could not take the buttons off an old stop alert: {e}")

    @bot.tree.command(name = "start", description = "Start")
    @requires_discord_permission("macro_control")
    async def start(interaction: discord.Interaction):
        await start_macro(interaction, interaction.response.send_message)

    @bot.tree.command(name = "stop", description = "Stop the macro")
    @requires_discord_permission("macro_control")
    async def stop(interaction: discord.Interaction):
        if run.value == 3:
            # A refused start leaves a requested hop for the next one, and it lives in the app process
            # where every other Stop clears it. The app loop owns it, so ask it to do the same.
            standby_command_queue.put({"action": "cancel_hops"})
            # Marking the question itself stops only the bee tool, and no later answer is accepted.
            prompt_id = open_bee_prompt_id()
            if prompt_id is not None and bee_command.move(prompt_id, ("waiting", "sent"), "stopping"):
                await interaction.response.send_message(
                    "Macro is already stopped. Stopping Auto Gifted Basic Bee and keeping the bee."
                )
                return
            await interaction.response.send_message("Macro is already stopped")
            return
        run.value = 0
        await interaction.response.send_message("Stopping Macro")

    @bot.tree.command(name="standby", description="Stop the macro, quit Roblox, and keep the Mac awake")
    @app_commands.describe(duration="Optional: 30m, 2h, 1h 30m; omit to run until disabled")
    @requires_discord_permission("macro_control")
    async def standby(interaction: discord.Interaction, duration: Optional[str] = None):
        if bool(getattr(standby_state, "active", False)):
            standby_command_queue.put({"action": "disable"})
            await interaction.response.send_message("Disabling Macro Standby. The macro will remain stopped.")
            return

        seconds, error = parse_standby_duration(duration)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return

        standby_command_queue.put({"action": "enable", "duration_seconds": seconds})
        await interaction.response.send_message(
            f"Entering Macro Standby for {format_standby_duration(seconds)}. "
            "The macro will stop, Roblox will quit, and this Mac will stay awake."
        )

    @bot.tree.command(name = "pause", description = "Pause the macro")
    @requires_discord_permission("macro_control")
    async def pause(interaction: discord.Interaction):
        if run.value == 6:
            await interaction.response.send_message("Macro is already paused")
            return
        if run.value in (0, 3):
            await interaction.response.send_message("Macro is not running")
            return
        # Startup gives up when the state stops being 1, so a pause here would leave no macro process to resume.
        if run.value == 1:
            await interaction.response.send_message("Macro is still starting, try again in a moment")
            return

        run.value = 6
        await interaction.response.send_message("Macro Paused")

    @bot.tree.command(name = "resume", description = "Resume the macro")
    @requires_discord_permission("macro_control")
    async def resume(interaction: discord.Interaction):
        if run.value == 2:
            await interaction.response.send_message("Macro is already running")
            return
        if run.value != 6:
            await interaction.response.send_message("Macro is not paused")
            return

        run.value = 2
        await interaction.response.send_message("Macro Resumed")

    @bot.tree.command(name = "rejoin", description = "Make the macro rejoin the game.")
    @requires_discord_permission("macro_control")
    async def rejoin(interaction: discord.Interaction):
        if run.value != 2:
            await interaction.response.send_message("Macro is not running")
            return
        run.value = 4
        await interaction.response.send_message("Macro is rejoining")

    @bot.tree.command(name="skipserver", description="Skip the private server currently being joined")
    @requires_discord_permission("macro_control")
    async def skip_server(interaction: discord.Interaction):
        if skipServer.value != -1:
            await interaction.response.send_message("The macro is not currently attempting to join a private server.")
            return
        skipServer.value = 1
        await interaction.response.send_message("Skipping the current private server. The macro will try the next backup, or a public server if none is configured.")

    @bot.tree.command(name = "reset", description = "Reset the character and return to hive")
    @requires_discord_permission("task_interrupts")
    async def reset(interaction: discord.Interaction):
        if run.value != 2:
            await interaction.response.send_message("Macro is not running")
            return
        skipTask.value = INTERRUPT_RESET
        await interaction.response.send_message("Interrupting the current task. The macro will reset, convert, and retry it.")

    @bot.tree.command(name = "reroll", description = "Interrupt the current task and reroll Auto Field Boost")
    @requires_discord_permission("task_interrupts")
    async def reroll(interaction: discord.Interaction):
        if run.value != 2:
            await interaction.response.send_message("Macro is not running")
            return
        settings = get_cached_settings()
        if not settings.get("Auto_Field_Boost", settings.get("auto_field_boost", False)):
            await interaction.response.send_message("Auto Field Boost is not enabled.")
            return
        skipTask.value = INTERRUPT_AFB_REROLL
        await interaction.response.send_message("Rerolling Auto Field Boost. The macro will reset, convert, and roll dice again.")

    @bot.tree.command(name = "skip", description = "Skip the current task and move to the next one")
    @requires_discord_permission("task_interrupts")
    async def skip(interaction: discord.Interaction):
        if run.value != 2:
            await interaction.response.send_message("Macro is not running")
            return
        skipTask.value = INTERRUPT_SKIP
        await interaction.response.send_message("Skip requested. If a task is running, the macro will reset, convert, and move to the next task.")
    
    @bot.tree.command(name = "logs", description = "Show recent macro actions (optionally specify count)")
    @requires_discord_permission("observation")
    @app_commands.describe(count="Number of recent log entries to show (1-50)")
    async def show_logs(interaction: discord.Interaction, count: int = 10):
        """Show recent actions from the macro log (limit by `count`)"""
        try:
            embed = discord.Embed(title="📋 Recent Macro Actions", color=0x00ff00)

            # Validate and clamp requested count
            try:
                count = int(count)
            except Exception:
                count = 10

            if count < 1:
                count = 1
            if count > 50:
                count = 50

            # Slice the proxy directly so only the last `count` entries cross IPC.
            recent_actions = recentLogs[-count:]
            if not recent_actions:
                await interaction.response.send_message("📝 No recent macro logs available.")
                return

            chunks = _recent_log_chunks(recent_actions)
            for index, chunk in enumerate(chunks):
                name = f"Recent Actions (Part {index + 1})" if len(chunks) > 1 else "Recent Actions"
                embed.add_field(name=name, value=chunk, inline=False)

            shown = sum(len(chunk.splitlines()) for chunk in chunks)
            embed.set_footer(text=f"Showing last {shown} actions")
            await interaction.response.send_message(embed=embed)

        except Exception as e:
            await interaction.response.send_message(f"❌ Error retrieving logs: {str(e)}")

    def _status_embed():
        status_messages = {
            0: "⏹️ Stopping",
            1: "▶️ Starting",
            2: "✅ Running",
            3: "⏹️ Stopped",
            4: "🔄 Disconnected/Rejoining",
            6: "⏸️ Paused"
        }

        is_standby = bool(getattr(standby_state, "active", False)) if standby_state is not None else False
        macro_status = "🌙 Standby" if is_standby else status_messages.get(run.value, "❓ Unknown")
        current_task = status.value if hasattr(status, 'value') and status.value else "None"

        # Color: green for running, orange for paused, red for stopped/other
        if is_standby:
            embed_color = 0x5865f2
            deadline = float(getattr(standby_state, "deadline", 0) or 0)
            until = "Until disabled" if not deadline else f"Until <t:{int(deadline)}:R>"
        elif run.value == 2:
            embed_color = 0x00ff00
            until = None
        elif run.value == 6:
            embed_color = 0xffa500
            until = None
        else:
            embed_color = 0xff0000
            until = None

        embed = discord.Embed(title="📊 Macro Status", color=embed_color)
        embed.add_field(name="State", value=macro_status, inline=True)
        task = current_task.replace('_', ' ').title()
        startedAt = int(getattr(remote_state, "startedAt", 0) or 0)
        startedTask, taskAt = getattr(remote_state, "taskStart", ("", 0))
        if startedTask == current_task and run.value == 2:  # the app notes a new task up to half a second later
            task += f"\nStarted <t:{int(taskAt)}:R>"
        embed.add_field(name="Current Task", value=task, inline=True)
        if startedAt and run.value in (2, 4, 6):
            embed.add_field(name="Session Started", value=f"<t:{startedAt}:R>", inline=True)
        if until:
            embed.add_field(name="Standby", value=until, inline=True)
        reason, stoppedAt = last_stop(remote_state)
        if reason:
            # Discord shows <t:...:R> as "5 minutes ago" in the reader's time zone
            embed.add_field(name="Last stop", value=f"{reason[:REASON_FIELD_LIMIT]}\n<t:{int(stoppedAt)}:R>", inline=False)
        else:
            embed.add_field(name="Last stop", value="Nothing recorded yet", inline=False)
        embed.add_field(name="Waiting for", value=waiting_for(remote_state, run.value) or "Nothing", inline=False)
        return embed

    @bot.tree.command(name = "status", description = "Get the current macro status")
    @requires_discord_permission("observation")
    async def get_status(interaction: discord.Interaction):
        await interaction.response.send_message(embed=_status_embed())

    def _panel_embed(said=""):
        """The status, with what the last button said above it."""
        embed = _status_embed()
        embed.title = "🎮 Macro Control Panel"
        # an older panel in the chat still shows the state it was last updated with
        embed.description = f"{said}\n".lstrip() + f"Updated <t:{int(time.time())}:R>"
        return _apply_embed_footer(embed)

    async def _command_reply(command, interaction):
        """Run a command that only answers with text, and return its answer instead of posting it."""
        said = []

        async def send_message(text, **_kwargs):
            said.append(text)

        await command.callback(SimpleNamespace(user=interaction.user, response=SimpleNamespace(send_message=send_message)))
        return said[-1]

    class PanelButton(discord.ui.Button):
        def __init__(self, action, category, label, style, row):
            # the fixed id lets a panel posted before the bot restarted keep working
            super().__init__(label=label, style=style, custom_id=f"fuzzy_panel_{action}", row=row)
            self.action = action
            self.category = category

        async def callback(self, interaction: discord.Interaction):
            if not _user_can_use_permission_category(interaction, self.category):
                await _send_permission_denied(interaction, self.category)
                return
            if self.action == "start":
                await start_macro(
                    interaction,
                    lambda text: interaction.response.edit_message(embed=_panel_embed(text), attachments=[]),
                    lambda text: interaction.edit_original_response(embed=_panel_embed(text), attachments=[]),
                )
            elif self.action == "screenshot":
                await interaction.response.defer()
                try:
                    file = await _screenshot_file()
                except Exception as e:
                    await interaction.edit_original_response(embed=_panel_embed(f"❌ Could not take a screenshot: {e}"), attachments=[])
                    return
                embed = _panel_embed()
                embed.set_image(url="attachment://screenshot.jpg")
                await interaction.edit_original_response(embed=embed, attachments=[file])
            else:
                commands_by_action = {"pause": pause, "resume": resume, "stop": stop, "skip": skip, "rejoin": rejoin}
                command = commands_by_action.get(self.action)
                said = await _command_reply(command, interaction) if command is not None else ""
                await interaction.response.edit_message(embed=_panel_embed(said), attachments=[])

    class ControlPanel(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=None)
            self.add_item(PanelButton("start", "macro_control", "Start", discord.ButtonStyle.success, 0))
            self.add_item(PanelButton("pause", "macro_control", "Pause", discord.ButtonStyle.primary, 0))
            self.add_item(PanelButton("resume", "macro_control", "Resume", discord.ButtonStyle.primary, 0))
            self.add_item(PanelButton("stop", "macro_control", "Stop", discord.ButtonStyle.danger, 0))
            self.add_item(PanelButton("skip", "task_interrupts", "Skip task", discord.ButtonStyle.secondary, 1))
            self.add_item(PanelButton("rejoin", "macro_control", "Rejoin", discord.ButtonStyle.secondary, 1))
            self.add_item(PanelButton("screenshot", "observation", "Screenshot", discord.ButtonStyle.secondary, 1))
            self.add_item(PanelButton("refresh", "observation", "Refresh", discord.ButtonStyle.secondary, 1))

    @bot.tree.command(name="panel", description="Post buttons that control the macro")
    @requires_discord_permission("macro_control")
    async def panel(interaction: discord.Interaction):
        if prefixMode:  # discord.py 1.x has no buttons at all
            named = ", ".join(f"`{legacyCommands.PREFIX}{name}`" for name in ("start", "pause", "resume", "stop", "skip", "rejoin", "screenshot"))
            await interaction.response.send_message(
                f"ℹ️ The control panel's buttons can't be used with `{legacyCommands.PREFIX}` commands. Type these instead: {named}.", embed=_status_embed())
            return
        await interaction.response.send_message(embed=_panel_embed(), view=ControlPanel())

    @bot.tree.command(name="tasklist", description="Show enabled task order with current and next task")
    @requires_discord_permission("observation")
    async def tasklist(interaction: discord.Interaction):
        try:
            settings = get_cached_settings()
            queue_order = [gather_task_id(key, settings) for key in _get_task_list_order(settings)]
            enabled_tasks = [task_id for _, task_id in _get_enabled_task_order(settings)]

            current_task_raw = status.value if hasattr(status, 'value') and status.value else ""
            current_task_id = _normalize_current_task_to_priority_task(current_task_raw, settings, queue_order)

            upcoming = [] # where the next task is in the list
            if current_task_id in enabled_tasks:
                # The status doesn't say which of a field's entries is running, so if different
                # tasks follow them, the next one isn't known.
                following = [(i + 1) % len(enabled_tasks) for i, task_id in enumerate(enabled_tasks) if task_id == current_task_id]
                if len({enabled_tasks[i] for i in following}) == 1:
                    upcoming = following
            elif enabled_tasks and str(current_task_raw).strip().lower() in ("", "none"):
                # Phase statuses (travelling/converting/rejoining/waiting) have no next task.
                upcoming = [0]
            next_task_id = enabled_tasks[upcoming[0]] if upcoming else None

            macro_mode = settings.get("macro_mode", "normal")
            mode_label = dict(MACRO_MODE_OPTIONS).get(macro_mode, macro_mode)

            if not enabled_tasks:
                embed = discord.Embed(
                    title="📋 Macro Task List",
                    description="No enabled tasks found for the current configuration.",
                    color=0xffa500,
                )
                embed.add_field(name="Macro Mode", value=mode_label, inline=True)
                embed.add_field(name="Current Task", value=current_task_raw.replace('_', ' ').title() or "None", inline=True)
                await interaction.response.send_message(embed=embed)
                return

            task_lines = []
            for i, task_id in enumerate(enabled_tasks, start=1):
                marker = ("🟢" if task_id == current_task_id else "") + ("⏭️" if i - 1 in upcoming else "") or "•"
                task_lines.append(f"{marker} {i}. {_format_task_name(task_id)}")

            embed = discord.Embed(
                title="📋 Macro Task List",
                description="\n".join(task_lines),
                color=0x00ff00,
            )
            embed.add_field(name="Macro Mode", value=mode_label, inline=True)
            embed.add_field(name="Enabled Tasks", value=str(len(enabled_tasks)), inline=True)
            embed.add_field(name="Current", value=_format_task_name(current_task_id) if current_task_id else (current_task_raw.replace('_', ' ').title() or "None"), inline=False)
            embed.add_field(name="Next", value=_format_task_name(next_task_id) if next_task_id else "Unknown" if current_task_id in enabled_tasks else "None", inline=False)
            embed.set_footer(text="Legend: 🟢 current task, ⏭️ next task")

            await interaction.response.send_message(embed=embed)
        except Exception as e:
            await interaction.response.send_message(f"❌ Error retrieving task list: {str(e)}")

    async def movable_task_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete function for the tasks /tasklist shows"""
        tasks = _get_enabled_task_order(get_cached_settings())
        ids = [task_id for _, task_id in tasks]
        # a field with entries in more than one place is told apart by its number in /tasklist
        names = [(key, _format_task_name(task_id) + (f" (number {i})" if ids.count(task_id) > 1 else ""))
                 for i, (key, task_id) in enumerate(tasks, start=1)]
        return [app_commands.Choice(name=name, value=key) for key, name in names if current.lower() in name.lower()][:25]

    @bot.tree.command(name="movetask", description="Move an enabled task to another place in the task list")
    @requires_discord_permission("configuration")
    @app_commands.describe(task="Task to move, such as kill_ladybug", position="Its new number in /tasklist")
    @app_commands.autocomplete(task=movable_task_autocomplete)
    async def move_task(interaction: discord.Interaction, task: str, position: int):
        """Move an enabled task to another place in the task list"""
        clear_settings_cache()
        settings = get_cached_settings()
        order = list(settings.get("task_priority_order", []) or [])
        tasks = {key: task_id for key, task_id in _get_enabled_task_order(settings) if key in order}
        shown = list(tasks)
        wanted = task.strip().lower().replace(": ", "_").replace(" ", "_")
        if wanted not in tasks:
            # a field's name means its first entry when none is left under the field itself
            wanted = next((key for key, task_id in tasks.items() if task_id == wanted), None)
        if wanted is None:
            await interaction.response.send_message("❌ That task is not in the task list. The tasklist command shows the enabled tasks.")
            return
        if not 1 <= position <= len(shown):
            await interaction.response.send_message(f"❌ Position must be from 1 to {len(shown)}.")
            return
        # Tasks that are off keep their places: only the slots of the enabled ones are filled again.
        slots = [i for i, key in enumerate(order) if key in tasks and key not in order[:i]]
        shown.remove(wanted)
        shown.insert(position - 1, wanted)
        for slot, key in zip(slots, shown):
            order[slot] = key
        success, _ = update_setting("task_priority_order", order)
        if success:
            _refresh_app()
        await interaction.response.send_message(
            f"✅ Moved {_format_task_name(tasks[wanted])} to number {position}" if success else "❌ Could not save the task order.")

    def _switchable_tasks(settings: Dict) -> List[Tuple[str, str, bool]]:
        """Every task with an on/off switch, as (key, name, is it on). Each entry in the gather list has its own switch."""
        fields = settings.get("fields", [])
        fields_enabled = settings.get("fields_enabled", [])
        tasks = [(key, _format_task_name(key), _is_task_toggle_enabled(key, settings))
                 for key in dict.fromkeys(_get_task_list_order(settings)) if not key.startswith(("gather_", "slot:"))]
        for i, field in enumerate(fields):
            name = _format_task_name(f"gather_{field}") + (f" (Gather Field {i + 1})" if fields.count(field) > 1 else "")
            tasks.append((f"slot:{i}", name, i < len(fields_enabled) and bool(fields_enabled[i])))
        return tasks

    def _find_switchable_tasks(text: str, tasks: List[Tuple[str, str, bool]]) -> List[Tuple[str, str, bool]]:
        """The tasks a typed name can mean. "spider" fits a mob, a badge and a field."""
        def plain(name):
            return re.sub(r"[^a-z0-9]", "", name.lower())

        wanted = plain(text)
        exact = [task for task in tasks if wanted in (plain(task[0]), plain(task[1]))]
        if exact or not wanted:
            return exact
        found = []
        for task in tasks:
            name = task[1].partition(" (")[0]
            if wanted in (plain(name), plain(name.partition(": ")[2])):
                found.append(task)
        return found

    async def _switch_task(interaction: discord.Interaction, text: str, enabled: bool):
        clear_settings_cache()
        settings = get_cached_settings()
        found = _find_switchable_tasks(text, _switchable_tasks(settings))
        if not found:
            await interaction.response.send_message(
                f"❌ There is no task called \"{text[:100]}\". A field has to be in the gather list first.")
            return
        if len(found) > 1:
            names = ", ".join(f"`{name}`" for _, name, _ in found)
            await interaction.response.send_message(f"❌ \"{text[:100]}\" fits more than one task. Use one of: {names}")
            return
        key, name, is_on = found[0]
        state = "on" if enabled else "off"
        if is_on == enabled:
            await interaction.response.send_message(f"{name} is already {state}.")
            return
        if key.startswith("slot:"):
            index = int(key[5:])

            def changes(current):
                switches = list(current.get("fields_enabled", []))
                switches += [False] * (index + 1 - len(switches))
                switches[index] = enabled
                return {"fields_enabled": switches}
        else:
            changes = _task_toggle_change(key, enabled, settings)
        saved = await _save_toggles(changes)
        await interaction.response.send_message(f"✅ Turned {state} {name}" if saved else f"❌ Could not turn {state} {name}.")

    def _suggest_switchable_tasks(current: str, is_on: bool) -> List[app_commands.Choice]:
        return [app_commands.Choice(name=name, value=key) for key, name, on in _switchable_tasks(get_cached_settings())
                if on == is_on and current.lower() in name.lower()][:25]

    async def enable_task_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Suggest the tasks that are off"""
        return _suggest_switchable_tasks(current, False)

    async def disable_task_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Suggest the tasks that are on"""
        return _suggest_switchable_tasks(current, True)

    @bot.tree.command(name="enabletask", description="Turn on a task")
    @requires_discord_permission("configuration")
    @app_commands.describe(task="Task to turn on, such as Wealth Clock or Ladybug")
    @app_commands.autocomplete(task=enable_task_autocomplete)
    async def enable_task(interaction: discord.Interaction, task: str):
        await _switch_task(interaction, task, True)

    @bot.tree.command(name="disabletask", description="Turn off a task")
    @requires_discord_permission("configuration")
    @app_commands.describe(task="Task to turn off, such as Wealth Clock or Ladybug")
    @app_commands.autocomplete(task=disable_task_autocomplete)
    async def disable_task(interaction: discord.Interaction, task: str):
        await _switch_task(interaction, task, False)

    @bot.tree.command(name="nectar", description="Show current nectar percentages")
    @requires_discord_permission("observation")
    async def show_nectar(interaction: discord.Interaction):
        await interaction.response.defer()

        # screen reads and OCR block, so they run off the event loop
        def read_nectar():
            from modules.screen.robloxWindow import RobloxWindowBounds
            from modules.reports.buffs import BuffDetector
            from modules.macro.planter_plan import readNectar
            from modules.screen.screenshot import screenshotRobloxWindow
            from PIL import ImageDraw, ImageFont
            import modules.macro as macroModule

            robloxWindow = RobloxWindowBounds()
            try:
                robloxWindow.setRobloxWindowBounds()
            except Exception:
                pass  # the window may not be found; read with the default bounds
            bd = BuffDetector(robloxWindow)
            nectar_names = macroModule.nectarNames
            try:
                levels = readNectar(bd)
            except Exception:
                levels = {}
            values = {n: round(levels.get(n, 0.0), 1) for n in nectar_names}

            png = None
            try:
                img = screenshotRobloxWindow()
                try:
                    draw = ImageDraw.Draw(img)
                    try:
                        font = ImageFont.truetype("Arial.ttf", 20)
                    except Exception:
                        font = ImageFont.load_default()
                    lines = [f"{n.title()}: {v}%" for n, v in values.items()]
                    padding = 8
                    try:
                        line_h = font.getbbox("Tg")[3] + 4
                        box_w = max(font.getbbox(l)[2] for l in lines) + padding*2
                    except AttributeError:
                        line_h = font.getsize("Tg")[1] + 4
                        box_w = max(font.getsize(l)[0] for l in lines) + padding*2
                    box_h = line_h * len(lines) + padding*2
                    left = img.width - box_w - 10  # the right side, clear of the buff bar
                    draw.rectangle([(left,10),(left+box_w,10+box_h)], fill=(0,0,0,180))
                    for idx, l in enumerate(lines):
                        draw.text((left+padding, 10+padding + idx*line_h), l, font=font, fill=(255,255,255))
                except Exception:
                    pass  # send the screenshot without the overlay
                with io.BytesIO() as imageBinary:
                    img.save(imageBinary, "PNG")
                    png = imageBinary.getvalue()
            except Exception:
                pass  # send the values without a screenshot
            return values, png

        try:
            values, png = await asyncio.get_running_loop().run_in_executor(None, read_nectar)
            desc_lines = [f"**{n.title()}**: {v}%" for n, v in values.items()]
            embed = discord.Embed(title="Nectar Percentages", description="\n".join(desc_lines), color=0x00ff00)
            if png:
                await interaction.followup.send(embed=embed, file=discord.File(fp=io.BytesIO(png), filename="nectar.png"))
            else:
                await interaction.followup.send(embed=embed)
        except Exception as e:
            await interaction.followup.send(f"❌ Error reading nectar: {str(e)}")

    @bot.tree.command(name = "amulet", description = "Choose to keep or replace an amulet")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(option = "keep or replace an amulet")
    async def amulet(interaction: discord.Interaction, option: str):
        if run.value != 2:
            await interaction.response.send_message("Macro is not running")
            return
        option = option.lower()
        keepAlias = ["k", "keep"]
        replaceAlias = ["r", "replace"]
        if not option in keepAlias and not option in replaceAlias:
            await interaction.response.send_message("Unknown option. Enter either `keep` or `replace`")
            return
        
        elif status.value != "amulet_wait":
            await interaction.response.send_message("There is no amulet to keep or replace")
            return
        elif option in keepAlias:
            status.value = "amulet_keep"
            await interaction.response.send_message("Keeping amulet")
        elif option in replaceAlias:
            status.value = "amulet_replace"
            await interaction.response.send_message("Replacing amulet")

    def answer_ssa_roller(action):
        """Pass a Discord answer to the SSA Roller tool. Returns (accepted, reply text).
        The tool sets ssa_command to "waiting" (for go) or "reviewing" (for approve/deny) and polls it.
        It has its own value because the main loop overwrites status (e.g. for Rich Presence)."""
        state = ssa_command.value if ssa_command is not None else ""
        if not state:
            return False, "The SSA Roller isn't running"
        if action != "end" and state != {"go": "waiting", "approve": "reviewing", "deny": "reviewing"}[action]:
            return False, f"The SSA Roller isn't waiting for /ssa {action}"
        ssa_command.value = action
        return True, {"go": "Rolling", "approve": "Approved. The result stays open: choose Keep or Replace in-game.",
                      "deny": "Denied. Rolling again", "end": "Ending the SSA Roller"}[action]

    class SsaReviewButton(discord.ui.Button):
        def __init__(self, action, label, style):
            super().__init__(label=label, style=style)
            self.action = action

        async def callback(self, interaction: discord.Interaction):
            if not _user_can_use_permission_category(interaction, "task_interrupts"):
                await _send_permission_denied(interaction, "task_interrupts")
                return
            accepted, reply = answer_ssa_roller(self.action)
            if accepted:
                await interaction.response.edit_message(content=reply, view=None)
            else:
                await interaction.response.send_message(reply, ephemeral=True)

    class SsaReviewView(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=None)
            self.add_item(SsaReviewButton("approve", "Approve", discord.ButtonStyle.success))
            self.add_item(SsaReviewButton("deny", "Deny", discord.ButtonStyle.danger))

    def _set_bee_prompt_state(prompt_id, state):
        """Tell the Auto Gifted Basic Bee tool how its question stands, unless it has stopped waiting."""
        if bee_command is not None:
            bee_command.move(prompt_id, ("waiting", "sent"), state)

    bee_prompt_messages = {}  # prefix mode: each posted question by number, as the shared value spells it
    bee_prompt_resolved = {}  # both modes: accepted answer per prompt id until close_bee_prompt finishes

    def answer_bee_prompt(prompt_id, action):
        """Pass a Keep the bee / Reroll press to the Auto Gifted Basic Bee tool. Returns (accepted, reply text).
        The tool polls bee_command, which it set to "waiting:<n>" or the bot set to "sent:<n>"."""
        if bee_command is None or not bee_command.move(prompt_id, ("waiting", "sent"), action):
            return False, "This question has already been answered or closed."
        reply = "Kept the bee. The tool stops." if action == "keep" else "Rerolling."
        bee_prompt_resolved[str(prompt_id)] = {"reply": reply, "edited": False, "edit_failed": False}
        return True, reply

    class BeePromptButton(discord.ui.Button):
        def __init__(self, prompt_id, action, label, style):
            super().__init__(label=label, style=style)
            self.prompt_id = prompt_id
            self.action = action

        async def callback(self, interaction: discord.Interaction):
            if not _user_can_use_permission_category(interaction, "task_interrupts"):
                await _send_permission_denied(interaction, "task_interrupts")
                return
            accepted, reply = answer_bee_prompt(self.prompt_id, self.action)
            if accepted:
                key = str(self.prompt_id)
                if self.view is not None:
                    self.view.resolved_state = f"{self.action}:{self.prompt_id}"
                try:
                    await interaction.response.edit_message(content=reply, view=None)
                except Exception as e:
                    terminal.warn(f"Could not update the bee question in Discord: {e}")
                    if self.view is not None:
                        self.view.edit_failed = True
                    entry = bee_prompt_resolved.get(key)
                    if entry is not None:
                        entry["edit_failed"] = True
                    else:
                        await show_bee_prompt_reply(getattr(interaction, "message", None), reply, attempts=2, retry_delay=0.25)
                else:
                    if self.view is not None:
                        self.view.resolved_edited = True
                    entry = bee_prompt_resolved.get(key)
                    if entry is not None:
                        entry["edited"] = True
            else:
                await interaction.response.send_message(reply, ephemeral=True)

    class BeePromptView(discord.ui.View):
        def __init__(self, prompt_id):
            super().__init__(timeout=None)
            self.prompt_id = prompt_id
            self.resolved_state = None
            self.resolved_edited = False
            self.edit_failed = False
            self.add_item(BeePromptButton(prompt_id, "keep", "Keep the bee", discord.ButtonStyle.success))
            self.add_item(BeePromptButton(prompt_id, "reroll", "Reroll", discord.ButtonStyle.danger))

    def open_bee_prompt_id():
        """The number of the question the tool is waiting to have answered, or None."""
        state = bee_command.value if bee_command is not None else ""
        return state.split(":", 1)[1] if state.startswith(("waiting:", "sent:")) else None

    async def show_bee_prompt_reply(message, text, attempts=1, retry_delay=0.5):
        """Replace the question with the answer or the closing note. Prefix mode shows no buttons, and discord.py
        1.x has no view argument for Message.edit, so only a message with buttons loses its view."""
        if message is None:
            return False
        for attempt in range(attempts):
            try:
                if prefixMode:
                    await message.edit(content=text)
                else:
                    await message.edit(content=text, view=None)
                return True
            except Exception as e:
                terminal.warn(f"Could not update the bee question in Discord: {e}")
                if attempt + 1 < attempts:
                    await asyncio.sleep(retry_delay)
        return False

    async def answer_bee_prompt_by_text(action, prompt_id):
        """Answer the question with this number the way its button would; returns what answer_bee_prompt returns."""
        accepted, reply = answer_bee_prompt(prompt_id, action)
        if accepted:
            key = str(prompt_id)
            message = bee_prompt_messages.pop(key, None)
            if message is not None:
                edited = await show_bee_prompt_reply(message, reply)
                entry = bee_prompt_resolved.get(key)
                if entry is not None:
                    entry["edited" if edited else "edit_failed"] = True
                elif not edited:
                    await show_bee_prompt_reply(message, reply, attempts=2, retry_delay=0.25)
        return accepted, reply

    async def close_bee_prompt(message, prompt_id, view=None):
        """Once the tool has stopped waiting for a question it did not answer, take the buttons off."""
        while bee_command.value in (f"waiting:{prompt_id}", f"sent:{prompt_id}"):
            await asyncio.sleep(0.5)
        key = str(prompt_id)
        pending = bee_prompt_messages.pop(key, None)  # a text answer takes its own question out first
        resolved = bee_prompt_resolved.pop(key, None)
        if resolved is None and view is not None and view.resolved_state is not None:
            reply = "Kept the bee. The tool stops." if view.resolved_state.startswith("keep:") else "Rerolling."
            resolved = {"reply": reply, "edited": view.resolved_edited, "edit_failed": view.edit_failed}
        if resolved is not None:
            if resolved["edited"]:
                return
            if resolved["edit_failed"]:
                await show_bee_prompt_reply(message, resolved["reply"], attempts=2, retry_delay=0.25)
                return
            # Answered by text before the message existed (a button cannot be pressed before it is posted), so the
            # question went out after the answer: put the answer on it, as the answer path would have.
            await show_bee_prompt_reply(pending, resolved["reply"])
            return
        if bee_command.value in (f"keep:{prompt_id}", f"reroll:{prompt_id}"):
            await show_bee_prompt_reply(pending, "Kept the bee. The tool stops." if bee_command.value.startswith("keep:") else "Rerolling.")
            return
        await show_bee_prompt_reply(message, "This question is closed. The bee was kept.")

    if prefixMode:
        # Prefix mode has no buttons, so the question is answered by text instead. Only prefix mode registers
        # this command: slash mode has the buttons and gets no "/" command for it. The bee tool's reroll is
        # not the "reroll" command, which rerolls Auto Field Boost.
        @bot.tree.command(name="bee", description="Answer the Auto Gifted Basic Bee tool's question: keep the bee or reroll it")
        @requires_discord_permission("task_interrupts")
        @app_commands.describe(action="keep the bee and stop the tool, or continue rerolling",
                               question="the number shown in the question")
        @app_commands.choices(action=[
            app_commands.Choice(name="keep", value="keep"),
            app_commands.Choice(name="reroll", value="reroll"),
        ])
        async def bee(interaction: discord.Interaction, action: str, question: int):
            accepted, reply = await answer_bee_prompt_by_text(action, question)
            if not accepted:
                await interaction.response.send_message(reply, ephemeral=True)

    @bot.tree.command(name = "ssa", description = "Control the SSA Roller tool")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(action = "go to start rolling, approve or deny a match in manual review, end to stop (like F3)")
    @app_commands.choices(action=[
        app_commands.Choice(name="go", value="go"),
        app_commands.Choice(name="approve", value="approve"),
        app_commands.Choice(name="deny", value="deny"),
        app_commands.Choice(name="end", value="end"),
    ])
    async def ssa(interaction: discord.Interaction, action: str):
        await interaction.response.send_message(answer_ssa_roller(action)[1])

    @bot.tree.command(name = "battery", description = "Get your current battery status")
    @requires_discord_permission("observation")
    async def battery(interaction: discord.Interaction):
        try:
            if sys.platform == "win32":
                import ctypes.wintypes
                class SystemPowerStatus(ctypes.Structure):
                    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                                ("BatteryLifeTime", ctypes.wintypes.DWORD), ("BatteryFullLifeTime", ctypes.wintypes.DWORD)]
                status = SystemPowerStatus()
                available = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
                #BatteryFlag 128 means no battery, BatteryLifePercent 255 means unknown
                if not available or status.BatteryFlag == 128 or status.BatteryLifePercent == 255:
                    await interaction.response.send_message("Battery information not found.")
                else:
                    if status.BatteryFlag == 255 or status.ACLineStatus == 255:
                        state = "in an unknown state"
                    elif status.BatteryFlag & 8:
                        state = "charging"
                    elif status.ACLineStatus == 1:
                        state = "plugged in, not charging"
                    else:
                        state = "discharging"
                    await interaction.response.send_message(f"Battery is at {status.BatteryLifePercent}% and is currently {state}.")
                return
            output = subprocess.check_output(["pmset", "-g", "batt"], text=True)
            for line in output.split("\n"):
                if "InternalBattery" in line:
                    parts = line.split("\t")[-1].split(";")
                    percent = parts[0].strip()
                    status = parts[1].strip()
                    await interaction.response.send_message(f"Battery is at {percent} and is currently {status}.")
                    return
            
            await interaction.response.send_message("Battery information not found.")
        except Exception as e:
            await interaction.response.send_message(f"An error occurred: {e}")

    @bot.tree.command(name = "performance", description = "Show CPU and RAM usage")
    @requires_discord_permission("observation")
    async def performance(interaction: discord.Interaction):
        await interaction.response.defer()
        cpu, used, total, percent, macro_cpu, macro_ram = await asyncio.get_running_loop().run_in_executor(None, _read_performance)
        gb = 1024 ** 3
        embed = discord.Embed(title="Performance", color=0x00ff00)
        embed.add_field(name="CPU", value=f"{cpu:.0f}%", inline=True)
        embed.add_field(name="RAM", value=f"{used / gb:.1f} / {total / gb:.1f} GB ({percent:.0f}%)", inline=True)
        embed.add_field(name="Fuzzy Macro", value=f"{macro_cpu:.1f}% CPU, {macro_ram / 1024 ** 2:.0f} MB RAM", inline=False)
        await interaction.followup.send(embed=embed)

    @bot.tree.command(name = "close", description = "Close the macro and/or Roblox")
    @requires_discord_permission("system_actions")
    @app_commands.describe(action="What to close: both, roblox, macro")
    @app_commands.choices(action=[
        app_commands.Choice(name="Both", value="both"),
        app_commands.Choice(name="Roblox only", value="roblox"),
        app_commands.Choice(name="Macro only", value="macro"),
    ])
    async def close(interaction: discord.Interaction, action: str = "both"):
        """Close macro and/or Roblox depending on chosen action."""
        # Acknowledge before the cold import: pyautogui and AppKit can take longer
        # than Discord's 3 second response window on a machine busy with the macro.
        await interaction.response.defer()
        loop = asyncio.get_running_loop()

        def _closeAppOnWorkerThread():
            from modules.misc.appManager import closeApp
            closeApp("Roblox")

        try:
            if action == "both":
                run.value = 0
                await loop.run_in_executor(None, _closeAppOnWorkerThread)
                try:
                    await interaction.followup.send("Closing macro and Roblox...")
                finally:
                    standby_command_queue.put({"action": "quit"})  # quit even if the reply fails
            elif action == "roblox":
                await loop.run_in_executor(None, _closeAppOnWorkerThread)
                await interaction.followup.send("Closing Roblox...")
            elif action == "macro":
                # onExit stops the macro; setting run.value = 0 first would start a normal Stop and delay the exit.
                try:
                    await interaction.followup.send("Stopping macro (Roblox will remain open).")
                finally:
                    standby_command_queue.put({"action": "quit"})
        except Exception as e:
            await interaction.followup.send(f"❌ Error performing close action: {str(e)}")

    async def _set_mute(interaction: discord.Interaction, muted: bool):
        if sys.platform != "darwin":
            await interaction.response.send_message("❌ This command only works on macOS.")
            return
        # Starting osascript takes about half a second, so keep it off the event loop
        await interaction.response.defer()
        try:
            command = ["osascript", "-e", f"set volume output muted {'true' if muted else 'false'}"]
            await asyncio.get_running_loop().run_in_executor(None, subprocess.check_call, command)
            await interaction.followup.send("🔇 System audio muted." if muted else "🔊 System audio unmuted.")
        except Exception as e:
            await interaction.followup.send(f"❌ Failed to {'mute' if muted else 'unmute'} audio: {e}")

    @bot.tree.command(name = "mute", description = "Mute system audio (macOS only)")
    @requires_discord_permission("system_actions")
    async def mute_audio(interaction: discord.Interaction):
        await _set_mute(interaction, True)

    @bot.tree.command(name = "unmute", description = "Unmute system audio (macOS only)")
    @requires_discord_permission("system_actions")
    async def unmute_audio(interaction: discord.Interaction):
        await _set_mute(interaction, False)
    
    async def _set_field_goo(interaction: discord.Interaction, field: str, enabled: bool):
        try:
            fieldSettings = settingsManager.loadFields()
            fieldKey = field.lower().strip()
            if fieldKey not in fieldSettings:
                await interaction.response.send_message(f"Field '{field}' not found. Available fields: {', '.join(fieldSettings.keys())}")
                return

            settingsManager.updateGatherEntries(fieldKey, {"goo": enabled})
            _refresh_app()
            state = "enabled" if enabled else "disabled"
            await interaction.response.send_message(f"✅ Goo {state} for field: {fieldKey.title()}")
        except Exception as e:
            action = "enabling" if enabled else "disabling"
            await interaction.response.send_message(f"❌ Error {action} goo: {str(e)}")

    @bot.tree.command(name = "disablegoo", description = "Disable goo for a specific field")
    @requires_discord_permission("configuration")
    async def disable_goo(interaction: discord.Interaction, field: str):
        await _set_field_goo(interaction, field, False)

    @bot.tree.command(name = "enablegoo", description = "Enable goo for a specific field")
    @requires_discord_permission("configuration")
    async def enable_goo(interaction: discord.Interaction, field: str):
        await _set_field_goo(interaction, field, True)
    
    @bot.tree.command(name = "goostatus", description = "Check goo status for all fields")
    @requires_discord_permission("configuration")
    async def goo_status(interaction: discord.Interaction):
        try:
            fieldSettings = settingsManager.loadFields()

            statusMessage = "**Goo Status for All Fields:**\n"
            enabledFields = []
            disabledFields = []

            def parse_goo_bool(value):
                if isinstance(value, str):
                    return value.strip().lower() in {"1", "true", "yes", "y", "on", "enabled"}
                return bool(value)

            # an enabled gather-list entry uses its own settings
            profileSettings = settingsManager.loadSettings()
            fieldsEnabled = profileSettings.get("fields_enabled") or []
            entries = profileSettings.get("fields_settings") or []
            gatherGoo = {}
            for index, fieldName in enumerate(profileSettings.get("fields") or []):
                if index >= len(fieldsEnabled) or not fieldsEnabled[index]:
                    continue
                own = entries[index] if index < len(entries) and isinstance(entries[index], dict) else {}
                goo = own.get("goo")
                if goo is None:
                    goo = fieldSettings.get(fieldName, {}).get("goo", False)
                gatherGoo[fieldName] = gatherGoo.get(fieldName, False) or parse_goo_bool(goo)

            for fieldName, settings in fieldSettings.items():
                if gatherGoo.get(fieldName, parse_goo_bool(settings.get("goo", False))):
                    enabledFields.append(fieldName.title())
                else:
                    disabledFields.append(fieldName.title())

            if enabledFields:
                statusMessage += f"✅ **Enabled:** {', '.join(enabledFields)}\n"
            if disabledFields:
                statusMessage += f"❌ **Disabled:** {', '.join(disabledFields)}\n"

            await interaction.response.send_message(statusMessage)

        except Exception as e:
            await interaction.response.send_message(f"❌ Error checking goo status: {str(e)}")

    async def profile_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete function for profile names"""
        try:
            profiles = settingsManager.listProfiles()
            choices = []
            for profile in profiles:
                if current.lower() in profile.lower():
                    choices.append(app_commands.Choice(name=profile.title(), value=profile))
            return choices[:25]  # Discord limit is 25 choices
        except Exception:
            return []

    @bot.tree.command(name="swapprofile", description="Swap to a different profile (macro must be stopped)")
    @requires_discord_permission("profile_access")
    @app_commands.describe(profile="Profile name to switch to")
    @app_commands.autocomplete(profile=profile_autocomplete)
    async def swap_profile(interaction: discord.Interaction, profile: str):
        """Swap to a different profile. Only works when macro is stopped."""
        try:
            # Check if macro is stopped
            if run.value != 3:
                status_map = {
                    0: "Stopping",
                    1: "Starting",
                    2: "Running",
                    4: "Disconnected/Rejoining",
                    6: "Paused"
                }
                current_status = status_map.get(run.value, "Unknown")
                await interaction.response.send_message(
                    f"❌ Cannot swap profiles while macro is {current_status.lower()}. "
                    f"Please stop the macro first using `{legacyCommands.PREFIX if prefixMode else '/'}stop` or pressing F3."
                )
                return

            profiles = settingsManager.listProfiles()
            if profile not in profiles:
                # the suggestions show names in title case, and most disks open a profile by any spelling
                profile = next((name for name in profiles if name.lower() == profile.strip().lower()), profile)
            if profile in profiles:
                from modules.logging.log import delivery_uses_bot_commands
                target = settingsManager.loadMacroProfile(profile)["settings"]
                allowed_ids = _parse_allowed_discord_ids(target.get(DISCORD_COMMAND_PERMISSION_CATEGORIES["profile_access"]["setting"], ""))
                if str(interaction.user.id) not in allowed_ids | bot_owner_ids:
                    await interaction.response.send_message(f"❌ {profile} doesn't let you swap profiles, so you couldn't switch back.", ephemeral=True)
                    return
                if not (delivery_uses_bot_commands(target) and str(target.get("discord_bot_token") or "").strip()):
                    await interaction.response.send_message(
                        f"❌ {profile} has no Discord bot set up, so this bot would go offline and only someone at the computer could switch back. "
                        "Set up the bot in that profile in the app first, or switch there."
                    )
                    return

            success, message = settingsManager.switchProfile(profile)
            if success:
                # Clear settings cache to reload new profile settings
                clear_settings_cache()
                # Update the GUI to reflect the new profile's settings
                if updateGUI is not None:
                    updateGUI.value = 1
                await interaction.response.send_message(f"✅ {message}")
            else:
                await interaction.response.send_message(f"❌ {message}")

        except Exception as e:
            await interaction.response.send_message(f"❌ Error swapping profile: {str(e)}")

    @bot.tree.command(name = "streamurl", description = "Get the current stream URL")
    @requires_discord_permission("streaming")
    async def stream_url(interaction: discord.Interaction):
        try:
            # Read stream URL from file (use absolute path for reliability)
            src_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
            stream_url_file = os.path.join(src_dir, 'stream_url.txt')
            if os.path.exists(stream_url_file):
                with open(stream_url_file, 'r') as f:
                    stream_url = f.read().strip()
                if _has_video_stream_key(stream_url):
                    stream_url = stream_url.split("&r=", 1)[0]
                    await interaction.response.send_message(f"🔗 **Current Stream URL:**\n{stream_url}", ephemeral=True)
                else:
                    await interaction.response.send_message("❌ No active stream URL found. Make sure streaming is enabled and running.\nGuide: <" + docsUrl("discord-setup/stream-setup") + ">")
            else:
                await interaction.response.send_message("❌ No active stream URL found. Make sure streaming is enabled and running.\nGuide: <" + docsUrl("discord-setup/stream-setup") + ">")

        except Exception as e:
            await interaction.response.send_message(f"❌ Error getting stream URL: {str(e)}")

    @bot.tree.command(name="interactivereport", description="Get a link to the interactive hourly and session report")
    @requires_discord_permission("reports")
    async def interactive_report(interaction: discord.Interaction):
        if getattr(standby_state, "active", False):
            await interaction.response.send_message("The interactive report can't be opened in standby. End standby first.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            # the macro opens the server and tunnel; the link appears in the stream URL file
            stream_control_queue.put({"action": "report", "requested_at": time.time()})
            src_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
            stream_url_file = os.path.join(src_dir, "stream_url.txt")
            url = ""
            for _ in range(60):
                if os.path.exists(stream_url_file):
                    with open(stream_url_file, "r") as f:
                        url = f.read().strip()
                if url:
                    break
                await asyncio.sleep(1)
            if url:
                # While the video is on, the file holds its link, whose k must not reach a report-only user.
                parts = urlsplit(url)
                keys = parse_qs(parts.query)
                key = keys.get("k" if parts.path == "/report" else "r", [""])[0]
                link = f"{parts.scheme}://{parts.netloc}/report?k={key}"
                await interaction.followup.send(f"📊 **Interactive Report:**\n{link}", ephemeral=True)
            else:
                await interaction.followup.send("❌ The link did not open in time. Cloudflared must be installed; check the macro's terminal for details.")
        except Exception as e:
            await interaction.followup.send(f"❌ Error opening the interactive report: {str(e)}")

    @bot.tree.command(name="stream", description="Enable, disable, or check the stream")
    @requires_discord_permission("streaming")
    @app_commands.describe(action="Choose whether to enable, disable, or check stream status")
    @app_commands.choices(action=[
        app_commands.Choice(name="Enable", value="enable"),
        app_commands.Choice(name="Disable", value="disable"),
        app_commands.Choice(name="Status", value="status"),
    ])
    async def stream_control(interaction: discord.Interaction, action: str):
        try:
            action = str(action).lower().strip()
            settings = get_cached_settings()
            currently_enabled = bool(settings.get("enable_stream", False))

            if action == "status":
                stream_url = ""
                src_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
                stream_url_file = os.path.join(src_dir, "stream_url.txt")
                if os.path.exists(stream_url_file):
                    with open(stream_url_file, "r") as f:
                        stream_url = f.read().strip()

                if _has_video_stream_key(stream_url):
                    stream_url = stream_url.split("&r=", 1)[0]
                    await interaction.response.send_message(f"✅ Stream is enabled and active:\n{stream_url}", ephemeral=True)
                elif stream_url:
                    await interaction.response.send_message("⏹️ Stream video is off. The interactive report is active.", ephemeral=True)
                elif currently_enabled:
                    await interaction.response.send_message("✅ Stream is enabled, but no active URL is available yet.")
                else:
                    await interaction.response.send_message("⏹️ Stream is disabled.")
                return

            enabled = action == "enable"
            settingsManager.saveGeneralSetting("enable_stream", enabled)
            clear_settings_cache()

            if stream_control_queue is not None:
                stream_control_queue.put({"action": action, "requested_at": time.time()})

            if updateGUI is not None:
                updateGUI.value = 1

            if enabled:
                await interaction.response.send_message("✅ Stream enabled. If the macro is running, the stream will start now.")
            else:
                await interaction.response.send_message("⏹️ Stream disabled. Any active stream will stop now.")

        except Exception as e:
            await interaction.response.send_message(f"❌ Error controlling stream: {str(e)}")


    @bot.tree.command(name="privateserver", description="Get or set the configured private server link")
    @requires_discord_permission("profile_access")
    @app_commands.describe(link='Private server link to save, or "none" to clear it (optional)')
    async def private_server(interaction: discord.Interaction, link: Optional[str] = None):
        """Get the private server link or set it when `link` is provided."""
        try:
            settings = get_cached_settings()
            # If no link argument provided, just display current setting
            if link is None:
                stored = settings.get("private_server_link", "")
                if stored and str(stored).strip():
                    await interaction.response.send_message(f"🔗 **Private Server Link:**\n{stored}", ephemeral=True)
                else:
                    await interaction.response.send_message("❌ No private server link is configured.")
                return

            # Accept share links — the rejoin deeplink handler supports the newer share link format.

            clear = link.strip().lower() == "none"
            success, message = update_setting("private_server_link", "" if clear else link)
            if success:
                _refresh_app()
                await interaction.response.send_message("✅ Private server link cleared." if clear else f"✅ Private server link updated.\n🔗 {link}", ephemeral=True)
            else:
                await interaction.response.send_message(message)
        except Exception as e:
            await interaction.response.send_message(f"❌ Error retrieving/updating private server link: {str(e)}")

    @bot.tree.command(name="backupserver", description="Show, set or clear the backup private servers")
    @requires_discord_permission("profile_access")
    @app_commands.describe(slot="Which backup server to change", link='Private server link to save, or "none" to clear it')
    @app_commands.choices(slot=[app_commands.Choice(name=f"Backup server {n}", value=n) for n in (1, 2, 3)])
    async def backup_server(interaction: discord.Interaction, slot: Optional[int] = None, link: Optional[str] = None):
        """Show the backup servers, or save `link` as one of them. Only the sender sees the replies, as they hold links."""
        link = (link or "").strip()
        if not link:
            settings = get_cached_settings()
            shown = [f"**Backup server {n}:** {str(settings.get(f'fallback_private_server_link_{n}') or '').strip() or 'Not set'}"
                     for n in ([slot] if slot else (1, 2, 3))]
            await interaction.response.send_message("\n".join(shown), ephemeral=True)
            return
        if slot is None:
            await interaction.response.send_message("❌ Choose which backup server to change.", ephemeral=True)
            return
        clear = link.lower() == "none"
        success, message = update_setting(f"fallback_private_server_link_{slot}", "" if clear else link)
        if success:
            _refresh_app()
            message = f"✅ Backup server {slot} cleared." if clear else f"✅ Backup server {slot} updated.\n🔗 {link}"
        await interaction.response.send_message(message, ephemeral=True)

    # === COMPREHENSIVE SETTINGS MANAGEMENT COMMANDS ===

    @bot.tree.command(name="settings", description="Open the settings panel")
    @requires_discord_permission("configuration")
    async def view_settings(interaction: discord.Interaction):
        """Open the interactive settings panel"""
        try:
            settings = get_cached_settings()
            view = SettingsHomeView(requester_id=interaction.user.id if interaction.user else None)
            embed = _build_overview_embed(settings)
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Error opening settings panel: {str(e)}", ephemeral=True)


    # === FIELD CONFIGURATION COMMANDS ===

    @bot.tree.command(name="fields", description="View field configuration")
    @requires_discord_permission("configuration")
    async def view_fields(interaction: discord.Interaction):
        """View current field configuration"""
        await interaction.response.defer()

        try:
            settings = get_cached_settings()
            field_list = settings.get("fields", [])
            fields_enabled = settings.get("fields_enabled", [])

            embed = discord.Embed(title="🌾 Field Configuration", color=0x00ff00)

            enabled_fields = []
            disabled_fields = []

            for i, field_name in enumerate(field_list):
                is_enabled = i < len(fields_enabled) and fields_enabled[i]

                if is_enabled:
                    enabled_fields.append(f"**{field_name.title()}**")
                else:
                    disabled_fields.append(field_name.title())

            if enabled_fields:
                embed.add_field(name="✅ **Enabled Fields**", value="\n".join(enabled_fields), inline=False)
            if disabled_fields:
                embed.add_field(name="❌ **Disabled Fields**", value=", ".join(disabled_fields), inline=False)

            await interaction.followup.send(embed=embed)

        except Exception as e:
            await interaction.followup.send(f"❌ Error retrieving field settings: {str(e)}")

    async def field_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete function for currently active field names"""
        settings = get_cached_settings()
        field_list = settings.get("fields", [])
        choices = []

        for field in dict.fromkeys(field_list):  # one field can be in several gather slots
            if current.lower() in field.lower():
                choices.append(app_commands.Choice(name=field.title(), value=field.lower().replace(" ", "_")))

        return choices[:25]  # Discord limit is 25 choices

    async def all_fields_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete function for all possible field names"""
        choices = []

        for field in FIELDS:
            display_name = field.replace("_", " ").title()
            if current.lower() in field.lower() or current.lower() in display_name.lower():
                choices.append(app_commands.Choice(name=display_name, value=field))

        return choices[:25]  # Discord limit is 25 choices

    async def quest_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete function for quest names"""
        quests = [key[:-len("_quest")] for key, _ in QUEST_SETTINGS if key.endswith("_quest")]
        return _name_autocomplete(quests, current)

    def _name_autocomplete(names, current):
        choices = []
        for name in names:
            if current.lower() in name.lower():
                choices.append(app_commands.Choice(name=name.replace("_", " ").title(), value=name))
        return choices[:25]

    async def collectible_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete function for collectible names"""
        return [app_commands.Choice(name=label, value=key) for key, label in COLLECTIBLE_SETTINGS + BEESMAS_SETTINGS
                if current.lower() in label.lower() or current.lower().replace(" ", "_") in key][:25]

    async def mob_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete function for mob names"""
        return _name_autocomplete([key for key, _ in MOB_SETTINGS], current)

    async def planter_reset_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete active planter timers that can be reset"""
        settings = get_cached_settings()
        choices = []

        for canonical, _ in _get_active_planter_choices(settings):
            display_name = _format_planter_name(canonical)
            if current.lower() in canonical.lower() or current.lower() in display_name.lower():
                choices.append(app_commands.Choice(name=display_name, value=canonical))

        return choices[:25]

    async def boolean_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete function for boolean values"""
        booleans = [
            app_commands.Choice(name="True", value="true"),
            app_commands.Choice(name="False", value="false")
        ]
        return booleans

    @bot.tree.command(name="field", description="Enable or disable a specific field")
    @requires_discord_permission("configuration")
    @app_commands.describe(field="Field name", enabled="Enable or disable")
    @app_commands.autocomplete(field=field_autocomplete, enabled=boolean_autocomplete)
    async def set_field(interaction: discord.Interaction, field: str, enabled: str):
        """Enable or disable a specific field"""
        try:
            field = field.lower().replace(" ", "_")
            enabled, enabled_error = _parse_required_bool(enabled, "enabled")
            if enabled_error:
                await interaction.response.send_message(f"❌ {enabled_error}")
                return
            settings = get_cached_settings()

            field_list = settings.get("fields", [])
            fields_enabled = list(settings.get("fields_enabled", []))
            normalized_fields = [f.lower().replace(" ", "_") for f in field_list]

            if field not in normalized_fields:
                await interaction.response.send_message(
                    f"❌ Field '{field}' not found. Available fields: {', '.join([f.replace('_', ' ').title() for f in normalized_fields])}"
                )
                return

            slots = [slot for slot, name in enumerate(normalized_fields) if name == field and slot < len(fields_enabled)]
            which = ""
            if enabled and len(slots) > 1:
                # Turning on every slot would gather the field more often than asked, and one may be on already.
                slots = [slot for slot in slots if fields_enabled[slot]][:1] or slots[:1]
                which = f" (gather {slots[0] + 1})"

            if slots:
                for slot in slots:
                    fields_enabled[slot] = enabled
                if not update_setting("fields_enabled", fields_enabled)[0]:
                    await interaction.response.send_message("❌ Could not save the field setting.")
                    return
                _refresh_app()
                state = "Enabled" if enabled else "Disabled"
                await interaction.response.send_message(f"✅ {state} field: {field_list[slots[0]].title()}{which}")
            else:
                await interaction.response.send_message("❌ Field index out of range")

        except Exception:
            await interaction.response.send_message("❌ Could not complete the field update.")

    @bot.tree.command(name="swapfield", description="Swap one field for another")
    @requires_discord_permission("configuration")
    @app_commands.describe(current="Current field to replace (e.g., pine_tree)", new="New field to use (e.g., rose)")
    @app_commands.autocomplete(current=field_autocomplete, new=all_fields_autocomplete)
    async def swap_field(interaction: discord.Interaction, current: str, new: str):
        """Swap one field for another in the active fields list"""
        try:
            current_field = current.lower().replace("_", " ").strip()
            new_field = new.lower().replace("_", " ").strip()

            settings = get_cached_settings()

            field_list = settings.get("fields", [])
            field_map = _load_field_map()

            # Normalize field names for comparison
            normalized_fields = [f.lower().replace("_", " ").strip() for f in field_list]

            if current_field not in normalized_fields:
                available = ', '.join([f.replace('_', ' ').title() for f in normalized_fields])
                await interaction.response.send_message(f"❌ Current field '{current}' not found. Available fields: {available}")
                return

            # Settings store the field map's keys, which use spaces in names
            # such as "blue flower". An unknown name would leave the macro
            # unable to load settings for this gather slot.
            if new_field not in field_map:
                available = ', '.join(sorted(name.title() for name in field_map))
                await interaction.response.send_message(f"❌ New field '{new}' not found. Available fields: {available}")
                return

            field_index = normalized_fields.index(current_field)

            original_field_name = field_list[field_index]
            if new_field != current_field:
                success, message = _set_gather_slot_field(field_index, new_field, original_field_name)
                if not success:
                    await interaction.response.send_message(message)
                    return
                _refresh_app()

            await interaction.response.send_message(f"✅ Swapped field: **{original_field_name.title()}** → **{new_field.replace('_', ' ').title()}**")

        except Exception as e:
            await interaction.response.send_message(f"❌ Error swapping field: {str(e)}")

    # === ANY OTHER SETTING ===

    # The number settings whose text box in the app takes decimals. The macro counts with the others.
    DECIMAL_SETTINGS = {
        "AFB_limit", "AFB_rebuff", "auto_degradation_weight", "auto_planters_collect_every", "auto_stop_after", "badge_gather_mins",
        "convert_max_minutes", "convert_min_minutes", "manual_planters_collect_every", "mondo_buff_wait", "movespeed", "pause_when_unfocused_limit",
        "petal_quest_gather_mins", "pine_tap_duration_mult", "planter_rule_nectar", "quest_progress_check_seconds",
        "rejoin_every", "stump_tap_duration_mult", "tad_alt_boost_duration", "tad_alt_glitter_lead_seconds",
        "tad_alt_restart_delay",
    }
    # Lowest and highest number where a typo would do harm, such as every mob counting as back. (0, 99999) for the others.
    SETTING_LIMITS = {
        "AFB_attempts": (0, 999), "AFB_rebuff": (0.1, 9999), "AFB_wait": (0, 999), "auto_max_planters": (0, 9), "auto_upkeep_nectars": (0, 5),
        "bees": (0, 50), "buff_sound_volume": (0, 100), "convert_max_backpack": (0, 999), "convert_min_backpack": (0, 100), "convert_wait": (0, 999),
        "icicles_beequip": (0, 99), "movespeed": (1, 999), "rejoin_attempts": (0, 99), "server_hop_limit": (1, 100), "stick_bug_amulet": (0, 99),
    }

    # Read when the macro starts or a window opens, so a change doesn't reach what is already running.
    APPLIES_LATER = {
        "boost_tracker_on_top": "the next time the boost tracker is opened",
        "hide_on_run": "the next time the macro is started",
        "max_model_fps": "after the macro is stopped and started",
        "mini_window_on_top": "the next time the mini window is opened",
        "top_nav": "the next time the app is opened",
        "use_1080p_virtual_display": "the next time the macro is started",
    }

    def _remote_settings() -> Dict:
        """The on/off and number settings /setting can change, each with its default."""
        # Left out: hotbar and planter options the app keeps in step with each other, the stream, which has its
        # own permission, choices saved as numbers, the page's text size, and the switch that turns this bot off.
        # Also the report limits, as a lower one deletes old reports, times the macro notes down for itself, and
        # settings nothing reads any more or that only count without a newer one.
        left_out = {"discord_bot", "alt_mode_field_pending", "hive_number", "planters_mode", "planters_mode_before_off", "font_scale",
                    "auto_planters_collect_auto", "auto_planters_collect_full",
                    "mondo_loot_times", "sprouts_pattern_width", "tad_alt_gather_width", "tad_alt_gather_turn_times", "tad_alt_gather_distance",
                    "report_history_sessions", "report_history_hours", "main_boosted_field_time", "field_alt_move_time",
                    "attempts", "enable_webhook", "planters_fast_paths"}
        defaults = {**DEFAULT_GENERAL_SETTINGS, **DEFAULT_PROFILE_SETTINGS}
        return {key: value for key, value in defaults.items()
                if isinstance(value, (bool, int, float)) and key not in left_out
                and not any(part in key for part in ("hotbar", "slot", "stream", "time_format", "target_sense_"))}

    def _setting_name(key: str) -> str:
        return key.replace("_", " ").capitalize()

    async def setting_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Suggest settings that contain every word typed"""
        words = current.lower().replace("_", " ").split()
        return [app_commands.Choice(name=_setting_name(key), value=key) for key in _remote_settings()
                if all(word in key.replace("_", " ").lower() for word in words)][:25]

    @bot.tree.command(name="setting", description="Show or change one on/off or number setting")
    @requires_discord_permission("configuration")
    @app_commands.describe(setting="Type part of its name, such as rejoin", value="on, off or a number. Leave out to see the current value")
    @app_commands.autocomplete(setting=setting_autocomplete)
    async def change_setting(interaction: discord.Interaction, setting: str, value: Optional[str] = None):
        """Show or change a setting that has no command of its own"""
        defaults = _remote_settings()
        # "fuzz!setting rejoin every 3" arrives as "rejoin" and "every 3", so find the name in all of it.
        names = {key.lower(): key for key in defaults}
        words = f"{setting} {value or ''}".lower().replace("_", " ").split()
        count = next((n for n in range(len(words), 0, -1) if "_".join(words[:n]) in names), 0)
        if not count:
            await interaction.response.send_message(f"❌ No setting called \"{' '.join(words)[:100]}\" can be changed here."
                                                    + ("" if prefixMode else " Pick one from the suggestions."))
            return
        key, value = names["_".join(words[:count])], " ".join(words[count:])
        is_switch = isinstance(defaults[key], bool)

        def shown(saved):
            return ("on" if saved else "off") if is_switch else str(saved)

        if not value:
            await interaction.response.send_message(f"**{_setting_name(key)}** is {shown(get_cached_settings().get(key, defaults[key]))}.")
            return
        if is_switch:
            parsed, error = _parse_required_bool(value, _setting_name(key))
        else:
            lowest, highest = SETTING_LIMITS.get(key, (0, 99999))
            parsed, error = _parse_required_float(value, _setting_name(key), min_value=lowest, max_value=highest)
            if error is None and parsed == int(parsed):
                parsed = int(parsed)
            elif error is None and key not in DECIMAL_SETTINGS:
                error = f"Invalid value for {_setting_name(key)}. Enter a whole number."
        if error:
            await interaction.response.send_message(f"❌ {error}")
            return
        success, message = update_setting(key, parsed)
        if success:
            _refresh_app()
            message = f"✅ **{_setting_name(key)}** is now {shown(parsed)}."
            if key in APPLIES_LATER:
                message += f" It applies {APPLIES_LATER[key]}."
        await interaction.response.send_message(message)

    # === QUEST MANAGEMENT COMMANDS ===

    @bot.tree.command(name="quests", description="View quest configuration")
    @requires_discord_permission("configuration")
    async def view_quests(interaction: discord.Interaction):
        """View current quest configuration"""
        try:
            settings = get_cached_settings()

            quest_settings = {
                "🐻 **Polar Bear**": settings.get("polar_bear_quest", False),
                "🐻 **Brown Bear**": settings.get("brown_bear_quest", False),
                "🐻 **Black Bear**": settings.get("black_bear_quest", False),
                "🍯 **Honey Bee**": settings.get("honey_bee_quest", False),
                "🐝 **Bucko Bee**": settings.get("bucko_bee_quest", False),
                "🎯 **Riley Bee**": settings.get("riley_bee_quest", False),
                "🐻 **Panda Bear**": settings.get("panda_bear_quest", False),
                "🐻 **Science Bear**": settings.get("science_bear_quest", False),
                "🐻 **Mother Bear**": settings.get("mother_bear_quest", False),
                "🐻 **Onett**": settings.get("onett_quest", False),
                "🐻 **Spirit Bear**": settings.get("spirit_bear_quest", False)
            }

            embed = discord.Embed(title="📜 Quest Configuration", color=0x00ff00)

            for quest, enabled in quest_settings.items():
                status = "✅ Enabled" if enabled else "❌ Disabled"
                embed.add_field(name=quest, value=status, inline=True)

            await interaction.response.send_message(embed=embed)

        except Exception as e:
            await interaction.response.send_message(f"❌ Error retrieving quest settings: {str(e)}")

    @bot.tree.command(name="quest", description="Enable or disable a specific quest")
    @requires_discord_permission("configuration")
    @app_commands.describe(quest="Quest name (polar_bear, brown_bear, black_bear, honey_bee, bucko_bee, riley_bee, panda_bear, science_bear, mother_bear, onett, spirit_bear)", enabled="Enable or disable")
    @app_commands.autocomplete(quest=quest_autocomplete, enabled=boolean_autocomplete)
    async def set_quest(interaction: discord.Interaction, quest: str, enabled: str):
        """Enable or disable a specific quest"""
        quest_mapping = {key[:-len("_quest")]: key for key, _ in QUEST_SETTINGS if key.endswith("_quest")}

        quest_key = quest_mapping.get(quest.strip().lower().replace(" ", "_"))
        if not quest_key:
            await interaction.response.send_message("❌ Invalid quest name. Use: polar_bear, brown_bear, black_bear, honey_bee, bucko_bee, riley_bee, panda_bear, science_bear, mother_bear, onett, or spirit_bear")
            return

        enabled_value, enabled_error = _parse_required_bool(enabled, "enabled")
        if enabled_error:
            await interaction.response.send_message(f"❌ {enabled_error}")
            return
        success, message = update_setting(quest_key, enabled_value)
        if success:
            _refresh_app()
        await interaction.response.send_message(message)

    # === COLLECTIBLES MANAGEMENT COMMANDS ===

    async def _send_enabled_embed(interaction: discord.Interaction, title: str, labeled_settings, error_label: str):
        try:
            settings = get_cached_settings()
            embed = discord.Embed(title=title, color=0x00ff00)
            enabled = []
            disabled = []
            for label, key in labeled_settings:
                (enabled if settings.get(key, False) else disabled).append(label)
            if enabled:
                embed.add_field(name="✅ **Enabled**", value="\n".join(enabled), inline=False)
            if disabled:
                embed.add_field(name="❌ **Disabled**", value="\n".join(disabled), inline=False)
            await interaction.response.send_message(embed=embed)
        except Exception as e:
            await interaction.response.send_message(f"❌ Error retrieving {error_label}: {str(e)}")

    @bot.tree.command(name="collectibles", description="View collectibles configuration")
    @requires_discord_permission("configuration")
    async def view_collectibles(interaction: discord.Interaction):
        """View current collectibles configuration"""
        await _send_enabled_embed(
            interaction,
            "🎁 Collectibles Configuration",
            [(f"**{label}**", key) for key, label in COLLECTIBLE_SETTINGS + BEESMAS_SETTINGS],
            "collectible settings",
        )

    @bot.tree.command(name="collectible", description="Enable or disable a specific collectible")
    @requires_discord_permission("configuration")
    @app_commands.describe(collectible="Collectible name", enabled="Enable or disable")
    @app_commands.autocomplete(collectible=collectible_autocomplete, enabled=boolean_autocomplete)
    async def set_collectible(interaction: discord.Interaction, collectible: str, enabled: str):
        """Enable or disable a specific collectible"""
        name = collectible.strip().lower().replace(" ", "_")
        # the short names leave out what the settings add, such as blueberry for blueberry_dispenser
        collectible_key = next((key for key, label in COLLECTIBLE_SETTINGS + BEESMAS_SETTINGS
                                if name in (key, label.lower().replace(" ", "_"), key.replace("_dispenser", ""))), None)
        if not collectible_key:
            await interaction.response.send_message("❌ Invalid collectible name")
            return

        enabled_value, enabled_error = _parse_required_bool(enabled, "enabled")
        if enabled_error:
            await interaction.response.send_message(f"❌ {enabled_error}")
            return
        success, message = update_setting(collectible_key, enabled_value)
        if success:
            _refresh_app()
        await interaction.response.send_message(message)

    # === PLANTER MANAGEMENT COMMANDS ===
    @bot.tree.command(name="planterreset", description="Reset the timer for one active planter")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(planter="Choose one of the currently active enabled planters")
    @app_commands.autocomplete(planter=planter_reset_autocomplete)
    async def planter_reset(interaction: discord.Interaction, planter: str):
        """Reset the timer for one active planter"""
        try:
            settings = get_cached_settings()
            success, message = _reset_planter_timer_by_name(settings, planter)
            if success and refreshTasks is not None:
                refreshTasks.set()
            await interaction.response.send_message(message)
        except Exception as e:
            await interaction.response.send_message(f"❌ Error resetting planter timer: {str(e)}")

    @bot.tree.command(name="collectplanter", description="Interrupt the macro and collect one active planter")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(planter="Choose one of the currently active enabled planters")
    @app_commands.autocomplete(planter=planter_reset_autocomplete)
    async def collect_planter(interaction: discord.Interaction, planter: str):
        """Queue an immediate planter collection in the running macro."""
        if run.value != 2:
            await interaction.response.send_message("Macro is not running")
            return

        try:
            settings = get_cached_settings()
            canonical = _canonicalize_planter_name(planter)
            target = next((item for item in _get_active_planter_targets(settings) if item["canonical"] == canonical), None)
            if target is None:
                await interaction.response.send_message(f"❌ No active planter was found for {_format_planter_name(planter)}.")
                return
            if not target.get("field"):
                await interaction.response.send_message(f"❌ {_format_planter_name(planter)} has no saved field to collect from.")
                return

            planter_command_queue.put({
                "action": "collect",
                "mode": target["mode"],
                "index": target["index"],
                "planter": target["planter"],
                "field": target["field"],
            })
            skipTask.value = INTERRUPT_COLLECT_PLANTER
            await interaction.response.send_message(
                f"Collecting {_format_planter_name(target['planter'])} from {str(target['field']).replace('_', ' ').title()}. The macro will interrupt its current task."
            )
        except Exception as e:
            await interaction.response.send_message(f"❌ Error queueing planter collection: {str(e)}")

    def _find_item_key(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.lower())

    async def find_item_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Suggest inventory item names that contain what has been typed"""
        typed = _find_item_key(current)
        return [app_commands.Choice(name=name, value=name) for name in FIND_ITEM_NAMES if typed in _find_item_key(name)][:25]

    @bot.tree.command(name="finditem", description="Send a screenshot of an item in the inventory")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(item="Pick an item from the list")
    @app_commands.autocomplete(item=find_item_autocomplete)
    async def find_item(interaction: discord.Interaction, item: str):
        """Running macro: queue the search, the macro posts the result. Stopped or paused: search here."""
        state = run.value
        if state not in (2, 3, 6):
            await interaction.response.send_message("Macro is starting, stopping or reconnecting. Try again in a moment.")
            return
        name = next((n for n in FIND_ITEM_NAMES if _find_item_key(n) == _find_item_key(item)), None)
        if name is None:
            await interaction.response.send_message(f"❌ No item called \"{item}\". Pick one from the suggestions.")
            return
        if state == 2:
            planter_command_queue.put({"action": "finditem", "item": name})
            skipTask.value = INTERRUPT_FIND_ITEM
            await interaction.response.send_message(f"Searching the inventory for {name}. The macro will interrupt its current task.")
            return
        from modules.screen import virtual_display
        if virtual_display.active():
            await interaction.response.send_message("❌ The virtual display is on, so the inventory can only be searched while the macro is running.")
            return
        def allowed():
            return run.value == state and not getattr(remote_state, "toolRunning", False)
        if getattr(remote_state, "toolRunning", False):
            await interaction.response.send_message("❌ A tool is running and would share the mouse with the search. Try again once the tool has stopped.")
            return
        # Not running: this process focuses Roblox (joining the game first if it isn't open) and clicks through the inventory itself
        await interaction.response.defer()
        try:
            def _find_item():
                from modules.macro.inventory import findItemWithoutMacro
                return findItemWithoutMacro(name, discord_message_queue, allowed)

            message, image = await asyncio.get_running_loop().run_in_executor(None, _find_item)
            if image is None:
                await interaction.followup.send(f"❌ {message}")
                return
            with io.BytesIO() as imageBinary:
                # compressing a full inventory screenshot stalls the bot, so encode it off the event loop
                await asyncio.get_running_loop().run_in_executor(None, image.save, imageBinary, "PNG")
                imageBinary.seek(0)
                await interaction.followup.send(message, file=discord.File(fp=imageBinary, filename="finditem.png"))
        except Exception as e:
            await interaction.followup.send(f"❌ Error searching the inventory: {str(e)}")

    async def blender_item_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        typed = _find_item_key(current)
        return [app_commands.Choice(name=name.title(), value=name.title()) for name in blenderRecipes if typed in _find_item_key(name)][:25]

    @bot.tree.command(name="materialsneeded", description="Materials to craft a Blender item, or the whole Blender queue")
    @requires_discord_permission("observation")
    @app_commands.describe(item="Blender item. Leave out for the whole queue", amount="How many of the item (default 1)")
    @app_commands.autocomplete(item=blender_item_autocomplete)
    async def materials_needed(interaction: discord.Interaction, item: Optional[str] = None, amount: Optional[str] = None):
        # prefix commands split "hard wax 5" into "hard" and "wax 5", so put the words back together
        words = f"{item or ''} {amount or ''}".split()
        count = int(words.pop()) if words and words[-1].isdecimal() else 1
        if item or amount:
            typed = _find_item_key("".join(words))
            name = next((n for n in blenderRecipes if _find_item_key(n) == typed), None)
            if name is None or not 1 <= count <= 1000000:
                await interaction.response.send_message("❌ Give a Blender item and, if you like, an amount from 1 to 1,000,000.")
                return
            queue, title, lines = [(name, count, 1)], f"{name.title()} x{count:,}", []
        else:
            queue, title = blenderQueue(get_cached_settings()), "Blender queue"
            if not queue:
                await interaction.response.send_message("❌ The Blender queue has nothing left to craft.")
                return
            lines = []
            for number, (name, size, rounds) in enumerate(queue, 1):
                line = f"{number}. {name.title()} " + ("Max" if size == "max" else f"x{size:,}")
                if rounds == "endless":
                    line += ", repeats forever (counted once)"
                elif rounds != "max" and rounds > 1:
                    line += f", {rounds:,} times"
                lines.append(line + (" (Max counted as 1 item)" if size == "max" else ""))
            lines.append("")
        lines += [f"**{ingredient.title()}**: {total:,}" for ingredient, total in blenderMaterials(queue).items()]
        embed = discord.Embed(title=f"Materials needed: {title}", description="\n".join(lines), color=0x00ff00)
        embed.set_footer(text="Your inventory is not checked, so nothing you already have is taken off.")
        await interaction.response.send_message(embed=embed)

    @bot.tree.command(name="plantertimers", description="View active planter timers")
    @requires_discord_permission("observation")
    async def planter_timers(interaction: discord.Interaction):
        """View active planter timers without generating an hourly report"""
        try:
            settings = get_cached_settings()
            mode, timers = _get_active_planter_timers(settings)

            if mode == 0:
                await interaction.response.send_message("❌ Planters are currently disabled.")
                return

            mode_name = "Manual" if mode == 1 else "Auto" if mode == 2 else "Unknown"
            embed = discord.Embed(title="🌱 Planter Timers", description=f"Mode: **{mode_name}**", color=0x00ff00)

            if not timers:
                embed.add_field(name="No Active Timers", value="No active planter timers were found.", inline=False)
            else:
                for index, timer_data in enumerate(timers, start=1):
                    planter = _format_planter_name(timer_data.get("planter", ""))
                    field = str(timer_data.get("field", "")).replace("_", " ").title() or "Unknown Field"
                    remaining = _format_planter_time(timer_data.get("remaining", 0))
                    embed.add_field(
                        name=f"{index}. {planter}",
                        value=f"Field: **{field}**\nTime: **{remaining}**",
                        inline=False,
                    )

            await interaction.response.send_message(embed=embed)
        except Exception as e:
            await interaction.response.send_message(f"❌ Error retrieving planter timers: {str(e)}")

    @bot.tree.command(name="cooldowns", description="Show when each enabled collectible and machine is ready")
    @requires_discord_permission("observation")
    async def cooldowns(interaction: discord.Interaction):
        try:
            rows = get_cooldown_rows(get_cached_settings())

            if not rows:
                await interaction.response.send_message("❌ No collectibles are enabled.")
                return

            now = time.time()
            lines = [
                f"**{name.replace('_', ' ').title()}**: " + ("Ready!" if ready_at <= now else f"<t:{int(ready_at)}:R>")
                for name, ready_at in rows
            ]
            await interaction.response.send_message(embed=discord.Embed(title="⏱️ Cooldowns", description="\n".join(lines), color=0x00ff00))
        except Exception as e:
            await interaction.response.send_message(f"❌ Error retrieving cooldowns: {str(e)}")

    async def cooldown_reset_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Auto-complete enabled items whose cooldown is still running"""
        now = time.time()
        waiting = [name for name, ready_at in get_cooldown_rows(get_cached_settings()) if ready_at > now]
        return _name_autocomplete(waiting, current.strip().replace(" ", "_"))

    @bot.tree.command(name="cooldownreset", description="Make the macro try a collectible or machine again now")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(item="Choose an enabled item that is on cooldown")
    @app_commands.autocomplete(item=cooldown_reset_autocomplete)
    async def cooldown_reset(interaction: discord.Interaction, item: str):
        """Clear the macro's own timer for one item"""
        try:
            _, message = reset_cooldown(item, get_cached_settings())
            await interaction.response.send_message(message)
        except Exception as e:
            await interaction.response.send_message(f"❌ Error resetting cooldown: {str(e)}")

    # === DO SOMETHING NOW ===

    async def requestable_task_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Suggest the tasks /runtask can start"""
        names = [(task, _format_task_name(task)) for task in requestable_tasks(get_cached_settings())]
        return [app_commands.Choice(name=name, value=task) for task, name in names
                if current.lower().replace(" ", "") in name.lower().replace(" ", "")][:25]

    async def _request_from_macro(interaction, command, confirmation):
        """Hand a command to the running macro, which leaves its current task for it."""
        if run.value != 2:
            await interaction.response.send_message("Macro is not running")
            return
        mode = get_cached_settings().get("macro_mode", "normal")
        if mode in ("alt", "night"):
            await interaction.response.send_message(
                "❌ This doesn't work in Alt mode, which only gathers in its own field." if mode == "alt" else
                "❌ This doesn't work while the macro hops servers.")
            return
        planter_command_queue.put(command)
        skipTask.value = INTERRUPT_RUN_TASK
        await interaction.response.send_message(f"{confirmation} The macro will interrupt its current task.")

    @bot.tree.command(name="runtask", description="Interrupt the macro and run one task now, even if it is turned off")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(task="Task to run, such as Wealth Clock or Ladybug")
    @app_commands.autocomplete(task=requestable_task_autocomplete)
    async def run_task(interaction: discord.Interaction, task: str):
        """Queue one task to run right away in the running macro."""
        settings = get_cached_settings()
        task_id = find_task(task, settings)
        if task_id is None:
            await interaction.response.send_message(f"❌ \"{task[:100]}\" can't be run on request. Pick a task from the suggestions.")
            return
        back_at = mob_back_at(task_id, settings)
        if back_at > time.time():
            await interaction.response.send_message(f"❌ {_format_task_name(task_id)} is not back yet. It should be <t:{int(back_at)}:R>.")
            return
        await _request_from_macro(interaction, {"action": "task", "task": task_id}, f"Running {_format_task_name(task_id)}.")

    async def gather_minutes_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice]:
        """Infinite and some common times. Any other number can be typed."""
        times = [("Infinite, until you skip it", "infinite")] + [(f"{n} minutes", str(n)) for n in (15, 30, 60, 120, MAX_GATHER_MINUTES)]
        return [app_commands.Choice(name=name, value=value) for name, value in times if value.startswith(current.strip().lower())]

    @bot.tree.command(name="gather", description="Interrupt the macro and gather in a field now")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(field="Field to gather in (e.g., pine_tree)", minutes=f"1 to {MAX_GATHER_MINUTES}, or infinite. Leave out for one gather with the field's own settings")
    @app_commands.autocomplete(field=all_fields_autocomplete, minutes=gather_minutes_autocomplete)
    async def gather_now(interaction: discord.Interaction, field: str, minutes: Optional[str] = None):
        """Queue a gather in any field, whether or not it is in the gather list."""
        # "fuzz!gather pine tree 30" arrives as "pine" and "tree 30", so find the field in all of it.
        words, fields = f"{field} {minutes or ''}".lower().replace("_", " ").split(), _load_field_map()
        count = next((n for n in range(len(words), 0, -1) if " ".join(words[:n]) in fields), 0)
        if not count:
            await interaction.response.send_message(f"❌ Field '{' '.join(words)[:100]}' not found.")
            return
        name, minutes = " ".join(words[:count]), " ".join(words[count:])
        length, time_left = "", None
        if minutes == "infinite":
            length, time_left = " until you skip it or ask for another gather", math.inf
        elif minutes:
            time_left = int(minutes) if minutes.isdecimal() else 0
            if not 1 <= time_left <= MAX_GATHER_MINUTES:
                await interaction.response.send_message(f"❌ Minutes must be from 1 to {MAX_GATHER_MINUTES}, or `infinite`.")
                return
            length = f" for {time_left} minute{'s' if time_left != 1 else ''}"
        await _request_from_macro(interaction, {"action": "gather", "field": name, "minutes": time_left}, f"Gathering in {name.title()}{length}.")

    # === MOB RUN COMMANDS ===

    @bot.tree.command(name="mobs", description="View mob run configuration")
    @requires_discord_permission("configuration")
    async def view_mobs(interaction: discord.Interaction):
        """View current mob run configuration"""
        await _send_enabled_embed(
            interaction,
            "🐛 Mob Run Configuration",
            [
                ("🐞 **Ladybug**", "ladybug"),
                ("🪲 **Rhinobeetle**", "rhinobeetle"),
                ("🦂 **Scorpion**", "scorpion"),
                ("🦗 **Mantis**", "mantis"),
                ("🕷️ **Spider**", "spider"),
                ("🐺 **Werewolf**", "werewolf"),
                ("🦀 **Coconut Crab**", "coconut_crab"),
                ("🪲 **King Beetle**", "king_beetle"),
                ("🐻 **Tunnel Bear**", "tunnel_bear"),
                ("🐌 **Stump Snail**", "stump_snail"),
            ],
            "mob settings",
        )

    @bot.tree.command(name="mob", description="Enable or disable a specific mob run")
    @requires_discord_permission("configuration")
    @app_commands.describe(mob="Mob name", enabled="Enable or disable")
    @app_commands.autocomplete(mob=mob_autocomplete, enabled=boolean_autocomplete)
    async def set_mob(interaction: discord.Interaction, mob: str, enabled: str):
        """Enable or disable a specific mob run"""
        mob_key = mob.lower().replace(" ", "_")
        if mob_key not in dict(MOB_SETTINGS):
            await interaction.response.send_message("❌ Invalid mob name")
            return

        enabled_value, enabled_error = _parse_required_bool(enabled, "enabled")
        if enabled_error:
            await interaction.response.send_message(f"❌ {enabled_error}")
            return
        success, message = update_setting(mob_key, enabled_value)
        if success:
            _refresh_app()
        await interaction.response.send_message(message)
    
    @bot.tree.command(name="hiveslot", description = "Change the preferred hive slot (1-6)")
    @requires_discord_permission("configuration")
    @app_commands.describe(slot="Preferred hive slot (1-6, where 1 is closest to cannon)")
    async def hive_slot(interaction: discord.Interaction, slot: int):
        """Change the preferred hive slot."""
        try:
            if slot < 1 or slot > 6:
                await interaction.response.send_message("❌ Preferred hive slot must be between 1 and 6")
                return
            
            # hive_number is the slot the macro has claimed, which it claims from the preferred one. With Always
            # Rejoin off it claims none and walks from hive_number.
            rejoins = get_cached_settings().get("always_rejoin", True)
            success, message = update_setting("preferred_hive_slot" if rejoins else "hive_number", slot)
            
            if success:
                # Trigger GUI update if updateGUI is available
                if updateGUI is not None:
                    updateGUI.value = 1
                await interaction.response.send_message(f"✅ {'Preferred hive' if rejoins else 'Hive'} slot changed to {slot}")
            else:
                await interaction.response.send_message(f"❌ {message}")
                
        except Exception as e:
            await interaction.response.send_message(f"❌ Error changing preferred hive slot: {str(e)}")

    @bot.tree.command(name="usehotbar", description="Use a hotbar slot (1-7)")
    @requires_discord_permission("task_interrupts")
    @app_commands.describe(slot="Hotbar slot number (1-7)")
    async def use_hotbar(interaction: discord.Interaction, slot: int):
        """Manually trigger a hotbar slot (updates timings and presses the key)"""
        try:
            if slot < 1 or slot > 7:
                await interaction.response.send_message("❌ Hotbar slot must be between 1 and 7")
                return

            def use_slot():
                from modules.controls.keyboard import keyboard
                missed = _keys_would_miss_roblox()
                if missed:
                    return f"was not used. {missed}"
                try:
                    hotbarSlotTimings = settingsManager.loadUserLiteral("hotbar_timings.txt")
                    if isinstance(hotbarSlotTimings, dict):
                        # Current format: per-slot timestamps keyed by slot number.
                        hotbarSlotTimings = {i: hotbarSlotTimings.get(i, 0) for i in range(1, 8)}
                    else:
                        # Legacy format: an 8-item list indexed by slot number.
                        hotbarSlotTimings = list(hotbarSlotTimings or [])
                        hotbarSlotTimings += [0] * (8 - len(hotbarSlotTimings))
                except Exception:
                    hotbarSlotTimings = [0] * 8

                # Press the hotbar key twice (same behaviour as macro.backgroundOnce), or once with one use left today
                settings = settingsManager.loadAllSettings()
                pressed = False
                for _ in range(2):
                    if not hotbar_limit.press(settings, slot, lambda: keyboard.pagPress(str(slot))):
                        break
                    pressed = True
                    time.sleep(0.4)

                if pressed:
                    hotbarSlotTimings[slot] = time.time()
                    settingsManager.saveUserLiteral("hotbar_timings.txt", hotbarSlotTimings)
                if pressed:
                    return None
                return "is at its daily limit" if not hotbar_limit.available(settings, slot) else "could not be pressed"

            # the key presses sleep, so keep them off the event loop
            await interaction.response.defer()
            problem = await asyncio.get_running_loop().run_in_executor(None, use_slot)
            if problem:
                await interaction.followup.send(f"❌ Hotbar slot {slot} {problem}")
            else:
                await interaction.followup.send(f"✅ Activated hotbar slot {slot}")

        except Exception as e:
            if interaction.response.is_done():
                await interaction.followup.send(f"❌ Error using hotbar slot: {str(e)}")
            else:
                await interaction.response.send_message(f"❌ Error using hotbar slot: {str(e)}")

    @bot.tree.command(name="shiftlock", description="Set or toggle shift lock")
    @requires_discord_permission("configuration")
    @app_commands.describe(mode="Choose whether shift lock should be on, off, or toggled")
    @app_commands.choices(mode=[
        app_commands.Choice(name="on", value="on"),
        app_commands.Choice(name="off", value="off"),
        app_commands.Choice(name="toggle", value="toggle"),
    ])
    async def shift_lock(interaction: discord.Interaction, mode: str):
        """Send shift input and optionally verify the resulting shift lock state."""
        await interaction.response.defer()
        try:
            # presses keys and waits on screen checks, so keep it off the event loop
            loop = asyncio.get_running_loop()
            missed = await loop.run_in_executor(None, _keys_would_miss_roblox)
            message = f"❌ {missed}" if missed else await loop.run_in_executor(None, _set_shift_lock_mode, mode)
            await interaction.followup.send(message)
        except Exception as e:
            await interaction.followup.send(f"❌ Error controlling shift lock: {str(e)}")

    @bot.tree.command(name="macromode", description="Set macro mode")
    @requires_discord_permission("configuration")
    @app_commands.describe(mode="Macro mode to set")
    @app_commands.choices(mode=[
        app_commands.Choice(name="normal", value="normal"),
        app_commands.Choice(name="alt", value="alt"),
        app_commands.Choice(name="quests", value="quest"),
        app_commands.Choice(name="field", value="field"),
        app_commands.Choice(name="bug runs", value="bug"),
        app_commands.Choice(name="boost", value="boost"),
        app_commands.Choice(name="resources", value="resources"),
    ])
    async def macro_mode(interaction: discord.Interaction, mode: str):
        """Set macro mode"""
        try:
            success, message = update_setting("macro_mode", mode)
            if not success:
                await interaction.response.send_message("❌ Could not save the macro mode.")
                return

            _refresh_app()
            await interaction.response.send_message(f"🔄 Macro mode set to {dict(MACRO_MODE_OPTIONS)[mode]}!\n{message}")
        except Exception:
            await interaction.response.send_message("❌ Could not complete the macro mode update.")

    @bot.tree.command(name="help", description="Show available commands")
    @requires_discord_permission("public_info")
    async def help_command(interaction: discord.Interaction):
        """Show available commands"""
        embed = discord.Embed(title="BSS Macro Discord Bot", description="Available Commands:", color=0x0099ff)

        embed.add_field(name="**Basic Controls**", value="`/ping` - Check if bot is online\n`/start` - Start the macro\n`/stop` - Stop the macro\n`/panel` - Post buttons that control the macro\n`/standby [duration]` - Stop, quit Roblox, and keep the Mac awake. Use 30m or 1h 30m; repeat to disable\n`/pause` - Pause the macro\n`/resume` - Resume the macro\n`/status` - Get macro status and current task\n`/reroll` - Reroll Auto Field Boost\n`/rejoin` - Make macro rejoin game\n`/skipserver` - Skip the current private-server join\n`/screenshot` - Get screenshot\n`/settings` - Open settings panel\n`/hiveslot <1-6>` - Change hive slot number\n`/shiftlock <on/off/toggle>` - Control shift lock", inline=False)

        embed.add_field(name="**Field Management**", value="`/fields` - View field configuration\n`/field <field> <true/false>` - Enable or disable a field\n`/swapfield <current> <new>` - Swap one field for another (new can be any field)", inline=False)

        embed.add_field(name="**Quest Management**", value="`/quests` - View quest configuration\n`/quest <quest> <true/false>` - Enable or disable a quest", inline=False)

        embed.add_field(name="**Macro Mode**", value="`/macromode <normal/alt/quests/field/bug runs/boost/resources>` - Set macro mode. Alt mode only gathers slot 1 and ignores the task list and automatic gather interrupts.", inline=False)

        embed.add_field(name="**Other Settings**", value="`/setting <name> [value]` - Show or change one on/off or number setting", inline=False)

        embed.add_field(name="**Collectibles**", value="`/collectibles` - View collectibles\n`/collectible <item> <true/false>` - Enable or disable collectible", inline=False)

        embed.add_field(name="**Planters**", value="`/plantertimers` - View active planter timers\n`/planterreset <planter>` - Reset the timer for one active enabled planter\n`/collectplanter <planter>` - Interrupt the macro and collect one active planter", inline=False)

        embed.add_field(name="**Do It Now**", value="`/runtask <task>` - Interrupt the macro and run one task, even if it is turned off\n`/gather <field> [minutes/infinite]` - Interrupt the macro and gather in a field", inline=False)

        embed.add_field(name="**Mob Runs**", value="`/mobs` - View mob configuration\n`/mob <mob> <true/false>` - Enable or disable mob run", inline=False)

        embed.add_field(name="**Profile Management**", value="`/swapprofile <name>` - Switch to a different profile (macro must be stopped)\n`/backupserver [slot] [link]` - Show, set or clear the backup private servers", inline=False)

        embed.add_field(name="**Status & Monitoring**", value="`/status` - Get macro status and current task\n`/tasklist` - Show enabled task order, current task, and next task\n`/movetask <task> <position>` - Move a task in the task list\n`/enabletask <task>` / `/disabletask <task>` - Turn a task on or off\n`/cooldowns` - Show when each enabled collectible and machine is ready\n`/cooldownreset <item>` - Make the macro try an item again now\n`/players` - Get a picture of the player list\n`/logs` - Show recent macro actions\n`/battery` - Check battery status\n`/performance` - Show CPU and RAM usage\n`/stream <enable/disable/status>` - Control stream\n`/streamurl` - Get stream URL\n`/hourlyreport` - Generate and send the hourly report\n`/session` - Generate and send the final session report\n`/interactivereport` - Get a link to the interactive hourly and session report", inline=False)
        
        embed.add_field(name="**Advanced**", value="`/amulet <keep/replace>` - Choose amulet action\n`/close <both/roblox/macro>` - Close both, Roblox only, or macro only", inline=False)

        embed.add_field(
            name="**Alt Sync Compatibility**",
            value=TAD_ALT_SYNC_HELP_SUMMARY,
            inline=False,
        )

        embed.add_field(name="**Current Task**", value="`/skip` - Skip the current task\n`/reset` - Reset the character, convert and try the current task again\n`/finditem <item>` - Send a screenshot of an item in the inventory\n`/usehotbar <1-7>` - Use a hotbar slot", inline=False)

        embed.add_field(name="**More**", value="`/materialsneeded [item] [amount]` - Materials for a Blender item or the whole queue\n`/nectar` - Show nectar percentages\n`/goostatus` - Show which fields use goo\n`/enablegoo <field>` / `/disablegoo <field>` - Turn goo on or off for a field\n`/privateserver [link]` - Show or set the private server\n`/ssa <go/approve/deny/end>` - Answer or end the SSA Roller\n`/mute` / `/unmute` - Mute or unmute the Mac", inline=False)

        permission_lines = [
            f"**{data['label']}**: `{data['setting']}`"
            for data in DISCORD_COMMAND_PERMISSION_CATEGORIES.values()
        ]
        embed.add_field(
            name="**Permission Categories**",
            value="\n".join(permission_lines) + "\nThe bot's owner can use every command. Add Discord user IDs to allow other people. Anyone can use Public Info while it is blank.",
            inline=False,
        )

        if prefixMode:
            embed.add_field(name="**Tools**", value=f"`{legacyCommands.PREFIX}bee <keep/reroll> <number>` - Answer the Auto Gifted Basic Bee tool's keep-or-reroll question", inline=False)
            for index, field in enumerate(embed.fields):
                value = field.value.replace("Post buttons that control the macro", "Its buttons need slash commands, so this only shows the status")
                embed.set_field_at(index, name=field.name, value=value.replace("`/", f"`{legacyCommands.PREFIX}"), inline=field.inline)
        await interaction.response.send_message(embed=embed)


    @bot.tree.command(name = "hourlyreport", description = "Send the hourly report")
    @requires_discord_permission("reports")
    async def hourlyReport(interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            setdat = get_cached_settings()

            def _generate():
                # imported here so the bot process doesn't load cv2/OCR at startup
                from modules.reports.hourly import HourlyReport
                from modules.reports.buffs import BuffDetector
                from modules.screen.robloxWindow import RobloxWindowBounds

                rw = RobloxWindowBounds()
                try:
                    rw.setRobloxWindowBounds()
                except Exception:
                    # Non-fatal: continue with default bounds
                    pass

                bd = BuffDetector(rw)
                hr = HourlyReport(buffDetector=bd, time_format=setdat.get("hourly_report_time_format", 24))

                hr.loadHourlyReportData()

                # Generate the image (saves to hourlyReport.png)
                # A stopped session ended when its stats were last saved, not now
                hr.generateHourlyReport(setdat, endedAt=hr.snapshotSavedAt if run.value == 3 else None)
                return hr

            hr = await asyncio.get_running_loop().run_in_executor(None, _generate)
            embed_fields = getattr(hr, "lastEmbedFields", None)
            if embed_fields:
                embed = discord.Embed(title="Hourly Report", color=0x9966FF)
                for f in embed_fields:
                    embed.add_field(name=f["name"], value=f["value"], inline=f.get("inline", False))
                embed.set_image(url="attachment://hourlyReport.png")
                await interaction.followup.send(embed=embed, file=discord.File("hourlyReport.png"))
            else:
                await interaction.followup.send(file=discord.File("hourlyReport.png"))

            # Separate Item Monitor report when enabled
            if setdat.get("item_monitor", True):
                try:
                    def _item_report(snapshot):
                        from modules.reports.item_monitor import generate_item_report
                        return generate_item_report(snapshot, setdat, report_type="hourly")
                    snapshot = getattr(hr, "itemMonitorSnapshot", None)
                    if snapshot and snapshot.get("collected_items"):
                        path, item_fields = await asyncio.get_running_loop().run_in_executor(None, _item_report, snapshot)
                        if path and os.path.exists(path):
                            embed = discord.Embed(title="Item Monitor", color=0x9966FF)
                            if item_fields:
                                for f in item_fields:
                                    embed.add_field(name=f["name"], value=f["value"], inline=f.get("inline", False))
                            embed.set_image(url="attachment://itemReport.png")
                            await interaction.followup.send(embed=embed, file=discord.File(path, filename="itemReport.png"))
                except Exception as item_err:
                    await interaction.followup.send(f"⚠️ Hourly report sent, but item report failed: {item_err}")

        except Exception as e:
            await interaction.followup.send(f"❌ Error generating hourly report: {str(e)}")

    @bot.tree.command(name = "session", description = "Generate and send the final session report")
    @requires_discord_permission("reports")
    async def sessionReport(interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            setdat = get_cached_settings()

            def _final_report():
                from modules.reports.final import FinalReport
                report = FinalReport()
                return report, report.generateFinalReport(setdat)

            finalReportObj, sessionStats = await asyncio.get_running_loop().run_in_executor(None, _final_report)

            if sessionStats and os.path.exists("finalReport.png"):
                embed_fields = getattr(finalReportObj, "lastEmbedFields", None)
                if embed_fields:
                    embed = discord.Embed(title="Session Report", color=0x9966FF)
                    for f in embed_fields:
                        embed.add_field(name=f["name"], value=f["value"], inline=f.get("inline", False))
                    embed.set_image(url="attachment://finalReport.png")
                    await interaction.followup.send(embed=embed, file=discord.File("finalReport.png"))
                else:
                    await interaction.followup.send(file=discord.File("finalReport.png"))

                # Separate Item Monitor report when enabled
                item_path = getattr(finalReportObj, "lastItemReportPath", None)
                if item_path and os.path.exists(item_path):
                    embed = discord.Embed(title="Item Monitor", color=0x9966FF)
                    item_fields = getattr(finalReportObj, "lastItemEmbedFields", None)
                    if item_fields:
                        for f in item_fields:
                            embed.add_field(name=f["name"], value=f["value"], inline=f.get("inline", False))
                    embed.set_image(url="attachment://itemReport.png")
                    await interaction.followup.send(embed=embed, file=discord.File(item_path, filename="itemReport.png"))
            else:
                await interaction.followup.send("❌ Failed to generate final session report - no data available.")

        except Exception as e:
            await interaction.followup.send(f"❌ Error generating final session report: {str(e)}")

        
    try:
        bot.run(token)
    except discord.errors.LoginFailure:
        terminal.error("Discord bot could not start: the bot token you entered is invalid.")
        app_log.tell("Discord bot", "It could not start because the bot token is wrong. Check it in Config.", "red", every=3600)
    except discord.errors.PrivilegedIntentsRequired:
        terminal.error("Discord bot could not start: turn on Message Content Intent for the bot in the Discord Developer Portal.")
        app_log.tell("Discord bot", "It could not start. Turn on Message Content Intent for it in the Discord Developer Portal.", "red", every=3600)
