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
