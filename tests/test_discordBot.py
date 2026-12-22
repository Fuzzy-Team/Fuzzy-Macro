import time
import pytest
from hypothesis import given, example, strategies as st

from modules.discord_bot.discordBot import parse_standby_duration, parse_tad_alt_sync_command
from modules.misc import settingsManager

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


@pytest.fixture
def profile(tmp_path, monkeypatch):
    """An empty profile in a temporary folder, so no test touches the real one."""
    monkeypatch.setattr(settingsManager, "getProfilesDir", lambda: str(tmp_path / "profiles"))
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(tmp_path / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    monkeypatch.setattr(settingsManager, "profileName", "test")
    monkeypatch.setattr(settingsManager, "loadCurrentProfile", lambda: None)
    settingsManager.initializeMacroProfile("test")


def test_changing_a_gather_slots_field_takes_the_new_fields_settings(profile):
    """The slot kept the old field's pattern and size, so the macro gathered the new field with them."""
    from modules.discord_bot.discordBot import _set_gather_slot_field

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveGatherEntry(0, "rose", {**settingsManager.loadGatherEntry(0), "mins": 77})
    success, message = _set_gather_slot_field(0, "clover")
    assert success, message
    assert settingsManager.loadGatherEntry(0) == settingsManager.loadFields()["clover"]


def test_a_gather_slot_past_the_end_of_the_list_can_be_set(profile):
    """The panel always shows three slots, but a profile can have fewer."""
    from modules.discord_bot.discordBot import _set_gather_slot_field

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveProfileSetting("fields_enabled", [True])
    success, message = _set_gather_slot_field(2, "clover")
    assert success, message
    saved = settingsManager.loadSettings()
    assert saved["fields"] == ["rose", "sunflower", "clover"]
    assert saved["fields_enabled"] == [True, False, False]
    assert len(saved["fields_settings"]) == 3


def test_swapfield_refuses_a_slot_that_moved(profile):
    """Removing an earlier slot during /swapfield made it replace the slot that moved up."""
    from modules.discord_bot.discordBot import _set_gather_slot_field

    settingsManager.saveProfileSetting("fields", ["clover"])
    for slot in (0, 1):
        success, message = _set_gather_slot_field(slot, "bamboo", "rose")
        assert not success and "no longer rose" in message
    assert settingsManager.loadSettings()["fields"] == ["clover"]
    assert _set_gather_slot_field(0, "bamboo", "clover")[0]


def test_changing_a_slots_field_keeps_another_slots_edit(profile, monkeypatch):
    """An edit saved to another slot while the field changed was put back to its old value."""
    settingsManager.saveProfileSetting("fields", ["rose", "clover"])
    edited = {**settingsManager.loadGatherEntry(1), "mins": 77}
    store = settingsManager._getMacroProfileStore()
    load = store.load

    def load_then_other_edit(name):
        result = load(name)
        store.save_gather_entry(name, 1, "clover", edited)
        return result

    monkeypatch.setattr(store, "load", load_then_other_edit)
    settingsManager.setGatherEntryField(0, "bamboo")
    monkeypatch.setattr(store, "load", load)
    assert settingsManager.loadSettings()["fields"] == ["bamboo", "clover"]
    assert settingsManager.loadGatherEntry(1)["mins"] == 77


@given(st.lists(st.tuples(st.text(max_size=300), st.text(max_size=2000)), min_size=1, max_size=50))
@example([("Title", "x" * 5000)] * 50)
def test_logs_fit_a_discord_embed(entries):
    """/logs failed when the lines added up to over 6000 characters or one was over 1024."""
    from modules.discord_bot.discordBot import _recent_log_chunks

    chunks = _recent_log_chunks([{"time": "10:00", "title": title, "desc": desc} for title, desc in entries])
    assert chunks and len(chunks) <= 25
    assert all(0 < len(chunk) <= 1024 for chunk in chunks)
    assert sum(len(chunk) for chunk in chunks) <= 5500


def test_logs_keep_the_newest_lines():
    from modules.discord_bot.discordBot import _recent_log_chunks

    text = "\n".join(_recent_log_chunks([{"time": "", "title": f"entry {i};", "desc": "x" * 300} for i in range(50)]))
    assert "entry 49;" in text and "entry 0;" not in text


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
