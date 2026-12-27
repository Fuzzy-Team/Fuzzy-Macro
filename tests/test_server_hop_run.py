"""The Server Hop and Night Hop steps inside the macro process, with joining faked."""
import json
from types import SimpleNamespace

import pytest

from modules import server_list
from modules.macro import vicious
from modules.server_list import HopHistory, ServerListError


class Macro(vicious.ViciousMixin):
    offline = False

    def __init__(self, outcomes, targets=None):
        self.outcomes = list(outcomes)  # per join: "day", "night", "failed" or "saving"
        self.joins = []
        self.messages = []
        self.run = SimpleNamespace(value=2)
        self.logger = SimpleNamespace(
            webhook=lambda title, message, *args, **kwargs: self.messages.append(message),
        )
        ids = iter(f"server{number}" for number in range(100))
        self._serverHopFailures = 0
        self._serverHopList = SimpleNamespace(findTarget=targets or (
            lambda order, excluded: {"id": next(ids), "playing": 1, "maxPlayers": 6}))
        self.waits = []

    def checkPauseAndWait(self):
        return self.run.value == 0

    def rejoin(self, **kwargs):
        self.joins.append(kwargs)
        outcome = self.outcomes.pop(0)
        self.lastJoinLoaded = outcome not in ("failed", "saving")
        self.joinWasSaving = outcome == "saving"
        return self.lastJoinLoaded and (outcome == "night" or not kwargs["nightOnly"])

    def _serverHopWait(self, seconds):
        self.waits.append(seconds)


@pytest.fixture(autouse=True)
def environment(monkeypatch, tmp_path):
    monkeypatch.setattr(server_list.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(vicious, "is_stopped", lambda: False)
    monkeypatch.delenv("FUZZY_SERVER_HOP", raising=False)
    monkeypatch.setattr(vicious, "waitOutOffline", lambda macro: False)  # online, and no real check


def hop(macro, limit=1, stopAtNight=False):
    options = {"run": "1", "order": "emptiest", "limit": limit, "stopAtNight": stopAtNight}
    for _ in range(20):
        if macro.run.value == 0:
            break
        macro.serverHop(options)
    assert macro.run.value == 0
    return HopHistory().run


def test_single_hop_joins_once_and_stops():
    macro = Macro(["day"])
    assert hop(macro)["message"] == "Hopped to a new server"
    assert macro.joins[0]["serverId"] == "server0"
    assert not macro.joins[0]["claimHive"] and not macro.joins[0]["usePrivateServer"]
    assert not macro.waits


def test_keep_hopping_stops_at_the_limit():
    macro = Macro(["day"] * 3)
    assert hop(macro, limit=3)["hops"] == 3
    assert macro.waits == [vicious.SERVER_HOP_STAY_SECONDS] * 2


def test_stop_at_night_ends_early():
    macro = Macro(["day", "night"])
    assert hop(macro, limit=10, stopAtNight=True) == {"id": "1", "hops": 2, "message": "Found a night server", "done": True}
    assert not macro.waits


def test_failed_joins_are_remembered_and_do_not_use_the_limit():
    macro = Macro(["failed", "day"])
    assert hop(macro)["hops"] == 1
    assert set(HopHistory().failed) == {"server0"}
    assert set(HopHistory().visited) == {"server1"}


def test_a_server_is_not_ruled_out_while_the_last_one_saves():
    macro = Macro(["saving", "day"], lambda order, excluded: {"id": "server0", "playing": 1, "maxPlayers": 6})
    assert hop(macro)["hops"] == 1
    assert not HopHistory().failed and set(HopHistory().visited) == {"server0"}


def test_gives_up_after_repeated_failures():
    macro = Macro(["failed"] * vicious.SERVER_HOP_MAX_FAILURES)
    assert hop(macro, limit=10)["message"].startswith("Gave up")


def test_list_errors_wait_and_no_server_stops():
    answers = [ServerListError("Roblox limits how often the server list can be read", 40), None]

    def targets(order, excluded):
        answer = answers.pop(0)
        if answer:
            raise answer
        return answer

    macro = Macro([], targets)
    assert hop(macro)["message"].startswith("No other public server")
    assert macro.waits == [40] and not macro.joins


def test_night_hop_is_unchanged_without_server_hop_options():
    macro = Macro(["day", "night"])
    macro.nightHop()
    assert macro.run.value == 2
    macro.nightHop()
    assert macro.run.value == 0
    assert macro.joins == [{"rejoinMsg": "Night Hop", "usePrivateServer": False, "nightOnly": True, "claimHive": False}] * 2


def test_night_hop_step_runs_the_server_hop_it_was_started_for(monkeypatch):
    monkeypatch.setenv("FUZZY_SERVER_HOP", json.dumps({"run": "1", "order": "fullest", "limit": 1, "stopAtNight": False}))
    macro = Macro(["day"])
    macro.nightHop()
    assert macro.joins[0]["rejoinMsg"].startswith("Server Hop")
    assert macro.run.value == 0


def test_tools_tab_status_covers_the_night_search(monkeypatch, tmp_path):
    gui = pytest.importorskip("gui")
    monkeypatch.setattr(gui, "run", SimpleNamespace(value=2), raising=False)
    monkeypatch.setattr(gui, "_night_hop_active", True)

    state = gui.getServerHopState("emptiest")

    assert (state["hopping"], state["macroRunning"]) == (True, False)
    assert state["progress"] == "Hopping servers until one is night"

    gui.run.value = 3
    assert gui.getServerHopState("emptiest")["hopping"] is False


def test_server_list_failures_during_an_outage_are_not_counted(monkeypatch):
    outage = [True] * 8

    def targets(order, excluded):
        if outage:
            raise ServerListError("Couldn't reach Roblox", 20)
        return {"id": "server0", "playing": 1, "maxPlayers": 6}

    monkeypatch.setattr(vicious, "waitOutOffline", lambda macro: bool(outage.pop()))
    macro = Macro(["day"], targets)
    assert hop(macro)["message"] == "Hopped to a new server"
    assert macro._serverHopFailures == 0 and not macro.waits


def test_a_server_list_that_loads_during_a_blocked_check_ends_the_outage():
    macro = Macro(["day"])
    macro.offline = True
    hop(macro)
    assert macro.offline is False
    assert sum("can be reached again" in message for message in macro.messages) == 1
