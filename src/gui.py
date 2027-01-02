import eel
from functools import lru_cache
from modules.gather_session import PATTERN_FIELDS, unused_pattern_settings
from modules.misc.settings_defaults import PATTERN_SCRIPTS
import gevent
import gevent.lock
from gevent.exceptions import ConcurrentObjectUseError
from geventwebsocket.websocket import WebSocket
import re
import webbrowser
import modules.misc.settingsManager as settingsManager
from modules.misc import hive_colors
import modules.macro.planter_bonus_loot as planterBonusLoot
import modules.misc.planter_clock as planterClock
import modules.macro.planter_plan as planterPlan
import modules.server_list as serverList
import modules.private_servers as privateServers
from modules.misc.docs import docsUrl
from modules.macro.game_data import MAIN_GAME_PLACE_ID, MOB_LOOT_IGNORED_TOKENS, MOB_LOOT_TOKEN_PRIORITY, stickerNames
import os
import modules.misc.update as updateModule
import modules.misc.diagnostics as diagnostics
import modules.misc.modelManager as modelManager
import modules.misc.appBrowser as appBrowser
import modules.screen.mini_window as mini_window
from modules.controls.hotbar_input import HotbarInput, press_options
from modules.misc import hotbar_limit
import modules.controls.mouse as mouseControl
import subprocess
import sys
import ast
import json
import time
import threading
from bottle import abort, hook, request, route, static_file
from modules.submacros.alarms import AlarmClock
from modules.submacros import boostTracker
from modules.submacros.autoGiftedBasicBee import AutoGiftedBasicBeeRunner
from modules.submacros.ssaRoller import SsaRollerRunner
import modules.controls.keyboard as keyboardModule
from modules.macro.hotbar import isSprinklerSlot
from modules.reports import pattern_trips
from modules.reports.buffs import BuffDetector, normalizeHotbarBuffConditions
from modules.screen.robloxWindow import RobloxWindowBounds
import modules.logging.log as logModule
from modules.logging import app_log, failure_recorder, terminal, terminal_log
from modules.submacros import tadAltSync

# eel parses every matching file for eel.expose() at launch. Only these scripts expose
# functions to Python, so list them here when another script starts calling eel.expose().
eel.init('webapp', allowed_extensions=['script.js', 'home.js', 'mini.js', 'boost.js'])

# eel writes each message to the page from whichever greenlet or thread sent it. When the page is
# busy and Chrome stops reading (the large settings replies at startup), two writes interleave on
# the socket, Chrome drops the connection as an invalid frame, and eel then exits the app.
# Send one eel message at a time per page, always from the gevent thread. The lock is per page so
# a page that stopped reading can't hold up the others or the main loop.
_eelSendLocks = {}
_eelSend = eel._repeated_send
_eelLoop = gevent.get_hub().loop
_eelThread = threading.get_ident()

def _sendOneAtATime(ws, msg):
    if threading.get_ident() != _eelThread:
        # hotkeys call the GUI from pynput's thread
        _eelLoop.run_callback_threadsafe(gevent.spawn, _sendOneAtATime, ws, msg)
        return
    if ws.closed:
        return  # eel would retry a closed page 100 times, about 1.3s each on Windows
    with _eelSendLocks.setdefault(id(ws), gevent.lock.Semaphore()):
        if not ws.closed:
            _eelSend(ws, msg)

eel._repeated_send = _sendOneAtATime

def _closeEvenIfBusy(ws, *args, **kwargs):
    # gevent-websocket writes the close frame itself. If a reply is mid-write it raises, and eel
    # then never removes the page from its list.
    try:
        _webSocketClose(ws, *args, **kwargs)
    except ConcurrentObjectUseError:
        pass  # eel must still remove this closed page when its close frame cannot be sent.

_webSocketClose = WebSocket.close
WebSocket.close = _closeEvenIfBusy

HOURLY_REPORT_ASSET_ROOT = os.path.join(settingsManager.getProjectRoot(), "src", "hourly_report", "assets")
MEMORY_MATCH_ICON_ROOT = os.path.join(settingsManager.getProjectRoot(), "src", "images", "memorymatch")


@route("/hourly-report-assets/<filename:re:[A-Za-z0-9_\\-]+\\.png>")
def serve_hourly_report_asset(filename):
    return static_file(filename, root=HOURLY_REPORT_ASSET_ROOT)


#reward icons for the memory match settings, shared with the macro's reward detection
@route("/memory-match-icons/<filename:re:(?:normal|mega|extreme|winter)/[a-z0-9 \\-]+\\.webp>")
def serve_memory_match_icon(filename):
    return static_file(filename, root=MEMORY_MATCH_ICON_ROOT)

run = None
_recent_logs = []
_tool_logger = None
_tool_status = None
_tool_presence = None
_active_tool_presence_key = None
_tool_session_id = None
_model_download_lock = threading.Lock()
# A GUI-started download runs in a thread and reports through these. The startup thread is
# covered by modelManager.download_progress; the model folder's .download.lock covers macro downloads.
_model_download_running = False
_model_download_result = None


def _refresh_tool_logger_settings():
    if _tool_logger is None:
        return
    try:
        settings = settingsManager.loadAllSettings()
    except Exception:
        settings = {}
    _tool_logger.enableWebhook = logModule.delivery_uses_webhook(settings)
    _tool_logger.enableDiscordBot = logModule.delivery_uses_bot_messages(settings)
    _tool_logger.webhookURL = logModule.get_default_delivery_route(settings)
    _tool_logger.routeSettings = logModule.build_route_settings(settings)
    _tool_logger.sendScreenshots = settings.get("send_screenshot", True)
    _tool_logger.discordUserID = settings.get("discord_user_id", "")
    _tool_logger.webhookTimeFormat = settings.get("webhook_time_format", 24)
    _tool_logger.pingSettings = {
        key: value for key, value in settings.items() if str(key).startswith("ping_")
    }


def _set_tool_presence(presence_key):
    global _active_tool_presence_key
    _active_tool_presence_key = presence_key
    if _tool_presence is None:
        return
    try:
        _tool_presence.value = presence_key
    except Exception:
        pass


def _clear_tool_presence(presence_key=None):
    global _active_tool_presence_key
    if presence_key and _active_tool_presence_key != presence_key:
        return
    _active_tool_presence_key = None
    if _tool_presence is None:
        return
    try:
        _tool_presence.value = ""
    except Exception:
        pass


def _send_tool_webhook(title, desc, color="light blue", ss=None, image_path=None, route_category=None, extra=None):
    if _tool_logger is None:
        return
    _refresh_tool_logger_settings()
    try:
        _tool_logger.webhook(title, desc, color, ss, imagePath=image_path, route_category=route_category, extra=extra)
    except Exception:
        pass


def _discord_can_ask(title, desc):
    """Whether the bot will post this question to Discord instead of opening a local dialog.
    discord.py 2.x prefix mode keeps the local dialog; discord.py 1.x takes fuzz!bee answers."""
    _refresh_tool_logger_settings()
    if _tool_logger is None:
        return False
    try:
        settings = settingsManager.loadAllSettings()
    except Exception:
        settings = {}
    if not str(settings.get("discord_bot_token") or "").strip():
        return False  # no bot runs without a token, so nothing would post the question
    style = settings.get("discord_command_style")
    try:
        from modules.discord_bot import legacyCommands
        uses_prefix = legacyCommands.uses_prefix(style)
        is_legacy = legacyCommands.IS_LEGACY
    except ImportError:
        uses_prefix = str(style or "").strip().lower() == "prefix"
        is_legacy = False
    if uses_prefix and not is_legacy:
        return False
    return bool(_tool_logger.bot_text_route(title, desc, "default"))


def _handle_auto_gifted_basic_bee_event(event_name, payload=None):
    if event_name == "started":
        _set_tool_presence("tool_auto_gifted_basic_bee")
        _send_tool_webhook("Tool Started", "Auto Gifted Basic Bee started.", "purple")
        return

    if event_name == "question":
        # True tells the tool that Discord is asking, so it waits for a button instead of opening a dialog.
        title, desc = "Auto Gifted Basic Bee", f"{payload['detected']}\nPress **Keep the bee** to keep it and stop, or **Reroll** to continue rerolling."
        if not _discord_can_ask(title, desc):
            return False
        # route_category="default": the question's text must not pick the channel
        _send_tool_webhook(title, desc, "purple", route_category="default", extra={"_beePrompt": payload["prompt_id"]})
        return True

    if event_name != "finished":
        return

    result = payload.get("result", "")
    message = payload.get("message", "Auto Gifted Basic Bee finished.")
    _clear_tool_presence("tool_auto_gifted_basic_bee")
    if result == "success":
        _send_tool_webhook("Tool Completed", f"Auto Gifted Basic Bee: {message}", "bright green")
    elif result == "stopped":
        _send_tool_webhook("Tool Stopped", f"Auto Gifted Basic Bee: {message}", "orange")
    else:
        _send_tool_webhook("Tool Error", f"Auto Gifted Basic Bee: {message}", "red")


_auto_gifted_basic_bee_runner = AutoGiftedBasicBeeRunner(event_callback=_handle_auto_gifted_basic_bee_event)


def _handle_ssa_roller_event(event_name, payload=None):
    message = payload.get("message", "")
    if event_name == "waiting":
        _send_tool_webhook("SSA Roller", f"{message}\nNothing has been clicked. Send /ssa go to start rolling or /ssa end to cancel.", "purple", "screen")
    elif event_name == "rolled":
        rolls = payload["rolls"]
        if payload["review"]:
            _send_tool_webhook(
                "SSA Roller Review",  # the Discord bot adds buttons to messages with this title
                f"Roll {rolls} matches. Approve to stop here and keep this result open, or deny to keep rolling.\n"
                f"{payload['text']}\n"
                "Use the buttons if there are any, or send /ssa approve or /ssa deny (fuzz!ssa approve / fuzz!ssa deny).",
                "purple", image_path=payload["image"], route_category="default",  # OCR text must not pick the channel
            )
        else:
            roll_text = f"Roll {rolls}. {payload['honey_spent_b']}b honey spent." if rolls else "The result that was open when the tool started."
            roll_text += f"\n\n{payload['text']}"
            _send_tool_webhook("SSA Roller", roll_text, "light blue", image_path=payload["image"], route_category="default")
    elif event_name == "finished":
        result = payload.get("result", "")
        if result == "success":
            _send_tool_webhook("SSA Roller", message, "bright green", "screen")
        elif result == "stopped":
            _send_tool_webhook("SSA Roller", message, "orange")
        else:
            _send_tool_webhook("SSA Roller", message, "red")


