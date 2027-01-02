"""The Sticker Stack path only steps back when the glide didn't already land at the stack."""
from pathlib import Path
from types import SimpleNamespace

import pytest

PATH = Path(__file__).resolve().parents[1] / "paths" / "collect" / "sticker_stack.py"


@pytest.mark.parametrize("prompt", ["add a sticker to the sticker stack", False])
def test_steps_back_only_without_the_prompt(prompt):
    events = []
    keyboard = SimpleNamespace(
        press=lambda key, duration=0: events.append((key, duration)),
        slowPress=lambda key: events.append((key, "slow")),
        keyDown=lambda key: None,
        keyUp=lambda key: None,
    )
    host = SimpleNamespace(keyboard=keyboard, isBesideE=lambda words: events.append("look") or prompt)
    # Match NavigationMixin.runPath(), which runs path scripts with separate globals and locals.
    exec(PATH.read_text(encoding="utf-8"), {"sleep": lambda seconds: None}, {"self": host})

    assert events[events.index("look") + 1:] == ([] if prompt else [("s", 0.3), ("d", "slow")])
