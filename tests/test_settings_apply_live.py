'''A setting saved while the macro runs reaches the running loop, through the real loop and the real bot commands'''
import threading
from unittest import mock

import pytest

import modules.macro_loop as macro_loop
from modules.macro import core
from modules.misc import settingsManager
from test_discordBot import discord_app, profile  # noqa: F401
from test_macro_loop_skip import _make_stub_macro, _StopAfterPasses


def _live_macro(monkeypatch, tmp_path, during_gather, passes=1):
    '''Run the real loop on the real test profile, reloading settings with the macro's own method'''
    count = [0]

    def on_pass():
        count[0] += 1
        if count[0] > passes:
            raise _StopAfterPasses()

    def gather(macro, field, _skip, clock, calls):
        during_gather(field, calls)
        clock[0] += 600.0
        return True

    run, skip_task, status, update_gui, calls, _webhooks = _make_stub_macro(
        monkeypatch, {}, {"on_pass": on_pass, "gather": gather})
    from modules import macro as macro_module
    fake = macro_module.macro
    real = core.macro

    def start(self):
        self._loadedProfile = settingsManager.loadMacroProfile()
        self.setdat = settingsManager.loadMacroProfile()["settings"]
        self.fieldSettings = settingsManager.loadFields()
        self.tadAltSync = mock.Mock()
        self.hasteCompensation = mock.Mock()
        self._fieldBoosterGlitterLock = threading.Lock()
        self._fieldBoosterGlitterGeneration = 0
        self._reportedProfileProblems = []

    def placePlanterInCycle(self, slot, *_args):
        calls.append(("placePlanter", slot))

    for name, method in {
        "start": start,
        "checkAndReloadSettings": real.checkAndReloadSettings,
        "applySavedSettings": real.applySavedSettings,
        "reportProfileProblems": lambda self, profile: None,
        "_applySettingsState": lambda self: None,
        "placePlanterInCycle": placePlanterInCycle,
        "fireflyField": lambda self, field: None,
        "questFieldSettings": lambda self: self.fieldSettings,
        "getTiming": lambda self, name: 0,
    }.items():
        monkeypatch.setattr(fake, name, method, raising=False)
    monkeypatch.setattr(settingsManager, "getUserDataDir", lambda: str(tmp_path))
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)
    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass
    return calls


def _save(**settings):
    from modules.discord_bot import discordBot

    settingsManager.saveDictProfileSettings(settings)
    discordBot.clear_settings_cache()


@pytest.mark.parametrize("before, command, places", [
    (1, "disabletask", False),
    (0, "enabletask", True),
], ids=["off", "on"])
def test_planters_switched_during_a_gather_apply_to_the_next_task(discord_app, monkeypatch, tmp_path, before, command, places):  # noqa: F811
    _save(task_priority_order=["gather_sunflower", "planters"], fields=["sunflower"], fields_enabled=[True],
          planters_mode=before, cycle1_1_planter="paper", cycle1_1_field="clover")

    def during_gather(_field, _calls):
        discord_app.command(command, "planters")

    calls = _live_macro(monkeypatch, tmp_path, during_gather)
    assert any(call[0] == "placePlanter" for call in calls) is places, calls


def _gathered(calls):
    return [call[1] for call in calls if call[0] == "gather"]


def _two_gathers(**settings):
    _save(**{"task_priority_order": ["gather_sunflower", "gather_clover"], "fields": ["sunflower", "clover"],
             "fields_enabled": [True, True], "planters_mode": 0, **settings})


def _once(action):
    '''Do something during the first gather only'''
    done = []

    def during_gather(*_args):
        if not done:
            done.append(True)
            action()

    return during_gather


@pytest.mark.parametrize("mode", ["normal", "field"])
def test_a_gather_switched_off_during_another_is_not_run(discord_app, monkeypatch, tmp_path, mode):  # noqa: F811
    _two_gathers(macro_mode=mode)
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: discord_app.command("disabletask", "gather_clover")))
    assert _gathered(calls) == ["sunflower"]


def test_a_gather_switched_on_during_another_runs_in_the_same_pass(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _two_gathers(fields_enabled=[True, False])
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: discord_app.command("enabletask", "gather_clover")))
    assert _gathered(calls) == ["sunflower", "clover"]


def test_a_task_moved_during_a_gather_is_followed_without_repeating_any(discord_app, monkeypatch, tmp_path):  # noqa: F811
    order = ["gather_sunflower", "gather_clover", "gather_dandelion"]
    _two_gathers(task_priority_order=order, fields=["sunflower", "clover", "dandelion"], fields_enabled=[True] * 3)
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: discord_app.command("movetask", "gather_dandelion", 2)))
    assert _gathered(calls) == ["sunflower", "dandelion", "clover"]
    assert settingsManager.loadAllSettings()["task_priority_order"] == [order[0], order[2], order[1]]


@pytest.mark.parametrize("mode", ["normal", "field"])
def test_a_mode_changed_during_a_gather_ends_the_pass(discord_app, monkeypatch, tmp_path, mode):  # noqa: F811
    _two_gathers(macro_mode=mode)
    other = "field" if mode == "normal" else "normal"
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: _save(macro_mode=other)), passes=2)
    # the second pass starts the list again in the new mode
    assert _gathered(calls) == ["sunflower", "sunflower", "clover"]


def test_manual_planters_turned_off_are_not_gathered_for_and_are_remembered(discord_app, monkeypatch, tmp_path):  # noqa: F811
    _save(task_priority_order=["planters", "gather_sunflower"], fields=["sunflower"], fields_enabled=[True],
          planters_mode=1)
    planted = str({"planters": ["paper", "", ""], "fields": ["clover", "", ""], "gatherFields": ["clover", "", ""],
                   "harvestTimes": [10**10, 0, 0], "cycles": [1, 1, 1]})
    (tmp_path / "manualplanters.txt").write_text(planted)
    calls = _live_macro(monkeypatch, tmp_path, _once(lambda: discord_app.command("disabletask", "planters")))
    assert _gathered(calls) == ["sunflower"]
    assert (tmp_path / "manualplanters.txt").read_text() == planted


def test_saved_settings_keep_what_the_pass_changed_in_memory(monkeypatch):
    saved = {"wealth_clock": False, "ant_pass_dispenser": False, "movespeed": 30, "cooldown_field": "none"}
    macro = core.macro.__new__(core.macro)
    macro._loadedProfile = {"profile": "a", "settings": dict(saved), "fields": {}}
    macro.setdat = {**saved, "wealth_clock": True, "ant_pass_dispenser": True, "cooldown_field": "rose"}  # a quest turned both on

    def reload():
        now = {**saved, "movespeed": 35, "cooldown_field": "clover"}  # a saved value wins
        macro._loadedProfile = {"profile": "a", "settings": dict(now), "fields": {}}
        macro.setdat = now
        return True

    macro.checkAndReloadSettings = reload
    assert macro.applySavedSettings() == (True, False)
    assert macro.setdat == {"wealth_clock": True, "ant_pass_dispenser": True, "movespeed": 35, "cooldown_field": "clover"}


@pytest.mark.parametrize("setting, value, said", [
    ("use_1080p_virtual_display", "on", "next time the macro is started"),
    ("max_model_fps", "20", "stopped and started"),
    ("bees", "40", None),
])
def test_setting_says_when_a_change_has_to_wait(discord_app, setting, value, said):  # noqa: F811
    reply = discord_app.command("setting", setting, value).send_message.await_args.args[0]
    assert (said in reply) if said else ("applies" not in reply)
