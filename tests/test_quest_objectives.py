from hypothesis import given, example, strategies as st

from modules.macro.quest_objectives import QuestObjectiveMixin

parse = QuestObjectiveMixin().parseQuestObjective


@given(st.integers(min_value=1, max_value=10**9))
@example(3000)
def test_grouped_feed_quantity_is_read_whole(n):
    """A feed quest like 'Feed 3,000 Blueberries' fed only 3 berries."""
    assert parse(f"Feed {n:,} Blueberries")["quantity"] == n
    assert parse(f"Feed {n} Blueberries")["quantity"] == n


@given(st.text())
@example("")
@example(",")
def test_parse_never_crashes_and_returns_positive_quantity(text):
    """Any OCR text gives a structured objective with a sane quantity."""
    result = parse(text)
    assert {"action", "target", "quantity"} <= set(result)
    assert result["quantity"] >= 0


@given(st.integers(1, 10**6), st.sampled_from(["sunflower", "mushroom", "clover", "pine tree", "rose"]))
@example(5, "sunflower")
def test_get_pollen_from_field_is_a_gather_not_an_obtain(n, field):
    """'Get N Pollen from the X Field' was swallowed by the generic obtain rule."""
    assert parse(f"Get {n} Pollen from the {field} Field")["action"] == "gather"


@given(st.integers(1, 100))
def test_get_a_score_in_the_challenge_is_a_challenge(n):
    """'Get a score of N in the Ant Challenge' was swallowed by the generic obtain rule."""
    assert parse(f"Get a score of {n} in the Ant Challenge")["action"] == "challenge"
