from hypothesis import given, example, strategies as st

from modules.macro.badges import BADGE_TIERS, BadgeMixin


class _Badge(BadgeMixin):
    def convertCyrillic(self, text):
        return text


@given(st.sampled_from(BADGE_TIERS), st.sampled_from(BADGE_TIERS))
@example("ace", "grandmaster")
def test_tier_comes_from_the_row_title_not_the_next_row(title_tier, next_tier):
    """The next badge row's tier word in the OCR text overrode the current badge's tier."""
    title = f"pine tree {title_tier} badge"
    body = f"{title} 12/50 {next_tier} badge"
    status, tier = _Badge()._parseBadgeStatus(body, title)
    assert tier == title_tier


@given(st.text(max_size=40))
def test_complete_text_is_claimable_whatever_the_title(text):
    """Any section reading 'complete' is claimable, and parsing never crashes."""
    status, _ = _Badge()._parseBadgeStatus(text + " complete!", "title")
    assert status == "claimable"
