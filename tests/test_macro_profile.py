import pytest
from hypothesis import given, strategies as st

from modules.misc import settingsManager
from modules.misc.macro_profile import MacroProfileStore, _parse_setting


@given(st.sampled_from(["quest", "Midnight", "x y"]))
def test_wrapped_dropdown_value_is_unwrapped(value):
    """An old GUI bug saved dropdowns as {'source':..., 'value':...}; they loaded as a dict."""
    raw = repr({"source": "generalsettings.txt", "value": value})
    parsed, invalid = _parse_setting(raw, "")
    assert parsed == value
    assert not invalid


def _store(profile_defaults=None, field_defaults=None):
    return MacroProfileStore("/nonexistent-profiles-dir",
                             profile_defaults if profile_defaults is not None else settingsManager.getDefaultProfileSettings(),
                             settingsManager.getDefaultGeneralSettings(),
                             field_defaults if field_defaults is not None else settingsManager.loadDefaultFields(),
                             field_normalizer=settingsManager.normalizeFieldSettings)


@given(st.sampled_from(["missing", "none", "int", "list"]))
def test_missing_field_numbers_are_normalized(kind):
    """A field missing from a profile was copied from string defaults without normalizing, so mins/backpack stayed strings."""
    defaults = settingsManager.loadDefaultFields()
    name = next(iter(defaults))
    defaults[name]["mins"] = "13"
    defaults[name]["backpack"] = "95"
    fields = {} if kind == "missing" else {name: {"none": None, "int": 5, "list": []}[kind]}
    out, _ = _store(field_defaults=defaults)._normalize_fields(fields)
    assert isinstance(out[name]["mins"], int) and isinstance(out[name]["backpack"], int)


TASKS = ["planters", "a", "b", "c", "d", "e", "f"]


@given(st.permutations(TASKS), st.data())
def test_priority_migration_adds_missing_defaults_and_keeps_order(default_order, data):
    """New default task ids missing from a saved priority order must be added without moving existing entries."""
    saved = data.draw(st.lists(st.sampled_from(TASKS + ["custom"]), unique=True))
    store = _store(profile_defaults={"task_priority_order": list(default_order)})
    profile = {"task_priority_order": list(saved)}
    store._migrate_priority_tasks(profile, {}, {})
    result = profile["task_priority_order"]
    assert set(default_order) <= set(result)
    assert len(result) == len(set(result))
    assert [t for t in result if t in saved] == saved  # existing entries keep their order


@given(st.one_of(st.none(), st.text(), st.integers()))
def test_priority_migration_ignores_non_list_order(value):
    """A priority order that is not a list is left alone by the migration."""
    profile = {"task_priority_order": value}
    changed, _ = _store(profile_defaults={"task_priority_order": ["a", "b"]})._migrate_priority_tasks(profile, {}, {})
    assert profile["task_priority_order"] == value and not changed


def test_a_profile_left_in_vic_hop_mode_opens_in_normal():
    """Vic Hop was removed. Its mode and settings go; Stinger Hunt and every other mode stay as they were."""
    profile = {"quest_hunt_vicious": True, "stinger_hunt": True}
    general = {"macro_mode": "vic", "vic_hop_per_night": 5, "vic_hop_minutes_per_server": 3, "vic_hop_loss_backoff_secs": 9}
    assert _store()._migrate_vic_hop(profile, general, {}) == (True, True)
    assert (profile, general) == ({"stinger_hunt": True}, {"macro_mode": "normal"})
    general = {"macro_mode": "quest"}
    assert _store()._migrate_vic_hop(profile, general, {}) == (False, False)
    assert general == {"macro_mode": "quest"}


@given(st.sampled_from([True, False]), st.sampled_from(["list", "text"]))
def test_hive_skin_toggle_moves_into_the_sticker_keep_list(enabled, form):
    """Use Hive Skins was removed: profiles that had it on must stop keeping hive skins."""
    names = ["basic red hive skin", "wavy cyan hive skin", "bee cub skin"]
    profile = {"hive_skin": enabled, "sticker_stack_keep": list(names) if form == "list" else ", ".join(names)}
    changed, _ = _store()._migrate_hive_skin_toggle(profile, {}, {})
    assert changed and "hive_skin" not in profile
    if enabled:
        assert profile["sticker_stack_keep"] == ["bee cub skin"]
    else:
        assert profile["sticker_stack_keep"] == (names if form == "list" else ", ".join(names))


