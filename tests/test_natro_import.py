from modules.misc import natro_import, settings_defaults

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
    assert not natro_import.looks_like_natro('{"profile_name": "x"}')
    assert natro_import.looks_like_natro(SAMPLE)


def test_blender_stays_off_because_its_items_are_not_imported():
    data, notes = natro_import.convert(SAMPLE + "[Blender]\nBlenderCheck=1\nBlenderItem1=None\n")
    assert data["settings"]["blender_enable"] is False and not any("Blender" in note for note in notes)
    data, notes = natro_import.convert(SAMPLE + "[Blender]\nBlenderCheck=1\nBlenderItem1=RedExtract\n")
    assert data["settings"]["blender_enable"] is False and any("Blender" in note for note in notes)
