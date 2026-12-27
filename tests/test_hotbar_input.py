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
