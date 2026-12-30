from pathlib import Path
from types import SimpleNamespace
import zlib

from hypothesis import example, given, strategies as st
import numpy as np
from PIL import Image
import pytest

from modules.submacros import memoryMatch
from modules.submacros.memoryMatch import MemoryMatch

REWARDS = ["ticket", "honey", "royal jelly", "moon charm", None]


def _board(buckets):
    game = object.__new__(MemoryMatch)
    game.faces = {index: np.full((6, 10, 3), 20 * i) for i, indices in enumerate(buckets) for index in indices}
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
def test_known_pair_is_two_unclaimed_enabled_tiles_with_one_face(board, preferred, disabled, claimed, any_reward):
    """A known pair never uses a claimed tile or a disabled reward, and with a priority list the others only count once any reward does."""
    buckets, rewards = board
    pair = _board(buckets)._find_known_pair(rewards, preferred, disabled, claimed, any_reward=any_reward)

    def ok(a, b):
        found = {rewards[a], rewards[b]}
        return not found & disabled and (any_reward or not preferred or found & preferred or found == {None})

    eligible = [{a, b} for indices in buckets for a in indices for b in indices if a != b and not {a, b} & claimed and ok(a, b)]
    assert set(pair) in eligible if eligible else pair is None


@pytest.mark.parametrize("text,seen", [("Winner! You got Honey", True), ("Better luck next time", True), ("+5 Honey", False)])
def test_the_result_message_is_read_from_the_roblox_window(monkeypatch, text, seen):
    game = _board([])
    game.robloxWindow = object()
    monkeypatch.setattr(memoryMatch, "readBlueText", lambda window: text if window is game.robloxWindow else "")
    assert game._winnings_visible() is seen


class Board:
    """A Memory Match board that opens, closes and ignores clicks at the times measured on videos of the game."""
    FLIP, HOLD = 0.13, 0.64

    def __init__(self, tiles, chances, look=0.02, lost=()):
        self.tiles, self.left, self.look, self.lost = tiles, chances, look, set(lost)
        self.now, self.clicks, self.wasted, self.paused = 0.0, 0, [], 0.0
        self.matched, self.turn, self.closes, self.won, self.opened = {}, {}, None, [], []

    def tick(self, seconds):
        self.now += seconds
        if self.closes is not None and self.now >= self.closes:
            self.turn, self.closes = {}, None

    def click(self, i):
        self.clicks += 1
        if self.clicks in self.lost:
            return
        if not self.left or i in self.matched or i in self.turn or len(self.turn) == 2:
            self.wasted.append(i)
            return
        self.turn[i] = self.now
        self.opened.append(i)
        if len(self.turn) == 2:
            self.left -= 1
            a, b = self.turn
            if self.tiles[a] == self.tiles[b]:
                self.won.append(self.tiles[a])
                self.matched.update(dict.fromkeys(self.turn, self.now))
                self.turn = {}
            else:
                self.closes = self.now + self.HOLD

    def capture(self, i):
        self.tick(self.look)
        image = np.full((30, 50, 3), (177, 128, 62), np.uint8)
        if i in self.matched or i in self.turn:
            face = np.random.default_rng(zlib.crc32(self.tiles[i].encode())).integers(0, 255, (3, 5, 3), np.uint8)
            shown = 1.0 if i in self.matched else min((self.now - self.turn[i]) / self.FLIP, 1.0)
            face = np.kron(face, np.ones((10, 10, 1), np.uint8))
            if i in self.matched and self.now - self.matched[i] < 0.7:  # enlarged for a moment
                face = np.asarray(Image.fromarray(face[5:25, 8:42]).resize((50, 30)))
            image[:, :int(50 * shown)] = face[:, :int(50 * shown)]
        return Image.fromarray(image)


def play(monkeypatch, tiles, chances, preferred=(), disabled=(), unread=False, pause=None, **timing):
    """Play a whole board whose tiles are laid out in the given order. Returns the board."""
    board = Board(tiles, chances, **timing)
    game = object.__new__(MemoryMatch)
    game.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1000, mh=1000)
    monkeypatch.setattr(memoryMatch, "time", SimpleNamespace(sleep=board.tick, time=lambda: board.now))
    monkeypatch.setattr(memoryMatch, "mouse", SimpleNamespace(moveTo=lambda *args: None))

    def wait_while_paused():
        if pause and board.clicks >= pause and not board.paused:
            board.paused = 5.0
            board.tick(board.paused)
        return False

    monkeypatch.setattr(memoryMatch, "is_stopped", lambda: False)
    monkeypatch.setattr(memoryMatch, "wait_while_paused", wait_while_paused)
    monkeypatch.setattr(memoryMatch, "paused_seconds", lambda: board.paused)
    kind = "extreme" if len(tiles) == 20 else "normal"
    coords, _, (offset_x, offset_y) = game._get_grid_configuration(kind)
    index = {(x - offset_x, y - offset_y): i for i, (x, y) in enumerate(coords)}
    faces = {}

    def capture(x, y):
        image = board.capture(index[x, y])
        faces[image.tobytes()] = tiles[index[x, y]]
        return image

    game._click_tile = lambda x, y: (board.tick(0.5), board.click(index[x, y]))
    game._capture_tile = capture
    game._classify_reward = lambda image: faces[image.tobytes()]
    game._get_reward_templates = lambda mm_type: dict.fromkeys(tiles)
    game._read_chances = lambda *args: None if unread else board.left
    game._winnings_visible = game._wait_for_winnings_text = lambda: not board.left
    game._check_game_active = lambda: bool(board.left)
    game._board_confirmed_closed = lambda: not board.left
    assert game.solveMemoryMatch(kind, list(preferred), list(disabled)) is (not board.left)
    return board


