import os

import pytest

from modules.misc import roblox_settings

GOOD = {"PerformanceStatsVisible": "false", "OnScreenProfilerEnabled": "false", "ComputerCameraMovementMode": "1",
        "ComputerMovementMode": "0", "CameraYInverted": "false", "ControlMode": "1", "MouseSensitivity": "1"}
SETDAT = {"macro_mode": "normal", "fields": ["pine_tree"], "fields_enabled": [True]}
FIELDS = {"pine tree": {"shift_lock": False}}


def problems(settings, setdat=SETDAT, fields=FIELDS, **kwargs):
    return roblox_settings.setting_problems(setdat, fields, settings=settings, **kwargs)


def write(path, **values):
    path.write_text("".join(f'<token name="{name}">{value}</token>' for name, value in values.items()))


def test_reads_the_newest_player_settings_file(tmp_path):
    assert roblox_settings.read_settings([str(tmp_path)]) == {}
    old, new = tmp_path / "GlobalBasicSettings_12.xml", tmp_path / "GlobalBasicSettings_13.xml"
    studio = tmp_path / "GlobalBasicSettings_13_Studio.xml"
    write(old, ControlMode=0)
    write(new, ControlMode=1)
    write(studio, ControlMode=0)
    os.utime(old, (1, 1))
    os.utime(new, (2, 2))
    assert roblox_settings.read_settings([str(tmp_path)]) == {"ControlMode": "1"}


def test_good_missing_and_unknown_settings_give_no_warning():
    assert problems(GOOD, scale=100) == []
    assert problems({}, {**SETDAT, "stinger_hunt": True}) == []
    assert problems({name: "unknown" for name in GOOD}, {**SETDAT, "stinger_hunt": True}) == []


@pytest.mark.parametrize("name, value, said", [
    ("PerformanceStatsVisible", "true", "Performance Stats"),
    ("OnScreenProfilerEnabled", "true", "Micro Profiler"),
    ("ComputerCameraMovementMode", "2", "Camera Mode"),
    ("ComputerCameraMovementMode", "4", "Camera Mode"),
    ("ComputerMovementMode", "2", "Click to Move"),
    ("CameraYInverted", "true", "Camera Inverted"),
])
def test_each_setting_is_reported(name, value, said):
    [problem] = problems({**GOOD, name: value})
    assert said in problem


def test_display_scale_other_than_100_is_reported():
    [problem] = problems(GOOD, scale=125)
    assert "125%" in problem


def test_shift_lock_switch_only_matters_when_shift_lock_is_used():
    off = {**GOOD, "ControlMode": "0"}
    assert problems(off) == []
    assert "Shift Lock" in problems(off, fields={"pine tree": {"shift_lock": True}})[0]
    assert "Shift Lock" in problems(off, {**SETDAT, "stinger_hunt": True})[0]


@pytest.mark.parametrize("setdat", [
    {"macro_mode": "normal", "fields": ["pepper"], "fields_enabled": [True]},
    {"macro_mode": "field", "fields": ["pepper"], "fields_enabled": [True]},
    {"macro_mode": "bug", "cooldown_field": "pepper"},
    {"macro_mode": "alt", "alt_mode_field_pending": True, "alt_mode_field": "Pepper"},
    {"macro_mode": "normal", "wind_shrine": True},
    {"macro_mode": "resources", "wind_shrine": True},
    {"macro_mode": "quest", "black_bear_quest": True, "quest_donate_wind_shrine": True},
    {"macro_mode": "field", "cooldown_field": "pepper"},
    {"macro_mode": "boost", "cooldown_field": "pepper"},
    {"macro_mode": "resources", "cooldown_field": "pepper"},
    {"macro_mode": "quest", "black_bear_quest": True, "planters_mode": 1, "cycle1_1_planter": "paper", "cycle1_1_field": "pepper"},
    {"macro_mode": "normal", "planters_mode": 1, "cycle2_3_planter": "paper", "cycle2_3_field": "pepper"},
])
def test_the_cannon_route_to_pepper_needs_shift_lock(setdat):
    off = {**GOOD, "ControlMode": "0"}
    assert "Shift Lock" in problems(off, setdat, {})[0]
    assert problems(off, {**setdat, "walk_to_fields": True}, {}) == []  # the ramp path doesn't use it


@pytest.mark.parametrize("setdat", [
    {"macro_mode": "normal", "fields": ["pepper"], "fields_enabled": [False]},
    {"macro_mode": "bug", "fields": ["pepper"], "fields_enabled": [True]},
    {"macro_mode": "field", "wind_shrine": True},
    {"macro_mode": "quest", "wind_shrine": True},
    {"macro_mode": "boost", "wind_shrine": True},
    {"macro_mode": "bug", "wind_shrine": True},
    {"macro_mode": "resources", "quest_donate_wind_shrine": True},
    {"macro_mode": "resources", "planters_mode": 1, "cycle1_1_planter": "paper", "cycle1_1_field": "pepper"},
    {"macro_mode": "normal", "planters_mode": 0, "cycle1_1_planter": "paper", "cycle1_1_field": "pepper"},
    {"macro_mode": "normal", "planters_mode": 1, "cycle1_1_planter": "none", "cycle1_1_field": "pepper"},
])
def test_no_gap_warning_when_nothing_goes_there(setdat):
    assert problems({**GOOD, "ControlMode": "0"}, setdat, {}) == []


