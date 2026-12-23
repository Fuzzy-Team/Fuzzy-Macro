import pytest

from modules.macro.game_data import planterFullGrowSeconds, planterGrowthData


def test_petal_planter_bonus_fields_use_white_flower_fields():
    """Petal Planter bonus fields had Mountain Top (no white flowers) and lacked all-white Spider."""
    bonus = planterGrowthData["petal"][1]
    assert "spider" in bonus
    assert "mountain top" not in bonus


def test_full_grow_time_scales_colour_bonus_by_field():
    """Sunflower has few red flowers, so Red Clay there is nearly as slow as with no bonus."""
    assert planterFullGrowSeconds("red clay", "sunflower") / 3600 == pytest.approx(5.76, abs=0.01)
    assert planterFullGrowSeconds("hydroponic", "sunflower") / 3600 == pytest.approx(11.17, abs=0.01)


def test_full_grow_time_adds_glitter_to_field_bonus():
    assert planterFullGrowSeconds("tacky", "sunflower") / 3600 == pytest.approx(6, abs=0.01)
    assert planterFullGrowSeconds("tacky", "sunflower", glitter=True) / 3600 == pytest.approx(8 / (8 / 6 + 0.25), abs=0.01)


def test_full_grow_time_falls_back_for_unranked_planters():
    assert planterFullGrowSeconds("festive", "sunflower") == 4 * 60 * 60


def test_full_grow_time_accepts_underscore_planter_keys():
    assert planterFullGrowSeconds("heat_treated", "mushroom") == pytest.approx(
        planterFullGrowSeconds("heat-treated", "mushroom")
    )


def test_daily_loaded_dice_plants_early_without_early_harvest(monkeypatch):
    from modules.macro import planter_bonus_loot as pbl

    now = 1_000_000.0
    for planter, field, key in (
        ("heat-treated", "mushroom", "heat_treated_loaded"),
        ("hydroponic", "blue flower", "hydroponic_loaded"),
    ):
        grow_seconds = pbl.growHours(planter, field) * 3600
        ready_at = now + grow_seconds - 60
        monkeypatch.setattr(pbl.time, "time", lambda: now)
        monkeypatch.setattr(pbl, "loadState", lambda key=key, ready_at=ready_at: {key: ready_at})

        setdat = {"planter_bonus_loot": True, f"auto_field_{field.replace(' ', '_')}": True}
        picks, _ = pbl.choosePicks(setdat, [planter], [], 1, {"motivating": 10, "refreshing": 10}, lambda f: 0)
        assert picks == [(planter, field)]
        assert pbl.earliestHarvestTime(planter, field, now, grow_seconds) == ready_at
        assert pbl.earliestHarvestTime(planter.replace("-", "_"), field, now - 120, grow_seconds) == ready_at
        assert pbl.earliestHarvestTime(planter, field, now - 3600, grow_seconds) == 0

        # Degradation must not extend early-plant lead time (otherwise daily drops can enter a replant spiral).
        far_ready_at = now + grow_seconds + 3600
        monkeypatch.setattr(pbl, "loadState", lambda key=key, far_ready_at=far_ready_at: {key: far_ready_at})
        picks_deg, _ = pbl.choosePicks(setdat, [planter], [], 1, {"motivating": 10, "refreshing": 10}, lambda f: 20.0)
        assert picks_deg == []


def test_non_daily_singles_do_not_plant_early(monkeypatch):
    from modules.macro import planter_bonus_loot as pbl

    now = 1_000_000.0
    planter, field, key, _days = next(row for row in pbl.SINGLES if row[3] > 1)
    monkeypatch.setattr(pbl.time, "time", lambda: now)
    monkeypatch.setattr(pbl, "loadState", lambda: {key: now + 60})
    setdat = {"planter_bonus_loot": True, f"auto_field_{field.replace(' ', '_')}": True}
    picks, _ = pbl.choosePicks(setdat, [planter], [], 1, {"motivating": 10}, lambda f: 0)
    assert picks == []


