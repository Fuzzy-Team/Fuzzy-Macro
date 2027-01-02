import asyncio
import re
import time
from queue import Queue
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from hypothesis import given, example, strategies as st

from modules.discord_bot.discordBot import field_shapes, parse_standby_duration, parse_tad_alt_sync_command
from modules.misc import settingsManager

MAX = 7 * 86400


def test_shape_menu_only_offers_patterns_that_fit_the_field():
    patterns = ["e_lol", "fuzzy_ai_gather", "pine_dupe", "red_ai_gather"]
    assert field_shapes(patterns, "pepper", "e_lol") == (["e_lol", "fuzzy_ai_gather", "red_ai_gather"], "e_lol")
    assert field_shapes(patterns, "spider", "red_ai_gather") == (["e_lol", "fuzzy_ai_gather"], "fuzzy_ai_gather")
    assert field_shapes(patterns, "spider", "pine_dupe")[0] == ["e_lol", "fuzzy_ai_gather", "pine_dupe"]
    assert field_shapes(patterns, "spider", "red_ai_gather", any_field=True) == (patterns, "red_ai_gather")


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


def test_prefix_commands_follow_the_command_style_setting():
    """Only the "prefix" style (any case) switches the bot to fuzz! commands on discord.py 2.x."""
    from modules.discord_bot import legacyCommands

    if legacyCommands.IS_LEGACY:
        assert legacyCommands.uses_prefix("slash")
        return
    assert legacyCommands.uses_prefix("prefix") and legacyCommands.uses_prefix(" Prefix ")
    assert not legacyCommands.uses_prefix("slash")
    assert not legacyCommands.uses_prefix(None)


def test_help_alt_sync_field_fits_a_discord_embed_field():
    """/help failed with a 400 because this field was over Discord's 1024 character limit."""
    from modules.discord_bot.discordBot import TAD_ALT_SYNC_HELP_SUMMARY

    assert 0 < len(TAD_ALT_SYNC_HELP_SUMMARY) <= 1024


@pytest.fixture(name="tasklist_reply")
def capture_tasklist_reply(monkeypatch):
    from modules.discord_bot import discordBot

    # Register the real commands without opening a connection or patching Discord's response classes.
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    bots = []
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    status = SimpleNamespace(value="")
    discordBot.discordBot("offline", run=None, status=status, skipTask=None)
    command = bots[0].tree.get_command("tasklist")

    def reply(settings, current=""):
        monkeypatch.setattr(discordBot, "get_cached_settings", lambda: settings)
        status.value = current
        send = AsyncMock()
        asyncio.run(command.callback(SimpleNamespace(response=SimpleNamespace(send_message=send))))
        send.assert_awaited_once()
        assert "embed" in send.await_args.kwargs, send.await_args
        return send.await_args.kwargs["embed"]

    return reply


@pytest.mark.parametrize("enabled", [[False, True], [True, False], [True, True]],
                         ids=["later-enabled", "first-enabled", "both-enabled"])
def test_tasklist_shows_a_repeated_field_once_if_any_slot_is_enabled(tasklist_reply, enabled):
    embed = tasklist_reply({
        "task_priority_order": ["gather_rose"],
        "fields": ["rose", "rose"],
        "fields_enabled": enabled,
    })

    assert embed.description == "⏭️ 1. Gather: Rose"
    assert {field.name: field.value for field in embed.fields} == {
        "Macro Mode": "Normal", "Enabled Tasks": "1", "Current": "None", "Next": "Gather: Rose",
    }


@pytest.mark.parametrize("enabled", [[False, False], [False], [False, False, True]],
                         ids=["both-disabled", "flag-missing", "extra-flag"])
def test_tasklist_omits_a_repeated_field_with_no_enabled_slot(tasklist_reply, enabled):
    embed = tasklist_reply({
        "task_list": ["gather_rose"], "fields": ["rose", "rose"], "fields_enabled": enabled,
    })

    assert embed.description == "No enabled tasks found for the current configuration."


def test_tasklist_keeps_priority_order_and_current_next_markers(tasklist_reply):
    settings = {
        "task_list": ["gather_pine_tree", "collect_wealth_clock", "gather_rose", "gather_clover"],
        "task_queue": ["gather_clover"],
        "task_priority_order": ["gather_clover"],
        "fields": ["rose", "clover", "rose", "pine tree"],
        "fields_enabled": [False, True, True, True],
        "wealth_clock": True,
    }
    embed = tasklist_reply(settings, current="collect_wealth_clock")

    assert embed.description.splitlines() == [
        "• 1. Gather: Pine Tree", "🟢 2. Collect: Wealth Clock", "⏭️ 3. Gather: Rose", "• 4. Gather: Clover",
    ]


def test_tasklist_shows_a_gather_with_its_own_place_in_the_order(tasklist_reply):
    settings = {
        "task_priority_order": ["slot:2", "collect_wealth_clock", "gather_rose", "slot:1", "slot:9"],
        "fields": ["rose", "clover", "rose"],
        "fields_enabled": [True, False, True],
        "wealth_clock": True,
    }
    assert tasklist_reply(settings).description.splitlines() == [
        "⏭️ 1. Gather: Rose", "• 2. Collect: Wealth Clock", "• 3. Gather: Rose"]

    # either Rose entry may be running, and different tasks follow them
    embed = tasklist_reply(settings, current="gather_rose")
    assert embed.description.splitlines() == ["🟢 1. Gather: Rose", "• 2. Collect: Wealth Clock", "🟢 3. Gather: Rose"]
    assert {field.name: field.value for field in embed.fields}["Next"] == "Unknown"

    # with that entry off, the field runs at its own place instead
    settings["fields_enabled"][2] = False
    assert tasklist_reply(settings).description.splitlines() == ["⏭️ 1. Collect: Wealth Clock", "• 2. Gather: Rose"]


@pytest.mark.parametrize(("mode", "order", "expected"), [
    ("quest", ["gather_rose", "quest_science_bear", "quest_brown_bear"], "Quest: Science Bear"),
    ("quest", ["gather_rose"], "Quest: Science Bear"),
    ("field", ["collect_wealth_clock"], "Gather: Rose"),
    ("boost", ["collect_wealth_clock", "gather_rose"], "Gather: Rose"),
    ("bug", ["gather_rose"], "Kill: Ladybug"),
    ("resources", ["gather_rose", "collect_wealth_clock"], "Collect: Wealth Clock"),
    ("alt", ["gather_rose"], "Gather: Pine Tree"),
])
def test_tasklist_keeps_other_modes_selection(tasklist_reply, mode, order, expected):
    embed = tasklist_reply({
        "macro_mode": mode,
        "task_queue": order,
        "fields": ["rose"],
        "fields_enabled": [True],
        "science_bear_quest": True,
        "ladybug": True,
        "wealth_clock": True,
    })

    assert embed.description == f"⏭️ 1. {expected}"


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


def switchInTheGatherTab(slot, current, field):
    settingsManager.setGatherEntryField(slot, field)


def switchWithTheDiscordForm(slot, current, field):
    settingsManager.saveBasicGatherSlot(slot, current, field, True)


@pytest.mark.parametrize("switch", [switchInTheGatherTab, switchWithTheDiscordForm])
def test_a_slot_gets_its_settings_back_when_it_returns_to_a_field(profile, switch):
    """Changing the field and back again put the slot on the field's defaults."""
    settingsManager.saveProfileSetting("fields", ["sunflower", "sunflower"])
    edited = {**settingsManager.loadGatherEntry(0), "shape": "bowl", "width": 3}
    settingsManager.saveGatherEntry(0, "sunflower", edited)
    edited = settingsManager.loadGatherEntry(0)
    switch(0, "sunflower", "dandelion")
    # a field the slot has no settings of its own for still starts from the defaults
    assert settingsManager.loadGatherEntry(0) == settingsManager.loadFields()["dandelion"]
    settingsManager.saveGatherEntry(0, "dandelion", {**settingsManager.loadGatherEntry(0), "mins": 12})
    settingsManager._macro_profile_store = None  # as after a restart
    switch(0, "dandelion", "sunflower")
    assert settingsManager.loadGatherEntry(0) == edited
    assert (edited["shape"], edited["width"]) == ("bowl", 3)
    switch(0, "sunflower", "dandelion")
    assert settingsManager.loadGatherEntry(0)["mins"] == 12
    # each slot has its own, and the field's defaults are not touched
    switch(1, "sunflower", "dandelion")
    assert settingsManager.loadGatherEntry(1) == settingsManager.loadFields()["dandelion"]
    switch(1, "dandelion", "sunflower")
    assert settingsManager.loadGatherEntry(1) == settingsManager.loadFields()["sunflower"]


def test_a_slot_that_was_never_edited_takes_the_fields_new_defaults(profile):
    for field in ("rose", "clover"):
        settingsManager.setGatherEntryField(0, field)
    settingsManager.saveField("rose", {**settingsManager.loadFields()["rose"], "mins": 33})
    settingsManager.setGatherEntryField(0, "rose")
    assert settingsManager.loadGatherEntry(0)["mins"] == 33


def switchWithoutChangingAnything(slot, current, field):
    settingsManager.saveGatherEntry(slot, current, settingsManager.loadGatherEntry(slot))
    settingsManager.setGatherEntryField(slot, field)


@pytest.mark.parametrize("switch", [switchInTheGatherTab, switchWithTheDiscordForm, switchWithoutChangingAnything])
def test_a_slot_that_was_never_edited_follows_defaults_changed_while_it_is_in_the_field(profile, switch):
    settingsManager.setGatherEntryField(0, "clover")
    settingsManager.updateGatherEntries("clover", {"goo": True})
    settingsManager.saveField("clover", {**settingsManager.loadFields()["clover"], "mins": 33})
    switch(0, "clover", "rose")
    switch(0, "rose", "clover")
    assert settingsManager.loadGatherEntry(0) == settingsManager.loadFields()["clover"]
    assert settingsManager.loadGatherEntry(0)["mins"] == 33


def test_an_edited_slot_keeps_its_settings_when_the_defaults_change(profile):
    settingsManager.setGatherEntryField(0, "clover")
    settingsManager.updateGatherEntrySetting(0, "clover", "mins", 12)
    settingsManager.updateGatherEntries("clover", {"goo": True})
    settingsManager.saveField("clover", {**settingsManager.loadFields()["clover"], "mins": 33})
    for field in ("rose", "clover", "rose", "clover"):
        settingsManager.setGatherEntryField(0, field)
    entry = settingsManager.loadGatherEntry(0)
    assert entry["mins"] == 12 and entry["goo"] is True
    # setting it to the field's settings again undoes the edit
    settingsManager.saveGatherEntry(0, "clover", settingsManager.loadFields()["clover"])
    settingsManager.saveField("clover", {**settingsManager.loadFields()["clover"], "mins": 44})
    for field in ("rose", "clover"):
        settingsManager.setGatherEntryField(0, field)
    assert settingsManager.loadGatherEntry(0)["mins"] == 44


def test_edits_made_before_they_were_recorded_are_kept(profile, tmp_path):
    settingsManager.saveProfileSetting("fields", ["rose", "rose"])
    for slot in (0, 1):
        settingsManager.resetGatherEntry(slot, "rose", settingsManager.loadFields()["rose"])
    settingsManager.saveGatherEntry(0, "rose", {**settingsManager.loadGatherEntry(0), "mins": 77})
    folder = tmp_path / "profiles" / "test"
    lines = (folder / "settings.txt").read_text(encoding="utf-8").splitlines()
    (folder / "settings.txt").write_text(
        "\n".join(line for line in lines if not line.startswith("fields_remembered=")), encoding="utf-8")
    (folder / ".migration_version").write_text("5", encoding="utf-8")
    settingsManager._macro_profile_store = None
    settingsManager.initializeMacroProfile("test")
    settingsManager.saveField("rose", {**settingsManager.loadFields()["rose"], "mins": 33})
    for slot, mins in ((0, 77), (1, 33)):
        for field in ("clover", "rose"):
            settingsManager.setGatherEntryField(slot, field)
        assert settingsManager.loadGatherEntry(slot)["mins"] == mins


def leaveAndReturn(slot, field):
    settingsManager.setGatherEntryField(slot, "bamboo")
    settingsManager.setGatherEntryField(slot, field)
    return settingsManager.loadGatherEntry(slot)["mins"]


def test_saving_an_unchanged_gather_form_is_not_an_edit(profile):
    """The page sends pixel for the default Pixel."""
    settingsManager.setGatherEntryField(0, "clover")
    form = {**settingsManager.loadGatherEntry(0), "pine_dupe_detection": "pixel"}
    settingsManager.saveGatherEntry(0, "clover", form)
    settingsManager.saveField("clover", {**settingsManager.loadFields()["clover"], "mins": 33})
    assert leaveAndReturn(0, "clover") == 33


def test_a_leftover_key_the_page_does_not_send_is_not_an_edit(profile):
    def save(**changes):
        form = {**settingsManager.loadGatherEntry(0), **changes}
        form.pop("leftover", None)
        settingsManager.saveGatherEntry(0, "clover", form)

    def setDefaults(mins):
        settingsManager.saveField("clover", {**settingsManager.loadFields()["clover"], "mins": mins, "leftover": "light"})

    setDefaults(8)
    settingsManager.setGatherEntryField(0, "clover")
    assert settingsManager.loadGatherEntry(0)["leftover"] == "light"
    save()  # unchanged
    setDefaults(33)
    assert leaveAndReturn(0, "clover") == 33
    save(mins=77)
    assert leaveAndReturn(0, "clover") == 77
    save(mins=33)  # changed back
    setDefaults(44)
    assert leaveAndReturn(0, "clover") == 44
    save(new_setting="on")  # a key the slot did not have yet
    setDefaults(55)
    assert leaveAndReturn(0, "clover") == 44
    assert settingsManager.loadGatherEntry(0)["new_setting"] == "on"


def test_a_leftover_key_in_an_older_profile_is_not_an_edit(profile):
    store = settingsManager._getMacroProfileStore()
    clover = settingsManager.loadFields()["clover"]
    settings = {"fields": ["clover", "clover"], "fields_settings": [clover, {**clover, "mins": 77}]}
    store._migrate_edited_gather_entries(settings, {}, {"clover": {**clover, "leftover": "light"}})
    assert settings["fields_remembered"] == [{}, {"clover": {}}]


def test_a_pattern_that_differs_only_in_case_is_an_edit(profile):
    settingsManager.saveField("pine tree", {**settingsManager.loadFields()["pine tree"], "shape": "pineskirt"})
    settingsManager.setGatherEntryField(0, "rose")
    settingsManager.setGatherEntryField(0, "pine tree")
    settingsManager.updateGatherEntrySetting(0, "pine tree", "shape", "PineSkirt")
    leaveAndReturn(0, "pine tree")
    assert settingsManager.loadGatherEntry(0)["shape"] == "PineSkirt"


def test_an_unchanged_save_keeps_what_the_slot_remembers(profile):
    settingsManager.setGatherEntryField(0, "rose")
    settingsManager.updateGatherEntrySetting(0, "rose", "mins", 77)
    for field in ("clover", "rose"):  # Alt Sync puts the slot on the field's settings
        settingsManager.setGatherEntryField(0, field, restore=False)
    entry = settingsManager.loadGatherEntry(0)
    settingsManager.saveBasicGatherSlot(0, "rose", "rose", False, shift_lock=entry["shift_lock"],
                                        field_drift_compensation=entry["field_drift_compensation"])
    assert leaveAndReturn(0, "rose") == 77


