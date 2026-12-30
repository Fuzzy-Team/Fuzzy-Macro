import json
from types import SimpleNamespace

import pytest

import pilot_modules
from modules.gather_session import GatherPatternRunner, field_pattern_variables
from modules.macro import gather
from modules.misc import pilot_features, settingsManager, testing_library
from modules.misc.hive_colors import preset_ranking

NORMAL = {"shape": "snake", "size": "l", "width": 2, "turn": "left", "distance": 9, "start_location": "upper left",
          "backpack": 80, "plant_sprout": False}


@pytest.fixture
def profile(tmp_path, monkeypatch):
    """An empty profile called main, and no tests turned on."""
    profiles = tmp_path / "profiles"
    (profiles / "main").mkdir(parents=True)
    monkeypatch.setattr(settingsManager, "getProfilesDir", lambda: str(profiles))
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(profiles / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "profileName", "main")
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    monkeypatch.setattr(settingsManager, "loadCurrentProfile", lambda: None)
    monkeypatch.setattr(settingsManager, "loadFuzzyAITokenRankings", lambda: {})
    monkeypatch.setattr(testing_library, "active", lambda: {})
    return profiles / "main"


@pytest.fixture
def red_ai(profile, monkeypatch):
    entry = pilot_modules.load("red_ai")
    monkeypatch.setattr(testing_library, "active", lambda: {"red_ai": entry})
    return entry


class Chosen(Exception):
    pass


def chosen_pattern(monkeypatch, field="rose", **call):
    """The pattern a gather would run, stopped before it does anything."""
    def runner(_root, pattern, alert, fatal_exceptions, feature_pattern=None):
        raise Chosen(pattern, feature_pattern)
    monkeypatch.setattr(gather, "GatherPatternRunner", runner)
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {})
    macro = SimpleNamespace(setdat={}, fieldSettings={"rose": dict(NORMAL), "hive hub": dict(NORMAL)}, location="hive",
                            robloxWindow=SimpleNamespace(), closeQuestMenu=lambda: None)
    with pytest.raises(Chosen) as stopped:
        gather.GatherMixin.gather(macro, field, **call)
    assert macro.fieldSettings["rose"] == NORMAL       # nothing is written over the field's own settings
    return stopped.value.args


def test_gathers_are_unchanged_until_red_ai_is_turned_on_for_the_field(red_ai, monkeypatch):
    assert chosen_pattern(monkeypatch, fromGatherList=True) == ("snake", None)
    red_ai.save("rose", "enabled", True, "main")
    name, feature = chosen_pattern(monkeypatch, fromGatherList=True)
    assert name == feature.name == "red_ai_gather"
    # a quest or badge that picks a pattern keeps it, and the Hive Hub has no field to play in
    assert chosen_pattern(monkeypatch, settingsOverride={"shape": "e_lol"}) == ("e_lol", None)
    assert chosen_pattern(monkeypatch, field="hive_hub") == ("snake", None)
    monkeypatch.setattr(testing_library, "active", lambda: {})
    assert chosen_pattern(monkeypatch, fromGatherList=True) == ("snake", None)


def test_red_ai_gets_the_red_tokens_and_its_own_camera(red_ai):
    red_ai.save("rose", "enabled", True, "main")
    red_ai.save("rose", "red_ai_star_marks", "3", "main")
    feature = red_ai.gatherPattern("rose", NORMAL)
    settings = {**NORMAL, **feature.settings, "shape": feature.name}
    variables = {**gather.GatherMixin.aiGatherPatternVariables(
        SimpleNamespace(setdat={"ai_token_hive_color": "blue"}), "rose", settings), **feature.variables}
    assert variables["pattern_preferred_tokens"] == preset_ranking("red")["preferred_tokens"]
    ignored = variables["pattern_ignored_tokens"].split(",")
    assert "Inflate Balloons" in ignored and "Rage Token" not in ignored
    assert variables["pattern_red_ai_logic"].make_plan(variables["pattern_red_ai_plan"]).star_marks == 3
    assert variables["pattern_backpack_limit"] == 80 and variables["pattern_field_axis_aligned"]
    assert (settings["turn"], settings["size"], settings["width"]) == ("none", "m", 5)
    assert red_ai.gatherPattern("rose", {**NORMAL, "plant_sprout": True}) is None


def test_red_ai_settings_are_checked_and_kept_per_field(red_ai, profile):
    assert not red_ai.load("Pine_Tree")["settings"]["enabled"]
    assert not red_ai.load("hive hub")["supported"]
    assert red_ai.save("rose", "red_ai_precision_stacks", 99, "main")["settings"]["red_ai_precision_stacks"] == 10
    red_ai.save("pepper", "width", float("nan"), "main")
    saved = json.loads((profile / "features/red_ai.json").read_text())
    assert saved == {"fields": {"rose": {"red_ai_precision_stacks": 10}, "pepper": {"width": 5}}}
    for bad in (("rose", "shape", 1, "main"), ("nowhere", "width", 1, "main"), ("rose", "width", 1, "other")):
        with pytest.raises(ValueError):
            red_ai.save(*bad)


