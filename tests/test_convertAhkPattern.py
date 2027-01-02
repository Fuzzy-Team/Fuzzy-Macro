import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import example, given, strategies as st

from modules.submacros.convertAhkPattern import ahkPatternToPython, convertSleep

names = st.from_regex(r"[a-z_][a-z0-9_]{0,8}", fullmatch=True)
operators = [":=", "=", "==", "!=", "<=", ">=", "<", ">", "+=", "-=", "*=", "/=", "//=", "%=", "<<=", ">>=", "|=", "&=", "^="]


@given(op=st.sampled_from(operators), value=names, spaced=st.booleans())
@example(op=":=", value="500", spaced=True)
def test_sleep_assignment_or_comparison_is_not_a_sleep_call(op, value, spaced):
    """A variable named sleep that is assigned or compared (sleep := 500) must not turn into a sleep call."""
    statement = f"sleep {op} {value}" if spaced else f"sleep{op}{value}"
    assert convertSleep(statement) is None


@given(ms=st.integers(min_value=0, max_value=10**7), comma=st.booleans())
def test_sleep_command_converts_milliseconds_to_seconds(ms, comma):
    """Sleep, N and Sleep N both become a sleep call dividing the delay by 1000."""
    statement = f"sleep, {ms}" if comma else f"sleep {ms}"
    assert convertSleep(statement) == f"sleep(({ms}) / 1000)"


def _convert(ahk):
    """Run the converter in a thread so an infinite loop fails instead of hanging."""
    result = []
    worker = threading.Thread(target=lambda: result.append(ahkPatternToPython(ahk)), daemon=True)
    worker.start()
    worker.join(5)
    assert not worker.is_alive(), "ahkPatternToPython did not finish"
    return result[0]


def _run(ahk):
    """What a converted pattern does, in order."""
    done = []
    keyboard = SimpleNamespace(press=lambda key: done.append(("press", key)), tileWait=lambda tiles: done.append(("tileWait", tiles)))
    exec(_convert(ahk), {"self": SimpleNamespace(keyboard=keyboard), "sleep": lambda seconds: done.append(("sleep", seconds)), "width": 1})
    return done


# repeat counts stay small: the converter expands each count into separate commands
@given(st.text(alphabet="{}ab 12\"downp,", max_size=30).filter(lambda t: not re.search(r"\d{3}", t)))
@example("}{a 2}")
@example("{}")
@example("}")
def test_send_with_stray_braces_never_hangs_or_crashes(body):
    """Stray, reversed or empty braces in a Send line made the converter loop forever or raise."""
    assert isinstance(_convert("Send " + body), str)


@given(st.sampled_from("abcdefghijklmnopqrstuvwxyz"))
def test_send_key_without_count_presses_once(key):
    """A Send key with no count after it was not converted at all."""
    out = _convert("Send {" + key + "}")
    assert out.count(f'self.keyboard.press("{key}")') == 1


@given(st.sampled_from("abcdefghijklmnopqrstuvwxyz"), st.integers(1, 12))
def test_send_key_with_count_presses_that_many_times(key, n):
    """A Send key with a count must press exactly that many times."""
    out = _convert("Send {" + key + " " + str(n) + "}")
    assert out.count(f'self.keyboard.press("{key}")') == n


@pytest.mark.parametrize("header, count", [
    ("loop reps {", 4), ("Loop, %reps% {", 4), ("loop % reps * 2 {", 8), ("loop, %size2% {", 5),
    ("Loop, % nsweeps {", 3), ("loop % (reps > 9) ? 1 : 2 {", 2), ("loop 3 {", 3), ("Loop(3) {", 3), ("loop 0 {", 0),
])
def test_a_loop_runs_its_count_with_a_index_from_one(header, count):
    """Counts other than a number or reps became a wrong number or stayed as AHK, and A_Index started at 0."""
    seen = []
    code = _convert(header + "\nseen.append(A_Index)\n}")
    exec(code, {"width": 4, "size2": 5.0, "nsweeps": 3, "seen": seen})
    assert seen == list(range(1, count + 1))


