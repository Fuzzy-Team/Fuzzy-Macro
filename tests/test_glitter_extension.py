from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.macro import collectibles


@pytest.mark.parametrize("failures, searches, said", (
    (1, 2, "Used Glitter"),
    (3, 3, "Could not extend"),
))
def test_a_failed_glitter_search_is_tried_again(failures, searches, said, monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "time", MagicMock())
    monkeypatch.setattr(collectibles.threading, "Thread",
                        lambda target, **_: SimpleNamespace(start=target))  # run it here
    macro = MagicMock()
    macro.setdat = {"field_booster_glitter_extend_enabled": True}
    macro.run = None
    macro.mainBoost = None
    macro._fieldBoosterGlitterGeneration = 0
    macro.useGlitterFromSlot.side_effect = [RuntimeError("Glitter was not found")] * failures + [None]
    collectibles.CollectiblesMixin.scheduleFieldBoosterGlitterExtension(macro)
    assert macro.useGlitterFromSlot.call_count == searches
    assert said in macro.logger.webhook.call_args.args[1]
