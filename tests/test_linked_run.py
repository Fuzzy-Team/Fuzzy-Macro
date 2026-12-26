"""What the macro hands off, and what it does with a find handed to it."""
from datetime import datetime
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
        self.lastJoinLoaded = False
        self.hiveClaimMisses = 0
        self.questVicHopped = self.mondoHopped = False
        self.currentServerId = SERVER
        self.run = SimpleNamespace(value=2)
        self.hive = True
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
        # only the linked join is made to fail; going home or to a public server works
        self.hive = self.joined if "serverId" in kwargs else True
        return self.hive

    def checkPauseAndWait(self):
        return False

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
    return {"kind": kind, "server": SERVER, "field": "cactus" if kind == "vicious" else "", "sender": "Hopper", "others": False, "ref": "a"}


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


# daytime, then a failed join or missed hive claim
@pytest.mark.parametrize("loaded", [True, False])
@pytest.mark.parametrize("private", [True, False])
def test_hive_is_claimed_again_after_a_join_that_leads_nowhere(loaded, private):
    macro = Macro(mode="normal", job=job(), private=private, joined=False, loaded=loaded)

    assert macro.runLinkJobs()

    assert len(macro.joins) == 2 and "serverId" not in macro.joins[1]
    assert macro.hive and not macro.linkAway


@pytest.mark.parametrize("change", [{"joined": True}, {"mode": "vic", "joined": False}])
def test_no_extra_join_with_a_hive_or_in_vic_hop(change):
    macro = Macro(**{"mode": "normal", "job": job(), **change})
    macro.runLinkJobs()
    assert len(macro.joins) == 1 and not macro.linkAway


def test_stale_find_keeps_the_hive(monkeypatch):
    monkeypatch.setattr(linked, "datetime", SimpleNamespace(now=lambda zone: SimpleNamespace(minute=20, second=0)))
    macro = Macro(mode="normal", job=job("mondo"))
    macro.runLinkJobs()
    assert macro.finished == ["stale"] and not macro.joins


@pytest.mark.parametrize("private", [True, False])
def test_tasks_wait_until_a_hive_is_claimed(monkeypatch, private):
    waits = []
    monkeypatch.setattr(linked, "sleep", waits.append)
    macro = Macro(mode="normal", job=job(), private=private)
    results = iter([False, False, False, True])  # the linked join, two misses, then a claim
    macro.rejoin = lambda **kwargs: macro.joins.append(kwargs) or next(results)

    macro.runLinkJobs()

    assert len(macro.joins) == 4 and waits == [linked.RETRY_SECONDS] * 2
    assert not macro.linkAway


def test_stop_ends_the_retries(monkeypatch):
    stopped = []
    monkeypatch.setattr(linked, "is_stopped", lambda: bool(stopped))
    monkeypatch.setattr(linked, "sleep", stopped.append)
    macro = Macro(mode="normal", job=job())
    macro.rejoin = lambda **kwargs: False
    assert macro.runLinkJobs()
    assert stopped == [linked.RETRY_SECONDS]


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


@pytest.mark.parametrize("doing", linked.UNINTERRUPTIBLE)
def test_no_job_during_a_task_that_cannot_stop(doing):
    macro = Macro(mode="normal")
    macro.status.value = doing
    assert not macro.linkDescribe()[1]


def test_interrupt_while_closing_the_menu_leaves_the_job_waiting():
    macro = Macro(job=job())

    def interrupted():
        raise RuntimeError("skip")

    macro.closeQuestMenu = interrupted
    with pytest.raises(RuntimeError):
        macro.runLinkJobs()
    assert len(macro.jobs) == 1