def test_an_unchanged_save_after_save_as_field_defaults_keeps_the_edit(profile):
    settingsManager.setGatherEntryField(0, "rose")
    settingsManager.updateGatherEntrySetting(0, "rose", "mins", 77)
    settingsManager.saveField("rose", settingsManager.loadGatherEntry(0))
    settingsManager.saveGatherEntry(0, "rose", settingsManager.loadGatherEntry(0))
    settingsManager.saveField("rose", {**settingsManager.loadFields()["rose"], "mins": 33})
    assert leaveAndReturn(0, "rose") == 77


def test_changing_a_setting_and_back_is_not_an_edit(profile):
    settingsManager.setGatherEntryField(0, "clover")
    mins = settingsManager.loadGatherEntry(0)["mins"]
    for value in (77, mins):
        settingsManager.saveGatherEntry(0, "clover", {**settingsManager.loadGatherEntry(0), "mins": value})
    settingsManager.saveField("clover", {**settingsManager.loadFields()["clover"], "mins": 33})
    assert leaveAndReturn(0, "clover") == 33


@pytest.mark.parametrize("change", [lambda: settingsManager.addGatherEntry(),
                                    lambda: settingsManager.removeGatherEntry(1, "clover")])
def test_adding_or_removing_a_slot_keeps_an_edit_saved_at_the_same_moment(profile, monkeypatch, change):
    settingsManager.saveProfileSetting("fields", ["clover", "clover", "rose", "rose"])
    settingsManager.setGatherEntryField(2, "rose")
    store = settingsManager._getMacroProfileStore()
    apply_changes = store.apply_changes

    def edit_first(*args):
        monkeypatch.setattr(store, "apply_changes", apply_changes)
        settingsManager.updateGatherEntrySetting(2, "rose", "mins", 77)
        return apply_changes(*args)

    monkeypatch.setattr(store, "apply_changes", edit_first)
    count = change()
    saved = settingsManager.loadSettings()
    assert count == len(saved["fields"]) == len(saved["fields_enabled"]) == len(saved["fields_settings"])
    slot = 2 if count == 5 else 1
    assert settingsManager.loadGatherEntry(slot)["mins"] == 77
    assert leaveAndReturn(slot, "rose") == 77


def test_an_added_slot_starts_from_the_fields_settings(profile):
    settingsManager.saveField("pine tree", {**settingsManager.loadFields()["pine tree"], "mins": 33})
    index = settingsManager.addGatherEntry() - 1
    assert settingsManager.loadGatherEntry(index) == settingsManager.loadFields()["pine tree"]
    assert settingsManager.loadSettings()["fields_enabled"][index] is False


def test_removing_a_slot_is_refused_if_it_moved_or_too_few_would_be_left(profile):
    settingsManager.saveProfileSetting("fields", ["rose", "clover", "bamboo", "rose"])
    with pytest.raises(settingsManager.MacroProfileError):
        settingsManager.removeGatherEntry(0, "clover")
    assert settingsManager.removeGatherEntry(0, "rose") == 3
    assert settingsManager.removeGatherEntry(0, "clover") == 2
    assert settingsManager.removeGatherEntry(0, "bamboo") == 1
    with pytest.raises(settingsManager.MacroProfileError):
        settingsManager.removeGatherEntry(0, "rose")
    assert settingsManager.loadSettings()["fields"] == ["rose"]


def test_a_one_field_gather_list_stays_that_way_when_copied_or_imported(profile):
    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveProfileSetting("fields_enabled", [True])
    exported = settingsManager.exportProfile(settingsManager.getCurrentProfile())
    assert exported[0], exported[1]
    assert settingsManager.importProfileContent(exported[1], "imported")[0]
    assert settingsManager.duplicateProfile(settingsManager.getCurrentProfile(), "copied")[0]
    for name in ("imported", "copied"):
        settingsManager.initializeMacroProfile(name)
        saved = settingsManager.loadMacroProfile(name)["settings"]
        assert saved["fields"] == ["rose"] and saved["fields_enabled"] == [True]


def test_a_slot_shown_for_another_profile_is_left_alone(profile):
    settingsManager.saveProfileSetting("fields", ["rose", "clover", "bamboo", "rose"])
    for change in (lambda: settingsManager.removeGatherEntry(0, "rose", "another"),
                   lambda: settingsManager.moveGatherEntry(0, "rose", 1, "another")):
        with pytest.raises(settingsManager.MacroProfileError):
            change()
    assert settingsManager.loadSettings()["fields"] == ["rose", "clover", "bamboo", "rose"]
    assert settingsManager.removeGatherEntry(0, "rose", settingsManager.getCurrentProfile()) == 3


def test_moving_and_removing_a_slot_takes_everything_saved_for_it_along(profile):
    settingsManager.saveProfileSetting("fields", ["rose", "clover", "rose", "bamboo"])
    settingsManager.saveProfileSetting("fields_enabled", [True, False, False, True])
    settingsManager.saveProfileSetting("task_priority_order", ["slot:2", "collect_wealth_clock", "gather_rose", "slot:0"])
    settingsManager.updateGatherEntrySetting(2, "rose", "mins", 77)
    with pytest.raises(settingsManager.MacroProfileError):
        settingsManager.moveGatherEntry(2, "clover", 0)
    with pytest.raises(settingsManager.MacroProfileError):
        settingsManager.moveGatherEntry(2, "rose", 4)
    assert settingsManager.moveGatherEntry(2, "rose", 0) == 4
    saved = settingsManager.loadSettings()
    assert saved["fields"] == ["rose", "rose", "clover", "bamboo"]
    assert saved["fields_enabled"] == [False, True, False, True]
    assert saved["task_priority_order"] == ["slot:0", "collect_wealth_clock", "gather_rose", "slot:1"]
    # it still gets its edit back after visiting another field
    settingsManager.setGatherEntryField(0, "clover")
    settingsManager.setGatherEntryField(0, "rose")
    assert settingsManager.loadGatherEntry(0)["mins"] == 77
    settingsManager.removeGatherEntry(0, "rose")
    assert settingsManager.loadSettings()["task_priority_order"] == ["collect_wealth_clock", "gather_rose", "slot:0"]


@pytest.mark.parametrize("remembered", ["[None]", "[{'clover': None}]", "[3]", "{'rose': 1}", "[{}]"])
def test_a_damaged_or_short_remembered_list_is_repaired(profile, tmp_path, remembered):
    settingsManager.saveProfileSetting("fields", ["rose", "rose"])
    for slot in (0, 1):
        settingsManager.resetGatherEntry(slot, "rose", {**settingsManager.loadFields()["rose"], "mins": 77})
    folder = tmp_path / "profiles" / "test"
    lines = (folder / "settings.txt").read_text(encoding="utf-8").splitlines()
    (folder / "settings.txt").write_text("\n".join(
        f"fields_remembered={remembered}" if line.startswith("fields_remembered=") else line for line in lines),
        encoding="utf-8")
    (folder / ".migration_version").unlink()  # an imported profile runs every migration
    settingsManager._macro_profile_store = None
    settingsManager.initializeMacroProfile("test")
    assert leaveAndReturn(0, "clover") == settingsManager.loadFields()["clover"]["mins"]
    assert leaveAndReturn(1, "rose") == 77


def test_alt_sync_uses_the_fields_settings_and_keeps_the_slots_own(profile):
    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveGatherEntry(0, "rose", {**settingsManager.loadGatherEntry(0), "mins": 77})
    for field in ("clover", "rose"):
        settingsManager.setGatherEntryField(0, field, restore=False)
        assert settingsManager.loadGatherEntry(0) == settingsManager.loadFields()[field]
    settingsManager.setGatherEntryField(0, "clover")
    settingsManager.setGatherEntryField(0, "rose")
    assert settingsManager.loadGatherEntry(0)["mins"] == 77


@pytest.fixture
def host_message(profile):
    """Sends a message from the host's webhook to an alt's real on_message handler."""
    import ast
    from modules.discord_bot import discordBot

    with open(discordBot.__file__, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    handler = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "on_message")
    handler.decorator_list = []
    env = {**vars(discordBot), "run": SimpleNamespace(value=3)}
    exec(compile(ast.Module(body=[handler], type_ignores=[]), discordBot.__file__, "exec"), env)
    settingsManager.saveGeneralSetting("macro_mode", "alt")
    settingsManager.saveProfileSetting("alt_mode_field", "pine tree")
    discordBot.clear_settings_cache()
    author = SimpleNamespace(bot=True)
    yield lambda text: asyncio.run(env["on_message"](SimpleNamespace(content=text, webhook_id=1, author=author, channel=None)))
    discordBot.clear_settings_cache()


def _use_pattern(shape, **changes):
    field = settingsManager.loadFields()["pine tree"]
    settingsManager.saveField("pine tree", {**field, "shape": shape})
    settingsManager.saveField("pine tree", {**settingsManager.loadFields()["pine tree"], **changes})


@pytest.mark.parametrize("shape", ["e_lol", "fuzzy_ai_gather", "snake"])
def test_an_alt_gathers_with_the_settings_the_host_sent(host_message, shape):
    """The alt went back to what it last used with that pattern, so the host's size and width were ignored."""
    _use_pattern("e_lol", width=2, size="s", mins=7)
    _use_pattern("skillet", width=4)
    host_message('?set AltGatherSettings {"shape": "%s", "size": "l", "width": 7, "distance": 4}' % shape)
    saved = settingsManager.loadFields()["pine tree"]
    assert (saved["shape"], saved["size"], saved["width"], saved["distance"], saved["infinite_gather"]) == (shape, "l", 7, 4, True)
    if shape == "e_lol":
        assert saved["mins"] == 7
    assert saved["pattern_presets"]["skillet"]["width"] == 4


def test_a_pattern_sent_on_its_own_keeps_the_alts_settings_for_it(host_message):
    _use_pattern("e_lol", width=2, size="s")
    _use_pattern("skillet", width=4)
    host_message('?set AltGatherSettings {"shape": "e_lol"}')
    saved = settingsManager.loadFields()["pine tree"]
    assert (saved["shape"], saved["size"], saved["width"], saved["infinite_gather"]) == ("e_lol", "s", 2, True)


def test_a_change_to_every_slot_in_a_field_reaches_the_remembered_ones(profile):
    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveGatherEntry(0, "rose", {**settingsManager.loadGatherEntry(0), "mins": 77, "goo": False})
    settingsManager.setGatherEntryField(0, "clover")
    settingsManager.updateGatherEntries("rose", {"goo": True})
    settingsManager.setGatherEntryField(0, "rose")
    entry = settingsManager.loadGatherEntry(0)
    assert entry["goo"] is True and entry["mins"] == 77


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


def test_ensure_gather_entry_holds_lock_for_read_and_write(profile):
    """Extending gather slots reads and writes under one store lock so concurrent edits survive."""
    import threading

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveProfileSetting("fields_enabled", [True])
    store = settingsManager._getMacroProfileStore()
    entered_read = threading.Event()
    release_read = threading.Event()
    gui_done = threading.Event()
    orig_read = store._read_settings

    def blocking_read(name):
        if threading.current_thread().name == "discord":
            entered_read.set()
            release_read.wait(timeout=5)
        return orig_read(name)

    def gui_edit():
        entry = settingsManager.loadGatherEntry(0)
        settingsManager.saveGatherEntry(0, "rose", {**entry, "mins": 42})
        gui_done.set()

    store._read_settings = blocking_read
    try:
        t_discord = threading.Thread(target=settingsManager.ensureGatherEntry, args=(2,), name="discord")
        t_discord.start()
        assert entered_read.wait(timeout=5)
        t_gui = threading.Thread(target=gui_edit, name="gui")
        t_gui.start()
        assert not gui_done.wait(timeout=0.1)
        release_read.set()
        t_discord.join(timeout=5)
        t_gui.join(timeout=5)
    finally:
        store._read_settings = orig_read

    saved = settingsManager.loadSettings()
    assert len(saved["fields"]) == 3
    assert saved["fields_settings"][0]["mins"] == 42


def test_changing_a_slots_field_keeps_an_edit_saved_meanwhile(profile, monkeypatch):
    """The GUI can save another slot after setGatherEntryField starts and before it takes the lock."""
    settingsManager.saveProfileSetting("fields", ["rose", "pine tree"])
    settingsManager.saveProfileSetting("fields_enabled", [True, True])
    store = settingsManager._getMacroProfileStore()
    apply_changes = store.apply_changes

    def edit_first(*args):
        settingsManager.saveGatherEntry(1, "pine tree", {**settingsManager.loadGatherEntry(1), "mins": 88})
        return apply_changes(*args)

    monkeypatch.setattr(store, "apply_changes", edit_first)
    settingsManager.setGatherEntryField(0, "clover")

    saved = settingsManager.loadSettings()
    assert saved["fields"] == ["clover", "pine tree"]
    assert saved["fields_settings"][1]["mins"] == 88


def test_update_gather_entry_setting_keeps_concurrent_edit_on_same_slot(profile):
    """Updating a single key on a slot holds the store lock and keeps other keys on that slot."""
    import threading

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveGatherEntry(0, "rose", {**settingsManager.loadGatherEntry(0), "mins": 55, "backpack": 80})
    store = settingsManager._getMacroProfileStore()
    entered = threading.Event()
    release = threading.Event()
    gui_done = threading.Event()
    orig_read = store._read_settings

    def blocking_read(name):
        if threading.current_thread().name == "discord" and not entered.is_set():
            entered.set()
            release.wait(timeout=5)
        return orig_read(name)

    def gui_edit():
        entry = settingsManager.loadGatherEntry(0)
        settingsManager.saveGatherEntry(0, "rose", {**entry, "mins": 77})
        gui_done.set()

    store._read_settings = blocking_read
    try:
        t_discord = threading.Thread(
            target=settingsManager.updateGatherEntrySetting,
            args=(0, "rose", "backpack", 95),
            name="discord",
        )
        t_discord.start()
        assert entered.wait(timeout=5)
        t_gui = threading.Thread(target=gui_edit, name="gui")
        t_gui.start()
        assert not gui_done.wait(timeout=0.1)
        release.set()
        t_discord.join(timeout=5)
        t_gui.join(timeout=5)
    finally:
        store._read_settings = orig_read

    entry = settingsManager.loadGatherEntry(0)
    assert entry["backpack"] == 95
    assert entry["mins"] == 77


def test_field_picker_refuses_a_slot_that_moved_and_extends_placeholders_safely(profile):
    """The Discord field picker must not erase a successor slot's override after a removal,
    while still creating an untouched placeholder slot when the list is shorter."""
    from modules.discord_bot.discordBot import _set_gather_slot_field

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveProfileSetting("fields_enabled", [True])
    settingsManager.saveGatherEntry(0, "rose", {**settingsManager.loadGatherEntry(0), "mins": 42})

    # Desktop removed an earlier slot, so slot 0 is now rose instead of clover.
    success, message = _set_gather_slot_field(0, "bamboo", current="clover", allow_extend=False)
    assert not success and "no longer clover" in message
    assert settingsManager.loadSettings()["fields"] == ["rose"]
    assert settingsManager.loadGatherEntry(0)["mins"] == 42

    # Untouched placeholder slot 2 can be extended safely.
    success, message = _set_gather_slot_field(2, "bamboo", current="sunflower", allow_extend=True)
    assert success
    saved = settingsManager.loadSettings()
    assert saved["fields"] == ["rose", "sunflower", "bamboo"]
    assert saved["fields_enabled"] == [True, False, False]

    # A stale placeholder picker refuses if a different field already occupies that slot.
    success, message = _set_gather_slot_field(2, "clover", current="sunflower", allow_extend=True)
    assert not success and "no longer sunflower" in message
    assert settingsManager.loadSettings()["fields"][2] == "bamboo"

    # A placeholder picker with a non-sunflower expected field refuses when the slot is absent.
    success, message = _set_gather_slot_field(4, "clover", current="rose", allow_extend=True)
    assert not success and "no longer rose" in message

    # Direct setGatherEntryField refuses invalid or out-of-range slots unless allow_extend=True.
    from modules.misc.macro_profile import MacroProfileError, MacroProfileValidationError

    with pytest.raises(MacroProfileValidationError):
        settingsManager.setGatherEntryField(-1, "clover")
    with pytest.raises(MacroProfileValidationError):
        settingsManager.setGatherEntryField(True, "clover")
    with pytest.raises(MacroProfileError):
        settingsManager.setGatherEntryField(4, "clover")
    assert len(settingsManager.loadSettings()["fields"]) == 3

    settingsManager.setGatherEntryField(4, "clover", allow_extend=True)
    saved = settingsManager.loadSettings()
    assert len(saved["fields"]) == len(saved["fields_enabled"]) == len(saved["fields_settings"]) == 5


