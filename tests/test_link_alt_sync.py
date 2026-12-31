"""Alt Sync over Linked Macros: the host's commands reaching an alt over localhost."""
from types import SimpleNamespace

import pytest

from modules.submacros import altCommands, macroLink
from modules.submacros.tadAltSync import TadAltSync

KEY = "correct-horse-battery"


@pytest.fixture
def config(monkeypatch):
    saved = macroLink.clean_config({"enabled": True, "take_commands": True, "key": KEY})
    monkeypatch.setattr(macroLink, "load_config", lambda: dict(saved))
    return saved


@pytest.fixture
def alt(config):
    """A listening alt on a free port. It records commands and answers with `alt.ok`."""
    state = SimpleNamespace(commands=[], ok=True)

    def handle(command):
        state.commands.append(command)
        return state.ok

    listener = macroLink.AltListener(KEY, 0, handle, address="127.0.0.1")
    listener.start()
    assert listener.wait_listening(5)
    state.address = f"127.0.0.1:{listener.port}"
    yield state
    listener.close()


def test_an_alt_slot_with_an_address_is_sent_over_the_link(alt):
    sync = TadAltSync({})
    assert sync._send_all([(1, alt.address)], "?stop") == []
    assert sync._send_all([(1, alt.address)], "?set FieldName1 Pine Tree") == []
    assert alt.commands == ["?stop", "?set FieldName1 Pine Tree"]


def test_a_webhook_url_is_not_treated_as_an_address():
    assert not macroLink.is_address("https://discord.com/api/webhooks/1/token")
    assert not macroLink.is_address("discord.com/api/webhooks/1/token")
    assert macroLink.is_address("192.168.1.20")


def test_a_refused_command_counts_as_a_failure(alt):
    alt.ok = False
    assert TadAltSync({})._send_all([(2, alt.address)], "?start") == [2]


def test_a_different_key_runs_nothing(alt, config):
    config["key"] = "some-other-key"
    with pytest.raises(macroLink.WrongKey):
        macroLink.send_command(alt.address, "?start")
    assert alt.commands == []


@pytest.mark.parametrize("command", ["start", "?start\n?stop", "?" + "a" * 3000])
def test_only_a_single_command_line_is_sent(alt, command):
    with pytest.raises(macroLink.LinkError):
        macroLink.send_command(alt.address, command)
    assert alt.commands == []


def test_nothing_is_sent_with_linking_off_or_off_the_home_network(alt, config):
    with pytest.raises(macroLink.LinkError):
        macroLink.send_command("8.8.8.8", "?start")
    config["enabled"] = False
    with pytest.raises(macroLink.LinkError):
        macroLink.send_command(alt.address, "?start")
    assert alt.commands == []


def test_the_alt_listens_only_while_its_settings_ask(config):
    receiver = macroLink.AltReceiver(lambda command: True)
    config["port"] = 0  # alt_port(0) is 1, which an ordinary user can't open
    config["take_commands"] = False
    receiver.refresh()
    assert receiver.listener is None
    config["take_commands"], config["port"] = True, 47652
    try:
        receiver.refresh()
        listener = receiver.listener
        assert listener.port == 47653
        receiver.refresh()
        assert receiver.listener is listener  # unchanged settings don't restart it
        config["enabled"] = False
        receiver.refresh()
        assert receiver.listener is None and not listener.alive()
    finally:
        receiver.close()


@pytest.mark.parametrize("mode, command, before, after, accepted", [
    ("alt", "?start", 3, 1, True),
    ("alt", "?stop", 2, 0, True),
    ("alt", "?help", 3, 3, False),
    ("alt", "?set hive_number 1", 3, 3, False),
    ("normal", "?start", 3, 3, False),
])
def test_only_an_alt_runs_the_hosts_commands(monkeypatch, mode, command, before, after, accepted):
    monkeypatch.setattr(altCommands.settingsManager, "loadAllSettings", lambda: {"macro_mode": mode})
    run = SimpleNamespace(value=before)
    assert altCommands.handle_linked_command(command, run) is accepted
    assert run.value == after


def test_materials_are_requested_without_a_webhook_id(monkeypatch):
    asked = []
    monkeypatch.setattr(altCommands.settingsManager, "loadAllSettings", lambda: {"macro_mode": "alt"})
    monkeypatch.setattr(altCommands, "record_material_request",
                        lambda settings, webhook_id, created, linked=False: asked.append(linked))
    assert altCommands.handle_linked_command("?materials", SimpleNamespace(value=2))
    assert asked == [True]