@pytest.mark.parametrize("files_written", [0, 1, 2])
def test_closing_during_the_sprinkler_migration_keeps_the_choice(tmp_path, monkeypatch, files_written):
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "generalsettings.txt").write_text("spread_sprinklers=False\nsprinkler_spacing=12\n")
    fields = {"rose": {"spread_sprinklers": True, "sprinkler_spacing": 0}}
    write, written = MacroProfileStore._write_file, []

    def stop_early(self, path, *args, **kwargs):
        if len(written) == files_written:
            raise KeyboardInterrupt
        written.append(path)
        return write(self, path, *args, **kwargs)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(MacroProfileStore, "_write_file", stop_early)
        MacroProfileStore(str(tmp_path), {}, {}, fields).initialize("old")
    loaded = MacroProfileStore(str(tmp_path), {}, {}, fields).initialize("old")
    assert loaded["fields"]["rose"] == {"spread_sprinklers": False, "sprinkler_spacing": 12}


def test_sprinkler_spread_moves_into_every_field():
    """Spread Out Sprinklers was one switch for all fields. Each field and gather-list entry keeps what it did."""
    general = {"spread_sprinklers": False, "sprinkler_spacing": 12, "sprinkler_type": "diamond"}
    fields = {"rose": {"size": "m", "spread_sprinklers": True, "sprinkler_spacing": 0, "pattern_presets": {
        "blooms_ai": {"spread_sprinklers": True, "sprinkler_spacing": 0}, "lines": {"size": "s"}}}}
    profile = {"fields_settings": [{"size": "s"}, {}], "fields_remembered": [{"clover": {"size": "l"}, "rose": {}}]}
    assert _store()._migrate_sprinkler_spread(profile, general, fields) == (True, True)
    choice = {"spread_sprinklers": False, "sprinkler_spacing": 12}
    assert general == {"sprinkler_type": "diamond"}
    assert fields == {"rose": {"size": "m", **choice, "pattern_presets": {"blooms_ai": choice, "lines": {"size": "s"}}}}
    # {} takes its field's settings, or marks an entry as edited, so it stays empty
    assert profile == {"fields_settings": [{"size": "s", **choice}, {}],
                       "fields_remembered": [{"clover": {"size": "l", **choice}, "rose": {}}]}
    # A newer profile that is imported runs the migrations again; its field choices stay.
    fields["rose"]["spread_sprinklers"] = True
    assert _store()._migrate_sprinkler_spread(profile, general, fields) == (False, False)
    assert fields["rose"]["spread_sprinklers"] is True


@pytest.mark.parametrize("saved, after", [(0, 15), ("", 15), (10, 10), (0.5, 0.5)])
def test_a_rebuff_time_of_zero_becomes_fifteen_minutes(tmp_path, saved, after):
    """Re-Buff Every defaulted to 0, so Auto Field Boost rolled the dice again straight after every boost."""
    store = MacroProfileStore(str(tmp_path), settingsManager.getDefaultProfileSettings(),
                              settingsManager.getDefaultGeneralSettings(), settingsManager.loadDefaultFields(),
                              field_normalizer=settingsManager.normalizeFieldSettings)
    assert store.initialize("old")["settings"]["AFB_rebuff"] == 15  # a new profile
    store.apply_change("old", "profile", "AFB_rebuff", saved)
    (tmp_path / "old" / store.MIGRATION_FILE).write_text(str(store.MIGRATIONS.index("_migrate_afb_rebuff")))
    store.initialize("old")
    assert store.load("old")["settings"]["AFB_rebuff"] == after
    assert f"AFB_rebuff={after}" in (tmp_path / "old" / store.PROFILE_FILE).read_text(encoding="utf-8").splitlines()


def test_an_older_profile_gets_the_snow_machine_gather_switched_off(tmp_path):
    store = MacroProfileStore(str(tmp_path), settingsManager.getDefaultProfileSettings(),
                              settingsManager.getDefaultGeneralSettings(), settingsManager.loadDefaultFields(),
                              field_normalizer=settingsManager.normalizeFieldSettings)
    store.initialize("old")
    path = tmp_path / "old" / store.PROFILE_FILE
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(line for line in lines if not line.startswith("snow_machine_collect_tokens=")), encoding="utf-8")
    assert store.load_settings("old")["settings"]["snow_machine_collect_tokens"] is False
