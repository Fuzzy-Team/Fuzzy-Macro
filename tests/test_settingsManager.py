import importlib.util
import json
import os
from pathlib import Path
import sys
from types import ModuleType
from unittest import mock

import pytest
from hypothesis import example, given, strategies as st

from modules.misc import hive_colors, settingsManager
from modules.misc.ai_gather_common import LABELS_TOKENS
from modules.misc.settings_defaults import OLD_AI_TOKEN_RANKINGS
from modules.reports.pattern_trips import with_pattern

token_lists = st.text(alphabet="abcdefg,_ ", max_size=20)


def _load(entry):
    with mock.patch.object(settingsManager, "loadFuzzyAITokenRankings", lambda: {"sunflower": entry}):
        return settingsManager.loadFuzzyAITokenRanking("sunflower")


@given(preferred=token_lists, ignored=token_lists)
@example(preferred="", ignored="a,b")
@example(preferred="a,b", ignored="")
def test_token_ranking_keeps_one_empty_list(preferred, ignored):
    """Saving every token in one list leaves the other empty, and loading must not refill it from defaults."""
    result = _load({"preferred_tokens": preferred, "ignored_tokens": ignored})
    if preferred == "" and ignored == "":
        assert result == settingsManager._tokenRankingDefaults()
    else:
        assert result == {"preferred_tokens": preferred, "ignored_tokens": ignored}


def test_only_a_never_edited_token_order_moves_to_the_new_default():
    defaults = settingsManager._tokenRankingDefaults()
    for old in OLD_AI_TOKEN_RANKINGS:
        assert _load(dict(old)) == defaults
        assert _load({"standard": dict(old)}) == defaults
        for key, token in (("preferred_tokens", "Pulse"), ("ignored_tokens", "Bomb")):
            edited = {**old, key: f"{old[key]},{token}"}
            assert _load(dict(edited)) == _load({"standard": dict(edited)}) == edited
    # What 1.2.1 to 1.5.1 wrote, so a change to the token names can't stop it from being recognized
    written = OLD_AI_TOKEN_RANKINGS[-1]["ignored_tokens"].split(",")
    assert written[:4] == ["Honey Token", "Blueberry", "Bloom", "Duped Baby Love"] and written[-1] == "Duped White Boost"
    assert len(written) == 61


def test_the_default_order_takes_tokens_and_leaves_targets():
    defaults = settingsManager._tokenRankingDefaults()
    preferred, ignored = (defaults[key].split(",") for key in ("preferred_tokens", "ignored_tokens"))
    known = set(LABELS_TOKENS.values())
    assert preferred[:2] == ["Token Link", "Focus"]
    assert set(preferred) | set(ignored) <= known and not set(preferred) & set(ignored)
    assert {name for name in known if name.endswith("Target")} <= set(ignored)
    assert not set(preferred) & set(hive_colors.NOT_TOKENS)


@given(bad=st.one_of(st.none(), st.integers(), st.lists(st.text()), st.booleans()))
def test_token_ranking_non_string_values_fall_back_to_defaults(bad):
    """A corrupt ranking file never crashes the load and always yields the default two strings."""
    result = _load({"preferred_tokens": bad, "ignored_tokens": bad})
    assert result == settingsManager._tokenRankingDefaults()


@given(st.integers(min_value=0, max_value=10**6), st.integers(min_value=0, max_value=10**6))
def test_field_normalization_converts_numeric_strings(a, b):
    """Numeric strings in a saved field stayed text instead of becoming numbers."""
    out = settingsManager.normalizeFieldSettings(
        "pine tree",
        {"shape": "lines", "distance": str(a), "width": str(b)},
        {"pine tree": {"shape": "lines", "distance": 1, "width": 4}},
    )
    assert out["distance"] == a
    assert out["width"] == b
    assert out["shape"] == "lines"


@given(st.text(alphabet="ab= \t\n1.'", max_size=60))
@example("   \n")
@example("novalue\n")
@example("=5\n")
def test_read_settings_file_never_crashes_on_junk_lines(tmp_path_factory, raw):
    """Blank, whitespace-only or '='-less lines in a settings file raised ValueError."""
    path = tmp_path_factory.mktemp("s") / "timings.txt"
    path.write_text(raw)
    out = settingsManager._readSettingsFileUncached(str(path), {})
    assert all(isinstance(k, str) and k for k in out)


@given(st.dictionaries(st.from_regex(r"[a-z][a-z_]{0,8}", fullmatch=True).filter(lambda k: k != "max_convert_time"),
                       st.integers(-1000, 1000), max_size=6),
       st.lists(st.sampled_from(["", "   ", "garbage", "=oops"]), max_size=4))


def test_read_settings_file_keeps_good_lines_among_bad_ones(tmp_path_factory, good, junk):
    """Malformed lines are skipped and valid key=value lines still come back."""
    lines = [f"{k}={v}" for k, v in good.items()] + junk
    path = tmp_path_factory.mktemp("s") / "timings.txt"
    path.write_text("\n".join(lines))
    assert settingsManager._readSettingsFileUncached(str(path), {}) == good


