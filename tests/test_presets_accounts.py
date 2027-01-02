"""Presets are shared with other people; accounts never are."""

import json
import re

import pytest

from modules.misc import settingsManager
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS, DEFAULT_PROFILE_SETTINGS
from modules.misc.settings_split import ACCOUNT, PRESET, is_preset_setting

EVERY_SETTING = {**DEFAULT_PROFILE_SETTINGS, **DEFAULT_GENERAL_SETTINGS}
PRIVATE = "private-value-must-not-be-shared"


def document(folder, kind, name):
    return json.loads((folder / f"{kind}s" / f"{name}.json").read_text(encoding="utf-8"))


def write(folder, kind, name, data):
    path = folder / f"{kind}s" / f"{name}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_every_setting_is_sorted_into_a_preset_or_an_account():
    """A new setting fails here until it is added to one of the two lists in settings_split."""
    unsorted = [key for key in EVERY_SETTING
                if any(re.fullmatch(p, key) for p in PRESET) == any(re.fullmatch(p, key) for p in ACCOUNT)]
    assert not unsorted
    assert not [p for p in PRESET + ACCOUNT if not any(re.fullmatch(p, key) for key in EVERY_SETTING)]


def test_webhooks_tokens_and_server_links_belong_to_the_account():
    private = [key for key, value in EVERY_SETTING.items() if settingsManager.isSensitiveSetting(key, value)
               or re.search(r"webhook_link|bot_token|server_link|user_id|channel_id", key)]
    assert private
    assert not [key for key in private if is_preset_setting(key)]


def test_an_exported_preset_holds_no_account_setting(storage):
    assert settingsManager.createItem("preset", "test")[0]
    everything = {key: PRIVATE for key in EVERY_SETTING if not is_preset_setting(key)}
    write(storage, "account", "test", {"settings": everything})
    data = document(storage, "preset", "test")
    data["settings"].update(everything)  # a hand-edited preset file
    data["settings"]["something_new"] = PRIVATE
    write(storage, "preset", "test", data)

    ok, content, _ = settingsManager.exportPreset("test")

    assert ok, content
    assert PRIVATE not in content
    exported = json.loads(content)["settings"]
    assert set(exported) == {key for key in EVERY_SETTING if is_preset_setting(key)}


def test_an_exported_preset_holds_no_links(storage):
    link = "https://discord.com/api/webhooks/123/secret"
    assert settingsManager.createItem("preset", "test")[0]
    data = document(storage, "preset", "test")
    data["settings"].update({key: link for key, value in EVERY_SETTING.items()
                             if is_preset_setting(key) and isinstance(value, str)})
    data["fields"]["sunflower"]["note"] = link
    data["token_rankings"] = {"sunflower": {"preferred_tokens": link}}
    write(storage, "preset", "test", data)

    ok, content, _ = settingsManager.exportPreset("test")

    assert ok, content
    assert "secret" not in content


def test_importing_a_preset_never_sets_an_account_setting(storage):
    everything = {key: PRIVATE for key in EVERY_SETTING if not is_preset_setting(key)}
    shared = {"format": "fuzzy-preset", "settings": {**everything, "something_new": PRIVATE}, "fields": {}}

    ok, message = settingsManager.importProfileContent(json.dumps(shared), "shared")

    assert ok, message
    assert document(storage, "preset", "shared")["settings"] == {}
    assert not (storage / "accounts" / "shared.json").exists()


def test_a_preset_round_trips_between_two_people(storage):
    assert settingsManager.createItem("preset", "test")[0]
    assert settingsManager.createItem("account", "test")[0]
    settingsManager.saveProfileSetting("fields", ["rose", "clover", "bamboo"])
    settingsManager.saveGeneralSetting("webhook_link", "https://example.invalid/mine")

    ok, content, _ = settingsManager.exportPreset("test")
    assert ok, content
    ok, message = settingsManager.importProfileContent(content, "copy")
    assert ok, message

    assert document(storage, "preset", "copy")["settings"]["fields"] == ["rose", "clover", "bamboo"]
    assert "mine" not in (storage / "presets" / "copy.json").read_text(encoding="utf-8")


