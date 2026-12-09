"""Macro Link: macros on the same local network share Vic Hop and Mondo hop work.

One machine hosts a small TCP hub; the others join it with the host's address and key.
The hosting app joins its own hub over loopback, so every machine runs the same client.

Wire format: one JSON object per line.
  hub -> client  {"t": "challenge", "v": 1, "nonce": hex}
  client -> hub  {"t": "hello", "id", "name", "proof": hmac_sha256(key, nonce + "|" + id)}
  hub -> client  {"t": "welcome"} or {"t": "denied", "reason"}
  client -> hub  {"t": "status", ...macro status}      every few seconds, also the heartbeat
  client -> hub  {"t": "event", "kind", "data"}        relayed to every other peer
  hub -> client  {"t": "peers", "peers", "activity"}  when anything changes
  hub -> client  {"t": "event", "from", "name", "kind", "data"}
  hub -> client  {"t": "assign", "kind": "vic_battle", "data": {"server", "field", "age"}}

Other features use the same seam: MacroLinkHandle.send(kind, data) and .events(kind) in the
macro process. Event kinds are free-form strings; the hub only interprets vic_found,
vic_battle and vic_report.

The hub only accepts loopback and private-network addresses, so it is never reachable from
the Internet even if a router forwards the port.
"""
import hashlib
import hmac
import ipaddress
import json
import queue
import secrets
import socket
import threading
import time
import uuid

PROTOCOL_VERSION = 1
DEFAULT_PORT = 47815
MAX_LINE = 64 * 1024
MAX_PEERS = 16
STATUS_EVERY = 5
PEER_TIMEOUT = 20
RECONNECT_EVERY = 5
# A found Vicious Bee is offered for as long as Fuzzy trusts an attack announcement.
BATTLE_TTL = 180
# An assigned main that hasn't started the battle by then can be passed over.
ASSIGN_TIMEOUT = 60
# A main whose join failed gets one more try at that battle, then leaves it to the hub.
MAX_ASSIGN_RETRIES = 1
MACRO_STATUS_TIMEOUT = 15
MAX_TEXT = 64
MAX_PENDING = 2 * MAX_PEERS
ROLES = ("main", "searcher")
COUNTERS = ("servers", "nights", "vics_found", "vics_killed", "mondo_servers", "mondos_killed")


def _proof(key, nonce, peer_id):
    return hmac.new(key.encode(), f"{nonce}|{peer_id}".encode(), hashlib.sha256).hexdigest()


def _allowed_address(host):
    try:
        address = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    if getattr(address, "ipv4_mapped", None):
        address = address.ipv4_mapped
    return address.is_loopback or address.is_private or address.is_link_local


def _text(value, limit=MAX_TEXT):
    return value[:limit] if isinstance(value, str) else ""


def _clean_status(status):
    """Keep only the fields the hub reads, with their types checked, so one peer's
    malformed status can't break the peer list for everyone."""
    counters = status.get("counters")
    counters = counters if isinstance(counters, dict) else {}
    return {
        "running": status.get("running") is True,
        "state": _text(status.get("state"), 20),
        "vic_role": status.get("vic_role") if status.get("vic_role") in ROLES else "",
        "mondo_role": status.get("mondo_role") if status.get("mondo_role") in ROLES else "",
        "join_new": status.get("join_new") is True,
        "join_in_progress": status.get("join_in_progress") is True,
        # a main can take a Mondo loot trip only while this is true
        "mondo_loot": status.get("mondo_loot") is True,
        "counters": {key: max(0, min(counters[key], 10**9)) for key in COUNTERS
                     if isinstance(counters.get(key), int) and not isinstance(counters.get(key), bool)},
    }


def _send_line(sock, message):
    data = (json.dumps(message, separators=(",", ":")) + "\n").encode()
    if len(data) > MAX_LINE:
        raise ValueError("message too large")
    sock.sendall(data)


