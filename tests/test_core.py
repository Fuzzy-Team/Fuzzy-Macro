import math
from hypothesis import example, given, strategies as st

from modules.macro.core import _normalizeMovespeed


@given(st.one_of(st.none(), st.booleans(), st.integers(), st.floats(allow_nan=True, allow_infinity=True),
                 st.text(), st.lists(st.integers())))


@example(0)
@example("")
@example(10**400)
def test_movespeed_is_always_a_positive_finite_number(value):
    """A blank, zero or garbage movespeed must never reach the walk maths (division by zero)."""
    result = _normalizeMovespeed(value)
    assert isinstance(result, (int, float)) and not isinstance(result, bool)
    assert math.isfinite(result) and result > 0


@given(st.one_of(st.integers(min_value=1, max_value=10**6), st.floats(min_value=0.1, max_value=1e6)))
def test_valid_movespeed_is_kept(value):
    """A valid saved movespeed is left as it was."""
    assert _normalizeMovespeed(value) == value
