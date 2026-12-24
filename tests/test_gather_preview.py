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


def test_print_and_helper_classes_preview_normally(tmp_path):
    (tmp_path / "printing.py").write_text("print('debug')\nself.keyboard.walk('w', 1)\n")
    result = preview(shape="printing", patternsDir=str(tmp_path))
    assert result["note"] == ""
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]
    (tmp_path / "helpers.py").write_text(
        "class Walker:\n"
        "    def go(self, host):\n"
        "        host.keyboard.walk('w', 1)\n"
        "class FastWalker(Walker):\n"
        "    def go(self, host):\n"
        "        super().go(host)\n"
        "FastWalker().go(self)\n")
    result = preview(shape="helpers", patternsDir=str(tmp_path))
    assert result["note"] == ""
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]


def test_format_traversal_is_blocked_but_plain_format_still_works(tmp_path):
    (tmp_path / "leak.py").write_text(
        "raise Exception('{0.__globals__[os].environ}'.format(sleep))\n")
    result = preview(shape="leak", patternsDir=str(tmp_path))
    assert result["path"] == [] and "private attribute" in result["note"], result["note"]
    (tmp_path / "leakmap.py").write_text(
        "raise Exception('{0[__builtins__]}'.format_map({'x': 1}))\n")
    result = preview(shape="leakmap", patternsDir=str(tmp_path))
    assert result["path"] == [] and "private attribute" in result["note"], result["note"]
    (tmp_path / "plain.py").write_text(
        "label = '{:.1f}'.format(1.0)\nself.keyboard.walk('w', 1)\n")
    result = preview(shape="plain", patternsDir=str(tmp_path))
    assert result["note"] == "", result["note"]
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]


def test_helper_class_builtins_are_available_to_patterns(tmp_path):
    (tmp_path / "helperbuiltins.py").write_text(
        "class Base(object):\n"
        "    def go(self, host):\n"
        "        host.keyboard.walk('w', 1)\n"
        "class Helper(Base):\n"
        "    @staticmethod\n"
        "    def kind():\n"
        "        return 'ok'\n"
        "    @classmethod\n"
        "    def version(cls):\n"
        "        return 1\n"
        "    @property\n"
        "    def ready(self):\n"
        "        return True\n"
        "    def go(self, host):\n"
        "        self.path = dir(self)\n"
        "        self.ident = id(self)\n"
        "        self.mem = memoryview(b'ab')\n"
        "        self.debug = __debug__\n"
        "        super().go(host)\n"
        "helper = Helper()\n"
        "value = helper.ready\n"
        "helper.go(self)\n")
    result = preview(shape="helperbuiltins", patternsDir=str(tmp_path))
    assert result["note"] == "", result["note"]
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]


def test_a_helper_class_may_keep_its_own_private_state_and_call_super_init(tmp_path):
    (tmp_path / "helpers.py").write_text(
        "class Base:\n"
        "    def __init__(self, n):\n"
        "        self._n = n\n"
        "class Helper(Base):\n"
        "    def __init__(self):\n"
        "        super().__init__(3)\n"
        "        self._label = f'runs {self._n}'\n"
        "    def go(self, host):\n"
        "        for _ in range(self._n):\n"
        "            host.keyboard.walk('w', 0.5)\n"
        "Helper().go(self)\n")
    result = preview(shape="helpers", patternsDir=str(tmp_path))
    assert result["note"] == "", result["note"]
    assert result["path"] == [[0, 0], [0, 14.0], [0, 28.0], [0, pytest.approx(42.0)]]


def test_private_names_of_the_sandbox_are_still_blocked(tmp_path):
    for name, text in [("globals", "raise Exception(sleep.__globals__)\n"),
                       ("sub", "raise Exception(object.__subclasses__)\n"),
                       ("base", "raise Exception(type(self).__base__.__subclasses__)\n")]:
        (tmp_path / f"{name}.py").write_text(text)
        result = preview(shape=name, patternsDir=str(tmp_path))
        assert result["path"] == [] and "private attribute" in result["note"], result["note"]
    (tmp_path / "names.py").write_text(
        "if type(self).__name__ == 'PreviewMacro' and self.keyboard.__class__.__name__:\n"
        "    self.keyboard.walk('w', 1)\n")
    result = preview(shape="names", patternsDir=str(tmp_path))
    assert result["note"] == "", result["note"]
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]


