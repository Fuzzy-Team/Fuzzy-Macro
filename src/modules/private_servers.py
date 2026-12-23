"""Private servers listed on Fuzzy Servers, for the Tools tab's Server Finder.

Read-only and anonymous: the request carries no account details or anything else about the user.
The listings are written by other people, so every field is checked before it is shown or used.
"""
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

import requests

from modules.macro.game_data import MAIN_GAME_PLACE_ID

SITE = "https://servers.fuzzymacro.com"
CACHE_SECONDS = 60


def isPrivateServerLink(link):
    """Whether the link is a Bee Swarm private server or share link on roblox.com."""
    if not isinstance(link, str) or not re.fullmatch(r"[!-~]+", link):
        return False
    try:
        parsed = urlparse(link)
        if parsed.scheme != "https" or parsed.netloc.lower() not in ("roblox.com", "www.roblox.com"):
            return False
    except ValueError:
        return False
    query = parse_qs(parsed.query)
    if parsed.path == "/share":
        key = "code"
        if query.get("type") != ["Server"]:
            return False
    elif re.match(rf"/games/{MAIN_GAME_PLACE_ID}(/|$)", parsed.path):
        key = "privateServerLinkCode"
    else:
        return False
    return bool(re.fullmatch(r"[0-9A-Za-z_-]+", query.get(key, [""])[0]))


def deeplink(link):
    """The Roblox app link for a link isPrivateServerLink accepted, as rejoining builds it."""
    query = parse_qs(urlparse(link).query)
    if "code" in query:
        return f"roblox://navigation/share_links?code={query['code'][0]}&type=Server"
    return f"roblox://placeID={MAIN_GAME_PLACE_ID}&linkCode={query['privateServerLinkCode'][0]}"


def _text(value, limit=60):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _texts(value):
    return [_text(item) for item in value if _text(item)][:20] if isinstance(value, list) else []


def _dict(value):
    return value if isinstance(value, dict) else {}


def _bees(requirements):
    """The bee requirements as short phrases, such as "17x Buoyant Bee"."""
    phrases = []
    rows = requirements.get("required_bees")
    for row in rows[:30] if isinstance(rows, list) else []:
        name = _text(_dict(row).get("name"))
        if not name:
            continue
        if row.get("notAllowed"):
            phrases.append(f"No {name}")
            continue
        phrase = f"{_count(row.get('count'))}x {name}" if _count(row.get("count")) else name
        if _count(row.get("gifted")):
            phrase += f" ({row['gifted']} gifted)"
        phrases.append(phrase)
    gifted = _dict(requirements.get("gifted_bees"))
    for kind in ("fuzzy", "tadpole", "buoyant"):
        if _count(gifted.get(kind)):
            phrases.append(f"{gifted[kind]}x gifted {kind.title()} Bee")
    phrases += [f"Gifted {name}" for name in _texts(gifted.get("other"))]
    return phrases


def parseServers(payload):
    """The listed servers with a usable link. Raises ValueError if the response changed shape."""
    rows = payload.get("servers") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("No server list in the response")
    servers, understood = [], 0
    for row in rows:
        row = _dict(row)
        serverId = row.get("id")
        # the id goes into a website link that the system opens
        if not (isinstance(serverId, str) and re.fullmatch(r"[0-9A-Za-z_-]+", serverId)):
            continue
        understood += 1
        link = row.get("link")
        link = link.strip() if isinstance(link, str) else ""
        if not isPrivateServerLink(link):
            continue
        requirements, slots, tasks = (_dict(row.get(key)) for key in ("requirements", "slots", "tasks"))
        hives = slots.get("available")
        sprinkler = _text(requirements.get("minimum_sprinkler"))
        passive = _text(requirements.get("ssa_passive"))
        servers.append({
            "id": serverId,
            "link": link,
            "field": _text(row.get("field")) or "Any",
            "hiveColor": _text(row.get("hive_color")) or "Any",
            "region": _text(row.get("region")),
            "hives": hives if isinstance(hives, int) and 0 <= hives <= 6 else None,
            "bees": _count(requirements.get("minimum_bees")),
            "level": _count(requirements.get("minimum_level")),
            "sprinkler": "" if sprinkler == "None" else sprinkler,
            "ssa": bool(requirements.get("ssa_required")),
            "passive": "" if passive == "None" else passive,
            "requiredBees": _bees(requirements),
            "allowedTasks": _texts(tasks.get("allowed")),
            "requiredTasks": _texts(tasks.get("required")),
            "has": _texts(row.get("server_has")),
            "restartsEveryHours": _count(row.get("restarts_every_hours")),
            "notes": _text(row.get("notes"), 2000),
            "updated": _text(row.get("updated_at"), 40),
        })
    if rows and not understood:
        raise ValueError("No readable servers in the response")
    return servers


class ServerFinder:
    """Holds the last list. Fetches run on a thread so the GUI never waits on the website."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._servers = []
        self._error = ""
        self._loading = False
        self._fetched = None
        self._version = 0

    def refresh(self):
        """Start reading the list, unless it was just read. Returns the fetch thread, if one started."""
        with self._lock:
            fresh = self._fetched is not None and self._clock() - self._fetched < CACHE_SECONDS
            if self._loading or (fresh and not self._error):
                return None
            self._loading = True
        thread = threading.Thread(target=self._fetch, daemon=True)
        thread.start()
        return thread

    def _fetch(self):
        servers, error = None, ""
        try:
            response = requests.get(f"{SITE}/api/servers", headers={"x-fuzzy-macro-client": "fuzzy-macro"}, timeout=10)
            response.raise_for_status()
            servers = parseServers(response.json())
        except requests.RequestException:
            error = "Couldn't reach Fuzzy Servers"
        except Exception as exception:
            print(f"Could not load Fuzzy Servers: {exception!r}")
            error = "Fuzzy Servers sent a list the macro couldn't read"
        with self._lock:
            # a failed refresh keeps the list already shown
            if servers is not None:
                self._servers = servers
                self._fetched = self._clock()
                self._version += 1
            self._error = error
            self._loading = False

    def state(self, version=None):
        """The list is left out when the caller already has this version of it."""
        with self._lock:
            return {
                "servers": None if version == self._version else list(self._servers),
                "version": self._version,
                "loading": self._loading,
                "error": self._error,
            }

    def find(self, serverId):
        with self._lock:
            return next((server for server in self._servers if server["id"] == serverId), None)
