"""Bee Swarm's public server list, shared by Night Hop, Vic Hop and the Server Hop tool.

Requests are anonymous: no cookies, account details or anything else about the user.
"""
import json
import random
import re
import threading
import time
from urllib.parse import quote

import requests

from modules.logging import terminal
import modules.misc.settingsManager as settingsManager

ORDERS = {"emptiest": 1, "fullest": 2}  # Roblox's sortOrder: fewest players first, or most first
CACHE_SECONDS = 20  # Roblox allows about three list requests a minute
MAX_BACKOFF_SECONDS = 300
FAILED_MEMORY_SECONDS = 30 * 60
VISITED_MEMORY_SECONDS = 10 * 60
MAX_PAGES_PER_HOP = 3
MAX_HOPS = 100
HISTORY_FILE = "server_hop.json"


def requestServerPage(placeId, sortOrder=1, cursor=None):
    url = f"https://games.roblox.com/v1/games/{placeId}/servers/0?sortOrder={sortOrder}&excludeFullGames=true&limit=100"
    if cursor:
        url += f"&cursor={quote(cursor, safe='')}"
    return requests.get(url, timeout=10)


def parseServerPage(payload):
    """Return (servers with room, next page cursor). Raises ValueError if the response changed shape."""
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("No server list in the response")
    servers, understood = [], 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        serverId, playing, maxPlayers = row.get("id"), row.get("playing"), row.get("maxPlayers")
        # the id goes into a link that the system opens, so take only id characters
        if not (isinstance(serverId, str) and re.fullmatch(r"[0-9A-Za-z-]+", serverId)
                and isinstance(playing, int) and isinstance(maxPlayers, int)):
            continue
        understood += 1
        if playing >= maxPlayers:
            continue
        ping = row.get("ping")
        servers.append({"id": serverId, "playing": playing, "maxPlayers": maxPlayers,
                        "ping": ping if isinstance(ping, (int, float)) else None})
    if rows and not understood:
        raise ValueError("No readable servers in the response")
    cursor = payload.get("nextPageCursor")
    return servers, cursor if isinstance(cursor, str) and cursor else None


class ServerListError(Exception):
    def __init__(self, message, retryAfter=0):
        super().__init__(message)
        self.retryAfter = retryAfter


def _headerSeconds(headers, name):
    try:
        return max(0, int(float(headers.get(name))))
    except (TypeError, ValueError):
        return 0


class ServerList:
    """Pages the list on demand, caches each page briefly and backs off when rate limited."""

    def __init__(self, placeId, clock=time.monotonic):
        self._placeId = placeId  # passed in: modules.macro loads OpenCV, which this module doesn't need
        self._clock = clock
        self._lock = threading.Lock()
        self._cache = {}
        self._blockedUntil = 0
        self._strikes = 0

    def retryIn(self):
        return max(0, int(self._blockedUntil - self._clock() + 0.999))

    def page(self, order, cursor=None):
        """Return (servers, next cursor) for one page, or raise ServerListError."""
        with self._lock:
            key = (order, cursor)
            cached = self._cache.get(key)
            if cached and self._clock() - cached[0] < CACHE_SECONDS:
                return cached[1]
            if self.retryIn():
                raise ServerListError("Roblox limits how often the server list can be read", self.retryIn())
            try:
                response = requestServerPage(self._placeId, ORDERS[order], cursor)
            except requests.RequestException:
                raise ServerListError("Couldn't reach Roblox. Check your internet connection", CACHE_SECONDS)
            headers = response.headers
            if response.status_code == 429:
                self._strikes += 1
                wait = _headerSeconds(headers, "Retry-After") or _headerSeconds(headers, "x-ratelimit-reset") or 30
                wait = min(MAX_BACKOFF_SECONDS, wait * 2 ** (self._strikes - 1))
                self._blockedUntil = self._clock() + wait
                raise ServerListError("Roblox limits how often the server list can be read", wait)
            if response.status_code != 200:
                raise ServerListError(f"Roblox's server list returned error {response.status_code}", CACHE_SECONDS)
            try:
                result = parseServerPage(response.json())
            except ValueError:
                raise ServerListError("Roblox's server list came back in a format the macro doesn't recognise", CACHE_SECONDS)
            self._strikes = 0
            if headers.get("x-ratelimit-remaining") == "0":
                self._blockedUntil = self._clock() + _headerSeconds(headers, "x-ratelimit-reset")
            self._cache[key] = (self._clock(), result)
            return result

    def findTarget(self, order, excluded):
        """The emptiest or fullest server with room that isn't excluded, or None."""
        cursor = None
        for _ in range(MAX_PAGES_PER_HOP):
            servers, cursor = self.page(order, cursor)
            open_ = [server for server in servers if server["id"] not in excluded]
            if open_:
                best = (min if order == "emptiest" else max)(server["playing"] for server in open_)
                # pick among equals, so two presses (or two users) don't pile into one server
                return random.choice([server for server in open_ if server["playing"] == best])
            if not cursor:
                break
        return None


