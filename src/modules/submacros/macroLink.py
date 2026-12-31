"""Linked macros: a hopping macro hands a Mondo Chick server to another macro, and Alt Sync can
reach its alts without Discord.

One macro on the home network hosts, and every macro (the host's own included) joins it as a peer.
The Mondo link runs in the macro process, so it closes with the macro. An alt that takes Alt Sync
commands listens from the app instead, because it has to hear ?start while stopped.

Both ends prove they know the shared key with an HMAC over fresh random values, so the key is never
sent. Each later message carries an HMAC with a per-connection key and a sequence number. Messages
are not encrypted: they hold a public server id, names, statuses and counts, nothing private.
A message is only data. Every field is checked against SCHEMAS and anything else drops the peer.
"""
import collections
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import sys
import threading
import time

from modules.misc import settingsManager

PROTOCOL = 1
DEFAULT_PORT = 47652
RECEIVER_POLL_SECONDS = 2  # how often the app checks whether this alt should be listening
CONFIG_FILE = "link_macros.json"  # outside the profiles, so exports and Discord never see the key
STATUS_FILE = "link_status.json"  # written by the macro process, read by the GUI
MIN_KEY_LENGTH = 8
MAX_LINE = 8192
MAX_PEERS = 8
MAX_CONNECTIONS = 16
FAILED_AUTHS_PER_MINUTE = 5

KINDS = ("mondo",)
OUTCOMES = ("accepted", "busy", "done", "gone", "failed", "stale")
ANSWERS = ("assigned", "duplicate", "none")
COUNTS = ("found", "handed", "taken", "done")
FIND_SECONDS = {"mondo": 300}  # older than this, a find isn't worth joining
REMEMBER_SECONDS = 10 * 60
SEND_EVERY = 2
SILENT_SECONDS = 12
ACCEPT_SECONDS = 3
SEND_SECONDS = 3
ANSWER_SECONDS = 8

DEFAULT_CONFIG = {
    "enabled": False,
    "role": "join",
    "key": "",
    "address": "",
    "port": DEFAULT_PORT,
    "name": "",
    "id": "",
    "hand_off": False,
    "take_mondo": False,
    "take_commands": False,
}


# ---- saved settings ----

def clean_name(name):
    """Names are shown in the app and in webhooks, so keep them plain."""
    return re.sub(r"[^0-9A-Za-z _.-]", "", str(name or "")).strip()[:24]


def clean_activity(activity):
    return re.sub(r"[^0-9a-z _-]", "", str(activity or "").lower())[:40]


def clean_config(data):
    data = data if isinstance(data, dict) else {}
    config = dict(DEFAULT_CONFIG)
    for name, default in DEFAULT_CONFIG.items():
        if isinstance(default, bool):
            config[name] = data.get(name) is True
    config["role"] = "host" if data.get("role") == "host" else "join"
    config["key"] = str(data.get("key") or "").strip()[:128]
    config["address"] = str(data.get("address") or "").strip()[:253]
    try:
        port = int(data.get("port", DEFAULT_PORT))
    except (TypeError, ValueError):
        port = DEFAULT_PORT
    config["port"] = port if 1024 <= port <= 65535 else DEFAULT_PORT
    ident = str(data.get("id") or "")
    config["id"] = ident if re.fullmatch(r"[0-9a-f]{16}", ident) else ""
    config["name"] = clean_name(data.get("name"))
    return config


def config_problem(config):
    """Why an enabled link can't start, or an empty string."""
    if len(config["key"]) < MIN_KEY_LENGTH:
        return f"The key needs at least {MIN_KEY_LENGTH} characters"
    if config["role"] == "join" and not config["address"] and not config["take_commands"]:
        return "Enter the host's address"
    return ""