def _save_slot_field_setting(get_cached_settings, get_field_slots):
    """The bot's nested _save_slot_field_setting, with its neighbours replaced."""
    import ast
    from pathlib import Path
    from typing import Optional, Tuple

    from modules.discord_bot import discordBot

    fn_node = next(n for n in ast.walk(ast.parse(Path(discordBot.__file__).read_text(encoding="utf-8")))
                   if isinstance(n, ast.FunctionDef) and n.name == "_save_slot_field_setting")
    ns = {
        "Optional": Optional, "Tuple": Tuple, "settingsManager": settingsManager,
        "get_cached_settings": get_cached_settings, "_get_field_slots": get_field_slots,
        "clear_settings_cache": lambda: None, "_refresh_app": lambda: None,
    }
    exec(compile(ast.Module(body=[fn_node], type_ignores=[]), discordBot.__file__, "exec"), ns)
    return ns["_save_slot_field_setting"]


def test_save_slot_field_setting_does_not_recreate_removed_slot(profile):
    """Editing a slot that was removed on desktop must fail without appending a phantom sunflower slot."""
    settingsManager.saveProfileSetting("fields", ["rose", "clover"])
    settingsManager.saveProfileSetting("fields_enabled", [True, True])
    cached = {"fields": ["rose", "clover", "pine tree"], "fields_enabled": [True, True, True]}

    save = _save_slot_field_setting(
        lambda: dict(cached),
        lambda s: (list(s["fields"]) + ["sunflower"] * max(0, 3 - len(s["fields"])),
                   list(s["fields_enabled"]) + [False] * max(0, 3 - len(s["fields_enabled"]))))

    ok, msg = save(2, "shift_lock", True)
    assert not ok and "no longer pine tree" in msg
    assert settingsManager.loadSettings()["fields"] == ["rose", "clover"]

    # An untouched placeholder slot beyond cached fields still extends cleanly.
    cached["fields"] = ["rose", "clover"]
    cached["fields_enabled"] = [True, True]
    ok, _ = save(2, "shift_lock", True)
    assert ok
    assert settingsManager.loadSettings()["fields"] == ["rose", "clover", "sunflower"]
    assert settingsManager.loadGatherEntry(2)["shift_lock"] is True


@pytest.fixture
def gather_panel(profile, monkeypatch):
    """The real gather panel for slot 1, opened through /settings. No connection is made."""
    from modules.discord_bot import discordBot

    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    bots = []
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    settingsManager.saveProfileSetting("fields", ["rose", "rose", "rose"])
    discordBot.clear_settings_cache()
    discordBot.discordBot("offline", run=None, status=SimpleNamespace(value=""), skipTask=None)

    def interact(callback):
        response = SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(), send_modal=AsyncMock(), is_done=lambda: False)
        discordBot.clear_settings_cache()
        asyncio.run(callback(SimpleNamespace(user=SimpleNamespace(id=1), channel_id=None, message=None, response=response)))
        return response

    def choose(view, placeholder, value):
        select = next(item for item in view.children if getattr(item, "placeholder", None) == placeholder)
        monkeypatch.setattr(type(select), "values", [value])
        return interact(select.callback).edit_message.await_args.kwargs["view"]

    def panel(section):
        # Views need a running loop to be made, so each step runs as its own interaction.
        home = interact(bots[0].tree.get_command("settings").callback).send_message.await_args.kwargs["view"]
        return choose(choose(home, "Choose a settings category", "fields"), "Choose field section", section)

    yield SimpleNamespace(choose=choose, panel=panel)
    discordBot.clear_settings_cache()


SELECTS = [
    ("until", "Return method", "rejoin", "return", "rejoin"),
    ("start", "Start location", "upper right", "start_location", "upper right"),
    ("start", "Start distance", "9", "distance", 9),
    ("pattern", "Pattern dropdown value", "e_lol", "shape", "e_lol"),
]


@pytest.mark.parametrize("moved", [False, True], ids=["same-field", "field-changed"])
@pytest.mark.parametrize("section,placeholder,picked,setting,saved", SELECTS, ids=[select[3] for select in SELECTS])
def test_a_gather_dropdown_only_saves_to_the_field_it_was_opened_for(gather_panel, moved, section, placeholder, picked, setting, saved):
    """Changing the slot's field in the GUI while the menu was open put the choice on the new field."""
    view = gather_panel.panel(section)
    if moved:
        settingsManager.setGatherEntryField(0, "clover")
    before = settingsManager.loadGatherEntry(0)
    assert before[setting] != saved
    gather_panel.choose(view, placeholder, picked)
    after = settingsManager.loadGatherEntry(0)
    assert after == before if moved else after[setting] == saved


def test_placeholder_setting_update_leaves_nothing_behind_on_a_corrupt_fields_file(profile):
    """The sunflower placeholder was saved before the setting update was refused for an unreadable
    fields.txt, so a failed update left an extra slot behind. Both now land in one refused save."""
    import os

    from modules.misc.macro_profile import MacroProfileError

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveProfileSetting("fields_enabled", [True])

    # extend=True never turns an existing slot into a placeholder.
    with pytest.raises(MacroProfileError, match="no longer sunflower"):
        settingsManager.updateGatherEntrySetting(0, "sunflower", "shift_lock", True, extend=True)

    store = settingsManager._getMacroProfileStore()
    fields_path = os.path.join(store._profile_dir(settingsManager.profileName), store.FIELDS_FILE)
    with open(fields_path, "w", encoding="utf-8") as fh:
        fh.write("{not valid json")

    with pytest.raises(MacroProfileError, match="Cannot save"):
        settingsManager.updateGatherEntrySetting(2, "sunflower", "shift_lock", True, extend=True)
    assert settingsManager.loadSettings()["fields"] == ["rose"]

    # The Discord helper reports the refusal and leaves the list untouched as well.
    save = _save_slot_field_setting(
        lambda: {"fields": ["rose"], "fields_enabled": [True]},
        lambda s: (["rose", "sunflower", "sunflower"], [True, False, False]))
    ok, message = save(2, "shift_lock", True)
    assert not ok and "Cannot save" in message
    assert settingsManager.loadSettings()["fields"] == ["rose"]


def test_field_picker_noop_checks_the_slot_as_saved_now(profile):
    """A picker that opened on Rose reported "already Rose" after desktop had changed the slot to Clover."""
    from modules.discord_bot.discordBot import _field_picker_is_noop

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveProfileSetting("fields_enabled", [True])
    assert _field_picker_is_noop(0, True, "rose", "rose")         # a genuinely unchanged slot
    assert not _field_picker_is_noop(0, True, "clover", "rose")   # another field is a change
    # An unsaved slot is shown as its placeholder; choosing that again saves nothing.
    assert _field_picker_is_noop(2, False, "sunflower", "sunflower")

    settingsManager.setGatherEntryField(0, "clover")
    assert not _field_picker_is_noop(0, True, "rose", "rose")     # stale picker: the slot is no longer Rose
    assert _field_picker_is_noop(0, True, "clover", "clover")

    settingsManager.setGatherEntryField(2, "clover", allow_extend=True)
    assert not _field_picker_is_noop(2, False, "sunflower", "sunflower")

    settingsManager.saveProfileSetting("fields", ["clover"])
    assert not _field_picker_is_noop(2, True, "sunflower", "sunflower")  # the slot was removed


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


def test_save_basic_gather_slot_refuses_corrupt_fields_without_creating_slots(profile):
    """A corrupt fields.txt must refuse the Basic form before any placeholder slots are persisted."""
    import os
    from modules.misc.macro_profile import MacroProfileError

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveProfileSetting("fields_enabled", [True])
    store = settingsManager._getMacroProfileStore()
    fields_path = os.path.join(store._profile_dir(settingsManager.profileName), store.FIELDS_FILE)
    with open(fields_path, "w", encoding="utf-8") as fh:
        fh.write("{not valid json")

    with pytest.raises(MacroProfileError):
        settingsManager.saveBasicGatherSlot(
            2,
            "sunflower",
            "sunflower",
            True,
            shift_lock=True,
            field_drift_compensation=False,
            allow_extend=True,
        )
    assert settingsManager.loadSettings()["fields"] == ["rose"]


def test_save_basic_gather_slot_updates_atomically_and_preserves_untouched_flags(profile):
    from modules.misc.macro_profile import MacroProfileError

    settingsManager.saveProfileSetting("fields", ["rose"])
    settingsManager.saveProfileSetting("fields_enabled", [True])

    # Unsaved placeholder slot: extends, enables, and saves changed flags together.
    settingsManager.saveBasicGatherSlot(
        2,
        "sunflower",
        "sunflower",
        True,
        shift_lock=True,
        allow_extend=True,
    )
    settings = settingsManager.loadSettings()
    assert settings["fields"] == ["rose", "sunflower", "sunflower"]
    assert settings["fields_enabled"] == [True, False, True]
    assert settingsManager.loadGatherEntry(2)["shift_lock"] is True

    # Switching field with None flags preserves the target field's existing flags.
    settingsManager.updateGatherEntrySetting(0, "rose", "shift_lock", True)
    settingsManager.saveProfileSetting("fields", ["rose", "clover"])
    store = settingsManager._getMacroProfileStore()
    profile_data = store.load(settingsManager.profileName)["fields"]
    clover_shift = profile_data["clover"]["shift_lock"]
    settingsManager.saveBasicGatherSlot(0, "rose", "clover", False)
    assert settingsManager.loadSettings()["fields"][0] == "clover"
    assert settingsManager.loadSettings()["fields_enabled"][0] is False
    assert settingsManager.loadGatherEntry(0)["shift_lock"] is clover_shift

    # Stale expected_field is refused.
    with pytest.raises(MacroProfileError):
        settingsManager.saveBasicGatherSlot(0, "rose", "bamboo", True)
    assert settingsManager.loadSettings()["fields"][0] == "clover"


MAIN_WEBHOOK = "https://discord.com/api/webhooks/1/main"
REPORTS_WEBHOOK = "https://discord.com/api/webhooks/2/reports"


@pytest.mark.parametrize("category, routes, enableWebhook, expected", [
    ("macro_status", {"route_macro_status": "123"}, True, MAIN_WEBHOOK),
    ("macro_status", {"route_macro_status": "123"}, False, ""),
    # an hourly report is sent as "reports", so it goes to that webhook before the default one
    ("reports", {"route_hourly_reports": "123", "route_final_reports": REPORTS_WEBHOOK}, True, REPORTS_WEBHOOK),
    # the stream link opens the user's screen, so it stays where they put it
    ("stream", {"route_stream": "123"}, True, ""),
])
def test_bot_messages_carry_the_webhook_to_use_if_discord_refuses_the_bot(category, routes, enableWebhook, expected):
    from queue import Queue
    from modules.logging.log import build_route_settings, log

    settings = {"discord_delivery_mode": "both", "discord_bot_token": "token", **routes}
    queue = Queue()
    logger = log(Queue(), enableWebhook, MAIN_WEBHOOK, False, discordMessageQueue=queue,
                 enableDiscordBot=not enableWebhook, routeSettings=build_route_settings(settings))
    logger.webhook("Title", "", "purple", route_category=category)
    data = queue.get_nowait()
    assert (data["channel_id"], data["fallback_webhook"]) == ("123", expected)


@pytest.mark.parametrize("route", ["route_system", "route_stream"])  # Config sets System, which covers streams
def test_a_stream_link_is_not_sent_to_the_default_webhook_when_its_channel_needs_a_bot(capsys, route):
    from queue import Queue
    from modules.logging.log import build_route_settings, log

    settings = {"discord_delivery_mode": "both", route: "123"}
    botQueue = Queue()
    logger = log(Queue(), True, MAIN_WEBHOOK, False, discordMessageQueue=botQueue,
                 routeSettings=build_route_settings(settings))
    logger.webhookQueue.add_to_queue = lambda data: pytest.fail("the private link must not fall back to a webhook")
    logger.webhook("Stream Started", "Stream URL: https://example.invalid/screen", "purple", route_category="stream")
    assert botQueue.empty()
    assert "Discord bot is off" in capsys.readouterr().out


def test_a_stream_link_still_uses_the_webhook_in_webhook_only_mode():
    from queue import Queue
    from modules.logging.log import build_route_settings, log

    # The channel ID is a leftover from another mode; webhook-only is the chosen mode,
    # so the link goes to the default webhook as it did before.
    settings = {"discord_delivery_mode": "webhook", "webhook_link": MAIN_WEBHOOK, "route_system": "123"}
    logger = log(Queue(), True, MAIN_WEBHOOK, False, routeSettings=build_route_settings(settings))
    sent = []
    logger.webhookQueue.add_to_queue = sent.append
    logger.webhook("Stream Started", "Stream URL: https://example.invalid/screen", "purple", route_category="stream")
    assert [data["url"] for data in sent] == [MAIN_WEBHOOK]


def test_a_stream_notice_without_a_link_still_uses_the_default_webhook():
    from queue import Queue
    from modules.logging.log import build_route_settings, log

    settings = {"discord_delivery_mode": "both", "route_system": "123"}
    logger = log(Queue(), True, MAIN_WEBHOOK, False, discordMessageQueue=Queue(),
                 routeSettings=build_route_settings(settings))
    sent = []
    logger.webhookQueue.add_to_queue = sent.append
    logger.webhook("", "Starting Stream...", "light blue", route_category="stream")
    assert [data["url"] for data in sent] == [MAIN_WEBHOOK]


@pytest.mark.parametrize("screenshot", [None, "screen"])
def test_a_bot_message_dropped_for_a_full_queue_says_so(capsys, screenshot):
    from queue import Queue
    from modules.logging.log import build_route_settings, log

    settings = {"discord_delivery_mode": "discord_bot", "discord_bot_token": "token", "route_default": "123"}
    logger = log(Queue(), False, "", True, discordMessageQueue=Queue(), enableDiscordBot=True,
                 routeSettings=build_route_settings(settings))
    logger.MAX_BOT_QUEUE_BACKLOG = 0
    logger.webhook("Title", "body", "purple", screenshot)
    assert capsys.readouterr().out.count("queue is full. Skipping message: Title body") == 1


def test_fallback_webhook_queue_refuses_new_work_when_full():
    from modules.discord_bot import discordBot as module

    held = 0
    try:
        while module._fallbackSlots.acquire(blocking=False):
            held += 1
        assert module._queue_fallback({"title": "dropped"}) is False
    finally:
        for _ in range(held):
            module._fallbackSlots.release()