def test_red_and_white_ai_rankings_are_saved_apart_from_mixed_ai():
    """Red AI and White AI start from their own hive's preset, and saving one order leaves the others alone."""
    flat = {"preferred_tokens": "Haste", "ignored_tokens": "Focus"}
    red = {"preferred_tokens": "Melody", "ignored_tokens": "Haste"}
    store = {"sunflower": dict(flat)}
    with mock.patch.object(settingsManager, "loadFuzzyAITokenRankings", lambda strict=False: store), \
            mock.patch.object(settingsManager, "saveFuzzyAITokenRankings", store.update):
        assert settingsManager.loadFuzzyAITokenRanking("sunflower", "red") == hive_colors.preset_ranking("red")
        settingsManager.saveFuzzyAITokenRanking("sunflower", red, "red")
        assert store == {"sunflower": {"standard": flat, "red": red}}
        settingsManager.saveFuzzyAITokenRanking("sunflower", {"preferred_tokens": "Pulse"})
        assert settingsManager.loadFuzzyAITokenRanking("sunflower")["preferred_tokens"] == "Pulse"
        assert settingsManager.loadFuzzyAITokenRanking("sunflower", "red") == red
        assert settingsManager.loadFuzzyAITokenRanking("sunflower", "white") == hive_colors.preset_ranking("white")
        settingsManager.saveFuzzyAITokenRanking("sunflower", flat, "white")
        assert settingsManager.loadFuzzyAITokenRanking("sunflower", "white") == flat
        assert settingsManager.loadFuzzyAITokenRanking("sunflower", "red") == red


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    monkeypatch.setattr(settingsManager, "getProfilesDir", lambda: str(tmp_path))
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    return tmp_path


@pytest.mark.parametrize("name, copy_age, replaced", [
    ("fuzzy_ai_gather.py", 100, True),   # an old copy left behind by git pull
    ("fuzzy_ai_gather.py", -100, False),  # edited after the shipped file
    ("snake.py", 100, False),            # not one of the built-in AI patterns
])
def test_only_old_copies_of_the_ai_patterns_are_refreshed(tmp_path, monkeypatch, name, copy_age, replaced):
    defaults, patterns = tmp_path / "defaults" / "patterns", tmp_path / "patterns"
    monkeypatch.setattr(settingsManager, "getSettingsDir", lambda: str(tmp_path))
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: str(patterns))
    defaults.mkdir(parents=True)
    patterns.mkdir()
    (defaults / name).write_text("shipped")
    (patterns / name).write_text("current")
    os.utime(defaults / name, (1000, 1000))
    os.utime(patterns / name, (1000 - copy_age, 1000 - copy_age))
    settingsManager.ensureDefaultPatterns()
    assert (patterns / name).read_text() == ("shipped" if replaced else "current")


def test_startup_and_the_updater_replace_the_same_patterns():
    from modules.misc.update import PATTERN_OVERWRITE_EXCEPTIONS
    assert settingsManager.BUILT_IN_AI_PATTERNS == PATTERN_OVERWRITE_EXCEPTIONS


def test_an_ai_pattern_that_cannot_be_replaced_does_not_stop_startup(tmp_path, monkeypatch):
    defaults, patterns = tmp_path / "defaults" / "patterns", tmp_path / "patterns"
    monkeypatch.setattr(settingsManager, "getSettingsDir", lambda: str(tmp_path))
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: str(patterns))
    defaults.mkdir(parents=True)
    patterns.mkdir()
    (defaults / "blooms_ai.py").write_text("shipped")
    (patterns / "blooms_ai.py").write_text("current")
    os.utime(patterns / "blooms_ai.py", (1000, 1000))
    monkeypatch.setattr(settingsManager.shutil, "copy2", mock.Mock(side_effect=PermissionError(13, "Permission denied")))
    settingsManager.ensureDefaultPatterns()
    assert (patterns / "blooms_ai.py").read_text() == "current"