_ssa_roller_runner = SsaRollerRunner(event_callback=_handle_ssa_roller_event)


class AutoClickerRunner:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._interval_ms = 100
        self._start_delay_seconds = 3
        self._status = self._fresh_status()

    def _fresh_status(self):
        return {
            "running": False,
            "state": "idle",
            "message": "Ready. Stop it with the macro's configured stop hotkey.",
            "interval_ms": self._interval_ms,
            "start_delay_seconds": self._start_delay_seconds,
        }

    def get_status(self):
        with self._lock:
            return dict(self._status)

    def is_active(self):
        with self._lock:
            return bool(
                (self._thread and self._thread.is_alive())
                or self._status.get("running")
                or self._status.get("state") == "stopping"
            )

    def _update_status(self, **kwargs):
        with self._lock:
            self._status.update(kwargs)

    def start(self, interval_ms=100, start_delay_seconds=3, run_state=3, stopped=lambda: False):
        try:
            interval_ms = int(interval_ms or 100)
        except Exception:
            interval_ms = 100
        interval_ms = max(10, interval_ms)
        try:
            start_delay_seconds = int(start_delay_seconds or 0)
        except Exception:
            start_delay_seconds = 3
        start_delay_seconds = max(0, min(start_delay_seconds, 10))

        thread_to_join = None
        with self._lock:
            if self._thread and not self._thread.is_alive():
                self._thread = None
            elif self._thread and self._stop_event.is_set():
                thread_to_join = self._thread
            elif self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tool is already running."}
            if run_state != 3:
                return {"ok": False, "message": "Stop the macro before starting this tool."}

        if thread_to_join:
            thread_to_join.join(timeout=0.3)

        with self._lock:
            if self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tool is still stopping. Try again in a moment."}
            self._stop_event.clear()
            if stopped():  # asked after the clear, which would otherwise erase that stop
                return {"ok": False, "message": "The tool was stopped before it could start."}
            self._interval_ms = interval_ms
            self._start_delay_seconds = start_delay_seconds
            self._status = self._fresh_status()
            self._status.update(
                {
                    "running": True,
                    "state": "starting" if self._start_delay_seconds else "running",
                    "message": (
                        f"Auto clicker starting in {self._start_delay_seconds}s. Stop it with the macro's configured stop hotkey."
                        if self._start_delay_seconds
                        else "Auto clicker running. Stop it with the macro's configured stop hotkey."
                    ),
                    "interval_ms": self._interval_ms,
                    "start_delay_seconds": self._start_delay_seconds,
                }
            )
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

        return {
            "ok": True,
            "message": (
                f"Auto clicker will start in {self._start_delay_seconds}s."
                if self._start_delay_seconds
                else "Auto clicker started."
            ),
        }

    def stop(self):
        with self._lock:
            thread = self._thread
            is_running = bool(
                (thread and thread.is_alive())
                or self._status.get("running")
                or self._status.get("state") == "stopping"
            )
            if not is_running:
                self._stop_event.set()
                self._status = self._fresh_status()
                return {"ok": True, "message": "Auto clicker is already stopped."}

            self._stop_event.set()
            self._status.update(
                {
                    "running": False,
                    "state": "stopping",
                    "message": "Stopping auto clicker.",
                }
            )

        if thread and thread.is_alive():
            thread.join(timeout=0.3)
        return {"ok": True, "message": "Auto clicker stop requested."}

    def _run(self):
        try:
            for remaining in range(self._start_delay_seconds, 0, -1):
                if self._stop_event.is_set():
                    return
                self._update_status(
                    state="starting",
                    message=f"Auto clicker starting in {remaining}s. Stop it with the macro's configured stop hotkey.",
                )
                if self._stop_event.wait(1):
                    return

            interval_seconds = self._interval_ms / 1000.0
            self._update_status(
                state="running",
                message="Auto clicker running. Stop it with the macro's configured stop hotkey.",
            )
            while not self._stop_event.is_set():
                mouseControl.fastClick()
                if self._stop_event.wait(interval_seconds):
                    break
        except Exception as exc:
            self._update_status(
                running=False,
                state="finished",
                message=str(exc),
            )
            _clear_tool_presence("tool_auto_clicker")
            _send_tool_webhook("Tool Error", f"Auto Clicker: {str(exc)}", "red")
        finally:
            with self._lock:
                self._thread = None
                if self._status.get("state") != "finished" or self._status.get("running"):
                    self._status = self._fresh_status()
            _clear_tool_presence("tool_auto_clicker")


_auto_clicker_runner = AutoClickerRunner()


class HotbarBuffRunner:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._status = self._fresh_status()
        # When the tool started, for the slots' start delays, and when it was paused, if it is.
        self._presses = {}
        self._waiting_buffs = set()
        self.input = HotbarInput()
        self._started_at = 0.0
        self._paused_at = None

    def _fresh_status(self):
        return {
            "running": False,
            "state": "idle",
            "message": "Ready. Start with F4 by default and stop with the macro stop hotkey.",
            "last_slot": None,
        }

    def toggle_pause(self):
        """Pause the timers, or resume them so each slot has the same time left as when it paused."""
        with self._lock:
            if not (self._thread and self._thread.is_alive()) or self._stop_event.is_set():
                return {"ok": False, "message": "The tool is not running."}
            if self._paused_at is None:
                self._paused_at = time.time()
                self._status.update(state="paused", message="Hotbar buff tool paused. Pause again to resume.")
                return {"ok": True, "message": "Hotbar buff tool paused."}
            paused_for = time.time() - self._paused_at
            timings = self._load_timings()
            self._save_timings({slot: used + paused_for if used else used for slot, used in timings.items()})
            self._started_at += paused_for
            self._paused_at = None
            self._status.update(state="running", message="Hotbar buff tool resumed.")
            return {"ok": True, "message": "Hotbar buff tool resumed."}

    def get_status(self):
        with self._lock:
            status = dict(self._status)
            if not status["running"]:
                return status
            started = self._started_at
            presses = self._presses.copy()
            waiting = self._waiting_buffs.copy()
            now = self._paused_at or time.time()
        timings = self._load_timings()
        settings = settingsManager.loadAllSettings()
        status["slots"] = []
        for slot in range(1, 8):
            prefix = f"hotbar_buff_tool_slot{slot}_"
            if not settings.get(prefix + "enabled"):
                continue
            due = max(started + self._slot_delay_seconds(settings, slot),
                      timings[slot] + self._slot_interval_seconds(settings, slot))
            status["slots"].append({
                "slot": slot, "item": settings.get(prefix + "item", "none"),
                "remaining": max(0, due - now), "buffs": slot in waiting,
                "presses": presses.get(slot, 0),
            })
        return status

    def is_active(self):
        with self._lock:
            return bool(
                (self._thread and self._thread.is_alive())
                or self._status.get("running")
                or self._status.get("state") == "stopping"
            )

    def _update_status(self, **kwargs):
        with self._lock:
            if self._paused_at is not None:
                # a pass that was still finishing must not turn "paused" back into "running"
                kwargs.pop("state", None)
                kwargs.pop("message", None)
            self._status.update(kwargs)

    def start(self, run_state=3, stopped=lambda: False):
        thread_to_join = None
        with self._lock:
            if self._thread and not self._thread.is_alive():
                self._thread = None
            elif self._thread and self._stop_event.is_set():
                thread_to_join = self._thread
            elif self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tool is already running."}
            if run_state != 3:
                return {"ok": False, "message": "Stop the macro before starting this tool."}

        if thread_to_join:
            thread_to_join.join(timeout=0.3)

        with self._lock:
            if self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tool is still stopping. Try again in a moment."}
            self._stop_event.clear()
            if stopped():  # asked after the clear, which would otherwise erase that stop
                return {"ok": False, "message": "The tool was stopped before it could start."}
            self._presses.clear()
            self._waiting_buffs.clear()
            self._started_at = time.time()
            self._paused_at = None
            self._status = self._fresh_status()
            self._status.update(
                {
                    "running": True,
                    "state": "running",
                    "message": "Hotbar buff tool running. Stop it with the macro's configured stop hotkey.",
                }
            )
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

        return {"ok": True, "message": "Hotbar buff tool started."}

    def stop(self):
        with self._lock:
            thread = self._thread
            is_running = bool(
                (thread and thread.is_alive())
                or self._status.get("running")
                or self._status.get("state") == "stopping"
            )
            if not is_running:
                self._stop_event.set()
                self._status = self._fresh_status()
                return {"ok": True, "message": "Hotbar buff tool is already stopped."}

            self._stop_event.set()
            self._status.update(
                {
                    "running": False,
                    "state": "stopping",
                    "message": "Stopping hotbar buff tool.",
                }
            )

        if thread and thread.is_alive():
            thread.join(timeout=0.3)
        return {"ok": True, "message": "Hotbar buff tool stop requested."}

    def _timings_path(self):
        return os.path.join(settingsManager.getProjectRoot(), "src", "data", "user", "hotbar_buff_tool_timings.txt")

    def _load_timings(self):
        timings_path = self._timings_path()
        try:
            with open(timings_path, "r") as f:
                timings = ast.literal_eval(f.read())
        except Exception:
            timings = {}
        for slot in range(1, 8):
            try:
                timings[slot] = float(timings.get(slot) or 0)
            except (TypeError, ValueError, OverflowError):
                timings[slot] = 0
        return timings

    def _save_timings(self, timings):
        timings_path = self._timings_path()
        os.makedirs(os.path.dirname(timings_path), exist_ok=True)
        with open(timings_path, "w") as f:
            f.write(str(timings))

    def _slot_interval_seconds(self, settings, slot):
        try:
            interval = float(settings.get(f"hotbar_buff_tool_slot{slot}_use_every_value", 30))
        except Exception:
            interval = 30
        if str(settings.get(f"hotbar_buff_tool_slot{slot}_use_every_format", "secs")).lower() == "mins":
            interval *= 60
        return max(0, interval)

    def _slot_delay_seconds(self, settings, slot):
        try:
            return max(0.0, float(settings.get(f"hotbar_buff_tool_slot{slot}_delay", 0)))
        except Exception:
            return 0.0

    def _macro_started(self):
        # Discord starts the macro without asking the app, so the tool has to give way itself
        return run is not None and run.value in (1, 2, 6)

    def _can_press(self):
        return not self._macro_started() and not self.input.waiting_for() and not self._stop_event.is_set() and self._paused_at is None

    def _buff_conditions_met(self, conditions):
        if self._buff_detector is None:
            self._buff_detector = BuffDetector(RobloxWindowBounds())
        self._buff_detector.robloxWindow.setRobloxWindowBounds(setYOffset=False)
        return self._buff_detector.buffConditionsMet(conditions)

    def _run(self):
        self._buff_detector = None
        try:
            while not self._stop_event.is_set():
                if self._macro_started():
                    self._update_status(running=False, state="finished", message="Hotbar buff tool stopped because the macro started.")
                    break
                if self._paused_at is not None:
                    if self._stop_event.wait(0.2):
                        break
                    continue
                reason = self.input.waiting_for()
                if reason:
                    self._update_status(state="running", message=reason)
                    self._stop_event.wait(0.25)
                    continue
                settings = settingsManager.loadAllSettings()
                timings = self._load_timings()
                used_slot = None
                enabled_count = 0
                waiting_for_buffs = []
                limited = []

                for slot in range(1, 8):
                    if self._stop_event.is_set() or self._paused_at is not None:
                        break
                    if not settings.get(f"hotbar_buff_tool_slot{slot}_enabled", False) or isSprinklerSlot(settings, slot):
                        continue
                    enabled_count += 1

                    if time.time() - self._started_at < self._slot_delay_seconds(settings, slot):
                        continue
                    if not hotbar_limit.available(settings, slot):
                        limited.append(slot)
                        continue
                    interval_seconds = self._slot_interval_seconds(settings, slot)
                    if time.time() - float(timings.get(slot, 0) or 0) < interval_seconds:
                        continue
                    conditions = normalizeHotbarBuffConditions(settings.get(f"hotbar_buff_tool_slot{slot}_buff_conditions"))
                    if conditions and not self._buff_conditions_met(conditions):
                        with self._lock:
                            self._waiting_buffs.add(slot)
                        waiting_for_buffs.append(slot)
                        continue
                    if self._stop_event.is_set() or self._paused_at is not None:
                        break # stopped or paused while reading the buff bar: press nothing and leave the timer alone

                    with self._lock:
                        self._waiting_buffs.discard(slot)
                    count, gap = press_options(settings, slot)
                    pressed_at = None
                    for index in range(count):
                        if self._stop_event.is_set() or self._paused_at is not None:
                            break
                        if isSprinklerSlot(settingsManager.loadAllSettings(), slot):
                            break # the sprinkler was moved here since the settings were read
                        sent = []
                        send = lambda: sent.append(keyboardModule.keyboard.pagPress(str(slot), allowed=self._can_press)) or sent[0]
                        if not hotbar_limit.press(settings, slot, send) or not sent[0]:
                            break
                        with self._lock:
                            self._presses[slot] = self._presses.get(slot, 0) + 1
                        pressed_at = time.time()
                        if index + 1 < count and self._stop_event.wait(gap):
                            break

                    if pressed_at is None:
                        break
                    # reload under the lock so a pause that was resumed meanwhile keeps its shift
                    with self._lock:
                        timings = self._load_timings()
                        timings[slot] = pressed_at
                        self._save_timings(timings)
                    used_slot = slot
                    self._update_status(
                        running=True,
                        state="running",
                        message=f"Pressed hotbar slot {slot}. Stop it with the macro's configured stop hotkey.",
                        last_slot=slot,
                    )

                if enabled_count == 0:
                    self._update_status(
                        running=True,
                        state="running",
                        message="Hotbar buff tool running. Enable at least one slot in the tool settings.",
                    )
                elif used_slot is None:
                    self._update_status(
                        running=True,
                        state="running",
                        message=(
                            f"Hotbar buff tool running. Waiting for the buffs on slot {', '.join(map(str, waiting_for_buffs))} (Roblox must be in front)."
                            if waiting_for_buffs
                            else f"Hotbar buff tool running. Daily Limit reached on slot {', '.join(map(str, limited))}."
                            if len(limited) == enabled_count
                            else "Hotbar buff tool running. Waiting for the next configured slot timer."
                        ),
                    )
                if self._stop_event.wait(1):
                    break
        except Exception as exc:
            self._update_status(
                running=False,
                state="finished",
                message=str(exc),
            )
            _clear_tool_presence("tool_hotbar_buff")
            _send_tool_webhook("Tool Error", f"Hotbar Buff: {str(exc)}", "red")
        finally:
            with self._lock:
                self._thread = None
                if self._status.get("state") != "finished" or self._status.get("running"):
                    self._status = self._fresh_status()
            _clear_tool_presence("tool_hotbar_buff")


