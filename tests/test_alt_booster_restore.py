from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.controls.sleep import InterruptRequested
from modules.macro import collectibles, events
from modules.submacros import tadAltSync


@pytest.mark.parametrize("scenario, searches, delay", [
    ("missing", 3, 900),
    ("retry", 2, 1800),
    ("cancelled search", 0, 900),
    ("short assignment", 0, 600),
    ("late wake", 1, 1800),
    ("disabled", 0, 900),
    ("manual", 1, None),
    ("cancelled restore", 1, None),
    ("short scan", 0, 600),
    ("short manual scan", 0, None),
    ("short extended scan", 0, 600),
    ("short extended manual scan", 0, None),
    ("short failed scan", 0, 600),
    ("short paused scan", 0, 600),
    ("short extended rolled scan", 0, 600),
    ("short interrupted scan", 0, 600),
])
def test_alt_restore_follows_this_boosters_glitter(monkeypatch, tmp_path, scenario, searches, delay):
    jobs, sent, status = {}, [], {}
    now = 1000

    def thread(target, name=None, args=(), kwargs=None, **_):
        return SimpleNamespace(start=lambda: jobs.update({name: lambda: target(*args, **(kwargs or {}))}))

    monkeypatch.setattr(collectibles.threading, "Thread", thread)
    monkeypatch.setattr(collectibles, "is_stopped", lambda: False)
    monkeypatch.setattr(collectibles, "sleep", lambda _: None)
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(time=lambda: now, sleep=lambda _: None))
    monkeypatch.setattr(collectibles.ocr, "readBlueText", lambda *_: "")
    monkeypatch.setattr(tadAltSync.patternSync, "arm", lambda *_: None)
    monkeypatch.setattr(tadAltSync, "status_path", lambda: str(tmp_path / "status.json"))
    if scenario == "manual":
        monkeypatch.setattr(tadAltSync, "read_status", lambda: status)
    enabled = scenario != "disabled"
    settings = dict(field_booster_glitter_extend_enabled=enabled, glitter_slot=0,
                    tad_alt_sync_enabled=True, tad_alt_1_enabled=True, tad_alt_1_webhook="alt",
                    tad_alt_default_field="rose", tad_alt_glitter_extend_enabled=enabled,
                    tad_alt_boost_duration=600 if scenario.startswith("short") else 900)
    macro = MagicMock(setdat=settings, run=None, collectCooldowns={"blue_booster": 2700})
    macro._fieldBoosterGlitterGeneration = 0
    macro.isBesideE.return_value = "use blue field booster"
    macro._extractAFBBoostedFields.return_value = ["pine tree"]
    inventory = {"missing": [False] * 3, "short failed scan": [False] * 3, "retry": [False, True]}
    macro.useItemInInventory.side_effect = inventory.get(scenario, [True])
    macro.scheduleFieldBoosterGlitterExtension = lambda: collectibles.CollectiblesMixin.scheduleFieldBoosterGlitterExtension(macro)
    macro.useGlitterFromSlot = lambda slot: collectibles.CollectiblesMixin.useGlitterFromSlot(macro, slot)
    sync = macro.tadAltSync = tadAltSync.TadAltSync(settings, use_glitter=macro.useGlitterFromSlot)
    monkeypatch.setattr(sync, "_post_command", lambda url, text: sent.append((now, text)))
    if scenario.endswith("scan"):
        settings["tad_alt_buff_bar_boost"] = "blue"
        macro._extractAFBBoostedFields.return_value = ["bamboo"]
        monkeypatch.setattr(events, "time", collectibles.time)
    else:
        monkeypatch.setattr(sync, "_write_status", lambda *_: True)

    def advance(seconds):
        nonlocal now
        now += seconds
        if now >= 1870 and "field-booster-glitter-extension" in jobs:
            if scenario == "cancelled search":
                macro._fieldBoosterGlitterGeneration += 1
            jobs.pop("field-booster-glitter-extension")()
        if scenario == "late wake" and now == 1912:
            now += 30
        if now >= 2000:
            if scenario == "manual":
                status["1"] = {"manual_at": now}
            if scenario == "cancelled restore":
                sync.cancel()

    monkeypatch.setattr(tadAltSync, "time", SimpleNamespace(time=lambda: now, monotonic=lambda: now, sleep=advance))
    collectibles.CollectiblesMixin.collect(macro, "blue_booster")
    jobs["tad-alt-sync-boost"]()
    if scenario.endswith("manual scan"):
        monkeypatch.setattr(tadAltSync.settingsManager, "loadFields", lambda: {"sunflower": {}})
        assert sync.send_to_field(1, "sunflower") is None
        jobs.pop("tad-alt-sync-send")()
        assert any("Sunflower" in text for _, text in sent)
    started = now
    sent.clear()
    if scenario == "short scan":
        # The timer can fire while the background scan is matching the icon.
        def visible(screen, field):
            if field == "bamboo":
                jobs.pop("tad-alt-sync-restore")()
                return True
            return False

        macro.boostIconVisible.side_effect = visible
        events.EventDetectionMixin.scanBuffBarBoost(macro)
        assert None not in jobs
    else:
        jobs.pop("tad-alt-sync-restore")()
    assert [at - started for at, text in sent if text == "?stop"] == ([] if delay is None else [delay])
    assert macro.useItemInInventory.call_count == searches
    assert sync.current_field is None
    if scenario == "cancelled restore":
        assert now == 2000
    if scenario.endswith("scan"):
        assert any("Rose" in text for _, text in sent) == (delay is not None)

        def scan(*fields):
            macro.boostIconVisible.side_effect = lambda screen, field: field in fields
            events.EventDetectionMixin.scanBuffBarBoost(macro)
            if None in jobs:
                jobs.pop(None)()
            return sync.current_field

        assert scan("bamboo") is None
        if "paused" in scenario:
            # Pausing while the inventory closes keeps the result back until after the 15 minutes are over.
            def use(item):
                nonlocal now
                now = 1901
                assert scan("bamboo") is None
                assert scan("bamboo", "pine tree") == "pine tree"
                sync.current_field = None
                return True

            macro.useItemInInventory.side_effect = use
        if "interrupted" in scenario:
            macro.useItemInInventory.side_effect = InterruptRequested(1)
        if "rolled" in scenario:
            macro.fieldBoost = ("clover", now)  # Auto Field Boost rolled another field while the icon is still up.
            assert scan("bamboo") is None
        if any(word in scenario for word in ("extended", "failed", "paused", "interrupted")):
            sent.clear()
            with pytest.raises(InterruptRequested) if "interrupted" in scenario else nullcontext():
                advance(1870 - now)
            assert macro.useItemInInventory.call_count == (3 if "failed" in scenario else 1)
            assert macro.fieldBoost[0] == ("clover" if "rolled" in scenario else "bamboo")
            assert macro.fieldBoostExtending is None
            now = 1902
            if "failed" in scenario:
                assert scan("bamboo") == "bamboo"
                return
            assert scan("bamboo") is None
            assert not any("Bamboo" in text for _, text in sent)
        if any(word in scenario for word in ("paused", "interrupted", "rolled")):
            return
        if scenario == "short extended scan":
            now = 2769
            assert scan("bamboo") is None
            now = 2770
            assert scan("bamboo") == "bamboo"
            return
        assert scan("bamboo", "pine tree") == "pine tree"
        if scenario == "short scan":
            now = 1900
        else:
            macro.fieldBoost = ("bamboo", now)  # Auto Field Boost can roll the same field again.
        assert scan("bamboo") == "bamboo"


