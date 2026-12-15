from modules.macro.game_data import planterGrowthData


def test_petal_planter_bonus_fields_use_white_flower_fields():
    """Petal Planter bonus fields had Mountain Top (no white flowers) and lacked all-white Spider."""
    bonus = planterGrowthData["petal"][1]
    assert "spider" in bonus
    assert "mountain top" not in bonus
