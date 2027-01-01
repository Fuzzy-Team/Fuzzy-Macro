import types
from pathlib import Path

import pytest

from modules.macro import core, inventory
from modules.macro.hotbar import INVENTORY_RETRY_SECS, activitySeconds, inventoryItemName, isSprinklerSlot
from modules.misc import settingsManager
from modules.misc.macro_profile import MacroProfileStore

ALL_TIMERS = {name: {"every": seconds, "format": "secs"} for seconds, name in
              enumerate(("mondo", "converting", "full_bag", "returning", "travelling", "gathering"), 1)}


@pytest.fixture
def clock(monkeypatch):
    clock = types.SimpleNamespace(now=1_000_000.0, paused=0.0)
    monkeypatch.setattr(core, "time", types.SimpleNamespace(time=lambda: clock.now, sleep=lambda secs: None))
    monkeypatch.setattr(core, "raw_time", types.SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(core, "is_stopped", lambda: False)
    monkeypatch.setattr(core, "is_paused", lambda: False)
    monkeypatch.setattr(core, "paused_seconds", lambda: clock.paused)
    return clock


@pytest.fixture
def pressed(monkeypatch):
    pressed, timings = [], {}
    monkeypatch.setattr(core, "keyboard", types.SimpleNamespace(pagPress=pressed.append))
    monkeypatch.setattr(core.settingsManager, "loadUserLiteral", lambda name: dict(timings))
    monkeypatch.setattr(core.settingsManager, "saveUserLiteral", lambda name, value: timings.update(value))
    return pressed


def makeMacro(**settings):
    host = core.macro.__new__(core.macro)
    host.setdat = {**settingsManager.getDefaultProfileSettings(), **settingsManager.getDefaultGeneralSettings(),
                   "sprinkler_slot": 7, **settings}
    host.status = types.SimpleNamespace(value="")
    host.isGathering = False
    host.atMondo = False
    host.location = "spawn"
    host.getBackpack = lambda: 0
    host.sproutBeansUsed = 0
    host.canUseSproutBeanSlot = lambda slot: True
    host.questMenuOpen = False
    host.hotbarLock = core.threading.Lock()
    host.hotbarPressWaiting = False
    host.inventoryTimersCheckedAt = 0
    host.inventoryRetryAt = {}
    return host


@pytest.mark.parametrize("state, expected", [
    ({}, None),
    ({"isGathering": True}, 6),
    ({"status": "gather_pine tree"}, None),  # not gathering until isGathering is set
    ({"status": "travelling_pine tree"}, 5),
    ({"status": "travelling_hive"}, 4),
    ({"status": "travelling_hive", "backpack": 100}, 3),
    ({"isGathering": True, "backpack": 100}, 3),
    ({"isGathering": True, "backpack": 95}, 6),
    ({"status": "converting", "backpack": 100}, 2),
    ({"atMondo": True, "status": ""}, 1),
])
def test_the_timer_follows_what_the_macro_is_doing(state, expected):
    host = makeMacro()
    host.status.value = state.get("status", "")
    host.isGathering = state.get("isGathering", False)
    host.atMondo = state.get("atMondo", False)
    host.getBackpack = lambda: state.get("backpack", 0)
    assert activitySeconds(host, ALL_TIMERS) == expected


@pytest.mark.parametrize("timers", [None, {}, {"gathering": 5}, {"gathering": {"every": 0}},
                                    {"gathering": {"every": "soon"}}, {"gathering": {"every": float("inf")}}])
def test_an_empty_or_broken_timer_keeps_use_every(timers):
    host = makeMacro()
    host.isGathering = True
    assert activitySeconds(host, timers) is None


def test_minutes_are_converted():
    host = makeMacro()
    host.isGathering = True
    assert activitySeconds(host, {"gathering": {"every": 2, "format": "mins"}}) == 120


def test_old_profiles_keep_use_every(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_use_every_value=30)
    host.useHotbar()
    clock.now += 29
    host.isGathering = True
    host.useHotbar()
    assert pressed == ["1", "1"]
    clock.now += 1
    host.useHotbar()
    assert pressed == ["1"] * 4


def test_changing_activity_shares_one_last_used_time(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_use_every_value=600,
                     hotbar1_activity_timers={"converting": {"every": 10, "format": "secs"},
                                              "gathering": {"every": 60, "format": "secs"}})
    host.isGathering = True
    host.useHotbar()
    host.isGathering, host.status.value = False, "converting"
    clock.now += 9
    host.useHotbar()
    assert pressed == ["1", "1"]  # just used while gathering, so converting waits too
    clock.now += 1
    host.useHotbar()
    assert pressed == ["1"] * 4


def test_a_tap_visit_keeps_use_every(clock, pressed):
    host = makeMacro(hotbar1_use_when="tap", hotbar1_use_every_value=30,
                     hotbar1_activity_timers={"travelling": {"every": 1000, "format": "secs"}})
    host.status.value = "travelling_pine tree"
    host.useHotbar(tapping=True)
    clock.now += 30
    host.useHotbar(tapping=True)
    assert pressed == ["1"] * 4


@pytest.mark.parametrize("item", ["", "None", "other", "sprinkler builder"])
def test_items_without_a_name_cannot_come_from_the_inventory(item):
    assert inventoryItemName(item) is None


@pytest.mark.parametrize("useWhen", ["always", "gathering", "tap_gather", "attacking"])
def test_the_sprinkler_slot_is_never_pressed(clock, pressed, useWhen):
    host = makeMacro(sprinkler_slot=2, hotbar2_item="coconut", hotbar2_use_when=useWhen, hotbar3_use_when="always",
                     hotbar4_item="sprinkler builder", hotbar4_use_when=useWhen)
    host.isGathering = True
    host.status.value = "attacking"
    host.useHotbar()
    host.useHotbar(tapping=True)
    assert pressed == ["3", "3"]


def test_the_hotbar_buff_tool_skips_the_sprinkler_slot(monkeypatch):
    gui = pytest.importorskip("gui")
    runner = gui.HotbarBuffRunner()
    presses, timings = [], {}
    settings = {f"hotbar_buff_tool_slot{i}_enabled": i in (1, 2) for i in range(1, 8)}
    monkeypatch.setattr(gui.settingsManager, "loadAllSettings", lambda: {**settings, "sprinkler_slot": 1})
    monkeypatch.setattr(gui.keyboardModule, "keyboard", types.SimpleNamespace(
        pagPress=lambda key, allowed: presses.append(key) or True))
    monkeypatch.setattr(runner.input, "waiting_for", lambda: None)
    monkeypatch.setattr(gui, "_clear_tool_presence", lambda name: None)
    monkeypatch.setattr(runner, "_load_timings", lambda: dict(timings))
    monkeypatch.setattr(runner, "_save_timings", timings.update)
    waits = []

    def wait(seconds):
        waits.append(seconds)
        return seconds == 1  # stop after one pass over the slots
    monkeypatch.setattr(runner, "_stop_event", types.SimpleNamespace(is_set=lambda: False, wait=wait))
    runner._run()
    assert presses == ["2", "2"]

    # moving the sprinkler to a slot this pass has not reached yet keeps that slot from being pressed
    presses.clear()
    timings.clear()
    settings["hotbar_buff_tool_slot3_enabled"] = True
    monkeypatch.setattr(gui.settingsManager, "loadAllSettings", lambda: {**settings, "sprinkler_slot": 3 if presses else 1})
    runner._run()
    assert presses == ["2", "2"]


def test_an_inventory_item_can_share_the_sprinkler_slot_number(clock, pressed):
    host = makeMacro(sprinkler_slot=1, hotbar1_use_when="always", hotbar1_item="coconut", hotbar1_from_inventory=True)
    used = []
    host.useItemInInventory = lambda name: used.append(name) or True
    host.useHotbar()
    host.useInventoryTimers()
    assert used == ["coconut"] and pressed == []


@pytest.mark.parametrize("saved, slot", [("3", 3), (3, 3), (None, None), ("", None)])
def test_the_sprinkler_slot_setting_can_be_text_or_broken(saved, slot):
    assert [i for i in range(1, 8) if isSprinklerSlot({"sprinkler_slot": saved}, i)] == ([slot] if slot else [])


def test_an_inventory_slot_is_never_pressed_and_waits_at_least_a_minute(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_use_every_value=10, hotbar1_item="coconut",
                     hotbar1_from_inventory=True)
    used = []
    host.useItemInInventory = lambda name: used.append(name) or True
    host.useHotbar()
    host.useInventoryTimers()
    clock.now += 59
    host.useInventoryTimers()
    assert used == ["coconut"] and pressed == []
    clock.now += 5
    host.useInventoryTimers()
    assert used == ["coconut"] * 2


def test_an_inventory_search_cut_short_by_a_pause_is_tried_again_soon(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="enzymes", hotbar1_from_inventory=True)
    searches = []

    def pausedDuringSearch(name):
        searches.append(name)
        clock.paused += 30  # the user paused while the inventory was open, then resumed
        return False
    host.useItemInInventory = pausedDuringSearch
    host.useInventoryTimers()
    assert host.inventoryRetryAt == {}
    clock.now += 6
    host.useItemInInventory = lambda name: searches.append(name) and False
    host.useInventoryTimers()
    assert searches == ["enzymes", "enzymes"]
    assert host.inventoryRetryAt == {"enzymes": clock.now + INVENTORY_RETRY_SECS}


def test_the_inventory_stays_closed_while_the_quest_menu_is_watched(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="enzymes", hotbar1_from_inventory=True)
    host.questMenuOpen = True
    host.useItemInInventory = lambda name: pytest.fail("the inventory was opened")
    host.useInventoryTimers()


def test_an_older_profile_gains_the_new_settings_and_keeps_its_timers(tmp_path):
    defaults = settingsManager.getDefaultProfileSettings()
    old = {key: value for key, value in defaults.items()
           if not key.endswith(("_activity_timers", "_from_inventory"))}
    old.update(hotbar2_use_when="always", hotbar2_use_every_value=7, hotbar2_use_every_format="mins")
    profile = tmp_path / "old"
    profile.mkdir()
    (profile / MacroProfileStore.PROFILE_FILE).write_text("".join(f"{key}={value}\n" for key, value in old.items()))
    store = MacroProfileStore(str(tmp_path), defaults, settingsManager.getDefaultGeneralSettings(),
                              settingsManager.loadDefaultFields(), field_normalizer=settingsManager.normalizeFieldSettings)
    store.initialize("old")
    loaded = store.load_settings("old")["settings"]
    assert (loaded["hotbar2_use_when"], loaded["hotbar2_use_every_value"], loaded["hotbar2_use_every_format"]) == ("always", 7, "mins")
    assert loaded["hotbar2_activity_timers"] == {} and loaded["hotbar2_from_inventory"] is False

    timers = {"gathering": {"every": 2.5, "format": "mins"}}
    store.apply_change("old", "profile", "hotbar2_activity_timers", timers)
    assert store.load_settings("old")["settings"]["hotbar2_activity_timers"] == timers


def test_a_background_hotbar_press_waits_while_an_inventory_search_is_open(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_use_every_value=1)
    host._inventoryUsing = True
    host.useHotbar()
    assert pressed == []
    host._inventoryUsing = False
    host.useHotbar()
    assert pressed == ["1", "1"]


def test_inventory_interaction_marks_the_inventory_busy_and_clears_it():
    import threading
    from types import SimpleNamespace

    from modules.macro.inventory import InventoryMixin

    host = SimpleNamespace(_inventoryInteractionLock=threading.RLock(), _gatherInputLock=threading.RLock(),
                           isGathering=False, _inventoryUsing=False)
    with InventoryMixin.inventoryInteraction(host):
        assert host._inventoryUsing
    assert host._inventoryUsing is False


def test_the_last_sprout_bean_can_be_used_from_the_inventory(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="magic bean", hotbar1_from_inventory=True,
                     sprouts_enable=True, sprouts_max_beans=1, sprouts_magic_bean_slot=1)
    assert host._hotbarSlotDue(1, {}, set(), singleUse=True)
    assert not host._hotbarSlotDue(1, {}, set(), singleUse=False)
    host.useItemInInventory = lambda name: True
    host.useInventoryTimers()
    assert host.sproutBeansUsed == 1


def test_duplicate_inventory_slots_search_once_and_share_the_retry_wait(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="enzymes", hotbar1_from_inventory=True,
                     hotbar2_use_when="always", hotbar2_item="enzymes", hotbar2_from_inventory=True)
    searches = []
    host.useItemInInventory = lambda name: searches.append(name) and False
    host.useInventoryTimers()
    assert searches == ["enzymes"]
    clock.now += INVENTORY_RETRY_SECS - 1
    host.useInventoryTimers()
    assert searches == ["enzymes"]
    clock.now += 10
    host.useInventoryTimers()
    assert searches == ["enzymes", "enzymes"]


def test_duplicate_inventory_slots_use_once_and_update_both_timings(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="enzymes", hotbar1_from_inventory=True,
                     hotbar2_use_when="always", hotbar2_item="enzymes", hotbar2_from_inventory=True)
    uses = []
    host.useItemInInventory = lambda name: uses.append(name) or True
    host.useInventoryTimers()
    assert uses == ["enzymes"]
    timings = core.settingsManager.loadUserLiteral("hotbar_timings.txt")
    assert timings[1] == timings[2] == clock.now
    clock.now += 60
    host.useInventoryTimers()
    assert uses == ["enzymes", "enzymes"]


def test_duplicate_inventory_slots_use_when_a_later_slot_timer_is_due(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="enzymes", hotbar1_from_inventory=True,
                     hotbar1_use_every_value=600,
                     hotbar2_use_when="always", hotbar2_item="enzymes", hotbar2_from_inventory=True,
                     hotbar2_use_every_value=60)
    uses = []
    host.useItemInInventory = lambda name: uses.append(name) or True
    host.useInventoryTimers()
    assert uses == ["enzymes"]
    clock.now += 120
    host.useInventoryTimers()
    assert uses == ["enzymes", "enzymes"]


def test_duplicate_inventory_slots_respect_the_sprout_bean_limit(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="magic bean", hotbar1_from_inventory=True,
                     hotbar2_use_when="always", hotbar2_item="magic bean", hotbar2_from_inventory=True,
                     sprouts_enable=True, sprouts_max_beans=1, sprouts_magic_bean_slot=2)
    uses = []
    host.useItemInInventory = lambda name: uses.append(name) or True
    host.sproutBeansUsed = 1
    host.useInventoryTimers()
    assert uses == []
    assert host.sproutBeansUsed == 1
    clock.now += 5
    host.sproutBeansUsed = 0
    host.useInventoryTimers()
    assert uses == ["magic bean"]
    assert host.sproutBeansUsed == 1


def test_duplicate_inventory_slots_only_mark_a_due_boost_slot_fired(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="enzymes", hotbar1_from_inventory=True,
                     hotbar2_use_when="boost", hotbar2_item="enzymes", hotbar2_from_inventory=True)
    host.fieldBoost = None
    host.hotbarBoostFired = {}
    uses = []
    host.useItemInInventory = lambda name: uses.append(name) or True
    host.useInventoryTimers()
    assert uses == ["enzymes"]
    assert host.hotbarBoostFired == {}
    clock.now += 60
    host.location = "pine tree"
    host.fieldBoost = ("rose", clock.now)
    host.useInventoryTimers()
    assert uses == ["enzymes", "enzymes"]
    assert host.hotbarBoostFired == {}
    clock.now += 60
    host.location = "rose"
    host.isGathering = True
    host.fieldBoost = ("rose", clock.now)
    host.useInventoryTimers()
    assert uses == ["enzymes", "enzymes", "enzymes"]
    assert host.hotbarBoostFired == {2: clock.now}


def test_the_ocr_inventory_search_does_not_click_after_a_pause(monkeypatch):
    from types import SimpleNamespace

    from modules.macro.inventory import InventoryMixin

    host = SimpleNamespace(checkPauseAndWait=lambda stop_event=None: True,
                           robloxWindow=SimpleNamespace(multi=1),
                           toggleInventory=lambda action: pytest.fail("inventory opened"))
    assert InventoryMixin._findItemInInventoryByText(host, "enzymes") is None


def _gatherHost(monkeypatch, events, shift_lock=False):
    import threading
    from types import SimpleNamespace
    from unittest import mock

    from modules.macro import gather as gather_module

    host = mock.MagicMock()
    host.setdat = {**settingsManager.getDefaultProfileSettings(), **settingsManager.getDefaultGeneralSettings()}
    host.fieldSettings = {"pine tree": {
        "shape": "e_lol", "mins": 1, "turn": "none", "turn_times": 0, "shift_lock": shift_lock,
        "invert_lr": False, "invert_fb": False, "size": "m", "width": 1, "distance": 1,
        "start_location": "center", "backpack": 100, "return": "reset", "field_drift_compensation": False}}
    host.location = "pine tree"
    host.run = SimpleNamespace(value=2)
    host._inventoryInteractionLock = threading.RLock()
    host._gatherInputLock = threading.RLock()
    host._gatherShiftLockEnabled = False
    host.aiGatherPatternVariables.return_value = {}
    host._sproutGatherBeanLimit.return_value = 1
    host._sproutFinalLootSeconds.return_value = 0
    host.liveGatherReportEnabled.return_value = False
    host.fieldWalk.return_value = None
    host.waitForPatternSync.return_value = True
    host.checkPauseAndWait.return_value = False
    host.collectCooldowns = {}

    def acquire():
        host._inventoryInteractionLock.acquire()
        return True

    host.acquireInventoryForGather.side_effect = acquire
    host.useInventoryTimers.side_effect = lambda: events.append("timer")
    fake_mouse = SimpleNamespace(mouseUp=lambda: events.append("mouseUp"), mouseDown=lambda: None,
                                 moveBy=lambda *a, **k: None, moveTo=lambda *a, **k: None,
                                 click=lambda *a, **k: None)
    monkeypatch.setattr(gather_module, "mouse", fake_mouse)
    monkeypatch.setattr(gather_module, "is_stopped", lambda: False)
    return host


def test_gather_stop_releases_the_mouse_after_an_inventory_timer(monkeypatch):
    from modules.macro.gather import GatherMixin

    events = []
    host = _gatherHost(monkeypatch, events)
    calls = [0]

    def stopWhen():
        calls[0] += 1
        return calls[0] >= 2

    GatherMixin.gather(host, "pine tree", {"skip_travel": True}, stopWhen=stopWhen)
    assert events == ["timer", "mouseUp"]


def test_a_skip_inside_a_pattern_still_turns_shift_lock_off(monkeypatch):
    """The sleep in disableShiftLock raised the skip again, so the macro thought Shift Lock was still on."""
    from types import SimpleNamespace

    from modules.controls import sleep
    from modules.macro import gather as gather_module
    from modules.macro.gather import GatherMixin

    slot = SimpleNamespace(value=sleep.INTERRUPT_NONE)
    monkeypatch.setattr(sleep, "_interrupt_action", slot)
    host = _gatherHost(monkeypatch, [], shift_lock=True)
    host.skipTask = slot
    host.disableShiftLock.side_effect = sleep.raise_if_interrupted

    def run_cycle(*_args, **_kwargs):
        assert host._gatherShiftLockEnabled
        slot.value = sleep.INTERRUPT_SKIP
        sleep.raise_if_interrupted()

    monkeypatch.setattr(gather_module.GatherSession, "run_cycle", run_cycle)
    sleep.arm_interrupts()
    try:
        with pytest.raises(sleep.InterruptRequested):
            GatherMixin.gather(host, "pine tree", {"skip_travel": True})
    finally:
        sleep.disarm_interrupts()
    host.hourlyReport.addHourlyStat.assert_called_once()
    stat, elapsed = host.hourlyReport.addHourlyStat.call_args.args
    assert stat == "gathering_time" and elapsed >= 0
    assert host.disableShiftLock.call_count == 1
    assert host._gatherShiftLockEnabled is False
    assert host.moveMouseToDefault.called


def test_converting_balloon_waits_for_the_balloon(clock, pressed):
    host = makeMacro(hotbar1_use_when="converting_balloon", hotbar1_use_every_value=10, hotbar1_use_every_format="mins")
    host.convertingBalloon = False
    host.status.value = "converting"  # still emptying the bag
    host.useHotbar()
    assert pressed == []
    host.convertingBalloon = True
    host.useHotbar()
    assert pressed == ["1", "1"]
    clock.now += 599
    host.useHotbar()
    assert pressed == ["1", "1"]
    clock.now += 1
    host.status.value = ""  # Auto Field Boost interrupted the conversion
    host.useHotbar()
    assert pressed == ["1", "1"]


@pytest.mark.parametrize("hunted", [False, True])
def test_only_a_night_without_a_hunt_ends_a_gather(monkeypatch, hunted):
    from modules.macro.gather import GatherMixin
    from modules.macro.vicious import ViciousMixin

    host = _gatherHost(monkeypatch, [])
    host.setdat.update(stinger_hunt=True, macro_mode="normal")
    host.vicFields, host.night, host.huntedThisNight = ["rose"], True, hunted
    host.stingerHuntDue = lambda: ViciousMixin.stingerHuntDue(host)
    host.stumpTapDue.return_value = False
    asked = []
    GatherMixin.gather(host, "pine tree", {"skip_travel": True}, stopWhen=lambda: asked.append(1) or len(asked) >= 3)
    interrupted = ("Gathering: interrupted", "Stinger Hunt", "orange") in [call.args for call in host.logger.webhook.call_args_list]
    assert interrupted is not hunted


@pytest.mark.parametrize("convert_balloon, hunted, expected", [
    ("always", None, [False, False, True]), ("never", None, [False, False]), ("always", True, [False, False, True]), ("always", False, [False])])
def test_a_conversion_marks_only_the_balloon_part(monkeypatch, convert_balloon, hunted, expected):
    """At night (hunted isn't None) only a Stinger Hunt still to come ends the conversion."""
    from modules.macro import hive, vicious

    now = [0.0]
    monkeypatch.setattr(hive, "time", types.SimpleNamespace(
        time=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)))
    host = type("Host", (hive.HiveMixin, vicious.ViciousMixin), {})()
    host.setdat = {"convert_balloon": convert_balloon, "convert_wait": 0, "Auto_Field_Boost": False,
                   "disable_tool_at_hive": True, "stinger_hunt": True}
    host.convertingBalloon = True  # left on by a conversion this one interrupted
    host.startHoneyUnchecked = host.enableNightDetection = False
    host.night, host.huntedThisNight, host.vicFields = hunted is not None, hunted, ["rose"]
    host.keyboard = types.SimpleNamespace(press=lambda key, *_: None)
    host.logger = types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
    host.hourlyReport = types.SimpleNamespace(addHourlyStat=lambda *args: None)
    host.buffDetector = types.SimpleNamespace(getBuffsWithImage=lambda buffs: [0])
    host.isBesideEImage = host.isBesideE = lambda *args, **kwargs: True
    host.set_task_status = host.clear_task_status = lambda *args, **kwargs: None
    host.liveGatherReportEnabled = host.checkPauseAndWait = lambda: False
    host.isBalloonEveryDue = lambda: False
    host.useQuestItems = host.saveTiming = lambda *args: None
    host.convertSecsToMinsAndSecs = str
    host.confirmNight = host.stingerHunt = lambda **kwargs: hunts.append(1) or True
    host.getHoney = host.getBackpack = lambda: 0
    host.conversions = 0
    seen, hunts = [], []

    def use_items():
        seen.append(host.convertingBalloon)
        now[0] += 5

    host.useInventoryTimers = use_items
    host.getTextBesideE = lambda: "field" if host.convertingBalloon and seen[-1] else "stop making honey"
    assert host.convert() is True
    assert seen == expected
    assert host.convertingBalloon is False
    assert bool(hunts) is (hunted is False)