def _read_json(filename):
    try:
        with open(settingsManager.getUserDataPath(filename), encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config():
    config = clean_config(_read_json(CONFIG_FILE))
    if config["enabled"] and not (config["id"] and config["name"]):
        return save_config({})  # a hand-edited file
    return config


def save_config(changes):
    changes = dict(changes) if isinstance(changes, dict) else {}
    changes.pop("id", None)
    config = clean_config({**clean_config(_read_json(CONFIG_FILE)), **changes})
    config["id"] = config["id"] or secrets.token_hex(8)
    config["name"] = config["name"] or f"Macro {config['id'][:4].upper()}"
    if config["enabled"] and config["role"] == "host" and not config["key"]:
        config["key"] = new_key()
    settingsManager.saveUserJson(CONFIG_FILE, config)
    return config


def new_key():
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alikes, since it gets typed on another computer
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4))


def alt_port(port):
    """An alt takes commands one port along from the link's, so a host on the same computer keeps its own."""
    return port + 1 if port < 65535 else port - 1


def is_address(target):
    """Whether an Alt Sync slot holds a linked alt's address and not a webhook URL."""
    return bool(target) and "/" not in target


def read_status():
    return _read_json(STATUS_FILE)


def lan_addresses():
    """This computer's address on the home network, for the joiners to type in."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))  # picks a route; a UDP connect sends nothing
            address = probe.getsockname()[0]
    except OSError:
        return []
    return [] if address.startswith("127.") or not is_home_address(address) else [address]


def is_home_address(address):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


# ---- messages ----

class LinkError(Exception):
    pass


class WrongKey(LinkError):
    pass


def _text(limit, pattern):
    return lambda value: isinstance(value, str) and len(value) <= limit and bool(re.fullmatch(pattern, value))


def _number(value):
    return type(value) is int and 0 <= value <= 10 ** 9


def _one_of(choices):
    return lambda value: isinstance(value, str) and value in choices


_ID = _text(16, r"[0-9a-f]{16}")
_NAME = _text(24, r"[0-9A-Za-z _.-]+")
# a public server's id; it goes into the link that opens Roblox
_SERVER = _text(36, r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_REF = _text(16, r"[0-9a-f]{1,16}")
_TAKES = lambda value: isinstance(value, list) and len(value) <= len(KINDS) and all(_one_of(KINDS)(kind) for kind in value)
_COUNTS = lambda value: isinstance(value, dict) and set(value) == set(COUNTS) and all(map(_number, value.values()))
_PEER = {"id": _ID, "name": _NAME, "doing": _text(40, r"[0-9a-z _-]*"), "takes": _TAKES,
         "free": lambda value: type(value) is bool, "counts": _COUNTS}


def _matches(data, schema):
    return isinstance(data, dict) and set(data) == set(schema) and all(check(data[name]) for name, check in schema.items())


_ROSTER = lambda value: isinstance(value, list) and len(value) <= MAX_PEERS and all(_matches(peer, _PEER) for peer in value)

# what each side may send
SCHEMAS = {
    "peer": {
        "status": _PEER,
        "find": {"ref": _REF, "kind": _one_of(KINDS), "server": _SERVER},
        "result": {"ref": _REF, "outcome": _one_of(OUTCOMES)},
    },
    "controller": {
        "command": {"command": _text(2000, r"\?[^\r\n]+")},
    },
    "alt": {
        "reply": {"ok": lambda value: type(value) is bool},
    },
    "host": {
        "roster": {"peers": _ROSTER},
        "job": {"ref": _REF, "kind": _one_of(KINDS), "server": _SERVER,
                "age": _number, "sender": _NAME, "others": lambda value: type(value) is bool},
        "answer": {"ref": _REF, "answer": _one_of(ANSWERS), "by": _text(24, r"[0-9A-Za-z _.-]*")},
    },
}


def decode(line):
    try:
        data = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):
        raise LinkError("unreadable message")
    if not isinstance(data, dict):
        raise LinkError("unreadable message")
    return data


def parse(body, sender):
    """A checked message from "peer" or "host", as (type, fields)."""
    data = decode(body)
    kind = data.pop("type", None)
    schema = SCHEMAS[sender].get(kind) if isinstance(kind, str) else None
    if schema is None or not _matches(data, schema):
        raise LinkError("message with unknown or invalid fields")
    return kind, data


def derive_key(key):
    # slow on purpose: someone who records a handshake has to pay this for every guess
    return hashlib.pbkdf2_hmac("sha256", key.encode("utf-8"), b"fuzzy-macro-link-v1", 200_000)


def _mac(key, *parts):
    return hmac.new(key, "|".join(parts).encode("utf-8"), hashlib.sha256).hexdigest()


class Channel:
    """Newline-delimited messages over one socket, signed once the handshake sets a session key."""

    def __init__(self, sock):
        self.sock = sock
        self.session = None
        self._buffer = b""
        self._sent = self._received = 0
        self._lock = threading.Lock()
        sock.settimeout(0.25)

    def secure(self, key, hostNonce, peerNonce, sending, receiving):
        self.session = bytes.fromhex(_mac(key, "session", hostNonce, peerNonce))
        self._sending, self._receiving = sending, receiving

    def send(self, message):
        body = json.dumps(message, separators=(",", ":"))
        with self._lock:
            if self.session:
                body = f"{_mac(self.session, self._sending, str(self._sent), body)} {body}"
                self._sent += 1
            data = body.encode("utf-8") + b"\n"
            if len(data) > MAX_LINE:
                raise LinkError("message too large")
            deadline = time.monotonic() + SEND_SECONDS
            while data:
                try:
                    data = data[self.sock.send(data):]
                except socket.timeout:
                    if time.monotonic() > deadline:
                        raise LinkError("the other side stopped reading")

    def receive(self, limit=MAX_LINE):
        """The next whole line's bytes, or None if nothing arrived within the socket timeout."""
        if b"\n" not in self._buffer:
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                return None
            if not chunk:
                raise LinkError("connection closed")
            self._buffer += chunk
        line, newline, rest = self._buffer.partition(b"\n")
        if len(line) >= limit:
            raise LinkError("message too large")
        if not newline:
            return None
        self._buffer = rest
        if self.session:
            mac, _, line = line.partition(b" ")
            expected = _mac(self.session, self._receiving, str(self._received), line.decode("utf-8", "replace"))
            if not hmac.compare_digest(mac, expected.encode("ascii")):
                raise LinkError("message signature does not match")
            self._received += 1
        return line

    def expect(self, seconds, running, limit=512):
        """Wait for one handshake line."""
        deadline = time.monotonic() + seconds
        while running() and time.monotonic() < deadline:
            line = self.receive(limit)
            if line is not None:
                return decode(line)
        raise LinkError("no reply")

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # the other side already dropped it; close() below still frees the socket
        self.sock.close()


