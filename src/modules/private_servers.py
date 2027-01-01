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


MAX_LINK_LENGTH = 2048
MAX_SERVER_ID_LENGTH = 64
_LINK_VALUE = re.compile(r"[0-9A-Za-z_-]+")


def _linkTarget(link):
    """The kind and code of a Bee Swarm private server or share link, or None."""
    if not isinstance(link, str) or len(link) > MAX_LINK_LENGTH or not re.fullmatch(r"[!-~]+", link):
        return None
    try:
        parsed = urlparse(link)
        if parsed.scheme != "https" or parsed.netloc.lower() not in ("roblox.com", "www.roblox.com"):
            return None
    except ValueError:
        return None
    query = parse_qs(parsed.query)
    if parsed.path == "/share":
        if query.get("type") != ["Server"]:
            return None
        kind, key = "share", "code"
    elif re.match(rf"/games/{MAIN_GAME_PLACE_ID}(/|$)", parsed.path):
        # A game link with a share code is ambiguous; joining it must not turn into a share link.
        if any(name.lower() == "code" for name in query):
            return None
        kind, key = "place", "privateServerLinkCode"
    else:
        return None
    values = query.get(key, [])
    if len(values) != 1 or not _LINK_VALUE.fullmatch(values[0]):
        return None
    return kind, values[0]


def isPrivateServerLink(link):
    """Whether the link is a Bee Swarm private server or share link on roblox.com."""
    return _linkTarget(link) is not None


def canonicalLink(link):
    """One spelling of an accepted link, so joining now and rejoining with it saved go to the same place.

    Rejoining reads links more loosely than the check above, so the extra parts of a link are dropped.
    """
    target = _linkTarget(link)
    if target is None:
        return None
    kind, code = target
    if kind == "share":
        return f"https://www.roblox.com/share?code={code}&type=Server"
    return f"https://www.roblox.com/games/{MAIN_GAME_PLACE_ID}?privateServerLinkCode={code}"


def deeplink(link):
    """The Roblox app link for a link isPrivateServerLink accepted, as rejoining builds it."""
    target = _linkTarget(link)
    if target is None:
        raise ValueError("Not a Roblox private server link")
    kind, code = target
    if kind == "share":
        return f"roblox://navigation/share_links?code={code}&type=Server"
    return f"roblox://placeID={MAIN_GAME_PLACE_ID}&linkCode={code}"


# the main server, then the backups in the order rejoining tries them
LINK_SETTINGS = ("private_server_link", "fallback_private_server_link_1",
                 "fallback_private_server_link_2", "fallback_private_server_link_3")


def savedLinkTarget(link):
    """Where rejoining goes with a saved link, so one server is recognised however its link was written.

    Reads the link as RejoinMixin._privateServerDeeplink does, which is looser than _linkTarget."""
    link = str(link or "").strip()
    try:
        parsed = urlparse(link)
    except ValueError:
        return link
    query = {key.lower(): values for key, values in parse_qs(parsed.query).items()}
    key = next((key for key in ("code", "privateserverlinkcode", "privateserverlink", "linkcode") if query.get(key)), None)
    code = query[key][0] if key else link.rsplit("=", 1)[-1].split("&", 1)[0] if "=" in link else ""
    if not code:
        return link
    return f"{'share' if key == 'code' or 'share' in parsed.path.lower() else 'place'} {code}"


def useLinkChanges(settings, link):
    """The settings to change to make a link the main server. A backup that moves up leaves its slot."""
    target = savedLinkTarget(link)
    if savedLinkTarget(settings.get(LINK_SETTINGS[0])) == target:
        return {}
    changes = {key: "" for key in LINK_SETTINGS[1:] if savedLinkTarget(settings.get(key)) == target}
    return {LINK_SETTINGS[0]: link, **changes}


def backupLinkChanges(settings, link):
    """The settings to change to add a link as a backup, or None when every slot is full."""
    if savedLinkTarget(link) in [savedLinkTarget(settings.get(key)) for key in LINK_SETTINGS]:
        return {}
    free = next((key for key in LINK_SETTINGS[1:] if not str(settings.get(key) or "").strip()), None)
    return {free: link} if free else None


def _text(value, limit=60):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _count(value):
    return min(value, 1000000) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _texts(value):
    return [_text(item) for item in value if _text(item)][:20] if isinstance(value, list) else []


def _dict(value):
    return value if isinstance(value, dict) else {}


