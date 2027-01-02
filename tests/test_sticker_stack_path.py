"""The Sticker Stack path only steps back when the glide didn't already land at the stack."""
from pathlib import Path
from types import SimpleNamespace

import pytest

PATH = Path(__file__).resolve().parents[1] / "paths" / "collect" / "sticker_stack.py"
LOOK = ("look", ["add", "sticker"])
STEP_BACK = [("s", 0.3), ("d", "slow")]


@pytest.mark.parametrize("prompt, stopped, expected", [
    ("add a sticker to the sticker stack", False, [LOOK]),
    (False, False, [LOOK] + STEP_BACK),
    (False, True, []),
])
def test_steps_back_only_without_the_prompt(prompt, stopped, expected):
    events = []
    keyboard = SimpleNamespace(
        press=lambda key, duration=0: events.append((key, duration)),
        slowPress=lambda key: events.append((key, "slow")),
        keyDown=lambda key: None,
        keyUp=lambda key: None,
    )

    def sleep(seconds):
        if seconds == 6:
            events.append("landed")

    host = SimpleNamespace(keyboard=keyboard, isBesideE=lambda words: events.append(("look", words)) or prompt)
    # Match NavigationMixin.runPath(), which runs path scripts with separate globals and locals.
    exec(PATH.read_text(encoding="utf-8"), {"sleep": sleep, "is_stopped": lambda: stopped}, {"self": host})

    assert events[events.index("landed") + 1:] == expected
