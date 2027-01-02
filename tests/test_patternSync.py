import pytest

from modules.submacros import patternSync

MAIN = {"pattern_sync_enabled": True, "pattern_sync_webhook": "https://example.invalid/hook", "account_role": "main", "pattern_sync_timeout": 10}


@pytest.fixture(autouse=True)
def state_file(tmp_path, monkeypatch):
    monkeypatch.setattr(patternSync, "state_path", lambda: str(tmp_path / "pattern_sync.json"))


def arrive(sender, field, at):
    patternSync.record(("arrived", sender, field), now=at)


def test_messages_round_trip():
    assert patternSync.parse(patternSync.arrived_message("pine_tree")) == ("arrived", patternSync.SESSION_ID, "pine tree")
    assert patternSync.parse(patternSync.go_message("blue flower")) == ("go", None, "blue flower")
    assert patternSync.parse("Field alts: go to pine tree for 15m") is None
    assert patternSync.parse("?start") is None


def test_go_once_every_expected_alt_arrives():
    patternSync.arm(MAIN, "Pine Tree", 2, now=100)
    arrive("a", "pine tree", 110)
    assert patternSync.coordinate(MAIN, "pine tree", True, now=110) == (False, 10)
    arrive("a", "pine tree", 111)  # the same alt twice is still one alt
    assert patternSync.coordinate(MAIN, "pine tree", True, now=111)[0] is False
    arrive("b", "pine tree", 112)
    assert patternSync.coordinate(MAIN, "pine tree", True, now=112) == (True, None)
    assert patternSync.pending("pine tree", now=112) is None


def test_timeout_after_first_arrival_releases():
    patternSync.arm(MAIN, "bamboo", 3, now=100)
    arrive("a", "bamboo", 105)
    assert patternSync.coordinate(MAIN, "bamboo", True, now=105) == (False, 10)
    assert patternSync.coordinate(MAIN, "bamboo", False, now=114.9)[0] is False
    assert patternSync.coordinate(MAIN, "bamboo", False, now=115) == (True, None)


def test_late_or_unplanned_arrival_gets_an_immediate_go():
    assert patternSync.coordinate(MAIN, "rose", True, now=50) == (True, None)
    patternSync.arm(MAIN, "rose", 1, now=100)
    arrive("a", "rose", 101)
    assert patternSync.coordinate(MAIN, "rose", True, now=101) == (True, None)
    arrive("b", "rose", 130)
    assert patternSync.coordinate(MAIN, "rose", True, now=130) == (True, None)
    # a timer firing after the release posts nothing more
    assert patternSync.coordinate(MAIN, "rose", False, now=131) == (False, None)


def test_arrivals_before_the_send_do_not_count():
    arrive("old", "pine tree", 90)
    patternSync.arm(MAIN, "pine tree", 1, now=100)
    assert patternSync.coordinate(MAIN, "pine tree", True, now=100)[0] is False


def test_tad_and_field_alts_sent_together_are_one_group():
    patternSync.arm(MAIN, "pine tree", 2, now=100)
    patternSync.arm(MAIN, "pine tree", 3, now=101)
    assert patternSync.pending("pine tree", now=101)["expected"] == 5
    patternSync.arm(MAIN, "pine tree", 1, now=100 + patternSync.MERGE_SECONDS + 1)
    assert patternSync.pending("pine tree", now=300)["expected"] == 1


def test_only_a_main_with_sync_on_arms():
    patternSync.arm({**MAIN, "account_role": "solo"}, "pine tree", 2, now=100)
    patternSync.arm({**MAIN, "pattern_sync_enabled": False}, "pine tree", 2, now=100)
    assert patternSync.pending("pine tree", now=100) is None
    tad_host = {**MAIN, "account_role": "solo", "tad_alt_sync_enabled": True, "tad_alt_1_enabled": True, "tad_alt_1_webhook": "https://example.invalid/alt"}
    assert patternSync.is_coordinator(tad_host)


def test_alts_that_wait():
    assert patternSync.is_synced_alt({**MAIN, "account_role": "field alt 2"})
    assert patternSync.is_synced_alt({**MAIN, "account_role": "solo", "macro_mode": "alt"})
    assert not patternSync.is_synced_alt({**MAIN, "account_role": "solo"})
    assert not patternSync.is_synced_alt({**MAIN, "account_role": "field alt 1", "pattern_sync_webhook": ""})


def test_go_since():
    patternSync.record(("go", None, "pine tree"), now=100)
    assert patternSync.go_since("Pine Tree", 99)
    assert not patternSync.go_since("pine tree", 101)
    assert not patternSync.go_since("bamboo", 0)


def test_old_barrier_expires():
    patternSync.arm(MAIN, "pine tree", 2, now=100)
    assert patternSync.pending("pine tree", now=100 + patternSync.BARRIER_SECONDS) is None


@pytest.mark.parametrize("send", ["pattern sync", "field alts"])
def test_a_failed_post_does_not_print_the_webhook(send, monkeypatch, capsys):
    from modules.submacros import tadAltSync
    address = "relay.example/hook/private-words"  # pasted without https://, which urllib repeats in its error
    monkeypatch.setattr(patternSync, "webhook", lambda settings: address)
    monkeypatch.setattr(tadAltSync.threading, "Thread", lambda target, **_: type("Now", (), {"start": staticmethod(target)}))
    if send == "pattern sync":
        assert patternSync.post({}, "go") is False
    else:
        tadAltSync.broadcast_to_field_alts({"account_role": "main", "field_alt_webhook": address}, "go")
    printed = capsys.readouterr().out
    assert "Could not" in printed and "private-words" not in printed