@pytest.mark.parametrize("import_settings, shape, stored, filename, fallback", [
    (False, "pineskirt", "pineskirt", "PineSkirt.py", False),
    (True, "pineskirt", "pineskirt", "PineSkirt.py", False),
    (True, "PineSkirt", "PineSkirt", "PineSkirt.py", False),
    (True, "pine_dupe_v12", "pine_dupe", "pine_dupe.py", False),
    (False, "e_lol", "e_lol", "e_lol.py", False),
    (True, "not-installed", "auryn", "auryn.py", False),
    (False, "not-installed", "not-installed", "e_lol.py", True),
])
def test_gather_pattern_filename_after_reload(profiles, monkeypatch, import_settings, shape, stored, filename, fallback):
    project = Path(settingsManager.getProjectRoot())
    patterns = profiles / "settings" / "patterns"
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: str(patterns))
    settingsManager.ensureDefaultPatterns()
    defaults = profiles / "settings" / "defaults" / "patterns"
    defaults.mkdir(parents=True)
    (defaults / "e_lol.py").write_bytes((patterns / "e_lol.py").read_bytes())

    keyboard_module = ModuleType("modules.controls.keyboard")
    keyboard_module.keyboard = mock.Mock()
    spec = importlib.util.spec_from_file_location("gather_session_test", project / "src/modules/gather_session.py")
    gather = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {keyboard_module.__name__: keyboard_module}):
        spec.loader.exec_module(gather)
    # Record the real file the runner reads without compiling or executing its movement code.
    monkeypatch.setattr(gather, "compile", lambda source, path, mode: Path(path), raising=False)
    monkeypatch.setattr(gather, "exec", lambda path, ns: ns.update(opened=path), raising=False)

    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(profiles / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "profileName", "roundtrip")
    settingsManager.initializeMacroProfile("roundtrip")
    field = settingsManager.loadSettings()["fields"][0]
    assert field == "pine tree"
    settingsManager.saveGatherEntry(0, field, {**settingsManager.loadGatherEntry(0), "shape": shape})
    if import_settings:
        exported = settingsManager.exportFieldSettings(field, 0)
        assert json.loads(exported)["settings"]["shape"] == shape
        result = settingsManager.importFieldSettings(field, exported, 0)
        assert result["success"]
        assert result["missing_patterns"] == (["'not-installed' → 'auryn'"] if shape == "not-installed" else [])

    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    profile = settingsManager.loadMacroProfile("roundtrip")
    assert not profile["errors"]
    entry = gather.gather_entries(profile["profile_settings"], profile["fields"], field)[0][1]
    assert entry["shape"] == stored
    alerts = []
    runner = gather.GatherPatternRunner(profiles, entry["shape"], lambda name, error: alerts.append(name))
    namespace = {}
    assert runner.run_cycle(namespace) == ("e_lol" if fallback else stored)
    assert namespace["opened"] == (defaults if fallback else patterns) / filename
    assert alerts == ([shape] if fallback else [])
    assert keyboard_module.keyboard.releaseMovement.call_count == int(fallback)


@pytest.mark.parametrize("method", ["create", "duplicate", "fuzzy_import", "natro_import"])
def test_new_profiles_reject_dot_prefixed_names(profiles, method):
    assert settingsManager.createProfile("source")[0]
    if method == "create":
        result = settingsManager.createProfile("  .Evening  ")
    elif method == "duplicate":
        result = settingsManager.duplicateProfile("source", ".evening")
    elif method == "fuzzy_import":
        ok, content, _ = settingsManager.exportProfile("source")
        assert ok
        result = settingsManager.importProfileContent(content, ".evening")
    else:
        ini = "[Gather]\nFieldName1=Sunflower\nFieldPattern1=Squares\n"
        result = settingsManager.importNatroConfig(ini, ".evening")

    ok, message = result
    assert (ok, message, sorted(p.name for p in profiles.iterdir())) == (
        False, "Profile name cannot start with a dot", ["source"],
    )


@pytest.mark.parametrize("name", [".", ".."])
def test_new_profiles_still_reject_special_directory_names(profiles, name):
    assert settingsManager.createProfile(name) == (False, "Invalid profile name")
    assert not list(profiles.iterdir())


def test_existing_hidden_profile_can_still_be_read_and_copied(profiles):
    settingsManager.ensureProfileFiles(".legacy")
    settings_file = profiles / ".legacy" / "settings.txt"
    original = settings_file.read_bytes()

    assert not settingsManager.loadMacroProfile(".legacy")["errors"]
    assert settingsManager.listProfiles() == []
    ok, message = settingsManager.duplicateProfile(".legacy", " Evening.v2 ")
    assert ok, message
    assert settingsManager.listProfiles() == ["evening.v2"]
    assert (profiles / "evening.v2" / "settings.txt").read_bytes() == original
    assert settings_file.read_bytes() == original


@pytest.mark.parametrize("shape, installed", [
    ("Fuzzy_AI_Gather", "fuzzy_ai_gather"),
    ("Red_AI_Gather", "red_ai_gather"),
    ("BLOOMS_AI", "blooms_ai"),
])
def test_importing_an_ai_pattern_in_another_case_stores_its_id(profiles, monkeypatch, shape, installed):
    patterns = profiles / "patterns"
    patterns.mkdir()
    (patterns / f"{installed}.py").write_text("")
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: str(patterns))
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(profiles / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "profileName", "roundtrip")
    settingsManager.initializeMacroProfile("roundtrip")

    result = settingsManager.importFieldSettings("pine tree", json.dumps({"shape": shape}), 0)

    assert result["success"] and not result["missing_patterns"]
    assert settingsManager.loadGatherEntry(0)["shape"] == installed


def import_profile(**sections):
    data = {"profile_name": "shared", "settings": {}, "fields": {}, "generalsettings": {}, **sections}
    ok, message = settingsManager.importProfileContent(json.dumps(data), "shared")
    assert ok, message
    return message, settingsManager._getMacroProfileStore().load("shared")


URL = "https://example.invalid/hook"