@pytest.mark.parametrize("setdat, walkable", [
    ({"macro_mode": "field", "fields": ["coconut"], "fields_enabled": [True]}, True),
    ({"macro_mode": "normal", "coconut_crab": True}, True),
    ({"macro_mode": "bug", "coconut_crab": True}, True),
    ({"macro_mode": "resources", "coconut_crab": True}, True),
    ({"macro_mode": "normal", "coconut_dispenser": True}, False),
    ({"macro_mode": "resources", "extreme_memory_match": True}, False),
    ({"macro_mode": "quest", "spirit_bear_quest": True}, False),
    ({"macro_mode": "quest", "coconut_crab": True}, True),
    ({"macro_mode": "quest", "extreme_memory_match": True}, False),
    ({"macro_mode": "quest", "black_bear_quest": True, "quest_play_memory_match": True}, False),
])
def test_the_other_routes_past_coconut_need_shift_lock(setdat, walkable):
    off = {**GOOD, "ControlMode": "0"}
    assert "Shift Lock" in problems(off, setdat, {})[0]
    # Walk to Fields has its own route to the field, but the others always take the cannon
    assert bool(problems(off, {**setdat, "walk_to_fields": True}, {})) != walkable


@pytest.mark.parametrize("setdat", [
    {"macro_mode": "field", "coconut_crab": True, "coconut_dispenser": True, "extreme_memory_match": True},
    {"macro_mode": "resources", "spirit_bear_quest": True, "quest_play_memory_match": True},
    {"macro_mode": "quest", "coconut_dispenser": True},
    {"macro_mode": "quest", "quest_beesmas": False, "coconut_crab": True, "extreme_memory_match": True},
])
def test_no_gap_warning_for_tasks_the_mode_skips(setdat):
    assert problems({**GOOD, "ControlMode": "0"}, setdat, {}) == []


def test_sensitivity_only_matters_when_hunting_vicious_bee():
    fast = {**GOOD, "MouseSensitivity": "2"}
    assert problems(fast) == []
    assert "Camera Sensitivity is 2" in problems(fast, {**SETDAT, "stinger_hunt": True})[0]
    assert problems(fast, {**SETDAT, "stinger_hunt": True}, hop_only=True) == []
    assert problems(fast, {**SETDAT, "stinger_hunt": True, "vicious_camera_sensitivity": 2}) == []


HUNTS = {"ControlMode": "0", "MouseSensitivity": "2"}
LOCKED = {"pine tree": {"shift_lock": True}}


@pytest.mark.parametrize("setdat, hop_only", [
    ({**SETDAT, "stinger_hunt": True}, True),  # the Night Hop and Server Hop tools
    ({**SETDAT, "macro_mode": "night", "stinger_hunt": True}, False),
])
def test_hops_need_neither_shift_lock_nor_sensitivity(setdat, hop_only):
    assert problems(HUNTS, setdat, LOCKED, hop_only=hop_only) == []


@pytest.mark.parametrize("setdat", [
    {"macro_mode": "alt", "alt_mode_field_pending": True, "alt_mode_field": "Pine Tree"},
    {"macro_mode": "quest"},
    {"macro_mode": "normal", "brown_bear_quest": True},
    {"macro_mode": "bug", "cooldown_field": "pine tree"},
])
def test_gathers_outside_the_gather_list_need_shift_lock(setdat):
    [problem] = problems({"ControlMode": "0"}, setdat, LOCKED)
    assert "Shift Lock" in problem


@pytest.mark.parametrize("setdat", [
    {"macro_mode": "alt", "alt_mode_field": "pine tree"},  # still waiting for the host's field
    {"macro_mode": "bug"},
])
def test_no_shift_lock_warning_when_nothing_is_gathered(setdat):
    assert problems({"ControlMode": "0"}, setdat, LOCKED) == []


def test_a_quest_override_turns_shift_lock_on():
    setdat = {"macro_mode": "quest", "quest_objective_pollen_blue_shift_lock": "on"}
    assert problems({"ControlMode": "0"}, setdat)


@pytest.mark.parametrize("setdat", [
    {"macro_mode": "bug", "stinger_hunt": True},
    {"macro_mode": "field", "stinger_hunt": True},
    {"macro_mode": "resources", "stinger_hunt": True},
    {"macro_mode": "normal", "panda_bear_quest": True},
    {"macro_mode": "quest", "science_bear_quest": True},
])
def test_stinger_hunt_is_checked_in_every_mode_that_runs_it(setdat):
    assert any("Camera Sensitivity" in problem for problem in problems(HUNTS, setdat))


@pytest.mark.parametrize("setdat", [
    {"macro_mode": "normal", "panda_bear_quest": True, "quest_stinger_hunt": False},
    {"macro_mode": "normal", "polar_bear_quest": True},
    {"macro_mode": "field", "panda_bear_quest": True},
])
def test_quests_that_never_hunt_do_not_need_the_camera_setting(setdat):
    assert not any("Camera Sensitivity" in problem for problem in problems(HUNTS, setdat))


def test_a_profile_sensitivity_of_zero_is_reported():
    [problem] = problems({"MouseSensitivity": "1"}, {"stinger_hunt": True, "vicious_camera_sensitivity": 0})
    assert "vicious_camera_sensitivity" in problem


def test_the_scale_check_uses_the_window_that_is_captured(monkeypatch):
    from modules.misc import appManager
    sizes = {"small": (0, 0, 300, 300), "big": (0, 0, 1920, 1080), "tiny": (0, 0, 100, 3000)}
    monkeypatch.setattr(appManager, "_robloxWindows", lambda: list(sizes), raising=False)
    monkeypatch.setattr(appManager, "_clientBounds", sizes.get, raising=False)
    assert appManager.mainRobloxWindowWin() == "big"