def test_a_sent_fallback_makes_room_for_the_next(monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from modules.discord_bot import discordBot as module

    data = {
        "fallback_webhook": MAIN_WEBHOOK, "title": "T", "desc": "", "time": "10:00:00", "color": "FFFFFF",
        "imagePath": None, "ping_user_id": None, "time_format": 24, "fields": None,
    }

    def refused(*args):
        raise OSError("no connection")

    monkeypatch.setattr(module, "_fallbackSlots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(module.logWebhook, "webhook", refused)
    for _ in range(3):
        with ThreadPoolExecutor(max_workers=1) as worker:
            monkeypatch.setattr(module, "_fallbackExecutor", worker)
            assert module._queue_fallback(data)


def _runBotMessage(monkeypatch, error, image, send):
    """Run the bot's real message loop on one queued message whose channel raises error."""
    import asyncio
    from queue import Queue
    from modules.discord_bot import discordBot as module

    class Channel:
        async def send(self, **kwargs):
            raise error

    def run(self, *args, **kwargs):
        # on_ready starts the loops; take the message loop out of its closure instead of logging in
        loops.extend(cell.cell_contents for cell in self.on_ready.__closure__
                     if getattr(cell.cell_contents, "__name__", "") == "process_discord_messages")

    class Idle(BaseException):
        """The message loop never returns, so it ends here when it goes back to sleep with nothing queued."""

    async def sleep(delay):
        if queue.empty():
            raise Idle

    async def drain():
        monkeypatch.setattr(asyncio, "sleep", sleep)
        with pytest.raises(Idle):
            await loops[0]()

    loops, queue = [], Queue()
    queue.put({"channel_id": "123", "title": "Hourly Report", "desc": "", "time": "10:00:00", "color": "FFFFFF",
               "ping_user_id": None, "time_format": 24, "fields": None, "fallback_webhook": MAIN_WEBHOOK,
               "imagePath": str(image), "_temporaryImage": str(image)})
    monkeypatch.setattr(module.logWebhook, "webhook", send)
    monkeypatch.setattr(module.commands.Bot, "get_channel", lambda self, channelId: Channel())
    monkeypatch.setattr(module.commands.Bot, "run", run)
    module.discordBot("token", None, None, None, discord_message_queue=queue)
    asyncio.run(drain())
    assert queue.empty()
    return queue


def test_a_refused_message_goes_through_the_webhook_without_holding_up_the_queue(monkeypatch, tmp_path):
    import threading
    import time
    import discord
    from types import SimpleNamespace

    image = tmp_path / "copy.png"
    image.write_bytes(b"image")
    release, sent = threading.Event(), []

    def slowSend(url, title, desc, *args):
        release.wait(10)
        sent.append((url, title, image.exists()))

    refusal = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Access")
    _runBotMessage(monkeypatch, refusal, image, slowSend)
    # the message loop has moved on while the webhook is still sending
    assert sent == [] and image.exists()
    release.set()
    deadline = time.time() + 5
    while image.exists() and time.time() < deadline:
        time.sleep(0.01)
    assert sent == [(MAIN_WEBHOOK, "Hourly Report", True)]
    assert not image.exists()


def test_a_timeout_is_not_resent(monkeypatch, tmp_path):
    """The bot's message may have been posted before the timeout, so sending it again could double it."""
    import asyncio

    sent = []
    _runBotMessage(monkeypatch, asyncio.TimeoutError(), tmp_path / "gone.png", lambda *args: sent.append(args))
    assert sent == []


def test_macromode_refreshes_the_app(monkeypatch):
    """The command called a web UI function from the bot's own process, where no page is connected."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from modules.discord_bot import discordBot

    bots, saved = [], []
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda self, _token: bots.append(self))
    monkeypatch.setattr(discordBot, "update_setting", lambda key, value: saved.append((key, value)) or (True, "ok"))
    updateGUI = SimpleNamespace(value=0)
    discordBot.discordBot("token", None, None, None, updateGUI=updateGUI)
    interaction = MagicMock()
    interaction.response.send_message = AsyncMock()

    asyncio.run(bots[0].tree.get_command("macromode").callback(interaction, "field"))

    assert saved == [("macro_mode", "field")]
    assert updateGUI.value == 1


def test_a_closing_app_waits_for_the_fallback_webhook(monkeypatch, tmp_path):
    import threading
    import discord

    image = tmp_path / "report.png"
    image.write_bytes(b"png")
    release = threading.Event()
    refusal = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Access")
    queue = _runBotMessage(monkeypatch, refusal, image, lambda *args: release.wait(10))
    assert queue.unfinished_tasks == 1  # the app's join() is still waiting
    release.set()
    waiting = threading.Thread(target=queue.join, daemon=True)
    waiting.start()
    waiting.join(10)
    assert queue.unfinished_tasks == 0


@pytest.fixture
def discord_app(profile, monkeypatch):
    """The bot's commands and settings panel on a real profile, with the app's refresh request. No connection is made."""
    from modules.discord_bot import discordBot

    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    bots, updateGUI = [], SimpleNamespace(value=0)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    discordBot.clear_settings_cache()
    standby = SimpleNamespace(active=False)
    discordBot.discordBot("offline", run=SimpleNamespace(value=3), status=SimpleNamespace(value=""), skipTask=None, updateGUI=updateGUI, standby_state=standby,
                          stream_control_queue=Queue())

    def interact(callback, *args):
        response = SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(), send_modal=AsyncMock(), is_done=lambda: False,
                                   defer=AsyncMock(), followup=SimpleNamespace(send=AsyncMock()))
        asyncio.run(callback(SimpleNamespace(user=SimpleNamespace(id=1), channel_id=None, message=None, response=response, followup=response.followup), *args))
        return response

    def choose(view, placeholder, *values):
        select = next(item for item in view.children if getattr(item, "placeholder", None) == placeholder)
        monkeypatch.setattr(type(select), "values", list(values))
        return interact(select.callback).edit_message.await_args.kwargs["view"]

    yield SimpleNamespace(command=lambda name, *args: interact(bots[0].tree.get_command(name).callback, *args),
                          choose=choose, interact=interact, updateGUI=updateGUI, tree=bots[0].tree, standby=standby)
    discordBot.clear_settings_cache()


def test_cooldownreset_offers_what_is_waiting_and_resets_it(discord_app, monkeypatch, tmp_path):
    from modules.discord_bot import discordBot

    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(settingsManager, "loadUserText", lambda name: "3600")
    for name in ("wind_shrine", "memory_match"):
        settingsManager.saveProfileSetting(name, True)
    timings = settingsManager.getUserDataPath("timings.txt")
    settingsManager.saveSettingFile("wind_shrine", time.time(), timings)
    settingsManager.saveSettingFile("memory_match", 0, timings)
    discordBot.clear_settings_cache()

    choices = asyncio.run(discord_app.tree.get_command("cooldownreset")._params["item"].autocomplete(None, "wind s"))
    assert [(choice.name, choice.value) for choice in choices] == [("Wind Shrine", "wind_shrine")]
    assert asyncio.run(discord_app.tree.get_command("cooldownreset")._params["item"].autocomplete(None, "memory")) == []

    reply = discord_app.command("cooldownreset", "wind_shrine").send_message.await_args.args[0]
    assert "Reset Wind Shrine" in reply
    assert settingsManager.readSettingsFile(timings)["wind_shrine"] == 0


@pytest.mark.parametrize("typed", ["boosting", "Boosting"])
@pytest.mark.parametrize("saved, refusal", [
    ({"discord_permission_profile_access_ids": "1"}, "no Discord bot set up"),
    ({"discord_bot_token": "abc", "discord_delivery_mode": "webhook", "discord_permission_profile_access_ids": "1"}, "no Discord bot set up"),
    ({"discord_bot_token": "abc", "discord_permission_profile_access_ids": "2"}, "couldn't switch back"),
    ({"discord_bot_token": "abc", "discord_delivery_mode": "both"}, "couldn't switch back"),
    ({"discord_bot_token": "abc", "discord_delivery_mode": "both", "discord_permission_profile_access_ids": "1, 2"}, None),
], ids=["no token", "webhook only", "not allowed there", "blank profile access", "bot set up"])
def test_swapprofile_refuses_a_profile_you_could_not_leave_again(discord_app, monkeypatch, tmp_path, saved, refusal, typed):
    """A new profile has no bot token, so the app stopped the bot and nobody could switch back from Discord."""
    settingsManager.initializeMacroProfile("boosting")
    settingsManager.initializeMacroProfile("test")
    with monkeypatch.context() as patch:
        patch.setattr(settingsManager, "profileName", "boosting")
        for key, value in saved.items():
            settingsManager.saveGeneralSetting(key, value)
    switches = []
    monkeypatch.setattr(settingsManager, "switchProfile", lambda name: (switches.append(name), (True, "Switched"))[1])
    reply = discord_app.command("swapprofile", typed).send_message.await_args.args[0]
    assert switches == ([] if refusal else ["boosting"])
    assert (refusal or "Switched") in reply


def test_interactivereport_says_at_once_that_standby_is_on(discord_app):
    discord_app.standby.active = True
    reply = discord_app.command("interactivereport").send_message.await_args.args[0]
    assert "standby" in reply


@pytest.mark.parametrize("saved", [
    "https://x.trycloudflare.com/?k=VIDEO&r=REPORT",
    "https://x.trycloudflare.com/report?k=REPORT",
], ids=["video on", "report only"])
def test_interactivereport_never_gives_out_the_video_key(discord_app, monkeypatch, tmp_path, saved):
    from modules.discord_bot import discordBot

    monkeypatch.setattr(discordBot, "__file__", str(tmp_path / "modules" / "discord_bot" / "discordBot.py"))
    (tmp_path / "stream_url.txt").write_text(saved)
    reply = discord_app.command("interactivereport").followup.send.await_args.args[0]
    assert reply.endswith("https://x.trycloudflare.com/report?k=REPORT")


def test_help_fields_fit_a_discord_embed(discord_app):
    embed = discord_app.command("help").send_message.await_args.kwargs["embed"]
    assert all(len(field.value) <= 1024 for field in embed.fields) and len(embed) <= 6000


@pytest.mark.parametrize("command", [
    ("quest", "polar_bear", "true"), ("collectible", "glue", "true"), ("mob", "ladybug", "true"),
    ("field", "rose", "true"), ("swapfield", "rose", "clover"), ("enablegoo", "rose"), ("disablegoo", "rose"),
    ("privateserver", "https://www.roblox.com/share?code=1&type=Server"),
    ("backupserver", 2, "https://www.roblox.com/share?code=1&type=Server"),
], ids=lambda command: command[0])
@pytest.mark.parametrize("save_fails", [False, True], ids=["saved", "failed"])
def test_a_setting_changed_from_discord_shows_in_the_app(discord_app, monkeypatch, command, save_fails):
    """The app kept the old switch, because these commands never asked it to refresh."""
    settingsManager.saveProfileSetting("fields", ["rose", "rose", "rose"])
    if save_fails:
        def fail(*args, **kwargs):
            raise OSError("disk full")
        monkeypatch.setattr(settingsManager, "saveGeneralSetting", fail)
        monkeypatch.setattr(settingsManager, "setGatherEntryField", fail)
        monkeypatch.setattr(settingsManager, "updateGatherEntries", fail)
    discord_app.command(*command)
    assert discord_app.updateGUI.value == (0 if save_fails else 1)


def reply_to(discord_app, *command):
    from modules.discord_bot import discordBot

    discordBot.clear_settings_cache()
    return discord_app.command(*command).send_message.await_args.args[0]


def test_every_task_with_a_switch_can_be_turned_on_from_discord(discord_app):
    """New tasks were added to the macro without a way to switch them from a phone."""
    from modules.misc.settings_defaults import DEFAULT_PROFILE_SETTINGS

    renamed = {"collect_sprouts": "sprouts_enable", "collect_sticker_sprout": "sticker_sprout_watch"}
    home = discord_app.command("settings").send_message.await_args.kwargs["view"]
    offered = set()
    for category in ("quests", "collectibles", "beesmas", "mobs", "badges", "utility"):
        select = discord_app.choose(home, "Choose a settings category", category).children[0]
        assert len(select.options) <= 25
        offered.update(option.value for option in select.options)
    for task in DEFAULT_PROFILE_SETTINGS["task_priority_order"]:
        kind, _, name = task.partition("_")
        if kind != "gather":
            assert {task, renamed.get(task), name, f"{name}_quest", f"{name}_badge"} & offered, task


@pytest.mark.parametrize("typed, key", [
    ("wealth_clock", "wealth_clock"), ("blueberry", "blueberry_dispenser"), ("Royal Jelly", "royal_jelly_dispenser"),
    ("honeystorm", "honeystorm"), ("Honey Storm", "honeystorm"), ("wind_shrine", "wind_shrine"),
    ("Sprouts", "sprouts_enable"), ("robo_pass", "robo_pass_dispenser"), ("gummy beacon", "gummy_beacon"),
])
def test_collectible_takes_every_collectible_and_the_old_short_names(discord_app, typed, key):
    assert "✅" in reply_to(discord_app, "collectible", typed, "true")
    assert settingsManager.loadAllSettings()[key] is True


@pytest.mark.parametrize("name, value, key, saved", [
    ("rejoin_every", "2.5", "rejoin_every", 2.5), ("Rejoin every", "3", "rejoin_every", 3),
    ("rejoin", "every 4", "rejoin_every", 4),  # how "fuzz!setting rejoin every 4" is split
    ("gather_boosted", "off", "gather_boosted", False), ("auto_field_boost", "on", "Auto_Field_Boost", True),
])
def test_setting_changes_a_switch_or_a_number(discord_app, name, value, key, saved):
    assert "is now" in reply_to(discord_app, "setting", name, value)
    assert settingsManager.loadAllSettings()[key] == saved
    assert discord_app.updateGUI.value == 1


@pytest.mark.parametrize("name, value, reply", [
    ("discord_bot", "off", "No setting called"), ("discord_bot_token", "x", "No setting called"),
    ("enable_stream", "on", "No setting called"), ("sprinkler_slot", "2", "No setting called"),
    ("rejoin_every", "soon", "Enter a number"), ("rejoin_every", "nan", "Enter a number"), ("rejoin_every", "-1", "Must be >= 0"),
    ("movespeed", "0", "Must be >= 1"), ("bees", "2.5", "whole number"), ("gather_boosted", "maybe", "Invalid value"),
    ("max_cannon_attempts", "99", "between 0 and 25"), ("stick_bug_amulet", "150", "Must be <= 99"), ("AFB_rebuff", "0", "Must be >= 0.1"),
])
def test_setting_refuses_what_it_should_not_save(discord_app, name, value, reply):
    before = settingsManager.loadAllSettings()
    assert reply in reply_to(discord_app, "setting", name, value)
    assert settingsManager.loadAllSettings() == before and discord_app.updateGUI.value == 0


def test_setting_leaves_out_what_would_break_when_changed_alone(discord_app):
    for name in ("planters_mode", "hive_number", "alt_mode_field_pending", "font_scale", "auto_planters_collect_auto", "auto_planters_collect_full",
                 "mondo_loot_times", "sprouts_pattern_width", "tad_alt_gather_width", "tad_alt_gather_turn_times", "tad_alt_gather_distance",
                 "report_history_sessions", "report_history_hours", "main_boosted_field_time", "field_alt_move_time", "attempts", "enable_webhook",
                 "planter_hotbar_paper_slot", "webhook_time_format", "stream_fps", "target_sense_hit_wait"):
        assert name in settingsManager.loadAllSettings(), name
        assert "No setting called" in reply_to(discord_app, "setting", name), name


def test_setting_takes_decimals_where_the_app_does(discord_app):
    import re
    from pathlib import Path

    pages = [path.read_text(encoding="utf-8") for path in Path("webapp").rglob("*") if path.suffix in (".html", ".js")]
    boxes = {name for page in pages for name in re.findall(r'settingTextbox\("(\w+)",.*?"float"', page)}
    assert {"rejoin_every", "AFB_rebuff"} <= boxes
    # a field's own settings aren't in the profile
    for name in boxes & set(settingsManager.loadAllSettings()) | {"auto_planters_collect_every", "manual_planters_collect_every"}:
        assert "is now 2.5" in reply_to(discord_app, "setting", name, "2.5"), name


def test_setting_shows_the_value_and_finds_names_by_their_words(discord_app):
    settingsManager.saveGeneralSetting("rejoin_every", 4)
    assert reply_to(discord_app, "setting", "rejoin_every") == "**Rejoin every** is 4."
    suggest = discord_app.tree.get_command("setting")._params["setting"].autocomplete
    assert ("Rejoin every", "rejoin_every") in [(choice.name, choice.value) for choice in asyncio.run(suggest(None, "every rejoin"))]
    assert len(asyncio.run(suggest(None, ""))) == 25


def test_backup_servers_can_be_shown_set_and_cleared_privately(discord_app):
    def reply(*args):
        sent = discord_app.command("backupserver", *args).send_message.await_args
        assert sent.kwargs["ephemeral"]
        return sent.args[0]

    link = "https://www.roblox.com/share?code=1&type=Server"
    assert reply().count("Not set") == 3
    assert link in reply(2, link)
    assert settingsManager.loadAllSettings()["fallback_private_server_link_2"] == link
    assert reply(2, None) == f"**Backup server 2:** {link}"
    assert "Choose" in reply(None, "none")
    assert "cleared" in reply(2, "None")
    assert settingsManager.loadAllSettings()["fallback_private_server_link_2"] == ""


def test_field_turns_off_every_slot_with_that_field(discord_app):
    """Only the first slot was turned off, so the macro kept gathering there."""
    settingsManager.saveProfileSetting("fields", ["pine tree", "rose", "pine tree"])
    settingsManager.saveProfileSetting("fields_enabled", [True, True, True])
    discord_app.command("field", "pine_tree", "false")
    assert settingsManager.loadAllSettings()["fields_enabled"] == [False, True, False]
    discord_app.command("field", "pine tree", "true")
    assert settingsManager.loadAllSettings()["fields_enabled"] == [True, True, False]
    settingsManager.saveProfileSetting("fields_enabled", [False, True, True])
    assert "(gather 3)" in discord_app.command("field", "pine tree", "true").send_message.await_args.args[0]
    assert settingsManager.loadAllSettings()["fields_enabled"] == [False, True, True]  # already on, so not twice
    suggest = discord_app.tree.get_command("field")._params["field"].autocomplete
    assert [choice.value for choice in asyncio.run(suggest(None, ""))] == ["pine_tree", "rose"]


def test_quest_takes_a_name_with_a_space(discord_app):
    discord_app.command("quest", "Polar Bear", "true")
    assert settingsManager.loadAllSettings()["polar_bear_quest"] is True


@pytest.mark.parametrize("always_rejoin, key", [(True, "preferred_hive_slot"), (False, "hive_number")])
def test_hiveslot_changes_the_slot_the_macro_uses(discord_app, always_rejoin, key):
    settingsManager.saveGeneralSetting("always_rejoin", always_rejoin)
    before = settingsManager.loadAllSettings()
    reply = discord_app.command("hiveslot", 5).send_message.await_args.args[0]
    after = settingsManager.loadAllSettings()
    assert "✅" in reply and {name for name in after if after[name] != before[name]} == {key} and after[key] == 5


def test_privateserver_none_clears_the_link(discord_app):
    settingsManager.saveGeneralSetting("private_server_link", "https://www.roblox.com/share?code=1&type=Server")
    reply = discord_app.command("privateserver", "None").send_message.await_args.args[0]
    assert "cleared" in reply and settingsManager.loadAllSettings()["private_server_link"] == ""


def test_help_lists_the_backup_server_command(discord_app):
    embed = discord_app.command("help").send_message.await_args.kwargs["embed"]
    assert any("`/backupserver" in field.value for field in embed.fields)


def test_help_lists_every_command(discord_app):
    embed = discord_app.command("help").send_message.await_args.kwargs["embed"]
    listed = "".join(field.value for field in embed.fields)
    missing = {command.name for command in discord_app.tree.get_commands()} - set(re.findall(r"`/(\w+)", listed))
    assert missing <= {"help", "bee"}  # /bee is only needed, and then listed, in prefix mode: slash mode has buttons


@pytest.mark.parametrize("command,key,updated,confirmation", [
    (("field", "clover", "true"), "fields_enabled", [True, True, False], "✅ Enabled field: Clover"),
    (("field", "rose", "false"), "fields_enabled", [False, False, False], "✅ Disabled field: Rose"),
    (("macromode", "field"), "macro_mode", "field", "🔄 Macro mode set to Field!\n✅ Successfully updated macro_mode to field"),
], ids=["enable", "disable", "mode"])
@pytest.mark.parametrize("save_fails", [False, True], ids=["saved", "failed"])
def test_command_reply_and_cache_match_the_save(discord_app, monkeypatch, command, key, updated, confirmation, save_fails):
    from modules.discord_bot import discordBot

    settingsManager.saveProfileSetting("fields", ["rose", "clover", "sunflower"])
    settingsManager.saveProfileSetting("fields_enabled", [True, False, False])
    before = settingsManager.loadAllSettings()[key]
    cached = discordBot.get_cached_settings()
    if save_fails:
        def fail(setting, value):
            raise PermissionError(13, "Permission denied", "/Users/private/profiles/test/.macro_profile_123.tmp")
        monkeypatch.setattr(settingsManager, "saveGeneralSetting", fail)

    response = discord_app.command(*command)

    failure = "❌ Could not save the field setting." if key == "fields_enabled" else "❌ Could not save the macro mode."
    response.send_message.assert_awaited_once_with(failure if save_fails else confirmation)
    assert discord_app.updateGUI.value == (0 if save_fails else 1)
    if save_fails:
        assert cached[key] == before
    expected = before if save_fails else updated
    assert discordBot.get_cached_settings()[key] == settingsManager.loadAllSettings()[key] == expected


@pytest.mark.parametrize("task, position, expected", [
    ("kill_mantis", 1, ["kill_mantis", "kill_spider", "kill_ladybug", "collect_wealth_clock"]),
    ("Kill: Ladybug", 2, ["collect_wealth_clock", "kill_spider", "kill_ladybug", "kill_mantis"]),
    ("kill_ladybug", 3, ["collect_wealth_clock", "kill_spider", "kill_mantis", "kill_ladybug"]),
    ("kill_ladybug", 1, None),  # already there
    ("kill_ladybug", 4, None),
    ("kill_ladybug", 0, None),
    ("kill_spider", 1, None),  # off, so /tasklist does not show it
])
def test_movetask_moves_a_task_among_the_enabled_ones(discord_app, task, position, expected):
    before = ["kill_ladybug", "kill_spider", "collect_wealth_clock", "kill_mantis"]
    for key, value in {"task_priority_order": before, "ladybug": True, "spider": False, "wealth_clock": True, "mantis": True}.items():
        settingsManager.saveGeneralSetting(key, value)
    others = [t for t in settingsManager.loadAllSettings()["task_priority_order"] if t not in before]
    discord_app.command("movetask", task, position)
    order = settingsManager.loadAllSettings()["task_priority_order"]
    assert [t for t in order if t in before] == (expected or before)
    assert [t for t in order if t not in before] == others


@pytest.mark.parametrize("task, position, expected", [
    ("slot:2", 3, ["slot:1", "collect_wealth_clock", "gather_rose", "slot:2"]),
    ("gather_rose", 1, ["slot:1", "gather_rose", "slot:2", "collect_wealth_clock"]),
    ("Collect: Wealth Clock", 1, ["slot:1", "collect_wealth_clock", "slot:2", "gather_rose"]),
    ("slot:1", 1, None),  # that gather is off
])
def test_movetask_keeps_every_gather_with_its_own_place(discord_app, task, position, expected):
    before = ["slot:1", "slot:2", "collect_wealth_clock", "gather_rose"]
    saved = {"fields": ["rose", "clover", "rose"], "fields_enabled": [True, False, True],
             "wealth_clock": True, "task_priority_order": before}
    for key, value in saved.items():
        settingsManager.saveGeneralSetting(key, value)
    discord_app.command("movetask", task, position)
    order = settingsManager.loadAllSettings()["task_priority_order"]
    assert [t for t in order if t in before] == (expected or before)


def test_movetask_says_when_the_order_was_not_saved(discord_app, monkeypatch):
    def fail(setting, value):
        raise OSError("disk full")
    settingsManager.saveGeneralSetting("ladybug", True)
    monkeypatch.setattr(settingsManager, "saveGeneralSetting", fail)
    reply = discord_app.command("movetask", "kill_ladybug", 1).send_message.await_args.args[0]
    assert reply == "❌ Could not save the task order."
    assert discord_app.updateGUI.value == 0


def test_the_settings_panel_refreshes_the_app(discord_app):
    home = discord_app.command("settings").send_message.await_args.kwargs["view"]
    pages = {}
    for page in ("fields", "quests", "utility"):
        pages[page] = discord_app.choose(home, "Choose a settings category", page)
    assert discord_app.updateGUI.value == 0
    start = discord_app.choose(pages["fields"], "Choose field section", "start")
    for view, choice in [
        (pages["quests"], ("Select enabled quests", "polar_bear_quest")),
        (pages["utility"], ("Select enabled utility tasks", "blender")),
        (start, ("Start distance", "9")),
        (pages["fields"], ("Set field", "clover")),
    ]:
        discord_app.updateGUI.value = 0
        discord_app.choose(view, *choice)
        assert discord_app.updateGUI.value == 1, choice


# ------------------------------- Auto Gifted Basic Bee: keep or reroll -------------------------------

def innerBotFunctions(bot):
    """The functions and classes discordBot() defines, found through the closures its on_ready keeps."""
    import inspect

    found, seen, cells = {}, set(), list(bot.on_ready.__closure__ or [])
    while cells:
        cell = cells.pop()
        try:
            value = cell.cell_contents
        except ValueError:
            continue
        if id(value) in seen:
            continue
        seen.add(id(value))
        if inspect.isfunction(value) or inspect.isclass(value):
            found[value.__name__] = value
            methods = vars(value).values() if inspect.isclass(value) else (value,)
            cells.extend(cell for method in methods if inspect.isfunction(method) for cell in (method.__closure__ or []))
    return found


def botWithoutLogin(monkeypatch, **kwargs):
    from modules.discord_bot import discordBot as module

    monkeypatch.setattr(module, "_patch_discord_response_footers", lambda _response_class: None)
    bots = []
    monkeypatch.setattr(module.commands.Bot, "run", lambda bot, token: bots.append(bot))
    module.discordBot("offline", run=None, status=SimpleNamespace(value=""), skipTask=None, **kwargs)
    return bots[0]


@pytest.fixture(name="beeBot")
def beeBotFixture(monkeypatch):
    """The bot's real handling of the bee tool's question, without a Discord connection."""
    from queue import Queue
    from modules.discord_bot import discordBot as module

    shared, queue = beeSlot(""), Queue()
    inner = innerBotFunctions(botWithoutLogin(monkeypatch, bee_command=shared, discord_message_queue=queue))
    return SimpleNamespace(module=module, shared=shared, queue=queue, loop=inner["process_discord_messages"],
                           answer=inner["answer_bee_prompt"], view=inner["BeePromptView"], close=inner["close_bee_prompt"])


def beeSlot(value=""):
    """The value the app's manager shares between the bee tool and the bot."""
    from modules.controls.bee_prompt_slot import BeePromptSlot

    slot = BeePromptSlot()
    slot.value = value
    return slot


def beeQuestion(queue, prompt_id):
    """The message the real logger queues for the bot when the tool asks keep or reroll."""
    from queue import Queue
    from modules.logging.log import build_route_settings, log

    # "both": the bot message would carry a webhook to fall back to
    settings = {"discord_delivery_mode": "both", "discord_bot_token": "token", "route_default": "123"}
    logger = log(Queue(), True, MAIN_WEBHOOK, False, discordMessageQueue=queue, routeSettings=build_route_settings(settings))
    logger.webhook("Auto Gifted Basic Bee", "Gifted Basic Bee detected.\nPress **Keep the bee** to keep it and stop, or **Reroll** to continue rerolling.",
                   "purple", route_category="default", extra={"_beePrompt": prompt_id})


class BeeChannel:
    def __init__(self, error=None):
        self.error, self.posted, self.message = error, [], SimpleNamespace(edit=AsyncMock())

    async def send(self, **kwargs):
        if self.error:
            raise self.error
        self.posted.append(kwargs)
        return self.message


def runMessageLoop(beeBot, monkeypatch, channel):
    """Run the bot's real message loop on what is queued, with one channel standing in for Discord."""
    from modules.discord_bot import discordBot as module

    class Idle(BaseException):
        """The loop never returns, so it ends here when it goes back to sleep with nothing queued."""

    async def sleep(delay):
        if beeBot.queue.empty():
            raise Idle

    async def drain():
        monkeypatch.setattr(asyncio, "sleep", sleep)
        with pytest.raises(Idle):
            await beeBot.loop()

    monkeypatch.setattr(module.commands.Bot, "get_channel", lambda self, channelId: channel)
    asyncio.run(drain())
    assert beeBot.queue.empty()


def pressBeeButton(beeBot, monkeypatch, button, user_id, allowed):
    interaction = SimpleNamespace(user=SimpleNamespace(id=user_id), response=SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock(), is_done=lambda: False))
    from modules.discord_bot import discordBot as module
    monkeypatch.setattr(module, "get_cached_settings", lambda: {"discord_permission_task_interrupt_ids": allowed})
    asyncio.run(button.callback(interaction))
    return interaction


@pytest.mark.parametrize("before, after", [("waiting:7", "sent:7"), ("closed:7", "closed:7")], ids=["tool-waiting", "tool-gave-up"])
def test_the_bee_question_is_posted_with_a_keep_button_and_a_reroll_button(beeBot, monkeypatch, before, after):
    import discord

    beeBot.shared.value = before
    beeQuestion(beeBot.queue, 7)
    channel = BeeChannel()
    runMessageLoop(beeBot, monkeypatch, channel)
    (posted,) = channel.posted
    buttons = posted["view"].children
    assert [(b.label, b.style) for b in buttons] == [("Keep the bee", discord.ButtonStyle.success), ("Reroll", discord.ButtonStyle.danger)]
    assert "Keep the bee" in posted["embed"].description and "_beePrompt" not in str(posted["embed"].to_dict())
    assert beeBot.shared.value == after


def test_only_task_interrupt_users_may_answer_and_a_second_press_is_ignored(beeBot, monkeypatch):
    beeBot.shared.value = "sent:7"
    keep, reroll = beeBot.view(7).children

    refused = pressBeeButton(beeBot, monkeypatch, keep, user_id=1, allowed="2")
    refused.response.send_message.assert_awaited_once()
    assert "do not have permission" in refused.response.send_message.await_args.args[0]
    refused.response.edit_message.assert_not_awaited()
    assert beeBot.shared.value == "sent:7", "a user without the Task Interrupts permission answered"

    answered = pressBeeButton(beeBot, monkeypatch, keep, user_id=2, allowed="2")
    answered.response.edit_message.assert_awaited_once_with(content="Kept the bee. The tool stops.", view=None)
    answered.response.send_message.assert_not_awaited()
    assert beeBot.shared.value == "keep:7"

    late = pressBeeButton(beeBot, monkeypatch, reroll, user_id=2, allowed="2")
    late.response.edit_message.assert_not_awaited()
    assert "already been answered" in late.response.send_message.await_args.args[0]
    assert beeBot.shared.value == "keep:7", "a second press rerolled the bee"


def test_the_reroll_button_passes_reroll_to_the_tool(beeBot, monkeypatch):
    beeBot.shared.value = "waiting:7"  # a press before the bot has even reported the message as sent
    _, reroll = beeBot.view(7).children
    pressed = pressBeeButton(beeBot, monkeypatch, reroll, user_id=2, allowed="2")
    pressed.response.edit_message.assert_awaited_once_with(content="Rerolling.", view=None)
    assert beeBot.shared.value == "reroll:7"
    assert beeBot.answer(8, "keep") == (False, "This question has already been answered or closed."), "an old question's press was taken"


def test_a_bee_question_the_bot_cannot_post_is_not_copied_to_a_webhook_and_tells_the_tool(beeBot, monkeypatch):
    import discord

    beeBot.shared.value = "waiting:7"
    beeQuestion(beeBot.queue, 7)
    copied = []
    monkeypatch.setattr(beeBot.module.logWebhook, "webhook", lambda *args: copied.append(args))
    runMessageLoop(beeBot, monkeypatch, BeeChannel(error=discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Access")))
    assert beeBot.shared.value == "failed:7", "the tool was not told that its question could not be posted"
    assert copied == [], "a question without buttons was copied to a webhook"


def prefixBeeBot(monkeypatch, shared, queue):
    """The bot in prefix mode (discord.py 1.x, or the "prefix" command style): "fuzz!" commands and no buttons."""
    bot = botWithoutLogin(monkeypatch, command_style="prefix", bee_command=shared, discord_message_queue=queue)
    return SimpleNamespace(bot=bot, shared=shared, queue=queue, loop=innerBotFunctions(bot)["process_discord_messages"])


def typedContext(bot, user_id):
    """What discord.py would hand a prefix command this user typed; records the channel and DM replies."""
    return SimpleNamespace(author=SimpleNamespace(id=user_id, mention=f"<@{user_id}>", send=AsyncMock()), send=AsyncMock(),
                           channel=SimpleNamespace(id=1, send=AsyncMock()), guild=None, message=None, bot=bot)


def typeCommand(bot, name, user_id, **arguments):
    """Run a prefix command as this user typed it. Returns the context, which records the channel and DM replies."""
    ctx = typedContext(bot, user_id)
    asyncio.run(bot.get_command(name).callback(ctx, **arguments))
    return ctx


def allowTaskInterrupts(monkeypatch, ids):
    from modules.discord_bot import discordBot as module

    monkeypatch.setattr(module, "get_cached_settings", lambda: {"discord_permission_task_interrupt_ids": ids})


@pytest.mark.parametrize("before, after", [("waiting:7", "sent:7"), ("closed:7", "closed:7")], ids=["tool-waiting", "tool-gave-up"])
def test_in_prefix_mode_the_bee_question_is_posted_as_text_that_names_the_answer_commands(monkeypatch, before, after):
    """Prefix mode has no buttons, so the tool would otherwise keep every paused bee without being asked."""
    from queue import Queue

    shared, queue = beeSlot(before), Queue()
    prefix = prefixBeeBot(monkeypatch, shared, queue)
    beeQuestion(queue, 7)
    channel = BeeChannel()
    runMessageLoop(prefix, monkeypatch, channel)
    (posted,) = channel.posted
    assert "view" not in posted, "a view was attached in prefix mode, which cannot show it"
    assert "Keep the bee" not in posted["embed"].description, "the text still refers to buttons"
    assert "Answer with `fuzz!bee keep 7` to keep it and stop, or `fuzz!bee reroll 7` to continue rerolling." in posted["embed"].description
    assert "Gifted Basic Bee detected." in posted["embed"].description
    assert shared.value == after, "the tool was not told its question was posted"


def test_a_user_without_the_task_interrupt_permission_cannot_answer_by_text(monkeypatch):
    from queue import Queue

    shared, queue = beeSlot("sent:7"), Queue()
    prefix = prefixBeeBot(monkeypatch, shared, queue)
    beeQuestion(queue, 7)
    channel = BeeChannel()
    runMessageLoop(prefix, monkeypatch, channel)
    allowTaskInterrupts(monkeypatch, "2")

    refused = typeCommand(prefix.bot, "bee", 1, action="keep", question=7)
    otherCommand = typeCommand(prefix.bot, "ssa", 1, action="go")  # refused the way every prefix command is refused
    assert refused.author.send.await_count == 1
    assert refused.author.send.await_args == otherCommand.author.send.await_args
    assert "do not have permission" in refused.author.send.await_args.args[0]
    refused.channel.send.assert_not_awaited()  # the refusal is private, like an ephemeral reply
    assert shared.value == "sent:7", "a user without the Task Interrupts permission answered"
    channel.message.edit.assert_not_awaited()

    kept = typeCommand(prefix.bot, "bee", 2, action="keep", question=7)
    assert shared.value == "keep:7"
    channel.message.edit.assert_awaited_once_with(content="Kept the bee. The tool stops.")
    kept.author.send.assert_not_awaited()


def test_the_text_answers_match_the_buttons_and_a_closed_question_is_not_answered_again(monkeypatch):
    from queue import Queue

    shared, queue = beeSlot("waiting:7"), Queue()  # answered before the bot reported the message as sent
    prefix = prefixBeeBot(monkeypatch, shared, queue)
    beeQuestion(queue, 7)
    channel = BeeChannel()
    runMessageLoop(prefix, monkeypatch, channel)
    allowTaskInterrupts(monkeypatch, "2")

    typeCommand(prefix.bot, "bee", 2, action="reroll", question=7)
    assert shared.value == "reroll:7"
    channel.message.edit.assert_awaited_once_with(content="Rerolling.")

    late = typeCommand(prefix.bot, "bee", 2, action="reroll", question=7)
    assert "This question has already been answered or closed." in late.author.send.await_args.args[0]
    assert shared.value == "reroll:7", "a second answer was taken"
    channel.message.edit.assert_awaited_once()

    shared.value = ""  # no question was ever asked
    unknown = typeCommand(prefix.bot, "bee", 2, action="keep", question=7)
    assert "This question has already been answered or closed." in unknown.author.send.await_args.args[0]
    assert shared.value == ""

    unknownAction = typeCommand(prefix.bot, "bee", 2, action="keepbee", question=7)
    assert "must be one of" in unknownAction.send.await_args.args[0], "an unknown answer was not refused"
    assert shared.value == ""


def test_the_bee_answer_command_exists_only_in_prefix_mode(monkeypatch):
    from queue import Queue

    slash = botWithoutLogin(monkeypatch)  # the buttons answer there, so slash users get no new "/" command
    assert slash.get_command("bee") is None and slash.tree.get_command("bee") is None
    prefix = prefixBeeBot(monkeypatch, SimpleNamespace(value=""), Queue())
    assert prefix.bot.get_command("bee").name == "bee"
    assert prefix.bot.get_command("reroll").usage == "`fuzz!reroll`", "Auto Field Boost's own reroll command must stay"


def test_a_bee_question_nobody_answers_by_text_is_closed_in_place(monkeypatch):
    from queue import Queue

    shared = beeSlot("sent:7")
    prefix = prefixBeeBot(monkeypatch, shared, Queue())
    message = SimpleNamespace(edit=AsyncMock())

    async def run():
        watcher = asyncio.create_task(innerBotFunctions(prefix.bot)["close_bee_prompt"](message, 7))
        await asyncio.sleep(0.7)  # longer than the watcher's poll, with nothing decided yet
        message.edit.assert_not_awaited()
        shared.value = "closed:7"  # the tool stopped waiting: nobody answered
        await asyncio.wait_for(watcher, 5)

    asyncio.run(run())
    # No view argument: discord.py 1.7.3's Message.edit has none, and prefix mode never showed buttons
    message.edit.assert_awaited_once_with(content="This question is closed. The bee was kept.")


@pytest.mark.parametrize("action, reply", [("keep", "Kept the bee. The tool stops."), ("reroll", "Rerolling.")])
@pytest.mark.parametrize("editFails", [False, True], ids=["edited", "discord-refuses-the-edit"])
def test_an_answer_typed_before_the_question_is_posted_ends_up_on_the_question(monkeypatch, capsys, action, reply, editFails):
    from queue import Queue
    from modules.discord_bot import discordBot as module

    shared, queue = beeSlot("waiting:7"), Queue()
    prefix = prefixBeeBot(monkeypatch, shared, queue)
    allowTaskInterrupts(monkeypatch, "2")
    beeQuestion(queue, 7)
    channel = BeeChannel()
    if editFails:
        channel.message.edit.side_effect = RuntimeError("Discord refused the edit")

    async def run():
        monkeypatch.setattr(module.commands.Bot, "get_channel", lambda self, channelId: channel)
        await prefix.bot.get_command("bee").callback(typedContext(prefix.bot, 2), action=action, question=7)  # before the bot posts it
        assert shared.value == f"{action}:7"
        channel.message.edit.assert_not_awaited()
        await innerBotFunctions(prefix.bot)["send_logger_message"](queue.get_nowait())  # posts it and starts the watcher
        await asyncio.sleep(0.7)  # longer than the watcher's poll

    asyncio.run(run())  # a refused edit is logged, not raised
    (posted,) = channel.posted
    assert "fuzz!bee" in posted["embed"].description, "the question still reads as unanswered"
    channel.message.edit.assert_awaited_once_with(content=reply)
    if editFails:
        assert "Could not update the bee question" in capsys.readouterr().out


@pytest.mark.parametrize("final, closed", [("closed:7", True), ("waiting:8", True), ("keep:7", False), ("reroll:7", False)],
                         ids=["stopped-or-timed-out", "a-new-question", "kept", "rerolled"])
def test_the_buttons_come_off_a_question_the_tool_stopped_waiting_for(beeBot, final, closed):
    beeBot.shared.value = "sent:7"
    message = SimpleNamespace(edit=AsyncMock())

    async def run():
        watcher = asyncio.create_task(beeBot.close(message, 7))
        await asyncio.sleep(0.7)  # longer than the watcher's poll, with nothing decided yet
        message.edit.assert_not_awaited()
        beeBot.shared.value = final
        await asyncio.wait_for(watcher, 5)

    asyncio.run(run())
    if closed:
        message.edit.assert_awaited_once_with(content="This question is closed. The bee was kept.", view=None)
    else:
        message.edit.assert_not_awaited(), "the watcher overwrote what the button or a new question did"


@pytest.mark.parametrize("recover_on_second", [True, False], ids=["recovers-on-retry", "all-retries-fail"])
def test_failed_slash_button_edit_keeps_answer_and_watcher_retries_removal(monkeypatch, capsys, recover_on_second):
    from queue import Queue

    shared, queue = beeSlot("sent:7"), Queue()
    bot = botWithoutLogin(monkeypatch, bee_command=shared, discord_message_queue=queue)
    inner = innerBotFunctions(bot)
    view = inner["BeePromptView"](7)
    keep = view.children[0]
    message = SimpleNamespace(edit=AsyncMock())
    if recover_on_second:
        message.edit.side_effect = [RuntimeError("transient error"), None]
    else:
        message.edit.side_effect = RuntimeError("still failing")

    interaction = SimpleNamespace(
        user=SimpleNamespace(id=2),
        message=message,
        response=SimpleNamespace(
            edit_message=AsyncMock(side_effect=RuntimeError("edit failed")),
            send_message=AsyncMock(),
            is_done=lambda: False,
        ),
    )
    allowTaskInterrupts(monkeypatch, "2")

    async def run():
        await keep.callback(interaction)
        assert shared.value == "keep:7", "accepted answer must not be rolled back"
        await asyncio.wait_for(inner["close_bee_prompt"](message, 7, view=view), 5)

    asyncio.run(run())
    assert shared.value == "keep:7"
    assert message.edit.await_count == 2
    message.edit.assert_awaited_with(content="Kept the bee. The tool stops.", view=None)
    assert "Could not update the bee question" in capsys.readouterr().out
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_resolved") == {}


def closureValue(func, name):
    for var_name, cell in zip(func.__code__.co_freevars, func.__closure__ or ()):
        if var_name == name:
            return cell.cell_contents
    raise KeyError(name)


def test_failed_prefix_text_edit_keeps_answer_and_watcher_retries_without_view(monkeypatch, capsys):
    from queue import Queue

    real_sleep = asyncio.sleep
    shared, queue = beeSlot("sent:7"), Queue()
    prefix = prefixBeeBot(monkeypatch, shared, queue)
    inner = innerBotFunctions(prefix.bot)
    beeQuestion(queue, 7)
    channel = BeeChannel()
    channel.message.edit.side_effect = [RuntimeError("first"), RuntimeError("second"), None]
    runMessageLoop(prefix, monkeypatch, channel)
    monkeypatch.setattr(asyncio, "sleep", real_sleep)
    allowTaskInterrupts(monkeypatch, "2")

    async def run():
        await prefix.bot.get_command("bee").callback(typedContext(prefix.bot, 2), action="reroll", question=7)
        assert shared.value == "reroll:7"
        assert channel.message.edit.await_count == 1
        await asyncio.wait_for(inner["close_bee_prompt"](channel.message, 7), 5)

    asyncio.run(run())
    assert shared.value == "reroll:7"
    assert channel.message.edit.await_count == 3
    for call in channel.message.edit.await_args_list:
        assert call.kwargs == {"content": "Rerolling."}
    assert "Could not update the bee question" in capsys.readouterr().out
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_resolved") == {}
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_messages") == {}


def test_failed_prefix_text_edit_retries_when_watcher_already_exited(monkeypatch, capsys):
    from queue import Queue

    real_sleep = asyncio.sleep
    shared, queue = beeSlot("sent:7"), Queue()
    prefix = prefixBeeBot(monkeypatch, shared, queue)
    inner = innerBotFunctions(prefix.bot)
    beeQuestion(queue, 7)
    channel = BeeChannel()
    runMessageLoop(prefix, monkeypatch, channel)
    monkeypatch.setattr(asyncio, "sleep", real_sleep)
    allowTaskInterrupts(monkeypatch, "2")

    async def run():
        first_started = asyncio.Event()
        release_first = asyncio.Event()
        attempts = 0

        async def slow_then_recover(**kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                first_started.set()
                await release_first.wait()
                raise RuntimeError("first")
            if attempts == 2:
                raise RuntimeError("second")

        channel.message.edit.side_effect = slow_then_recover
        answer_task = asyncio.create_task(
            prefix.bot.get_command("bee").callback(typedContext(prefix.bot, 2), action="reroll", question=7)
        )
        await asyncio.wait_for(first_started.wait(), 5)
        assert shared.value == "reroll:7"
        # Watcher wakes up and pops bee_prompt_resolved while the initial edit is still in flight.
        await asyncio.wait_for(inner["close_bee_prompt"](channel.message, 7), 5)
        assert closureValue(inner["close_bee_prompt"], "bee_prompt_resolved") == {}
        release_first.set()
        await asyncio.wait_for(answer_task, 5)

    asyncio.run(run())
    assert shared.value == "reroll:7"
    assert channel.message.edit.await_count == 3
    for call in channel.message.edit.await_args_list:
        assert call.kwargs == {"content": "Rerolling."}
    assert "Could not update the bee question" in capsys.readouterr().out
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_resolved") == {}
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_messages") == {}


def test_watcher_does_not_overwrite_answered_slash_question_after_next_prompt(monkeypatch):
    from queue import Queue

    shared, queue = beeSlot("sent:7"), Queue()
    bot = botWithoutLogin(monkeypatch, bee_command=shared, discord_message_queue=queue)
    inner = innerBotFunctions(bot)
    view = inner["BeePromptView"](7)
    _, reroll = view.children
    message = SimpleNamespace(edit=AsyncMock())

    pressed = pressBeeButton(bot, monkeypatch, reroll, user_id=2, allowed="2")
    pressed.response.edit_message.assert_awaited_once_with(content="Rerolling.", view=None)
    assert shared.value == "reroll:7"
    shared.value = "waiting:8"
    asyncio.run(asyncio.wait_for(inner["close_bee_prompt"](message, 7, view=view), 5))
    message.edit.assert_not_awaited()
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_resolved") == {}


def test_watcher_does_not_overwrite_answered_prefix_question_after_next_prompt(monkeypatch):
    from queue import Queue

    shared, queue = beeSlot("sent:7"), Queue()
    prefix = prefixBeeBot(monkeypatch, shared, queue)
    inner = innerBotFunctions(prefix.bot)
    beeQuestion(queue, 7)
    channel = BeeChannel()
    runMessageLoop(prefix, monkeypatch, channel)
    allowTaskInterrupts(monkeypatch, "2")

    typeCommand(prefix.bot, "bee", 2, action="reroll", question=7)
    channel.message.edit.assert_awaited_once_with(content="Rerolling.")
    shared.value = "waiting:8"
    asyncio.run(asyncio.wait_for(inner["close_bee_prompt"](channel.message, 7), 5))
    channel.message.edit.assert_awaited_once_with(content="Rerolling.")
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_resolved") == {}
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_messages") == {}


def test_failed_edit_recovers_with_reroll_text_even_after_next_prompt_started(monkeypatch, capsys):
    from queue import Queue

    shared, queue = beeSlot("sent:7"), Queue()
    bot = botWithoutLogin(monkeypatch, bee_command=shared, discord_message_queue=queue)
    inner = innerBotFunctions(bot)
    view = inner["BeePromptView"](7)
    _, reroll = view.children
    message = SimpleNamespace(edit=AsyncMock())
    interaction = SimpleNamespace(
        user=SimpleNamespace(id=2),
        message=message,
        response=SimpleNamespace(
            edit_message=AsyncMock(side_effect=RuntimeError("edit failed")),
            send_message=AsyncMock(),
            is_done=lambda: False,
        ),
    )
    allowTaskInterrupts(monkeypatch, "2")

    async def run():
        await reroll.callback(interaction)
        shared.value = "waiting:8"
        await asyncio.wait_for(inner["close_bee_prompt"](message, 7, view=view), 5)

    asyncio.run(run())
    message.edit.assert_awaited_once_with(content="Rerolling.", view=None)
    assert "Could not update the bee question" in capsys.readouterr().out
    assert closureValue(inner["close_bee_prompt"], "bee_prompt_resolved") == {}


@pytest.mark.parametrize("bee_state", ["waiting:7", "sent:7"])
@pytest.mark.parametrize("command_style", ["slash", "prefix"])
def test_start_is_refused_while_bee_question_is_open(monkeypatch, bee_state, command_style):
    from modules.discord_bot import discordBot

    bots = []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class=None: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: {"discord_permission_macro_control_ids": "1"})
    run = AppRun(states=[1, 2], initial=3)
    bee = beeSlot(bee_state)
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None,
                          command_style=command_style, bee_command=bee)
    bot = bots[0]
    sent = []

    async def send_message(content=None, **kwargs):
        sent.append(content)

    if command_style == "prefix":
        ctx = SimpleNamespace(author=SimpleNamespace(id=1), channel=SimpleNamespace(id=2), guild=None,
                              bot=bot, message=None, send=send_message)
        asyncio.run(bot.get_command("start").callback(ctx))
    else:
        interaction = SimpleNamespace(response=SimpleNamespace(send_message=send_message),
                                      edit_original_response=AsyncMock())
        asyncio.run(bot.tree.get_command("start").callback(interaction))
    assert run.requested is None, "/start changed run.value while the bee question was open"
    assert len(sent) == 1
    assert "Auto Gifted Basic Bee" in sent[0]
    if command_style == "prefix":
        assert "fuzz!bee keep 7" in sent[0] and "fuzz!bee reroll 7" in sent[0]
    else:
        assert "Keep the bee" in sent[0] and "Reroll" in sent[0]


@pytest.mark.parametrize("bee_state", [None, "", "keep:7", "reroll:7", "closed:7", "failed:7"])
def test_start_proceeds_when_no_bee_question_is_open(monkeypatch, bee_state):
    from modules.discord_bot import discordBot

    bots = []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class=None: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    monkeypatch.setattr(discordBot, "START_OUTCOME_POLL", 0.01, raising=False)
    run = AppRun(states=[1, 2], initial=3)
    bee = None if bee_state is None else beeSlot(bee_state)
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None, bee_command=bee)
    sent, edited = [], AsyncMock()

    async def send_message(content=None, **kwargs):
        sent.append(content)

    interaction = SimpleNamespace(response=SimpleNamespace(send_message=send_message),
                                  edit_original_response=edited)
    asyncio.run(bots[0].tree.get_command("start").callback(interaction))
    assert run.requested == 1
    assert sent == ["Starting Macro"]


@pytest.mark.parametrize("bee_state", ["waiting:7", "sent:7"])
@pytest.mark.parametrize("command_style", ["slash", "prefix"])
def test_stop_while_bee_question_is_open_stops_that_question(profile, monkeypatch, bee_state, command_style):
    from modules.discord_bot import discordBot

    queue, run, bee = Queue(), SimpleNamespace(value=3), beeSlot(bee_state)
    bots = []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: {"discord_permission_macro_control_ids": "1"})
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None,
                          command_style=command_style, standby_command_queue=queue, bee_command=bee)
    bot = bots[0]
    sent = []

    async def send_message(content=None, **kwargs):
        sent.append(content)

    if command_style == "prefix":
        ctx = SimpleNamespace(author=SimpleNamespace(id=1), channel=SimpleNamespace(id=2), guild=None,
                              bot=bot, message=None, send=send_message)
        asyncio.run(bot.get_command("stop").callback(ctx))
    else:
        interaction = SimpleNamespace(user=SimpleNamespace(id=1), response=SimpleNamespace(send_message=send_message))
        asyncio.run(bot.tree.get_command("stop").callback(interaction))
    assert run.value == 3
    assert bee.value == "stopping:7"
    assert queue.get_nowait() == {"action": "cancel_hops"}
    assert queue.empty()
    assert sent != ["Macro is already stopped"]
    assert "Auto Gifted Basic Bee" in sent[0]
    discordBot.clear_settings_cache()


