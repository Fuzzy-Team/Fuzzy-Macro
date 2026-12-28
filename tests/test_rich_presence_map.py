import json

import pytest

from modules.discord_bot.richPresence import RichPresenceManager


@pytest.mark.parametrize("status, state", [
    ("ant_challenge", "Ant Challenge"),
    ("rp:" + json.dumps({"activity": "ant_challenge", "task": "collect"}), "Ant Challenge"),
    ("rp:" + json.dumps({"activity": "mantis", "details": "Attacking in Pine Tree"}), "Macro running"),
    ("ant_pass_dispenser", "Using dispenser"),
    ("buy_ant_pass", "Macro running"),
])
def test_only_the_ant_challenge_shows_as_the_ant_challenge(status, state):
    """"ant" is also in mantis and ant pass."""
    manager = RichPresenceManager(None, None, None)
    assert manager.parse_activity(status)["state"] == state
