import os
import re
import signal
import sys
import time as timeModule
import threading
import traceback
import weakref
import shutil
import tempfile
import queue
from collections import deque
from datetime import datetime
from modules.logging import app_log, terminal, terminal_log
import modules.misc.settingsManager as settingsManager
from modules.screen.screenshot import mssScreenshot
import modules.logging.webhook as logWebhook
import mss
if sys.platform == "darwin":
    import mss.darwin
    mss.darwin.IMAGE_OPTIONS = 0
from modules.screen import virtual_display
from modules.screen.robloxWindow import RobloxWindowBounds

colors = {
    "red": "D22B2B",
    "light blue": "89CFF0",
    "blue": "89CFF0",
    "bright green": "7CFC00",
    "light green": "98FB98",
    "dark brown": "5C4033",
    "brown": "D27D2D",
    "purple": "954cf5",
    "orange": "FFA500",
    "pink": "FF8FAB",
    "yellow": "FFFF00",
}

PING_CATEGORY_ROUTES = {
    "ping_critical_errors": "critical_errors",
    "ping_disconnects": "disconnects",
    "ping_character_deaths": "character_deaths",
    "ping_vicious_bee": "combat",
    "ping_mondo_buff": "activities",
    "ping_ant_challenge": "activities",
    "ping_sticker_events": "activities",
    "ping_sticker_pickup": "sticker_events",
    "ping_mob_events": "combat",
    "ping_conversion_events": "activities",
    "ping_emergency_balloon": "activities",
    "ping_hourly_reports": "reports",
    "ping_guiding_star": "activities",
    "ping_unusual_sprouts": "activities",
    "ping_windy_bee": "activities",
    "ping_gummyball": "activities",
    "ping_night": "combat",
}

ALLOWED_PING_KEYS = {
    "ping_critical_errors",
    "ping_disconnects",
    "ping_character_deaths",
    "ping_emergency_balloon",
    "ping_hourly_reports",
    "ping_unusual_sprouts",
    "ping_windy_bee",
    "ping_gummyball",
    "ping_guiding_star",
    "ping_night",
    "ping_sticker_pickup",
}

ROUTE_FALLBACKS = {
    "reports": ["hourly_reports", "final_reports", "default"],
    "gathering": ["live_gather_report", "default"],
    "combat": ["mob_events", "vicious_bee", "character_deaths", "default"],
    "activities": ["boosts", "crafting", "sticker_events", "ant_challenge", "mondo_buff", "conversion_events", "planters", "collectibles", "quests", "badges", "guiding_star", "default"],
    "system": ["critical_errors", "disconnects", "stream", "default"],
    "live_gather_report": ["gathering", "default"],
    "hourly_reports": ["reports", "default"],
    "final_reports": ["reports", "default"],
    "critical_errors": ["system", "default"],
    "disconnects": ["system", "default"],
    "stream": ["system", "default"],
    "character_deaths": ["combat", "default"],
    "vicious_bee": ["combat", "default"],
    "mob_events": ["combat", "default"],
    "mondo_buff": ["activities", "default"],
    "ant_challenge": ["activities", "default"],
    "sticker_events": ["activities", "default"],
    "conversion_events": ["activities", "default"],
    "planters": ["activities", "default"],
    "collectibles": ["activities", "default"],
    "quests": ["activities", "default"],
    "badges": ["activities", "default"],
    "boosts": ["activities", "default"],
    "crafting": ["activities", "default"],
    "guiding_star": ["activities", "default"],
    "unusual_sprouts": ["activities", "default"],
}

ROUTE_CATEGORIES = [
    "default",
    "macro_status",
    "reports",
    "gathering",
    "combat",
    "activities",
    "system",
    "live_gather_report",
    "hourly_reports",
    "final_reports",
    "critical_errors",
    "disconnects",
    "character_deaths",
    "vicious_bee",
    "mob_events",
    "mondo_buff",
    "ant_challenge",
    "sticker_events",
    "conversion_events",
    "planters",
    "collectibles",
    "quests",
    "badges",
    "boosts",
    "crafting",
    "guiding_star",
    "unusual_sprouts",
    "stream",
]