@pytest.mark.parametrize("bee_state", [None, "", "keep:7", "reroll:7", "closed:7", "failed:7"])
def test_stop_when_no_bee_question_is_open_keeps_cancel_hops(profile, monkeypatch, bee_state):
    from modules.discord_bot import discordBot

    queue, run = Queue(), SimpleNamespace(value=3)
    bee = None if bee_state is None else beeSlot(bee_state)
    bots = []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None,
                          standby_command_queue=queue, bee_command=bee)
    response = SimpleNamespace(send_message=AsyncMock())
    asyncio.run(bots[0].tree.get_command("stop").callback(SimpleNamespace(user=SimpleNamespace(id=1), response=response)))
    assert response.send_message.await_args.args[0] == "Macro is already stopped"
    assert queue.get_nowait() == {"action": "cancel_hops"}
    assert queue.empty()
    discordBot.clear_settings_cache()
class AppRun:
    """The shared run value once /start has asked for 1: each read answers with the next state
    the app publishes, and the last one stays."""

    def __init__(self, states, initial=3):
        self.states, self.initial, self.requested = list(states), initial, None

    @property
    def value(self):
        if self.requested is None:
            return self.initial
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    @value.setter
    def value(self, state):
        self.requested = state


class StopRecord:
    """The app's shared record of a stop or refused start, as the bot reads it. Without a time,
    `at` is the app's clock when the bot asks: the real app records a reason after /start."""
    def __init__(self, reason, at=None, waitingTool=False, signInPending=False):
        self.reason, self._at, self.waitingTool, self.signInPending = reason, at, waitingTool, signInPending

    @property
    def at(self):
        return time.time() if self._at is None else self._at