def test_new_patterns_need_a_yes_and_never_replace_your_own(storage, monkeypatch):
    patterns = storage / "patterns"
    patterns.mkdir()
    (patterns / "mine.py").write_text("own = True\n")
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: str(patterns))
    shared = json.dumps({"format": "fuzzy-preset", "settings": {}, "fields": {},
                         "patterns": {"theirs.py": "new = True\n", "mine.py": "own = False\n"}})

    result = settingsManager.importProfileContent(shared, "shared")
    assert result == (False, "This preset adds gather patterns", ["theirs.py"])
    assert not (patterns / "theirs.py").exists() and not (storage / "presets").exists()

    ok, message = settingsManager.importProfileContent(shared, "shared", allow_patterns=True)
    assert ok and "Kept your own version of: mine.py" in message
    assert (patterns / "theirs.py").read_text() == "new = True\n"
    assert (patterns / "mine.py").read_text() == "own = True\n"


@pytest.mark.parametrize("filename", ["../outside.py", "..\\outside.py", ".hidden.py", "tool.exe"])
def test_a_shared_file_cannot_write_outside_the_patterns(storage, filename):
    shared = {"format": "fuzzy-preset", "settings": {}, "fields": {}, "patterns": {filename: "x = 1\n"}}
    ok, message = settingsManager.importProfileContent(json.dumps(shared), "shared", allow_patterns=True)
    assert (ok, message) == (False, "Invalid import file: bad pattern")
    assert not (storage / "presets").exists()


def test_switching_keeps_the_other_half(storage):
    for name in ("test", "second"):
        assert settingsManager.createItem("preset", name)[0]
        assert settingsManager.createItem("account", name)[0]
    settingsManager.saveCurrentProfile()
    settingsManager.initializeMacroProfile()
    settingsManager.saveGeneralSetting("bees", 40)
    settingsManager.saveProfileSetting("fields", ["rose", "clover", "bamboo"])

    assert settingsManager.switchItem("preset", "second")[0]
    assert settingsManager.loadAllSettings()["bees"] == 40
    assert settingsManager.loadAllSettings()["fields"][:3] != ["rose", "clover", "bamboo"]

    assert settingsManager.switchItem("preset", "test")[0]
    assert settingsManager.switchItem("account", "second")[0]
    assert settingsManager.loadAllSettings()["bees"] != 40
    assert settingsManager.loadAllSettings()["fields"][:3] == ["rose", "clover", "bamboo"]


@pytest.fixture
def old_install(storage, monkeypatch):
    """Two profiles as the previous version left them, with their shared progress files."""
    settings = storage / "settings"
    monkeypatch.setattr(settingsManager, "getSettingsDir", lambda: str(settings))
    for name, bees in (("main", 45), ("alt", 25)):
        folder = storage / "profiles" / name
        folder.mkdir(parents=True)
        (folder / "settings.txt").write_text("fields=['rose', 'clover']\ntask_priority_order=['mondo_buff', 'blender']\n")
        (folder / "generalsettings.txt").write_text(f"bees={bees}\nwebhook_link=https://example.invalid/{name}\n")
    (storage / "user").mkdir()
    (storage / "user" / "timings.txt").write_text("wealth_clock=123\n")
    (storage / "current_profile.txt").write_text("alt")
    return storage


