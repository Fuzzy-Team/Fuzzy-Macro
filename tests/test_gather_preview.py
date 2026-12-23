import os

import pytest

from modules.gather_preview import buildPreview
from modules.macro.game_data import startLocationDimensions
from modules.misc.settingsManager import getPatternsDir

FIELD = {"shape": "e_lol", "size": "m", "width": 3, "start_location": "center", "distance": 1,
         "turn": "none", "turn_times": 1, "sprinkler_offset_x": 0, "sprinkler_offset_y": 0}
SETTINGS = {"movespeed": 29, "sprinkler_type": "basic"}


def preview(field="pine tree", setdat=SETTINGS, patternsDir=None, **changes):
    return buildPreview(field, {**FIELD, **changes}, setdat, patternsDir or getPatternsDir())


def test_sprinkler_goes_where_the_gather_starts():
    result = preview(sprinkler_offset_x=2, sprinkler_offset_y=-1)
    assert result["note"] == ""
    assert len(result["path"]) > 2
    assert result["path"][0] == [0, 0]
    assert result["start"] == pytest.approx([2*3.908, -3.908])
    assert result["sprinklers"] == [pytest.approx(result["start"])]


def test_start_location_matches_the_gather_walk():
    # upper right at distance 10 walks the full start-location dimensions, at 18 studs per second
    result = preview(field="sunflower", start_location="upper right", distance=10)
    assert result["start"] == pytest.approx([2000*0.018, 1250*0.018])


def test_field_map_is_turned_to_how_the_player_lands():
    # Sunflower lands facing west: the near wall is ahead, the far one to the right, the hives to the left
    # and the rock past the upper left corner
    assert preview(field="sunflower")["map"] == {
        "width": 132, "height": 80, "walls": {"right": 41, "top": 3.5}, "solids": [[-90, 24, -66, 49]],
        "flowers": [0.7, 0.15, 0.15], "hives": "left"}
    assert preview(field="pine tree")["map"]["hives"] == "bottom"
    assert preview(field="dandelion")["map"]["hives"] == "right"
    assert preview(field="clover")["map"]["hives"] == "top"


def test_every_start_location_is_inside_its_field():
    for field in startLocationDimensions:
        result = preview(field=field, start_location="upper right", distance=10)
        if field == "hive hub":
            assert result["map"] is None
            continue
        assert 0 < result["start"][0] < result["map"]["width"]/2, field
        assert 0 < result["start"][1] < result["map"]["height"]/2, field


def test_spread_sprinklers_cover_the_field():
    result = preview(setdat={**SETTINGS, "sprinkler_type": "diamond"})
    assert len(result["sprinklers"]) == 4


def test_ai_patterns_show_only_the_sprinkler():
    result = preview(shape="fuzzy_ai_gather")
    assert result["path"] == []
    assert "AI" in result["note"]


def test_patterns_that_read_the_game_are_not_run(tmp_path):
    (tmp_path / "reader.py").write_text("import pyautogui\npyautogui.click()\n")
    result = preview(shape="reader", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert "pyautogui" in result["note"]


def test_a_pattern_that_never_ends_is_stopped(tmp_path):
    (tmp_path / "forever.py").write_text("while True:\n    pass\n")
    result = preview(shape="forever", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert "loop forever" in result["note"]


def test_disabled_patterns_follow_the_config_toggle():
    fallback = preview(shape="e_lol")
    off = preview(shape="bambe")
    assert "uses e_lol" in off["note"]
    assert off["path"] == fallback["path"]
    on = preview(shape="bambe", setdat={**SETTINGS, "show_disabled_patterns": True})
    assert on["note"] == ""
    assert on["path"] and on["path"] != fallback["path"]
    assert preview(field="spider", shape="bambe")["note"] == ""


def test_every_shipped_pattern_previews_or_says_why():
    for name in sorted(os.listdir(getPatternsDir())):
        if name.endswith(".py"):
            result = preview(shape=name[:-3])
            assert result["path"] or result["note"], name


def test_a_pattern_that_hides_a_macro_lookup_is_still_not_previewed(tmp_path):
    (tmp_path / "quiet.py").write_text("if hasattr(self, 'robloxWindow'):\n    self.keyboard.walk('w', 1)\n")
    result = preview(shape="quiet", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert "self.robloxWindow" in result["note"]


def test_sprinkler_mode_reports_spread_and_spacing():
    spaced = preview(setdat={**SETTINGS, "sprinkler_type": "diamond", "sprinkler_spacing": 20})
    assert spaced["sprinklerMode"] == {"count": 4, "spacing": 20.0}
    unspread = preview(setdat={**SETTINGS, "sprinkler_type": "diamond", "spread_sprinklers": False, "sprinkler_spacing": 20})
    assert unspread["sprinklerMode"] == {"count": 1, "spacing": 0.0}
    assert len(unspread["sprinklers"]) == 1
