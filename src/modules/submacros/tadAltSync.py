import json
import threading
import time
import urllib.request

from modules.misc import settingsManager
from modules.misc.settings_defaults import glitter_slot, glitter_slot_label

# Main-account buff states the host can send to Fuzzy alts as `?buff <state> on|off`, and the hotbar
# "Use When" value that waits for each one.
ALT_BUFF_STATE_USE_WHEN = {"main_gummyball": "gummyball", "main_boost": "boost"}
# The host repeats an active state this often. An alt drops a state it has not heard about for the TTL,
# so a paused, crashed or stopped host never leaves a state stuck on.
ALT_BUFF_STATE_HEARTBEAT = 30
ALT_BUFF_STATE_TTL = 90
ALT_BUFF_STATES_FILE = "alt_buff_states.txt"


def _fresh(at, now):
    return isinstance(at, (int, float)) and 0 <= now - at <= ALT_BUFF_STATE_TTL


def _load_alt_buff_states():
    """The saved {profile: {state: last time the host said it was on}}. The bot and the macro share it by profile name."""
    try:
        seen = settingsManager.loadUserLiteral(ALT_BUFF_STATES_FILE)
    except Exception:
        return {}
    return seen if isinstance(seen, dict) else {}


def record_alt_buff_state(state, active):
    """Alt side: remember, for the current profile, when the host last said `state` was active."""
    if state not in ALT_BUFF_STATE_USE_WHEN.values():
        return
    settingsManager.loadCurrentProfile()
    profile = settingsManager.getCurrentProfile()
    now = time.time()
    seen = _load_alt_buff_states()
    # Drop every stale entry, so profiles that were deleted or renamed don't pile up
    seen = {name: {s: at for s, at in states.items() if _fresh(at, now)} for name, states in seen.items() if isinstance(states, dict)}
    mine = seen.setdefault(profile, {})
    if active:
        mine[state] = now
    else:
        mine.pop(state, None)
    settingsManager.saveUserLiteral(ALT_BUFF_STATES_FILE, {name: states for name, states in seen.items() if states})


def active_alt_buff_states():
    """Alt side: the host buff states the current profile heard about within the TTL. Another profile's states are never included."""
    settingsManager.loadCurrentProfile()
    states = _load_alt_buff_states().get(settingsManager.getCurrentProfile())
    if not isinstance(states, dict):
        return set()
    now = time.time()
    return {state for state, at in states.items() if _fresh(at, now)}


