"""What the Vicious Bee search reads and logs on its way through."""
from types import SimpleNamespace

import pytest

from modules.macro import shift_lock, vicious


@pytest.mark.parametrize("text, found", [("fire yourself from the cannon", True), ("claim hive", False)])
def test_the_cannon_is_checked_by_its_prompt_alone(text, found):
    macro = vicious.ViciousMixin()
    steps = []
    macro.isBesideE = lambda words: any(word in text for word in words)
    macro.disableShiftLock = lambda: steps.append("recover")
    macro.viciousResetCamera = lambda: None
    macro.reset = lambda **kwargs: False

    assert macro.viciousRecoverCannon() is found
    assert steps == ([] if found else ["recover"])


@pytest.mark.parametrize("detection, warned", [(None, True), ({"state": False}, False)])
def test_a_shift_lock_button_that_cannot_be_found_is_logged(monkeypatch, detection, warned):
    warnings = []
    monkeypatch.setattr(shift_lock.terminal, "warn", warnings.append)
    macro = shift_lock.ShiftLockMixin()
    macro._detect_shift_lock_state_with_retries = lambda: detection
    macro.keyboard = SimpleNamespace(press=lambda key: pytest.fail("nothing to turn off"))

    macro.ensure_shift_lock_off(reason="Stinger Hunt cleanup")

    assert bool(warnings) is warned
    assert not warned or "Stinger Hunt cleanup" in warnings[0]
