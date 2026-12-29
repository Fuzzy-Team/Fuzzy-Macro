import threading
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


@pytest.mark.parametrize("lead, late", [(5, 3), (30, 3), (5, 0)])
def test_the_alts_glitter_goes_on_before_the_boost_ends(lead, late, monkeypatch):
    """Moving the alts takes over 10 seconds, and the wait began after it, so Glitter came after the 15 minutes."""
    from modules.submacros import tadAltSync

    now, used, sent = [1000.0], [], []
    monkeypatch.setattr(tadAltSync, "time", SimpleNamespace(
        time=lambda: now[0], monotonic=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)))
    monkeypatch.setattr(tadAltSync, "threading", SimpleNamespace(
        Lock=threading.Lock, Thread=lambda target, args, **_: SimpleNamespace(start=lambda: target(*args))))
    monkeypatch.setattr(tadAltSync.patternSync, "arm", lambda *args: None)
    monkeypatch.setattr(tadAltSync.TadAltSync, "_post_command", staticmethod(lambda url, text: sent.append((now[0], text))))
    monkeypatch.setattr(tadAltSync.TadAltSync, "_write_status", staticmethod(lambda *args, **kwargs: True))
    monkeypatch.setattr(tadAltSync, "read_status", lambda: {})
    settings = {"tad_alt_sync_enabled": True, "tad_alt_1_enabled": True, "tad_alt_1_webhook": "https://alt",
                "tad_alt_glitter_extend_enabled": True, "tad_alt_glitter_slot": 1, "tad_alt_glitter_lead_seconds": lead,
                "tad_alt_boost_duration": 900, "tad_alt_restart_delay": 10, "tad_alt_default_field": "rose"}
    claimed = now[0]
    now[0] += late  # reading the boosted field
    sync = tadAltSync.TadAltSync(settings, use_glitter=lambda slot: used.append(now[0] - claimed))
    sync.sync_to_boost("pine tree", **({"claimed_at": claimed} if late else {}))
    assert used == [pytest.approx(900 - lead, abs=0.5)]
    back = next(at for at, text in sent if "Rose" in text)
    assert back >= claimed + used[0] + 900  # the extended boost has run out


def test_the_boost_is_counted_from_the_claim(monkeypatch):
    now, sent = [100.0], []
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _: None))
    monkeypatch.setattr(collectibles.ocr, "readBlueText", lambda *_: "")
    monkeypatch.setattr(collectibles, "broadcast_to_field_alts", lambda *_: None)
    monkeypatch.setattr(collectibles, "threading", SimpleNamespace(
        Thread=lambda kwargs, **_: SimpleNamespace(start=lambda: sent.append(kwargs))))
    macro = MagicMock(setdat={}, collectCooldowns={"blue_booster": 2700})
    macro.isBesideE.return_value = "use blue field booster"
    macro._extractAFBBoostedFields.return_value = ["pine tree"]
    collectibles.CollectiblesMixin.collect(macro, "blue_booster")
    assert [kwargs["claimed_at"] for kwargs in sent] == [100.0]
