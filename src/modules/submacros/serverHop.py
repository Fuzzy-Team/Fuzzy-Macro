import threading
import time

import requests

import modules.controls.keyboard as keyboardModule
import modules.misc.appManager as appManager
from modules.macro.game_data import MAIN_GAME_PLACE_ID
from modules.macro.rejoin import RejoinMixin, ServerListRateLimited, fetchPublicServers, publicServerLink
from modules.screen import virtual_display
from modules.screen.robloxWindow import RobloxWindowBounds

DEFAULT_CONFIG = {"target": "low", "auto": False, "max_hops": 0, "stop_at_night": True}
# Sort order the server list API uses for each target: fewest players first, or most players first.
SORT_ORDER = {"low": 1, "high": 2}
LOAD_TIMEOUT = 36
# A fetched list is reused for this long; the server list API only allows a few requests a minute.
LIST_MAX_AGE = 120
MAX_CONSECUTIVE_JOIN_FAILURES = 5
MAX_CONSECUTIVE_LIST_FAILURES = 3
MAX_RATE_LIMIT_WAITS = 5
# Pages tried in one search before a list with no usable servers counts as empty.
MAX_EMPTY_PAGES = 5


def normalize_config(config):
    config = config if isinstance(config, dict) else {}
    try:
        max_hops = int(config.get("max_hops", DEFAULT_CONFIG["max_hops"]))
    except (TypeError, ValueError):
        max_hops = DEFAULT_CONFIG["max_hops"]
    return {
        "target": config.get("target") if config.get("target") in SORT_ORDER else DEFAULT_CONFIG["target"],
        "auto": bool(config.get("auto", DEFAULT_CONFIG["auto"])),
        "max_hops": max(0, min(max_hops, 1000)),
        "stop_at_night": bool(config.get("stop_at_night", DEFAULT_CONFIG["stop_at_night"])),
    }


def is_joinable(row):
    """A server counts as full as soon as its player count reaches its limit, however the list was filtered."""
    playing, limit = row.get("playing"), row.get("maxPlayers")
    return isinstance(playing, int) and isinstance(limit, int) and 0 <= playing < limit


def server_candidates(rows, target, excluded=()):
    """Joinable servers not in excluded, one per id, best first: the fewest players for "low", the most for "high"."""
    unique = {}
    for row in rows:
        if is_joinable(row) and row["id"] not in excluded:
            unique.setdefault(row["id"], row)
    return sorted(unique.values(), key=lambda row: row["playing"], reverse=target == "high")


def fetch_server_page(target, cursor=None, limit=25, place_id=MAIN_GAME_PLACE_ID):
    """One page of the server list for the UI. Rows are marked full when they can't be joined."""
    try:
        rows, next_cursor, previous_cursor = fetchPublicServers(place_id, SORT_ORDER[target], cursor, limit)
    except ServerListRateLimited as exc:
        return {"ok": False, "message": f"Roblox is rate limiting the server list. Try again in {exc.retryAfter}s."}
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return {"ok": False, "message": f"Could not load the server list: {exc}"}
    servers = [
        {"id": row["id"], "playing": row.get("playing"), "max_players": row.get("maxPlayers"),
         "ping": row.get("ping"), "fps": row.get("fps"), "full": not is_joinable(row)}
        for row in rows
    ]
    return {"ok": True, "servers": servers, "next": next_cursor, "previous": previous_cursor, "fetched_at": time.time()}