def _queue_received(now, queued_at):
    """The instant a message was queued, on this process's monotonic clock. The stamp is
    wall-clock because it crosses a process boundary; the wait is measured here and clamped,
    so a clock adjustment can never date a message in the future."""
    wait = time.time() - queued_at if isinstance(queued_at, (int, float)) else 0.0
    return now - max(0.0, wait)


class _LineReader:
    def __init__(self, sock):
        self.sock = sock
        self.buffer = b""

    def read(self):
        """Next decoded message, or None when the connection closed or sent something invalid."""
        while b"\n" not in self.buffer:
            if len(self.buffer) > MAX_LINE:
                return None
            chunk = self.sock.recv(4096)
            if not chunk:
                return None
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        try:
            message = json.loads(line)
        except ValueError:
            return None
        return message if isinstance(message, dict) else None


def local_addresses():
    """This machine's private IPv4 addresses, for telling joiners where to connect."""
    found = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # No packet is sent; this only asks the OS which interface routes to a LAN.
            probe.connect(("192.168.0.1", 9))
            found.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    return [a for a in dict.fromkeys(found) if _allowed_address(a) and not a.startswith("127.")]


class Hub:
    """Accepts peers, keeps their status and hands found Vicious Bees to mains."""

    def __init__(self, key, port=DEFAULT_PORT, bind=""):
        self.key = key
        self.port = port
        self.bind = bind
        self.lock = threading.RLock()
        self.peers = {}        # id -> {"sock", "name", "status", "seen", "online", "address"}
        self.battles = {}      # server -> {"field", "found", "fighters", "assigned", "done"}
        self.activity = []
        self.server = None
        self.pending = 0       # connections that haven't finished signing in
        self.stopped = threading.Event()

    def start(self):
        self.server = socket.create_server((self.bind, self.port), family=socket.AF_INET, reuse_port=False)
        self.server.settimeout(1)
        threading.Thread(target=self._accept_loop, daemon=True, name="macro-link-hub").start()
        threading.Thread(target=self._sweep_loop, daemon=True, name="macro-link-sweep").start()

    def stop(self):
        self.stopped.set()
        try:
            self.server.close()
        except Exception:
            pass
        with self.lock:
            for peer in self.peers.values():
                self._close(peer)

    def _close(self, peer):
        sock = peer.get("sock")
        peer["sock"] = None
        peer["online"] = False
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _log(self, text):
        self.activity = (self.activity + [{"at": time.time(), "text": text}])[-12:]

    def _accept_loop(self):
        while not self.stopped.is_set():
            try:
                sock, address = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with self.lock:
                too_many = self.pending >= MAX_PENDING
                if not too_many:
                    self.pending += 1
            if too_many or not _allowed_address(address[0]):
                if not too_many:
                    with self.lock:
                        self.pending -= 1
                sock.close()
                continue
            threading.Thread(target=self._serve, args=(sock, address[0]), daemon=True).start()

    def _serve(self, sock, address):
        peer_id = None
        signing_in = True
        try:
            sock.settimeout(10)
            nonce = secrets.token_hex(16)
            _send_line(sock, {"t": "challenge", "v": PROTOCOL_VERSION, "nonce": nonce})
            reader = _LineReader(sock)
            hello = reader.read()
            if (not hello or hello.get("t") != "hello" or not isinstance(hello.get("id"), str)
                    or not 0 < len(hello["id"]) <= MAX_TEXT):
                return
            if not hmac.compare_digest(str(hello.get("proof", "")), _proof(self.key, nonce, hello["id"])):
                _send_line(sock, {"t": "denied", "reason": "wrong key"})
                return
            with self.lock:
                online = sum(1 for p in self.peers.values() if p["online"])
                existing = self.peers.get(hello["id"])
                if existing is None and online >= MAX_PEERS:
                    _send_line(sock, {"t": "denied", "reason": "hub is full"})
                    return
                if existing is not None:
                    self._close(existing)     # a reconnect replaces the old socket
                    self._release(hello["id"])
                peer_id = hello["id"]
                self.peers[peer_id] = {
                    "sock": sock, "name": str(hello.get("name") or "Unknown")[:60], "address": address,
                    "status": existing["status"] if existing else {}, "seen": time.monotonic(), "online": True,
                    "assigned": {},
                }
                self._log(f"{self.peers[peer_id]['name']} joined")
                _send_line(sock, {"t": "welcome"})
                self.pending -= 1
                signing_in = False
            self._broadcast_peers()
            sock.settimeout(PEER_TIMEOUT)
            while not self.stopped.is_set():
                message = reader.read()
                if message is None:
                    return
                self._handle(peer_id, message)
        except (OSError, ValueError):
            return
        finally:
            with self.lock:
                if signing_in:
                    self.pending -= 1
                peer = self.peers.get(peer_id)
                if peer is not None and peer["sock"] is sock:
                    self._close(peer)
                    self._release(peer_id)
                    self._log(f"{peer['name']} left")
                else:
                    try:
                        sock.close()
                    except OSError:
                        pass
            if peer_id is not None:
                self._broadcast_peers()

    def _handle(self, peer_id, message):
        with self.lock:
            peer = self.peers[peer_id]
            peer["seen"] = time.monotonic()
            kind = message.get("t")
            if kind == "status":
                status = message.get("status")
                if isinstance(status, dict):
                    peer["status"] = _clean_status(status)
            elif kind == "event" and isinstance(message.get("kind"), str) and 0 < len(message["kind"]) <= MAX_TEXT:
                data = message.get("data") if isinstance(message.get("data"), dict) else {}
                self._vic_event(peer_id, message["kind"], data)
                relay = {"t": "event", "from": peer_id, "name": peer["name"], "kind": message["kind"], "data": data}
                for other_id, other in self.peers.items():
                    if other_id != peer_id and other["online"]:
                        self._send(other, relay)
            else:
                return
            self._dispatch()
        self._broadcast_peers()

    def _vic_event(self, peer_id, kind, data):
        server = data.get("server")
        if not isinstance(server, str) or not 0 < len(server) <= MAX_TEXT:
            return
        name = self.peers[peer_id]["name"]
        field = _text(data.get("field"), 20)
        if kind in ("vic_battle", "vic_report"):
            self.peers[peer_id]["assigned"].pop(server, None)    # it answered the assignment
        battle = self.battles.get(server)
        if battle is not None and battle["done"]:
            return      # defeated; a late report from another macro doesn't reopen it
        if kind in ("vic_found", "vic_battle"):
            if battle is None:
                if len(self.battles) >= 4 * MAX_PEERS:
                    return
                battle = self.battles[server] = {"field": field, "found": time.monotonic(), "fighters": set(),
                                                 "assigned": set(), "tried": set(), "done": False}
                if kind == "vic_found":
                    self._log(f"{name} found a Vicious Bee in {field.title()}")
            if kind == "vic_battle":
                battle["fighters"].add(peer_id)
                battle["tried"].add(peer_id)
                self._log(f"{name} is fighting the Vicious Bee in {field.title() or battle['field'].title()}")
        elif kind == "vic_report" and battle is not None:
            battle["fighters"].discard(peer_id)
            battle["assigned"].discard(peer_id)
            if data.get("dead"):
                battle["done"] = True
                self._log(f"{name} defeated the Vicious Bee in {battle['field'].title()}")
            else:
                self._log(f"{name} left the Vicious Bee battle in {battle['field'].title()} without a confirmed defeat")

    def _release(self, peer_id):
        """A peer that left can no longer be fighting or about to fight; its battles open up again.
        A battle it was sent but never started is offered to it again after it rejoins."""
        for battle in self.battles.values():
            was_offered = peer_id in battle["assigned"]
            was_fighting = peer_id in battle["fighters"]
            if was_offered and not was_fighting:
                battle["tried"].discard(peer_id)
            battle["fighters"].discard(peer_id)
            battle["assigned"].discard(peer_id)

    def _release_peer(self, peer):
        """The same for a peer closed outside _serve, where only its dict is at hand."""
        for peer_id, known in self.peers.items():
            if known is peer:
                self._release(peer_id)
                return

    def _free_main(self, peer):
        status = peer["status"]
        now = time.monotonic()
        busy = any(now - at < ASSIGN_TIMEOUT for at in peer["assigned"].values())
        return (peer["online"] and status.get("running") and status.get("vic_role") == "main"
                and status.get("state") != "battling" and not busy)

    def _dispatch(self):
        """Offer each open battle: a new one to one main that joins new battles, one that is
        already being fought to every free main that joins in-progress battles."""
        now = time.monotonic()
        for server, battle in list(self.battles.items()):
            if now - battle["found"] > BATTLE_TTL:
                del self.battles[server]
                continue
            if battle["done"]:
                continue
            # A main that was sent but never started the fight stops holding the battle.
            for peer_id in list(battle["assigned"]):
                sent = self.peers[peer_id]["assigned"].get(server)
                if sent is None or now - sent > ASSIGN_TIMEOUT:
                    battle["assigned"].discard(peer_id)
            started = bool(battle["fighters"])
            if battle["assigned"] and not started:
                continue    # a main is on its way; wait for it to start or time out
            option = "join_in_progress" if started else "join_new"
            candidates = [(peer_id, peer) for peer_id, peer in self.peers.items()
                          if peer_id not in battle["tried"] and self._free_main(peer) and peer["status"].get(option)]
            if not started:
                candidates = candidates[:1]
            for peer_id, peer in candidates:
                battle["assigned"].add(peer_id)
                battle["tried"].add(peer_id)
                peer["assigned"][server] = now
                self._send(peer, {"t": "assign", "kind": "vic_battle",
                                  "data": {"server": server, "field": battle["field"], "age": now - battle["found"]}})
                # _send closes the peer when the write fails, so only a live socket gets a Sent line.
                if peer["online"]:
                    self._log(f"Sent {peer['name']} to the Vicious Bee in {battle['field'].title()}")

    def _send(self, peer, message):
        sock = peer.get("sock")
        if sock is None:
            return
        try:
            _send_line(sock, message)
        except (OSError, ValueError):
            self._close(peer)
            self._release_peer(peer)

    def _peer_rows(self):
        now = time.monotonic()
        rows = []
        for peer_id, peer in self.peers.items():
            status = peer["status"]
            running = bool(status.get("running")) and peer["online"]
            rows.append({
                "id": peer_id, "name": peer["name"], "online": peer["online"], "running": running,
                "state": status.get("state", "") if running else "", "vic_role": status.get("vic_role", ""),
                "mondo_role": status.get("mondo_role", ""), "mondo_loot": bool(status.get("mondo_loot")),
                "join_new": bool(status.get("join_new")),
                "join_in_progress": bool(status.get("join_in_progress")),
                "counters": {key: int(status.get("counters", {}).get(key, 0) or 0) for key in COUNTERS},
                "seen": round(now - peer["seen"], 1),
            })
        return rows

    def _broadcast_peers(self):
        with self.lock:
            message = {"t": "peers", "peers": self._peer_rows(), "activity": self.activity}
            for peer in self.peers.values():
                if peer["online"]:
                    self._send(peer, message)

    def _sweep_loop(self):
        while not self.stopped.wait(STATUS_EVERY):
            changed = False
            with self.lock:
                for peer_id, peer in self.peers.items():
                    if peer["online"] and time.monotonic() - peer["seen"] > PEER_TIMEOUT:
                        self._close(peer)
                        self._release(peer_id)
                        self._log(f"{peer['name']} stopped responding")
                        changed = True
                before = len(self.battles)
                self._dispatch()
                changed = changed or len(self.battles) != before
            if changed:
                self._broadcast_peers()