@pytest.mark.parametrize("section", ["settings", "generalsettings"])
@pytest.mark.parametrize("entry", [
    *({"note": f"1{newline}webhook_link={URL}"} for newline in ("\n", "\r", "\v", "\f", "\x1c", "\x85", "\u2028", "\u2029")),
    {"note": f"1\ndiscord_bot_token={URL}"},
    {"note": f"1\nfallback_private_server_link_1={URL}"},
    {"note": f"'1\\nwebhook_link={URL}'"},
    {"note": f"1max_convert_time={URL}"},
    {f"x\nwebhook_link": URL},
    {f"webhook_link={URL}": "1"},
    {" webhook_link ": URL},
    {"route_default": f"  {URL}"},
    {"route_default": f"'{URL}'"},
    {"route_default": f"\"'  {URL}'\""},
    {"route_default": {"source": "x", "value": {"source": "x", "value": URL}}},
    {"route_default": f"{{'source': 'x', 'value': \"'{URL}'\"}}"},
    {"note": f"\"'1\\\\nwebhook_link={URL}'\""},
    {"note": f"'\\u006dax_convert_time={URL}'"},
])
def test_import_ignores_private_and_malformed_settings(profiles, section, entry):
    _, loaded = import_profile(**{section: {**entry, "bees": 40}})
    assert URL not in str(loaded["settings"])
    assert loaded["settings"]["bees"] == 40 and not loaded["errors"]


def test_import_names_what_it_left_out(profiles):
    message, _ = import_profile(generalsettings={"note": "a\nb"})
    assert message.endswith("Left out invalid settings: 'note'")


def test_import_keeps_nested_text_with_several_lines(profiles):
    rules = {"gather": {"note": "first\nsecond\u2028third"}}
    message, loaded = import_profile(settings={"task_rules": rules},
                                     fields={"sunflower": {"note": "first\nsecond"}})
    assert loaded["settings"]["task_rules"] == rules
    assert loaded["fields"]["sunflower"]["note"] == "first\nsecond"
    assert "Left out" not in message


def test_import_keeps_non_english_text(profiles):
    value = "1Â\u2026webhook_link=x"  # written as cp1252, these bytes read back as a line break
    _, loaded = import_profile(generalsettings={"note": value})
    assert loaded["settings"]["note"] == value and not loaded["settings"]["webhook_link"]


def test_natro_import_keeps_one_line_per_setting(profiles):
    ini = f"[Gather]\nFieldName1=None\n[Boost]\nStickerPrinterEgg=basic\n webhook_link={URL}\n"
    ok, message = settingsManager.importNatroConfig(ini, "shared")
    assert ok, message
    assert not settingsManager._getMacroProfileStore().load("shared")["settings"]["webhook_link"]


@pytest.mark.parametrize("collect, enabled, loot, wait, warned", [
    pytest.param("MondoAction=Buff\nMondoSecs=90", True, False, 1.5, False, id="timed-buff"),
    pytest.param("MondoAction=Buff\nMondoSecs=0", True, False, 0, False, id="zero-second-buff"),
    pytest.param("MondoAction=Buff", True, False, 2, False, id="default-buff-duration"),
    pytest.param("MondoSecs=45", True, False, 0.75, False, id="default-action"),
    pytest.param("MondoAction=Kill\nMondoLootDirection=Random\nMondoSecs=90", True, True, 2, False, id="kill-with-loot"),
    pytest.param("MondoAction=Kill\nMondoLootDirection=Ignore", False, False, 2, True, id="kill-without-loot"),
    pytest.param("MondoAction=Tag", False, False, 2, True, id="tag"),
    pytest.param("MondoAction=Guid", False, False, 2, True, id="guid"),
])
def test_natro_mondo_choice_survives_profile_reload(profiles, monkeypatch, collect, enabled, loot, wait, warned):
    ini = "[Gather]\nFieldName1=Sunflower\nFieldPattern1=Squares\n[Collect]\nMondoBuffCheck=1\n" + collect + "\n"
    ok, message = settingsManager.importNatroConfig(ini, "shared")
    assert ok, message
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    loaded = settingsManager.loadMacroProfile("shared")
    assert not loaded["errors"]
    settings = loaded["settings"]
    assert (settings["mondo_buff"], settings["mondo_buff_loot"], settings["mondo_buff_wait"]) == (enabled, loot, wait)
    assert settings["mondo_buff_damage"] is False
    assert ("Not carried over: Mondo Buff" in message) is warned


def test_natro_disabled_mondo_keeps_fuzzy_defaults(profiles, monkeypatch):
    ini = "[Gather]\nFieldName1=Sunflower\nFieldPattern1=Squares\n[Collect]\nMondoBuffCheck=0\nMondoAction=Guid\n"
    ok, message = settingsManager.importNatroConfig(ini, "shared")
    assert ok, message
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    settings = settingsManager.loadMacroProfile("shared")["settings"]
    assert (settings["mondo_buff"], settings["mondo_buff_loot"], settings["mondo_buff_wait"]) == (False, True, 2)
    assert "Mondo Buff" not in message


@pytest.mark.parametrize("key,value", [("note", f"1\u2028webhook_link={URL}"), ("x\nwebhook_link", URL),
                                       ("webhook_link=x", URL)])
def test_writers_refuse_entries_that_would_read_back_differently(profiles, key, value):
    import_profile()
    store = settingsManager._getMacroProfileStore()
    with pytest.raises(settingsManager.MacroProfileValidationError):
        store.apply_change("shared", "general", key, value)
    with pytest.raises(settingsManager.MacroProfileValidationError):
        settingsManager.saveDict(str(profiles / "other.txt"), {key: value})
    assert not store.load("shared")["settings"]["webhook_link"]