@pytest.mark.parametrize("change", ["generation", "stop"])
def test_superseded_glitter_search_does_not_publish(monkeypatch, change):
    jobs, messages = [], []
    monkeypatch.setattr(collectibles.threading, "Thread", lambda target, **_: SimpleNamespace(start=lambda: jobs.append(target)))
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(time=lambda: 1870, sleep=lambda _: None))
    monkeypatch.setattr(collectibles, "broadcast_to_field_alts", lambda _, text: messages.append(text))
    macro = MagicMock(setdat={"field_booster_glitter_extend_enabled": True, "glitter_slot": 0},
                      fieldBoost=("bamboo", 1000), mainBoost=("bamboo", 1000), run=SimpleNamespace(value=1))
    macro._fieldBoosterGlitterGeneration = 0

    def search(item):
        if change == "generation":
            macro._fieldBoosterGlitterGeneration += 1
        else:
            macro.run.value = 0
        return True

    macro.useItemInInventory.side_effect = search
    macro.useGlitterFromSlot = lambda slot: collectibles.CollectiblesMixin.useGlitterFromSlot(macro, slot)
    extended = collectibles.CollectiblesMixin.scheduleFieldBoosterGlitterExtension(macro)
    jobs.pop()()
    macro.useItemInInventory.assert_called_once_with("glitter")
    assert not extended.is_set()
    assert macro.mainBoost == ("bamboo", 1000)
    assert not messages
    macro.logger.webhook.assert_not_called()


@pytest.mark.parametrize("field", ["clover", "bamboo"])
def test_an_auto_field_boost_roll_does_not_cancel_the_boosters_glitter(monkeypatch, field):
    jobs, messages = [], []
    monkeypatch.setattr(collectibles.threading, "Thread", lambda target, **_: SimpleNamespace(start=lambda: jobs.append(target)))
    monkeypatch.setattr(collectibles, "time", SimpleNamespace(time=lambda: 1870, sleep=lambda _: None))
    monkeypatch.setattr(collectibles, "broadcast_to_field_alts", lambda _, text: messages.append(text))
    macro = MagicMock(setdat={"field_booster_glitter_extend_enabled": True, "glitter_slot": 0},
                      fieldBoost=("bamboo", 1000), mainBoost=("bamboo", 1000), run=SimpleNamespace(value=1))
    macro._fieldBoosterGlitterGeneration = 0
    extended = collectibles.CollectiblesMixin.scheduleFieldBoosterGlitterExtension(macro)
    macro.fieldBoost = (field, 1500)
    jobs.pop()()
    macro.useGlitterFromSlot.assert_called_once()
    assert extended.is_set() and macro.fieldBoostExtending is None
    assert macro.mainBoost == ("bamboo", 1870) and any("bamboo" in text for text in messages)
