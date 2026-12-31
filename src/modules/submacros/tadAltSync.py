import json
import os
import threading
import time
import urllib.request

from modules.logging import terminal
from modules.misc import settingsManager
from modules.submacros import macroLink, patternSync
from modules.misc.macro_profile import fileLock, readFile, replaceFile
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


def record_material_request(settings, webhook_id, created, linked=False):
    # the link has already checked the key, so only a webhook has to be the configured one
    if not linked and (not webhook_id or str(webhook_id) != str(settings.get("alt_material_webhook_id", "")).strip()):
        return
    if settings.get("macro_mode") != "alt" and not is_field_alt(settings):
        return
    now = time.time()
    if not -30 <= now - created < 30:
        terminal.warn(f"Ignored a material request that looks {now - created:.0f}s old. If it was just sent, check this computer's clock.")
        return
    created = min(now, created)  # Discord's time is in the future when this computer's clock runs behind
    settingsManager.loadCurrentProfile()
    seen = _load_alt_buff_states()
    profile = settingsManager.getCurrentProfile()
    mine = seen.get(profile)
    if not isinstance(mine, dict):
        mine = {}
    previous = mine.get("materials")
    if isinstance(previous, (int, float)) and previous >= created:
        return
    mine["materials"] = created
    seen[profile] = mine
    settingsManager.saveUserLiteral(ALT_BUFF_STATES_FILE, seen)


def active_alt_buff_states():
    """Alt side: the host buff states the current profile heard about within the TTL. Another profile's states are never included."""
    settingsManager.loadCurrentProfile()
    states = _load_alt_buff_states().get(settingsManager.getCurrentProfile())
    if not isinstance(states, dict):
        return set()
    now = time.time()
    return {state for state, at in states.items() if _fresh(at, now) and (state != "materials" or now - at < 30)}

ALT_NUMBERS = (1, 2, 3)
# The fixed hold a command block leaves between ?set and ?start, and the part of a restart after a cancelled
# manual send that lets the alt finish its stop cleanup before ?start.
START_HOLD_SECONDS = 2
# Pattern override settings for the boost fields that have one.
FIELD_PATTERN_SETTINGS = {
    "pine tree": "tad_alt_pine_pattern",
    "bamboo": "tad_alt_bamboo_pattern",
    "blue flower": "tad_alt_blue_flower_pattern",
}


def status_path():
    return os.path.join(settingsManager.getProjectRoot(), "src", "data", "user", "tad_alt_status.json")


def _lock(name):
    """A lock shared by the app, the macro and every thread. "status" guards the status file and
    "commands" makes one stop/set/start block finish before another process's block begins."""
    path = f"{status_path()}.{name}.lock"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return fileLock(path)


def read_status():
    """Last command batch sent to each alt: {"1": {"field", "sent", "at"}}. Empty if none was recorded."""
    try:
        data = json.loads(readFile(status_path()))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def enabled_alt_webhooks(settings):
    """The alts a profile has switched on and given a webhook, as (number, url)."""
    if not settings.get("tad_alt_sync_enabled", False):
        return []
    webhooks = []
    for number in ALT_NUMBERS:
        if not settings.get(f"tad_alt_{number}_enabled", False):
            continue
        url = str(settings.get(f"tad_alt_{number}_webhook", "") or "").strip()
        if url:
            webhooks.append((number, url))
    return webhooks


