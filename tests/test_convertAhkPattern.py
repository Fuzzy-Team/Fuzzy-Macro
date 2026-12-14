import signal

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


class _Hung(Exception):
    pass


def _convert(ahk):
    """Run the converter with an alarm so an infinite loop fails instead of hanging."""
    def boom(*_):
        raise _Hung("ahkPatternToPython did not finish")
    old = signal.signal(signal.SIGALRM, boom)
    signal.alarm(5)
    try:
        return ahkPatternToPython(ahk)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


@given(st.text(alphabet="{}ab 12\"downp,", max_size=30))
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