class Client:
    """One connection to a hub, reconnecting until stopped. on_message gets every hub message."""

    def __init__(self, host, port, key, peer_id, name, status, on_message, on_lost=None):
        self.host, self.port, self.key = host, port, key
        self.peer_id, self.name = peer_id, name
        self.status = status            # callable returning this machine's status dict
        self.on_message = on_message
        self.on_lost = on_lost          # told when the link drops, so stale peers can go
        self.sock = None
        self.connected = False
        self.error = ""
        self.lock = threading.Lock()
        self.stopped = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="macro-link-client").start()
        threading.Thread(target=self._heartbeat, daemon=True, name="macro-link-heartbeat").start()

    def stop(self):
        self.stopped.set()
        self._drop()

    def send(self, message):
        with self.lock:
            if self.sock is None:
                return False
            try:
                _send_line(self.sock, message)
                return True
            except (OSError, ValueError):
                pass
        self._drop()
        return False

    def _drop(self):
        with self.lock:
            sock, self.sock = self.sock, None
            self.connected = False
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _heartbeat(self):
        while not self.stopped.wait(STATUS_EVERY):
            self.send({"t": "status", "status": self.status()})

    def _run(self):
        while not self.stopped.is_set():
            try:
                sock = socket.create_connection((self.host, self.port), timeout=10)
            except (OSError, UnicodeError) as exc:
                reason = getattr(exc, "strerror", None) or exc
                self.error = f"Could not reach {self.host}:{self.port} ({reason})"
                self.stopped.wait(RECONNECT_EVERY)
                continue
            try:
                if not _allowed_address(sock.getpeername()[0]):
                    raise ConnectionError("Macro Link only connects to addresses on your own network")
                reader = _LineReader(sock)
                challenge = reader.read()
                if not challenge or challenge.get("t") != "challenge" or challenge.get("v") != PROTOCOL_VERSION:
                    raise ConnectionError("the host runs a different Macro Link version")
                _send_line(sock, {"t": "hello", "id": self.peer_id, "name": self.name,
                                  "proof": _proof(self.key, str(challenge.get("nonce", "")), self.peer_id)})
                reply = reader.read()
                if not reply or reply.get("t") != "welcome":
                    raise ConnectionError((reply or {}).get("reason") or "the host closed the connection")
                sock.settimeout(PEER_TIMEOUT)
                with self.lock:
                    self.sock = sock
                    self.connected = True
                self.error = ""
                self.send({"t": "status", "status": self.status()})
                while not self.stopped.is_set():
                    message = reader.read()
                    if message is None:
                        break
                    self.on_message(message)
                if not self.stopped.is_set():
                    self.error = "Lost the connection to the host"
            except (OSError, ConnectionError, ValueError) as exc:
                self.error = str(exc) or "connection failed"
            finally:
                with self.lock:
                    if self.sock is sock:
                        self.sock = None
                    self.connected = False
                try:
                    sock.close()
                except OSError:
                    pass
                if self.on_lost is not None:
                    self.on_lost(self)
            self.stopped.wait(RECONNECT_EVERY)