def recordedStop(reason, at=None, waitingTool=False, signInPending=False):
    return StopRecord(reason, at, waitingTool, signInPending)


def startReply(monkeypatch, states, command_style="slash", remote_state=None, initial=3):
    """Drive the real /start while the app publishes `states`. Returns the texts sent and, for a
    slash command, the edit of the reply."""
    from modules.discord_bot import discordBot

    bots = []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class=None: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    monkeypatch.setattr(discordBot, "START_OUTCOME_POLL", 0.01, raising=False)
    monkeypatch.setattr(discordBot, "get_cached_settings", lambda: {"discord_permission_macro_control_ids": "1"})
    run = AppRun(states, initial)
    shared = {"remote_state": remote_state} if remote_state is not None else {}  # main has no such argument
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None,
                          command_style=command_style, **shared)
    bot = bots[0]
    sent, edited = [], AsyncMock()

    async def send_message(content=None, **kwargs):
        sent.append(content)

    if command_style == "prefix":
        ctx = SimpleNamespace(author=SimpleNamespace(id=1), channel=SimpleNamespace(id=2), guild=None,
                              bot=bot, message=None, send=send_message)
        asyncio.run(bot.get_command("start").callback(ctx))
    else:
        interaction = SimpleNamespace(response=SimpleNamespace(send_message=send_message),
                                      edit_original_response=edited)
        asyncio.run(bot.tree.get_command("start").callback(interaction))
    return SimpleNamespace(sent=sent, edited=edited)