def snapshot(folder):
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_old_profiles_become_a_preset_and_an_account_and_stay_as_they_were(old_install):
    before = snapshot(old_install / "profiles")

    settingsManager.convertProfiles()

    assert snapshot(old_install / "profiles") == before
    for name, bees in (("main", 45), ("alt", 25)):
        account = document(old_install, "account", name)["settings"]
        preset = document(old_install, "preset", name)["settings"]
        assert account["bees"] == bees and account["webhook_link"].endswith(name)
        assert preset["fields"][:2] == ["rose", "clover"]
        order = preset["task_priority_order"]
        assert order.index("mondo_buff") < order.index("blender")
        assert "webhook_link" not in preset and "bees" not in preset
        assert (old_install / "user" / "accounts" / name / "timings.txt").read_text() == "wealth_clock=123\n"
    assert (old_install / "user" / "timings.txt").read_text() == "wealth_clock=123\n"
    assert json.loads((old_install / "selection.json").read_text()) == {"preset": "alt", "account": "alt"}


def test_a_converted_profile_is_not_brought_back_or_overwritten(old_install):
    settingsManager.convertProfiles()
    (old_install / "presets" / "main.json").unlink()
    account = (old_install / "accounts" / "main.json").read_bytes()

    settingsManager.convertProfiles()

    assert not (old_install / "presets" / "main.json").exists()
    assert (old_install / "accounts" / "main.json").read_bytes() == account


# Added around 1.5.1: the farming choices go with the preset, what belongs to the player stays in the account.
NEW_IN_PRESET = {"quest_only_beesmas": True, "quest_goo": False, "quest_beesmas_off_tasks": ["feed"],
                 "spider_loot_preferred_tokens": "Treat", "bee_bear_quest": True,
                 "planters_mode_before_off": 2,
                 "planter_drops_after_nectar": False}
NEW_IN_ACCOUNT = {"hotbar2_daily_limit": 5, "buff_sound": "repeat", "stream_fps": 30, "report_history_hours": 48,
                  "boost_tracker_on_top": False, "full_bag_wait": 7, "ping_sticker_pickup": True,
                  "wait_for_bees_after_death": True, "server_finder_bees": 40,
                  "server_finder_hive_color": "red"}


@pytest.mark.parametrize("source", ["installed", "exported"])
def test_a_1_5_1_profile_keeps_its_newer_settings_and_task_order(old_install, source):
    values = {**NEW_IN_PRESET, **NEW_IN_ACCOUNT}
    profile = {key: value for key, value in values.items() if key in DEFAULT_PROFILE_SETTINGS}
    general = {key: value for key, value in values.items() if key in DEFAULT_GENERAL_SETTINGS}
    assert len(profile) + len(general) == len(values)
    order = ["collect_clock", "gather_sunflower", "mondo_buff", "blender"]
    profile["task_priority_order"] = order

    if source == "installed":
        folder = old_install / "profiles" / "main"
        with open(folder / "settings.txt", "a") as f:
            f.write("".join(f"{k}={v!r}\n" for k, v in profile.items() if k != "task_priority_order"))
            f.write(f"task_priority_order={order!r}\n")
        with open(folder / "generalsettings.txt", "a") as f:
            f.write("".join(f"{k}={v!r}\n" for k, v in general.items()))
        settingsManager.convertProfiles()
    else:
        exported = {"profile_name": "main", "settings": profile, "generalsettings": general, "fields": {}}
        ok, message = settingsManager.importProfileContent(json.dumps(exported), "main")
        assert ok, message

    preset = document(old_install, "preset", "main")["settings"]
    account = document(old_install, "account", "main")["settings"]
    for key, value in NEW_IN_PRESET.items():
        assert preset[key] == value and key not in account, key
    for key, value in NEW_IN_ACCOUNT.items():
        assert account[key] == value and key not in preset, key
    assert [task for task in preset["task_priority_order"] if task in order] == order


def test_daily_hotbar_counts_and_learned_data_follow_the_account(storage, monkeypatch):
    for name in ("test", "second"):
        assert settingsManager.createItem("account", name)[0]
    files = ("hotbar_uses.txt", "hotbar_buff_tool_timings.txt", "pattern_trips.json", "walk_check.json")
    first = {name: settingsManager.getUserDataPath(name) for name in files}

    monkeypatch.setattr(settingsManager, "accountName", "second")

    for name in files:
        assert settingsManager.getUserDataPath(name) != first[name], name
