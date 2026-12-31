"""Private Server Finder: the servers listed on Fuzzy Servers, in Tools."""
import threading
import webbrowser

from modules.misc import pilot_features

from . import servers

ID = "server_finder"
COLORS = ("any", "Blue", "Red", "White", "Mixed")
PASSIVES = ("Pop Star", "Gummy Star", "Scorching Star", "Guiding Star", "Star Shower", "Star Saw")
LIMITS = {"bees": 50, "level": 30}
GEAR_CHOICES = {"sprinkler": ("1", "2", "3", "4", "5"), "ssa": ("yes", "no"), "passive-1": PASSIVES, "passive-2": PASSIVES}
GEAR_COUNTS = ("buoyant", "buoyant-gifted", "tadpole", "tadpole-gifted", "fuzzy", "fuzzy-gifted", "windy")

_finder = servers.ServerFinder()


def _count(value, high):
    try:
        return min(high, max(0, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return None


def _cleanGear(gear):
    """The gear and bees the player filled in. Anything left out hasn't been said."""
    gear = gear if isinstance(gear, dict) else {}
    cleaned = {name: gear[name] for name, choices in GEAR_CHOICES.items() if gear.get(name) in choices}
    for name in GEAR_COUNTS:
        count = _count(gear.get(name), LIMITS["bees"])
        if count is not None:
            cleaned[name] = count
    return cleaned


def _clean(saved):
    return {
        "hive_color": saved.get("hive_color") if saved.get("hive_color") in COLORS else "any",
        "bees": _count(saved.get("bees"), LIMITS["bees"]) or 0,
        "level": _count(saved.get("level"), LIMITS["level"]) or 0,
        "gear": _cleanGear(saved.get("gear")),
    }


def load():
    profile = pilot_features.currentProfile()
    return {"profile": profile, "settings": _clean(pilot_features.loadSettings(ID))}


def save(changes, profile):
    if not isinstance(changes, dict) or not set(changes) <= {"hive_color", "bees", "level", "gear"}:
        raise ValueError("Unknown Server Finder setting")
    cleaned = _clean(changes)
    pilot_features.saveSettings(ID, {key: cleaned[key] for key in changes}, profile)
    return load()


def refresh():
    """Start reading the list. The panel asks for state() until it is there."""
    _finder.refresh()
    return state()


def state(version=None):
    return dict(_finder.state(version), busy=pilot_features.isBusy(), profile=pilot_features.currentProfile())


def join(serverId):
    if pilot_features.isBusy():
        return {"ok": False, "message": "Stop the macro and any running tool before joining."}
    server = _finder.find(serverId)
    if not server:
        return {"ok": False, "message": "That server is no longer listed."}
    from modules.misc import appManager
    threading.Thread(target=appManager.openDeeplink, args=(servers.deeplink(server["link"]),), daemon=True).start()
    return {"ok": True, "message": "Opening Roblox"}


def openPage(serverId=None):
    """Reporting and submitting need a Discord sign-in, so they happen on the website."""
    query = f"/?server={serverId}" if serverId and _finder.find(serverId) else "/"
    webbrowser.open(servers.SITE + query, new=2)


ACTIONS = {"load": load, "save": save, "refresh": refresh, "state": state, "join": join, "openPage": openPage}