def test_start_edits_its_reply_once_the_macro_is_running(monkeypatch):
    reply = startReply(monkeypatch, states=[1, 2])
    assert reply.sent == ["Starting Macro"]
    assert reply.edited.await_args.kwargs["embed"].description == "The macro is running."


def test_start_edits_its_reply_with_the_apps_reason_when_the_start_is_refused(monkeypatch):
    reason = "Tool Still Running: A tool is still finishing its current step and has not stopped yet."
    reply = startReply(monkeypatch, states=[3], remote_state=recordedStop(reason))
    assert reply.edited.await_args.kwargs["embed"].description == f"The macro did not start: {reason}"


def test_a_stop_during_startup_is_not_reported_as_an_older_refusal(monkeypatch):
    """/stop while the macro starts also ends it on the stopped state: only a reason the app
    recorded since /start explains this start."""
    reply = startReply(monkeypatch, states=[0, 3],
                       remote_state=recordedStop("Missing Permission: Terminal does not have the Accessibility permission.",
                                                 at=time.time() - 3600))
    assert reply.edited.await_args.kwargs["embed"].description == "The macro did not start: Stopped"


def test_start_says_the_macro_is_still_starting_when_the_window_ends(monkeypatch):
    from modules.discord_bot import discordBot

    monkeypatch.setattr(discordBot, "START_OUTCOME_SECONDS", 0.05, raising=False)
    reply = startReply(monkeypatch, states=[1])
    description = reply.edited.await_args.kwargs["embed"].description
    assert "still starting" in description and "/status" in description


@pytest.mark.parametrize("state", [0, 1, 2, 4, 6])
def test_start_while_the_macro_is_not_stopped_keeps_its_answer(monkeypatch, state):
    reply = startReply(monkeypatch, states=[], initial=state)
    assert reply.sent == ["Macro is not fully stopped yet"]
    reply.edited.assert_not_awaited()


@pytest.mark.parametrize(("states", "outcome"), [
    ([1, 2], "The macro is running."),
    ([3], "The macro did not start: Stopped"),
])
def test_prefix_start_sends_the_outcome_as_a_second_message(monkeypatch, states, outcome):
    reply = startReply(monkeypatch, states, command_style="prefix")
    assert reply.sent == ["Starting Macro", outcome]


def statusFields(monkeypatch, run_value, remote_state, task=""):
    from modules.discord_bot import discordBot

    shared = {"remote_state": remote_state} if remote_state is not None else {}  # main has no such argument

    bots = []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class=None: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    discordBot.discordBot("offline", run=SimpleNamespace(value=run_value), status=SimpleNamespace(value=task),
                          skipTask=None, **shared)
    send = AsyncMock()
    asyncio.run(bots[0].tree.get_command("status").callback(SimpleNamespace(response=SimpleNamespace(send_message=send))))
    embed = send.await_args.kwargs["embed"]
    assert len(embed.title) <= 256 and all(len(field.value) <= 1024 for field in embed.fields)
    return {field.name: field.value for field in embed.fields}


def test_status_says_why_the_macro_last_stopped_and_how_long_ago(monkeypatch):
    stoppedAt = time.time() - 120
    reason = "Macro stopped after 6 rapid crashes. Check the error log before starting again."
    fields = statusFields(monkeypatch, 3, recordedStop(reason, at=stoppedAt))
    assert fields["State"] == "⏹️ Stopped"
    assert fields["Last stop"] == f"{reason}\n<t:{int(stoppedAt)}:R>"
    assert fields["Waiting for"] == "Nothing"


def test_status_says_how_long_the_task_and_the_session_have_run(monkeypatch):
    state = SimpleNamespace(startedAt=1000.7, taskStart=("gather_pine_tree", 2000.2))
    fields = statusFields(monkeypatch, 2, state, "gather_pine_tree")
    assert fields["Current Task"] == "Gather Pine Tree\nStarted <t:2000:R>" and fields["Session Started"] == "<t:1000:R>"
    assert statusFields(monkeypatch, 2, state, "converting")["Current Task"] == "Converting"  # its start is not noted yet
    fields = statusFields(monkeypatch, 6, state, "paused")  # the pause is not a task
    assert fields["Current Task"] == "Paused" and fields["Session Started"] == "<t:1000:R>"
    assert "Session Started" not in statusFields(monkeypatch, 3, state)


def test_status_says_what_a_start_is_waiting_for(monkeypatch):
    fields = statusFields(monkeypatch, 1, recordedStop("", waitingTool=True))
    assert fields["Last stop"] == "Nothing recorded yet"
    assert fields["Waiting for"] == "A tool still finishing its current step"


def test_status_says_when_the_rejoin_is_waiting_for_a_sign_in(monkeypatch):
    state = recordedStop("Stopped", signInPending=True)
    assert statusFields(monkeypatch, 2, state)["Waiting for"] == "You to sign in to Roblox, so the rejoin can continue"
    # the macro process can leave the flag up when it is killed: a stopped macro waits for nothing
    assert statusFields(monkeypatch, 3, state)["Waiting for"] == "Nothing"


def test_status_without_a_shared_record_still_answers(monkeypatch):
    fields = statusFields(monkeypatch, 3, None)
    assert fields["Last stop"] == "Nothing recorded yet"
    assert fields["Waiting for"] == "Nothing"


