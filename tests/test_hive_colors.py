import re
from pathlib import Path

from modules.misc import hive_colors

GATHER_JS = Path(__file__).parents[1] / "src/webapp/scripts/tabs/gather.js"


def test_all_leaves_ignore_list_alone():
    assert hive_colors.ignored_for_hive("Bloom", "all") == "Bloom"
    assert hive_colors.ignored_for_hive("", None) == ""


def test_red_hive_drops_blue_tokens():
    ignored = hive_colors.ignored_for_hive("Bloom,Blue Boost", "red").split(",")
    assert ignored.count("Blue Boost") == 1
    assert {"Bloom", "Blue Bomb Sync"} <= set(ignored)
    assert "Red Boost" not in ignored


def test_white_hive_keeps_both_boosts():
    ignored = hive_colors.ignored_for_hive("", "white").split(",")
    assert "Red Boost" not in ignored and "Blue Boost" not in ignored
    assert "Inferno Token" in ignored


def test_duped_tokens_are_red_and_white_only():
    assert hive_colors.hives_for_token("Duped Blue Boost") == ("red", "white")
    assert "Duped Token Link" in hive_colors.ignored_for_hive("", "blue").split(",")
    assert "Duped Token Link" not in hive_colors.ignored_for_hive("", "red").split(",")


def test_every_duped_token_in_the_ui_is_known():
    names = set(re.findall(r'"Duped ([^"]+)"', GATHER_JS.read_text(encoding="utf-8")))
    assert names == set(hive_colors.DUPEABLE_TOKENS)
