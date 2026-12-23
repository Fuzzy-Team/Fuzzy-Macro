import types

import pytest

from modules.macro import core
from modules.macro.hotbar import INVENTORY_RETRY_SECS, activitySeconds, inventoryItemName
from modules.misc import settingsManager
from modules.misc.macro_profile import MacroProfileStore

ALL_TIMERS = {name: {"every": seconds, "format": "secs"} for seconds, name in
              enumerate(("mondo", "converting", "full_bag", "returning", "travelling", "gathering"), 1)}


@pytest.fixture
def clock(monkeypatch):
    clock = types.SimpleNamespace(now=1_000_000.0)
    monkeypatch.setattr(core, "time", types.SimpleNamespace(time=lambda: clock.now, sleep=lambda secs: None))
    monkeypatch.setattr(core, "raw_time", types.SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(core, "is_stopped", lambda: False)
    monkeypatch.setattr(core, "is_paused", lambda: False)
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
    host.setdat = {**settingsManager.getDefaultProfileSettings(), **settingsManager.getDefaultGeneralSettings(), **settings}
    host.status = types.SimpleNamespace(value="")
    host.isGathering = False
    host.atMondo = False
    host.location = "spawn"
    host.getBackpack = lambda: 0
    host.sproutBeansUsed = 0
    host.canUseSproutBeanSlot = lambda slot: True
    host.questMenuOpen = False
    host.hotbarLock = core.threading.Lock()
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


@pytest.mark.parametrize("timers", [None, [], "x", {}, {"gathering": 5}, {"gathering": {"every": 0}},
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


@pytest.mark.parametrize("item", ["", "None", "none", "other", "sprinkler builder"])
def test_items_without_a_name_cannot_come_from_the_inventory(item):
    assert inventoryItemName(item) is None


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


def test_a_missing_inventory_item_is_not_searched_again_for_a_while(clock, pressed):
    host = makeMacro(hotbar1_use_when="always", hotbar1_item="enzymes", hotbar1_from_inventory=True)
    searches = []
    host.useItemInInventory = lambda name: searches.append(name) and False
    host.useInventoryTimers()
    clock.now += INVENTORY_RETRY_SECS - 1
    host.useInventoryTimers()
    assert len(searches) == 1
    clock.now += 10
    host.useInventoryTimers()
    assert len(searches) == 2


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