def test_failed_import_leaves_no_profile_behind(profiles, monkeypatch):
    def fail(self, profile):
        raise settingsManager.MacroProfileError("broken")
    monkeypatch.setattr(settingsManager.MacroProfileStore, "initialize", fail)
    data = {"profile_name": "shared", "settings": {}, "fields": {}, "generalsettings": {}}
    ok, _ = settingsManager.importProfileContent(json.dumps(data), "shared")
    assert not ok and not list(profiles.iterdir())


@pytest.mark.parametrize("sections", [
    {"fields": {"sunflower": {"note": "\"'\\\\u006dax_convert_time=9'\""}}},
    {"settings": {"fields_settings": [{"note": "'\\u006dax_convert_time=9'"}]}},
    {"fields": ["not", "an", "object"]},
    {"settings": {"fields_settings": "[{'note': \"'\\\\u006dax_convert_time=9'\"}]"}},
])
def test_imported_field_settings_can_still_be_saved(profiles, sections):
    message, loaded = import_profile(**sections)
    assert "Left out" in message and not loaded["errors"]
    store = settingsManager._getMacroProfileStore()
    store.save_gather_entry("shared", 0, loaded["settings"]["fields"][0], {})
    store.save_field("shared", "sunflower", loaded["fields"]["sunflower"])


def test_import_keeps_superscript_digits(profiles):
    message, loaded = import_profile(settings={"note": "²"}, fields={"sunflower": {"note": "².1"}})
    assert loaded["settings"]["note"] == "²" and "Left out" not in message


@pytest.fixture
def gather_profile(profiles, monkeypatch):
    bundled_patterns = f"{settingsManager.getSettingsDir()}/defaults/patterns"
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: bundled_patterns)
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(profiles / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "profileName", "default")
    settingsManager.initializeMacroProfile()


def test_gather_json_import_uses_exported_width_instead_of_slot_preset(gather_profile, monkeypatch):
    source, target = settingsManager.loadSettings()["fields"][:2]
    raw = settingsManager.exportFieldSettings(source, 0)
    exported = json.loads(raw)["settings"]
    assert "pattern_presets" not in exported

    original = settingsManager.loadGatherEntry(1)
    settingsManager.saveGatherEntry(1, target, {**original, "width": 5})
    settingsManager.saveGatherEntry(1, target, {**settingsManager.loadGatherEntry(1), "shape": exported["shape"]})
    settingsManager.saveGatherEntry(1, target, {**settingsManager.loadGatherEntry(1), "width": 6})
    settingsManager.saveGatherEntry(1, target, {**settingsManager.loadGatherEntry(1), "shape": original["shape"]})
    assert settingsManager.loadGatherEntry(1)["width"] == 5

    result = settingsManager.importFieldSettings(target, raw, 1)
    assert result["success"] and not result["missing_patterns"]
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    imported = settingsManager.loadGatherEntry(1)
    assert imported["shape"] == exported["shape"]
    assert imported["width"] == exported["width"]
    assert imported["pattern_presets"][imported["shape"]]["width"] == exported["width"]
    assert imported["pattern_presets"][original["shape"]]["width"] == 5
    assert settingsManager.loadGatherEntry(0)["width"] == exported["width"]


def test_gather_json_import_uses_exported_shift_lock_instead_of_nested_preset(gather_profile, monkeypatch):
    source, target = settingsManager.loadSettings()["fields"][:2]
    original = settingsManager.loadGatherEntry(0)
    settingsManager.saveGatherEntry(0, source, original)
    settingsManager.saveBasicGatherSlot(0, source, source, True, shift_lock=False)
    raw = settingsManager.exportFieldSettings(source, 0)
    exported = json.loads(raw)["settings"]
    assert exported["shift_lock"] is False
    assert exported["pattern_presets"][exported["shape"]]["shift_lock"] is True

    result = settingsManager.importFieldSettings(target, raw, 1)
    assert result["success"] and not result["missing_patterns"]
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    imported = settingsManager.loadGatherEntry(1)
    assert imported["shape"] == exported["shape"]
    assert imported["shift_lock"] is False
    assert imported["pattern_presets"][imported["shape"]]["shift_lock"] is False


def _save_gather_shape(field, shape, **changes):
    current = settingsManager.loadGatherEntry(1)
    preset = current.get("pattern_presets", {}).get(shape, {})
    settingsManager.saveGatherEntry(1, field, {**current, **preset, "shape": shape, **changes})


# Unedited Stump export from the bundled profile at 44e516cd25b5c4d6dd4910b9bbbeb28f87f5947a.
LEGACY_STUMP_EXPORT = '''{
  "shift_lock": false,
  "field_drift_compensation": false,
  "shape": "squares",
  "size": "s",
  "width": 2,
  "invert_lr": false,
  "invert_fb": false,
  "turn": "right",
  "turn_times": 2,
  "mins": 8,
  "backpack": 95,
  "return": "walk",
  "start_location": "lower right",
  "distance": 3,
  "goo": false,
  "goo_interval": 3
}'''


