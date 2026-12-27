from types import SimpleNamespace
import time as real_time

import pytest

import modules.macro_loop as macro_loop
from test_macro_loop_skip import _make_stub_macro, _StopAfterPasses


def _settings(mode):
    return {
        "macro_mode": mode,
        "task_priority_order": ["gather_rose"] if mode == "field" else [],
        "task_rules": {},
        "fields": ["rose"],
        "fields_enabled": [False],
        "stinger_hunt": False,
        "mondo_buff": False,
        "Auto_Field_Boost": False,
        "planters_mode": 0,
        "boost_seperate": 0,
        "honey_dispenser": False,
        "wealth_clock": False,
        "rhino_beetle": False,
        "bees": 50,
        "cooldown_field": "none",
        "blender_enable": False,
    }


def _run_idle(monkeypatch, tmp_path, mode, focused=False, virtual=False, advance=60.0,
              retry=False, ordinary=False, click_advance=0.0, second_attempt_at=None,
              state_during_query=None):
    clock = [1000.0]
    passes = [0]
    clicks = []
    focus = [focused]
    focus_calls = []

    def on_pass():
        passes[0] += 1
        if passes[0] == 1:
            clock[0] += advance
            return
        if second_attempt_at is not None and passes[0] == 2:
            clock[0] = second_attempt_at
            return
        if retry and passes[0] == 2:
            focus[0] = True
            return
        raise _StopAfterPasses()

    settings = _settings(mode)
    if ordinary:
        settings.update({
            "macro_mode": "normal",
            "task_priority_order": ["collect_wealth_clock"],
            "wealth_clock": True,
        })
    run, skip_task, status, update_gui, _calls, _webhooks = _make_stub_macro(
        monkeypatch, settings, {"on_pass": on_pass})
    monkeypatch.setattr(macro_loop, "time", SimpleNamespace(
        time=lambda: clock[0], monotonic=lambda: clock[0], sleep=lambda _seconds: None,
        localtime=lambda value: real_time.gmtime(value)))
    monkeypatch.setattr(macro_loop, "idle_wait", lambda *_args: None)

    def click():
        clicks.append((passes[0], clock[0]))
        clock[0] += click_advance

    monkeypatch.setattr(macro_loop.mouse, "click", click)
    monkeypatch.setattr(macro_loop.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(macro_loop.settingsManager, "loadMacroProfile", lambda: {
        "profile": "offline", "settings": settings, "fields": {}})

    def is_focused(app):
        focus_calls.append(("legacy", app))
        return focus[0]

    def is_player_focused():
        focus_calls.append(("exact",))
        # Stop or Pause pressed from the app while the query is still running.
        if state_during_query is not None:
            run.value = state_during_query
        return focus[0]

    monkeypatch.setattr(macro_loop, "appManager", SimpleNamespace(
        isAppFocused=is_focused, isRobloxPlayerFocused=is_player_focused), raising=False)
    monkeypatch.setattr(macro_loop, "virtual_display", SimpleNamespace(active=lambda: virtual), raising=False)

    import modules.macro as macro_module
    fake_class = macro_module.macro
    original_init = fake_class.__init__

    def init(self, *_args):
        original_init(self, *_args)
        self.location = "spawn"
        self.conversions = 0

    monkeypatch.setattr(fake_class, "__init__", init)
    monkeypatch.setattr(fake_class, "getTiming", lambda self, _name: 0, raising=False)
    monkeypatch.setattr(fake_class, "questWantsCollect", lambda self, _name: False, raising=False)
    monkeypatch.setattr(fake_class, "beesmasSkips", lambda self, _name: False, raising=False)
    monkeypatch.setattr(fake_class, "backOffFailedQuestCollect", lambda self, _name: None, raising=False)
    monkeypatch.setattr(fake_class, "questItemIsShort", lambda self, _objective: False, raising=False)
    monkeypatch.setattr(fake_class, "fireflyField", lambda self, _field: None, raising=False)
    monkeypatch.setattr(fake_class, "stickerSproutReady", lambda self: False, raising=False)
    monkeypatch.setattr(macro_loop, "quest_giver_order", lambda _settings: [])
    if ordinary:
        original_start = fake_class.start

        def start(self):
            original_start(self)
            self.collectCooldowns["wealth_clock"] = 3600

        monkeypatch.setattr(fake_class, "start", start)
        monkeypatch.setattr(macro_module, "collectData", {"wealth_clock": None})

    try:
        macro_loop._run_macro(status, None, update_gui, run, skip_task)
    except _StopAfterPasses:
        pass
    return clicks, focus_calls


def test_field_idle_keepalive_skips_unfocused_roblox(monkeypatch, tmp_path):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "field")
    assert clicks == []
    assert focus_calls == [("exact",)]


def test_field_idle_keepalive_click_when_roblox_is_focused(monkeypatch, tmp_path):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "field", focused=True)
    assert clicks == [(1, 1060.0)]
    assert focus_calls == [("exact",)]


def test_field_idle_keepalive_remains_allowed_on_virtual_display(monkeypatch, tmp_path):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "field", virtual=True)
    assert clicks == [(1, 1060.0)]
    assert focus_calls == []


def test_non_field_unfocused_idle_matches_parent_click_without_focus_query(monkeypatch, tmp_path):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "bug")
    assert clicks == [(1, 1060.0)]
    assert focus_calls == []


def test_non_field_idle_deadline_accounting_matches_parent_without_focus_query(monkeypatch, tmp_path):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "bug", retry=True)
    assert clicks == [(1, 1060.0)]
    assert focus_calls == []


def test_suppressed_field_idle_click_does_not_consume_retry_deadline(monkeypatch, tmp_path):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "field", retry=True)
    assert clicks == [(2, 1060.0)]
    assert focus_calls == [("exact",), ("exact",)]


def test_focused_field_idle_click_still_observes_deadline(monkeypatch, tmp_path):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "field", focused=True, advance=0.0)
    assert clicks == []
    assert focus_calls == []


def test_ordinary_task_click_is_not_focus_gated(monkeypatch, tmp_path):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "normal", ordinary=True)
    assert clicks == [(1, 1060.0)]
    assert focus_calls == []


def test_field_idle_click_uses_post_click_timestamp(monkeypatch, tmp_path):
    clicks, _focus_calls = _run_idle(
        monkeypatch, tmp_path, "field", focused=True,
        click_advance=30.0, second_attempt_at=1120.0)
    assert clicks == [(1, 1060.0)]


@pytest.mark.parametrize("state", [0, 6], ids=["stop", "pause"])
def test_field_idle_click_is_dropped_when_run_is_halted_during_the_focus_query(monkeypatch, tmp_path, state):
    clicks, focus_calls = _run_idle(monkeypatch, tmp_path, "field", focused=True, state_during_query=state)
    assert clicks == []
    assert focus_calls[0] == ("exact",)