_hotbar_buff_runner = HotbarBuffRunner()


def hotbarChatKey(name):
    _hotbar_buff_runner.input.key(name)


def configureToolRuntime(logger=None, status=None, presence=None, ssa_command=None, bee_command=None):
    global _tool_logger, _tool_status, _tool_presence
    _tool_logger = logger
    _tool_status = status
    _tool_presence = presence
    _ssa_roller_runner.command = ssa_command
    _auto_gifted_basic_bee_runner.command = bee_command


_report_stream = None


def configureInteractiveReport(stream):
    global _report_stream
    _report_stream = stream


@eel.expose
def getSessionSummary():
    """The Home page's figures for the last session the macro ran."""
    from modules.reports.interactive import sessionSummary
    return sessionSummary()


@eel.expose
def openInteractiveReport(kind="hourly"):
    """Open the interactive report in a browser tab; returns whether the page could be served."""
    if _report_stream is None or not _report_stream.ensureServer():
        return False
    kind = "session" if kind == "session" else "hourly"
    webbrowser.open(f"http://127.0.0.1:{_report_stream.port}/report?k={_report_stream.reportKey}#{kind}", new=2)
    return True


@eel.expose
def openDocs(page):
    """Open a docs page in the default browser; the page is a path, never a full URL."""
    if not re.fullmatch(r"[a-z0-9-]+(/[a-z0-9-]+)*", str(page)):
        return False
    webbrowser.open(docsUrl(page), new=2)
    return True


@eel.expose
def getStickerNames():
    return stickerNames


@eel.expose
def openLogFolder():
    if sys.platform == "win32":
        os.startfile(logModule.getLogDir())
    else:
        subprocess.call(["open" if sys.platform == "darwin" else "xdg-open", logModule.getLogDir()])

@eel.expose
def start():
    return _requestStart()

def _requestStart(night=False, server=None):
    global _night_hop_requested, _server_hop_request
    if run.value != 3:
        return {"ok": False, "message": "The macro is not fully stopped yet."}
    if isAnyToolRunning():
        return {"ok": False, "message": "Stop the running tool before starting the macro."}
    # An ordinary retry keeps a timed-out hop; an explicit selection replaces it, even across modes.
    if night or server is not None:
        _night_hop_requested, _server_hop_request = night, server
    run.value = 1
    return {"ok": True}
    
# The Server Hop tool's night search sets this; the main loop takes it when the macro starts.
_night_hop_requested = False
_night_hop_active = False

@eel.expose
def startNightHopTool():
    return _requestStart(night=True)

def takeNightHopRequest():
    global _night_hop_requested, _night_hop_active
    _night_hop_active, _night_hop_requested = _night_hop_requested, False
    return _night_hop_active

# Hopping to the emptiest or fullest server works the same way: its options wait here until the macro starts.
_server_browser = serverList.ServerBrowser(serverList.ServerList(MAIN_GAME_PLACE_ID))
_server_hop_request = None
_server_hop_run = None  # kept after the run, so its last message can stay up
_server_hop_active = False

@eel.expose
def refreshServerList(order, more=False):
    _server_browser.refresh(order, bool(more))
    return getServerHopState(order)

@eel.expose
def getServerHopState(order):
    state = _server_browser.state(order)
    # run.value, not the displayed state, which lags a Start by a tick
    busy = run.value != 3
    nightSearch = (_night_hop_requested or _night_hop_active) and busy
    hopping = bool(nightSearch or (busy and (_server_hop_request or _server_hop_active)))
    current = None if nightSearch or (busy and not hopping) else _server_hop_request or _server_hop_run
    progress = serverList.HopHistory().run
    # a run that was stopped by hand leaves its last step behind, so only a finished one keeps its message
    shown = current and progress.get("id") == current["run"] and (hopping or progress.get("done"))
    state.update(
        hopping=hopping,
        paused=hopping and run.value == 6,
        macroRunning=busy and not hopping,
        progress="Hopping servers until one is night" if nightSearch else progress.get("message", "") if shown else "",
    )
    return state

@eel.expose
def startServerHopTool(order):
    if run.value != 3:
        return {"ok": False, "message": "The macro is running. Stop it before hopping."}
    return _requestStart(server=serverList.hopOptions(settingsManager.loadAllSettings(), order))

def takeServerHopRequest():
    global _server_hop_request, _server_hop_run, _server_hop_active
    _server_hop_run, _server_hop_request = _server_hop_request, None
    _server_hop_active = bool(_server_hop_run)
    return _server_hop_run

_server_finder = privateServers.ServerFinder()
_finder_join = None

def isFinderJoining():
    return _finder_join is not None and _finder_join.is_alive()

@eel.expose
def refreshServerFinder():
    _server_finder.refresh()
    return getServerFinderState()

@eel.expose
def getServerFinderState(version=None):
    state = _server_finder.state(version)
    state["joining"] = isFinderJoining()
    state["busy"] = run.value != 3 or isAnyToolRunning() or state["joining"]
    settings = settingsManager.loadAllSettings()
    state["saved"] = [privateServers.savedLinkTarget(settings.get(key)) for key in privateServers.LINK_SETTINGS]
    return state