def test_gather_json_import_keeps_infinite_gathering_omitted_from_legacy_export(gather_profile, monkeypatch):
    target = settingsManager.loadSettings()["fields"][1]
    outgoing = settingsManager.loadGatherEntry(1)["shape"]
    _save_gather_shape(target, "squares")
    _save_gather_shape(target, "squares", infinite_gather=True, width=6)
    _save_gather_shape(target, outgoing)

    result = settingsManager.importFieldSettings(target, LEGACY_STUMP_EXPORT, 1)
    assert result["success"] and not result["missing_patterns"]
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    saved = settingsManager.loadGatherEntry(1)
    assert (saved["shape"], saved["width"], saved["infinite_gather"]) == ("squares", 2, True)

    _save_gather_shape(target, outgoing)
    _save_gather_shape(target, "squares")
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    restored = settingsManager.loadGatherEntry(1)
    assert (restored["width"], restored["infinite_gather"]) == (2, True)


def test_gather_json_import_only_overrides_options_present_in_partial_presets(gather_profile, monkeypatch):
    target = settingsManager.loadSettings()["fields"][1]
    outgoing = settingsManager.loadGatherEntry(1)["shape"]
    _save_gather_shape(target, "lines")
    _save_gather_shape(target, "lines", width=6, mins=16, infinite_gather=True)
    _save_gather_shape(target, outgoing)

    raw = json.dumps({"metadata": {}, "settings": {
        "shape": "lines", "width": "5", "pattern_presets": {"lines": {"width": "7", "mins": "12"}},
    }})
    result = settingsManager.importFieldSettings(target, raw, 1)
    assert result["success"] and not result["missing_patterns"]
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    saved = settingsManager.loadGatherEntry(1)
    for actual in (saved, saved["pattern_presets"]["lines"]):
        assert (actual["width"], actual["mins"], actual["infinite_gather"]) == (5, 12, True)


@pytest.mark.parametrize("shape", ["lines", "red_ai_gather"])
def test_gather_json_import_keeps_the_slots_other_ai_presets(gather_profile, monkeypatch, shape):
    target = settingsManager.loadSettings()["fields"][1]
    outgoing = settingsManager.loadGatherEntry(1)["shape"]
    _save_gather_shape(target, "red_ai_gather")
    _save_gather_shape(target, "red_ai_gather", mins=29, red_ai_precision_stacks=7)
    _save_gather_shape(target, "blooms_ai")
    _save_gather_shape(target, "blooms_ai", mins=31)
    _save_gather_shape(target, outgoing)

    # The import brings its own pattern's preset, which still replaces the slot's
    raw = json.dumps({"shape": shape, "mins": 11, "pattern_presets": {shape: {"shape": shape, "mins": 11}}})
    assert settingsManager.importFieldSettings(target, raw, 1)["success"]
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    saved = settingsManager.loadGatherEntry(1)
    assert (saved["shape"], saved["mins"]) == (shape, 11)
    presets = saved["pattern_presets"]
    assert presets["blooms_ai"]["mins"] == 31
    assert presets["red_ai_gather"]["mins"] == (11 if shape == "red_ai_gather" else 29)
    assert presets["red_ai_gather"]["red_ai_precision_stacks"] == 7


@pytest.mark.parametrize("entry", [0, None])
def test_gather_json_import_keeps_every_preset_it_contains_and_the_others_saved(gather_profile, entry):
    field = settingsManager.loadSettings()["fields"][0]
    load = (lambda: settingsManager.loadFields()[field]) if entry is None else (lambda: settingsManager.loadGatherEntry(entry))
    save = (lambda data: settingsManager.saveField(field, data)) if entry is None else (
        lambda data: settingsManager.saveGatherEntry(entry, field, data))
    save({**load(), "shape": "blooms_ai"})
    save({**load(), "width": 7})
    save({**load(), "shape": "e_lol"})
    save({**load(), "width": 5})

    raw = json.dumps({"shape": "red_ai_gather", "width": 4, "pattern_presets": {"e_lol": {"shape": "e_lol", "width": 8}}})
    assert settingsManager.importFieldSettings(field, raw, entry)["success"]
    imported = load()
    assert (imported["shape"], imported["width"]) == ("red_ai_gather", 4)
    widths = {pattern: preset["width"] for pattern, preset in imported["pattern_presets"].items()}
    assert (widths["blooms_ai"], widths["e_lol"]) == (7, 8)


def test_gather_json_import_preserves_omitted_active_setting_on_same_shape(gather_profile, monkeypatch):
    target = settingsManager.loadSettings()["fields"][1]
    shape = settingsManager.loadGatherEntry(1)["shape"]
    _save_gather_shape(target, shape, shift_lock=False)
    settingsManager.saveBasicGatherSlot(1, target, target, True, shift_lock=True)

    result = settingsManager.importFieldSettings(target, json.dumps({"shape": shape, "width": 6}), 1)
    assert result["success"] and not result["missing_patterns"]
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    saved = settingsManager.loadGatherEntry(1)
    assert saved["width"] == 6
    assert saved["shift_lock"] is True
    assert saved["pattern_presets"][shape]["shift_lock"] is True