_NONCE = _text(32, r"[0-9a-f]{32}")
_MAC = _text(64, r"[0-9a-f]{64}")


def host_handshake(channel, key, running):
    hostNonce = secrets.token_hex(16)
    channel.send({"protocol": PROTOCOL, "nonce": hostNonce})
    reply = channel.expect(5, running)
    if not _matches(reply, {"nonce": _NONCE, "mac": _MAC}):
        raise LinkError("unexpected handshake")
    peerNonce = reply["nonce"]
    if not hmac.compare_digest(reply["mac"], _mac(key, "peer", hostNonce, peerNonce)):
        channel.send({"denied": True})
        raise WrongKey()
    channel.send({"mac": _mac(key, "host", hostNonce, peerNonce)})
    channel.secure(key, hostNonce, peerNonce, "host", "peer")


def peer_handshake(channel, key, running):
    hello = channel.expect(5, running)
    if not (_matches(hello, {"protocol": _number, "nonce": _NONCE})):
        raise LinkError("that address isn't a Fuzzy Macro host")
    if hello["protocol"] != PROTOCOL:
        raise LinkError("the host runs a different macro version")
    hostNonce, peerNonce = hello["nonce"], secrets.token_hex(16)
    channel.send({"nonce": peerNonce, "mac": _mac(key, "peer", hostNonce, peerNonce)})
    reply = channel.expect(8, running)
    if reply.get("denied") is True:
        raise WrongKey()
    if not (_matches(reply, {"mac": _MAC}) and hmac.compare_digest(reply["mac"], _mac(key, "host", hostNonce, peerNonce))):
        raise WrongKey()
    channel.secure(key, hostNonce, peerNonce, "peer", "host")


# ---- host ----