class ServerHopRunner(RejoinMixin):
    def __init__(self, event_callback=None):
        self._event_callback = event_callback
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._status = self._fresh_status()
        self.robloxWindow = None

    def _fresh_status(self):
        return {"running": False, "state": "idle", "message": "Ready", "result": "", "hops": 0, "tried": 0, "server": ""}

    def get_status(self):
        with self._lock:
            return dict(self._status)

    def is_active(self):
        with self._lock:
            return bool(self._thread and self._thread.is_alive())

    def _update_status(self, **kwargs):
        with self._lock:
            self._status.update(kwargs)

    def _emit(self, event_name, **payload):
        if self._event_callback:
            try:
                self._event_callback(event_name, payload)
            except Exception:
                pass

    def start(self, config, run_state=3):
        if run_state != 3:
            return {"ok": False, "message": "Stop the macro before starting this tool."}
        config = normalize_config(config)
        with self._lock:
            if self._thread and self._thread.is_alive():
                return {"ok": False, "message": "The tool is already running."}
            self._stop_event.clear()
            self._status = self._fresh_status()
            self._status.update(running=True, state="starting", message="Loading the server list.")
            self._thread = threading.Thread(target=self._run, args=(config,), daemon=True)
            self._thread.start()
        self._emit("started", message="Server Hop started.")
        return {"ok": True, "message": "Server Hop started."}

    def stop(self):
        self._stop_event.set()
        thread = self._thread
        if thread and thread.is_alive():
            self._update_status(message="Stopping after the current step.")
            thread.join(timeout=0.5)
        return {"ok": True, "message": "Stop requested."}

    def _finish(self, result, message):
        self._update_status(running=False, state="idle", result=result, message=message)
        self._emit("finished", result=result, message=message)

    def _wait(self, seconds):
        """Sleep that ends early on stop. Returns True when stopped."""
        return self._stop_event.wait(seconds)

    # --- choosing the next server -------------------------------------------------------------

    def _next_server(self, config, search):
        """Pop the best unused server from this search's list, loading further pages when it runs dry.
        Returns a row, or a string saying why none could be found."""
        rate_limit_waits = list_failures = 0
        while not self._stop_event.is_set():
            if search["pool"] and time.time() - search["fetched_at"] > LIST_MAX_AGE:
                search.update(pool=[], cursor=None, empty_pages=0, restarted=False)
            if search["pool"]:
                return search["pool"].pop(0)
            if search["empty_pages"] >= MAX_EMPTY_PAGES:
                return "There are no joinable servers to hop to right now."
            try:
                rows, next_cursor, _ = fetchPublicServers(MAIN_GAME_PLACE_ID, SORT_ORDER[config["target"]], search["cursor"])
            except ServerListRateLimited as exc:
                rate_limit_waits += 1
                if rate_limit_waits > MAX_RATE_LIMIT_WAITS:
                    return "Roblox keeps rate limiting the server list."
                self._update_status(state="waiting", message=f"Roblox is rate limiting the server list. Waiting {exc.retryAfter}s.")
                self._wait(exc.retryAfter)
                continue
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                list_failures += 1
                if list_failures >= MAX_CONSECUTIVE_LIST_FAILURES:
                    return f"Could not load the server list: {exc}"
                self._wait(5 * list_failures)
                continue
            search["fetched_at"] = time.time()
            search["pool"] = server_candidates(rows, config["target"], search["seen"])
            # The last page leads back to the first, since servers come and go while hopping.
            search["cursor"] = next_cursor
            if search["pool"]:
                search["empty_pages"] = 0
                search["restarted"] = False
            elif next_cursor:
                search["empty_pages"] += 1
            elif search["restarted"]:
                search["empty_pages"] = MAX_EMPTY_PAGES
            else:
                search["restarted"] = True
        return None

    # --- joining ------------------------------------------------------------------------------

    def _join(self, server):
        """Open the server's link and wait for the game to load. Returns "joined", "failed" or "abort"."""
        self._update_status(
            state="joining", server=server["id"],
            message=f"Joining {server['id'][:8]} ({server['playing']}/{server['maxPlayers']} players).",
        )
        appManager.openDeeplink(publicServerLink(MAIN_GAME_PLACE_ID, server["id"]))
        start = time.time()
        error_scan_after = start + 5
        last_error_scan = 0
        saw_loading = False
        gone_checks = 0
        while not self._stop_event.is_set() and time.time() - start < LOAD_TIMEOUT:
            if appManager.isAppOpen("roblox"):
                try:
                    self.robloxWindow.setRobloxWindowBounds(setYOffset=False)
                except virtual_display.DisplayError:
                    raise
                except Exception:
                    pass
                # a text read takes a while and cannot be cut short, so never start one after a stop
                if self._stop_event.is_set():
                    break
                if time.time() >= error_scan_after and time.time() - last_error_scan >= 2:
                    last_error_scan = time.time()
                    try:
                        error = self._detectJoinError()
                    except Exception:
                        error = None
                    if error:
                        self._update_status(message=f"Join error {error['code'] or 'unknown'}: {error['reason']}.")
                        if error["action"] == "abort":
                            return "abort"
                        if error["action"] == "cooldown":
                            self._wait(30)
                        return "failed"
                loading = self._loadingScreenShowing()
                if loading:
                    saw_loading = True
                    gone_checks = 0
                elif loading is False and saw_loading:
                    gone_checks += 1
                    if gone_checks >= 2:
                        return "joined"
            if self._wait(1):
                break
        return "failed"

    def _is_night(self):
        from modules.macro.events import skyShowsNight
        appManager.openApp("Roblox")
        # opening Roblox can take a while; skip the fullscreen switch and the sky read once stopped
        if self._stop_event.is_set():
            return False
        self.robloxWindow.setRobloxWindowBounds(setYOffset=True)
        if self._wait(1):
            return False
        return skyShowsNight(self.robloxWindow, keyboardModule.keyboard.pagPress)

    # --- main loop ----------------------------------------------------------------------------

    def _run(self, config):
        try:
            self.robloxWindow = RobloxWindowBounds()
            search = {"pool": [], "cursor": None, "fetched_at": 0, "empty_pages": 0, "restarted": False, "seen": set()}
            hops = tried = failures = 0
            while not self._stop_event.is_set():
                if config["max_hops"] and hops >= config["max_hops"]:
                    return self._finish("success", f"Reached the maximum of {hops} hops.")
                server = self._next_server(config, search)
                if server is None:
                    break
                if isinstance(server, str):
                    return self._finish("error", server)
                # A server is tried once per run, so a failed or already visited one is never picked again.
                search["seen"].add(server["id"])
                tried += 1
                self._update_status(tried=tried)
                outcome = self._join(server)
                if self._stop_event.is_set():
                    break
                if outcome == "abort":
                    return self._finish("error", "Roblox says this account can't join the game. Stopping.")
                if outcome == "failed":
                    failures += 1
                    if failures >= MAX_CONSECUTIVE_JOIN_FAILURES:
                        return self._finish("error", f"{failures} joins in a row failed. Stopping.")
                    continue
                failures = 0
                hops += 1
                self._update_status(hops=hops, state="hopped", message=f"Hopped to server {server['id'][:8]} ({hops} hops).")
                if not config["auto"]:
                    return self._finish("success", f"Joined server {server['id'][:8]} ({server['playing']}/{server['maxPlayers']} players when listed).")
                if config["stop_at_night"] and self._is_night():
                    return self._finish("success", f"Night in server {server['id'][:8]} after {hops} hops. Stopping.")
                if self._wait(2):
                    break
            self._finish("stopped", "Stopped.")
        except Exception as exc:
            self._finish("error", str(exc))