class TadAltSync:
    """Synchronize Discord-remote-controlled TAD alt macros with field boosts."""

    def __init__(self, settings, logger=None, use_glitter=None):
        self.settings = settings
        self.logger = logger
        self.use_glitter = use_glitter
        self._generation = 0
        self.current_field = None  # boosted field the alts were last sent to; None once they are back on the default field
        self._lock = threading.Lock()
        self._command_lock = threading.Lock()
        self._buff_lock = threading.Lock()
        self._buff_states = {}  # state -> (last sent value, time it was sent)

    def update_settings(self, settings):
        self.settings = settings

    def _enabled_webhooks(self):
        if not self.settings.get("tad_alt_sync_enabled", False):
            return []
        webhooks = []
        for number in (1, 2):
            if not self.settings.get(f"tad_alt_{number}_enabled", False):
                continue
            url = str(self.settings.get(f"tad_alt_{number}_webhook", "") or "").strip()
            if url:
                webhooks.append((number, url))
        return webhooks

    @staticmethod
    def _post_command(url, command):
        body = json.dumps({"content": command}).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json", "User-Agent": "Fuzzy-Macro-TAD-Alt-Sync"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            response.read()

    def _send_all(self, webhooks, command):
        failures = []
        for number, url in webhooks:
            try:
                self._post_command(url, command)
            except Exception:
                failures.append(number)
        return failures

    def _buff_state_webhooks(self):
        """Where buff states go: the TAD alts' webhooks, and the field alt webhook when this is the main."""
        webhooks = self._enabled_webhooks()
        url = str(self.settings.get("field_alt_webhook", "") or "").strip()
        if self.settings.get("account_role") == "main" and url and url not in [u for _, u in webhooks]:
            webhooks.append(("field alts", url))
        return webhooks

    def buff_states_enabled(self):
        return bool(self.settings.get("tad_alt_buff_state_sync", False)) and bool(self._buff_state_webhooks())

    def sync_buff_states(self, states):
        """Tell the alts which buffs are active on the host. `states` holds only states that were actually read.

        Sends a state when it changes and repeats an active one every ALT_BUFF_STATE_HEARTBEAT seconds. Only Fuzzy
        alts (Alt Mode, or field alts of a main) understand `?buff`, so this is off unless the user turns it on.
        """
        if not self.buff_states_enabled():
            return
        now = time.monotonic()
        webhooks = self._buff_state_webhooks()
        if not self._buff_lock.acquire(blocking=False):
            return  # an earlier send is still waiting on a webhook
        try:
            for state, active in states.items():
                if state not in ALT_BUFF_STATE_USE_WHEN.values():
                    continue
                active = bool(active)
                last = self._buff_states.get(state)
                if last is None and not active:
                    continue  # never announced as on, so the alts already treat it as off
                if last is not None and last[0] == active and not (active and now - last[1] >= ALT_BUFF_STATE_HEARTBEAT):
                    continue
                # A missed "on" is repeated by the heartbeat and a missed "off" ends at the alt's TTL.
                self._send_all(webhooks, f"?buff {state} {'on' if active else 'off'}")
                self._buff_states[state] = (active, now)
        finally:
            self._buff_lock.release()

    def clear_buff_states(self):
        """Tell the alts every host buff state is off, e.g. when the host stops."""
        if not self.buff_states_enabled():
            return
        webhooks = self._buff_state_webhooks()
        with self._buff_lock:
            for state in ALT_BUFF_STATE_USE_WHEN.values():
                self._send_all(webhooks, f"?buff {state} off")
            self._buff_states.clear()

    def _log(self, title, description, color):
        if self.logger is not None:
            self.logger.webhook(title, description, color, route_category="boosts")

    def _default_gather_settings(self):
        return {
            "shape": str(self.settings.get("tad_alt_gather_shape", "e_lol") or "e_lol"),
            "size": str(self.settings.get("tad_alt_gather_size", "m") or "m").lower(),
            "width": int(self.settings.get("tad_alt_gather_width", 5) or 5),
            "shift_lock": bool(self.settings.get("tad_alt_gather_shift_lock", False)),
            "field_drift_compensation": bool(self.settings.get("tad_alt_gather_drift_compensation", False)),
            "invert_lr": bool(self.settings.get("tad_alt_gather_invert_lr", False)),
            "invert_fb": bool(self.settings.get("tad_alt_gather_invert_fb", False)),
            "turn": str(self.settings.get("tad_alt_gather_turn", "none") or "none").lower(),
            "turn_times": int(self.settings.get("tad_alt_gather_turn_times", 1) or 1),
            "start_location": str(self.settings.get("tad_alt_gather_start_location", "center") or "center").lower(),
            "distance": int(self.settings.get("tad_alt_gather_distance", 1) or 1),
            "goo": bool(self.settings.get("tad_alt_gather_goo", False)),
            "goo_interval": int(self.settings.get("tad_alt_gather_goo_interval", 3) or 3),
        }

    def _generation_is_current(self, generation):
        if generation is None:
            return True
        with self._lock:
            return generation == self._generation

    def _wait_for_command_delay(self, seconds, generation):
        deadline = time.monotonic() + max(0.0, float(seconds))
        while self._generation_is_current(generation):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            time.sleep(min(0.25, remaining))
        return False

    def _change_field(self, webhooks, field, apply_default_settings=False, generation=None):
        """Send stop/set/start as one command block; return None if a newer generation takes over."""
        field = " ".join(str(field or "").replace("_", " ").split())
        with self._command_lock:
            if not self._generation_is_current(generation):
                return None
            failures = self._send_all(webhooks, "?stop")
            restart_delay = max(0, float(self.settings.get("tad_alt_restart_delay", 10) or 0))
            if not self._wait_for_command_delay(restart_delay, generation):
                return None
            if not self._generation_is_current(generation):
                return None
            failures.extend(self._send_all(webhooks, f"?set FieldName1 {field.title()}"))
            if not self._generation_is_current(generation):
                return None
            if apply_default_settings:
                payload = json.dumps(self._default_gather_settings(), separators=(",", ":"))
                failures.extend(self._send_all(webhooks, f"?set AltGatherSettings {payload}"))
                if not self._generation_is_current(generation):
                    return None
            if not self._wait_for_command_delay(2, generation):
                return None
            if not self._generation_is_current(generation):
                return None
            failures.extend(self._send_all(webhooks, "?start"))
            return sorted(set(failures))

    def initialize_alts(self):
        """Schedule enabled alts to start without blocking host startup."""
        webhooks = self._enabled_webhooks()
        if not webhooks:
            # Only field alts to tell: nothing to start, but their buff states still end with the host
            threading.Thread(target=self.clear_buff_states, name="tad-alt-sync-clear-buffs", daemon=True).start()
            return False
        default_field = str(self.settings.get("tad_alt_default_field", "pine tree") or "pine tree").strip()
        with self._lock:
            generation = self._generation
        thread = threading.Thread(
            target=self._initialize_alts,
            args=(webhooks, default_field, generation),
            name="tad-alt-sync-initialize",
            daemon=True,
        )
        thread.start()
        return True

    def _initialize_alts(self, webhooks, default_field, generation):
        try:
            self.clear_buff_states()
            failures = self._change_field(
                webhooks, default_field, apply_default_settings=True, generation=generation
            )
            if failures is None:
                return
            if failures:
                self._log("TAD Alt Sync", f"Could not initialize TAD alt(s): {', '.join(map(str, failures))}", "red")
            else:
                self._log("TAD Alt Sync", f"TAD alt(s) started in {default_field.title()}", "bright green")
        except Exception:
            self._log("TAD Alt Sync", "Could not initialize TAD alt(s)", "red")

    def sync_to_boost(self, field, extend_with_glitter=None, extension_duration=0):
        webhooks = self._enabled_webhooks()
        field = str(field or "").strip().lower()
        if not webhooks or not field:
            return False

        with self._lock:
            self._generation += 1
            generation = self._generation
            self.current_field = field

        failures = self._change_field(webhooks, field, generation=generation)
        if failures is None:
            return False
        if failures:
            self._log("TAD Alt Sync", f"Could not update TAD alt(s): {', '.join(map(str, failures))}", "red")
        else:
            self._log("TAD Alt Sync", f"TAD alt(s) moved to {field.title()}", "bright green")

        duration = max(0, float(self.settings.get("tad_alt_boost_duration", 900) or 0))
        if extend_with_glitter is None:
            extend_with_glitter = bool(self.settings.get("tad_alt_glitter_extend_enabled", False))
        slot = glitter_slot(self.settings, "tad_alt_glitter_slot")
        thread = threading.Thread(
            target=self._restore_after_boost,
            args=(generation, duration, extend_with_glitter, slot, extension_duration),
            name="tad-alt-sync-restore",
            daemon=True,
        )
        thread.start()
        return True

    def _restore_after_boost(self, generation, duration, extend_with_glitter=False, glitter_slot=1, extension_duration=0):
        glitter_used = False
        if extend_with_glitter and self.use_glitter is not None:
            time.sleep(max(0, duration - 5))
            with self._lock:
                if generation != self._generation:
                    return
            try:
                self.use_glitter(glitter_slot)
                glitter_used = True
                self._log(
                    "TAD Alt Sync",
                    f"Used Glitter from {glitter_slot_label(glitter_slot)}; extending the alt boost assignment",
                    "bright green",
                )
            except Exception:
                self._log("TAD Alt Sync", "Could not use Glitter; using the normal boost duration", "red")
            time.sleep(duration + 5 if glitter_used else min(5, duration))
        else:
            time.sleep(duration + max(0, extension_duration))
        with self._lock:
            if generation != self._generation:
                return
            self.current_field = None

        webhooks = self._enabled_webhooks()
        if not webhooks:
            return
        default_field = str(self.settings.get("tad_alt_default_field", "pine tree") or "pine tree").strip()
        failures = self._change_field(
            webhooks, default_field, apply_default_settings=True, generation=generation
        )
        if failures is None:
            return
        if failures:
            self._log("TAD Alt Sync", f"Could not restore TAD alt(s): {', '.join(map(str, failures))}", "red")
        else:
            self._log("TAD Alt Sync", f"TAD alt(s) returned to {default_field.title()}", "bright green")


