import time

import pytest
from hypothesis import given, example, strategies as st

from modules.discord_bot.discordBot import parse_standby_duration, parse_tad_alt_sync_command

MAX = 7 * 86400


@given(st.text())
@example("9" * 5000 + "s")
@example("30m 999")
@example("1h,30m")
def test_standby_duration_never_crashes_and_stays_in_bounds(text):
    """Any standby text returns seconds within 1s..7d or an error, never an exception."""
    seconds, error = parse_standby_duration(text)
    assert (seconds is None) or (1 <= seconds <= MAX)
    if seconds is not None:
        assert error is None


@given(st.lists(st.tuples(st.integers(0, 50), st.sampled_from("smhd")), min_size=1, max_size=4))
def test_standby_duration_sums_valid_parts(parts):
    """Well-formed durations add up exactly."""
    unit = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    total = sum(n * unit[u] for n, u in parts)
    seconds, error = parse_standby_duration(" ".join(f"{n}{u}" for n, u in parts))
    if total == 0:
        assert seconds is None and error
    elif total > MAX:
        assert seconds is None and error
    else:
        assert seconds == total and error is None


@given(st.text(alphabet="abcdefghij_ ", min_size=1).filter(lambda s: s.strip(" _")))
@example("blue_flower")
@example("mountain  top")
def test_tad_alt_sync_field_names_use_single_spaces(name):
    """TAD Alt Sync field names with underscores never matched the macro's space-separated names."""
    kind, field = parse_tad_alt_sync_command(f"?set FieldName1 {name}")
    assert kind == "set_field_1"
    assert "_" not in field
    assert "  " not in field
    assert field == field.strip() == field.lower()


def test_prefix_commands_follow_the_command_style_setting():
    """Only the "prefix" style (any case) switches the bot to fuzz! commands on discord.py 2.x."""
    from modules.discord_bot import legacyCommands

    if legacyCommands.IS_LEGACY:
        assert legacyCommands.uses_prefix("slash")
        return
    assert legacyCommands.uses_prefix("prefix") and legacyCommands.uses_prefix(" Prefix ")
    assert not legacyCommands.uses_prefix("slash")
    assert not legacyCommands.uses_prefix(None)


def test_bot_loops_do_not_sleep_until_a_naive_local_time():
    """discord.py 1.x reads a naive time as UTC, so sleeping until local now + 1s stalled the
    message queue for the UTC offset (8 hours at UTC+8) and only the live gather report got through."""
    import inspect
    from modules.discord_bot import discordBot

    assert "sleep_until" not in inspect.getsource(discordBot)


def test_help_alt_sync_field_fits_a_discord_embed_field():
    """/help failed with a 400 because this field was over Discord's 1024 character limit."""
    from modules.discord_bot.discordBot import TAD_ALT_SYNC_HELP_SUMMARY

    assert 0 < len(TAD_ALT_SYNC_HELP_SUMMARY) <= 1024


def test_resetting_a_due_auto_planter_timer_starts_the_drop_cooldown(monkeypatch):
    """The reset command clears an auto planter slot without the macro, so it records the drop
    a due planter gave; otherwise the Bonus Loot scheduler treats the stale deadline as expired."""
    from modules.macro import planter_bonus_loot
    from modules.discord_bot import discordBot

    now = time.time()
    due = {"planter": "Heat-Treated", "field": "Mushroom", "harvest_time": now - 60,
           "placed_time": now - 10 * 3600, "natural_grow_duration": 9 * 3600}
    written = {}
    monkeypatch.setattr(discordBot, "_get_active_planter_choices", lambda settings: [("heat_treated", 0)])
    monkeypatch.setattr(discordBot, "_load_auto_planter_data", lambda: {"planters": [due]})
    monkeypatch.setattr(discordBot.settingsManager, "saveUserJson", lambda name, data: written.update({name: data}))
    monkeypatch.setattr(planter_bonus_loot, "loadState", lambda: {})
    monkeypatch.setattr(planter_bonus_loot, "saveState", lambda state: written.update({"state": state}))

    ok, message = discordBot._reset_planter_timer_by_name({"planters_mode": 2}, "heat treated")

    assert ok and "auto mode" in message
    assert written["auto_planters.json"]["planters"][0]["planter"] == ""
    assert written["state"]["heat_treated_loaded"] == pytest.approx(now + 86400, abs=5)


def test_resetting_auto_planter_does_not_track_if_save_fails(monkeypatch):
    from modules.macro import planter_bonus_loot
    from modules.discord_bot import discordBot

    now = time.time()
    due = {"planter": "Heat-Treated", "field": "Mushroom", "harvest_time": now - 60,
           "placed_time": now - 10 * 3600, "natural_grow_duration": 9 * 3600}
    tracked = []
    monkeypatch.setattr(discordBot, "_get_active_planter_choices", lambda settings: [("heat_treated", 0)])
    monkeypatch.setattr(discordBot, "_load_auto_planter_data", lambda: {"planters": [due]})
    monkeypatch.setattr(discordBot.settingsManager, "saveUserJson", lambda name, data: (_ for _ in ()).throw(OSError("disk full")))
    monkeypatch.setattr(planter_bonus_loot, "trackCollectedSlot", lambda slot: tracked.append(slot))

    ok, message = discordBot._reset_planter_timer_by_name({"planters_mode": 2}, "heat treated")

    assert not ok and "disk full" in message
    assert tracked == []


def test_gui_reset_auto_planter_saves_before_tracking_and_rejects_bool(monkeypatch):
    import gui
    from modules.macro import planter_bonus_loot

    now = time.time()
    due = {"planter": "Heat-Treated", "field": "Mushroom", "harvest_time": now - 60,
           "placed_time": now - 10 * 3600, "natural_grow_duration": 9 * 3600}
    events = []
    monkeypatch.setattr(gui.settingsManager, "loadUserJson", lambda name: {"planters": [dict(due)]})
    monkeypatch.setattr(gui.settingsManager, "saveUserJson", lambda name, data: events.append(("save", data["planters"][0]["planter"])))
    monkeypatch.setattr(planter_bonus_loot, "trackCollectedSlot", lambda slot: events.append(("track", slot["planter"])))

    assert gui.resetAutoPlanterTimer(True) is False
    assert gui.resetAutoPlanterTimer(False) is False
    assert events == []

    assert gui.resetAutoPlanterTimer(0) is True
    assert events == [("save", ""), ("track", "Heat-Treated")]

    events.clear()
    monkeypatch.setattr(gui.settingsManager, "saveUserJson", lambda name, data: (_ for _ in ()).throw(OSError("disk full")))
    assert gui.resetAutoPlanterTimer(0) is False
    assert events == []
