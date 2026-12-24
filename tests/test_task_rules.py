import pytest

from modules.misc.macro_profile import MacroProfileStore, MacroProfileValidationError
from modules.task_rules import (TaskRuleTracker, block_reason, clean_rules, effective_rules, in_time_window,
                                needs_night_detection, supported_keys)


def reason(rules, **state):
    return block_reason(rules, **{"now": 100000.0, "minute_of_day": 12 * 60, "night": False, **state})


def test_no_rules_never_block():
    assert reason({}) is None
    assert TaskRuleTracker().reason("collect_wreath", {}, now=1.0, minute_of_day=0, night=True, conversions=0) is None


@pytest.mark.parametrize("window,minute,allowed", [
    (("09:00", "17:00"), 9 * 60, True),
    (("09:00", "17:00"), 17 * 60, False),
    (("22:00", "02:00"), 23 * 60, True),
    (("22:00", "02:00"), 60, True),
    (("22:00", "02:00"), 12 * 60, False),
    (("22:00", ""), 23 * 60, True),
    (("", "02:00"), 3 * 60, False),
    (("00:00", "00:00"), 3 * 60, True),
])
def test_time_window(window, minute, allowed):
    assert in_time_window({"from": window[0], "to": window[1]}, minute) is allowed


def test_day_and_night():
    assert reason({"when": "night"})
    assert reason({"when": "night"}, night=True) is None
    assert reason({"when": "day"}, night=True)
    assert reason({"when": "any"}, night=True) is None


def test_cooldown_and_limits():
    now = 100000.0
    assert reason({"cooldown_mins": 10}, runs=[now - 599])
    assert reason({"cooldown_mins": 10}, runs=[now - 600]) is None
    assert reason({"per_hour": 2}, runs=[now - 4000, now - 30, now - 20])
    assert reason({"per_hour": 2}, runs=[now - 4000, now - 20]) is None
    assert reason({"per_session": 1}, session_runs=1)
    assert reason({"per_session": 0, "per_hour": 0, "cooldown_mins": 0}, session_runs=9, runs=[now]) is None


def test_retry_wait_and_cap():
    now = 100000.0
    rules = {"retry_wait_mins": 5, "max_retries": 2}
    assert reason(rules, failures=1, last_failure=now - 60) == "waiting to retry"
    assert reason(rules, failures=2, last_failure=now - 301) is None
    assert reason(rules, failures=3, last_failure=now - 9999) == "out of retries"
    assert reason({"max_retries": 0}, failures=1, last_failure=now) == "out of retries"


def test_a_tasks_own_rule_wins_over_its_groups():
    settings = {
        "task_groups": {"night": {"when": "night", "per_hour": 2, "before_gather": True}},
        "task_rules": {"collect_wealth_clock": {"group": "night", "per_hour": 0, "before_gather": False},
                       "kill_ladybug": {"group": "night"},
                       "kill_spider": {"group": "deleted group"}},
    }
    assert effective_rules("collect_wealth_clock", settings) == {"when": "night", "per_hour": 0, "before_gather": False}
    assert effective_rules("kill_ladybug", settings) == {"when": "night", "per_hour": 2, "before_gather": True}
    assert effective_rules("kill_spider", settings) == {}
    assert effective_rules("kill_mantis", settings) == {}
    assert needs_night_detection(settings)
    assert not needs_night_detection({"task_groups": settings["task_groups"], "task_rules": {}})


def test_tasks_take_only_the_rules_that_apply():
    everything = {"when": "day", "per_hour": 1, "max_retries": 1, "before_gather": True, "after_convert": True}
    settings = {"task_rules": {name: everything for name in ("quest_onett", "stinger_hunt", "gather_rose")}}
    assert effective_rules("quest_onett", settings) == {"when": "day"}
    assert effective_rules("stinger_hunt", settings) == {}
    assert effective_rules("gather_rose", settings) == {"when": "day", "per_hour": 1, "after_convert": True}
    assert "max_retries" not in supported_keys("kill_ladybug")
    assert "max_retries" in supported_keys("collect_wreath")


def test_unreadable_values_are_dropped():
    assert clean_rules({"when": "dusk", "from": "25:00", "per_hour": "x", "cooldown_mins": -1,
                        "max_retries": True, "before_gather": "yes", "unknown": 1}) == {}
    assert clean_rules({"per_hour": "2", "cooldown_mins": "1.5"}) == {"per_hour": 2, "cooldown_mins": 1.5}
    assert clean_rules("night") == {}
    assert effective_rules("gather_rose", {"task_rules": "broken", "task_groups": None}) == {}


def test_after_convert_allows_one_run_per_conversion_until_a_gather():
    settings = {"task_rules": {"collect_wreath": {"after_convert": True}}}
    tracker = TaskRuleTracker(conversions=0)

    def held(conversions):
        return tracker.reason("collect_wreath", settings, now=10.0, minute_of_day=0, night=False,
                              conversions=conversions)

    assert held(0)
    assert held(1) is None
    tracker.record_run("collect_wreath", 10.0, 1)
    assert held(1)
    assert held(2) is None
    tracker.gather_started(2)
    assert held(2)


def test_history_keeps_the_last_hour_and_survives_bad_data():
    tracker = TaskRuleTracker({"a": [5000.0, "x", 10.0], "b": "broken"})
    assert tracker.history == {"a": [10.0, 5000.0]}
    tracker.record_run("a", 6000.0, 0)
    assert tracker.history == {"a": [5000.0, 6000.0]}


def test_old_profile_gains_empty_rules_and_rules_round_trip(tmp_path):
    store = MacroProfileStore(str(tmp_path), {"task_rules": {}, "task_groups": {}, "task_priority_order": ["a"]}, {}, {})
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "settings.txt").write_text("task_priority_order=['b', 'a']\n", encoding="utf-8")
    settings = store.initialize("old")["settings"]
    assert settings["task_rules"] == {} and settings["task_groups"] == {}
    assert settings["task_priority_order"][:2] == ["b", "a"]

    store.apply_change("old", "profile", "task_groups", {"it's \"late\"\n": {"when": "night", "before_gather": True}})
    assert store.load("old")["settings"]["task_groups"] == {"it's \"late\"\n": {"when": "night", "before_gather": True}}
    with pytest.raises(MacroProfileValidationError):
        store.apply_change("old", "profile", "task_rules", ["collect_wreath"])


def test_a_gather_that_only_runs_after_convert_is_not_deadlocked_at_start():
    settings = {"task_rules": {"gather_rose": {"after_convert": True}}}
    tracker = TaskRuleTracker(conversions=0)

    def held(conversions):
        return tracker.reason("gather_rose", settings, now=10.0, minute_of_day=0, night=False, conversions=conversions)

    assert held(0) is None
    tracker.gather_started(1)
    assert held(1)
    tracker.record_run("gather_rose", 10.0, 1)
    assert held(1)
    tracker.gather_started(2)
    assert held(1)
    assert held(2)
    assert held(3) is None
