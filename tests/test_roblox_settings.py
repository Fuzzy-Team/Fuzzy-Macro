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


def test_sensitivity_only_matters_when_hunting_vicious_bee():
    fast = {**GOOD, "MouseSensitivity": "2"}
    assert problems(fast) == []
    assert "Camera Sensitivity is 2" in problems(fast, {**SETDAT, "macro_mode": "vic"})[0]
    assert problems(fast, night_hop=True)
    assert problems(fast, {**SETDAT, "stinger_hunt": True, "vicious_camera_sensitivity": 2}) == []
