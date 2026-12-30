import sys

from modules.controls import hotbar_input


def test_chat_survives_switching_apps(monkeypatch):
    guard = hotbar_input.HotbarInput()
    monkeypatch.setattr(hotbar_input, "player_in_front", lambda: True)
    assert not guard.waiting_for()
    guard.key("/")
    assert guard.waiting_for()
    monkeypatch.setattr(hotbar_input, "player_in_front", lambda: False)
    guard.key("Enter")
    assert guard.waiting_for()
    monkeypatch.setattr(hotbar_input, "player_in_front", lambda: True)
    assert guard.waiting_for()
    guard.key("Escape")
    assert not guard.waiting_for()
    guard.key("/")
    guard.key("Enter")
    assert not guard.waiting_for()


def test_per_slot_press_options():
    settings = {"hotbar_buff_tool_slot3_presses": 4, "hotbar_buff_tool_slot3_gap_ms": 250}
    assert hotbar_input.press_options(settings, 3) == (4, 0.25)
    assert hotbar_input.press_options(settings, 1) == (2, 0.4)
    settings.update(hotbar_buff_tool_slot3_presses=500, hotbar_buff_tool_slot3_gap_ms=-1)
    assert hotbar_input.press_options(settings, 3) == (10, 0.05)


def test_window_query_failure_blocks_with_a_distinct_message(monkeypatch):
    def unavailable():
        raise OSError("window list unavailable")

    monkeypatch.setattr(hotbar_input.appManager, "robloxInFront", unavailable)
    assert "Cannot check" in hotbar_input.HotbarInput().waiting_for()


def test_slash_holds_presses_when_the_window_cannot_be_read(monkeypatch):
    guard = hotbar_input.HotbarInput()
    front = [None]
    monkeypatch.setattr(hotbar_input, "player_in_front", lambda: front[0])
    guard.key("/")
    guard.key("Enter")
    front[0] = True
    assert "chat" in guard.waiting_for()
    guard.key("Escape")
    assert not guard.waiting_for()


def test_holding_the_materials_key_asks_once(monkeypatch):
    from types import SimpleNamespace
    from modules.controls import hotkeys
    from modules.submacros import tadAltSync

    clock, sent, callbacks = SimpleNamespace(now=1000.0), [], {}
    monkeypatch.setattr(hotkeys, "time", SimpleNamespace(time=lambda: clock.now, sleep=lambda seconds: None))
    monkeypatch.setattr(hotkeys, "threading", SimpleNamespace(
        Lock=hotkeys.threading.Lock, current_thread=lambda: None, main_thread=lambda: None,
        Thread=lambda target, **kwargs: SimpleNamespace(start=target)))
    monkeypatch.setattr(hotkeys.keyboard, "Listener",
                        lambda **kwargs: callbacks.update(kwargs) or SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(hotkeys.settingsManager, "loadAllSettings", lambda: {"alt_material_keybind": "F8"})
    monkeypatch.setattr(tadAltSync.TadAltSync, "request_materials", lambda self: sent.append(clock.now))
    monkeypatch.setitem(sys.modules, "gui", SimpleNamespace())
    hotkeys.watch_for_hotkeys(SimpleNamespace(value=2))()
    key = hotkeys.keyboard.Key.f8
    for _ in range(40):
        callbacks["on_press"](key)
        callbacks["on_press"](hotkeys.keyboard.Key.shift)  # the macro uses other keys meanwhile
        callbacks["on_release"](hotkeys.keyboard.Key.shift)
        clock.now += 0.5
    assert len(sent) == 1
    callbacks["on_release"](key)
    callbacks["on_press"](key)
    assert len(sent) == 2
    clock.now += 10  # the release was missed
    callbacks["on_press"](key)
    assert len(sent) == 3


def hotbarTool(monkeypatch, tmp_path, onPress, **settings):
    import gui
    from types import SimpleNamespace

    runner = gui.HotbarBuffRunner()
    run = SimpleNamespace(value=3)
    presses = []
    monkeypatch.setattr(gui, "run", run)
    monkeypatch.setattr(gui, "_clear_tool_presence", lambda name: None)
    monkeypatch.setattr(gui.settingsManager, "loadAllSettings", lambda: {
        "hotbar_buff_tool_slot1_enabled": True, "hotbar_buff_tool_slot1_presses": 5, "hotbar_buff_tool_slot1_gap_ms": 50,
        "hotbar_buff_tool_slot1_use_every_value": 600, "sprinkler_slot": 7, **settings})
    monkeypatch.setattr(runner, "_timings_path", lambda: str(tmp_path / "timings.txt"))
    monkeypatch.setattr(runner.input, "waiting_for", lambda: None)

    def press(key, allowed):
        if not allowed():
            return False
        runner.keys = getattr(runner, "keys", []) + [key]
        presses.append(gui.time.time())
        onPress(runner, run, presses)
        return True

    monkeypatch.setattr(gui.keyboardModule.keyboard, "pagPress", press)
    runner._run()
    return runner, presses


def test_tool_gives_way_to_a_macro_started_from_discord(monkeypatch, tmp_path):
    def startMacro(runner, run, presses):
        if len(presses) == 2:
            run.value = 1

    runner, presses = hotbarTool(monkeypatch, tmp_path, startMacro)
    assert len(presses) == 2
    assert not runner.is_active()
    assert "macro started" in runner.get_status()["message"]


def test_tool_stops_pressing_a_slot_the_sprinkler_moved_to(monkeypatch, tmp_path):
    import gui

    def moveSprinkler(runner, run, presses):
        if len(presses) == 2:
            settings = {**gui.settingsManager.loadAllSettings(), "sprinkler_slot": 1}
            monkeypatch.setattr(gui.settingsManager, "loadAllSettings", lambda: settings)
            stop = runner._stop_event.set
            runner._stop_event.wait = lambda seconds: stop() if seconds == 1 else None  # end after this pass

    _, presses = hotbarTool(monkeypatch, tmp_path, moveSprinkler)
    assert len(presses) == 2


def test_cooldown_starts_at_the_last_press(monkeypatch, tmp_path):
    def cut(runner, run, presses):
        if len(presses) == 2:
            monkeypatch.setattr(runner.input, "waiting_for", lambda: "not in front")
            stop = runner._stop_event.set
            runner._stop_event.wait = lambda seconds: stop() if seconds == 0.25 else None  # end the tool at the next hold

    runner, presses = hotbarTool(monkeypatch, tmp_path, cut)
    assert len(presses) == 2
    assert 0 <= runner._load_timings()[1] - presses[-1] < 0.04


def test_tool_stops_pressing_at_the_slots_daily_limit(monkeypatch, tmp_path):
    from modules.misc import hotbar_limit
    monkeypatch.setattr(hotbar_limit.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(hotbar_limit.settingsManager, "saveUserLiteral",
                        lambda name, value: (tmp_path / name).write_text(str(value)))

    def endAfterTheLimit(runner, run, presses):
        if len(presses) == 3:
            stop = runner._stop_event.set
            runner._stop_event.wait = lambda seconds: stop() if seconds == 1 else None  # end after this pass

    runner, presses = hotbarTool(monkeypatch, tmp_path, endAfterTheLimit, hotbar1_daily_limit=3)
    assert runner.keys == ["1", "1", "1"]
    assert not hotbar_limit.available({"hotbar1_daily_limit": 3}, 1)