def test_material_request_is_scoped_and_expires(monkeypatch, clock, pressed):
    from modules.submacros import tadAltSync as sync

    states = {}
    monkeypatch.setattr(sync, "time", core.time)
    monkeypatch.setattr(settingsManager, "loadCurrentProfile", lambda: None)
    monkeypatch.setattr(settingsManager, "getCurrentProfile", lambda: "alt")
    monkeypatch.setattr(sync, "_load_alt_buff_states", lambda: states)
    save = settingsManager.saveUserLiteral
    monkeypatch.setattr(settingsManager, "saveUserLiteral", lambda name, value:
                        states.update(value) if name == sync.ALT_BUFF_STATES_FILE else save(name, value))
    host = makeMacro(macro_mode="alt", alt_material_webhook_id="123", hotbar1_use_when="main_materials",
                     hotbar1_use_every_value=5)
    sync.record_material_request(host.setdat, 456, clock.now)
    sync.record_material_request(host.setdat, 123, clock.now - 31)
    host.useHotbar()
    assert not pressed
    sync.record_material_request(host.setdat, 123, clock.now)
    sync.record_material_request(host.setdat, 123, clock.now - 10)
    assert states["alt"]["materials"] == clock.now
    host.useHotbar()
    host.useHotbar()
    assert pressed == ["1", "1"]
    clock.now += 30
    host.useHotbar()
    assert pressed == ["1", "1"]

    # the request runs out during the first press, so the second press and the next slot are dropped
    host.setdat.update(hotbar2_use_when="main_materials", hotbar2_use_every_value=5)
    sync.record_material_request(host.setdat, 123, clock.now)
    clock.now += 29.9
    monkeypatch.setattr(core.time, "sleep", lambda secs: setattr(clock, "now", clock.now + secs))
    host.useHotbar()
    assert pressed == ["1", "1", "1"]

    # this computer's clock is 5 seconds behind Discord's
    clock.now += 60
    sync.record_material_request(host.setdat, 123, clock.now + 5)
    assert states["alt"]["materials"] == clock.now
    sync.record_material_request(host.setdat, 123, clock.now + 31)
    assert states["alt"]["materials"] == clock.now