class TadAltSync:
    """Synchronize Discord-remote-controlled alt macros with field boosts."""

    def __init__(self, settings, logger=None, use_glitter=None):
        self.settings = settings
        self.logger = logger
        self.use_glitter = use_glitter
        self._generation = 0
        self.finished_field_boost = None
        self.current_field = None  # boosted field the alts were last sent to; None once they are back on the default field
        self._lock = threading.Lock()
        self._buff_lock = threading.Lock()
        self._buff_states = {}  # state -> (last sent value, time it was sent)
        self._stop_init_pending = False
        self._manual_sends = set()
        self._manual_stopped = {}  # url -> alt number of a normal-mode manual send that has sent ?stop
        self._last_init = (0, set())  # generation and webhook urls of the newest initialize_alts
        self._last_stop_at = None  # when the newest ?stop finished sending

    def update_settings(self, settings):
        self.settings = settings

    def cancel(self):
        """Drop every delayed command, restart timer and pending app sync."""
        with self._lock:
            self._generation += 1
            self.current_field = None
            self.finished_field_boost = None
            self._stop_init_pending = False
            self._manual_sends.clear()

    @property
    def stop_init_pending(self):
        """True while an app restart of the alts is still running: the Stop restart, or the
        profile switch that replaced it."""
        with self._lock:
            return self._stop_init_pending

    @property
    def manual_send_pending(self):
        """True while a non-Alt manual Send To Field is still running."""
        with self._lock:
            return bool(self._manual_sends)

    @property
    def manual_stopped_targets(self):
        """Normal-mode manual sends that have already sent ?stop, as (number, url). Taking them hands them
        to the caller: the target is restarted once, and the record cannot outlive the switch that read it."""
        enabled = {url for _, url in self._enabled_webhooks()}
        with self._lock:
            recorded = self._manual_stopped
            self._manual_stopped = {}
        return [(number, url) for url, number in recorded.items() if url in enabled]

    @staticmethod
    def _write_status(changes, expected=None):
        """Merge {alt number: {key: value}} into the status file the app and the macro process share.
        With expected, apply only while each alt's manual_at still equals the timestamp this send wrote.
        Returns False if the status file could not be written."""
        try:
            with _lock("status"):
                data = read_status()
                if expected:
                    for number, held_at in expected.items():
                        entry = data.get(str(number))
                        if not isinstance(entry, dict) or entry.get("manual_at") != held_at:
                            return True
                for number, change in changes.items():
                    entry = data.get(str(number))
                    data[str(number)] = {**(entry if isinstance(entry, dict) else {}), **change}
                path = status_path()
                temp = f"{path}.{os.getpid()}.tmp"
                with open(temp, "w", encoding="utf-8") as file:
                    json.dump(data, file)
                replaceFile(temp, path)
        except OSError:
            return False
        return True

    def _record_status(self, webhooks, field, failures):
        """Remember what each alt was last sent. Discord accepting the message is all this can confirm;
        the alt never reports back over a webhook."""
        now = time.time()
        self._write_status({number: {"field": field, "sent": number not in failures, "at": now} for number, _ in webhooks})

    @staticmethod
    def _unheld(webhooks, since):
        """The alts a pending restore may still move: those not sent to a field by hand since `since`."""
        status = read_status()
        return [
            (number, url) for number, url in webhooks
            if not (isinstance(status.get(str(number)), dict) and status[str(number)].get("manual_at", 0) > since)
        ]

    def _enabled_webhooks(self):
        return enabled_alt_webhooks(self.settings)

    @staticmethod
    def _post_command(url, command):
        if macroLink.is_address(url):
            macroLink.send_command(url, command)
            return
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
        """Where buff states go: the alt sync webhooks, and the field alt webhook when this is the main."""
        webhooks = self._enabled_webhooks()
        url = str(self.settings.get("field_alt_webhook", "") or "").strip()
        if self.settings.get("account_role") == "main" and url and url not in [u for _, u in webhooks]:
            webhooks.append(("field alts", url))
        return webhooks

    def request_materials(self):
        targets = self._buff_state_webhooks()
        if not targets:
            terminal.warn("No enabled Alt Sync or field alt webhooks for material requests.")
            return
        failures = self._send_all(targets, "?materials")
        if failures:
            terminal.warn(f"Could not request materials from alts: {failures}")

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

    def _field_pattern_settings(self, field):
        """The pattern chosen for a boost field, or nothing when the alt keeps its own pattern."""
        key = FIELD_PATTERN_SETTINGS.get(" ".join(str(field).lower().split()))
        pattern = str(self.settings.get(key, "default") or "default").strip() if key else "default"
        return {} if pattern.lower() == "default" else {"shape": pattern}

    def _generation_is_current(self, generation):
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

    def _restart_after_abort(self, webhooks, restart_delay, stopped_at):
        """Start alts that a cancelled manual send left stopped. The normal block sends ?start at
        tad_alt_restart_delay + START_HOLD_SECONDS after ?stop, and the alt ignores ?start until its own stop
        cleanup has set run.value = 3 (discordBot.py's action == "start" handler), so wait out the rest of that same span. The cancel
        already won, so a newer generation must not cut this wait short."""
        remaining = restart_delay + START_HOLD_SECONDS - (time.monotonic() - stopped_at)
        if remaining > 0:
            time.sleep(remaining)
        failures = self._send_all(webhooks, "?start")
        if failures:
            self._log("Alt Sync", f"Could not restart alt(s): {', '.join(map(str, failures))}", "red")

    def restart_after_cancel(self, webhooks, restart_delay):
        """Start alts a cancelled Stop restart left stopped, without sending them to a field.

        Alt Mode never runs the initialize_alts that every other mode runs on Stop, and a replacement
        only commands the new profile's webhooks, so the old targets need their own ?start. The wait
        covers the alt's stop cleanup: it ignores ?start until that has finished, so measure it from
        when the ?stop POST finished, not from the switch, which a slow POST can outlast.
        """
        if not webhooks:
            return
        wait = max(0.0, float(restart_delay)) + START_HOLD_SECONDS
        with self._lock:
            scheduled = self._generation

        def start():
            # Wait from when ?stop actually finished: a slow POST can outlast the switch, and a stop
            # still in flight has no finish time yet.
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                with self._lock:
                    stopped_at = self._last_stop_at
                if stopped_at is not None:
                    deadline = stopped_at + wait
                    break
                time.sleep(0.05)
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
            with self._lock:
                init_generation, init_urls = self._last_init
            # A later replacement already starts the URLs it commands; do not start them twice.
            targets = webhooks if init_generation <= scheduled else [
                (number, url) for number, url in webhooks if url not in init_urls
            ]
            if not targets:
                return
            with _lock("commands"):
                # A stop POST can outlast the poll above: the cancelled block released the lock as soon
                # as ?stop finished. The alt ignores ?start until its cleanup has had the full delay, so
                # wait the rest of it here, from when ?stop actually finished.
                with self._lock:
                    stopped_at = self._last_stop_at
                if stopped_at is not None:
                    remaining = stopped_at + wait - time.monotonic()
                    if remaining > 0:
                        time.sleep(remaining)
                failures = self._send_all(targets, "?start")
            if failures:
                self._log("Alt Sync", f"Could not restart alt(s): {', '.join(map(str, failures))}", "red")

        threading.Thread(target=start, name="tad-alt-sync-recover", daemon=True).start()

    def _change_field(self, webhooks, field, generation, apply_default_settings=False, held_since=None, manual_alt=None, manual_held_at=None):
        """Send stop/set/start as one command block; return None if a newer generation takes over.
        The block runs under a lock shared with the other process, so a manual send and a boost or restore never
        interleave. With held_since, alts sent by hand since then are left out, checked once the lock is held.
        A manual send cancelled after ?stop starts its alt again at tad_alt_restart_delay + START_HOLD_SECONDS: no
        newer block follows it, and Alt Mode skips the initialize_alts that every other mode runs on Start or Stop.
        The lock stays held across that wait, so no other block can put its ?stop between this one's ?stop and
        ?start."""
        field = " ".join(str(field or "").replace("_", " ").split())
        with _lock("commands"):
            if not self._generation_is_current(generation):
                return None
            if held_since is not None:
                webhooks = self._unheld(webhooks, held_since)
                if not webhooks:
                    return None
            if manual_alt is None:
                # these alts start their patterns together; a manual send has nobody to wait for
                patternSync.arm(self.settings, field, len(webhooks))
            mode =str(self.settings.get("macro_mode", "normal") or "normal").strip().lower()
            restart_delay = max(0, float(self.settings.get("tad_alt_restart_delay", 10) or 0))
            stopped_at = None
            restart_stopped = False
            try:
                self._last_stop_at = None  # a stop in flight has no finish time to wait from yet
                if manual_alt is not None and mode != "alt":
                    # A normal-mode manual send cancelled after this ?stop is not restarted by the worker or by
                    # Alt Mode startup; a profile switch reads these targets and starts them again.
                    with self._lock:
                        for number, url in webhooks:
                            self._manual_stopped[url] = number
                failures = self._send_all(webhooks, "?stop")
                # Only a manual send in Alt Mode is left stopped for good: a boost or restore is followed by a
                # newer block, and every other mode starts the alts itself on Start or Stop.
                restart_stopped = manual_alt is not None and mode == "alt"
                stopped_at = time.monotonic()
                self._last_stop_at = stopped_at
                if not self._wait_for_command_delay(restart_delay, generation):
                    return None
                failures.extend(self._send_all(webhooks, f"?set FieldName1 {field.title()}"))
                if not self._generation_is_current(generation):
                    return None
                # Boost-field patterns apply to boost-triggered moves, not a manual Send To Field.
                gather_settings = self._default_gather_settings() if apply_default_settings else (
                    {} if manual_alt is not None else self._field_pattern_settings(field)
                )
                if gather_settings:
                    payload = json.dumps(gather_settings, separators=(",", ":"))
                    failures.extend(self._send_all(webhooks, f"?set AltGatherSettings {payload}"))
                    if not self._generation_is_current(generation):
                        return None
                if not self._wait_for_command_delay(START_HOLD_SECONDS, generation):
                    return None
                restart_stopped = False  # this block starts the alts itself
                failures.extend(self._send_all(webhooks, "?start"))
                if manual_alt is not None:
                    with self._lock:
                        for _, url in webhooks:
                            self._manual_stopped.pop(url, None)
                failures = sorted(set(failures))
                self._record_status(webhooks, field, failures)
                if manual_alt is not None and manual_held_at is not None and failures:
                    self._write_status({manual_alt: {"manual_at": 0}}, expected={manual_alt: manual_held_at})
                return failures
            finally:
                if manual_alt is not None and mode != "alt":
                    # The switch takes these when it reads them; anything still here was not consumed
                    # (a Start, a boost, an exception), so it must not outlive this block.
                    with self._lock:
                        for _, url in webhooks:
                            self._manual_stopped.pop(url, None)
                if restart_stopped:
                    self._restart_after_abort(webhooks, restart_delay, stopped_at)

    def initialize_alts(self, stop_pending=False):
        """Schedule enabled alts to start without blocking host startup. stop_pending marks an app
        restart (the Stop restart or the switch that replaced it) so a profile switch during its
        delay can replace it with the newly selected profile's settings."""
        with self._lock:
            self._generation += 1
            self.current_field = None
            self._stop_init_pending = bool(stop_pending)
            self._manual_sends.clear()
            generation = self._generation
        webhooks = self._enabled_webhooks()
        if not webhooks:
            # Only field alts to tell: nothing to start, but their buff states still end with the host
            threading.Thread(target=self.clear_buff_states, name="tad-alt-sync-clear-buffs", daemon=True).start()
            with self._lock:
                if generation == self._generation:
                    self._stop_init_pending = False
            return False
        with self._lock:
            self._last_init = (generation, {url for _, url in webhooks})
        default_field = str(self.settings.get("tad_alt_default_field", "pine tree") or "pine tree").strip()
        thread = threading.Thread(
            target=self._initialize_alts,
            args=(webhooks, default_field, generation),
            name="tad-alt-sync-initialize",
            daemon=True,
        )
        try:
            thread.start()
        except RuntimeError:
            with self._lock:
                if generation == self._generation:
                    self._stop_init_pending = False
            raise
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
                self._log("Alt Sync", f"Could not initialize alt(s): {', '.join(map(str, failures))}", "red")
            else:
                self._log("Alt Sync", f"Alt(s) started in {default_field.title()}", "bright green")
        except Exception:
            self._log("Alt Sync", "Could not initialize alt(s)", "red")
        finally:
            with self._lock:
                if generation == self._generation:
                    self._stop_init_pending = False

    def send_to_field(self, number, field):
        """Send one alt to a field now. Returns an error message, or None once the commands are on their way.
        The alt keeps the field until the next boost. This runs in the app process, so the macro's pending restore
        can't be cancelled from here; the hold written below makes it skip this alt."""
        field = " ".join(str(field or "").lower().replace("_", " ").split())
        if field not in settingsManager.loadFields():
            return f"Unknown field: {field or 'none'}"
        webhooks = [entry for entry in self._enabled_webhooks() if entry[0] == number]
        if not webhooks:
            return f"Alt {number} is off, has no webhook, or Alt Sync is off."
        held_at = time.time()
        manual_token = None
        with self._lock:
            generation = self._generation
            if str(self.settings.get("macro_mode", "normal") or "normal").strip().lower() != "alt":
                manual_token = object()
                self._manual_sends.add(manual_token)
        if not self._write_status({number: {"manual_at": held_at}}):
            if manual_token is not None:
                with self._lock:
                    self._manual_sends.discard(manual_token)
            return f"Could not save the alt {number} hold, so nothing was sent."
        try:
            threading.Thread(target=self._send_to_field, args=(webhooks, field, held_at, generation, manual_token), name="tad-alt-sync-send", daemon=True).start()
        except RuntimeError:
            if manual_token is not None:
                with self._lock:
                    self._manual_sends.discard(manual_token)
            raise
        return None

    def _send_to_field(self, webhooks, field, manual_held_at, generation, manual_token=None):
        number = webhooks[0][0]
        try:
            failures = self._change_field(webhooks, field, generation=generation, manual_alt=number, manual_held_at=manual_held_at)
        except Exception:
            failures = [number for number, _ in webhooks]
            self._write_status({number: {"manual_at": 0}}, expected={number: manual_held_at})
        finally:
            if manual_token is not None:
                with self._lock:
                    self._manual_sends.discard(manual_token)
        if failures is None:
            # A newer Start took over. Release only this request's hold, and do not log a send that never happened.
            self._write_status({number: {"manual_at": 0}}, expected={number: manual_held_at})
            return
        if failures:
            self._log("Alt Sync", f"Could not send alt {number} to {field.title()}", "red")
        else:
            self._log("Alt Sync", f"Alt {number} sent to {field.title()}", "bright green")

    def sync_to_boost(self, field, extend_with_glitter=None, extension_duration=0, claimed_at=None):
        webhooks = self._enabled_webhooks()
        field = str(field or "").strip().lower()
        if not webhooks or not field:
            return False

        with self._lock:
            self._generation += 1
            generation = self._generation
            self.current_field = field
        boost_at = time.time()

        failures = self._change_field(webhooks, field, generation=generation)
        if failures is None:
            return False
        if failures:
            self._log("Alt Sync", f"Could not update alt(s): {', '.join(map(str, failures))}", "red")
        else:
            self._log("Alt Sync", f"Alt(s) moved to {field.title()}", "bright green")

        duration = max(0, float(self.settings.get("tad_alt_boost_duration", 900) or 0))
        if extend_with_glitter is None:
            extend_with_glitter = bool(self.settings.get("tad_alt_glitter_extend_enabled", False))
        slot = glitter_slot(self.settings, "tad_alt_glitter_slot")
        glitter_fields = [" ".join(str(name).lower().replace("_", " ").split()) for name in self.settings.get("tad_alt_glitter_fields", []) or []]
        if glitter_fields and field not in glitter_fields:
            extend_with_glitter = False  # this boost field is not one the user wants extended
        lead = max(0.0, float(self.settings.get("tad_alt_glitter_lead_seconds", 5) or 0))
        thread = threading.Thread(
            target=self._restore_after_boost,
            args=(generation, duration, extend_with_glitter, slot, extension_duration, lead, boost_at, claimed_at),
            name="tad-alt-sync-restore",
            daemon=True,
        )
        thread.start()
        return True

    def _restore_after_boost(self, generation, duration, extend_with_glitter=False, glitter_slot=1, extension_duration=0, lead=5, boost_at=0, claimed_at=None):
        glitter_used = False
        if extend_with_glitter and self.use_glitter is not None:
            # Glitter goes on `lead` seconds before the boost ends and restarts the boost, so the alts stay for a second duration.
            # Moving the alts took over 10 seconds of the boost, so count from the claim.
            lead = min(lead, duration)
            left = (claimed_at or boost_at) + duration - lead - time.time()
            if not self._wait_for_command_delay(left, generation):
                return
            # an alt boost nobody is on is not worth a Glitter, so skip it when every alt was moved by hand
            if self._unheld(self._enabled_webhooks(), boost_at):
                try:
                    used_slot = self.use_glitter(glitter_slot)
                    glitter_used = True
                    self._log(
                        "Alt Sync",
                        f"Used Glitter from {glitter_slot_label(used_slot)}; extending the alt boost assignment",
                        "bright green",
                    )
                except Exception:
                    self._log("Alt Sync", "Could not use Glitter; using the normal boost duration", "red")
            if not self._wait_for_command_delay(duration + lead if glitter_used else lead, generation):
                return
        elif callable(extension_duration):
            # The field booster tries Glitter independently. Don't wait past the assignment for a result.
            deadline = time.monotonic() + duration
            if not self._wait_for_command_delay(duration, generation):
                return
            with self._lock:
                if generation != self._generation:
                    return
                remaining = deadline + extension_duration() - time.monotonic()
            if remaining > 0 and not self._wait_for_command_delay(remaining, generation):
                return
        elif not self._wait_for_command_delay(duration + max(0, extension_duration), generation):
            return
        with self._lock:
            if generation != self._generation:
                return
            self.current_field = None

        webhooks = self._enabled_webhooks()
        if not webhooks:
            return
        default_field = str(self.settings.get("tad_alt_default_field", "pine tree") or "pine tree").strip()
        # An alt sent to a field by hand since the boost began stays there until the next boost.
        failures = self._change_field(
            webhooks, default_field, apply_default_settings=True, generation=generation, held_since=boost_at
        )
        if failures is None:
            return
        if failures:
            self._log("Alt Sync", f"Could not restore alt(s): {', '.join(map(str, failures))}", "red")
        else:
            self._log("Alt Sync", f"Alt(s) returned to {default_field.title()}", "bright green")

    def sync_to_field_boost(self, boost, extended, extension_duration, **kwargs):
        field, _ = boost
        if not extension_duration:
            return self.sync_to_boost(field, **kwargs)

        def extra_seconds():
            self.finished_field_boost = boost
            return extension_duration if extended is not None and extended.is_set() else 0

        return self.sync_to_boost(field, extend_with_glitter=False, extension_duration=extra_seconds, **kwargs)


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
            terminal.warn(f"Could not message the field alts: {error}")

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

_host = None


def app_sync():
    """The app process's instance if a Stop restart or a manual send created it, else None."""
    return _host


def host_sync(settings, logger=None):
    """The app process's own instance. The Stop restart, manual sends and the macro start share it,
    so a new Start cancels a restart that is still waiting."""
    global _host
    if _host is None:
        _host = TadAltSync(settings, logger)
    else:
        _host.update_settings(settings)
        if logger is not None:
            _host.logger = logger
    return _host
