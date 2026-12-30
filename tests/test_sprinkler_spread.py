from types import SimpleNamespace

import pytest

from modules.macro import gather


@pytest.mark.parametrize("settings, spots", [((), 4), ((True, 0), 4), ((True, "10"), 4), ((False, 10), 0)])
def test_each_field_decides_whether_its_sprinklers_spread(monkeypatch, settings, spots):
    monkeypatch.setattr(gather, "is_stopped", lambda: False)
    monkeypatch.setattr(gather.time, "sleep", lambda _seconds: None)
    spread = []

    class Macro(gather.GatherMixin):
        setdat = {"sprinkler_slot": 1, "sprinkler_type": "Diamond"}
        keyboard = SimpleNamespace(press=lambda _key: None)

        def blueTextImageSearch(self, _name):
            return False

        def jumpAndPlaceSprinklers(self, _slot, _seconds):
            return True

        def placeSprinklersSpread(self, _slot, places, _start):
            spread.extend(places)
            return True

    assert Macro().placeSprinkler((1000, 1000), (0, 0), (0, 0), *settings)
    assert len(spread) == spots
