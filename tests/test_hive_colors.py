import re
from pathlib import Path

from modules.misc import hive_colors, settingsManager

GATHER_JS = Path(__file__).parents[1] / "src/webapp/scripts/tabs/gather.js"


def test_non_tokens_are_always_ignored():
    for color in ("all", "red", None):
        assert set(hive_colors.NOT_TOKENS) <= set(hive_colors.ignored_for_hive("", color).split(","))


def test_ui_hides_the_same_non_tokens():
    script = (GATHER_JS.parents[1] / "ai-tokens.js").read_text(encoding="utf-8")
    block = script.split("const NOT_TOKENS = [")[1].split("];")[0]
    assert set(re.findall(r'"([^"]+)"', block)) == set(hive_colors.NOT_TOKENS)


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


def test_presets_cover_every_token_and_only_use_their_hives():
    names = set(re.findall(r'"([^"]+)"', GATHER_JS.read_text(encoding="utf-8").split("const fuzzyAITokenNames")[1].split("];")[0]))
    for color in hive_colors.HIVE_COLORS:
        ranking = hive_colors.preset_ranking(color)
        preferred = ranking["preferred_tokens"].split(",")
        assert set(preferred) | set(ranking["ignored_tokens"].split(",")) == names
        assert all(color in hive_colors.hives_for_token(name) for name in preferred)
        assert not set(preferred) & set(hive_colors.NOT_TOKENS)


def test_custom_colour_ranking_is_kept_separately(tmp_path, monkeypatch):
    path = tmp_path / "rankings.json"
    path.write_text('{"clover": {"preferred_tokens": "Haste", "ignored_tokens": "Bloom"}}')
    monkeypatch.setattr(settingsManager, "ensureUserFile", lambda name: str(path))
    monkeypatch.setattr(settingsManager, "FUZZY_AI_TOKEN_RANKINGS_FILE", str(path))
    load = settingsManager.loadFuzzyAITokenRanking

    assert load("clover", "red") == hive_colors.preset_ranking("red")
    settingsManager.saveFuzzyAITokenRanking("clover", {"preferred_tokens": "Melody"}, "red")

    assert load("clover", "red")["preferred_tokens"] == "Melody"
    assert load("clover", "blue") == hive_colors.preset_ranking("blue")
    assert load("clover")["preferred_tokens"] == "Haste"
