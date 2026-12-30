import ast

import pytest

from modules.misc import natro_import, settings_defaults, settingsManager


@pytest.fixture(autouse=True)
def patterns(monkeypatch):
    monkeypatch.setattr(settingsManager, "getAvailablePatterns", lambda: ["cornerxe_lol", "e_lol", "MyPattern"])

SAMPLE = """[Gather]
FieldName1=Pine Tree
FieldName2=Blue Flower
FieldName3=None
FieldPattern1=e_lol
FieldPattern2=NotAPattern
FieldPatternSize1=M
FieldPatternReps1=3
FieldRotateDirection1=Left
FieldRotateTimes1=2
FieldSprinklerLoc1=Center
FieldSprinklerDist1=7
FieldUntilMins1=12
FieldUntilPack1=95
FieldReturnType1=Walk
FieldDriftCheck1=1
[Collect]
BlueberryDisCheck=1
CoconutDisCheck=0
StingerCheck=1
AntPassCheck=1
AntPassAction=Challenge
[Boost]
FieldBooster1=Blue
StickerStackItem=Tickets
[Settings]
HiveSlot=2
MoveSpeedNum=29
ConvertBalloon=Gather
Webhook=https://discord.com/api/webhooks/1/secret
PrivServer=https://www.roblox.com/games/1?privateServerLinkCode=secret
"""


def test_every_toggle_names_a_real_setting():
    for setting in natro_import.TOGGLES.values():
        assert setting in settings_defaults.DEFAULT_PROFILE_SETTINGS, setting


def test_fields_collectibles_and_hive_are_carried_over():
    data, notes = natro_import.convert(SAMPLE)
    s, g, f = data["settings"], data["generalsettings"], data["fields"]
    assert s["fields"][:2] == ["pine tree", "blue flower"] and s["fields_enabled"][:3] == [True, True, False]
    pine = f["pine tree"]
    assert (pine["shape"], pine["size"], pine["width"], pine["turn"], pine["turn_times"]) == ("e_lol", "m", 3, "left", 2)
    assert (pine["start_location"], pine["distance"], pine["mins"], pine["backpack"], pine["return"]) == ("center", 7, 12, 95, "walk")
    assert pine["field_drift_compensation"] is True and s["fields_settings"][0]["shape"] == "e_lol"
    assert s["blueberry_dispenser"] is True and s["coconut_dispenser"] is False and s["stinger_hunt"] is True
    assert s["ant_pass_dispenser"] is True and s["ant_challenge"] is True
    assert s["blue_booster"] is True and s["sticker_stack_item"] == "ticket" and s["convert_balloon"] == "every gather"
    assert g["hive_number"] == 2 and g["preferred_hive_slot"] == 2 and g["movespeed"] == 29
    assert any("NotAPattern" in note for note in notes)


def test_values_match_the_choices_fuzzy_shows():
    data, _ = natro_import.convert(SAMPLE.replace("Loc1=Center", "Loc1=Upper").replace("Item=Tickets", "Item=Sticker+Ticket"))
    assert data["fields"]["pine tree"]["start_location"] == "top"
    assert data["settings"]["sticker_stack_item"] == "sticker/ticket"


def test_secrets_are_never_read():
    data, _ = natro_import.convert(SAMPLE)
    assert "secret" not in repr(data)


def test_other_files_are_refused():
    ok, message = settingsManager.importNatroConfig('{"profile_name": "x"}')
    assert ok is False and "isn't a Natro settings file" in message


def test_blender_stays_off_because_its_items_are_not_imported():
    data, notes = natro_import.convert(SAMPLE + "[Blender]\nBlenderCheck=1\nBlenderItem1=None\n")
    assert data["settings"]["blender_enable"] is False and not any("Blender" in note for note in notes)
    data, notes = natro_import.convert(SAMPLE + "[Blender]\nBlenderCheck=1\nBlenderItem1=RedExtract\n")
    assert data["settings"]["blender_enable"] is False and any("Blender" in note for note in notes)


def test_planters_and_bought_ant_passes_are_named_as_not_carried_over():
    data, notes = natro_import.convert(SAMPLE + "[Planters]\nPlanterMode=2\n[Ants]\nAntPassBuyCheck=1\n")
    assert data["settings"]["planters_mode"] == 0 and data["settings"]["buy_ant_pass"] is False
    assert any("Planters" in note for note in notes) and any("Ant Pass" in note for note in notes)
    _, notes = natro_import.convert(SAMPLE + "[Planters]\nPlanterMode=0\n[Ants]\nAntPassBuyCheck=0\n")
    assert not any("Planters" in note or "Ant Pass" in note for note in notes)


