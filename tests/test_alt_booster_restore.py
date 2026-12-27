from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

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
    inventory = {"missing": [False] * 3, "retry": [False, True]}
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
    if scenario == "short manual scan":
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
        assert scan("bamboo", "pine tree") == "pine tree"
        if scenario == "short scan":
            now = 1900
        else:
            macro.fieldBoost = ("bamboo", now)  # Auto Field Boost can roll the same field again.
        assert scan("bamboo") == "bamboo"