@eel.expose
def saveFinderLink(serverId, backup=False, confirmed=None):
    """Save a listed server for rejoining. Replacing another main server first answers with a `confirm`,
    which the page sends back as `confirmed` once the user agrees."""
    server = _server_finder.find(serverId)
    if not server:
        return {"ok": False, "message": "That server is no longer listed."}
    result = {"ok": True, "message": ""}
    # one profile for the question and the save, so a switch at any moment can't move the answer to another
    if confirmed:
        profile = confirmed.get("profile")
    else:
        settingsManager.loadCurrentProfile()
        profile = settingsManager.getCurrentProfile()

    def choose(settings):
        # runs under the settings lock, so a link saved from Config or Discord meanwhile is seen
        if backup:
            changes = privateServers.backupLinkChanges(settings, server["link"])
            if changes is None:
                result.update(ok=False, full=True, message="All three backup slots are full. Clear one in Config, under Rejoin.")
            elif changes:
                result["message"] = "Added to your backup servers."
        else:
            changes = privateServers.useLinkChanges(settings, server["link"])
            current = settings.get("private_server_link")
            if changes and current and current != (confirmed or {}).get("link"):
                result.update(ok=False, confirm={"link": current, "profile": profile})
                return {}
            if changes:
                result["message"] = "Saved. The macro rejoins this server from now on."
        result["changes"] = changes or {}
        return result["changes"]

    try:
        settingsManager.saveDictProfileSettings(choose, profile, "general")
    except settingsManager.MacroProfileError as exc:
        return {"ok": False, "message": f"The link was not saved: {exc}"}
    return result

@eel.expose
def joinFinderServer(serverId):
    server = _server_finder.find(serverId)
    if not server:
        return {"ok": False, "message": "That server is no longer listed."}
    from modules.misc import appManager
    link = privateServers.deeplink(server["link"])
    def join():
        global _finder_join
        # checked in here so a hotkey can't start a tool between the check and the join
        if run.value != 3 or isAnyToolRunning():
            return {"ok": False, "message": "Stop the macro and any running tool before joining."}
        # opening retries for a while, so another join waits until this one is done, and a macro start ends it
        _finder_join = threading.Thread(target=appManager.openDeeplink, args=(link, _toolStopWatch()), daemon=True)
        _finder_join.start()
        return {"ok": True, "message": "Opening Roblox"}
    result = _startToolBesideNoMacro(join)
    return dict(result, busy=not result["ok"])

# Reporting and submitting need a Discord sign-in, so they happen on the website.
@eel.expose
def openFinderPage(serverId=None):
    query = f"/?server={serverId}" if serverId and _server_finder.find(serverId) else "/"
    webbrowser.open(privateServers.SITE + query, new=2)

def cancelHopRequests():
    global _night_hop_requested, _server_hop_request
    _night_hop_requested = False
    _server_hop_request = None

@eel.expose
def stop():
    cancelHopRequests()
    try:
        stopAllTools()
    except Exception:
        pass

    if run.value == 3:
        setRunState(3)
        return {"ok": True}

    run.value = 0
    setRunState(0)
    return {"ok": True}

@eel.expose
def pause():
    if run.value != 2: return #only pause if running
    run.value = 6  # 6 = paused
    return {"ok": True}

@eel.expose
def resume():
    if run.value != 6: return #only resume if paused
    run.value = 2  # 2 = running (resume)
    return {"ok": True}

@eel.expose
def getQuestObjectiveTypes():
    from modules.quest_planning import gather_objective_types, load_quest_catalog
    return gather_objective_types(load_quest_catalog())


@eel.expose
def getBeesmasQuestTasks():
    from modules.quest_planning import beesmas_quest_tasks
    settings = settingsManager.loadAllSettings()
    return beesmas_quest_tasks(settings, settingsManager.loadFields())


@eel.expose
def getQuestGatherDefaults(objective, settings):
    from modules.quest_planning import quest_gather_defaults
    return quest_gather_defaults(objective, settings, settingsManager.loadFields())


@lru_cache(maxsize=512)
def _unusedPatternSettings(path, modified, size):
    """unused_pattern_settings of a file, read again only once the file has changed: reading every pattern is slow."""
    with open(path, encoding="utf-8") as pattern_file:
        return unused_pattern_settings(pattern_file.read())


@eel.expose
def getPatterns():
    labels = {
        "fuzzy_ai_gather": "Mixed AI",
        "blue_ai_gather": "Blue AI",
        "red_ai_gather": "Red AI",
        "white_ai_gather": "White AI",
        "blooms_ai": "BloomsAI",
    }
    patterns = []
    try:
        patterns_dir = settingsManager.getPatternsDir()
        files = os.listdir(patterns_dir)
        python_patterns = {os.path.splitext(x)[0].lower() for x in files if x.lower().endswith(".py")}
        for x in files:
            root, ext = os.path.splitext(x)
            if ext.lower() not in (".py", ".ahk"):
                continue
            # an imported .ahk pattern sits beside the .py it was converted to
            if ext.lower() == ".ahk" and root.lower() in python_patterns:
                continue
            unused = []
            if ext.lower() == ".py":
                try:
                    path = os.path.join(patterns_dir, x)
                    info = os.stat(path)
                    unused = _unusedPatternSettings(path, info.st_mtime_ns, info.st_size)
                except (OSError, ValueError):
                    pass
            patterns.append(
                {
                    "name": root,
                    "label": labels.get(root, root),
                    "value": root,
                    "type": ext.lstrip(".").lower(),
                    "supported_fields": sorted(PATTERN_FIELDS[root.lower()]) if root.lower() in PATTERN_FIELDS else None,
                    "unused_settings": unused,
                }
            )
        scripts = {pattern["name"]: pattern for pattern in patterns}
        for name, script in PATTERN_SCRIPTS.items():
            if script in scripts:
                patterns = [pattern for pattern in patterns if pattern["name"] != name]
                patterns.append({
                    **scripts[script], "name": name, "label": labels[name], "value": name,
                    "supported_fields": sorted(PATTERN_FIELDS[name]),
                })
    except Exception:
        # folder may not exist yet
        pass
    return sorted(patterns, key=lambda pattern: pattern["name"].lower())


@eel.expose
def getPatternResults(field):
    """Honey per minute of every pattern compared in the field, best first."""
    return pattern_trips.results(field)


@eel.expose
def clearPatternResults(field):
    pattern_trips.clear(field)


@eel.expose
def getDefaultPatterns():
    """Return installed patterns that are also shipped in defaults/patterns."""
    defaults_dir = os.path.join(settingsManager.getProjectRoot(), "settings", "defaults", "patterns")
    try:
        default_patterns = {
            (os.path.splitext(filename)[0].lower(), os.path.splitext(filename)[1].lstrip(".").lower())
            for filename in os.listdir(defaults_dir)
            if os.path.splitext(filename)[1].lower() in (".py", ".ahk")
        }
    except OSError:
        return []

    return [
        pattern
        for pattern in getPatterns()
        if (PATTERN_SCRIPTS.get(pattern["name"], pattern["name"]).lower(), pattern["type"].lower()) in default_patterns
    ]


@eel.expose
def importPatterns(patterns):
    """Import pattern files sent from the frontend.
    `patterns` should be a list of dicts: {"name": "filename.py", "content": "..."}
    Writes files into ../settings/patterns/ and returns a report dict.
    """
    results = {"saved": [], "errors": []}
    target_dir = settingsManager.getPatternsDir()
    try:
        os.makedirs(target_dir, exist_ok=True)
    except Exception as e:
        results["errors"].append(f"Could not ensure patterns dir: {e}")
        return results

    for p in patterns:
        try:
            name = p.get("name") or p.get("filename")
            content = p.get("content", "")
            if not name:
                results["errors"].append("Missing filename for one of the uploads")
                continue
            # sanitize name to avoid directory traversal
            name = os.path.basename(name)
            # normalize extension: allow .py and .ahk, default to .py
            root, ext = os.path.splitext(name)
            ext = ext.lower() or '.py'
            if ext not in ('.py', '.ahk'):
                ext = '.py'
            name = root + ext
            # The macro runs <name>.py, and .ahk files are only converted at app start.
            # Convert before saving so a failed conversion leaves no unusable pattern.
            converted = None
            if ext == ".ahk":
                from modules.submacros.convertAhkPattern import ahkPatternToPython

                try:
                    converted = ahkPatternToPython(content)
                except Exception as e:
                    results["errors"].append(f"{name}: could not convert AHK pattern: {e}")
                    continue
            dest_path = os.path.join(target_dir, name)
            with open(dest_path, "w", encoding="utf-8") as f:
                f.write(content)
            if converted is not None:
                with open(os.path.join(target_dir, root + ".py"), "w", encoding="utf-8") as f:
                    f.write(converted)
            results["saved"].append(name)
        except Exception as e:
            results["errors"].append(f"{name}: {e}")

    return results

@eel.expose
def clearManualPlanters():
    settingsManager.clearFile(settingsManager.getUserDataPath("manualplanters.txt"))

@eel.expose
def getManualPlanterData():
    planterDataRaw = settingsManager.loadUserText("manualplanters.txt")
    if planterDataRaw.strip():
        return ast.literal_eval(planterDataRaw)
    # nothing planted yet; the home tab reads .planters
    return {"planters": []}

emptyAutoPlanterSlot = settingsManager.emptyAutoPlanterSlot

def emptyAutoPlanterFieldDegradation():
    from modules.quest_planning import FIELDS
    return {
        field: {
            "hours": 0.0,
            "updated_at": 0.0
        }
        for field in FIELDS
    }

def defaultAutoPlanterData():
    return {
        "planters": [
            emptyAutoPlanterSlot(),
            emptyAutoPlanterSlot(),
            emptyAutoPlanterSlot()
        ],
        "nectar_last_field": {
            "comforting": "",
            "refreshing": "",
            "satisfying": "",
            "motivating": "",
            "invigorating": ""
        },
        "gather": False,
        "field_degradation": emptyAutoPlanterFieldDegradation()
    }

def normalizeAutoPlanterData(data):
    normalized = defaultAutoPlanterData()
    if not isinstance(data, dict):
        return normalized

    for key in ("gather",):
        if key in data:
            normalized[key] = data[key]

    if isinstance(data.get("nectar_last_field"), dict):
        for nectar, value in data["nectar_last_field"].items():
            if nectar in normalized["nectar_last_field"]:
                normalized["nectar_last_field"][nectar] = value

    if isinstance(data.get("field_degradation"), dict):
        for field, value in data["field_degradation"].items():
            if field in normalized["field_degradation"] and isinstance(value, dict):
                normalized["field_degradation"][field]["hours"] = value.get("hours", value.get("value", 0.0) or 0.0)
                normalized["field_degradation"][field]["updated_at"] = value.get("updated_at", 0.0) or 0.0

    if isinstance(data.get("planters"), list):
        normalized["planters"] = []
        for planter in data["planters"][:3]:
            slot = emptyAutoPlanterSlot()
            if isinstance(planter, dict):
                for key in slot:
                    slot[key] = planter.get(key, slot[key])
            normalized["planters"].append(slot)
        while len(normalized["planters"]) < 3:
            normalized["planters"].append(emptyAutoPlanterSlot())

    return normalized
    