class Hub:
    """The host's side: keeps the roster and gives each find to one free macro."""

    def __init__(self, key, port, running=lambda: True, address="0.0.0.0"):
        self.key = derive_key(key)
        self.port = port
        self.address = address
        self.running = running
        self.error = ""
        self.peers = {}  # id -> {"channel", "info"}
        self.finds = {}  # (kind, server) -> find
        self.lock = threading.RLock()
        self._closed = threading.Event()
        self._connections = set()
        self._failures = collections.defaultdict(collections.deque)
        self._listening = threading.Event()
        self._thread = None

    def alive(self):
        return not self._closed.is_set() and self.running()

    def start(self):
        self._thread = threading.Thread(target=self._serve, name="link-host", daemon=True)
        self._thread.start()

    def wait_listening(self, seconds):
        return self._listening.wait(seconds)

    def close(self):
        self._closed.set()
        with self.lock:
            connections = list(self._connections)
        for channel in connections:
            channel.close()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(2)  # so the port is free by the time this returns

    def _listen(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # On Windows SO_REUSEADDR lets two programs share a port, and a restart works without it
            if sys.platform != "win32":
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind((self.address, self.port))
            server.listen(MAX_CONNECTIONS)
            server.settimeout(0.25)
        except OSError:
            server.close()
            raise
        self.port = server.getsockname()[1]
        return server

    def _serve(self):
        server = None
        try:
            while self.alive():
                if server is None:
                    try:
                        server = self._listen()
                    except OSError:
                        self.error = f"Port {self.port} is in use or blocked. Close what's using it or pick another port"
                        self._closed.wait(5)
                        continue
                    self.error = ""
                    self._listening.set()
                self.tick()
                try:
                    sock, address = server.accept()
                except socket.timeout:
                    continue
                except OSError:
                    server.close()
                    server = None
                    continue
                if not self._admit(address[0]):
                    sock.close()
                    continue
                channel = Channel(sock)
                with self.lock:
                    self._connections.add(channel)
                threading.Thread(target=self._client, args=(channel, address[0]), daemon=True).start()
        finally:
            if server is not None:
                server.close()
            self._listening.clear()
            self.close()

    def _admit(self, ip):
        with self.lock:
            failures = self._failures[ip]
            while failures and time.monotonic() - failures[0] > 60:
                failures.popleft()
            return (is_home_address(ip) and len(failures) < FAILED_AUTHS_PER_MINUTE
                    and len(self._connections) < MAX_CONNECTIONS)

    def _client(self, channel, ip):
        ident = None
        try:
            try:
                host_handshake(channel, self.key, self.alive)
            except WrongKey:
                with self.lock:
                    self._failures[ip].append(time.monotonic())
                return
            heard = time.monotonic()
            sentAt = 0
            while self.alive():
                line = channel.receive()
                now = time.monotonic()
                if line is not None:
                    heard = now
                    kind, data = parse(line, "peer")
                    if kind == "status":
                        if ident not in (None, data["id"]):
                            raise LinkError("a macro changed its id")
                        ident = data["id"]
                        self._join(channel, data)
                    elif ident is None:
                        raise LinkError("message before the first status")
                    elif kind == "find":
                        self.found(ident, data)
                    else:
                        self.result(ident, data["ref"], data["outcome"])
                elif now - heard > SILENT_SECONDS:
                    break
                if ident is not None and now - sentAt >= SEND_EVERY:
                    sentAt = now
                    channel.send({"type": "roster", "peers": self.roster()})
        except (LinkError, OSError):
            pass  # a dropped or misbehaving peer is routine; the cleanup below hands its jobs on
        finally:
            channel.close()
            with self.lock:
                self._connections.discard(channel)
            if ident is not None:
                self._leave(ident, channel)

    def _join(self, channel, info):
        with self.lock:
            old = self.peers.get(info["id"])
            if old is None and len(self.peers) >= MAX_PEERS:
                raise LinkError("the host is full")
            self.peers[info["id"]] = {"channel": channel, "info": info}
            if old and old["channel"] is not channel:
                # the same macro reconnected before its old link timed out
                old["channel"].close()
                self._release(info["id"])

    def _leave(self, ident, channel):
        with self.lock:
            if self.peers.get(ident, {}).get("channel") is not channel:
                return
            del self.peers[ident]
            self._release(ident)

    def _release(self, ident):
        """A lost link's unfinished jobs go to someone else."""
        for find in list(self.finds.values()):
            if find["fighter"] == ident and not find["closed"]:
                self._dispatch(find)

    def roster(self):
        with self.lock:
            return [peer["info"] for peer in self.peers.values()]

    def _send(self, ident, message):
        peer = self.peers.get(ident)
        if peer is None:
            return False
        try:
            peer["channel"].send(message)
            return True
        except (LinkError, OSError):
            peer["channel"].close()
            return False

    def _answer(self, find, answer, by=""):
        if find["waiting"]:
            find["waiting"] = False
            self._send(find["finder"], {"type": "answer", "ref": find["finderRef"], "answer": answer, "by": by})

    def found(self, finder, data):
        with self.lock:
            self.tick()
            key = (data["kind"], data["server"].lower())
            find = self.finds.get(key)
            # a record covers its server while someone is still on it, or until the find would have expired
            if find and ((find["fighter"] and not find["closed"])
                         or time.monotonic() - find["at"] < FIND_SECONDS[find["kind"]]):
                self._send(finder, {"type": "answer", "ref": data["ref"], "answer": "duplicate", "by": ""})
                return
            find = self.finds[key] = {
                "ref": secrets.token_hex(8), "kind": data["kind"], "server": data["server"],
                "at": time.monotonic(), "finder": finder, "finderRef": data["ref"],
                "waiting": True, "fighter": None, "deadline": None, "tried": {finder}, "closed": False,
            }
            self._dispatch(find)

    def _dispatch(self, find):
        """Offer the find to the free macro that has taken the fewest. With nobody to take it, the
        finder keeps it, and the entry stays so a second finder is told it's covered."""
        find["fighter"] = find["deadline"] = None
        age = int(time.monotonic() - find["at"])
        # a finder that hasn't been answered gives up after ANSWER_SECONDS and takes the find itself,
        # so don't start an offer that could still be open by then
        finderGone = find["waiting"] and time.monotonic() - find["at"] + ACCEPT_SECONDS > ANSWER_SECONDS - 1
        if age < FIND_SECONDS[find["kind"]] and not finderGone:
            busy = {other["fighter"] for other in self.finds.values() if not other["closed"]}
            candidates = sorted(
                (peer["info"] for ident, peer in self.peers.items()
                 if ident not in find["tried"] and ident not in busy
                 and peer["info"]["free"] and find["kind"] in peer["info"]["takes"]),
                key=lambda info: info["counts"]["taken"])
            for place, info in enumerate(candidates, 1):
                find["tried"].add(info["id"])
                find["fighter"], find["deadline"] = info["id"], time.monotonic() + ACCEPT_SECONDS
                sender = self.peers.get(find["finder"], {}).get("info", {}).get("name", "Macro")
                if self._send(info["id"], {"type": "job", "ref": find["ref"], "kind": find["kind"],
                                           "server": find["server"],
                                           "age": age, "sender": sender,
                                           # whether it could go to someone else if given back
                                           "others": place < len(candidates)}):
                    return
                find["fighter"] = find["deadline"] = None
        if find["waiting"]:
            find["closed"] = True
            self._answer(find, "none")
        else:
            # the finder has left and nobody has it, so a later report of this server starts over
            self.finds.pop((find["kind"], find["server"].lower()), None)

    def result(self, ident, ref, outcome):
        with self.lock:
            find = next((find for find in self.finds.values() if find["ref"] == ref), None)
            if find is None or find["fighter"] != ident or find["closed"]:
                return
            if outcome == "accepted":
                find["deadline"] = None
                self._answer(find, "assigned", self.peers[ident]["info"]["name"] if ident in self.peers else "")
            elif outcome in ("busy", "failed"):
                self._dispatch(find)
            else:
                find["closed"] = True
                self._answer(find, "duplicate")

    def tick(self):
        with self.lock:
            now = time.monotonic()
            for key, find in list(self.finds.items()):
                if find["deadline"] and now > find["deadline"]:
                    self._dispatch(find)
                if now - find["at"] > REMEMBER_SECONDS and (find["closed"] or not find["fighter"]):
                    self.finds.pop(key, None)


# ---- Alt Sync over the link ----

class AltListener(Hub):
    """The alt's side: one command per connection, from anyone who proves they know the key."""

    def __init__(self, key, port, handle, running=lambda: True, address="0.0.0.0"):
        super().__init__(key, port, running, address)
        self.handle = handle  # (command) -> True if this macro acted on it

    def _client(self, channel, ip):
        try:
            try:
                host_handshake(channel, self.key, self.alive)
            except WrongKey:
                with self.lock:
                    self._failures[ip].append(time.monotonic())
                return
            deadline = time.monotonic() + ANSWER_SECONDS
            line = None
            while line is None and self.alive() and time.monotonic() < deadline:
                line = channel.receive()
            if line is not None:
                command = parse(line, "controller")[1]["command"]
                try:
                    ok = bool(self.handle(command))
                except Exception as error:
                    print(f"Linked Macros could not run a command: {type(error).__name__}: {error}")
                    ok = False
                channel.send({"type": "reply", "ok": ok})
        except (LinkError, OSError):
            pass  # a dropped or misbehaving sender is routine
        finally:
            channel.close()
            with self.lock:
                self._connections.discard(channel)


class AltReceiver:
    """What the app runs: listens while the saved settings ask for it, even with the macro stopped."""

    def __init__(self, handle):
        self.handle = handle
        self.listener = None
        self._settings = None  # what the listener was started with
        self._closed = threading.Event()

    def start(self):
        threading.Thread(target=self._run, name="link-alt", daemon=True).start()

    def refresh(self):
        config = load_config()
        wanted = None
        if config["enabled"] and config["take_commands"] and len(config["key"]) >= MIN_KEY_LENGTH:
            wanted = (config["key"], alt_port(config["port"]))
        if wanted == self._settings:
            return
        if self.listener:
            self.listener.close()
        self.listener = AltListener(wanted[0], wanted[1], self.handle) if wanted else None
        if self.listener:
            self.listener.start()
        self._settings = wanted

    @property
    def error(self):
        listener = self.listener
        return listener.error if listener else ""

    def close(self):
        self._closed.set()
        if self.listener:
            self.listener.close()

    def _run(self):
        while not self._closed.is_set():
            try:
                self.refresh()
            except Exception as error:  # a broken settings file must not end the thread
                print(f"Linked Macros could not listen for Alt Sync: {type(error).__name__}: {error}")
            self._closed.wait(RECEIVER_POLL_SECONDS)


receiver = None  # the app's AltReceiver, so the settings page can show why it isn't listening


def start_receiver(handle):
    global receiver
    receiver = AltReceiver(handle)
    receiver.start()


def send_command(target, command):
    """Send one Alt Sync command to a linked alt at "address" or "address:port". Raises if it wasn't run."""
    config = load_config()
    if not config["enabled"] or len(config["key"]) < MIN_KEY_LENGTH:
        raise LinkError("turn on Linked Macros and set the shared key first")
    host, colon, port = target.strip().partition(":")
    port = int(port) if colon else alt_port(config["port"])
    addresses = [info[4][0] for info in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)]
    if not all(is_home_address(address) for address in addresses):
        raise LinkError("that address isn't on your home network")
    message = {"command": command}
    if not _matches(message, SCHEMAS["controller"]["command"]):
        raise LinkError("that command can't be sent")
    channel = Channel(socket.create_connection((addresses[0], port), timeout=5))
    try:
        peer_handshake(channel, derive_key(config["key"]), lambda: True)
        channel.send({"type": "command", **message})
        deadline = time.monotonic() + ANSWER_SECONDS
        line = None
        while line is None and time.monotonic() < deadline:
            line = channel.receive()
        if line is None:
            raise LinkError("the alt didn't answer")
        if not parse(line, "alt")[1]["ok"]:
            raise LinkError("the alt refused it. Is it in Alt Mode?")
    finally:
        channel.close()