def test_request_materials_only_contacts_enabled_alts(monkeypatch):
    from modules.submacros.tadAltSync import TadAltSync

    sent = []
    sync = TadAltSync(dict(tad_alt_sync_enabled=True, tad_alt_1_enabled=True, tad_alt_1_webhook="first",
                           tad_alt_2_webhook="disabled", account_role="main", field_alt_webhook="field"))
    monkeypatch.setattr(sync, "_post_command", lambda url, message: sent.append((url, message)))
    sync.request_materials()
    assert sent == [("first", "?materials"), ("field", "?materials")]


@pytest.fixture
def itemHost(monkeypatch, pressed):
    def make(**settings):
        host = makeMacro(**settings)
        host.keyboard = types.SimpleNamespace(press=pressed.append)
        host.checkPauseAndWait = lambda: False
        host.searched = []
        host.useItemInInventory = lambda name: host.searched.append(name) or True
        return host
    monkeypatch.setattr(inventory, "is_stopped", lambda: False)
    monkeypatch.setattr(inventory, "is_paused", lambda: False)
    monkeypatch.setattr(inventory, "time", types.SimpleNamespace(time=lambda: 5.0, sleep=lambda secs: None))
    return make


def test_an_item_in_a_hotbar_slot_is_pressed_instead_of_searched_for(itemHost, pressed):
    host = itemHost(hotbar5_item="whirligig")  # Use When stays on never
    assert host.useItem("whirligig") is True
    assert pressed == ["5"] and host.searched == []
    assert host._loadHotbarTimings()[5] == 5.0


