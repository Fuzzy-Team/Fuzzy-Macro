from importlib.util import find_spec
import os
import sys

import pytest

# The macro imports its modules as `modules.*` and reads ./data files at import, so run from src/.
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

# macOS reports a 0-wide screen while the display sleeps, which stops screen modules from importing.
# The portable tests run without these packages and never read the screen.
if find_spec("mss") and find_spec("pyautogui"):
    from modules.screen import screenData
    try:
        screenData.getScreenData()
    except ZeroDivisionError:
        SCREEN = {
            "display_type": "retina", "screen_width": 2880, "screen_height": 1800,
            "reference_width": 2880, "reference_height": 1800, "x_scale": 1, "y_scale": 1,
            "x_multiplier": 1, "y_multiplier": 1, "x_length_multiplier": 1, "y_length_multiplier": 1,
        }
        screenData.getScreenData = lambda: dict(SCREEN)


@pytest.fixture(autouse=True)
def statisticsFile(tmp_path, monkeypatch):
    """Keep recorded statistics out of the real user data."""
    from modules.reports import statistics
    path = tmp_path / "statistics" / statistics.FILENAME
    monkeypatch.setattr(statistics, "_path", lambda: str(path))
    monkeypatch.setattr(statistics, "_pending", {})
    monkeypatch.setattr(statistics, "_counted", type(statistics._counted)(maxlen=64))
    monkeypatch.setattr(statistics, "_lastFlush", 0.0)
    return path


@pytest.fixture
def storage(tmp_path, monkeypatch):
    """Presets, accounts and account data in a temporary folder, with "test" selected for both."""
    from modules.misc import settingsManager

    for name, folder in (("getPresetsDir", "presets"), ("getAccountsDir", "accounts"),
                         ("getProfilesDir", "profiles"), ("getUserDataDir", "user")):
        monkeypatch.setattr(settingsManager, name, lambda path=str(tmp_path / folder): path)
    monkeypatch.setattr(settingsManager, "SELECTION_FILE", str(tmp_path / "selection.json"))
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(tmp_path / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "FUZZY_AI_TOKEN_RANKINGS_FILE", str(tmp_path / "rankings.json"))
    monkeypatch.setattr(settingsManager, "presetName", "test")
    monkeypatch.setattr(settingsManager, "accountName", "test")
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    settingsManager._READ_CACHE.clear()
    return tmp_path


@pytest.fixture(autouse=True)
def freshTerminal():
    """One test's warnings and process name must not change what the next one prints."""
    from modules.logging import terminal
    terminal._repeats.clear()
    terminal.setSource("app")


@pytest.fixture(autouse=True)
def questState(monkeypatch):
    """What the macro sets up for its quest reads, for tests that build only that part of it. Beesmas is off."""
    quests = sys.modules.get("modules.macro.quests")
    if quests:
        for name, value in {"questCards": {}, "questSetAside": {}, "questObservations": {}, "_last_quest_title": {},
                            "beesmasOn": lambda self: False}.items():
            monkeypatch.setattr(quests.QuestMixin, name, value, raising=False)