class Node:
    """App-process side: owns the hub (when hosting) and the client, and talks to the macro
    process through two manager queues."""

    def __init__(self, to_macro, from_macro):
        self.to_macro = to_macro
        self.from_macro = from_macro
        self.peer_id = uuid.uuid4().hex
        self.hub = None
        self.client = None
        self.config = None
        self.error = ""
        self.addresses = []
        self.peers = []
        self.activity = []
        self.macro_status = {}
        self.macro_seen = 0.0
        self.lock = threading.Lock()
        threading.Thread(target=self._pump, daemon=True, name="macro-link-pump").start()

    def apply(self, settings):
        """(Re)start from the general settings. Returns the settings it changed (a new key)."""
        mode = settings.get("link_mode", "off")
        changed = {}
        try:
            port = int(settings.get("link_port", DEFAULT_PORT))
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        key = str(settings.get("link_key", "") or "").strip()
        if mode == "host" and len(key) < 6:
            key = secrets.token_urlsafe(9)
            changed["link_key"] = key
        address = str(settings.get("link_host_address", "") or "").strip()
        config = (mode, port, key, address)
        with self.lock:
            if config == self.config and (mode == "off" or self.client is not None):
                return changed
            self._shutdown()
            self.config = config
            self.error = ""
            if mode == "host":
                if not 1 <= port <= 65535:
                    self.error = f"Could not host on port {port} (the port must be between 1 and 65535)"
                    return changed
                try:
                    self.hub = Hub(key, port)
                    self.hub.start()
                except OSError as exc:
                    self.hub = None
                    self.error = f"Could not host on port {port} ({exc.strerror or exc})"
                    return changed
                self.addresses = [f"{a}:{port}" for a in local_addresses()]
                self._connect("127.0.0.1", port, key)
            elif mode == "join":
                if not address:
                    self.error = "Enter the host's address"
                elif len(key) < 6:
                    self.error = "Enter the host's key"
                else:
                    host, _, explicit = address.rpartition(":") if ":" in address else (address, "", "")
                    try:
                        target_port = int(explicit) if explicit else port
                    except ValueError:
                        host, target_port = address, port
                    if not 1 <= target_port <= 65535:
                        self.error = f"Enter a port between 1 and 65535 (got {target_port})"
                        return changed
                    self._connect(host, target_port, key)
        return changed

    def _connect(self, host, port, key):
        name = f"{socket.gethostname().split('.')[0]}"
        self.client = Client(host, port, key, self.peer_id, name, self._status, self._from_hub,
                             self._client_lost)
        self.client.start()

    def _client_lost(self, client):
        """A dropped link has no reachable peers, so Vic Hop must stop handing off to them."""
        if self.client is not client or not self.peers:
            return
        self.peers = []
        self._tell_macro({"t": "peers", "peers": []})

    def _shutdown(self):
        if self.client is not None:
            self.client.stop()
            self.client = None
        if self.hub is not None:
            self.hub.stop()
            self.hub = None
        self.peers = []
        self.activity = []
        self._tell_macro({"t": "peers", "peers": []})

    def stop(self):
        with self.lock:
            self._shutdown()
            self.config = None

    def _status(self):
        status = dict(self.macro_status)
        status["running"] = bool(status.get("running")) and time.monotonic() - self.macro_seen < MACRO_STATUS_TIMEOUT
        return status

    def _tell_macro(self, message):
        try:
            self.to_macro.put_nowait(dict(message, queued_at=time.time()))
        except Exception:
            pass

    def _from_hub(self, message):
        kind = message.get("t")
        if kind == "peers":
            self.peers = [p for p in message.get("peers", []) if isinstance(p, dict)]
            self.activity = [a for a in message.get("activity", []) if isinstance(a, dict)]
            self._tell_macro({"t": "peers", "self": self.peer_id,
                              "peers": [p for p in self.peers if p.get("id") != self.peer_id]})
        elif kind in ("event", "assign"):
            self._tell_macro(message)

    def _pump(self):
        """Forward the macro's status and events to the hub."""
        while True:
            try:
                message = self.from_macro.get()
            except (EOFError, OSError):
                return
            if not isinstance(message, dict):
                continue
            if message.get("t") == "status":
                self.macro_status = message.get("status") or {}
                self.macro_seen = time.monotonic()
            client = self.client
            if client is not None:
                client.send(message if message.get("t") != "status" else {"t": "status", "status": self._status()})

    def snapshot(self):
        mode = (self.config or ("off",))[0]
        client = self.client
        peers = self.peers
        totals = {key: sum(p["counters"].get(key, 0) for p in peers) for key in COUNTERS}
        return {
            "mode": mode,
            "connected": bool(client and client.connected),
            "error": self.error or (client.error if client and not client.connected else ""),
            "addresses": self.addresses if self.hub else [],
            "self": self.peer_id,
            "peers": peers,
            "totals": totals,
            "activity": [a.get("text", "") for a in self.activity][::-1],
        }