@pytest.mark.parametrize("settings", [{}, {"hotbar5_item": "glitter"},
                                      {"hotbar5_item": "whirligig", "hotbar5_from_inventory": True},
                                      {"hotbar5_item": "whirligig", "sprinkler_slot": 5}])
def test_an_item_with_no_hotbar_slot_comes_from_the_inventory(itemHost, pressed, settings):
    host = itemHost(**settings)
    assert host.useItem("whirligig") is True
    assert pressed == [] and host.searched == ["whirligig"]


def test_a_stop_presses_no_hotbar_slot(itemHost, pressed):
    host = itemHost(hotbar5_item="whirligig")
    host.checkPauseAndWait = lambda: True
    assert host.useItem("whirligig") is False and pressed == []


@pytest.mark.parametrize("slot, settings, used", [
    (0, {}, 0),
    (0, {"hotbar2_item": "glitter"}, 2),
    (4, {"hotbar2_item": "glitter"}, 4),
])
def test_glitter_set_to_the_inventory_still_uses_its_hotbar_slot(itemHost, pressed, slot, settings, used):
    host = itemHost(**settings)
    assert host.useGlitterFromSlot(slot) == used
    assert pressed == ([str(used)] if used else [])
    assert host.searched == ([] if used else ["glitter"])


def test_a_needed_press_and_the_slot_timer_do_not_overlap(itemHost, pressed):
    """The press waits for the background thread, and saves its time before that thread can look again."""
    host = itemHost(hotbar5_item="whirligig")
    locked = []
    host.keyboard.press = lambda key: locked.append(host.hotbarLock.locked())
    host.pressHotbarSlot("5")
    assert locked == [True] and not host.hotbarLock.locked()
    assert host._loadHotbarTimings()[5] == 5.0


