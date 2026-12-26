"""Linked Macros over localhost: handshake, hand-offs, bad messages and dropped links."""
import json
import socket
import time

import pytest

from modules.submacros import macroLink

KEY = "correct-horse-battery"
SERVER = "0f8fad5b-d9cb-469f-a165-70867728950e"
OTHER_SERVER = "7c9e6679-7425-40de-944b-e07fc1f90ae7"


def until(check, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(autouse=True)
def quick(monkeypatch, tmp_path):
    monkeypatch.setattr(macroLink, "SEND_EVERY", 0.05)
    monkeypatch.setattr(macroLink.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macroLink.settingsManager, "saveUserJson",
                        lambda name, data: (tmp_path / name).write_text(json.dumps(data), encoding="utf-8"))


@pytest.fixture
def network():
    """A hub on a free port, and a way to join peers to it. Everything is closed afterwards."""
    closers = []

    class Network:
        def __init__(self):
            self.hub = self.host()

        def host(self, port=0):
            hub = macroLink.Hub(KEY, port, address="127.0.0.1")
            hub.start()
            assert hub.wait_listening(5)
            closers.append(hub)
            return hub

        def join(self, name, takes=(), key=KEY, ident=None, free=True, wait=True):
            config = macroLink.clean_config({
                "key": key, "name": name, "id": ident or f"{len(closers):016x}",
                **{f"take_{kind}": True for kind in takes}})
            state = {"free": free}
            peer = macroLink.Peer(config, "127.0.0.1", self.hub.port,
                                  describe=lambda: ("gather_rose", state["free"]))
            peer.test_state = state
            peer.start()
            closers.append(peer)
            if wait:
                assert until(lambda: any(info["id"] == config["id"] for info in self.hub.roster()))
            return peer

    yield Network()
    for item in reversed(closers):
        item.close()


def sees(peer, count):
    return until(lambda: len(peer.peers) == count)


def test_one_find_goes_to_one_fighter(network):
    hopper = network.join("Hopper")
    first = network.join("First", ["vicious"])
    second = network.join("Second", ["vicious"])
    assert sees(hopper, 3)

    answer, name = hopper.offer("vicious", SERVER, "cactus")

    assert answer == "assigned"
    assert until(lambda: first.job_waiting() or second.job_waiting())
    assert first.job_waiting() != second.job_waiting()
    fighter = first if first.job_waiting() else second
    assert name == fighter.config["name"]
    job = fighter.next_job()
    assert (job["server"], job["field"], job["sender"]) == (SERVER, "cactus", "Hopper")
    fighter.finish(job, "done")
    assert fighter.counts["taken"] == fighter.counts["done"] == 1
    assert hopper.counts["found"] == hopper.counts["handed"] == 1
    # everyone sees what each macro is doing and its counts
    assert until(lambda: any(info["counts"]["done"] == 1 and info["doing"] == "gather_rose" for info in hopper.peers))


def test_second_finder_of_a_server_is_told_it_is_covered(network):
    hopper = network.join("Hopper")
    other = network.join("Other")
    fighter = network.join("Fighter", ["vicious"])
    assert sees(hopper, 3) and sees(other, 3)

    assert hopper.offer("vicious", SERVER, "rose")[0] == "assigned"
    assert other.offer("vicious", SERVER, "rose")[0] == "duplicate"
    assert fighter.counts["taken"] == 1


def test_finder_keeps_the_find_when_nobody_can_take_it(network):
    hopper = network.join("Hopper")
    network.join("Busy", ["vicious"], free=False)
    network.join("Looter", ["mondo"])
    assert sees(hopper, 3)

    assert hopper.offer("vicious", SERVER)[0] == "none"
    assert not hopper.has_fighter("vicious")
    assert hopper.has_fighter("mondo")


def test_finder_never_gets_its_own_find(network):
    hopper = network.join("Hopper", ["vicious"])
    assert hopper.offer("vicious", SERVER)[0] == "none"
    assert not hopper.job_waiting()


def test_dropped_fighter_passes_its_job_on_and_can_come_back(network):
    hopper = network.join("Hopper")
    first = network.join("First", ["vicious"], ident="a" * 16)
    assert sees(hopper, 2)
    assert hopper.offer("vicious", SERVER)[0] == "assigned"
    second = network.join("Second", ["vicious"])

    first.close()

    assert until(second.job_waiting)
    assert second.next_job()["server"] == SERVER
    returned = network.join("First", ["vicious"], ident="a" * 16)
    assert sees(hopper, 3) and sees(returned, 3)


def test_stale_job_is_dropped(network, monkeypatch):
    hopper = network.join("Hopper")
    fighter = network.join("Fighter", ["vicious"])
    assert sees(hopper, 2)
    assert hopper.offer("vicious", SERVER)[0] == "assigned"
    assert until(fighter.job_waiting)

    later = time.monotonic() + macroLink.FIND_SECONDS["vicious"] + 1
    monkeypatch.setattr(macroLink.time, "monotonic", lambda: later)

    assert fighter.next_job() is None


def test_host_closing_leaves_peers_retrying_until_it_returns(network):
    hopper = network.join("Hopper")
    port = network.hub.port

    network.hub.close()
    assert until(lambda: hopper.state == "connecting")
    assert hopper.offer("vicious", SERVER) == ("none", "")

    network.hub = network.host(port)
    assert until(lambda: hopper.state == "connected")
    assert until(lambda: len(network.hub.roster()) == 1)


def test_wrong_key_is_refused_without_sending_the_key(network, capsys):
    stranger = network.join("Stranger", key="not-the-key-at-all", wait=False)

    assert until(lambda: stranger.state == "wrong key")
    assert network.hub.roster() == []
    assert "not-the-key" not in capsys.readouterr().out


def test_neither_the_key_nor_a_way_to_replay_it_crosses_the_wire(network):
    with socket.create_connection(("127.0.0.1", network.hub.port), timeout=5) as sock:
        hello = sock.makefile("rb").readline()
    assert KEY.encode() not in hello
    assert set(json.loads(hello)) == {"protocol", "nonce"}


@pytest.mark.parametrize("payload", [
    b"not json\n",
    b"[1, 2]\n",
    b"[" * 400 + b"\n",
    b"x" * (macroLink.MAX_LINE * 2),
    json.dumps({"type": "find", "ref": "ab", "kind": "vicious", "server": SERVER, "field": ""}).encode() + b"\n",
])
def test_garbage_before_the_handshake_is_dropped(network, payload):
    with socket.create_connection(("127.0.0.1", network.hub.port), timeout=8) as sock:
        reader = sock.makefile("rb")
        reader.readline()
        try:
            sock.sendall(payload)
            rest = reader.read()
        except ConnectionError:
            rest = b""
    assert b"mac" not in rest
    assert network.hub.roster() == [] and not network.hub.finds
    assert network.join("After")  # the host is still serving


def authenticated(hub):
    channel = macroLink.Channel(socket.create_connection(("127.0.0.1", hub.port), timeout=5))
    macroLink.peer_handshake(channel, macroLink.derive_key(KEY), lambda: True)
    return channel


STATUS = {"type": "status", "id": "b" * 16, "name": "Raw", "doing": "", "takes": [], "free": True,
          "counts": dict.fromkeys(macroLink.COUNTS, 0)}
FIND = {"type": "find", "ref": "ab", "kind": "vicious", "server": SERVER, "field": "cactus"}


@pytest.mark.parametrize("message", [
    {**FIND, "server": "abc&linkCode=123"},
    {**FIND, "server": "https://example.com"},
    {**FIND, "field": "../paths"},
    {**FIND, "kind": "exec"},
    {**FIND, "link": "roblox://navigation/share_links?code=1"},
    {**STATUS, "name": "<img src=x onerror=eel.stop()>"},
    {**STATUS, "doing": "A" * 41},
    {**STATUS, "takes": "vicious"},
    {**STATUS, "counts": {"found": -1, "handed": 0, "taken": 0, "done": 0}},
    {"type": "settings", "macro_mode": "vic"},
])
def test_bad_message_from_a_joined_macro_drops_it(network, message):
    channel = authenticated(network.hub)
    channel.send(STATUS)
    assert until(lambda: len(network.hub.roster()) == 1)

    channel.send(message)

    assert until(lambda: network.hub.roster() == [])
    assert not network.hub.finds
    channel.close()


def test_unsigned_message_after_the_handshake_is_refused(network):
    channel = authenticated(network.hub)
    channel.send(STATUS)
    assert until(lambda: len(network.hub.roster()) == 1)

    channel.sock.sendall(json.dumps(FIND).encode() + b"\n")

    assert until(lambda: network.hub.roster() == [])
    assert not network.hub.finds
    channel.close()


def test_server_from_the_host_is_checked_too():
    job = {"type": "job", "ref": "ab", "kind": "vicious", "server": SERVER + "&x=1", "field": "",
           "age": 0, "sender": "Host", "others": False}
    with pytest.raises(macroLink.LinkError):
        macroLink.parse(json.dumps(job).encode(), "host")
    job["server"] = OTHER_SERVER
    assert macroLink.parse(json.dumps(job).encode(), "host")[0] == "job"


def test_port_in_use_is_reported_and_retried():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        hub = macroLink.Hub(KEY, taken.getsockname()[1], address="127.0.0.1")
        hub.start()
        try:
            assert until(lambda: "in use" in hub.error)
        finally:
            hub.close()


def test_only_home_network_addresses_are_accepted():
    assert all(map(macroLink.is_home_address, ["127.0.0.1", "192.168.1.4", "10.0.0.9", "169.254.3.3"]))
    assert not any(map(macroLink.is_home_address, ["8.8.8.8", "example.com", ""]))


def test_link_closes_and_stops_listening_when_the_macro_stops():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = macroLink.save_config({"enabled": True, "role": "host", "port": port, "key": KEY})
    macro = {"running": True}
    link = macroLink.Link(config, lambda: macro["running"], lambda: ("", True))
    link.start()
    assert link.hub.wait_listening(5)
    assert until(lambda: link.peer.state == "connected")

    macro["running"] = False

    def refused():
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        except OSError:
            return True
        return False

    assert until(refused, 3)
    assert macroLink.read_status()["counts"] == dict.fromkeys(macroLink.COUNTS, 0)


def test_settings_default_to_off_and_reading_them_writes_nothing(tmp_path):
    config = macroLink.load_config()

    assert not config["enabled"] and not config["take_vicious"] and not config["hand_off"]
    assert not list(tmp_path.iterdir())


def test_saved_settings_keep_an_identity_and_give_a_new_host_a_key():
    config = macroLink.save_config({"enabled": True, "role": "host", "port": "80", "id": "f" * 16})

    assert config["port"] == macroLink.DEFAULT_PORT
    assert config["id"] != "f" * 16 and config["name"].startswith("Macro ")
    assert len(config["key"]) >= macroLink.MIN_KEY_LENGTH
    assert macroLink.load_config() == config
    assert macroLink.config_problem(config) == ""


def test_silent_fighters_cannot_be_offered_a_find_after_its_finder_gives_up(network, monkeypatch):
    monkeypatch.setattr(macroLink, "ANSWER_SECONDS", 2.0)
    monkeypatch.setattr(macroLink, "ACCEPT_SECONDS", 0.6)
    monkeypatch.setattr(macroLink.Peer, "_offered", lambda self, channel, data: offered.append(data))
    offered = []
    hopper = network.join("Hopper")
    for name in ("One", "Two", "Three", "Four"):
        network.join(name, ["vicious"])
    assert sees(hopper, 5)

    assert hopper.offer("vicious", SERVER)[0] == "none"
    count = len(offered)
    time.sleep(1.5)

    assert 0 < count < 4 and len(offered) == count


def test_a_find_nobody_could_finish_can_be_reported_again(network):
    hopper = network.join("Hopper")
    fighter = network.join("Fighter", ["vicious"])
    assert sees(hopper, 2)
    assert hopper.offer("vicious", SERVER)[0] == "assigned"

    fighter.finish(fighter.next_job(), "failed")

    assert until(lambda: not network.hub.finds)
    assert until(lambda: all(info["free"] for info in network.hub.roster()))
    assert hopper.offer("vicious", SERVER)[0] == "assigned"


def test_a_job_that_has_not_started_is_given_back_when_a_long_fight_begins(network):
    hopper = network.join("Hopper")
    first = network.join("First", ["vicious"])
    second = network.join("Second", ["vicious"])
    second.counts["taken"] = 1  # so First is offered it first
    assert sees(hopper, 3)
    assert until(lambda: any(info["counts"]["taken"] == 1 for info in network.hub.roster()))
    assert hopper.offer("vicious", SERVER) == ("assigned", "First")

    first.stuck = lambda job: True

    assert until(second.job_waiting)
    assert not first.job_waiting()
    assert first.counts["taken"] == 0


def test_a_job_says_whether_anyone_else_could_take_it(network):
    hopper = network.join("Hopper", ["vicious"])  # never offered its own find
    first = network.join("First", ["vicious"])
    second = network.join("Second", ["vicious"])
    second.counts["taken"] = 1  # so First is offered it first
    assert sees(hopper, 3)
    assert until(lambda: any(info["counts"]["taken"] == 1 for info in network.hub.roster()))
    assert hopper.offer("vicious", SERVER) == ("assigned", "First")

    job = first.next_job()
    assert job["others"]
    first.finish(job, "failed")

    assert until(second.job_waiting)
    assert not second.next_job()["others"]  # First looks free again, but has had its turn


@pytest.mark.parametrize("started", [True, False])  # the fighter got to it, or it expired still waiting
def test_an_expired_find_does_not_cover_a_new_sighting(network, started):
    hopper = network.join("Hopper")
    fighter = network.join("Fighter", ["vicious"])
    assert sees(hopper, 2)
    assert hopper.offer("vicious", SERVER)[0] == "assigned"
    job = fighter.next_job() if started else None
    if job:
        fighter.finish(job, "stale")
        assert until(lambda: all(find["closed"] for find in network.hub.finds.values()))

    # age the records past the real expiry rather than moving the clock under the sockets
    age = macroLink.FIND_SECONDS["vicious"] + 1
    for find in network.hub.finds.values():
        find["at"] -= age
    if not started:
        fighter._job["deadline"] -= age
        assert until(lambda: all(find["closed"] for find in network.hub.finds.values()))

    assert until(lambda: all(info["free"] for info in network.hub.roster()))
    assert hopper.offer("vicious", SERVER)[0] == "assigned"


def test_a_fight_that_outlasts_the_find_still_covers_its_server(network):
    hopper = network.join("Hopper")
    fighter = network.join("Fighter", ["vicious"])
    assert sees(hopper, 2)
    assert hopper.offer("vicious", SERVER)[0] == "assigned"
    fighter.next_job()
    for find in network.hub.finds.values():
        find["at"] -= macroLink.FIND_SECONDS["vicious"] + 1

    assert hopper.offer("vicious", SERVER)[0] == "duplicate"


def test_a_find_is_remembered_while_its_fighter_is_still_on_it(network):
    hopper = network.join("Hopper")
    fighter = network.join("Fighter", ["vicious"])
    assert sees(hopper, 2)
    assert hopper.offer("vicious", SERVER)[0] == "assigned"
    job = fighter.next_job()
    for find in network.hub.finds.values():
        find["at"] -= macroLink.REMEMBER_SECONDS + 1

    network.hub.tick()
    assert hopper.offer("vicious", SERVER)[0] == "duplicate"

    fighter.finish(job, "done")
    assert until(lambda: all(find["closed"] for find in network.hub.finds.values()))
    network.hub.tick()
    assert not network.hub.finds


@pytest.mark.parametrize("another", [True, False])
def test_a_fighter_back_before_its_old_link_timed_out_loses_the_job(network, another):
    hopper = network.join("Hopper")
    old = network.join("Fighter", ["vicious"], ident="a" * 16)
    assert sees(hopper, 2)
    assert hopper.offer("vicious", SERVER)[0] == "assigned"
    old.next_job()
    spare = network.join("Spare", ["vicious"]) if another else None

    def unreachable():
        raise macroLink.LinkError("gone")

    old._resolve = unreachable  # so it can't take the connection back once it's replaced
    back = network.join("Fighter", ["vicious"], ident="a" * 16)  # the host never saw the old one drop

    if spare:
        assert until(spare.job_waiting)
    else:
        assert until(lambda: back.state == "connected" and not network.hub.finds)
        assert hopper.offer("vicious", SERVER)[0] == "assigned"