@pytest.mark.parametrize("look", [0.005, 0.03, 0.06, 0.1])
def test_mismatched_tiles_are_read_before_they_close(monkeypatch, look):
    """They close after about 0.65 seconds. Read too late, two of them counted as a pair and wasted a chance."""
    tiles = ["a", "b", "c", "d", "e", "f", "g", "h", "h", "g", "f", "e", "d", "c", "b", "a"]
    board = play(monkeypatch, tiles, 6, look=look)
    assert board.opened == [0, 1, 2, 3, 4, 5, 6, 7, 8, 7, 9, 6]
    assert board.won == ["h", "g"]


@pytest.mark.parametrize("lost", range(1, 11))
def test_a_lost_click_is_made_again(monkeypatch, lost):
    assert play(monkeypatch, SKIPPED, 5, lost=[lost]).won == ["honey", "ticket"]


@pytest.mark.parametrize("lost", [[3, 4], [4, 5], [3, 4, 5, 6], [2, 3, 5, 6]])
def test_a_tile_that_never_opens_costs_no_chance(monkeypatch, lost):
    board = play(monkeypatch, SKIPPED, 5, lost=lost)
    assert not board.left and not board.wasted


def test_the_board_is_left_when_no_click_arrives(monkeypatch):
    assert play(monkeypatch, SKIPPED, 5, lost=range(100)).clicks == 6


@pytest.mark.parametrize("pause", range(1, 11))
def test_a_pause_after_a_click_does_not_start_another_turn(monkeypatch, pause):
    """Both tiles close during the pause. Clicking the second one again made it the first of the next turn."""
    board = play(monkeypatch, SKIPPED, 5, pause=pause)
    assert not board.left and not board.wasted
    assert "honey" in board.won or "ticket" in board.won


def test_an_enlarged_tile_still_counts_as_claimed(monkeypatch):
    # the third honey must not be paired with one that was won already
    board = play(monkeypatch, ["honey", "a", "honey", "b", "honey", "c", "honey", "a", "b", "c", "d", "d", "e", "e", "f", "f"], 6)
    assert not board.wasted
    assert board.won[:2] == ["honey", "honey"]


def _drawn(name, size=38):
    """A reward's icon on an open tile, as large as the game draws it."""
    icon = Image.open(f"images/memorymatch/{name}.webp").convert("RGBA").resize((size, size), Image.LANCZOS)
    tile = Image.new("RGB", (80, 80), (143, 98, 55))
    tile.paste(icon, (40 - size // 2, 40 - size // 2), icon)
    return tile.crop((10, 20, 60, 50))


@pytest.mark.parametrize("kind", ["normal", "mega", "extreme", "winter"])
@pytest.mark.parametrize("size", [38, 48])
def test_different_rewards_are_never_a_pair(kind, size):
    """Star and Royal Jelly, Treats and Star Treat, the eggs and the extracts looked the same without their colours."""
    game = object.__new__(MemoryMatch)
    names = sorted(path.stem for path in Path("images/memorymatch", kind).glob("*.webp"))
    faces = {name: game._face(_drawn(f"{kind}/{name}", size)) for name in names}
    assert [(a, b) for a in names for b in names if a < b and game._is_same_face(faces[a], faces[b])] == []
    assert not any(game._is_face_down(_drawn(f"{kind}/{name}", size)) for name in names)


# the honey pair is known after two chances
SKIPPED = ["honey", "oil", "honey", "glue", "ticket", "wax", "ticket", "wax", "a", "a", "b", "b", "oil", "glue", "c", "c"]


@pytest.mark.parametrize("unread", [False, True])
def test_the_last_chance_takes_a_pair_that_was_skipped(monkeypatch, unread):
    assert play(monkeypatch, SKIPPED, 3, ["star jelly", "ticket"], unread=unread).won == ["honey"]


def test_the_last_chance_still_looks_for_the_mate_of_a_preferred_tile(monkeypatch):
    # the next new tile is the ticket's mate
    tiles = ["honey", "ticket", "honey", "glue", "ticket"] + SKIPPED[5:6] + ["honey"] + SKIPPED[7:]
    assert play(monkeypatch, tiles, 3, ["ticket"]).won == ["ticket"]


def test_the_last_chance_never_takes_a_disabled_pair(monkeypatch):
    assert play(monkeypatch, SKIPPED, 3, ["star jelly"], ["honey"]).won == []


def test_a_skipped_pair_waits_for_the_last_chance(monkeypatch):
    # the tickets are only found because the honey was left for later
    assert play(monkeypatch, SKIPPED, 5, ["ticket"]).won == ["ticket", "honey"]


@given(st.sampled_from([8, 10]).flatmap(lambda pairs: st.tuples(
    st.permutations([str(i // 4 if i < 4 else i // 2) for i in range(2 * pairs)]), st.integers(3, 8))),
    st.sets(st.integers(0, 9).map(str)), st.sets(st.integers(0, 9).map(str)), st.booleans())
def test_a_board_ends_without_a_wasted_click(layout, preferred, disabled, unread):
    tiles, chances = layout
    with pytest.MonkeyPatch.context() as monkeypatch:
        board = play(monkeypatch, tiles, max(chances, 5) if len(tiles) == 20 else chances, preferred, disabled, unread)
    assert not board.wasted
