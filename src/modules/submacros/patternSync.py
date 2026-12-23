"""Pattern Sync: alts sent to the same field start their gather patterns together.

Every synced account posts to one shared channel through its Pattern Sync webhook, and every
account's Fuzzy Discord bot reads that channel. An alt posts once when it reaches a field, then
waits. The main's bot counts the arrivals it expects in that field and posts a go once they are
all in, or a timeout after the first. The main can also hold its Boost Start hotbar slots until
then. Bots hand messages to their macro through a small state file.

A webhook post takes ~0.2s and Discord pushes it to every bot at about the same time, so alts
start within a second of each other. Each account posts once per field, which stays far below
Discord's webhook (5 per 2s) and channel (30 per minute) limits.
"""
import copy
import json
import os
import threading
import time
import urllib.error
import uuid

from modules.misc import settingsManager
from modules.misc.macro_profile import fileLock, readFile, replaceFile

ARRIVED_PREFIX = "Pattern sync: "
ARRIVED = "Pattern sync: {} arrived in {}"
GO_PREFIX = "Pattern sync: go in "
ALT_WAIT_LIMIT = 45  # an alt starts anyway if the main never answers
MERGE_SECONDS = 120  # a second send to the same field this soon adds to the alts the main waits for
BARRIER_SECONDS = 15 * 60  # a boost lasts 15 minutes; an older wait is over
KEEP_SECONDS = 60 * 60
# One id per macro run. A TAD alt gets a new run on each ?start, so it syncs again in its new field.
SESSION_ID = uuid.uuid4().hex[:8]


def _normalize(field):
    return " ".join(str(field or "").lower().replace("_", " ").split())


def webhook(settings):
    return str(settings.get("pattern_sync_webhook", "") or "").strip()


def enabled(settings):
    return bool(settings.get("pattern_sync_enabled", False)) and bool(webhook(settings))


def timeout(settings):
    try:
        seconds = float(settings.get("pattern_sync_timeout", 30))
    except (TypeError, ValueError):
        seconds = 30
    return max(1.0, min(120.0, seconds))


def is_coordinator(settings):
    """The main: it sends TAD alts or field alts to fields, so it decides when they start."""
    if not enabled(settings):
        return False
    from modules.submacros.tadAltSync import enabled_alt_webhooks
    return settings.get("account_role") == "main" or bool(enabled_alt_webhooks(settings))


def is_synced_alt(settings):
    """An alt that waits for the others before its pattern: a TAD alt (Alt Mode) or a field alt."""
    if not enabled(settings):
        return False
    role = str(settings.get("account_role", "solo") or "solo")
    return str(settings.get("macro_mode", "normal") or "normal").strip().lower() == "alt" or role.startswith("field alt")


def state_path():
    return os.path.join(settingsManager.getProjectRoot(), "src", "data", "user", "pattern_sync.json")


_READ_CACHE = {}
_READ_CACHE_LOCK = threading.Lock()


def _read():
    path = state_path()
    try:
        stat = os.stat(path)
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        with _READ_CACHE_LOCK:
            cached = _READ_CACHE.get(path)
        if cached is not None and cached[0] == stamp:
            return copy.deepcopy(cached[1])
        data = json.loads(readFile(path))
        if not isinstance(data, dict):
            data = {}
        with _READ_CACHE_LOCK:
            _READ_CACHE[path] = (stamp, data)
        return copy.deepcopy(data)
    except (OSError, ValueError):
        with _READ_CACHE_LOCK:
            _READ_CACHE.pop(path, None)
        return {}


def _update(change):
    """Apply change(data) to the state file under a lock shared by the bot and the macro. Returns what change returns."""
    path = state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with fileLock(f"{path}.lock"):
        data = _read()
        result = change(data)
        temp = f"{path}.{os.getpid()}.tmp"
        with open(temp, "w", encoding="utf-8") as file:
            json.dump(data, file)
        replaceFile(temp, path)
        with _READ_CACHE_LOCK:
            _READ_CACHE.pop(path, None)
    return result


def parse(content):
    """("arrived", id, field) or ("go", None, field) for a Pattern Sync message, else None."""
    content = str(content or "").strip()
    if content.startswith(GO_PREFIX):
        field = _normalize(content[len(GO_PREFIX):])
        return ("go", None, field) if field else None
    if content.startswith(ARRIVED_PREFIX) and " arrived in " in content:
        sender, _, field = content[len(ARRIVED_PREFIX):].partition(" arrived in ")
        sender, field = sender.strip(), _normalize(field)
        if sender and " " not in sender and field:
            return ("arrived", sender, field)
    return None