# ---- every macro ----

class Peer:
    """One macro's connection to the host. Reconnects on its own and never raises into the macro."""

    def __init__(self, config, host, port, running=lambda: True, describe=lambda: ("", True), counts=None,
                 stuck=lambda job: False):
        self.config = config
        self.host = host
        self.port = port
        self.running = running
        self.describe = describe  # () -> (what the macro is doing, whether it can take a job now)
        self.stuck = stuck  # (job) -> True when a job that hasn't started should go back to the host
        self.counts = {name: (counts or {}).get(name, 0) for name in COUNTS}
        if not _COUNTS(self.counts):
            self.counts = dict.fromkeys(COUNTS, 0)
        self.takes = [kind for kind in KINDS if config[f"take_{kind}"]]
        self.state = "connecting"
        self.message = "Looking for the host"
        self.peers = []
        self.lock = threading.RLock()
        self._channel = None
        self._job = None  # waiting to be run
        self._active = None  # being run
        self._answers = {}  # ref -> [Event, answer, name]
        self._closed = threading.Event()

    def alive(self):
        return not self._closed.is_set() and self.running()

    def start(self):
        threading.Thread(target=self._run, name="link-peer", daemon=True).start()

    def close(self):
        self._closed.set()
        channel = self._channel
        if channel:
            channel.close()

    def _info(self):
        doing, free = self.describe()
        with self.lock:
            return {"id": self.config["id"], "name": self.config["name"], "doing": clean_activity(doing),
                    "takes": self.takes, "free": bool(free) and not self._job and not self._active,
                    "counts": dict(self.counts)}

    def _resolve(self):
        addresses = [info[4][0] for info in socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)]
        if not all(is_home_address(address) for address in addresses):
            raise LinkError("that address isn't on your home network")
        return addresses[0]

    def _run(self):
        key = derive_key(self.config["key"])
        delay = 1
        while self.alive():
            channel = None
            try:
                sock = socket.create_connection((self._resolve(), self.port), timeout=5)
                channel = self._channel = Channel(sock)
                peer_handshake(channel, key, self.alive)
                self.state, self.message = "connected", ""
                delay = 1
                self._talk(channel)
                raise LinkError("connection closed")
            except WrongKey:
                self.state, self.message = "wrong key", "The host has a different key"
                delay = 30
            except LinkError as error:
                self.state, self.message = "connecting", f"Lost the host: {error}"
            except (OSError, UnicodeError):
                self.state, self.message = "connecting", "Can't reach the host. Is its macro running?"
            except Exception as error:
                print(f"Linked Macros stopped a connection: {type(error).__name__}")
                self.state, self.message = "connecting", "Something went wrong, retrying"
            finally:
                self._channel = None
                if channel:
                    channel.close()
                with self.lock:
                    self.peers = []
                    for waiting in self._answers.values():
                        waiting[0].set()
                    self._job = None  # the host offers it to someone else
            self._closed.wait(delay)
            delay = min(30, delay * 2)

    def _talk(self, channel):
        heard = time.monotonic()
        sentAt = 0
        while self.alive():
            now = time.monotonic()
            if now - sentAt >= SEND_EVERY:
                sentAt = now
                channel.send({"type": "status", **self._info()})
            job = self._job
            if job and now >= job["deadline"]:
                self._give_back(channel, "stale")  # don't wait for the macro to get to it
            elif job and self.stuck(job):
                self._give_back(channel, "busy")
            line = channel.receive()
            if line is None:
                if time.monotonic() - heard > SILENT_SECONDS:
                    raise LinkError("the host stopped answering")
                continue
            heard = time.monotonic()
            kind, data = parse(line, "host")
            if kind == "roster":
                with self.lock:
                    self.peers = data["peers"]
            elif kind == "answer":
                with self.lock:
                    waiting = self._answers.get(data["ref"])
                    if waiting:
                        waiting[1], waiting[2] = data["answer"], data["by"]
                        waiting[0].set()
            else:
                self._offered(channel, data)

    def _offered(self, channel, data):
        _, free = self.describe()
        with self.lock:
            accept = bool(free) and data["kind"] in self.takes and not self._job and not self._active
            if accept:
                self._job = dict(data, deadline=time.monotonic() + FIND_SECONDS[data["kind"]] - data["age"])
                self.counts["taken"] += 1
        channel.send({"type": "result", "ref": data["ref"], "outcome": "accepted" if accept else "busy"})

    def _give_back(self, channel, outcome):
        """Return a job that hasn't started, so the host can offer it to someone else."""
        with self.lock:
            job, self._job = self._job, None
            if job:
                self.counts["taken"] -= 1
        if job:
            channel.send({"type": "result", "ref": job["ref"], "outcome": outcome})

    def _report(self, message):
        channel = self._channel
        if not channel or not channel.session or not self.alive():
            return False
        try:
            channel.send(message)
            return True
        except (LinkError, OSError):
            channel.close()
            return False

    def has_fighter(self, kind):
        with self.lock:
            return any(peer["id"] != self.config["id"] and peer["free"] and kind in peer["takes"]
                       for peer in self.peers)

    def offer(self, kind, server):
        """Hand a find to another macro. Returns (answer, name); "none" means handle it yourself."""
        message = {"ref": secrets.token_hex(8), "kind": kind, "server": server}
        if not _matches(message, SCHEMAS["peer"]["find"]):
            return "none", ""
        waiting = [threading.Event(), "none", ""]
        with self.lock:
            self.counts["found"] += 1
            self._answers[message["ref"]] = waiting
        try:
            if not self._report({"type": "find", **message}):
                return "none", ""
            deadline = time.monotonic() + ANSWER_SECONDS
            while self.alive() and time.monotonic() < deadline and not waiting[0].wait(0.1):
                pass
            if waiting[1] == "assigned":
                with self.lock:
                    self.counts["handed"] += 1
            return waiting[1], waiting[2]
        finally:
            with self.lock:
                self._answers.pop(message["ref"], None)

    def job_waiting(self):
        return self._job is not None

    def next_job(self):
        with self.lock:
            job, self._job = self._job, None
            if job and time.monotonic() < job["deadline"]:
                self._active = job
                return job
        if job:
            self._report({"type": "result", "ref": job["ref"], "outcome": "stale"})
        return None

    def finish(self, job, outcome):
        with self.lock:
            self._active = None
            if outcome == "done":
                self.counts["done"] += 1
        self._report({"type": "result", "ref": job["ref"], "outcome": outcome})


