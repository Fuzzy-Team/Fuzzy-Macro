"""The Gather page dims the settings a pattern's code never reads."""
from pathlib import Path

import pytest

from modules.gather_session import PATTERN_SETTING_NAMES, field_pattern_variables, unused_pattern_settings

PATTERNS = Path(__file__).resolve().parents[1] / "settings" / "patterns"
ALL = list(PATTERN_SETTING_NAMES)


@pytest.mark.parametrize("code, unused", [
    ("", ALL),
    ("walk(tcfbkey, size * width)", ["alignment", "repetitions", "invert_lr"]),
    ("walk('w', 1 if sizeword == 'm' else 2)", [x for x in ALL if x != "size"]),
    ("globals().get('repetitions')", [x for x in ALL if x != "repetitions"]),
    ("# width\n'''alignment'''.strip()", [x for x in ALL if x != "alignment"]),
    ("alignment = 0\nwalk('w', alignment)", ALL),  # the pattern's own value, not the setting
    ("walk('w', width)\nwidth = 2", [x for x in ALL if x != "width"]),
    ("run(globals())", []), ("exec(other)", []), ("walk(", []),  # can't tell
])
def test_only_settings_the_code_never_reads_are_unused(code, unused):
    assert unused_pattern_settings(code) == unused


def test_included_patterns():
    unused = {path.stem: unused_pattern_settings(path.read_text(encoding="utf-8")) for path in PATTERNS.glob("*.py")}
    assert unused["stationary"] == unused["cup"] == ALL
    assert unused["e_lol"] == ["alignment", "repetitions"]
    assert unused["fuzzy_ai_gather"] == []


def test_every_name_is_one_a_pattern_can_read():
    names = set().union(*PATTERN_SETTING_NAMES.values()) - {"invert_lr", "invert_fb"}
    assert names <= set(field_pattern_variables({}))