@eel.expose
def getAutoPlanterData():
    try:
        return normalizeAutoPlanterData(settingsManager.loadUserJson("auto_planters.json"))
    except Exception:
        return defaultAutoPlanterData()

@eel.expose
def getPlanterHeldSeconds():
    return planterClock.heldSeconds()

@eel.expose
def readPlanterTimes(text):
    """How a slot's set times are read, to show under the box"""
    times, unread = planterPlan.readTimes(text)
    return {"times": [f"{hour}:{minute:02d}" for hour, minute in times], "unread": unread}

@eel.expose
def getPlanterDueTimes():
    """Planter clock harvest time of each slot, as the macro will use it"""
    try:
        return planterPlan.savedDueTimes(settingsManager.loadSettings())
    except Exception:
        return []

@eel.expose
def getPlanterForecast():
    reading = planterPlan.loadNectarReading()
    if reading is None:
        return None
    now = time.time()
    try:
        held = planterClock.heldSeconds()
        planters = [(name, field, due + held - now, gain) for name, field, due, gain in
                    planterPlan.placedPlanters(settingsManager.loadSettings(), projectGrowth=True)]
    except Exception as error:
        terminal.warn(f"Could not forecast nectar: {error}")
        planters = []
    current, steps = planterPlan.forecast(reading, planters, now)
    return {"readAgo": now - reading["time"], "now": current, "steps": steps}

@eel.expose
def getPlanterDrops():
    return [{"id": drop, "name": name} for drop, (name, _) in planterBonusLoot.DROPS.items()]

@eel.expose
def getPlanterDropPlanters():
    return planterBonusLoot.dropPlanters()

@eel.expose
def getDropCooldowns():
    return planterBonusLoot.dropCooldowns()

@eel.expose
def setDropCooldowns(daysLeft):
    planterBonusLoot.setDropCooldowns(daysLeft)

@eel.expose
def clearAutoPlanters():
    data = getAutoPlanterData()
    clearedSlots = data["planters"]
    data["planters"] = [emptyAutoPlanterSlot() for _ in data["planters"]]
    settingsManager.saveUserJson("auto_planters.json", data)
    for slot in clearedSlots:
        planterBonusLoot.trackCollectedSlot(slot)


@eel.expose
def setAutoPlanterGather(val):
    """Set the global 'gather' flag in data/user/auto_planters.json"""
    try:
        current = getAutoPlanterData()
        current["gather"] = bool(val)

        settingsManager.saveUserJson("auto_planters.json", current)
        return True
    except Exception:
        return False

@eel.expose
def resetManualPlanterTimer(index):
    """Reset a specific manual planter timer by index (0-2)"""
    try:
        planterDataRaw = settingsManager.loadUserText("manualplanters.txt")
        
        if not planterDataRaw.strip():
            return False
        
        planterData = ast.literal_eval(planterDataRaw)
        
        if index < 0 or index >= len(planterData.get("planters", [])):
            return False
        
        if "planters" in planterData:
            planterData["planters"][index] = ""
        if "fields" in planterData and len(planterData["fields"]) > index:
            planterData["fields"][index] = ""
        if "gatherFields" in planterData and len(planterData["gatherFields"]) > index:
            planterData["gatherFields"][index] = ""
        if "harvestTimes" in planterData and len(planterData["harvestTimes"]) > index:
            planterData["harvestTimes"][index] = 0
        
        settingsManager.saveUserText("manualplanters.txt", str(planterData))
        
        return True
    except Exception as e:
        terminal.warn(f"Error resetting manual planter {index}: {e}")
        return False

@eel.expose
def resetAutoPlanterTimer(index):
    """Reset one auto planter slot by index (0-2), or every slot with 'all'"""
    try:
        data = normalizeAutoPlanterData(settingsManager.loadUserJson("auto_planters.json"))
        if index == "all":
            clearedSlots = data["planters"]
            data["planters"] = [emptyAutoPlanterSlot() for _ in data["planters"]]
            settingsManager.saveUserJson("auto_planters.json", data)
            for slot in clearedSlots:
                # A planter that was due has had its drop taken, so clearing its timer starts the drop cooldown.
                planterBonusLoot.trackCollectedSlot(slot)
            return True

        if isinstance(index, bool) or not isinstance(index, int) or index < 0 or index >= len(data.get("planters", [])):
            return False

        # Clear the specific planter before recording its drop so a failed save cannot double-track on retry.
        clearedSlot = data["planters"][index]
        data["planters"][index] = emptyAutoPlanterSlot()
        settingsManager.saveUserJson("auto_planters.json", data)
        planterBonusLoot.trackCollectedSlot(clearedSlot)

        return True
    except Exception as e:
        terminal.warn(f"Error resetting auto planter {index}: {e}")
        return False
    
@eel.expose
def clearBlender():
    blenderData = {
        "item": 1,
        "collectTime": 0
    }
    settingsManager.saveUserLiteral("blender.txt", blenderData)

# order[i] is the old number of the slot that now sits in slot i + 1 (a removed slot is left out).
# The saved next slot follows its recipe instead of keeping its number; a stale index wraps to the top.
@eel.expose
def moveBlenderSlots(order):
    try:
        blenderData = settingsManager.loadUserLiteral("blender.txt")
    except Exception:
        return
    if not isinstance(blenderData, dict) or not isinstance(order, list) or not order:
        return
    item = blenderData.get("item")
    if isinstance(item, bool) or not isinstance(item, int):
        return
    if item in order:
        blenderData["item"] = order.index(item) + 1
        settingsManager.saveUserLiteral("blender.txt", blenderData)
        return
    if item == 0:
        return
    # The saved recipe was removed, or its index is stale. Pick the first slot
    # that still has an item and repeats, rather than assuming slot 1 can craft.
    try:
        settings = settingsManager.loadMacroProfile()["settings"]
    except Exception:
        return
    # A removed middle slot shifts the following recipe into that same index,
    # so inspect it first; a removed tail slot starts over at the top.
    start = item if 1 <= item <= len(order) else 1
    replacement = 0
    for offset in range(len(order)):
        slot = ((start - 1 + offset) % len(order)) + 1
        repeat = settings.get(f"blender_repeat_{slot}", 0)
        try:
            repeat = int(repeat)
        except (TypeError, ValueError):
            repeat = 0
        if settings.get(f"blender_item_{slot}", "none") != "none" and (
            repeat > 0 or settings.get(f"blender_repeat_inf_{slot}", False)
        ):
            replacement = slot
            break
    blenderData["item"] = replacement
    settingsManager.saveUserLiteral("blender.txt", blenderData)

@eel.expose
def clearAFB():
    AFBData = {
        "AFB_dice_cd": 0,
        "AFB_glitter_cd": 0,
        "AFB_limit": 0
    }
    settingsManager.saveUserSettingsFile("AFB.txt", AFBData)

@eel.expose
def resetFieldToDefault(field_name, entry_index=None):
    """Reset a field's settings, or one gather-list entry's, to the default values"""
    try:
        default_fields = settingsManager.loadDefaultFields()

        if field_name in default_fields:
            default_settings = settingsManager.normalizeFieldSettings(field_name, default_fields[field_name], default_fields)
            if entry_index is None:
                settingsManager.saveField(field_name, default_settings)
            else:
                settingsManager.resetGatherEntry(entry_index, field_name, default_settings)
            return True
        else:
            terminal.info(f"Field '{field_name}' not found in default settings")
            return False
    except Exception as e:
        terminal.warn(f"Error resetting field to default: {e}")
        return False

@eel.expose
def exportFieldSettings(field_name, entry_index=None):
    """Export field settings (or one gather-list entry's) as JSON string"""
    try:
        return settingsManager.exportFieldSettings(field_name, entry_index)
    except Exception as e:
        terminal.warn(f"Error exporting field settings: {e}")
        return None


DEBUG_TERMINAL_BYTES = 4 * 1024 * 1024  # days of messages


