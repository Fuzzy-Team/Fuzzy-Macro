import numpy as np

from modules.screen import buffWatch
from modules.submacros import buffTriggers


class Window:
    display_type = "built-in"
    mx = my = 0
    mw, mh = 1280, 720
    yOffset = 21


def _paste(frame, path, x, y):
    pixels, mask = buffWatch._loadIcon(path)
    h, w = mask.shape
    frame[y:y + h, x:x + w, :3][mask] = pixels[mask].astype(np.uint8)


def test_passive_icon_and_stacks_are_read():
    frame = np.full((36, 517, 4), 30, np.uint8)
    _paste(frame, "./images/buff_watch/passives/pop_star-built-in.png", 85, 8)
    x = 2 * 40 + 14
    for digit in "25":
        path = f"./images/buff_watch/digits/{digit}-built-in.png"
        _paste(frame, path, x, 21)
        x += buffWatch._loadIcon(path)[1].shape[1] + 1
    watch = buffWatch.BuffWatch(Window())
    assert watch.readPassives(["pop_star", "x_flame"], now=0, frame=frame) == {"pop_star": 25, "x_flame": None}


def test_star_runs_after_its_passive_leaves_the_bar():
    now = [0.0]
    triggers = buffTriggers.BuffTriggers(Window(), playSound=lambda *_: True,inFront=lambda: True, clock=lambda: now[0])
    shown = [True]

    def readPassives(buffs, at=None, frame=None):
        if shown[0]:
            triggers.watch.passiveSeen.update({b: at for b in buffs})
        return {b: 28 if shown[0] else None for b in buffs}

    triggers.watch.readPassives = readPassives
    slots = {1: ("on_pop_star", ""), 2: ("not_pop_star", ""), 3: ("none", "")}
    assert triggers.slotStates(slots) == {1: False, 2: True}
    shown[0] = False
    now[0] = 30
    assert triggers.slotStates(slots) == {1: True, 2: False}
    now[0] = 46
    assert triggers.slotStates(slots) == {1: False, 2: True}


def test_retina_has_no_icons_so_triggers_are_unreadable():
    window = Window()
    window.display_type = "retina"
    triggers = buffTriggers.BuffTriggers(window, playSound=lambda *_: True,inFront=lambda: True)
    assert triggers.slotStates({1: ("on_pop_star", ""), 2: ("re_glitter", "pine tree")}) == {1: None, 2: None}


def test_warning_repeats_by_how_close_the_buff_is_and_play_once_plays_once():
    now = [100.0]
    played = []
    triggers = buffTriggers.BuffTriggers(Window(), playSound=lambda sound, volume: played.append(sound) or True, inFront=lambda: True, clock=lambda: now[0])
    triggers.read = lambda buffs, glitterFields=(): {"precision": 8.0, "pop_star": 27}
    settings = {"buff_warn_precision_enabled": True, "buff_warn_pop_star_enabled": True, "buff_warn_pop_star_play_once": True}
    assert triggers.warn(settings) == ["precision", "pop_star"]
    # 8 of 10 seconds left repeats every 4.2 seconds
    now[0] = 103
    assert triggers.warn(settings) == []
    now[0] = 105
    assert triggers.warn(settings) == ["precision"]


def test_covered_roblox_lets_no_trigger_through_and_stays_quiet():
    triggers = buffTriggers.BuffTriggers(Window(), playSound=lambda *_: True, inFront=lambda: False)
    assert triggers.slotStates({1: ("not_pop_star", ""), 2: ("re_smoothie", "")}) == {1: False, 2: False}
    assert triggers.warn({"buff_warn_precision_enabled": True}) == []


def test_a_sound_that_does_not_start_is_tried_again():
    results = [None, True]
    played = []
    triggers = buffTriggers.BuffTriggers(Window(), playSound=lambda *_: played.append(1) or results.pop(0), inFront=lambda: True)
    triggers.read = lambda buffs, glitterFields=(): {"pop_star": 30}
    settings = {"buff_warn_pop_star_enabled": True, "buff_warn_pop_star_play_once": True}
    assert triggers.warn(settings) == []
    assert triggers.warn(settings) == ["pop_star"]
    assert triggers.warn(settings) == []


def test_a_countdown_can_reach_a_low_threshold_but_one_empty_read_is_ignored():
    watch = buffWatch.BuffWatch(Window())
    assert watch._steadyFill("precision", 60) == 60
    assert watch._steadyFill("precision", 0) == 60  # a sudden empty read is a miss
    watch = buffWatch.BuffWatch(Window())
    for percent in (30, 20, 10, 6, 1):
        value = watch._steadyFill("precision", percent)
    assert value < 10


def test_only_local_sound_files_are_played(tmp_path):
    from modules.submacros import alarms
    sound = tmp_path / "a.wav"
    sound.write_bytes(b"x")
    assert alarms.local_sound_path(str(sound)) == str(sound)
    for bad in ("", "https://example.com/a.wav", "\\\\host\\share\\a.wav", "//host/a.wav", str(tmp_path / "missing.wav")):
        assert alarms.local_sound_path(bad) == ""


def test_super_smoothie_warns_at_ten_seconds_through_pixel_steps_and_a_missed_frame():
    # the fill reads in whole pixels, so the last readings are one pixel (about 3%), a missed frame, then empty
    watch = buffWatch.BuffWatch(Window())
    triggers = buffTriggers.BuffTriggers(Window(), playSound=lambda *_: True, inFront=lambda: True)
    percents = iter([40, 20, 10, 3.2, 3.2, 0, 3.2, 0, 0, 0, 0, 0, 0])
    triggers.read = lambda buffs, glitterFields=(): {"super_smoothie": watch._steadyFill("super_smoothie", next(percents)) / 100 * 1200}
    settings = {"buff_warn_super_smoothie_enabled": True, "buff_warn_super_smoothie_threshold": 10}
    results = [triggers.warn(settings) for _ in range(13)]
    assert ["super_smoothie"] in results
    assert results[0] == [] and results[3] == []
