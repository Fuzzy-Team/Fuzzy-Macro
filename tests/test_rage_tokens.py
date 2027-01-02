from unittest.mock import MagicMock

import pytest

from modules.macro import collectibles, rage_tokens
from modules.misc import ai_gather_common as agc

RAGE, DUPED, LINK = (next(key for key, name in agc.LABELS_TOKENS.items() if name == label)
                     for label in ("Rage Token", "Duped Rage Token", "Token Link"))


def token(right, ahead, class_id=RAGE):
    return (right, ahead, right, ahead), class_id, 0.9


@pytest.fixture
def hunter(monkeypatch):
    """A hunter whose frames show the listed tokens, at their (right, ahead) tiles from the player."""
    seen, walks, waits = [], [], []
    monkeypatch.setattr(agc, "scan_token_frame", lambda *_a: (object(), list(seen), None))
    monkeypatch.setattr(agc, "model_point_to_capture", lambda _runtime, x, y: (x, y))
    monkeypatch.setattr(agc, "relative_distance", lambda x, y, _homography: (x, y))
    monkeypatch.setattr(agc, "interruptible_movement",
                        lambda _keyboard, tx, ty, *_a, **_k: walks.append((tx, ty)) or (tx, ty, False))
    monkeypatch.setattr(rage_tokens, "sleep", waits.append)
    result = object.__new__(rage_tokens.RageTokenHunter)
    result.runtime, result.keyboard, result.x, result.y, result.home = {"homography": None}, None, 0.0, 0.0, None
    result.seen, result.walks, result.waits = seen, walks, waits
    return result


def test_walks_to_the_nearest_rage_token_and_then_back(hunter):
    hunter.seen[:] = [token(4, 4), token(1, 2), token(0, 1, LINK)]
    assert hunter.step()
    hunter.seen.clear()
    assert hunter.step()
    assert not hunter.step()
    assert hunter.walks == [(1, 2), (-1, -2)]
    assert (hunter.x, hunter.y, hunter.waits) == (0, 0, [])


def test_never_leaves_the_area_around_the_fighting_spot(hunter):
    # each is a short walk from where the player is, but the last three add up to too far
    hunter.seen[:] = [token(0, -2), token(rage_tokens.SIDE + 1, 0)]
    assert not hunter.step()
    for _ in range(6):
        hunter.seen[:] = [token(2.5, 3)]
        hunter.step()
        assert abs(hunter.x) <= rage_tokens.SIDE and -rage_tokens.BEHIND <= hunter.y <= rage_tokens.AHEAD


def test_stays_under_a_duplicated_token(hunter):
    hunter.seen[:] = [token(1, 1, DUPED)]
    hunter.step()
    assert hunter.waits == [rage_tokens.DUPED_WAIT]


@pytest.mark.parametrize("seen, correction", [
    ((-3.0, 9.0), [(-1.0, 0.0)]),     # drifted right: the sprinkler looks further left
    ((-2.0, 9.1), []),                # close enough
    ((8.0, 9.0), []),                 # too far off to be the same sprinkler
    (None, []),
])
def test_lines_the_sprinkler_up_again_after_walking_back(monkeypatch, hunter, seen, correction):
    monkeypatch.setattr(agc, "find_sprinkler", lambda *_a, **_k: seen)
    hunter.home, hunter.x = (-2.0, 9.0), 2.0
    hunter.step()
    assert hunter.walks == [(-2.0, -0.0)] + correction
    assert hunter.x == 0


def test_missing_models_are_not_downloaded(monkeypatch, tmp_path):
    monkeypatch.setattr(agc, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(agc, "initialise_token_runtime", MagicMock(side_effect=AssertionError))
    with pytest.raises(FileNotFoundError):
        rage_tokens.RageTokenHunter(None, None)


def challenge(monkeypatch, rows, hunter_class, setdat=None):
    """One Ant Challenge whose score popup shows on the third look."""
    monkeypatch.setattr(collectibles.time, "sleep", lambda _: None)
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "mouse", MagicMock())
    monkeypatch.setattr(collectibles, "RageTokenHunter", hunter_class)
    macro = MagicMock(setdat=setdat or {}, beesRestingAfterDeath=False)
    for name in ("_rageTokenHunter", "_rageTokensFailed", "_closeRageTokenHunter"):
        setattr(macro, name, getattr(collectibles.CollectiblesMixin, name).__get__(macro))
    macro.getTextBesideE.return_value = ""
    macro.pendingQuestObjectives.return_value = rows
    macro.checkPauseAndWait.return_value = False
    macro.blueTextImageSearch.return_value = False
    macro.keepOldCheck.side_effect = [None, None, (1, 1)]
    assert collectibles.CollectiblesMixin.antChallenge(macro) is True
    collectibles.mouse.mouseUp.assert_called()
    return macro


def warnings(macro):
    return [call.args[1] for call in macro.logger.webhook.call_args_list if "Rage Tokens" in call.args[1]]


@pytest.mark.parametrize("rows, setdat", [
    ([], None),
    ([{"action": "token_inspire"}], None),
    ([{"action": "token_rage"}], {"quest_objective_token_rage_field": "rose"}),
])
def test_a_challenge_no_rage_quest_asked_for_is_left_alone(monkeypatch, rows, setdat):
    hunter_class = MagicMock()
    macro = challenge(monkeypatch, rows, hunter_class, setdat)
    hunter_class.assert_not_called()
    macro.configureAIGatherCamera.assert_not_called()


def test_hunts_through_a_rage_quest_challenge_and_closes_after(monkeypatch):
    hunter_class = MagicMock()
    macro = challenge(monkeypatch, [{"action": "token_rage"}], hunter_class)
    macro.configureAIGatherCamera.assert_called_once()
    assert hunter_class.return_value.step.call_count == 2
    hunter_class.return_value.close.assert_called_once()


@pytest.mark.parametrize("broken", ["load", "step"])
def test_a_broken_model_is_reported_once_and_the_challenge_goes_on(monkeypatch, broken):
    hunter_class = MagicMock()
    failing = hunter_class if broken == "load" else hunter_class.return_value.step
    failing.side_effect = RuntimeError("no model")
    macro = challenge(monkeypatch, [{"action": "token_rage"}], hunter_class)
    assert len(warnings(macro)) == 1