def with_lines(section, *lines):
    return SAMPLE.replace(f"[{section}]\n", f"[{section}]\n" + "".join(line + "\n" for line in lines))


def test_every_mob_and_its_loot_is_carried_over():
    mobs = {"Ladybugs": "ladybug", "RhinoBeetles": "rhinobeetle", "Spider": "spider", "Mantis": "mantis",
            "Scorpions": "scorpion", "Werewolf": "werewolf"}
    lines = [f"Bugrun{mob}Check=1\nBugrun{mob}Loot=0" for mob in mobs]
    settings = natro_import.convert(with_lines("Collect", *lines))[0]["settings"]
    assert all(settings[name] is True and settings[f"{name}_loot"] is False for name in mobs.values())


def test_shift_lock_follows_natro():
    text = with_lines("Gather", "FieldPatternShift1=0", "FieldPatternShift2=1")
    fields = natro_import.convert(text)[0]["fields"]
    assert fields["pine tree"]["shift_lock"] is False and fields["blue flower"]["shift_lock"] is True


def test_two_slots_on_one_field_keep_their_own_settings():
    text = SAMPLE.replace("FieldName2=Blue Flower", "FieldName2=Pine Tree\nFieldPatternReps2=6")
    data = natro_import.convert(text)[0]
    assert [slot["width"] for slot in data["settings"]["fields_settings"][:2]] == [3, 6]
    assert data["fields"]["pine tree"]["width"] == 3


def test_sprinkler_and_timed_balloon():
    text = with_lines("Settings", "SprinklerType=Diamond", "ConvertMins=45").replace("ConvertBalloon=Gather", "ConvertBalloon=Every")
    data = natro_import.convert(text)[0]
    assert data["generalsettings"]["sprinkler_type"] == "diamond"
    assert (data["settings"]["convert_balloon"], data["settings"]["convert_balloon_every"]) == ("every", 45)


def test_bee_count_and_walking_to_fields():
    data = natro_import.convert(with_lines("Settings", "HiveBees=25", "MoveMethod=Walk"))[0]
    assert data["generalsettings"]["bees"] == 25 and data["settings"]["walk_to_fields"] is True
    data = natro_import.convert(with_lines("Settings", "HiveBees=", "MoveMethod=Cannon"))[0]
    assert data["generalsettings"]["bees"] == 50 and data["settings"]["walk_to_fields"] is False


def test_an_installed_custom_pattern_is_used():
    data, notes = natro_import.convert(SAMPLE.replace("NotAPattern", "mypattern"))
    assert data["fields"]["blue flower"]["shape"] == "MyPattern" and not any("pattern" in note for note in notes)


@pytest.mark.parametrize("bad", ["1e999", "nan", "abc"])
def test_bad_numbers_keep_the_defaults_and_stay_readable(bad):
    text = SAMPLE.replace("Reps1=3", f"Reps1={bad}").replace("Mins1=12", f"Mins1={bad}").replace("Speed" + "Num=29", f"SpeedNum={bad}")
    data = natro_import.convert(text)[0]
    default = settings_defaults.DEFAULT_FIELDS["pine tree"]
    assert (data["fields"]["pine tree"]["width"], data["fields"]["pine tree"]["mins"]) == (default["width"], default["mins"])
    assert ast.literal_eval(str(data["fields"])) == data["fields"]


def test_width_stays_in_fuzzys_range():
    assert natro_import.convert(SAMPLE.replace("Reps1=3", "Reps1=9"))[0]["fields"]["pine tree"]["width"] == 8


def test_dropped_settings_are_named():
    notes = " ".join(natro_import.convert(with_lines("Collect", "GlitterMatchIgnore=3", "CommandoCheck=1"))[1])
    assert "Memory Match items to ignore" in notes and "Commando Chick" in notes
    assert "Memory Match" not in " ".join(natro_import.convert(with_lines("Collect", "GlitterMatchIgnore=0"))[1])
    shrine = SAMPLE + "[Shrine]\nShrineCheck=1\nShrineItem1={}\n"
    assert "Wind Shrine" in " ".join(natro_import.convert(shrine.format("Glitter"))[1])
    assert "Wind Shrine" not in " ".join(natro_import.convert(shrine.format("None"))[1])
    clover = natro_import.convert(with_lines("Collect", "StingerCloverCheck=1"))[1]
    assert "Stinger Hunt in Clover" in clover