class Link:
    """What the macro process runs: the peer, the hub when hosting, and the status file for the GUI."""

    def __init__(self, config, running, describe, stuck=lambda job: False):
        self.config = config
        self.running = running
        self.hub = None
        self._closed = threading.Event()
        # one thread watches the macro's run state; the sockets only watch this flag
        open_ = lambda: not self._closed.is_set()
        host, port = config["address"], config["port"]
        if config["role"] == "host":
            self.hub = Hub(config["key"], port, open_)
            host = "127.0.0.1"
        self.peer = Peer(config, host, port, open_, describe, read_status().get("counts"), stuck)

    def start(self):
        if self.hub:
            self.hub.start()
        self.peer.start()
        threading.Thread(target=self._watch, name="link-watch", daemon=True).start()

    def close(self):
        self._closed.set()
        self.peer.close()
        if self.hub:
            self.hub.close()

    def status(self):
        error = self.hub.error if self.hub else ""
        with self.peer.lock:
            return {
                "at": time.time(),
                "state": "error" if error else self.peer.state,
                "message": error or self.peer.message,
                "you": self.config["id"],
                "counts": dict(self.peer.counts),
                "peers": list(self.peer.peers),
            }

    def _write(self):
        try:
            settingsManager.saveUserJson(STATUS_FILE, self.status())
        except OSError as error:
            print(f"Could not save Linked Macros status: {error}")

    def _macro_running(self):
        try:
            return self.running()
        except Exception:  # the process that holds the run state is gone
            return False

    def _watch(self):
        """Close the link as soon as the macro stops, and keep the status file fresh until then."""
        written = 0
        while not self._closed.is_set() and self._macro_running():
            if time.monotonic() - written >= 1:
                written = time.monotonic()
                self._write()
            self._closed.wait(0.2)
        self._write()
        self.close()
