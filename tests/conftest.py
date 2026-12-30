from importlib.util import find_spec
import os
import sys

# Match src/main.py when pytest is run directly without check.py.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

from hypothesis import HealthCheck, settings
import pytest

# A busy computer makes the examples slow to generate, which says nothing about the code
settings.register_profile("tests", suppress_health_check=[HealthCheck.too_slow], deadline=None)
settings.load_profile("tests")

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
    from modules.controls import sleep
    from modules.reports import statistics
    path = tmp_path / "statistics" / statistics.FILENAME
    monkeypatch.setattr(statistics, "_path", lambda: str(path))
    monkeypatch.setattr(statistics, "_pending", {})
    monkeypatch.setattr(statistics, "_counted", type(statistics._counted)(maxlen=64))
    monkeypatch.setattr(statistics, "_lastFlush", 0.0)
    # Recorded times leave out pauses, so one from an earlier test must not count
    monkeypatch.setattr(sleep, "_pauses", type(sleep._pauses)(maxlen=64))
    monkeypatch.setattr(sleep, "_pausedSince", None)
    monkeypatch.setattr(sleep, "_pausedTotal", 0.0)
    return path


@pytest.fixture(autouse=True)
def noRobloxLogs(monkeypatch):
    """A Roblox that is really open must not take part in the rejoin tests."""
    from modules.misc import roblox_log
    monkeypatch.setattr(roblox_log, "_log_folders", lambda: [])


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
        for name, value in {"setdat": {}, "questCards": {}, "questSetAside": {}, "questObservations": {}, "_last_quest_title": {},
                            "beesmasOn": lambda self: False}.items():
            monkeypatch.setattr(quests.QuestMixin, name, value, raising=False)