def test_a_stop_while_waiting_for_the_lock_presses_nothing(itemHost, pressed, monkeypatch):
    host = itemHost(hotbar5_item="whirligig")
    stopped = []
    monkeypatch.setattr(inventory, "is_stopped", lambda: bool(stopped))
    host.checkPauseAndWait = lambda: bool(stopped)

    class Lock:
        def __enter__(self):
            stopped.append(True)

        def __exit__(self, *error):
            return False

    host.hotbarLock = Lock()
    assert host.useItem("whirligig") is False and pressed == []


def test_due_slots_give_way_to_a_press_the_macro_needs(clock, pressed):
    host = makeMacro(**{f"hotbar{slot}_{key}": value for slot in (1, 2) for key, value in
                        {"use_when": "always", "item": "glue"}.items()})
    host.hotbarPressWaiting = True
    host.useHotbar()
    assert pressed == []
    host.hotbarPressWaiting = False
    host.useHotbar()
    assert pressed == ["1", "1", "2", "2"]


@pytest.mark.parametrize("settings, remaining, short", [
    ({"hotbar4_item": "red extract"}, 10, True),   # nothing left in the slot
    ({"hotbar4_item": "red extract"}, 7, False),
    ({}, 10, False),
])
def test_a_quest_backs_off_when_its_hotbar_slot_did_nothing(itemHost, monkeypatch, settings, remaining, short):
    host = itemHost(quest_use_extracts=True, **settings)
    host.logger = types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
    host.questItemUses, host.questItemShort, host.questHotbarUses = {}, {}, {}
    quest = ("red bear", "title", ["use_10_redextract"], ["incomplete"])
    host.recordQuestObjectives(*quest, [10])
    [row] = host.questObservations["red bear"]
    monkeypatch.setattr(host, "pendingQuestObjectives", lambda kind: [row])
    host.useQuestItems("gather")
    host.questObservations["red bear"] = None  # a live read clears this first
    host.recordQuestObjectives(*quest, [None])  # a count that couldn't be read says nothing
    host.recordQuestObjectives(*quest, [remaining])
    assert (row["id"] in host.questItemShort) is short


