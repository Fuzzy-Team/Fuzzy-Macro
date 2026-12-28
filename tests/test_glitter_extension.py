from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.macro import collectibles


@pytest.mark.parametrize("failures, searchTime, searches, said", (
    (1, 2, 2, "Used Glitter"),
    (3, 2, 3, "Could not extend"),
    (3, 9, 2, "Could not extend"),  # a third search would start after the boost has nearly ended
))
def test_a_failed_glitter_search_is_tried_again(failures, searchTime, searches, said, monkeypatch):
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    now = [0]
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(
        time=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)))
    monkeypatch.setattr(collectibles.threading, "Thread",
                        lambda target, **_: SimpleNamespace(start=target))  # run it here
    macro = MagicMock()
    macro.setdat = {"field_booster_glitter_extend_enabled": True}
    macro.run = None
    macro.mainBoost = None
    macro._fieldBoosterGlitterGeneration = 0
    results = [RuntimeError("Glitter was not found")] * failures + [None]

    def search(slot):
        now[0] += searchTime
        result = results.pop(0)
        if result:
            raise result

    macro.useGlitterFromSlot.side_effect = search
    collectibles.CollectiblesMixin.scheduleFieldBoosterGlitterExtension(macro)
    assert macro.useGlitterFromSlot.call_count == searches
    assert said in macro.logger.webhook.call_args.args[1]