def record(message, now=None):
    """Save a parsed message from the bot so the macro process can see it."""
    kind, sender, field = message
    now = time.time() if now is None else now

    def change(data):
        key = "arrivals" if kind == "arrived" else "goes"
        entries = [entry for entry in data.get(key, []) if isinstance(entry, dict) and now - entry.get("at", 0) < KEEP_SECONDS]
        entries.append({"id": sender, "field": field, "at": now} if kind == "arrived" else {"field": field, "at": now})
        data[key] = entries[-100:]

    _update(change)


def arm(settings, field, count, now=None):
    """The main has sent count alts to field: wait for them before the go and before its boost slots."""
    field = _normalize(field)
    if count <= 0 or not field or not is_coordinator(settings):
        return
    now = time.time() if now is None else now

    def change(data):
        barriers = data.setdefault("barriers", {})
        current = barriers.get(field)
        if isinstance(current, dict) and not current.get("released_at") and now - current.get("armed_at", 0) < MERGE_SECONDS:
            # TAD alts and field alts sent to one boosted field are one group
            current["expected"] = int(current.get("expected", 0)) + count
        else:
            barriers[field] = {"expected": count, "armed_at": now, "first_at": 0, "released_at": 0}
        for name in [name for name, barrier in barriers.items() if now - barrier.get("armed_at", 0) > KEEP_SECONDS]:
            del barriers[name]

    try:
        _update(change)
    except OSError as error:
        print(f"Could not save the pattern sync wait: {error}")


def pending(field, now=None):
    """The main's unreleased wait in field, or None."""
    now = time.time() if now is None else now
    barrier = _read().get("barriers", {}).get(_normalize(field))
    if isinstance(barrier, dict) and not barrier.get("released_at") and now - barrier.get("armed_at", 0) < BARRIER_SECONDS:
        return barrier
    return None


def coordinate(settings, field, arrival, now=None):
    """Run by the main's bot after an arrival (arrival=True) or when a timeout is due.
    Returns (post a go now, seconds until the timeout should be checked or None)."""
    field = _normalize(field)
    now = time.time() if now is None else now
    wait = timeout(settings)

    def change(data):
        barrier = data.get("barriers", {}).get(field)
        if not isinstance(barrier, dict) or now - barrier.get("armed_at", 0) >= BARRIER_SECONDS or barrier.get("released_at"):
            # nothing to wait for: an alt the main didn't send, or one that arrived after the go
            return arrival, None
        arrived = {entry.get("id") for entry in data.get("arrivals", [])
                   if isinstance(entry, dict) and entry.get("field") == field and entry.get("at", 0) >= barrier.get("armed_at", 0)}
        if not barrier.get("first_at") and arrived:
            barrier["first_at"] = now
        if len(arrived) >= int(barrier.get("expected", 0)) or (barrier.get("first_at") and now >= barrier["first_at"] + wait):
            barrier["released_at"] = now
            return True, None
        return False, (barrier["first_at"] + wait - now) if barrier.get("first_at") else None

    return _update(change)


def go_since(field, since):
    """True once a go for field was received at or after since."""
    field = _normalize(field)
    return any(isinstance(entry, dict) and entry.get("field") == field and entry.get("at", 0) >= since
               for entry in _read().get("goes", []))


def post(settings, message):
    """Post to the Pattern Sync webhook. Waits out one Discord rate limit. Returns False if it failed."""
    from modules.submacros.tadAltSync import TadAltSync
    url = webhook(settings)
    if not url:
        return False
    for attempt in range(2):
        try:
            TadAltSync._post_command(url, message)
            return True
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt:
                print(f"Could not post to the pattern sync webhook: {error}")
                return False
            try:
                retry = float(error.headers.get("Retry-After", 1))
            except (TypeError, ValueError):
                retry = 1
            time.sleep(min(5.0, max(0.1, retry)))
        except Exception as error:
            print(f"Could not post to the pattern sync webhook: {error}")
            return False
    return False


def post_in_background(settings, message):
    threading.Thread(target=post, args=(settings, message), name="pattern-sync-post", daemon=True).start()


def arrived_message(field):
    return ARRIVED.format(SESSION_ID, _normalize(field).title())


def go_message(field):
    return f"{GO_PREFIX}{_normalize(field).title()}"
