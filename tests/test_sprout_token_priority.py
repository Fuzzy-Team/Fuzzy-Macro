"""Sprout loot is collected rarest first, in the profile's own order or the field's default."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from modules.macro import game_data
from modules.macro.sprouts import SproutMixin
from modules.misc.macro_profile import MacroProfileStore
from modules.misc.settings_defaults import DEFAULT_PROFILE_SETTINGS

SCRIPTS = Path(__file__).resolve().parents[1] / "src/webapp/scripts"
FIELDS = [*game_data.SPROUT_FIELD_DROPS, "coconut", "clover"]


def lists(field, **settings):
    host = SproutMixin()
    host.setdat = settings
    return [names.split(",") for names in host.sproutLootTokens(field)]


def test_the_field_s_own_drop_comes_after_the_rarer_ones():
    preferred, ignored = lists("sunflower", **DEFAULT_PROFILE_SETTINGS)
    assert preferred == ["Festive Blessing Token", "Beesmas Cheer Token", "Snowflake", "Coconut", "Jelly Bean", "Pineapple",
                         "Blueberry", "Strawberry", "Treat", "Sunflower Seed", "Honey Token", "Token Link"]
    assert set(preferred) | set(ignored) == set(game_data.LOOT_ALL_TOKENS)
    assert not set(preferred) & set(ignored)


def test_a_saved_order_is_kept():
    assert lists("rose", sprouts_preferred_tokens="Treat,Haste", sprouts_ignored_tokens="Coconut") == [["Treat", "Haste"], ["Coconut"]]


@pytest.mark.parametrize("extra, moved", [("", True), (",Haste", False)])
def test_only_the_old_default_is_replaced(extra, moved):
    old = ("Festive Blessing Token,Beesmas Cheer Token,Treat,Sunflower Seed,Pineapple,Strawberry,Blueberry,Jelly Bean,"
           "Snowflake,Coconut,Honey Token,Token Link" + extra)
    profile = {"sprouts_preferred_tokens": old, "sprouts_ignored_tokens": "Focus"}
    assert MacroProfileStore._migrate_sprout_token_order(profile, {}, {}) == (moved, False)
    assert profile == ({"sprouts_preferred_tokens": "", "sprouts_ignored_tokens": ""} if moved
                       else {"sprouts_preferred_tokens": old, "sprouts_ignored_tokens": "Focus"})


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_the_popup_shows_the_order_the_macro_uses():
    source = (SCRIPTS / "ai-tokens.js").read_text(encoding="utf-8")
    script = (f"global.document = {{addEventListener() {{}}}};\n{source}\n"
              f"console.log(JSON.stringify({json.dumps(FIELDS)}.map(lootTokens)))")
    shown = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    for field, tokens in zip(FIELDS, shown):
        assert [*tokens, "Token Link"] == game_data.sprout_token_priority(field)
