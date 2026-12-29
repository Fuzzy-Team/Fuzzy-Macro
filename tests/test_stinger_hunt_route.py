import re
from types import SimpleNamespace

from modules.macro import vicious

ALL_FIELDS = ["pepper", "mountain top", "rose", "cactus", "spider"]


def search_route(monkeypatch, fields, announced_after=None):
    """Run the real Stinger Hunt route with stand-in movement."""
    monkeypatch.setattr(vicious, "sleep", lambda seconds: None)
    logs, paths = [], []

    class Macro(vicious.ViciousMixin):
        setdat = {}
        vicFields = fields
        keyboard = SimpleNamespace(press=lambda *_args: None)
        logger = SimpleNamespace(webhook=lambda title, text, *_args, **_kwargs: logs.append((title, text)))

        def viciousFightAnnouncedField(self):
            return True if announced_after is not None and len(paths) >= announced_after else None

        def runPath(self, path):
            paths.append(path)
            return True

        def detectViciousBee(self):
            return False

        def set_task_status(self, *_args, **_kwargs):
            pass

        def disableShiftLock(self):
            pass

    result = Macro().viciousSearchRoute()
    assert {title for title, _ in logs} == {"Stinger Hunt"}
    return result, [match.group(1) for match in (re.match(r"(.+): no Vicious Bee detected", text) for _, text in logs) if match]


def test_every_chosen_field_is_checked(monkeypatch):
    assert search_route(monkeypatch, ALL_FIELDS) == (False, ["Pepper", "Mountain Top", "Spider", "Cactus", "Cactus back", "Rose"])


def test_an_announced_bee_ends_the_search(monkeypatch):
    # Two paths in: Pepper is done and the macro is walking to Mountain Top.
    assert search_route(monkeypatch, ALL_FIELDS, announced_after=2) == (True, ["Pepper"])
