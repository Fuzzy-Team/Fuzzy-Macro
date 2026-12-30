from types import SimpleNamespace

import pytest

from modules.macro import mobs


def king_beetle(monkeypatch, setting, popup=(400, 300), outcome="defeated", command=None):
    """Run a King Beetle fight without a game. Returns what happened, in order."""
    events = []
    clock = SimpleNamespace(now=0.0)

    def wait(seconds):
        clock.now += seconds

    monkeypatch.setattr(mobs, "time", SimpleNamespace(time=lambda: clock.now, sleep=wait))
    monkeypatch.setattr(mobs, "sleep", wait)
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs, "locateImageOnScreen", lambda *args, **kwargs: None)
    owner = mobs.MobMixin()

    def click():
        if owner.status.value == "amulet_wait":
            owner.status.value = command  # /amulet arrives while the macro waits
        else:
            events.append("click")

    monkeypatch.setattr(mobs, "mouse", SimpleNamespace(moveTo=lambda x, y: events.append((x, y)), click=click))
    owner.setdat = {"king_beetle_amulet": setting}
    owner.status = SimpleNamespace(value="")
    owner.set_task_status = lambda status, **kwargs: setattr(owner.status, "value", status)
    owner.logger = SimpleNamespace(webhook=lambda *args, **kwargs: None)
    owner.hourlyReport = SimpleNamespace(addHourlyStat=lambda *args: None)
    owner.robloxWindow = SimpleNamespace(mx=0, my=0, mw=800, mh=600, multi=1)
    owner.keyboard = SimpleNamespace(walk=lambda key, seconds: wait(seconds))
    owner.adjustImage = lambda *args: None
    owner.travelToField = lambda *args: True
    owner.goToField = owner.runPath = lambda *args: None
    owner.moveMouseToDefault = lambda: None
    owner.checkPauseAndWait = lambda: False
    owner.blueTextScreen = lambda: None
    owner.blueTextImageSearch = lambda text, screen=None: text == outcome
    owner.defeatNamesOtherMob = lambda *args: False
    owner.keepOldCheck = popup if callable(popup) else lambda: popup
    owner.saveTiming = lambda name: events.append(("saved", name))
    owner.reset = lambda **kwargs: events.append("reset")
    owner.kingBeetle()
    return events


KEEP = [("saved", "king_beetle"), (400, 300), "click", "reset"]
REPLACE = [("saved", "king_beetle"), (570, 300), "click", "reset"]


@pytest.mark.parametrize("setting, command, expected", [
    ("keep", None, KEEP),
    ("replace", None, REPLACE),
    ("wait for command", "amulet_keep", KEEP),
    ("wait for command", "amulet_replace", REPLACE),
])
def test_the_amulet_setting_answers_the_popup(monkeypatch, setting, command, expected):
    assert king_beetle(monkeypatch, setting, command=command) == expected


def test_stop_leaves_the_popup_until_the_player_answers(monkeypatch):
    popups = [(400, 300), (400, 300), (400, 300), None]
    events = king_beetle(monkeypatch, "stop", popup=lambda: popups.pop(0))
    assert (400, 300) not in events
    assert events[-1] == "reset" and not popups


def test_no_amulet_goes_straight_home(monkeypatch):
    assert king_beetle(monkeypatch, "replace", popup=None) == [("saved", "king_beetle"), "reset"]


def test_a_missed_defeat_message_still_answers_the_popup(monkeypatch):
    assert king_beetle(monkeypatch, "replace", outcome=None) == REPLACE


def test_a_missed_defeat_message_without_a_popup_starts_no_timer(monkeypatch):
    # Nothing proves a kill here, so the fight that timed out must not start the respawn timer.
    assert king_beetle(monkeypatch, "replace", outcome=None, popup=None) == ["reset"]