# Account roles. The main posts these messages to the field alt webhook, and each
# field alt's Discord bot reads them. Field alts run their normal macro and only
# change which field they gather in.
GO_TO = "Field alts: go to "
GO_TO_END = " for 15m"
STAY_IN = "Field alts: stay in "
STAY_IN_END = " for another 15m"
REVERT_DISLIKED = "Field alts: revert to your normal field, I didn't like the boosted one"
REVERT_UNSEEN = "Field alts: revert to your normal field, I didn't see the boosted one"
REVERT_ENDING = "Field alts: revert to your normal field, the boost is ending and I won't be back"
PREP = "Field alts: the {} booster is ready, so prep the fields for me."
PREP_SECONDS = 10 * 60  # a prep message counts as a main message this far in the future
# booster colour -> (field alt 1's default, field alt 2's field, field alt 3's field)
PREP_FIELDS = {
    "blue": ("pine tree", "blue flower", "bamboo"),
    "white": ("spider", "dandelion", "sunflower"),
    "red": ("pepper", "strawberry", "rose"),
}
# checked in this order when more than one booster is ready
PREP_BOOSTERS = (("blue_booster", "blue"), ("mountain_booster", "white"), ("red_booster", "red"))
MAIN_FIELD_SECONDS = 14.96 * 60  # a field alt gathers the main's field this long after its last message
BOOST_OVER_SECONDS = 15 * 60  # a field alt still in the main's field leaves after this