def normalize_route_category(category):
    if not category:
        return None
    category = str(category).strip()
    if category in PING_CATEGORY_ROUTES:
        return PING_CATEGORY_ROUTES[category]
    if category.startswith("ping_"):
        category = category[5:]
    return category.replace("-", "_").replace(" ", "_")


CHANNEL_LINK = re.compile(r"^https://(?:\w+\.)?discord(?:app)?\.com/channels/(?:\d+|@me)/(\d+)(?:/\d+)?/?$")


def normalize_route(route):
    """Turn a pasted Discord channel link into its channel ID; anything else is returned trimmed."""
    route = str(route or "").strip()
    match = CHANNEL_LINK.match(route)
    return match.group(1) if match else route


def route_type(route):
    route = str(route or "").strip()
    if route.startswith("https://") and "/api/webhooks/" in route:
        return "webhook"
    if route.isdigit():
        return "bot"
    return None


def infer_route_category(title, desc=""):
    text = f"{title or ''} {desc or ''}".lower()
    if "hourly report" in text:
        return "reports"
    if "session complete" in text or "final report" in text:
        return "reports"
    if "gathering:" in text or "walking back to hive" in text:
        return "gathering"
    if "macro started" in text or "macro stopped" in text or "macro paused" in text or "macro resumed" in text:
        return "macro_status"
    if "stream" in text:
        return "system"
    if "planter" in text:
        return "activities"
    if "quest" in text:
        return "activities"
    if "badge" in text:
        return "badges"
    if "boost" in text or "afb" in text:
        return "activities"
    if "blender" in text or "crafted:" in text or "craft" in text:
        return "activities"
    if "collecting:" in text or "collected:" in text or "claimed" in text:
        return "activities"
    return "default"


def build_route_settings(settings):
    settings = settings or {}
    route_settings = {category: normalize_route(settings.get(f"route_{category}", "")) for category in ROUTE_CATEGORIES}
    # "both" mode keeps webhook delivery as the default, but a per-category channel ID
    # still needs the bot queue. Carry the mode, bot availability and fallback channel
    # with the routes so _deliver can resolve either route type.
    route_settings["_delivery_mode"] = get_delivery_mode(settings)
    route_settings["_bot_available"] = bool(str(settings.get("discord_bot_token", "") or "").strip())
    route_settings["_default_channel_id"] = normalize_route(settings.get("discord_channel_id", ""))
    return route_settings