class HopHistory:
    """Servers that recently failed to join or were visited, and the current run's progress.

    The macro process writes the file and the GUI reads it.
    """

    def __init__(self, clock=time.time):
        self._clock = clock
        try:
            with open(settingsManager.getUserDataPath(HISTORY_FILE), encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        self.failed = self._recent(data.get("failed"), FAILED_MEMORY_SECONDS)
        self.visited = self._recent(data.get("visited"), VISITED_MEMORY_SECONDS)
        run = data.get("run")
        self.run = run if isinstance(run, dict) else {}

    def _recent(self, entries, maxAge):
        if not isinstance(entries, dict):
            return {}
        return {key: at for key, at in entries.items()
                if isinstance(at, (int, float)) and self._clock() - at < maxAge}

    def excluded(self):
        return set(self.failed) | set(self.visited)

    def markFailed(self, serverId):
        self.failed[serverId] = self._clock()
        self.save()

    def markVisited(self, serverId):
        self.visited[serverId] = self._clock()
        self.save()

    def hops(self, runId):
        return self.run.get("hops", 0) if self.run.get("id") == runId else 0

    def setProgress(self, runId, hops, message, done=False):
        self.run = {"id": runId, "hops": hops, "message": message, "done": done}
        self.save()

    def save(self):
        try:
            settingsManager.saveUserJson(HISTORY_FILE, {"failed": self.failed, "visited": self.visited, "run": self.run})
        except OSError as error:
            terminal.warn(f"Could not save Server Hop history: {error}")


def hopOptions(settings, order):
    """The Server Hop run the Tools tab asked for, from the saved settings."""
    try:
        limit = max(1, min(MAX_HOPS, int(settings.get("server_hop_limit", 10))))
    except (TypeError, ValueError):
        limit = 10
    keepHopping = bool(settings.get("server_hop_keep_hopping", False))
    return {
        "run": str(time.time()),
        "order": order if order in ORDERS else "emptiest",
        "limit": limit if keepHopping else 1,
        "stopAtNight": keepHopping and bool(settings.get("server_hop_stop_at_night", False)),
    }


class ServerBrowser:
    """The list shown in the Tools tab. Fetches run on a thread so the GUI never waits on Roblox."""

    def __init__(self, serverList):
        self.list = serverList
        self._lock = threading.Lock()
        self._pages = {order: {"servers": [], "cursor": None, "error": "", "updated": 0} for order in ORDERS}
        self._loading = set()

    def refresh(self, order, more=False):
        """Start reading the first page, or the next one. Returns the fetch thread, if one started."""
        if order not in ORDERS:
            return None
        with self._lock:
            cursor = self._pages[order]["cursor"] if more else None
            if order in self._loading or (more and not cursor):
                return None
            self._loading.add(order)
        thread = threading.Thread(target=self._fetch, args=(order, cursor), daemon=True)
        thread.start()
        return thread

    def _fetch(self, order, cursor):
        try:
            servers, nextCursor = self.list.page(order, cursor)
            with self._lock:
                page = self._pages[order]
                if cursor:
                    known = {server["id"] for server in page["servers"]}
                    servers = page["servers"] + [server for server in servers if server["id"] not in known]
                page.update(servers=servers, cursor=nextCursor, error="", updated=time.time())
        except ServerListError as error:
            with self._lock:
                self._pages[order]["error"] = str(error)
        except Exception as error:
            terminal.warn(f"Could not load the server list: {error!r}")
            with self._lock:
                self._pages[order]["error"] = "Couldn't load the server list"
        finally:
            with self._lock:
                self._loading.discard(order)

    def state(self, order):
        order = order if order in ORDERS else "emptiest"
        history = HopHistory()
        with self._lock:
            page = self._pages[order]
            servers = [dict(server, note="failed" if server["id"] in history.failed
                            else "visited" if server["id"] in history.visited else "")
                       for server in page["servers"]]
            return {
                "servers": servers,
                "hasMore": bool(page["cursor"]),
                "loading": order in self._loading,
                "error": page["error"],
                "retryIn": self.list.retryIn(),
                "age": int(time.time() - page["updated"]) if page["updated"] else None,
            }