def _gifted(row):
    value = row.get("gifted")
    return 1 if value is True else _count(value)


def _requiredBees(requirements):
    """The bee requirements as data, for comparing with the game profile."""
    rows = requirements.get("required_bees")
    rules = [{"name": _text(row.get("name")), "count": _count(row.get("count")), "gifted": _gifted(row),
              "banned": row.get("notAllowed") is True}
             for row in (map(_dict, rows[:30] if isinstance(rows, list) else [])) if _text(row.get("name"))]
    others = _texts(_dict(requirements.get("gifted_bees")).get("other"))
    return rules + [{"name": name, "count": 0, "gifted": 1, "banned": False} for name in others]


def _bees(requirements):
    """The bee requirements as short phrases, such as "17x Buoyant Bee"."""
    phrases = []
    named = {}  # how many gifted ones each bee's own phrase already asks for
    rows = requirements.get("required_bees")
    for row in rows[:30] if isinstance(rows, list) else []:
        row = _dict(row)
        name = _text(row.get("name"))
        if not name:
            continue
        if row.get("notAllowed") is True:
            phrases.append(f"No {name}")
            continue
        phrase = f"{_count(row.get('count'))}x {name}" if _count(row.get("count")) else name
        if _gifted(row):
            phrase += f" ({_gifted(row)} gifted)"
            named[name] = max(_gifted(row), named.get(name, 0))
        phrases.append(phrase)
    gifted = _dict(requirements.get("gifted_bees"))
    for kind in ("fuzzy", "tadpole", "buoyant"):
        if _count(gifted.get(kind)) > named.get(f"{kind.title()} Bee", 0):
            phrases.append(f"{_count(gifted.get(kind))}x gifted {kind.title()} Bee")
    phrases += [f"Gifted {name}" for name in _texts(gifted.get("other")) if name not in named]
    return phrases


def parseServers(payload):
    """The listed servers with a usable link. Raises ValueError if the response changed shape."""
    rows = payload.get("servers") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("No server list in the response")
    servers, recognized, seen = [], 0, set()
    for row in rows:
        row = _dict(row)
        serverId = row.get("id")
        # the id goes into a website link that the system opens
        if not (isinstance(serverId, str) and len(serverId) <= MAX_SERVER_ID_LENGTH
                and re.fullmatch(r"[0-9A-Za-z_-]+", serverId)):
            continue
        recognized += 1
        link = row.get("link")
        link = link.strip() if isinstance(link, str) else ""
        link = canonicalLink(link)
        if not link or serverId in seen:
            continue
        seen.add(serverId)
        requirements, slots, tasks = (_dict(row.get(key)) for key in ("requirements", "slots", "tasks"))
        hives = slots.get("available")
        sprinkler = _text(requirements.get("minimum_sprinkler"))
        passive = _text(requirements.get("ssa_passive"))
        servers.append({
            "id": serverId,
            "link": link,
            "target": savedLinkTarget(link),
            "type": _text(row.get("server_type")),
            "field": _text(row.get("field")) or "Any",
            "hiveColor": _text(row.get("hive_color")) or "Any",
            "region": _text(row.get("region")),
            "hives": hives if type(hives) is int and 0 <= hives <= 6 else None,
            "bees": _count(requirements.get("minimum_bees")),
            "level": _count(requirements.get("minimum_level")),
            "sprinkler": "" if sprinkler in ("None", "N/A") else sprinkler,
            "ssa": requirements.get("ssa_required") is True,
            "passive": "" if passive == "None" else passive,
            "requiredBees": _bees(requirements),
            "beeRules": _requiredBees(requirements),
            "giftedRules": {kind: _count(_dict(requirements.get("gifted_bees")).get(kind))
                            for kind in ("buoyant", "tadpole", "fuzzy")},
            "allowedTasks": _texts(tasks.get("allowed")),
            "requiredTasks": _texts(tasks.get("required")),
            "has": _texts(row.get("server_has")),
            "restartsEveryHours": _count(row.get("restarts_every_hours")),
            "notes": _text(row.get("notes"), 2000),
            "updated": _text(row.get("updated_at"), 40),
        })
    if rows and not recognized:
        raise ValueError("No readable servers in the response")
    if rows and not servers:
        raise ValueError("No usable servers in the response")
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
        except requests.RequestException:
            error = "Couldn't reach Fuzzy Servers"
        else:
            try:
                servers = parseServers(response.json())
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