def test_the_default_settings_are_the_default_plan(red_ai):
    logic = pilot_modules.load("red_ai", "logic")
    assert logic.make_plan(red_ai.load("rose")["settings"]) == logic.Plan()


def test_a_broken_test_leaves_the_gather_alone(profile, monkeypatch):
    def broken(*_args):
        raise RuntimeError("broken")
    monkeypatch.setattr(testing_library, "active", lambda: {"red_ai": SimpleNamespace(gatherPattern=broken)})
    assert pilot_features.gatherPattern("rose", NORMAL) is None
    monkeypatch.setattr(testing_library, "active", broken)
    assert pilot_features.gatherPattern("rose", NORMAL) is None


@pytest.mark.parametrize("source, reason", [
    ("raise RuntimeError('no model')", "no model"),
    ("self._broken_state = {'ready': False, 'error': 'no capture'}", "no capture"),
])
def test_a_feature_pattern_that_fails_finishes_the_gather_with_e_lol(tmp_path, monkeypatch, source, reason):
    from modules import gather_session
    monkeypatch.setattr(gather_session, "keyboard", SimpleNamespace(releaseMovement=lambda: None))
    defaults = tmp_path / "settings/defaults/patterns"
    defaults.mkdir(parents=True)
    (defaults / "e_lol.py").write_text("ran.append('e_lol')")
    path = tmp_path / "pattern.py"
    path.write_text(source)
    alerts, ran = [], []
    runner = GatherPatternRunner(tmp_path, "broken", lambda *args: alerts.append(args),
                                 feature_pattern=pilot_features.GatherPattern("broken", str(path), {}, {}))
    owner = SimpleNamespace()
    runner.run_cycle({"self": owner, "ran": ran, **field_pattern_variables({"size": "m", "width": 1})}, owner=owner)
    assert ran == ["e_lol"] and runner.active_pattern == "e_lol"
    assert alerts == [("broken", reason)]


def test_feature_settings_travel_with_an_exported_profile(profile, monkeypatch):
    settingsManager.ensureProfileFiles("main")
    ok, content, _name = settingsManager.exportProfile("main")
    assert ok and "features" not in json.loads(content)     # as before while no feature has settings
    pilot_features.saveSettings("red_ai", {"fields": {"rose": {"enabled": True}}})
    ok, content, _name = settingsManager.exportProfile("main")
    assert ok
    data = json.loads(content)
    data["features"].update({"../evil": {}, "server_finder": "text"})
    ok, message = settingsManager.importProfileContent(json.dumps(data), "copy")
    assert ok and "Left out" in message
    copied = profile.parent / "copy" / "features"
    assert [path.name for path in copied.iterdir()] == ["red_ai.json"]
    assert json.loads((copied / "red_ai.json").read_text()) == {"fields": {"rose": {"enabled": True}}}


def test_damaged_settings_are_not_overwritten(profile):
    path = profile / "features/red_ai.json"
    path.parent.mkdir()
    path.write_text("{damaged")
    assert pilot_features.loadSettings("red_ai") == {}
    with pytest.raises(ValueError):
        pilot_features.saveSettings("red_ai", {"fields": {}})
    assert path.read_text() == "{damaged"


@pytest.mark.parametrize("ids", [[], ["server_finder"], ["red_ai"], ["server_finder", "red_ai"], ["red_ai", "server_finder"]])
def test_real_pilot_archives_load_only_selected_panels(tmp_path, monkeypatch, ids):
    """Exercise the runtime loader and relative imports without a model, network or game."""
    import hashlib
    import io
    import sys
    import zipfile
    import recover

    monkeypatch.setattr(testing_library, "ROOT", tmp_path)
    for name in list(sys.modules):
        if name.startswith("_fuzzy_feature_"):
            monkeypatch.delitem(sys.modules, name)
    recover.write(tmp_path / "src/webapp/version.txt", b"1.5.1")
    records = []
    for feature in ids:
        source = pilot_modules.FEATURES / feature
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as bundle:
            for path in source.iterdir():
                if path.is_file():
                    bundle.write(path, feature + "/" + path.name)
        meta = json.loads((source / "feature.json").read_text())
        body = data.getvalue()
        record = dict(meta, code=meta["prefix"] + "-1", commit="a"*40, sha256=hashlib.sha256(body).hexdigest(),
                      size=len(body))
        recover.write(testing_library.cached(record), body)
        records.append(record)
    monkeypatch.setattr(testing_library, "catalog", lambda: dict(testing_library.EMPTY, tests=records))
    testing_library.active.cache_clear()
    try:
        testing_library.apply([t["code"] for t in records], 0, [], "stable")
        assert list(testing_library.active()) == ids
        assert [panel["id"] for panel in testing_library.panels() if panel["js"]] == ids
        assert all(module.ACTIONS for module in testing_library.active().values())
    finally:
        testing_library.active.cache_clear()
        for name in list(sys.modules):
            if name.startswith("_fuzzy_feature_"):
                sys.modules.pop(name)
