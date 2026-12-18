from hypothesis import example, given, strategies as st

from modules.reports.item_monitor import ITEM_META, _item_key, _toast_items


def _plural(name):
    if name.endswith("y"):
        return name[:-1] + "ies"
    if name.endswith("x"):
        return name + "es"
    return name + "s"


@given(key=st.sampled_from(sorted(k for k in ITEM_META if k != "Battle Points")), plural=st.booleans(),
       case=st.sampled_from([str.lower, str.upper, str.title, str]), pad=st.sampled_from(["", " "]))


@example(key="Blueberry", plural=True, case=str, pad="")
@example(key="Soft Wax", plural=True, case=str, pad="")
def test_toast_names_map_back_to_their_item(key, plural, case, pad):
    """Toast item names, singular or pluralized (Blueberries, Soft Waxes), resolve to the item they name."""
    name = ITEM_META[key]["display"]
    if plural:
        name = _plural(name)
    assert _item_key(case(name) + pad) == key


@given(st.text(max_size=30))
def test_item_key_never_crashes(text):
    """Any OCR text gives either an item key or None."""
    assert _item_key(text) is None or _item_key(text) in ITEM_META


def test_toast_text_keeps_items_beside_kill_lines():
    """An item toast followed by a kill line was dropped, and only the Battle Points were counted."""
    text = "+15 Blueberries Defeated Mantis! (+5 Battle Points) +2 Soft Waxes"
    assert _toast_items(text) == [("Blueberry", 15), ("Soft Wax", 2)]
    assert _toast_items("Defeated Mantis! (+5 Battle Points)") == []
