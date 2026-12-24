import os

import pytest

from modules.gather_preview import buildPreview
from modules.macro.game_data import startLocationDimensions
from modules.misc.settingsManager import getPatternsDir

FIELD = {"shape": "e_lol", "size": "m", "width": 3, "start_location": "center", "distance": 1,
         "turn": "none", "turn_times": 1, "sprinkler_offset_x": 0, "sprinkler_offset_y": 0}
SETTINGS = {"movespeed": 29, "sprinkler_type": "basic"}


def write(folder, name, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.py").write_text(text)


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
        "width": 132, "height": 80, "walls": {"right": 41, "top": 3.5}, "solids": [(-90, 24, -66, 49)],
        "flowers": (0.7, 0.15, 0.15), "hives": "left"}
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


@pytest.mark.parametrize("text, needed", [
    ("import pyautogui\npyautogui.click()\n", "pyautogui"),
    ("try:\n    import cv2\nexcept Exception:\n    self.keyboard.walk('w', 1)\n", "cv2"),
    ("if hasattr(self, 'robloxWindow'):\n    self.keyboard.walk('w', 1)\n", "self.robloxWindow"),
    ("open('notes.txt', 'w')\n", "open"),
])
def test_patterns_that_read_the_game_or_files_are_not_previewed(tmp_path, text, needed):
    write(tmp_path, "reader", text)
    result = preview(shape="reader", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert f"reads the game while it runs ({needed})" in result["note"]


def test_a_pattern_that_never_ends_is_stopped(tmp_path):
    write(tmp_path, "forever", "while True:\n    try:\n        sum(range(10**12))\n    except BaseException:\n        pass\n")
    result = preview(shape="forever", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert "loop forever" in result["note"]


def test_a_pattern_error_is_shown(tmp_path):
    write(tmp_path, "broken", "raise ValueError('boom')\n")
    result = preview(shape="broken", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert result["note"] == "The pattern could not be previewed: boom"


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


def test_settings_typed_as_text_preview_like_numbers():
    typed = {key: str(value) for key, value in FIELD.items()}
    assert preview(**typed) == preview()


def test_the_fallback_is_the_shipped_e_lol_like_the_gather(tmp_path):
    patterns = tmp_path / "patterns"
    write(patterns, "e_lol", "self.keyboard.walk('a', 1)\n")
    write(tmp_path / "defaults" / "patterns", "e_lol", "self.keyboard.walk('w', 1)\n")
    for shape in ("bambe", "gone"):
        result = preview(shape=shape, patternsDir=str(patterns))
        assert "uses e_lol" in result["note"]
        assert result["path"] == [[0, 0], [0, 28.0]]
    assert preview(patternsDir=str(patterns))["path"] == [[0, 0], [-28.0, 0]]