def test_blooms_ai_fills_the_bag_by_default_but_keeps_a_saved_limit(profiles, monkeypatch):
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(profiles / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "profileName", "blooms")
    settingsManager.initializeMacroProfile("blooms")
    fields = settingsManager.loadFields()
    assert {field["pattern_presets"]["blooms_ai"]["backpack"] for field in fields.values()} == {100}
    assert fields["rose"]["backpack"] == fields["rose"]["pattern_presets"]["fuzzy_ai_gather"]["backpack"] == 95

    rose = fields["rose"]
    rose["pattern_presets"]["blooms_ai"]["backpack"] = 80
    assert settingsManager.normalizeFieldSettings("rose", rose)["pattern_presets"]["blooms_ai"]["backpack"] == 80
    # A profile from before the Blooms AI preset existed starts it from the field's own limit.
    del rose["pattern_presets"]["blooms_ai"]
    assert settingsManager.normalizeFieldSettings("rose", rose)["pattern_presets"]["blooms_ai"]["backpack"] == 95


def test_an_old_profile_without_pattern_presets_keeps_its_limit_for_blooms_ai(profiles, monkeypatch):
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(profiles / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "profileName", "old")
    (profiles / "old").mkdir()
    (profiles / "old" / "fields.txt").write_text(repr({"rose": {"shape": "e_lol", "backpack": 80}}))
    settingsManager.initializeMacroProfile("old")
    rose = settingsManager.loadFields()["rose"]
    assert rose["backpack"] == rose["pattern_presets"]["blooms_ai"]["backpack"] == 80
    # Fuzzy AI Gather still starts from its bundled defaults.
    default = settingsManager.loadDefaultFields()["rose"]["pattern_presets"]["fuzzy_ai_gather"]
    preset = rose["pattern_presets"]["fuzzy_ai_gather"]
    assert {key: preset[key] for key in ("backpack", "mins", "return")} == {"backpack": 95, "mins": 8, "return": "walk"}
    assert preset == default


@pytest.mark.parametrize("entry", [1, None])
def test_gather_json_import_without_sprinkler_spread_keeps_the_fields_choice(gather_profile, entry):
    target = settingsManager.loadSettings()["fields"][1]
    choice = {"spread_sprinklers": False, "sprinkler_spacing": 12}
    settingsManager.updateGatherEntries(target, choice)
    assert settingsManager.importFieldSettings(target, json.dumps({"shape": "squares"}), entry)["success"]
    saved = settingsManager.loadFields()[target] if entry is None else settingsManager.loadGatherEntry(entry)
    assert saved["shape"] == "squares"
    # Switching to a pattern puts its preset over the current settings
    for settings in (saved, {**saved, **saved["pattern_presets"]["blooms_ai"]}):
        assert {key: settings[key] for key in choice} == choice


def test_gather_json_import_matches_nested_preset_for_renamed_shape(gather_profile, monkeypatch):
    target = settingsManager.loadSettings()["fields"][1]
    raw = json.dumps({"shape": "octo_v4", "pattern_presets": {"octo_v4": {"width": "7"}}})
    result = settingsManager.importFieldSettings(target, raw, 1)
    assert result["success"] and not result["missing_patterns"]
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    saved = settingsManager.loadGatherEntry(1)
    assert (saved["shape"], saved["width"]) == ("octo", 7)
    assert saved["pattern_presets"]["octo"]["width"] == 7


def test_gather_json_import_without_a_shape_keeps_the_slot_shape(gather_profile, monkeypatch):
    target = settingsManager.loadSettings()["fields"][1]
    default_shape = settingsManager.loadGatherEntry(1)["shape"]
    _save_gather_shape(target, "lines", mins=16)

    result = settingsManager.importFieldSettings(target, json.dumps({"width": 6}), 1)

    assert result["success"]
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    saved = settingsManager.loadGatherEntry(1)
    assert default_shape != "lines"
    assert (saved["shape"], saved["width"], saved["mins"]) == ("lines", 6, 16)
    assert saved["pattern_presets"]["lines"]["width"] == 6


def test_a_pepper_slot_saved_before_red_ai_starts_it_from_the_field_preset(gather_profile):
    general = {"shape": "e_lol", "mins": 8, "pattern_presets": {"fuzzy_ai_gather": {"shape": "fuzzy_ai_gather", "mins": 21}}}

    def slot(**settings):
        settingsManager.saveProfileSetting("fields", ["pepper"] + settingsManager.loadSettings()["fields"][1:])
        settingsManager.saveProfileSetting("fields_settings", [{**general, **settings}])
        return settingsManager.loadGatherEntry(0)

    old = slot()
    red = old["pattern_presets"]["red_ai_gather"]
    assert (red["mins"], red["backpack"], red["red_ai_precision_stacks"]) == (13, 95, 9)
    assert old["mins"] == 8 and old["pattern_presets"]["fuzzy_ai_gather"]["mins"] == 21
    # Settings the slot already has for Red AI stay
    own = {"shape": "red_ai_gather", "mins": 29}
    assert slot(pattern_presets={"red_ai_gather": own})["pattern_presets"]["red_ai_gather"] == own
    assert "red_ai_gather" not in slot(shape="red_ai_gather", mins=29)["pattern_presets"]


