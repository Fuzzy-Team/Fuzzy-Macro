"""Finish Before Other Tasks: automatic tasks wait for the current gather or convert."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.controls.sleep import INTERRUPT_NONE, INTERRUPT_STICKER_SPROUT
from modules.macro import gather, sprouts
from test_hotbar import _gatherHost
from test_macro_loop_skip import _booster_settings, _run_one_boost_pass


def _gatherWithMondoDue(monkeypatch, setting, infinite=False, stopWhen=None):
    """Gather in a one minute field while Mondo is up. Returns the host and the patterns run."""
    host = _gatherHost(monkeypatch, [])
    host.stumpTapDue.return_value = False
    host.stingerHuntDue.return_value = False
    host.tapGatherFactor.return_value = 1
    host.getBackpack.return_value = 0
    host.blueTextImageSearch = lambda name: False
    host.isBalloonEveryDue.return_value = False
    host.setdat.update(mondo_buff=True, mondo_buff_interrupt_gathering=True, finish_before_tasks=setting)
    host.fieldSettings["pine tree"]["infinite_gather"] = infinite
    host.hasMondoRespawned.return_value = True
    patterns = []
    monkeypatch.setattr(gather.GatherSession, "elapsed", lambda self: 25 * len(patterns))
    monkeypatch.setattr(gather.GatherSession, "run_cycle", lambda self, *a, **k: patterns.append(1) or "e_lol")
    gather.GatherMixin.gather(host, "pine tree", {"skip_travel": True}, stopWhen=stopWhen)
    return host, len(patterns)


@pytest.mark.parametrize("setting, infinite, interrupted", [
    (False, False, True),
    (True, False, False),
    (True, True, True),  # an infinite gather is never done
], ids=["off", "on", "on-infinite"])
def test_mondo_waits_for_the_gather(monkeypatch, setting, infinite, interrupted):
    host, patterns = _gatherWithMondoDue(monkeypatch, setting, infinite)
    assert host.collectMondoBuff.called is interrupted
    assert patterns == (1 if interrupted else 3)  # held, it runs to the field's time limit


def test_a_held_cooldown_gather_keeps_the_field_time_limit(monkeypatch):
    host, patterns = _gatherWithMondoDue(monkeypatch, True, stopWhen=lambda: False)
    assert patterns == 3
    assert not host.collectMondoBuff.called


@pytest.mark.parametrize("setting, status, neverEnds, waits", [
    (False, "converting", False, False),
    (True, "converting", False, True),
    (True, "gather_pine_tree", False, True),
    (True, "gather_pine_tree", True, False),
    (True, "travelling_field", False, False),
])
def test_sticker_sprout_announcement(setting, status, neverEnds, waits):
    host = MagicMock()
    host.setdat = {"finish_before_tasks": setting}
    host.status = SimpleNamespace(value=status)
    host.skipTask = SimpleNamespace(value=INTERRUPT_NONE)
    host.gatherNeverEnds = neverEnds
    host.stickerSproutInterruptRequested = host.stickerSproutWaiting = False
    host.stickerSproutLastAnnounced = 0
    host.taskHeld.return_value = False

    sprouts.SproutMixin.detectStickerSproutAnnouncement(host, "sticker sprout", 1000.0)

    assert host.stickerSproutWaiting is waits
    assert host.skipTask.value == (INTERRUPT_NONE if waits else INTERRUPT_STICKER_SPROUT)


def test_a_waiting_sticker_sprout_is_collected_after_the_task(monkeypatch):
    def gathered(macro, field, skip_task, clock, calls):
        macro.collectStickerSprout = lambda: calls.append(("sprout",))
        macro.stickerSproutWaiting = True
        macro.setdat["gather_boosted"] = False  # one gather is enough
        clock[0] += 600.0
        return True

    calls, _, _ = _run_one_boost_pass(monkeypatch, _booster_settings(), {
        "collect": lambda *args: "rose", "gather": gathered})

    names = [entry[0] for entry in calls]
    assert names.count("sprout") == 1
    assert names.index("sprout") > names.index("gather")
