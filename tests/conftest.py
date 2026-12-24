import os
import sys

import pytest

# The macro imports its modules as `modules.*` and reads ./data files at import, so run from src/.
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
sys.path.insert(0, SRC)
os.chdir(SRC)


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