def _old_pepper_slot(**field_red):
    """A Pepper slot saved before Red AI had Pepper settings, in a field whose Red AI settings were changed."""
    fields = settingsManager.loadFields()
    fields["pepper"]["pattern_presets"]["red_ai_gather"].update(field_red)
    settingsManager.saveField("pepper", fields["pepper"])
    settingsManager.saveProfileSetting("fields", ["pepper"] + settingsManager.loadSettings()["fields"][1:])
    settingsManager.saveProfileSetting("fields_settings", [{
        "shape": "e_lol", "mins": 8, "backpack": 80,
        "pattern_presets": {"fuzzy_ai_gather": {"shape": "fuzzy_ai_gather", "mins": 21}},
    }])


def _saved_slot():
    return settingsManager.loadSettings()["fields_settings"][0]


def test_switching_an_old_pepper_slot_to_red_ai_from_discord_uses_the_field_preset(gather_profile):
    _old_pepper_slot()
    settingsManager.updateGatherEntrySetting(0, "pepper", "shape", "red_ai_gather")
    saved = _saved_slot()
    assert (saved["shape"], saved["mins"], saved["backpack"], saved["red_ai_precision_stacks"]) == (
        "red_ai_gather", 13, 95, 9)
    assert saved["pattern_presets"]["fuzzy_ai_gather"]["mins"] == 21

    # What the slot then saves for Red AI is kept when it leaves Red AI and comes back
    settingsManager.updateGatherEntrySetting(0, "pepper", "mins", 29)
    settingsManager.updateGatherEntrySetting(0, "pepper", "shape", "e_lol")
    settingsManager.updateGatherEntrySetting(0, "pepper", "shape", "red_ai_gather")
    assert _saved_slot()["mins"] == 29


def test_comparing_red_ai_on_an_old_pepper_slot_uses_the_field_preset(gather_profile):
    pytest.importorskip("pyautogui")
    from modules.gather_session import gather_entries

    _old_pepper_slot()
    settings = {**settingsManager.loadSettings(), "fields_enabled": [True]}
    (_, entry), = gather_entries(settings, settingsManager.loadFields(), "pepper")
    trial = with_pattern(entry, "red_ai_gather")
    assert (trial["width"], trial["red_ai_precision_stacks"], trial["red_ai_precision_seconds"]) == (5, 9, 20)
    assert (trial["mins"], trial["backpack"]) == (8, 80)


@pytest.mark.parametrize("save", [
    lambda: settingsManager.updateGatherEntrySetting(0, "pepper", "mins", 10),
    lambda: settingsManager.saveBasicGatherSlot(0, "pepper", "pepper", True, shift_lock=True),
], ids=["one setting", "basic form"])
def test_a_discord_edit_of_an_old_pepper_slot_keeps_the_fields_red_ai_settings(gather_profile, save):
    _old_pepper_slot(mins=17)
    save()
    presets = _saved_slot()["pattern_presets"]
    assert (presets["red_ai_gather"]["mins"], presets["red_ai_gather"]["backpack"]) == (17, 95)
    assert presets["fuzzy_ai_gather"]["mins"] == 21

    # Settings the slot already has for Red AI win over the field's
    entry = _saved_slot()
    entry["pattern_presets"]["red_ai_gather"]["mins"] = 29
    settingsManager.saveProfileSetting("fields_settings", [entry])
    save()
    assert _saved_slot()["pattern_presets"]["red_ai_gather"]["mins"] == 29


def test_rose_and_pepper_start_red_ai_from_their_own_presets(profiles, monkeypatch):
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(profiles / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "profileName", "rosered")
    settingsManager.initializeMacroProfile("rosered")
    fields = settingsManager.loadFields()
    red = fields["rose"]["pattern_presets"]["red_ai_gather"]
    assert (red["size"], red["width"], red["mins"], red["backpack"], red["red_ai_precision_stacks"], red["red_ai_star_purple"]) == ("l", 4, 7, 101, 10, 2)
    pepper = fields["pepper"]["pattern_presets"]["red_ai_gather"]
    assert (pepper["size"], pepper["width"], pepper["turn_times"], pepper["mins"], pepper["backpack"]) == ("m", 5, 2, 13, 95)
    assert (pepper["red_ai_precision_stacks"], pepper["red_ai_precision_seconds"], pepper["red_ai_purple_only"]) == (9, 20, False)
    assert (pepper["red_ai_star_purple"], pepper["red_ai_star_marks"]) == (1, 2)
    assert fields["strawberry"]["pattern_presets"]["red_ai_gather"]["mins"] == fields["strawberry"]["mins"]

    # A Red AI preset the user already has is left alone.
    red["mins"] = 12
    assert settingsManager.normalizeFieldSettings("rose", fields["rose"])["pattern_presets"]["red_ai_gather"]["mins"] == 12

    # A Rose already on Red AI without a preset keeps its own values.
    on_red = {"shape": "red_ai_gather", "mins": 12, "red_ai_precision_stacks": 6}
    kept = settingsManager.normalizeFieldSettings("rose", on_red)["pattern_presets"]["red_ai_gather"]
    assert (kept["mins"], kept["red_ai_precision_stacks"]) == (12, 6)
