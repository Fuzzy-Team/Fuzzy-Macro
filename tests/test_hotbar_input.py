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


def test_window_query_failure_blocks_with_a_distinct_message(monkeypatch):
    def unavailable():
        raise OSError("window list unavailable")

    monkeypatch.setattr(hotbar_input.appManager, "robloxInFront", unavailable)
    assert "Cannot check" in hotbar_input.HotbarInput().waiting_for()
