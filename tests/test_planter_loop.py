'''Runs the real auto planter pass over simulated hours, with a fake game'''
import datetime
import json
import time as real_time
from types import SimpleNamespace

import pytest

import modules.macro_loop as macro_loop
from modules.macro import planter_bonus_loot, planter_plan
from modules.misc import planter_clock, settingsManager
from test_macro_loop_skip import _make_stub_macro, _StopAfterPasses

HOUR = 3600
STEP = 10 * 60


def _clock(now):
    '''The time module, but the time is the simulated one'''
    fake = SimpleNamespace(**{name: getattr(real_time, name) for name in dir(real_time) if not name.startswith("_")})
    fake.time = lambda: now[0]
    fake.sleep = lambda _seconds: None
    return fake


@pytest.mark.parametrize("schedule", ["default", "clock"])
def test_a_bonus_planter_in_a_set_time_slot_grows_in_full(monkeypatch, tmp_path, schedule):
    now = [real_time.mktime((2026, 6, 10, 9, 0, 0, 0, 0, -1))]
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 2,
        "auto_max_planters": 1, "auto_planter_candy": True, "auto_planter_paper": True,
        "auto_field_stump": True, "auto_field_sunflower": True, "auto_field_dandelion": True,
        "auto_priority_0_nectar": "motivating", "auto_priority_0_min": 90,
        "auto_planters_collect_auto": False, "auto_planters_collect_full": True,
        "planter_slot1_schedule": schedule, "planter_slot1_times": "12:00",
        "planter_bonus_loot": False,
    }
    placed, harvested = [], []
    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            now[0] += STEP
        # once the normal planter is in, a bonus drop comes off cooldown
        if placed:
            game.macro.setdat["planter_bonus_loot"] = True
        if passes[0] > 12 * HOUR / STEP:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module
    fake = macro_module.macro
    game = SimpleNamespace(macro=None)

    def start(self):
        game.macro = self
        self.buffDetector = SimpleNamespace(
            nectars=list(planter_plan.nectarNames), screenshotBuffArea=lambda: None,
            getNectar=lambda *_args: 0.0, getNectars=lambda: [0.0] * 5)

    for name, method in {
        "start": start,
        "placePlanter": lambda self, planter, field, *_args: placed.append((now[0], planter, field)) or True,
        "collectPlanter": lambda self, planter, field: harvested.append((now[0], planter, field)) or True,
        "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(fake, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    for module in (macro_loop, planter_clock, planter_plan, planter_bonus_loot):
        monkeypatch.setattr(module, "time", _clock(now))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # on_pass raised it to end the loop after 12 simulated hours

    state = planter_bonus_loot.loadState()
    summary = [(datetime.datetime.fromtimestamp(when).strftime("%H:%M"), planter, field) for when, planter, field in placed]
    assert len(placed) <= 4, summary
    assert len(harvested) >= 2
    assert any(key.startswith("candy_glue") for key in state), (summary, state)


def test_a_short_planter_file_does_not_stop_a_protect_nectar_slot(monkeypatch, tmp_path):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
        "cycle1_2_planter": "paper", "cycle1_2_field": "dandelion", "planter_slot2_rule": "nectar",
    }
    # no harvest times: the planter task pads them in memory, but the file stays short until something changes
    (tmp_path / "manualplanters.txt").write_text("{'planters': ['', '', ''], 'fields': ['', '', '']}")
    placed = []
    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(nectars=list(planter_plan.nectarNames), getNectars=lambda: [0.0] * 5)

    for name, method in {
        "start": start,
        "placePlanterInCycle": lambda self, slot, *_args: placed.append(slot),
        "collectPlanter": lambda self, *_args: True,
        "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(macro_module.macro, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # on_pass raised it to end the loop after one pass

    assert 1 in placed


def test_a_slot_schedule_leaves_the_other_auto_slots_alone(monkeypatch, tmp_path):
    now = [real_time.mktime((2026, 6, 10, 9, 0, 0, 0, 0, -1))]
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 2,
        "auto_max_planters": 3, "auto_planter_candy": True, "auto_planter_paper": True, "auto_planter_plastic": True,
        "auto_field_stump": True, "auto_field_sunflower": True, "auto_field_dandelion": True,
        "auto_priority_0_nectar": "motivating", "auto_priority_0_min": 90,
        "auto_priority_1_nectar": "satisfying", "auto_priority_1_min": 90,
        "auto_priority_2_nectar": "comforting", "auto_priority_2_min": 90,
        "auto_planters_collect_auto": False, "auto_planters_collect_full": False,
        "auto_planters_collect_every": 1,
        "planter_slot1_schedule": "timer", "planter_slot1_hours": 0.5,
    }
    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(
            nectars=list(planter_plan.nectarNames), screenshotBuffArea=lambda: None,
            getNectar=lambda *_args: 0.0, getNectars=lambda: [0.0] * 5)

    for name, method in {
        "start": start, "placePlanter": lambda self, *_args: True,
        "directPath": lambda self, *_args: False,
        "collectPlanter": lambda self, *_args: True, "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(macro_module.macro, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    for module in (macro_loop, planter_clock, planter_plan, planter_bonus_loot):
        monkeypatch.setattr(module, "time", _clock(now))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)
    reads = []
    load = planter_clock._load
    monkeypatch.setattr(planter_clock, "_load", lambda: reads.append(1) or load())

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # on_pass raised it to end the loop after one pass

    saved = json.loads((tmp_path / "auto_planters.json").read_text())["planters"]
    assert [planter["harvest_time"] - now[0] for planter in saved] == [HOUR / 2, HOUR, HOUR]
    assert [planter["scheduled"] for planter in saved] == [True, False, False]
    # not once for every option the plan compares
    assert len(reads) < 50


