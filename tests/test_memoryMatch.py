import pytest
from hypothesis import example, given, strategies as st

from modules.submacros import memoryMatch
from modules.submacros.memoryMatch import MemoryMatch

REWARDS = ["ticket", "honey", "royal jelly", "moon charm", None]


def _board(buckets):
    game = object.__new__(MemoryMatch)
    game.seen_buckets = [(i, list(indices)) for i, indices in enumerate(buckets)]
    return game


@st.composite
def boards(draw):
    count = draw(st.integers(min_value=2, max_value=12))
    order = draw(st.permutations(range(count)))
    cuts = sorted(draw(st.sets(st.integers(min_value=1, max_value=count - 1), max_size=4)))
    buckets, last = [], 0
    for cut in cuts + [count]:
        buckets.append(order[last:cut])
        last = cut
    rewards = [draw(st.sampled_from(REWARDS)) for _ in range(count)]
    return buckets, rewards


names = st.sets(st.sampled_from([r for r in REWARDS if r]))


@given(boards(), names, names, st.sets(st.integers(0, 11)), st.booleans())
@example(([[0, 1]], ["ticket", "ticket"]), set(), {"ticket"}, set(), True)
@example(([[0, 1]], ["honey", "honey"]), set(), set(), set(), True)
def test_known_pair_is_two_unclaimed_enabled_tiles_of_one_bucket(board, preferred, disabled, claimed, any_reward):
    """A known pair never uses a claimed tile or a disabled reward, and non-preferred pairs only count once every tile is flipped."""
    buckets, rewards = board
    game = _board(buckets)
    pair = game._find_known_pair(rewards, preferred, disabled, claimed, any_reward=any_reward)

    def ok(i):
        reward = rewards[i]
        if i in claimed or (reward in disabled):
            return False
        return any_reward or reward in preferred

    eligible = [[i for i in indices if ok(i)] for indices in buckets]
    if any(len(e) >= 2 for e in eligible):
        assert pair is not None
        a, b = pair
        assert a != b and ok(a) and ok(b)
        assert any(a in indices and b in indices for indices in buckets)
    else:
        assert pair is None


@pytest.mark.parametrize("text,seen", [("Winner! You got Honey", True), ("Better luck next time", True), ("+5 Honey", False)])
def test_the_result_message_is_read_from_the_roblox_window(monkeypatch, text, seen):
    game = _board([])
    game.robloxWindow = object()
    monkeypatch.setattr(memoryMatch, "readBlueText", lambda window: text if window is game.robloxWindow else "")
    assert game._winnings_visible() is seen