@pytest.mark.parametrize("settings, slot", [
    ({"hotbar5_item": "gumdrops"}, "5"),
    ({"glue_dispenser_use_gumdrop_slot": True, "goo_slot": 4}, "4"),
    ({}, None),
])
def test_the_glue_dispenser_uses_the_gumdrops_hotbar_slot(itemHost, pressed, settings, slot):
    host = itemHost(**settings)
    host.keyboard = types.SimpleNamespace(press=pressed.append, **{name: lambda *args, **kwargs: None for name in
                                          ("slowPress", "keyDown", "keyUp", "walk")})
    host.findHotbarSlot = lambda item: None
    host.findItemInInventory = lambda name: host.searched.append(name)
    host.gummyBeeWantsGumdrops = host.touchingGummyBee = lambda: True
    path = Path(__file__).parents[1] / "paths/collect/glue_dispenser.py"
    exec(path.read_text(encoding="utf-8"), {"self": host, "sleep": lambda secs: None, "time": inventory.time})
    assert pressed == ([slot] if slot else [])
    assert host.searched == ([] if slot else ["gumdrops"])


def test_a_search_without_roblox_in_front_is_not_a_missing_item(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="enzymes", hotbar1_from_inventory=True)

    def use(name):
        host.inventorySearchCancelled = True
        return False

    host.useItemInInventory = use
    host.useInventoryTimers()
    assert host.inventoryRetryAt == {}