@pytest.mark.parametrize("threshold, places", [(0, False), (70, True)])
def test_a_failed_nectar_reading_never_places_at_threshold_zero(monkeypatch, tmp_path, threshold, places):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
        "cycle1_2_planter": "paper", "cycle1_2_field": "dandelion", "planter_slot2_rule": "nectar",
        "planter_rule_nectar": threshold,
    }
    placed, passes = [], [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    def getNectars():
        raise OSError("no buff bar")

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(nectars=list(planter_plan.nectarNames), getNectars=getNectars)

    for name, method in {
        "start": start, "placePlanterInCycle": lambda self, slot, *_args: placed.append(slot),
        "collectPlanter": lambda self, *_args: True, "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(macro_module.macro, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # on_pass raised it to end the loop after one pass

    assert (1 in placed) == places


def test_a_waiting_nectar_slot_does_not_read_the_buff_bar_every_pass(monkeypatch, tmp_path):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
        "cycle1_2_planter": "paper", "cycle1_2_field": "dandelion", "planter_slot2_rule": "nectar",
    }
    reads, passes = [], [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 10:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(
            nectars=list(planter_plan.nectarNames), getNectars=lambda: reads.append(1) or [90.0] * 5)

    for name, method in {
        "start": start, "placePlanterInCycle": lambda self, *_args: None,
        "collectPlanter": lambda self, *_args: True, "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(macro_module.macro, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # on_pass raised it to end the loop after ten passes

    # one for the slot, one for the forecast after the planters pass
    assert len(reads) <= 2


def test_a_protect_nectar_slot_reads_again_after_its_harvest(monkeypatch, tmp_path):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
        "cycle1_2_planter": "paper", "cycle1_2_field": "dandelion", "planter_slot2_rule": "nectar",
    }
    (tmp_path / "manualplanters.txt").write_text(str({
        "cycles": [1, 1, 1], "planters": ["", "paper", ""], "fields": ["", "dandelion", ""],
        "harvestTimes": [0, 1, 0], "gatherFields": ["", "", ""], "nectarEst": [0, 0, 0]}))
    harvested, placed, passes = [], [], [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(
            nectars=list(planter_plan.nectarNames), getNectars=lambda: [90.0 if harvested else 10.0] * 5)

    for name, method in {
        "start": start, "placePlanterInCycle": lambda self, slot, *_args: placed.append(slot),
        "collectPlanter": lambda self, *_args: harvested.append(1) or True, "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(macro_module.macro, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # on_pass raised it to end the loop after one pass

    assert harvested and 1 not in placed, placed


def test_a_failed_nectar_reading_is_tried_again(monkeypatch, tmp_path):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": 1,
    }
    passes, reads = [0], []

    def on_pass():
        passes[0] += 1
        if passes[0] > 2:
            raise _StopAfterPasses()

    def getNectars():
        reads.append(1)
        if len(reads) == 1:
            raise OSError("no buff bar")
        return [50.0] * 5

    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(monkeypatch, settings, {"on_pass": on_pass})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(nectars=list(planter_plan.nectarNames), getNectars=getNectars)

    for name, method in {
        "start": start, "placePlanterInCycle": lambda self, *_args: None,
        "collectPlanter": lambda self, *_args: True, "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(macro_module.macro, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass  # on_pass raised it to end the loop after two passes

    assert len(reads) == 2
    assert planter_plan.loadNectarReading()


@pytest.mark.parametrize("mode", [1, 2])
def test_an_error_while_gathering_in_a_planter_field_is_not_hidden(monkeypatch, tmp_path, mode):
    settings = {
        **settingsManager.getDefaultProfileSettings(),
        "macro_mode": "normal", "task_list": ["planters"], "task_priority_order": ["planters"],
        "fields": ["sunflower"], "fields_enabled": [False], "planters_mode": mode, "auto_max_planters": 0,
    }
    later = real_time.time() + 9 * HOUR
    (tmp_path / "manualplanters.txt").write_text(str({
        "cycles": [1, 1, 1], "planters": ["paper", "", ""], "fields": ["dandelion", "", ""],
        "harvestTimes": [later, 0, 0], "gatherFields": ["dandelion", "", ""], "nectarEst": [0, 0, 0]}))
    (tmp_path / "auto_planters.json").write_text(json.dumps(
        {"gather": True, "planters": [{"planter": "paper", "field": "dandelion", "harvest_time": later}]}))

    def gather(*_args):
        raise OSError("the display is gone")

    passes = [0]

    def on_pass():
        passes[0] += 1
        if passes[0] > 1:
            raise _StopAfterPasses()

    run, skip_task, status, update_gui, calls, _webhooks = _make_stub_macro(
        monkeypatch, settings, {"on_pass": on_pass, "gather": gather})
    from modules import macro as macro_module

    def start(self):
        self.buffDetector = SimpleNamespace(
            nectars=list(planter_plan.nectarNames), screenshotBuffArea=lambda: None,
            getNectar=lambda *_args: 0.0, getNectars=lambda: [0.0] * 5)

    monkeypatch.setattr(macro_module.macro, "start", start)
    monkeypatch.setattr(macro_module.macro, "getTiming", lambda self, name: 0, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    with pytest.raises(OSError, match="the display is gone"):
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    assert ("gather", "dandelion") in calls
