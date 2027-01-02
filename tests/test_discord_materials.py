"""/materialsneeded lists what the Blender takes, for one item or for the profile's queue."""
import asyncio
from types import SimpleNamespace

import pytest

from modules.discord_bot import discordBot


@pytest.fixture
def ask(monkeypatch):
    settings, bots = {"discord_permission_observation_ids": "1"}, []
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: settings)
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda started, token: bots.append(started))
    discordBot.discordBot("offline", run=SimpleNamespace(value=3), status=SimpleNamespace(value=""), skipTask=None)
    command = bots[0].tree.get_command("materialsneeded").callback

    def ask(*args, **queue):
        settings.update(queue)
        sent = []

        async def send(content=None, embed=None):
            sent.append(content or f"{embed.title}\n{embed.description}")

        asyncio.run(command(SimpleNamespace(response=SimpleNamespace(send_message=send)), *args))
        return sent[0]

    return ask


# the last two are how a prefix command splits "tropical drink 2" and "hard wax"
@pytest.mark.parametrize("args, title", [
    (("Oil",), "Oil x1"), (("Oil", "5"), "Oil x5"), (("tropical", "drink 2"), "Tropical Drink x2"),
    (("hard", "wax"), "Hard Wax x1"),
])
def test_one_item(ask, args, title):
    assert ask(*args).startswith(f"Materials needed: {title}\n")


@pytest.mark.parametrize("args", [("cog",), ("oil", "0"), ("oil", "-2"), (None, "5")])
def test_a_bad_item_or_amount_is_refused(ask, args):
    assert ask(*args).startswith("❌")


def test_the_queue(ask):
    assert ask(blender_slots=0).startswith("❌")
    reply = ask(blender_slots=1, blender_item_1="oil", blender_quantity_1=100, blender_repeat_1=2)
    assert "1. Oil x100, 2 times" in reply and "**Sunflower Seed**: 10,000" in reply