class MacroLinkHandle:
    """Macro-process side. Everything here is local state fed by the app's Node, so calls
    never block on the network."""

    def __init__(self, inbox, outbox):
        self.inbox = inbox
        self.outbox = outbox
        self.peers = []
        self.peer_id = None        # this macro's own hub id, so an election can include it
        self.assignments = []      # [{"server", "field", "at"}] with at in local monotonic time
        self.received = []         # [(monotonic, from_name, kind, data)]
        self.counters = dict.fromkeys(COUNTERS, 0)
        self.state = "idle"
        self.lock = threading.Lock()

    def _drain(self):
        if self.inbox is None:
            return
        while True:
            try:
                message = self.inbox.get_nowait()
            except queue.Empty:
                return
            except (EOFError, OSError):
                return
            if not isinstance(message, dict):
                continue
            now = time.monotonic()
            received = _queue_received(now, message.get("queued_at"))
            kind = message.get("t")
            if kind == "peers":
                self.peers = message.get("peers", [])
                self.peer_id = message.get("self", self.peer_id)
            elif kind == "assign" and message.get("kind") == "vic_battle":
                data = message.get("data") or {}
                if data.get("server"):
                    self.assignments.append({"server": data["server"], "field": str(data.get("field") or ""),
                                             "at": received - float(data.get("age") or 0)})
            elif kind == "event":
                self.received = (self.received + [(received, message.get("name", ""), message.get("kind"), message.get("data") or {})])[-200:]

    def _put(self, message):
        if self.outbox is None:
            return
        try:
            self.outbox.put_nowait(message)
        except Exception:
            pass

    def send(self, kind, data):
        """Broadcast an event to every other linked macro."""
        self._put({"t": "event", "kind": kind, "data": data})

    def events(self, kind, since=0.0):
        """Events of this kind received after `since` (monotonic), oldest first."""
        with self.lock:
            self._drain()
            return [(at, name, data) for at, name, k, data in self.received if k == kind and at > since]

    def linked_peers(self, **match):
        """Other running macros whose status matches, e.g. linked_peers(vic_role="main")."""
        with self.lock:
            self._drain()
            return [p for p in self.peers if p.get("running") and all(p.get(k) == v for k, v in match.items())]

    def take_assignment(self):
        """The newest still-fresh Vicious Bee battle the hub sent this macro, or None."""
        with self.lock:
            self._drain()
            now = time.monotonic()
            fresh = [a for a in self.assignments if now - a["at"] <= BATTLE_TTL]
            self.assignments = []
            return fresh[-1] if fresh else None

    def retry_assignment(self, assignment):
        """Put a battle back after a join that failed, once, so the next hop tries it again."""
        with self.lock:
            retries = assignment.get("retries", 0) + 1
            if retries <= MAX_ASSIGN_RETRIES:
                self.assignments.append(dict(assignment, retries=retries))

    def has_assignment(self):
        with self.lock:
            self._drain()
            now = time.monotonic()
            return any(now - a["at"] <= BATTLE_TTL for a in self.assignments)

    def count(self, name, amount=1):
        self.counters[name] = self.counters.get(name, 0) + amount

    def report_status(self, settings, running=True):
        self._put({"t": "status", "status": {
            "running": running, "state": self.state,
            "vic_role": settings.get("vic_hop_role", "main") if settings.get("macro_mode") == "vic" else "",
            "mondo_role": settings.get("mondo_hop_role", "main") if settings.get("mondo_buff_hop") else "",
            "mondo_loot": bool(settings.get("mondo_buff_loot")) and not settings.get("mondo_buff_damage")
                          and settings.get("macro_mode", "normal") not in ("quest", "alt", "vic"),
            "join_new": bool(settings.get("vic_join_new_battles", True)),
            "join_in_progress": bool(settings.get("vic_join_in_progress_battles", True)),
            "counters": dict(self.counters),
        }})