def is_field_alt(settings):
    return str(settings.get("account_role", "solo") or "solo").startswith("field alt")


def broadcast_to_field_alts(settings, message):
    """Post a message for the field alts. Only the main sends, and without blocking the macro."""
    if settings.get("account_role") != "main":
        return
    url = str(settings.get("field_alt_webhook", "") or "").strip()
    if not url:
        return

    def post():
        try:
            TadAltSync._post_command(url, message)
        except Exception as error:
            print(f"Could not message the field alts: {error}")

    threading.Thread(target=post, name="field-alt-broadcast", daemon=True).start()


def own_gather_field(settings):
    """A field alt's own field: its first enabled gather field."""
    for field, enabled in zip(settings.get("fields", []), settings.get("fields_enabled", [])):
        if enabled and field:
            return field
    return ""


def prep_field(colour, settings):
    """The field a field alt pre-pollinates for the main's booster colour.
    Alt 1 stays in its own field if it is one of the colour's fields, alt 2 avoids alt 1's default."""
    alt1, alt2, alt3 = PREP_FIELDS[colour]
    own = own_gather_field(settings)
    role = str(settings.get("account_role", ""))
    if role.endswith("1"):
        return own if own in PREP_FIELDS[colour] else alt1
    if role.endswith("2"):
        return alt1 if own == alt2 else alt2
    return alt3


def field_alt_update(content, settings, now):
    """Turn a main message into the settings a field alt saves, or None if it isn't one.
    field_alt_move is where the alt should go now; a gather elsewhere stops for it."""
    if content.startswith(GO_TO) and content.endswith(GO_TO_END):
        field = content[len(GO_TO):-len(GO_TO_END)].strip().lower()
        return {"main_boosted_field": field, "main_boosted_field_time": now,
                "field_alt_move": field, "field_alt_move_time": now}
    for colour in PREP_FIELDS:
        if content == PREP.format(colour):
            field = prep_field(colour, settings)
            return {"main_boosted_field": field, "main_boosted_field_time": now + PREP_SECONDS,
                    "field_alt_move": field, "field_alt_move_time": now}
    if content.startswith(STAY_IN) and content.endswith(STAY_IN_END):
        return {"main_boosted_field_time": now}
    if content in (REVERT_DISLIKED, REVERT_UNSEEN, REVERT_ENDING):
        return {"main_boosted_field": "", "main_boosted_field_time": now - 3600,
                "field_alt_move": own_gather_field(settings), "field_alt_move_time": now}
    return None


def main_field_for_alt(settings, now):
    """The main's field a field alt should gather in instead of its own, or None."""
    field = str(settings.get("main_boosted_field", "") or "")
    if is_field_alt(settings) and field and now < float(settings.get("main_boosted_field_time", 0) or 0) + MAIN_FIELD_SECONDS:
        return field
    return None


def field_alt_leave_reason(settings, field, since, now):
    """Why a field alt gathering in field since `since` should stop, or None."""
    move = str(settings.get("field_alt_move", "") or "")
    if move and move != field and float(settings.get("field_alt_move_time", 0) or 0) > since:
        return "Main wants me back in my field" if move == own_gather_field(settings) else "Main wants me to move"
    mainField = str(settings.get("main_boosted_field", "") or "")
    if (mainField == field and field != own_gather_field(settings)
            and now > float(settings.get("main_boosted_field_time", 0) or 0) + BOOST_OVER_SECONDS):
        return "Boost over"
    return None