def test_hive_is_recovered_after_an_interrupted_join():
    macro = Macro(mode="normal", job=job())

    def interrupted(**kwargs):
        macro.joins.append(kwargs)
        raise RuntimeError("skip")

    rejoin, macro.rejoin = macro.rejoin, interrupted
    with pytest.raises(RuntimeError):
        macro.runLinkJobs()
    assert macro.linkAway and macro.finished == ["failed"]

    macro.rejoin = rejoin
    macro.runLinkJobs()

    assert "serverId" not in macro.joins[-1] and macro.hive and not macro.linkAway


@pytest.mark.parametrize("defeated, outcome", [(True, "done"), (False, "gone")])
def test_looting_mondo_needs_a_confirmed_defeat(defeated, outcome):
    macro = Macro(mode="normal")
    macro.setdat["mondo_buff_loot"] = True

    def collect():
        macro.mondoSeen, macro.mondoDefeated = True, defeated
        return True

    macro.collectMondoBuff = collect
    assert macro.linkLootMondo() == outcome


@pytest.mark.parametrize("doing, another, back", [
    ("attacking", False, True),
    ("coconut_crab", False, True),
    ("converting", True, True),
    ("converting", False, False),  # nobody else to take it, and converting may end in time
    ("gather_rose", True, False),
])
def test_which_waiting_jobs_are_given_back(doing, another, back):
    macro = Macro()
    macro.status.value = doing
    assert macro.linkStuck({**job(), "others": another}) is back


@pytest.mark.parametrize("mode", ["mondo_buff_damage", "mondo_buff_loot"])
@pytest.mark.parametrize("linked_job, seen, saves", [(True, False, False), (False, False, True), (True, True, None)])
def test_linked_mondo_visit_only_saves_the_timer_when_it_found_mondo(monkeypatch, mode, linked_job, seen, saves):
    """The real Mondo routine and fight, on frames with or without a health bar."""
    from modules.macro import mobs, mondo

    class Noon(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, 12, 5, tzinfo=tz)

    quiet = SimpleNamespace(moveTo=lambda *a: None, mouseDown=lambda: None, mouseUp=lambda: None)
    for module in (mobs, mondo):
        monkeypatch.setattr(module, "datetime", Noon)
        monkeypatch.setattr(module, "mouse", quiet)
    monkeypatch.setattr(mobs, "sleep", lambda seconds: None)

    class Fighter(mobs.MobMixin, mondo.MondoMixin, linked.LinkMixin):
        def __getattr__(self, name):  # everything the routine does in the game does nothing here
            return lambda *a, **k: None

    fighter = Fighter()
    fighter.keyboard = SimpleNamespace(press=lambda *a: None, walk=lambda *a: None, multiWalk=lambda *a: None)
    fighter.logger = SimpleNamespace(webhook=lambda *a, **k: None)
    fighter.hourlyReport = SimpleNamespace(addHourlyStat=lambda *a: None)
    fighter.robloxWindow = SimpleNamespace(mx=0, my=0, mw=1440, mh=900)
    fighter.setdat = {"mondo_buff_damage": mode == "mondo_buff_damage", "mondo_buff_loot": mode == "mondo_buff_loot",
                      "mondo_buff_wait": 5, "mondo_loot_times": 1}
    saved = []
    fighter.saveTiming = saved.append
    fighter.travelViaCannon = lambda *a: True
    fighter.isMondoPrepWindow = lambda: False
    fighter.checkPauseAndWait = lambda: False
    fighter.blueTextImageSearch = lambda *a, **k: False
    frames = [(1, 1)] if seen else []  # one sighting, then nothing
    fighter.mondoHealthBar = lambda *a: frames.pop() if frames else None
    fighter.mondoGoTo = lambda *a: None
    fighter.linkJob = job("mondo") if linked_job else None

    if linked_job:
        outcome = fighter.linkLootMondo()
    else:
        fighter.collectMondoBuff()
    if saves is None:  # seeing it is enough to damage it, not to loot it
        saves = mode == "mondo_buff_damage"
    if linked_job:
        assert outcome == ("done" if saves else "gone")
    assert bool(saved) is saves