def get_delivery_mode(settings):
    settings = settings or {}
    mode = str(settings.get("discord_delivery_mode", "") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if mode in ("both", "webhook", "discord_bot"):
        return mode
    enable_webhook = settings.get("enable_webhook", False)
    enable_bot = settings.get("discord_bot", False)
    if enable_webhook and enable_bot:
        return "both"
    if enable_bot:
        return "discord_bot"
    if enable_webhook:
        return "webhook"
    return "both"


def delivery_uses_webhook(settings):
    return get_delivery_mode(settings) in ("both", "webhook")


def delivery_uses_bot_commands(settings):
    return get_delivery_mode(settings) in ("both", "discord_bot")


def delivery_uses_bot_messages(settings):
    return get_delivery_mode(settings) == "discord_bot"


def get_default_delivery_route(settings):
    settings = settings or {}
    if delivery_uses_bot_messages(settings):
        return normalize_route(settings.get("discord_channel_id", ""))
    return settings.get("webhook_link", "")


def resolve_route(route_settings, category, legacy_webhook_url=""):
    route_settings = route_settings or {}
    category = normalize_route_category(category) or "default"
    candidates = [category] + ROUTE_FALLBACKS.get(category, ["default"])
    for candidate in candidates:
        route = str(route_settings.get(candidate, "") or "").strip()
        if route_type(route):
            return route, candidate, route_type(route)
    legacy = str(legacy_webhook_url or "").strip()
    if legacy:
        return legacy, "default", route_type(legacy)
    return "", category, None


def _resolve_kind_route(route_settings, category, kind, legacy_route=""):
    route_settings = route_settings or {}
    category = normalize_route_category(category) or "default"
    candidates = [category] + ROUTE_FALLBACKS.get(category, ["default"])
    for candidate in candidates:
        route = str(route_settings.get(candidate, "") or "").strip()
        if route_type(route) == kind:
            return route, candidate, kind
    legacy = str(legacy_route or "").strip()
    if route_type(legacy) == kind:
        return legacy, "default", kind
    return "", category, None


def resolve_webhook_route(route_settings, category, legacy_webhook_url=""):
    return _resolve_kind_route(route_settings, category, "webhook", legacy_webhook_url)


def resolve_bot_route(route_settings, category, legacy_route=""):
    return _resolve_kind_route(route_settings, category, "bot", legacy_route)


def getLogDir():
    """Hidden folder holding errors.log and the terminal's logs; the Config tab's Open Log Folder button opens it."""
    path = settingsManager.getUserDataPath(".logs")
    os.makedirs(path, exist_ok=True)
    return path


def logException(excType, exc, tb):
    """Append an uncaught exception and its stack to errors.log so users can send it to support."""
    try:
        header = f"#### {datetime.now():%Y-%m-%d %H:%M:%S} (pid {os.getpid()}) ####\n"
        with open(os.path.join(getLogDir(), "errors.log"), "a", encoding="utf-8") as f:
            f.write(header + "".join(traceback.format_exception(excType, exc, tb)) + "\n")
        terminal.error(f"Crashed: {excType.__name__}: {exc}. Saved to errors.log (Config tab, Open Log Folder)", where=terminal.raisedAt(tb))
    except Exception:
        pass  # if the log can't be written there is nothing more to do


def logHang(trace):
    """Append a frozen macro's full thread dump to errors.log. The Discord post only has the useful part."""
    try:
        with open(os.path.join(getLogDir(), "errors.log"), "a", encoding="utf-8") as f:
            f.write(f"#### {datetime.now():%Y-%m-%d %H:%M:%S} macro froze ####\n{trace}\n")
    except Exception:
        pass


def installCrashLog():
    """Log uncaught exceptions in this process's main thread and in its threads."""
    def onException(excType, exc, tb):
        if excType is not KeyboardInterrupt:  # Ctrl+C is a normal way to quit
            logException(excType, exc, tb)
        sys.__excepthook__(excType, exc, tb)

    sys.excepthook = onException
    if not hasattr(threading, "excepthook"):  # Python 3.7 has no thread hook, so thread crashes are only printed
        return

    printThreadException = threading.excepthook  # threading.__excepthook__ needs Python 3.10

    def onThreadException(args):
        if args.exc_type is not SystemExit:
            logException(args.exc_type, args.exc_value, args.exc_traceback)
        printThreadException(args)

    threading.excepthook = onThreadException


_stoppingPid = None  # shared with the app, see finishMessages


def runLogged(target, *args, stoppingPid=None):
    """Process target wrapper. multiprocessing prints a child's crash without calling sys.excepthook."""
    global _stoppingPid
    _stoppingPid = stoppingPid
    terminal.setSource("macro")
    terminal_log.join()
    installCrashLog()
    if sys.platform == "win32":
        # Ctrl+C reaches every process on the console. The app stops the macro itself, so it isn't reported as a crash.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        target(*args)
    except Exception:
        logException(*sys.exc_info())
        raise


def _attach_image(data, image):
    """Write a captured frame to a temp PNG for this message. If that fails, the message goes without it."""
    path = None
    try:
        fd, path = tempfile.mkstemp(prefix="fuzzy-webhook-", suffix=".png")
        os.close(fd)
        image.save(path, "PNG")
        data["imagePath"] = data["_temporaryImage"] = path
    except Exception as exc:
        terminal.warn(f"Could not save webhook screenshot: {exc}")
        log._cleanup_temp_image(path)


class _Outbox:
    """Encodes screenshots off the caller's thread, then hands messages on in the order they were logged.

    Messages logged while a screenshot is still encoding line up behind it.
    """
    MAX_PENDING_IMAGES = 2  # raw frames are 8 to 30+ MB each; past this the caller encodes its own

    def __init__(self):
        self._jobs = deque()  # a job stays here until it has been handed on
        self._lock = threading.Lock()
        self._running = False

    def busy(self):
        return bool(self._jobs)

    def wait(self, timeout):
        """Block until every message has been handed on, or the timeout passes."""
        deadline = timeModule.monotonic() + timeout
        while self.busy() and timeModule.monotonic() < deadline:
            timeModule.sleep(0.01)

    def send(self, put, data, image=None):
        if image is not None and sum(job[2] is not None for job in list(self._jobs)) >= self.MAX_PENDING_IMAGES:
            _attach_image(data, image)
            image = None
        with self._lock:
            if image is not None or self._jobs:
                self._jobs.append((put, data, image))
                if not self._running:
                    self._running = True
                    # not a daemon: a process that is exiting finishes these first
                    threading.Thread(target=self._run, daemon=False).start()
                return
        put(data)

    def _run(self):
        while True:
            with self._lock:
                if not self._jobs:
                    self._running = False
                    return
                put, data, image = self._jobs[0]
            try:
                if image is not None:
                    _attach_image(data, image)
                put(data)
            except Exception as exc:
                terminal.warn(f"Webhook queue error: {exc}")
            with self._lock:
                self._jobs.popleft()


# one per process, so messages from different loggers stay in order too
_outbox = _Outbox()


_webhookQueues = weakref.WeakSet()  # every logger's queue in this process


def finishMessages(timeout=15):
    """Wait until webhooks are sent and bot messages are with the bot, or the timeout passes. Release input
    first, and call it only right before the macro stops itself: unsent webhooks are lost when this process
    ends. The app is told first, so a disconnect pop-up can't restart the macro during the wait.
    Returns whether everything went out."""
    if _stoppingPid is not None:
        _stoppingPid.value = os.getpid()
    deadline = timeModule.monotonic() + timeout
    _outbox.wait(timeout)
    for pending in list(_webhookQueues):
        pending.wait(deadline - timeModule.monotonic())
    return not (_outbox.busy() or any(pending.queue.unfinished_tasks for pending in list(_webhookQueues)))


class webhookQueue:
    def __init__(self):
        _webhookQueues.add(self)
        self.queue = queue.Queue()
        self._lock = threading.Lock()
        self.worker_thread = None

    def _process_queue(self):
        while True:
            with self._lock:
                try:
                    data = self.queue.get_nowait()
                except queue.Empty:
                    self.worker_thread = None
                    break
            cleanupImage = None
            try:
                cleanupImage = data.pop("_temporaryImage", None)
                streamPin = data.pop("_streamPin", None)
                response = logWebhook.webhook(**data)
                if streamPin and response is not None and response.ok:
                    slot, generation = streamPin
                    message = response.json()
                    slot.confirm(generation, message.get("channel_id"), message.get("id"))
            except Exception as exc:
                terminal.warn(f"Webhook queue error: {exc}")
            finally:
                if cleanupImage:
                    try:
                        os.remove(cleanupImage)
                    except OSError:
                        pass
                self.queue.task_done()

    def wait(self, timeout):
        """Block until queued webhooks are sent, or the timeout passes."""
        deadline = timeModule.time() + timeout
        # the outbox first: it queues a message here before it stops being busy
        while (_outbox.busy() or self.queue.unfinished_tasks) and timeModule.time() < deadline:
            timeModule.sleep(0.1)

    def add_to_queue(self, data):
        with self._lock:
            self.queue.put(data)
            if self.worker_thread is None or not self.worker_thread.is_alive():
                self.worker_thread = threading.Thread(target=self._process_queue, daemon=True)
                self.worker_thread.start()

class log:
    # The bot process is the only reader of discordMessageQueue. With bot delivery
    # configured but no bot running (e.g. a blank token) nothing drains it, so cap the
    # backlog instead of letting a long unattended session grow it without bound.
    MAX_BOT_QUEUE_BACKLOG = 500

    def __init__(self, logQueue, enableWebhook, webhookURL, sendScreenshots, hourlyReportOnly=False, robloxWindow: RobloxWindowBounds = None, discordUserID=None, pingSettings=None, webhookTimeFormat=24, enableDiscordBot=False, discordMessageQueue=None, routeSettings=None):
        self.logQueue = logQueue
        self.webhookURL = webhookURL
        self.enableWebhook = enableWebhook
        self.enableDiscordBot = enableDiscordBot
        self.discordMessageQueue = discordMessageQueue
        self.routeSettings = routeSettings or {}
        self.hourlyReportOnly = hourlyReportOnly
        self.robloxWindow = robloxWindow
        self.sendScreenshots = sendScreenshots
        self.discordUserID = discordUserID
        self.pingSettings = pingSettings or {}
        self.webhookTimeFormat = webhookTimeFormat

        self.webhookQueue = webhookQueue()

    def log(self, msg):
        """Print a message without adding it to the app's log or Discord."""
        terminal.info(msg)

    def _capture_image(self, ss=None, imagePath=None):
        if not self.sendScreenshots:
            return None
        if imagePath:
            return imagePath
        if not ss:
            return None

        if self.robloxWindow:
            robloxWindow = self.robloxWindow
        else:
            robloxWindow = RobloxWindowBounds()
            try:
                robloxWindow.setRobloxWindowBounds()
            except virtual_display.DisplayError:
                return None

        screenshotRegions = {
            "screen": (robloxWindow.mx, robloxWindow.my, robloxWindow.mw, robloxWindow.mh),
            "honey-pollen": (robloxWindow.mx+robloxWindow.mw//2-320, robloxWindow.my+robloxWindow.yOffset, 650, 40),
            "sticker": (robloxWindow.mx+200, robloxWindow.my+70, 376, 225),
            "blue": (robloxWindow.mx+robloxWindow.mw*3/4, robloxWindow.my+robloxWindow.mh*2/3, robloxWindow.mw//4, robloxWindow.mh//3),
        }
        if ss not in screenshotRegions:
            return None

        # only the grab happens here, so the picture shows the moment of the message
        for _ in range(2):
            try:
                return mssScreenshot(*screenshotRegions[ss], hide_notifications=True)
            except mss.exception.ScreenShotError:
                timeModule.sleep(0.5)
            except virtual_display.DisplayError:
                # Roblox has no window here, or the display failed and the next input or check reports it.
                break
        return None

    @staticmethod
    def _snapshot_image(imagePath):
        if not imagePath or not os.path.exists(imagePath):
            return imagePath
        suffix = os.path.splitext(imagePath)[1] or ".png"
        fd, snapshotPath = tempfile.mkstemp(prefix="fuzzy-webhook-", suffix=suffix)
        os.close(fd)
        try:
            shutil.copyfile(imagePath, snapshotPath)
            return snapshotPath
        except Exception as exc:
            terminal.warn(f"Could not snapshot webhook image: {exc}")
            try:
                os.remove(snapshotPath)
            except OSError:
                pass
            return imagePath

    @staticmethod
    def _cleanup_temp_image(imagePath):
        if imagePath:
            try:
                os.remove(imagePath)
            except OSError:
                pass

    def _ping_user_id(self, route_category, ping_category=None):
        ping_key = ping_category
        if not ping_key:
            ping_key = f"ping_{normalize_route_category(route_category)}"
        if ping_key not in ALLOWED_PING_KEYS:
            return None
        if self.discordUserID and self.pingSettings.get(ping_key, False):
            return self.discordUserID
        return None

    def _both_mode_bot_routes(self):
        """True when "both" mode may use a channel-ID route, even if bot delivery is not the default."""
        return (
            self.routeSettings.get("_delivery_mode") == "both"
            and bool(self.routeSettings.get("_bot_available", False))
        )

    def _bot_messages_allowed(self):
        return self.enableDiscordBot or self._both_mode_bot_routes()

    def _bot_queue_ready(self):
        if self.discordMessageQueue is None or not self._bot_messages_allowed():
            return False
        try:
            return self.discordMessageQueue.qsize() < self.MAX_BOT_QUEUE_BACKLOG
        except (EOFError, OSError, NotImplementedError):
            return True  # The put below reports a broken queue.

    @staticmethod
    def _warn_bot_unavailable(title, desc):
        terminal.warn(f"Discord bot is off or its queue is full. Skipping message: {title} {desc}", key="bot-unavailable")
        app_log.tell("Discord", "The bot isn't running, so some messages were not sent. Check the bot token in Config.", "orange", every=3600)

    def _warn_no_route(self, title, desc):
        # Without Discord set up this is true of every message, and each is already on its own line.
        if self.enableDiscordBot or self.webhookURL or any(value for key, value in self.routeSettings.items() if key != "_delivery_mode"):
            terminal.warn(f"No Discord channel is set for this message. Skipping message: {title} {desc}", key="no-route", every=3600)
            app_log.tell("Discord", "Some messages have no channel, so they were not sent. Pick one for them in Config.", "orange", every=3600)

    def _send_discord_bot(self, channel_id, title, desc, time, color, imagePath=None, ping_user_id=None, time_format=None, fields=None, fallbackWebhook="", image=None, streamPin=None, extra=None):
        # Checked before the snapshot so a dropped message does not leak its temp copy.
        if not self._bot_queue_ready():
            self._warn_bot_unavailable(title, desc)
            return None
        # the bot reads the file after the macro has moved on, so give it its own copy
        imageCopy = self._snapshot_image(imagePath)
        data = {
            "channel_id": str(channel_id),
            "title": title,
            "desc": desc,
            "time": time,
            "color": color,
            "imagePath": imageCopy,
            "ping_user_id": ping_user_id,
            "time_format": time_format if time_format is not None else self.webhookTimeFormat,
            "fields": fields,
            "fallback_webhook": fallbackWebhook,
        }
        # keys starting with "_" are read by the bot only: they say which buttons a message carries
        data.update(extra or {})
        if streamPin:
            data["_streamGeneration"] = streamPin[1]
        if imageCopy != imagePath:
            data["_temporaryImage"] = imageCopy
        _outbox.send(self._put_bot, data, image)
        return None

    def _put_bot(self, data):
        # messages that waited behind a screenshot may have filled the queue since the first check
        if not self._bot_queue_ready():
            self._warn_bot_unavailable(data["title"], data["desc"])
            self._cleanup_temp_image(data.get("_temporaryImage"))
            return
        try:
            self.discordMessageQueue.put(data)
        except Exception as e:
            terminal.warn(f"Discord bot queue error: {e}")
            self._cleanup_temp_image(data.get("_temporaryImage"))

    def _can_deliver_route(self, route, resolved_type):
        if not route:
            return False
        if resolved_type == "webhook":
            return bool(self.enableWebhook)
        if resolved_type == "bot":
            return self._bot_queue_ready()
        return False

    def bot_text_route(self, title, desc, route_category=None):
        """The channel the bot posts this text to, or "" when it would not go out by bot.
        A tool that waits for buttons on the message asks this first, so it does not wait for a message
        that is never sent."""
        if self.hourlyReportOnly:
            return ""
        route, _, resolved_type = self._resolve_delivery(title, desc, None, route_category)
        if resolved_type == "bot" and self._can_deliver_route(route, resolved_type):
            return route
        return ""

    def can_send(self, title, ping_category):
        """Whether a message of this kind would go out, to skip work done only to send it."""
        if self.hourlyReportOnly:
            return False
        route, _, resolved_type = self._resolve_delivery(title, "", ping_category)
        return self._can_deliver_route(route, resolved_type)

    def _resolve_delivery(self, title, desc, ping_category=None, route_category=None):
        category = normalize_route_category(route_category) or normalize_route_category(ping_category) or infer_route_category(title, desc)
        if self.enableWebhook and not self.enableDiscordBot:
            if self._both_mode_bot_routes() and self.discordMessageQueue is not None:
                # Both transports are enabled: a category route may be either type.
                route, resolved_category, resolved_type = resolve_route(self.routeSettings, category, "")
                if not route or resolved_type not in ("webhook", "bot"):
                    route, resolved_category, resolved_type = resolve_webhook_route(self.routeSettings, category, self.webhookURL)
                if not route:
                    route, resolved_category, resolved_type = resolve_bot_route(
                        self.routeSettings, category, self.routeSettings.get("_default_channel_id", "")
                    )
            else:
                route, resolved_category, resolved_type = resolve_webhook_route(self.routeSettings, category, self.webhookURL)
        elif self.enableDiscordBot and not self.enableWebhook:
            route, resolved_category, resolved_type = resolve_bot_route(self.routeSettings, category, self.webhookURL)
        else:
            route, resolved_category, resolved_type = resolve_route(self.routeSettings, category, "")
            if not route:
                route, resolved_category, resolved_type = resolve_webhook_route(self.routeSettings, category, self.webhookURL)
        # The stream link opens the user's screen. In "both" mode, if the channel picked for it needs
        # a bot that isn't set up, keep that route so the link is skipped, not sent to another webhook.
        if (
            category == "stream"
            and "http" in (desc or "")
            and resolved_type == "webhook"
            and self.routeSettings.get("_delivery_mode") == "both"
        ):
            picked = resolve_route(self.routeSettings, category, "")
            if picked[2] == "bot":
                return picked
        return route, resolved_category, resolved_type

    def _deliver(self, title, desc, color, imagePath=None, ping_category=None, route_category=None, time_format=None, allow_hourly_only_filter=True, fields=None, image=None, streamPin=None, extra=None):
        if allow_hourly_only_filter and self.hourlyReportOnly:
            return

        time = timeModule.strftime("%H:%M:%S", timeModule.localtime())
        route, resolved_category, resolved_type = self._resolve_delivery(title, desc, ping_category, route_category)
        ping_user_id = self._ping_user_id(resolved_category, ping_category)
        time_format = time_format if time_format is not None else self.webhookTimeFormat

        if not route:
            self._warn_no_route(title, desc)
            return
        if resolved_type == "webhook":
            if not self.enableWebhook:
                return
            webhookImagePath = self._snapshot_image(imagePath)
            webhookData = {
                "url": route,
                "title": title,
                "desc": desc,
                "time": time,
                "color": colors.get(color, colors["light blue"]),
                "imagePath": webhookImagePath,
                "ping_user_id": ping_user_id,
                "time_format": time_format,
                "fields": fields,
            }
            if streamPin:
                webhookData["_streamPin"] = streamPin
            if webhookImagePath != imagePath:
                webhookData["_temporaryImage"] = webhookImagePath
            _outbox.send(self.webhookQueue.add_to_queue, webhookData, image)
            return
        if resolved_type == "bot":
            # The bot process sends the message here if Discord refuses the bot in its channel. The stream
            # link opens the user's screen, so it never moves to a channel they didn't pick for it.
            category = normalize_route_category(route_category) or normalize_route_category(ping_category) or infer_route_category(title, desc)
            fallbackWebhook = ""
            if self.enableWebhook and category != "stream":
                fallbackWebhook = resolve_webhook_route(self.routeSettings, category, self.webhookURL)[0]
            self._send_discord_bot(route, title, desc, time, colors.get(color, colors["light blue"]), imagePath, ping_user_id, time_format, fields, fallbackWebhook=fallbackWebhook, image=image, streamPin=streamPin, extra=extra)
            return
        terminal.warn(f"Invalid Discord route '{route}'. Expected https:// webhook or numeric channel ID.")

    def webhook(self, title, desc, color, ss=None, imagePath=None, ping_category=None, route_category=None, appLog=None, streamPin=None, extra=None):
        """appLog: (title, desc) for the app's log, when Discord's text is too technical for it.
        extra: bot-only keys (starting with "_") to add to the message the bot process receives."""
        appTitle, appDesc = appLog or (title, desc)
        time = timeModule.strftime("%H:%M:%S", timeModule.localtime())
        logData = {
            "type": "webhook",
            "time": time,
            "title": appTitle,
            "desc": appDesc,
            "color": colors.get(color, colors["light blue"]),
            "onlyInApp": appLog is not None
        }
        app_log.put(logData, self.logQueue)

        terminal.activity(title, desc, color)

        if self.hourlyReportOnly:
            return
        if ss and not imagePath and self.sendScreenshots:
            route, _, resolved_type = self._resolve_delivery(title, desc, ping_category, route_category)
            if not self._can_deliver_route(route, resolved_type):
                if not route:
                    self._warn_no_route(title, desc)
                elif resolved_type == "bot":
                    self._warn_bot_unavailable(title, desc)
                return

        capture = self._capture_image(ss, imagePath)
        image = None
        if capture is not None and not isinstance(capture, str):
            capture, image = None, capture
        # Settings and queue capacity can change during a slow capture.
        self._deliver(title, desc, color, capture, ping_category, route_category, self.webhookTimeFormat, image=image, streamPin=streamPin, extra=extra)

    def hourlyReport(self, title, desc, color, time_format=None, fields=None):
        self._deliver(title, desc, color, "hourlyReport.png", "ping_hourly_reports", "reports", time_format, allow_hourly_only_filter=False, fields=fields)
    
    def finalReport(self, title, desc, color, time_format=None, fields=None):
        app_log.tell(title, desc, color)
        # the sections already have the runtime and honey
        self._deliver(title, "" if fields else desc, color, "finalReport.png", "ping_hourly_reports", "reports", time_format, allow_hourly_only_filter=False, fields=fields)

    def replyToChannel(self, channel_id, desc, color, imagePath=None):
        """Answer a Discord command in the channel it was used in. The bot took the command, so this
        skips the notification routes and their settings."""
        app_log.tell("Discord", desc or "Sent a picture", color)
        data = {
            "channel_id": str(channel_id),
            "title": "",
            "desc": desc,
            "time": timeModule.strftime("%H:%M:%S", timeModule.localtime()),
            "color": colors[color],
            "imagePath": imagePath,
            "time_format": self.webhookTimeFormat,
        }
        # not _put_bot: it drops messages when notifications only use webhooks
        try:
            imageCopy = self._snapshot_image(imagePath)
            if imageCopy != imagePath:
                data["imagePath"] = data["_temporaryImage"] = imageCopy
            elif imagePath: # the copy failed, and a later request can overwrite the original before it is sent
                data.update(imagePath=None, desc="Could not attach the picture. Use the command again.", color=colors["red"])
            self.discordMessageQueue.put(data)
        except Exception as e:
            terminal.warn(f"Could not send a command reply to Discord: {e}")
            self._cleanup_temp_image(data.get("_temporaryImage"))

    def itemReport(self, title, desc, color, time_format=None, fields=None, imagePath="itemReport.png"):
        self._deliver(title, desc, color, imagePath, "ping_hourly_reports", "reports", time_format, allow_hourly_only_filter=False, fields=fields)
