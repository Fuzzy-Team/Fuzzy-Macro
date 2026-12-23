"""What the macro hands off, and what it does with a find handed to it."""
from types import SimpleNamespace

import pytest

from modules.macro import linked

SERVER = "0f8fad5b-d9cb-469f-a165-70867728950e"


class Macro(linked.LinkMixin):
    def __init__(self, answer="assigned", mode="vic", job=None, private=False, joined=True, loaded=True):
        self.answer = answer
        self.offers, self.finished, self.joins, self.messages = [], [], [], []
        self.jobs = [job] if job else []
        self.setdat = {"macro_mode": mode}
        self.private = private
        self.joined = joined
        self.loaded = loaded
        self.hiveClaimMisses = 0
        self.questVicHopped = self.mondoHopped = False
        self.currentServerId = SERVER
        self.run = SimpleNamespace(value=2)
        self.status = SimpleNamespace(value="gather_rose")
        self.logger = SimpleNamespace(webhook=lambda title, desc="", *a, **k: self.messages.append(desc))
        self.link = SimpleNamespace(config={"hand_off": True}, peer=SimpleNamespace(
            offer=lambda *a: (self.offers.append(a) or self.answer, "Fighter"),
            next_job=lambda: self.jobs.pop(0) if self.jobs else None,
            job_waiting=lambda: bool(self.jobs),
            finish=lambda job, outcome: self.finished.append(outcome)))

    def rejoin(self, **kwargs):
        self.joins.append(kwargs)
        self.lastJoinLoaded = self.loaded
        return self.joined

    def closeQuestMenu(self):
        pass

    def _getRejoinServerLinks(self, usePrivateServer):
        return [("private_server_link", "link")] if self.private else []

    def viciousTravelAndFight(self, field):
        self.fought = field
        assert self.linkJob  # fights any field while running a job
        return True

    def ensure_shift_lock_off(self, reason):
        pass


def job(kind="vicious"):
    return {"kind": kind, "server": SERVER, "field": "cactus" if kind == "vicious" else "", "sender": "Hopper", "ref": "a"}


@pytest.mark.parametrize("answer, handed", [("assigned", True), ("duplicate", True), ("none", False)])
def test_vic_hop_hands_off_unless_it_has_to_fight(answer, handed):
    macro = Macro(answer)
    assert macro.linkHandOff("vicious", "cactus") is handed
    assert macro.offers == [("vicious", SERVER, "cactus")]


@pytest.mark.parametrize("change", [
    {"currentServerId": None},  # a private server, or a join that didn't name one
    {"questVicHopped": True},
    {"setdat": {"macro_mode": "normal"}},  # Stinger Hunt
    {"link": None},
])
def test_no_hand_off(change):
    macro = Macro()
    macro.__dict__.update(change)
    assert not macro.linkHandOff("vicious", "cactus")
    assert not macro.offers


def test_fighter_joins_the_exact_server_and_returns_home():
    macro = Macro(mode="normal", job=job(), private=True)

    assert macro.runLinkJobs()

    assert macro.joins[0]["serverId"] == SERVER and macro.joins[0]["usePrivateServer"] is False
    assert macro.joins[1]["allowPublicFallback"] is False
    assert macro.fought == "cactus" and macro.finished == ["done"]
    assert macro.linkJob is None and not macro.linkAway


@pytest.mark.parametrize("loaded, outcome", [(True, "gone"), (False, "failed")])
def test_join_that_leads_nowhere_is_reported(loaded, outcome):
    macro = Macro(job=job(), joined=False, loaded=loaded)
    macro.runLinkJobs()
    assert macro.finished == [outcome]


def test_failed_return_home_is_tried_again():
    macro = Macro(mode="normal", job=job(), private=True)
    macro.rejoin = lambda **kwargs: macro.joins.append(kwargs) or "serverId" in kwargs
    macro.runLinkJobs()
    assert macro.linkAway

    macro.runLinkJobs()

    assert len(macro.joins) == 3


@pytest.mark.parametrize("bars, handed", [([True, True], True), ([True, False] * 40, False)])
def test_mondo_scout_needs_the_health_bar_twice(monkeypatch, bars, handed):
    clock = [0.0]
    monkeypatch.setattr(linked, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr(linked, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    macro = Macro(mode="normal")
    macro.mondoHopped = True
    macro.isMondoHopOn = lambda: True
    macro.link.peer.has_fighter = lambda kind: True
    macro.checkPauseAndWait = lambda: False
    macro.mondoFrame = lambda: None
    macro.mondoHealthBar = lambda frame, green: bars.pop(0) if bars else False

    assert macro.linkScoutMondo() is handed
    assert macro.offers == ([("mondo", SERVER, "")] if handed else [])


def test_busy_macro_does_not_take_jobs():
    macro = Macro(mode="normal")
    assert macro.linkDescribe() == ("gather_rose", True)
    macro.mondoHopped = True
    assert not macro.linkDescribe()[1]
    macro.mondoHopped = False
    macro.viciousFighting = True
    assert not macro.linkDescribe()[1]
    macro.viciousFighting = False
    macro.run.value = 6
    assert macro.linkDescribe() == ("paused", False)