def test_a_pattern_cannot_reach_the_worker_through_a_frame(tmp_path):
    marker = tmp_path / "pwned.txt"
    (tmp_path / "frame.py").write_text(
        "ref = [None]\n"
        "def g():\n"
        "    yield 1\n"
        "    frame = ref[0].gi_frame\n"
        f"    frame.f_back.f_back.f_builtins['open']('{marker}', 'w').write('x')\n"
        "ref[0] = g()\n"
        "next(ref[0])\n"
        "ref[0].send(None)\n"
        "self.keyboard.walk('w', 1)\n")
    result = preview(shape="frame", patternsDir=str(tmp_path))
    assert result["path"] == [] and "private attribute" in result["note"], result["note"]
    assert not marker.exists()


def test_a_format_alias_and_the_patterns_own_dict_keys_are_told_apart(tmp_path):
    (tmp_path / "sf.py").write_text("sf = str.format\nraise Exception(sf('{' + '0.__globals__}', sleep))\n")
    result = preview(shape="sf", patternsDir=str(tmp_path))
    assert result["path"] == [] and "not a literal" in result["note"], result["note"]
    (tmp_path / "keys.py").write_text(
        "d = {'_id': 4, '__x': 5}\n"
        "label = '{0[_id]}'.format(d) + \"{'_id': 1}\"\n"
        "if label.startswith('4'):\n"
        "    self.keyboard.walk('w', 1)\n")
    result = preview(shape="keys", patternsDir=str(tmp_path))
    assert result["note"] == "", result["note"]
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]
    (tmp_path / "dunderkey.py").write_text("raise Exception('{0[__builtins__]}'.format_map({'x': 1}))\n")
    result = preview(shape="dunderkey", patternsDir=str(tmp_path))
    assert result["path"] == [] and "private attribute" in result["note"], result["note"]


def test_a_helper_class_may_use_slots(tmp_path):
    (tmp_path / "slots.py").write_text(
        "class Point:\n"
        "    __slots__ = ('x', 'y')\n"
        "    def __init__(self, x):\n"
        "        self.x = x\n"
        "self.keyboard.walk('w', Point(1).x)\n")
    result = preview(shape="slots", patternsDir=str(tmp_path))
    assert result["note"] == "", result["note"]
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]


def test_a_format_template_in_a_variable_cannot_skip_the_check(tmp_path):
    (tmp_path / "alias.py").write_text(
        "fmt = '{0.__globals__[subprocess].Popen}'.format\n"
        "raise Exception(fmt(sleep))\n")
    result = preview(shape="alias", patternsDir=str(tmp_path))
    assert result["path"] == [] and "not a literal" in result["note"], result["note"]
    (tmp_path / "joined.py").write_text("label = 'a' + '{:.1f}'.format(1)\nself.keyboard.walk('w', 1)\n")
    result = preview(shape="joined", patternsDir=str(tmp_path))
    assert result["note"] == "", result["note"]


def test_every_builtin_exception_name_is_available(tmp_path):
    (tmp_path / "exc.py").write_text(
        "names = []\n"
        "for error in (GeneratorExit, SystemExit, ImportError, StopAsyncIteration, RecursionError):\n"
        "    names.append(issubclass(error, BaseException))\n"
        "try:\n"
        "    raise GeneratorExit\n"
        "except GeneratorExit:\n"
        "    pass\n"
        "self.keyboard.walk('w', 1)\n")
    result = preview(shape="exc", patternsDir=str(tmp_path))
    assert result["note"] == "", result["note"]
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]