@pytest.mark.parametrize("line", ["loop := 3", "loopCount := 3"])
def test_a_variable_named_loop_is_not_a_loop(line):
    assert "for " not in _convert(line)


def test_auryn_moves_at_width_one():
    """The shipped copy counted from 0, so its first lap had no length."""
    from unittest.mock import MagicMock

    pattern = Path(__file__).parents[1] / "settings/defaults/patterns/auryn.py"
    keys = {name: name for name in ("tcfbkey", "afcfbkey", "tclrkey", "afclrkey")}
    macro = MagicMock()
    exec(pattern.read_text(encoding="utf-8"), {"self": macro, "sleep": MagicMock(), "width": 1, "size": 1, **keys})
    walks = [call.args[0] for call in macro.keyboard.tileWait.call_args_list]
    assert walks and min(walks) > 0


def test_diamonds_sides_match_the_original():
    """Natro walks 5 * size + A_Index tiles a side, and A_Index starts at 1."""
    from unittest.mock import MagicMock

    pattern = Path(__file__).parents[1] / "settings/defaults/patterns/diamonds.py"
    keys = {name: name for name in ("tcfbkey", "afcfbkey", "tclrkey", "afclrkey")}
    macro = MagicMock()
    exec(pattern.read_text(encoding="utf-8"), {"self": macro, "width": 3, "size": 0.5, **keys})
    walks = [call.args[0] for call in macro.keyboard.tileWait.call_args_list]
    assert walks == [side for side in (3.5, 4.5, 5.5) for _ in range(4)]


@pytest.mark.parametrize("header", [
    "/******\n * @name Zigzag\n * @author someone's friend\n ******/\n",
    "\ufeff/* one line */\n",
    "\t/*\nSend {a}\n\t*/ \n;/* not a block\n",
])
def test_a_block_comment_is_left_out(header):
    """Every pattern in Natro's collection starts with one, and the converted pattern was a syntax error."""
    assert _run(header + "Walk(5)\nSend {w}") == [("tileWait", 5), ("press", "w")]


@pytest.mark.parametrize("end", ["\n", " ; end\n", " "])
def test_code_between_two_block_comments_is_kept(end):
    """A block can also close at the start of a line that goes on."""
    assert _run("/* a */\nSend {d}\n/*\nb\n*/" + end + "Send {w}\n/* c */\nSend {s}") == [("press", "d"), ("press", "w"), ("press", "s")]


def test_hypersleep_is_a_sleep():
    """Natro's Auryn pattern pauses with it, and the pattern stopped there with an unknown name."""
    assert _run("Loop reps {\n\tHyperSleep(50)\n}\nSend {w}") == [("sleep", 0.05), ("press", "w")]


@pytest.mark.parametrize("line", ["HyperSleep := 50", "HyperSleep(ms) {"])
def test_a_pattern_with_its_own_hypersleep_keeps_it(line):
    assert "hypersleep" in _convert(line + "\nWalk(5)")


def test_quoted_text_and_comments_are_not_rewritten():
    """Replacements inside a string changed its value, and an apostrophe broke the Python."""
    code = _convert(
        'msg := "a; b && c = reps"\n'
        'name := "don\'t"\n'
        'label := "static a_index || dir"\n'
        "x := 1 ; reps && don't\n"
    )
    values = {}
    exec(code, values)
    assert values["msg"] == "a; b && c = reps"
    assert values["name"] == "don't"
    assert values["label"] == "static a_index || dir"
    assert values["x"] == 1
    assert "# reps && don't" in code


def test_longer_identifiers_are_not_rewritten():
    """preps became pwidth and mysqrt became mymath.sqrt, while reps and sqrt still convert."""
    import math

    code = _convert("preps := reps\nstaticx := 3\nmysqrt := 4\nx := sqrt(9)\n")
    values = {"width": 4, "math": math}
    exec(code, values)
    assert values["preps"] == 4
    assert values["staticx"] == 3
    assert values["mysqrt"] == 4
    assert values["x"] == 3.0