def test_clearing_a_due_slot_starts_the_drop_cooldown(monkeypatch):
    """A GUI or Discord timer reset clears the slot outside the macro. A planter that was due has
    had its drop taken, so the reset must start the cooldown or the next harvest comes too early."""
    from modules.macro import planter_bonus_loot as pbl

    now = 1_000_000.0
    grow_seconds = pbl.growHours("heat-treated", "mushroom") * 3600
    monkeypatch.setattr(pbl.time, "time", lambda: now)
    saved = {}
    monkeypatch.setattr(pbl, "loadState", lambda: dict(saved))
    monkeypatch.setattr(pbl, "saveState", lambda state: saved.update(state))
    due = {"planter": "Heat-Treated", "field": "Mushroom", "harvest_time": now - 60,
           "placed_time": now - grow_seconds - 60, "natural_grow_duration": grow_seconds}

    pbl.trackCollectedSlot(due)
    assert saved["heat_treated_loaded"] == now + 86400

    # A planter still growing, with no timer, or an empty/missing slot is nothing to record.
    saved.clear()
    saved["heat_treated_red_extract_counter"] = 2
    pbl.trackCollectedSlot({**due, "harvest_time": now + 3600})
    pbl.trackCollectedSlot({**due, "harvest_time": 0, "placed_time": now - 60})
    pbl.trackCollectedSlot({**due, "harvest_time": float("nan"), "placed_time": now - 60})
    pbl.trackCollectedSlot({"planter": "", "field": "", "harvest_time": 0})
    pbl.trackCollectedSlot(None)
    assert "heat_treated_loaded" not in saved
    assert saved["heat_treated_red_extract_counter"] == 2
    # A corrupt slot must not raise: the timer reset is how the user clears it.
    pbl.trackCollectedSlot({**due, "harvest_time": "soon", "placed_time": [1], "natural_grow_duration": "x"})
    assert "heat_treated_loaded" not in saved
    # Negative, NaN, inf, and bool placement/duration values must not force a full-grown harvest.
    assert pbl.fullyGrown("heat-treated", "mushroom", -100, grow_seconds) is None
    assert pbl.fullyGrown("heat-treated", "mushroom", float("nan"), grow_seconds) is None
    assert pbl.fullyGrown("heat-treated", "mushroom", True, grow_seconds) is None
    assert pbl.fullyGrown("heat-treated", "mushroom", now - 60, -5) is False
    pbl.trackCollectedSlot({**due, "placed_time": -100})
    pbl.trackCollectedSlot({**due, "placed_time": float("nan")})
    pbl.trackCollectedSlot({**due, "placed_time": True})
    assert "heat_treated_loaded" not in saved
    assert saved["heat_treated_red_extract_counter"] == 2
    # An unwritable state file must not stop the timer reset either.
    def unwritable(state):
        raise OSError("disk full")
    monkeypatch.setattr(pbl, "saveState", unwritable)
    pbl.trackCollectedSlot(due)


def test_track_harvest_dedupes_same_placement_across_macro_and_reset(monkeypatch):
    from modules.macro import planter_bonus_loot as pbl

    now = 1_000_000.0
    placed = now - 10 * 3600
    saved = {}
    monkeypatch.setattr(pbl.time, "time", lambda: now)
    monkeypatch.setattr(pbl, "loadState", lambda: dict(saved))
    monkeypatch.setattr(pbl, "saveState", lambda state: saved.update(state))

    # First step of a chain sequence advances 0 -> 1; a racing reset of the same placement must not wipe it to 0.
    pbl.trackHarvest("heat-treated", "mushroom", True, placedTime=placed)
    assert saved["heat_treated_red_extract_counter"] == 1
    pbl.trackHarvest("heat-treated", "mushroom", True, placedTime=placed)
    assert saved["heat_treated_red_extract_counter"] == 1

    # Same for repeat planters (must not double-increment on retry/race).
    saved.clear()
    pbl.trackHarvest("candy", "stump", True, placedTime=placed)
    assert saved["candy_glue_counter"] == 1
    pbl.trackHarvest("candy", "stump", True, placedTime=placed)
    assert saved["candy_glue_counter"] == 1