def test_a_long_reason_is_cut_to_discords_limits(monkeypatch):
    state = recordedStop("x" * 5000)
    lastStop = statusFields(monkeypatch, 3, state)["Last stop"]
    assert lastStop.startswith("x" * 900) and len(lastStop) <= 1024
    description = startReply(monkeypatch, states=[3], remote_state=state).edited.await_args.kwargs["embed"].description
    assert description.startswith("The macro did not start: " + "x" * 900) and len(description) <= 4096


@pytest.fixture
def discordStop(profile, monkeypatch):
    """The real /stop on a bot that never connects, with the run state and command queue it shares with the app."""
    from modules.discord_bot import discordBot

    queue, run = Queue(), SimpleNamespace(value=3)
    bots = []
    monkeypatch.setattr(discordBot, "_patch_discord_response_footers", lambda _response_class: None)
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    discordBot.discordBot("offline", run=run, status=SimpleNamespace(value=""), skipTask=None, standby_command_queue=queue)

    def stop():
        response = SimpleNamespace(send_message=AsyncMock())
        asyncio.run(bots[0].tree.get_command("stop").callback(SimpleNamespace(user=SimpleNamespace(id=1), response=response)))
        return response.send_message.await_args.args[0]

    yield SimpleNamespace(stop=stop, run=run, queue=queue)
    discordBot.clear_settings_cache()


def test_a_discord_stop_on_a_stopped_macro_asks_the_app_to_drop_a_requested_hop(discordStop):
    """A hop that a refused start left for the next one lives in the app process, which only Stop there clears."""
    assert discordStop.stop() == "Macro is already stopped"
    assert discordStop.run.value == 3
    assert discordStop.queue.get_nowait() == {"action": "cancel_hops"}
    assert discordStop.queue.empty()


@pytest.mark.parametrize("state", [0, 2, 6], ids=["stopping", "running", "paused"])
def test_a_discord_stop_on_a_started_macro_stops_it_as_before(discordStop, state):
    discordStop.run.value = state
    assert discordStop.stop() == "Stopping Macro"
    assert discordStop.run.value == 0
    assert discordStop.queue.empty()


# ------------------------------- Start again / Dismiss under a stop alert -------------------------------

STOP_ALERT = "Macro stopped after 6 rapid crashes. Check the error log before starting again."


def stopAlertMessage(marker=None):
    """What the logger queues for the bot when the app sends a stop alert, as log._send_discord_bot builds it.
    `marker` is the bot-only key the app adds to ask for buttons."""
    data = {"channel_id": "123", "title": "", "desc": STOP_ALERT, "time": "10:00:00", "color": "FF0000", "imagePath": None,
            "ping_user_id": None, "time_format": 24, "fields": None, "fallback_webhook": MAIN_WEBHOOK}
    data.update(marker or {})
    return data


@pytest.fixture
def stopAlertBots(monkeypatch):
    """`make()` builds the bot's real message loop and commands without a Discord connection. Its channel
    records what is posted to it, or raises `error` instead."""
    from modules.discord_bot import discordBot as module

    def make(style="slash", error=None):
        class Channel:
            def __init__(self):
                self.posted, self.message = [], SimpleNamespace(edit=AsyncMock())

            async def send(self, **kwargs):
                if error is not None:
                    raise error
                self.posted.append(kwargs)
                return self.message

        def run(self, *args, **kwargs):
            bots.append(self)
            # on_ready starts the loops; take the message loop out of its closure instead of logging in
            loops.extend(cell.cell_contents for cell in self.on_ready.__closure__
                         if getattr(cell.cell_contents, "__name__", "") == "process_discord_messages")

        class Idle(BaseException):
            """The message loop never returns, so it ends here when it goes back to sleep with nothing queued."""

        async def sleep(delay):
            if queue.empty():
                raise Idle

        async def drain():
            monkeypatch.setattr(asyncio, "sleep", sleep)
            with pytest.raises(Idle):
                await loops[0]()

        def post(data):
            """Queue one message for the bot and run its loop until that message has been handled."""
            queue.put(data)
            asyncio.run(drain())
            assert queue.empty()
            return channel.posted[-1] if channel.posted else None

        def start():
            """/start as the command handler runs it."""
            response = SimpleNamespace(send_message=AsyncMock())

            async def appTookTheRequest(delay):  # /start's outcome poll ends once the app has started the macro
                state.value = 2
            monkeypatch.setattr(asyncio, "sleep", appTookTheRequest)
            asyncio.run(bots[0].tree.get_command("start").callback(SimpleNamespace(user=SimpleNamespace(id=1), edit_original_response=AsyncMock(), response=response)))
            return response.send_message.await_args.args[0]

        loops, queue, channel, bots = [], Queue(), Channel(), []
        state = SimpleNamespace(value=3)
        monkeypatch.setattr(module, "_patch_discord_response_footers", lambda _response_class: None)
        monkeypatch.setattr(module.commands.Bot, "run", run)
        monkeypatch.setattr(module.commands.Bot, "get_channel", lambda self, channelId: channel)
        module.discordBot("offline", run=state, status=SimpleNamespace(value=""), skipTask=None, discord_message_queue=queue, command_style=style)
        return SimpleNamespace(post=post, run=state, channel=channel, start=start)

    yield SimpleNamespace(make=make)


def pressStopAlertButton(monkeypatch, view, index, user_id, allowed, started=None):
    """Press the view's button at index as this user; `allowed` is the Macro Control permission list."""
    from modules.discord_bot import discordBot as module

    interaction = SimpleNamespace(user=SimpleNamespace(id=user_id), edit_original_response=AsyncMock(), response=SimpleNamespace(
        edit_message=AsyncMock(), send_message=AsyncMock(), is_done=lambda: False))
    monkeypatch.setattr(module, "get_cached_settings", lambda: {"discord_permission_macro_control_ids": allowed})

    if started is not None:
        async def appTookTheRequest(delay):  # /start's outcome poll ends once the app has started the macro
            started.value = 2
        monkeypatch.setattr(asyncio, "sleep", appTookTheRequest)
    asyncio.run(view.children[index].callback(interaction))
    return interaction


@pytest.mark.parametrize("marker", [{"_stopAlert": True}, {}], ids=["stop-alert", "any-other-alert"])
def test_only_a_stop_alert_is_posted_with_start_again_and_dismiss_buttons(stopAlertBots, marker):
    import discord

    plain = stopAlertBots.make().post(stopAlertMessage())
    posted = stopAlertBots.make().post(stopAlertMessage(marker))
    assert posted["embed"].to_dict() == plain["embed"].to_dict(), "the alert's text changed"
    assert posted["content"] == plain["content"]
    if not marker:
        assert "view" not in posted
        return
    buttons = posted["view"].children
    assert [(b.label, b.style) for b in buttons] == [("Start again", discord.ButtonStyle.success), ("Dismiss", discord.ButtonStyle.secondary)]
    assert "_stopAlert" not in str(posted["embed"].to_dict())


def test_the_legacy_prefix_bot_posts_a_stop_alert_as_text_without_buttons(stopAlertBots):
    posted = stopAlertBots.make(style="prefix").post(stopAlertMessage({"_stopAlert": True}))
    assert posted is not None and "view" not in posted
    assert posted["embed"].description.endswith(STOP_ALERT)


def test_a_stop_alert_discord_refuses_is_still_copied_to_the_webhook_as_text(stopAlertBots, monkeypatch):
    import discord
    from modules.discord_bot import discordBot as module

    copied = []
    monkeypatch.setattr(module.logWebhook, "webhook", lambda *args: copied.append(args))
    refusal = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Access")
    stopAlertBots.make(error=refusal).post(stopAlertMessage({"_stopAlert": True}))
    assert [call[1:3] for call in copied] == [("", STOP_ALERT)], "the text did not go out by webhook"


def test_only_macro_control_users_may_use_the_buttons(stopAlertBots, monkeypatch):
    bot = stopAlertBots.make()
    view = bot.post(stopAlertMessage({"_stopAlert": True}))["view"]

    refused = pressStopAlertButton(monkeypatch, view, 0, user_id=1, allowed="2")
    refused.response.send_message.assert_awaited_once()
    assert "do not have permission" in refused.response.send_message.await_args.args[0]
    refused.response.edit_message.assert_not_awaited()
    assert bot.run.value == 3 and not view.answered, "a user without the Macro Control permission started the macro"

    pressStopAlertButton(monkeypatch, view, 0, user_id=2, allowed="2", started=bot.run)
    assert bot.run.value == 2


@pytest.mark.parametrize("state, reply", [(3, "Starting Macro"), (2, "Macro is not fully stopped yet"), (0, "Macro is not fully stopped yet")],
                         ids=["stopped", "running", "stopping"])
def test_start_again_does_what_the_start_command_does(stopAlertBots, monkeypatch, state, reply):
    bot = stopAlertBots.make()
    bot.run.value = state
    commandReply = bot.start()  # the real /start on the same state
    afterCommand = bot.run.value
    bot.run.value = state

    view = bot.post(stopAlertMessage({"_stopAlert": True}))["view"]
    pressed = pressStopAlertButton(monkeypatch, view, 0, user_id=1, allowed="1", started=bot.run if state == 3 else None)
    pressed.response.edit_message.assert_awaited_once_with(content=reply, view=None)
    pressed.response.send_message.assert_not_awaited()
    assert (reply, bot.run.value) == (commandReply, afterCommand), "the button and /start disagree"


def test_dismiss_only_takes_the_buttons_off(stopAlertBots, monkeypatch):
    bot = stopAlertBots.make()
    view = bot.post(stopAlertMessage({"_stopAlert": True}))["view"]

    pressed = pressStopAlertButton(monkeypatch, view, 1, user_id=1, allowed="1")
    pressed.response.edit_message.assert_awaited_once_with(view=None)
    assert bot.run.value == 3


def test_a_second_press_on_the_same_alert_is_ignored(stopAlertBots, monkeypatch):
    bot = stopAlertBots.make()
    view = bot.post(stopAlertMessage({"_stopAlert": True}))["view"]
    pressStopAlertButton(monkeypatch, view, 0, user_id=1, allowed="1", started=bot.run)  # Start again
    assert bot.run.value == 2
    bot.run.value = 3  # the macro stopped again meanwhile

    for index in (0, 1):
        again = pressStopAlertButton(monkeypatch, view, index, user_id=1, allowed="1")
        again.response.edit_message.assert_not_awaited()
        assert "already used" in again.response.send_message.await_args.args[0]
        assert bot.run.value == 3, "a second press started the macro"
    bot.channel.message.edit.assert_not_awaited()


def test_the_buttons_come_off_a_stop_alert_nobody_used_for_an_hour(stopAlertBots):
    bot = stopAlertBots.make()
    view = bot.post(stopAlertMessage({"_stopAlert": True}))["view"]
    assert view.timeout == 3600

    asyncio.run(view.on_timeout())
    bot.channel.message.edit.assert_awaited_once_with(view=None)


def test_the_stop_alerts_marker_reaches_the_bot_but_never_a_webhook():
    """A webhook cannot carry buttons, so a stop alert sent by webhook is the same text as any other alert."""
    from modules.logging.log import build_route_settings, log

    text = stopAlertMessage()["desc"]
    settings = {"discord_delivery_mode": "webhook", "webhook_link": MAIN_WEBHOOK}
    sent = []
    logger = log(Queue(), True, MAIN_WEBHOOK, False, routeSettings=build_route_settings(settings))
    logger.webhookQueue.add_to_queue = sent.append
    logger.webhook("", text, "red", ping_category="ping_critical_errors", extra={"_stopAlert": True})
    assert [data["desc"] for data in sent] == [text]
    assert not any(key.startswith("_stop") for data in sent for key in data)

    settings = {"discord_delivery_mode": "discord_bot", "discord_bot_token": "token", "route_default": "123"}
    botQueue = Queue()
    logger = log(Queue(), False, "", False, discordMessageQueue=botQueue, enableDiscordBot=True, routeSettings=build_route_settings(settings))
    logger.webhookQueue.add_to_queue = lambda data: pytest.fail("a bot message went out by webhook")
    logger.webhook("", text, "red", ping_category="ping_critical_errors", extra={"_stopAlert": True})
    botMessage = botQueue.get_nowait()
    assert botMessage["_stopAlert"] is True and botMessage["desc"] == text, "the marker changed the alert's text"
    assert "extra" not in botMessage, "the bot message carries the kwarg, not its keys"

    logger.webhook("Macro Stopped", "Fuzzy Macro", "red", route_category="macro_status")  # an alert the app does not mark
    assert "_stopAlert" not in botQueue.get_nowait()
@pytest.mark.parametrize("typed", [6, 8])
def test_a_text_answer_only_answers_the_question_it_names(monkeypatch, typed):
    from queue import Queue

    shared, queue = beeSlot("sent:7"), Queue()
    prefix = prefixBeeBot(monkeypatch, shared, queue)
    allowTaskInterrupts(monkeypatch, "2")
    typeCommand(prefix.bot, "bee", 2, action="reroll", question=typed)
    assert shared.value == "sent:7", "an answer to another question was accepted"


def test_no_answer_is_accepted_once_stop_has_marked_the_question(beeBot):
    beeBot.shared.value = "stopping:7"
    assert beeBot.answer(7, "reroll")[0] is False
    assert beeBot.shared.value == "stopping:7"


@pytest.mark.parametrize("state, moved", [("waiting:7", True), ("sent:7", True), ("keep:7", False), ("sent:8", False)])
def test_the_bee_slot_moves_only_the_named_question_from_an_allowed_state(state, moved):
    slot = beeSlot(state)
    assert slot.move(7, ("waiting", "sent"), "closed") is moved
    assert slot.value == ("closed:7" if moved else state)


@pytest.mark.parametrize("run, hours", [(3, 1), (2, 3)], ids=["stopped", "running"])
def test_the_hourly_report_ends_a_stopped_session_when_it_stopped(profile, monkeypatch, run, hours):
    """Two hours after a one hour session, the report said it had run for three and gave a third of the average."""
    import os
    from unittest.mock import MagicMock

    from modules.discord_bot import discordBot
    from modules.reports import buffs, hourly
    from modules.screen import robloxWindow

    monkeypatch.setattr(robloxWindow, "RobloxWindowBounds", MagicMock())
    monkeypatch.setattr(buffs, "BuffDetector", lambda window: SimpleNamespace(
        getBuffsWithImage=lambda keys: [0] * len(keys), getNectars=lambda: [0] * 5))
    monkeypatch.setattr(hourly, "saveReportCanvas", lambda canvas, path: None)
    monkeypatch.setattr(discordBot.discord, "File", MagicMock())
    now = time.time()
    report = hourly.HourlyReport()
    report.setSessionStats(10 ** 9, now - 3 * 3600)
    path = settingsManager.getUserDataPath("hourly_report_stats.pkl")
    os.utime(path, (now - 2 * 3600, now - 2 * 3600))
    drawn = []
    original = hourly.HourlyReportDrawer.drawHourlyReport
    monkeypatch.setattr(hourly.HourlyReportDrawer, "drawHourlyReport", lambda self, stats, sessionTime, *args, **kwargs: (
        drawn.append(sessionTime), original(self, stats, sessionTime, *args, **kwargs))[1])
    bots = []
    monkeypatch.setattr(discordBot.commands.Bot, "run", lambda bot, token: bots.append(bot))
    discordBot.clear_settings_cache()
    discordBot.discordBot("offline", run=SimpleNamespace(value=run), status=None, skipTask=None)
    interaction = MagicMock()
    interaction.response.defer = interaction.followup.send = AsyncMock()
    asyncio.run(bots[0].tree.get_command("hourlyreport").callback(interaction))
    assert drawn == [pytest.approx(hours * 3600, abs=60)]
