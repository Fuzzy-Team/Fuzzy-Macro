import pytest
from hypothesis import given, example, strategies as st

from modules.quest_planning import is_gather_objective, make_quest_objectives, objective_allowed, objective_matches_text

FIELDS = ["sunflower", "pine_tree", "blue_flower", "mushroom", "clover", "spider", "stump"]
ITEMS = ["blueberry", "strawberry", "pineapple", "sunflower_seed", "treat"]


@given(st.sampled_from(FIELDS), st.integers(1, 10**6),
       st.lists(st.sampled_from(["goo", "honey", "field", "collect", "from", "the"]), max_size=4))


@example("sunflower", 5000, ["goo"])
def test_gather_row_needs_the_pollen_word(field, n, filler):
    """A goo row for a field was matched to a pollen gather row of the same field."""
    text = f"collect {n} {field.replace('_', ' ')} " + " ".join(filler)
    assert not objective_matches_text("gather_" + field, text)


@given(st.sampled_from(FIELDS), st.integers(1, 10**6))
def test_gather_row_matches_its_own_pollen_text(field, n):
    """A pollen gather row still matches its own text."""
    text = f"Gather {n:,} Pollen from the {field.replace('_', ' ').title()} Field"
    assert objective_matches_text("gather_" + field, text)


@given(st.sampled_from(["red", "blue", "white"]), st.integers(1, 1000))
def test_pollen_and_goo_rows_are_not_confused(color, n):
    """A pollen row matched goo text and a goo row matched pollen text."""
    assert not objective_matches_text("pollen_" + color, f"Collect {n} {color} goo")
    assert not objective_matches_text("pollengoo_" + color, f"Collect {n} {color} pollen")
    assert objective_matches_text("pollen_" + color, f"Collect {n} {color} pollen")
    assert objective_matches_text("pollengoo_" + color, f"Collect {n} {color} goo")


@given(st.sampled_from(ITEMS), st.integers(1, 1000), st.sampled_from(["feed", "give"]))
@example("strawberry", 10, "feed")
def test_feed_row_matches_plural_item_text(item, n, verb):
    """A feed row never matched OCR text that pluralised the item (e.g. 'strawberries')."""
    plural = {"blueberry": "blueberries", "strawberry": "strawberries"}.get(item, item.replace("_", " ") + "s")
    text = f"{verb} {n} {plural} to a bee"
    assert objective_matches_text(f"feed_{n}_{item}", text)


words = st.lists(st.sampled_from(["collect", "use", "red", "portal", "honey", "tokens"]), min_size=1, max_size=3)


@given(n=st.integers(min_value=0, max_value=10**9), target=words, other=words)
@example(n=5000, target=["collect"], other=["honey"])
def test_manual_row_with_thousands_commas_matches_its_text(n, target, other):
    """A manual objective typed with commas (5,000) must match a quest row that shows the same number."""
    action = "manual_" + "_".join(target) + f"_{n:,}_" + "_".join(other)
    for number_text in (f"{n:,}", str(n)):
        text = " ".join(target) + f" {number_text} " + " ".join(other)
        assert objective_matches_text(action, text)


@given(n=st.integers(min_value=1, max_value=10**6), resource=st.sampled_from(["pollen", "goo", "petals", "Pollen"]),
       color=st.sampled_from(["strawberry", "blueberry"]))


@example(n=10, resource="pollen", color="strawberry")
def test_berry_token_row_never_matches_a_gather_row(n, resource, color):
    """The collect-berry row must not match the strawberry pollen row that also says collect and strawberry."""
    action = f"fieldtoken_{color}"
    assert not objective_matches_text(action, f"Collect {n} {color.title()} {resource} from the {color.title()} Field")
    assert objective_matches_text(action, f"Collect {n} {color.title()}")


def test_compound_ant_rows_are_not_plain_ant_rows():
    """'Army Ants' contains 'Ants' but is its own mob, so it must not count for the plain ant."""
    for kind in ("Army", "Fire", "Flying", "Giant"):
        text = f"Defeat 10 {kind} Ants"
        assert not objective_matches_text("kill_ant", text)
        assert objective_matches_text(f"kill_{kind.lower()}ant", text)
    assert objective_matches_text("kill_ant", "Defeat 10 Ants")
    assert not objective_matches_text("kill_armyant", "Defeat 10 Ants")


@pytest.mark.parametrize("action, setting", [
    ("gathergoo_rose", "quest_goo"), ("pollengoo_any", "quest_goo"), ("feed_5_treat", "quest_feed_bees"),
    ("vicious_5", "quest_stinger_hunt"),
])
def test_goo_and_feeding_can_be_left_to_the_player(action, setting):
    row = make_quest_objectives("honey bee", "honey bee", [action], ["incomplete"])[0]
    assert objective_allowed(row, {})  # a profile from before these settings
    assert not objective_allowed(row, {setting: False})
    assert is_gather_objective(row, {}) == (setting == "quest_goo")
    assert not is_gather_objective(row, {setting: False})