@eel.expose
def exportDebugZip(profile_name=None):
    """Create a zip containing the exported profile, recent logs, and system info. Returns (True, base64zip, filename) or (False, error)."""
    try:
        import base64
        import io
        import zipfile
        import platform

        if not profile_name:
            profile_name = settingsManager.getCurrentProfile()

        try:
            exported = settingsManager.exportProfile(profile_name)
        except Exception as e:
            exported = (False, f"Export profile error: {e}")

        mem = io.BytesIO()
        with zipfile.ZipFile(mem, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # Add profile export
            try:
                if isinstance(exported, (list, tuple)) and exported and exported[0] is True:
                    _, json_content, json_fname = exported
                    zf.writestr(json_fname, json_content.encode("utf-8"))
                else:
                    err = exported[1] if isinstance(exported, (list, tuple)) and len(exported) > 1 else str(exported)
                    zf.writestr("profile_export_error.txt", str(err).encode("utf-8"))
            except Exception as e:
                zf.writestr("profile_export_error.txt", f"Failed to include profile: {e}".encode("utf-8"))

            # Add recent logs from in-memory store
            try:
                logs = _recent_logs[:] if _recent_logs else []
                log_lines = []
                for entry in logs:
                    try:
                        # entries may be dicts
                        if isinstance(entry, dict):
                            log_lines.append(json.dumps(entry, ensure_ascii=False))
                        else:
                            log_lines.append(str(entry))
                    except Exception:
                        log_lines.append(str(entry))
                zf.writestr("logs.txt", terminal_log.hide("\n".join(log_lines)).encode("utf-8"))
            except Exception as e:
                zf.writestr("logs.txt", f"Failed to collect logs: {e}".encode("utf-8"))

            # The terminal says whether each AI model runs on the graphics card or the CPU
            try:
                output = gevent.get_hub().threadpool.apply(terminal_log.read, (DEBUG_TERMINAL_BYTES,))
                zf.writestr("terminal.log", (output or "The terminal log is empty or was not saved.").encode("utf-8", "replace"))
            except Exception as e:
                zf.writestr("terminal.log", f"Failed to include the terminal log: {e}".encode("utf-8"))

            try:
                performance = diagnostics.savedReport()
                if performance:
                    zf.writestr("performance_diagnostics.txt", performance.encode("utf-8"))
            except Exception as e:
                zf.writestr("performance_diagnostics.txt", f"Failed to include diagnostics: {e}".encode("utf-8"))

            for path in failure_recorder.forExport():
                try:
                    zf.write(path, f"failures/{os.path.basename(path)}")
                except OSError:
                    pass # a new recording replaced it

            try:
                machine = platform.machine() or "unknown"
                plat = platform.platform() or "unknown"
                pyv = platform.python_version()
                py_full = sys.version.replace('\n', ' ')
                py_exec = sys.executable or "unknown"
                macrov = settingsManager.getMacroVersion()
                mlow = machine.lower()
                if "x86" in mlow or "amd64" in mlow:
                    chip = "Intel"
                elif "arm" in mlow or "aarch" in mlow:
                    chip = "Apple Silicon"
                else:
                    chip = machine

                sysinfo = (
                    f"platform={plat}\n"
                    f"machine={machine}\n"
                    f"chip={chip}\n"
                    f"python_version={pyv}\n"
                    f"python_full_version={py_full}\n"
                    f"python_executable={py_exec}\n"
                    f"macro_version={macrov}\n"
                )
                if sys.platform == "win32":
                    try:
                        from modules.screen import desktop_duplication
                        sysinfo += f"graphics_cards={', '.join(desktop_duplication.graphics_cards()) or 'unknown'}\n"
                    except Exception as e:
                        sysinfo += f"graphics_cards=unknown ({e})\n"
                zf.writestr("system_info.txt", sysinfo.encode("utf-8"))
            except Exception as e:
                zf.writestr("system_info.txt", f"Failed to gather system info: {e}".encode("utf-8"))

        mem.seek(0)
        b64 = base64.b64encode(mem.read()).decode("ascii")
        filename = f"fuzzy_debug_{int(time.time())}.zip"
        return True, b64, filename
    except Exception as e:
        return False, str(e)

@eel.expose
def startDiagnostics(minutes, capture):
    try:
        diagnostics.start(minutes, capture)
    except Exception as e:
        terminal.warn(f"Could not start performance diagnostics: {e}")
    return diagnostics.status()

@eel.expose
def stopDiagnostics():
    diagnostics.stop()
    return diagnostics.status()

@eel.expose
def getDiagnostics():
    return diagnostics.status()

@eel.expose
def clearDiagnostics():
    diagnostics.clear()
    return diagnostics.status()

@eel.expose
def importFieldSettings(field_name, json_settings, entry_index=None):
    """Import field settings (or one gather-list entry's) from JSON string"""
    try:
        return settingsManager.importFieldSettings(field_name, json_settings, entry_index)
    except Exception as e:
        terminal.warn(f"Error importing field settings: {e}")
        return False

@eel.expose
def getTokenHiveColors():
    return {"tokens": hive_colors.TOKEN_HIVES, "duped": hive_colors.DUPED_HIVES}

@eel.expose
def getMobLootDefaults(mob):
    """The tokens a mob's loot collects by default, in order, and the ones it never does."""
    return {"preferred": MOB_LOOT_TOKEN_PRIORITY[mob], "never": MOB_LOOT_IGNORED_TOKENS.split(",")}

@eel.expose
def loadFuzzyAITokenRanking(field_name, color="all"):
    return settingsManager.loadFuzzyAITokenRanking(field_name, color)

@eel.expose
def getFuzzyAITokenPreset(color):
    return hive_colors.preset_ranking(color)

@eel.expose
def saveFuzzyAITokenRanking(field_name, ranking, color="all"):
    return settingsManager.saveFuzzyAITokenRanking(field_name, ranking, color)


@eel.expose
def getModelStatus():
    """Return the models this Mac can use, along with their local availability."""
    models = []
    for model_name in modelManager._supported_model_names():
        model_path = os.path.join(modelManager.MODEL_DIR, model_name)
        installed = os.path.exists(model_path) and not modelManager.isLocked(model_path)
        size_bytes = 0
        if installed:
            try:
                if os.path.isdir(model_path):
                    size_bytes = sum(
                        os.path.getsize(os.path.join(root, filename))
                        for root, _, filenames in os.walk(model_path)
                        for filename in filenames
                    )
                else:
                    size_bytes = os.path.getsize(model_path)
            except OSError:
                pass
        models.append({
            "name": model_name,
            "installed": installed,
            "size_bytes": size_bytes,
        })
    return {"models": models, "model_dir": modelManager.MODEL_DIR}


@eel.expose
def getModelDownloadProgress():
    """(models finished, models to download) while models are downloading, else None"""
    return modelManager.download_progress


@eel.expose
def getModelDownloadStatus():
    """Whether a GUI-started download is running, its progress, and its last result."""
    return {
        "running": _model_download_running,
        "progress": modelManager.download_progress,
        "result": _model_download_result,
    }


def _download_missing_models_worker(model_names):
    """Download in the background so the eel hub can keep answering progress polls."""
    global _model_download_running, _model_download_result
    try:
        if model_names is None:
            result = modelManager.ensure_missing_supported_models()
        else:
            result = modelManager.ensure_missing_models(model_names)

        failures = result.get("failures", {})
        downloaded = result.get("downloaded", [])
        skipped = result.get("skipped", [])
        if failures:
            messages = [reason for reason in failures.values() if "as administrator" in reason]
            if len(messages) < len(failures):
                messages.append("Some models could not be downloaded. Check your internet connection and try again.")
            _model_download_result = {
                "ok": False,
                "message": " ".join(messages),
                "downloaded": downloaded,
                "skipped": skipped,
                "failures": failures,
            }
        else:
            _model_download_result = {
                "ok": True,
                "message": "Downloaded missing models." if downloaded else "All supported models are already installed.",
                "downloaded": downloaded,
                "skipped": skipped,
            }
    except Exception as exc:
        terminal.warn(f"Could not download missing models: {exc}", "models")
        _model_download_result = {"ok": False, "message": f"Could not download models: {exc}"}
    finally:
        _model_download_running = False
        _model_download_lock.release()


@eel.expose
def downloadMissingModels(model_names=None):
    """Start a missing-model download in the background and return immediately.

    The eel hub is single-threaded, and downloading inline froze every other call,
    including the progress poller. Poll getModelDownloadStatus for the outcome.
    """
    global _model_download_running, _model_download_result
    if model_names is not None and not isinstance(model_names, (list, tuple)):
        return {"ok": False, "message": "Invalid model download request."}
    if modelManager.download_progress is not None:
        return {"ok": False, "message": "A model download is already in progress."}
    if not _model_download_lock.acquire(blocking=False):
        return {"ok": False, "message": "A model download is already in progress."}

    _model_download_running = True
    _model_download_result = None
    try:
        threading.Thread(
            target=_download_missing_models_worker,
            args=(list(model_names) if model_names is not None else None,),
            name="model-download",
            daemon=True,
        ).start()
    except RuntimeError as exc:
        _model_download_running = False
        _model_download_lock.release()
        terminal.warn(f"Could not start model download: {exc}", "models")
        return {"ok": False, "message": f"Could not start model download: {exc}"}
    return {"ok": True, "started": True, "message": "Model download started."}
  
@eel.expose
def exportPlanterSettings():
    """Export planter settings as JSON string"""
    try:
        return settingsManager.exportPlanterSettings()
    except Exception as e:
        terminal.warn(f"Error exporting planter settings: {e}")
        return None

@eel.expose
def importPlanterSettings(json_settings):
    """Import planter settings from JSON string"""
    try:
        return settingsManager.importPlanterSettings(json_settings)
    except Exception as e:
        terminal.warn(f"Error importing planter settings: {e}")
        return False
        
@eel.expose
def getMacroVersion():
    """Get the macro version from version.txt"""
    return settingsManager.getMacroVersion()

@eel.expose
def usesLegacyDiscordBot():
    """True on macOS 10.12-10.14, where Python 3.7 can only install discord.py 1.x, so bot commands use the fuzz! prefix"""
    return sys.version_info < (3, 8)

@eel.expose
def startAutoClickerTool(interval_ms=None, start_delay_seconds=None):
    stopped = _toolStopWatch()
    # a hotkey start has no form, so it uses the settings saved with the profile
    if interval_ms is None or start_delay_seconds is None:
        settings = settingsManager.loadAllSettings()
        interval_ms = settings.get("autoclicker_interval_ms", 100)
        start_delay_seconds = settings.get("autoclicker_start_delay_seconds", 3)
    result = _startToolBesideNoMacro(
        lambda: _auto_clicker_runner.start(interval_ms, start_delay_seconds, getRunState(), stopped))
    if result.get("ok"):
        _set_tool_presence("tool_auto_clicker")
        _send_tool_webhook("Tool Started", "Auto Clicker started.", "purple")
    return result

@eel.expose
def stopAutoClickerTool():
    was_active = _auto_clicker_runner.is_active()
    result = _auto_clicker_runner.stop()
    if was_active:
        _clear_tool_presence("tool_auto_clicker")
        _send_tool_webhook("Tool Stopped", "Auto Clicker stopped.", "orange")
    return result

@eel.expose
def getAutoClickerStatus():
    return _auto_clicker_runner.get_status()

@eel.expose
def startAutoGiftedBasicBeeTool(capture_delay_seconds=None, pause_settings=None):
    stopped = _toolStopWatch()
    # a hotkey start has no form, so it uses the settings saved with the profile
    if capture_delay_seconds is None:
        settings = settingsManager.loadAllSettings()
        capture_delay_seconds = settings.get("auto_gifted_basic_bee_delay", 3)
        pause_settings = {
            "pause_on_gifted_other": settings.get("auto_gifted_basic_bee_pause_gifted_other", True),
            "pause_on_legendary": settings.get("auto_gifted_basic_bee_pause_legendary", False),
            "pause_on_mythic": settings.get("auto_gifted_basic_bee_pause_mythic", True),
        }
    return _startToolBesideNoMacro(
        lambda: _auto_gifted_basic_bee_runner.start(capture_delay_seconds, getRunState(), pause_settings, stopped))

@eel.expose
def stopAutoGiftedBasicBeeTool():
    return _auto_gifted_basic_bee_runner.stop()

@eel.expose
def getAutoGiftedBasicBeeStatus():
    return _auto_gifted_basic_bee_runner.get_status()

@eel.expose
def startSsaRollerTool(config=None):
    stopped = _toolStopWatch()
    return _startToolBesideNoMacro(lambda: _ssa_roller_runner.start(config, getRunState(), stopped))

@eel.expose
def stopSsaRollerTool():
    return _ssa_roller_runner.stop()

@eel.expose
def getSsaRollerStatus():
    return _ssa_roller_runner.get_status()

@eel.expose
def startHotbarBuffTool():
    stopped = _toolStopWatch()
    result = _startToolBesideNoMacro(lambda: _hotbar_buff_runner.start(getRunState(), stopped))
    if result.get("ok"):
        _set_tool_presence("tool_hotbar_buff")
        _send_tool_webhook("Tool Started", "Hotbar Buff started.", "purple")
    return result

@eel.expose
def stopHotbarBuffTool():
    was_active = _hotbar_buff_runner.is_active()
    result = _hotbar_buff_runner.stop()
    if was_active:
        _clear_tool_presence("tool_hotbar_buff")
        _send_tool_webhook("Tool Stopped", "Hotbar Buff stopped.", "orange")
    return result

@eel.expose
def getHotbarBuffStatus():
    return _hotbar_buff_runner.get_status()

def _all_tool_statuses():
    return {
        "auto_clicker": getAutoClickerStatus(),
        "auto_gifted_basic_bee": getAutoGiftedBasicBeeStatus(),
        "ssa_roller": getSsaRollerStatus(),
        "hotbar_buff": getHotbarBuffStatus(),
    }

@eel.expose
def toggleHotbarBuffPause():
    return _hotbar_buff_runner.toggle_pause()

# Alarms run on their own, so they are not part of isAnyToolRunning or stopAllTools.
_alarm_clock = AlarmClock()

@eel.expose
def saveAlarmList(profile, alarms):
    """Save the alarms only if they were read from the profile that is active now."""
    return settingsManager.saveProfileSettingIfCurrent(profile, "alarms", alarms)

# The Boost Tracker only reads the screen, so like the alarms it runs beside the macro and is not
# part of isAnyToolRunning or stopAllTools.
_boost_tracker = boostTracker.BoostTracker()
# a hotkey starts the macro from its own thread, which can happen while the window is being opened
_boost_window_lock = threading.RLock()

@eel.expose
def startBoostTracker():
    result = _boost_tracker.start()
    # opening a window takes the keyboard from Roblox, so the macro keeps it while it runs
    if getRunState() == 3:
        opened = openBoostWindow()
        if not opened["ok"]:
            return {"ok": False, "message": opened["message"]}
    return result

@eel.expose
def stopBoostTracker():
    return _boost_tracker.stop()

@eel.expose
def getBoostTracker():
    return dict(_boost_tracker.status(), macroRunning=getRunState() != 3,
                onTop=bool(settingsManager.loadAllSettings().get("boost_tracker_on_top", True)),
                canPin=mini_window.can_pin_tracker())

@eel.expose
def getBoostTrackerIcons():
    return boostTracker.iconData()

def _pinBoostWindow():
    """Keep the tracker window on top if asked, except while the macro runs: it reads the screen under it."""
    with _boost_window_lock:
        on_top = settingsManager.loadAllSettings().get("boost_tracker_on_top", True)
        mini_window.set_tracker_on_top(bool(on_top) and getRunState() == 3)

@eel.expose
def openBoostWindow():
    with _boost_window_lock:
        if getRunState() != 3:
            return {"ok": False, "message": "Stop the macro to open the window, then start it again."}
        if not _app_window.get("port_url"):
            return {"ok": False, "message": "The app isn't ready yet."}
        on_top = bool(settingsManager.loadAllSettings().get("boost_tracker_on_top", True))
        if not mini_window.open_tracker(f"{_app_window['port_url']}/boost.html", on_top, _app_window.get("browser"),
                                        appBrowser.command, _isPageOpen("boost.html")):
            return {"ok": False, "message": "The window couldn't be opened."}
    return {"ok": True}

@eel.expose
def setBoostWindowOnTop(on_top):
    settingsManager.saveGeneralSetting("boost_tracker_on_top", bool(on_top))
    _pinBoostWindow()

@eel.expose
def startAlarm(alarm_id):
    return _alarm_clock.start(alarm_id)

@eel.expose
def pauseAlarm(alarm_id):
    return _alarm_clock.pause(alarm_id)

@eel.expose
def resetAlarm(alarm_id):
    return _alarm_clock.reset(alarm_id)

@eel.expose
def silenceAlarm(alarm_id):
    return _alarm_clock.silence(alarm_id)

@eel.expose
def getAlarmStatus():
    return _alarm_clock.status()

def startAlarmsWithMacro():
    _alarm_clock.start_with_macro()

_keybind_recording = False

@eel.expose
def setKeybindRecording(recording):
    global _keybind_recording
    _keybind_recording = bool(recording)

def isKeybindRecording():
    return _keybind_recording

@eel.expose
def isAnyToolRunning():
    return _auto_clicker_runner.is_active() or _auto_gifted_basic_bee_runner.is_active() or _ssa_roller_runner.is_active() or _hotbar_buff_runner.is_active()

# A hotkey can still be starting a tool, or waiting for its old worker to restart it, when every tool
# is told to stop. That start has no worker to stop yet, so it checks this before it makes one.
_last_tool_stop = None

def _toolStopWatch():
    """Answers whether every tool was told to stop after this call."""
    before = _last_tool_stop
    return lambda: _last_tool_stop is not before

@eel.expose
def stopAllTools():
    global _last_tool_stop
    _last_tool_stop = object()
    results = {
        "auto_clicker": stopAutoClickerTool(),
        "auto_gifted_basic_bee": stopAutoGiftedBasicBeeTool(),
        "ssa_roller": stopSsaRollerTool(),
        "hotbar_buff": stopHotbarBuffTool(),
    }
    return {"ok": True, "results": results}

# A stop only asks a tool to stop; its worker finishes the step it is on first, and some steps
# never check (the Auto Gifted Basic Bee scroll scan reads the screen 40 times in a row).
TOOL_STOP_WAIT_SECONDS = 15.0

def waitForToolsToStop(timeout=TOOL_STOP_WAIT_SECONDS, service=None):
    """Wait for the tools that were asked to stop to actually exit, so none of them still owns input.
    False means a worker is still alive after `timeout` seconds, or `service`, which is called
    between polls so a command that must not wait behind this one can be handled, answered False.
    Either way the caller must not take over Roblox."""
    deadline = time.monotonic() + timeout
    while isAnyToolRunning() or isFinderJoining():
        if time.monotonic() >= deadline:
            return False
        if service is not None and service() is False:
            return False
        gevent.sleep(0.05)  # the app loop calls this, so the window and Discord still get a turn
    return True

# A tool start checks the displayed run state and only then starts a worker, so a request that
# passed that check can still start one after the macro's wait has looked at the workers. The macro
# takes this claim before it asks the tools to stop and keeps it until it owns Roblox; a tool start
# takes it without blocking, so a hotkey's thread never waits on the macro.
_tool_start_claim = threading.Lock()

def claimToolStarts(timeout=TOOL_STOP_WAIT_SECONDS, service=None):
    """Only True transfers the claim. A timeout or cancellation leaves it with the tool."""
    deadline = time.monotonic() + timeout
    while not _tool_start_claim.acquire(blocking=False):
        if time.monotonic() >= deadline:
            return False
        if service is not None and service() is False:
            return False
        gevent.sleep(0.05)  # the start that is already under way finishes on its own thread
    return True

def releaseToolStarts():
    """Let tools start again. Only a caller that holds the claim may call this."""
    _tool_start_claim.release()

def _startToolBesideNoMacro(start):
    """Run a tool's start so it cannot overlap a macro start. Refusing answers exactly as the
    displayed run state does, and a hotkey's thread is never blocked."""
    if not _tool_start_claim.acquire(blocking=False):
        return {"ok": False, "message": "Stop the macro before starting this tool."}
    try:
        if isFinderJoining():
            return {"ok": False, "message": "Roblox is still opening.", "joining": True}
        return start()
    finally:
        _tool_start_claim.release()

@eel.expose
def syncToolSession(session_id):
    """Reset GUI-scoped manual tools when the frontend is reloaded."""
    global _tool_session_id

    current_session = str(session_id or "").strip()
    if not current_session:
        return {
            "ok": False,
            "message": "Missing tool session id.",
            "status": _all_tool_statuses(),
        }

    is_new_session = current_session != _tool_session_id
    _tool_session_id = current_session

    if is_new_session:
        try:
            stopAllTools()
        except Exception:
            pass

    return {
        "ok": True,
        "reloaded": is_new_session,
        "status": _all_tool_statuses(),
    }

def _run_update(update_fn):
    def send_update_progress(percent, message):
        try:
            eel.updateProgress(percent, message)
        except Exception:
            pass

    try:
        updated = update_fn(send_update_progress)
    except Exception:
        updated = False
    if updated:
        eel.closeWindow()
        sys.exit()
    else:
        try:
            eel.updateButtonReset()
        except Exception:
            pass


@eel.expose
def update():
    def run(progress_callback):
        update_channel = settingsManager.loadAllSettings().get("update_channel", "stable")
        return updateModule.update(update_channel=update_channel, progress_callback=progress_callback)
    return _run_update(run)


@eel.expose
def updateFromHash(commit_hash):
    return _run_update(lambda progress_callback: updateModule.update_from_commit(commit_hash, progress_callback=progress_callback))

@eel.expose
def checkForUpdates():
    """Check for updates silently and return update information"""
    try:
        update_channel = settingsManager.loadAllSettings().get("update_channel", "stable")
        
        # The GitHub request blocks, so run it on a worker; on eel's loop it froze the window until GitHub answered.
        return gevent.get_hub().threadpool.apply(updateModule.check_for_updates_silent, (update_channel,))
    except Exception as e:
        terminal.warn(f"Error checking for updates: {e}")
        return None

@eel.expose
def getBeesmasOn():
    """Whether this version ships with Beesmas on"""
    from modules.macro.game_data import BEESMAS_ON
    return BEESMAS_ON

@eel.expose
def disableAutoUpdateCheck():
    """Disable automatic update checking by saving preference to generalsettings"""
    try:
        settingsManager.saveGeneralSetting("auto_update_check_disabled", True)
        return True
    except Exception as e:
        terminal.warn(f"Error disabling auto update check: {e}")
        return False

@eel.expose
def getAutoUpdateCheckDisabled():
    """Check if automatic update checking is disabled"""
    try:
        return settingsManager.loadAllSettings().get("auto_update_check_disabled", False)
    except Exception:
        return False

def log(time = "", msg = "", color = ""):
    eel.log(time, msg, color)

eel.expose(settingsManager.loadFields)
eel.expose(settingsManager.saveField) 
eel.expose(settingsManager.loadGatherEntry)
eel.expose(settingsManager.saveGatherEntry)
eel.expose(settingsManager.setGatherEntryField)
eel.expose(settingsManager.addGatherEntry)
eel.expose(settingsManager.removeGatherEntry)
eel.expose(settingsManager.moveGatherEntry)
eel.expose(settingsManager.loadSettings)
eel.expose(settingsManager.loadAllSettings)
eel.expose(settingsManager.applyMacroProfileChange)
eel.expose(settingsManager.saveProfileSetting)
eel.expose(settingsManager.saveGeneralSetting)
eel.expose(settingsManager.saveDictProfileSettings)

@eel.expose
def getSystemFonts():
    """Installed font families for Config > Appearance > Font, without macOS's hidden system fonts. Only macOS lists them; elsewhere the Font setting is hidden."""
    if sys.platform != "darwin":
        return []
    from AppKit import NSFontManager
    families = NSFontManager.sharedFontManager().availableFontFamilies()
    return sorted((str(name) for name in families if not str(name).startswith(".")), key=str.casefold)

# Profile management functions
eel.expose(settingsManager.listProfiles)
eel.expose(settingsManager.getCurrentProfile)
eel.expose(settingsManager.switchProfile)
eel.expose(settingsManager.createProfile)
eel.expose(settingsManager.deleteProfile)
eel.expose(settingsManager.duplicateProfile)
eel.expose(settingsManager.exportProfile)
eel.expose(settingsManager.importProfileContent)
eel.expose(settingsManager.importNatroConfig)

def updateGUI():
    # Load settings, add missing default task priorities, then load into frontend
    settings = settingsManager.loadAllSettings()

    try:
        defaults = settingsManager.getDefaultProfileSettings()

        # Ensure task_priority_order contains all default priority entries
        try:
            default_order = defaults.get("task_priority_order", []) or []
            tlist = settings.get("task_priority_order", []) or []
            changed = False
            for item in default_order:
                if item not in tlist:
                    tlist.append(item)
                    changed = True
            if changed:
                settingsManager.saveProfileSetting("task_priority_order", tlist)
                settings["task_priority_order"] = tlist
        except Exception:
            pass
    except Exception:
        pass

    eel.loadInputs(settings)
    eel.loadTasks()
    try:
        # not waited for: with only the Mini window open nothing answers, which held up the app for 10 seconds
        eel.refreshCurrentTabContent(settingsManager.getCurrentProfile())
    except Exception:
        pass

def toggleStartStop():
    eel.toggleStartStop()

def closeWindow():
    """Ask the app window to close itself, then give the message a moment to reach it."""
    mini_window.close_mini()
    try:
        eel.closeWindow()
        eel.sleep(0.5)
    except Exception:
        pass  # the window is already gone or never connected, so there is nothing to close

# 0=stop request, 1=start request, 2=running, 3=stopped, 4=disconnected, 6=paused
_run_state = 3

def setRunState(state):
    global _run_state, _night_hop_active, _server_hop_active
    changed = state != _run_state
    _run_state = state
    if changed:
        with _boost_window_lock:  # waits for a window that is being opened, then unpins it too
            if mini_window.tracker_opened():
                _pinBoostWindow()
    if state == 3:
        # Every run ends here, and Discord can start the next one without asking for a hop.
        _night_hop_active = _server_hop_active = False
    # A launcher that starts the macro names a file here to follow the run state.
    stateFile = os.environ.get("FUZZY_RUN_STATE_FILE")
    if stateFile:
        try:
            with open(stateFile, "w") as f:
                f.write(str(state))
        except OSError:
            pass

def getRunState():
    return _run_state

eel.expose(getRunState)
eel.expose(setRunState)

def setRecentLogs(logs):
    global _recent_logs
    _recent_logs = logs

@eel.expose
def getRecentLogs():
    # Return as a list of dicts for the frontend
    return _recent_logs[:]

@eel.expose
def exportLogs():
    """Everything the terminal has shown since the app opened or the logs were cleared, as text"""
    # on a worker for the same reason as checkForUpdates
    text = gevent.get_hub().threadpool.apply(terminal_log.read)
    if text.startswith(terminal_log.MISSING):
        app_log.tell("Export", f"{terminal_log.MISSING}, because it could not be saved. The disk may be full.", "orange")
    return text

@eel.expose
def clearRecentLogs():
    global _recent_logs
    if gevent.get_hub().threadpool.apply(terminal_log.clear):
        terminal.startup(settingsManager.getMacroVersion())  # support needs it in every export
    try:
        # If it's a multiprocessing.Manager.list, we use del or clear()
        if hasattr(_recent_logs, 'clear'):
            _recent_logs.clear()
        else:
            del _recent_logs[:]
    except Exception as e:
        terminal.warn(f"Error clearing logs: {e}")
        # Fallback to re-initializing if clear fails
        _recent_logs = []

# The mini window (webapp/mini.html) and Hide on Run. mini_window finds and moves the windows themselves.
_app_window = {}  # the app browser and the page addresses, set by launch()
_status_reader = None
_RUN_STATE_LABELS = {0: "Stopping…", 1: "Starting…", 2: "Running", 3: "Stopped", 4: "Reconnecting…", 6: "Paused"}


def _isPageOpen(*pages):
    return any(page in pages for page, _ in list(eel._websockets))


def _currentTask():
    """What the macro is doing, in the words the Discord status uses."""
    global _status_reader
    if _tool_status is None:
        return ""
    if _status_reader is None:
        from modules.discord_bot.richPresence import RichPresenceManager
        _status_reader = RichPresenceManager(None)
    try:
        presence = _tool_presence.value if _tool_presence is not None else ""
        current = presence if presence and presence.strip().lower() != "none" else _tool_status.value
        return _status_reader.parse_activity(current).get("state", "")
    except Exception:
        return ""


@eel.expose
def getMiniStatus():
    state = _run_state
    return {
        "runState": state,
        "label": _RUN_STATE_LABELS.get(state, "Stopped"),
        "task": _currentTask() if state in (2, 6) else "",
        "onTop": mini_window.is_on_top(),
        "hotbarBuff": _hotbar_buff_runner.get_status().get("state", "idle"),
    }


@eel.expose
def fitMiniWindow(height, viewport=None):
    """The mini page reports its content height and what its window shows, so the window fits it."""
    mini_window.fit_height(height, viewport)


@eel.expose
def openMiniWindow():
    if not _app_window.get("port_url"):
        return
    on_top = bool(settingsManager.loadAllSettings().get("mini_window_on_top", False))
    mini_window.open_mini(f"{_app_window['port_url']}/mini.html", on_top, _app_window.get("browser"), appBrowser.command)


@eel.expose
def openFullWindow():
    """Bring the main window back, or open it again if it was closed."""
    if _isPageOpen("", "index.html"):
        mini_window.restore_main()
        return
    start_url, browser = _app_window.get("start_url"), _app_window.get("browser")
    if not start_url:
        return
    try:
        if not browser:
            raise OSError("no app browser")
        subprocess.Popen(appBrowser.command(browser, start_url), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        webbrowser.open(start_url, new=2)


@eel.expose
def setMiniWindowOnTop(on_top):
    settingsManager.saveGeneralSetting("mini_window_on_top", bool(on_top))
    mini_window.set_on_top(bool(on_top))


def hideOnRun():
    """When the macro starts with Hide on Run on, open the mini window and minimize the main one."""
    if not settingsManager.loadAllSettings().get("hide_on_run", False):
        return
    openMiniWindow()
    mini_window.minimize_main()


def launch():

    import socket
    def get_free_port(start_port=8000, max_tries=100):
        port = start_port
        for _ in range(max_tries):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("localhost", port))
                    return port
                except OSError:
                    port += 1
        raise RuntimeError(f"No free port found in range {start_port}-{port}")

    port = get_free_port(8000, 100)
    port_url = f"http://localhost:{port}"
    # The top navigation is chosen by the page address, so the window opens straight into it
    start_url = f"{port_url}/" + ("?nav=top" if settingsManager.loadAllSettings().get("top_nav") else "")

    # Browsers let any site open a websocket to localhost, so refuse requests sent from another page's origin
    allowed_origins = {port_url, f"http://127.0.0.1:{port}"}
    @hook("before_request")
    def reject_foreign_origin():
        origin = request.headers.get("Origin")
        if origin and origin not in allowed_origins:
            abort(403, "Forbidden origin")

    def openInDefaultBrowser():
        eel.start('index.html', block=False, mode=None, port=port)
        eel.sleep(2)  # lets the page start; time.sleep would hold it back until after the browser looked for it
        webbrowser.open(start_url, new=2)

    browser = appBrowser.find()
    _app_window.update(browser=browser, port_url=port_url, start_url=start_url)
    mini_window.set_main_url(port_url)
    try:
        if not browser:
            raise EnvironmentError("no browser found")
        eel.start('index.html', mode="custom", block=False, port=port, cmdline_args=appBrowser.command(browser, start_url))
    except EnvironmentError:
        terminal.warn("No Chromium-based browser (Chrome, Ardia, Brave, Edge...) could be started. Opening in default browser...")
        openInDefaultBrowser()


@eel.expose
def sendTadAltToField(number, field):
    """Send one alt to a field now."""
    sync = tadAltSync.host_sync(settingsManager.loadAllSettings(), _tool_logger)
    error = sync.send_to_field(int(number), field)
    return {"ok": error is None, "message": error or ""}


@eel.expose
def getTadAltStatus():
    """Last command batch sent to each alt. Alts can't report back, so this only says what was sent."""
    return tadAltSync.read_status()