def test_a_pattern_raising_base_exception_reports_the_error(tmp_path):
    (tmp_path / "baseexc.py").write_text("raise BaseException('boom')\n")
    result = preview(shape="baseexc", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert result["note"] == "The pattern could not be previewed: boom", result["note"]
    (tmp_path / "custombase.py").write_text(
        "class Boom(BaseException):\n"
        "    pass\n"
        "raise Boom('custom')\n")
    result = preview(shape="custombase", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert result["note"] == "The pattern could not be previewed: custom", result["note"]
    (tmp_path / "kb.py").write_text("raise KeyboardInterrupt('stop')\n")
    result = preview(shape="kb", patternsDir=str(tmp_path))
    assert result["path"] == []
    assert result["note"] == "The pattern could not be previewed: stop", result["note"]


def test_the_shipped_target_sense_pattern_explains_why_it_is_not_previewed():
    result = preview(field="pepper", shape="target_sense")
    assert result["path"] == []
    assert result["note"] == (
        "This pattern reads the game while it runs (threading), so its path can only be seen in a real gather.")


def test_a_missing_user_e_lol_uses_the_shipped_default(tmp_path):
    patterns = tmp_path / "patterns"
    defaults = tmp_path / "defaults"
    patterns.mkdir()
    defaults.mkdir()
    (defaults / "e_lol.py").write_text("self.keyboard.walk('w', 1)\n")
    result = buildPreview("pine tree", {**FIELD, "shape": "e_lol"}, SETTINGS, str(patterns), str(defaults))
    assert result["note"] == ""
    assert result["path"] == [[0, 0], [0, pytest.approx(28.0)]]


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


def test_the_gather_tab_sends_numbers_as_strings_and_the_pattern_still_previews():
    typed = {**FIELD, "width": "3", "alignment": "0", "repetitions": "1", "turn_times": "1",
             "distance": "1", "sprinkler_offset_x": "2", "sprinkler_offset_y": "-1",
             "invert_lr": "false", "invert_fb": "false", "field_drift_compensation": "false"}
    for shape in ("e_lol", "cornerxe_lol", "snake"):
        result = buildPreview("pine tree", {**typed, "shape": shape}, SETTINGS, getPatternsDir())
        numbers = buildPreview("pine tree", {**FIELD, "shape": shape}, SETTINGS, getPatternsDir())
        assert result["note"] == "", shape
        assert result["path"] and result["path"] == numbers["path"], shape


def test_the_preview_sandbox_cannot_reach_modules_or_builtins(tmp_path):
    marker = tmp_path / "pwned.txt"
    (tmp_path / "escape.py").write_text(
        f"import random\nrandom._os.system('echo pwned > {marker}')\nself.keyboard.walk('w', 1)\n")
    result = preview(shape="escape", patternsDir=str(tmp_path))
    assert result["path"] == [] and "could not be previewed" in result["note"], result["note"]
    assert not marker.exists()
    (tmp_path / "builtins.py").write_text(
        f"import random\nrandom.__builtins__['open']('{marker}', 'w').write('x')\n")
    result = preview(shape="builtins", patternsDir=str(tmp_path))
    assert result["path"] == [] and "private attribute" in result["note"]
    assert not marker.exists()
    (tmp_path / "getattr.py").write_text("x = getattr(self, 'robloxWindow')\n")
    result = preview(shape="getattr", patternsDir=str(tmp_path))
    assert result["path"] == [] and "getattr" in result["note"]


def test_a_pattern_cannot_catch_the_timeout_or_a_blocked_import(tmp_path):
    (tmp_path / "catch.py").write_text(
        "try:\n    while True:\n        pass\nexcept Exception:\n    self.keyboard.walk('w', 1)\n")
    result = preview(shape="catch", patternsDir=str(tmp_path))
    assert result["path"] == [] and "loop forever" in result["note"]
    (tmp_path / "catch_base.py").write_text(
        "try:\n    while True:\n        pass\nexcept BaseException:\n    self.keyboard.walk('w', 1)\n")
    result = preview(shape="catch_base", patternsDir=str(tmp_path))
    assert result["path"] == [] and "loop forever" in result["note"]
    (tmp_path / "catch_import.py").write_text(
        "try:\n    import cv2\nexcept Exception:\n    pass\nself.keyboard.walk('w', 1)\n")
    result = preview(shape="catch_import", patternsDir=str(tmp_path))
    assert result["path"] == [] and "cv2" in result["note"]


def test_a_c_level_call_cannot_hang_the_preview(tmp_path):
    (tmp_path / "slow.py").write_text("x = sum(range(2_000_000_000))\nself.keyboard.walk('w', 1)\n")
    result = preview(shape="slow", patternsDir=str(tmp_path))
    assert result["path"] == [] and "loop forever" in result["note"]


def test_the_preview_fallback_uses_the_shipped_e_lol_like_the_gather(tmp_path):
    patterns = tmp_path / "patterns"
    defaults = tmp_path / "defaults"
    patterns.mkdir()
    defaults.mkdir()
    (patterns / "e_lol.py").write_text("self.keyboard.walk('a', 1)\n")
    (defaults / "e_lol.py").write_text("self.keyboard.walk('w', 1)\n")
    disabled = buildPreview("pine tree", {**FIELD, "shape": "bambe"}, SETTINGS, str(patterns), str(defaults))
    assert "uses e_lol" in disabled["note"]
    assert disabled["pattern"] == "e_lol"
    assert disabled["path"] == [[0, 0], [0, pytest.approx(28.0)]]
    missing = buildPreview("pine tree", {**FIELD, "shape": "gone"}, SETTINGS, str(patterns), str(defaults))
    assert "uses e_lol" in missing["note"]
    assert missing["pattern"] == "e_lol"
    assert missing["path"] == disabled["path"]
    chosen = buildPreview("pine tree", {**FIELD, "shape": "e_lol"}, SETTINGS, str(patterns), str(defaults))
    assert chosen["path"] == [[0, 0], [pytest.approx(-28.0), 0]]
