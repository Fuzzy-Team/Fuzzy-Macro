"""Optional rules on the tasks in the priority order: when a task may run and how often.

A task with no rules is never held back. No file or screen access happens here; the macro loop
passes in the time, night state and conversion count.
"""

import math

# Rule keys. A value that is absent is inherited from the task's group, if it has one.
WHEN_CHOICES = ("any", "day", "night")
_WINDOW = ("when", "from", "to")
_LIMITS = ("cooldown_mins", "per_hour", "per_session")
_RETRIES = ("retry_wait_mins", "max_retries")
_TRIGGERS = ("before_gather", "after_convert")
RULE_KEYS = _WINDOW + _LIMITS + _RETRIES + _TRIGGERS


def supported_keys(task_id):
    """The rules that mean something for a task. Stinger Hunt, Mondo Buff and Auto Field Boost run
    from their own triggers instead of the queue, so they take none."""
    if task_id in ("stinger_hunt", "mondo_buff", "auto_field_boost"):
        return ()
    # A quest giver is read on every pass, and planters are checked on every pass,
    # so there is no single run to count.
    if task_id == "planters" or task_id.startswith("quest_"):
        return _WINDOW
    if task_id.startswith("gather_"):
        return _WINDOW + _LIMITS + ("after_convert",)
    if task_id.startswith("collect_") and task_id != "collect_sprouts":
        return _WINDOW + _LIMITS + _RETRIES + _TRIGGERS
    return _WINDOW + _LIMITS + _TRIGGERS


def _minute_of_day(text):
    """"22:30" -> 1350, or None."""
    hours, separator, minutes = str(text).partition(":")
    if not (separator and hours.isdigit() and minutes.isdigit()):
        return None
    hours, minutes = int(hours), int(minutes)
    return hours * 60 + minutes if hours < 24 and minutes < 60 else None


def clean_rules(raw):
    """The usable rules out of a saved entry. Anything unreadable is dropped, not guessed."""
    rules = {}
    if not isinstance(raw, dict):
        return rules
    for key in RULE_KEYS:
        value = raw.get(key)
        if value is None or value == "":
            continue
        if key == "when":
            if value in WHEN_CHOICES:
                rules[key] = value
        elif key in ("from", "to"):
            if _minute_of_day(value) is not None:
                rules[key] = str(value)
        elif key in _TRIGGERS:
            if isinstance(value, bool):
                rules[key] = value
        else:
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if isinstance(value, bool) or not math.isfinite(number) or number < 0:
                continue
            rules[key] = number if key in ("cooldown_mins", "retry_wait_mins") else int(number)
    return rules


def effective_rules(task_id, settings):
    """A task's rules: its group's, overridden one by one by its own."""
    all_rules = settings.get("task_rules")
    own = all_rules.get(task_id) if isinstance(all_rules, dict) else None
    if not isinstance(own, dict):
        return {}
    groups = settings.get("task_groups")
    name = own.get("group")
    # an imported profile can hold anything here
    group = groups.get(name) if isinstance(groups, dict) and isinstance(name, str) else None
    merged = {**clean_rules(group), **clean_rules(own)}
    supported = supported_keys(task_id)
    return {key: value for key, value in merged.items() if key in supported}


def needs_night_detection(settings):
    """True when a rule depends on day or night, so night detection has to run."""
    all_rules = settings.get("task_rules")
    if not isinstance(all_rules, dict):
        return False
    return any(effective_rules(task_id, settings).get("when") in ("day", "night") for task_id in all_rules)


def in_time_window(rules, minute_of_day):
    """Whether "from"/"to" allow this minute. A window that ends before it starts wraps past
    midnight; equal ends mean all day."""
    start = _minute_of_day(rules.get("from", ""))
    end = _minute_of_day(rules.get("to", ""))
    if start is None and end is None:
        return True
    start = 0 if start is None else start
    end = 0 if end is None else end
    if start == end:
        return True
    if start < end:
        return start <= minute_of_day < end
    return minute_of_day >= start or minute_of_day < end


def block_reason(rules, *, now, minute_of_day, night, runs=(), session_runs=0,
                 failures=0, last_failure=0, converted=False):
    """Why the rules hold the task back right now, or None if it may run.

    runs: times the task ran, oldest first. converted: the bag was converted since the last
    gather and since the task last ran."""
    when = rules.get("when", "any")
    if when != "any" and night != (when == "night"):
        return f"waiting for {when}"
    if not in_time_window(rules, minute_of_day):
        return "outside its time window"
    cooldown = rules.get("cooldown_mins", 0)
    if cooldown and runs and now - runs[-1] < cooldown * 60:
        return "cooling down"
    per_hour = rules.get("per_hour", 0)
    if per_hour and sum(1 for ran in runs if now - ran < 3600) >= per_hour:
        return "hourly limit reached"
    per_session = rules.get("per_session", 0)
    if per_session and session_runs >= per_session:
        return "session limit reached"
    if failures:
        if "max_retries" in rules and failures > rules["max_retries"]:
            return "out of retries"
        if now - last_failure < rules.get("retry_wait_mins", 0) * 60:
            return "waiting to retry"
    if rules.get("after_convert") and not converted:
        return "waiting for a conversion"
    return None


class TaskRuleTracker:
    """What each task has done, for the rules that depend on it."""

    def __init__(self, history=None, conversions=0):
        self.history = {}
        for task_id, runs in (history.items() if isinstance(history, dict) else ()):
            if isinstance(runs, list):
                times = sorted(ran for ran in runs if isinstance(ran, (int, float)))
                if times:
                    self.history[task_id] = times
        self.session_runs = {}
        self.failures = {}  # task id -> (failures in a row, time of the last one)
        self._conversions_at_gather = conversions
        self._conversions_at_run = {}
        self._gathered = True
        self._no_gathers = False  # nothing has gathered since the pass before this one began

    def reason(self, task_id, settings, *, now, minute_of_day, night, conversions):
        rules = effective_rules(task_id, settings)
        if not rules:
            return None
        failures, last_failure = self.failures.get(task_id, (0, 0))
        seen = max(self._conversions_at_gather, self._conversions_at_run.get(task_id, 0))
        # Conversion only happens by running a gather. When every gather waits for one, or nothing gathers in
        # this mode, the rule would hold the task for good. With a Cooldown Field, a gather comes once the other
        # tasks have run, so only gathers skip the wait there.
        gathers = task_id.startswith("gather_")
        converted = conversions > seen or (gathers and conversions == 0) or (
            self._no_gathers and (gathers or settings.get("cooldown_field", "none") == "none"))
        return block_reason(rules, now=now, minute_of_day=minute_of_day, night=night,
                            runs=self.history.get(task_id, ()), session_runs=self.session_runs.get(task_id, 0),
                            failures=failures, last_failure=last_failure, converted=converted)

    def record_run(self, task_id, now, conversions):
        # Only the last run and the past hour's matter.
        self.history[task_id] = [ran for ran in self.history.get(task_id, []) if now - ran < 3600] + [now]
        self.session_runs[task_id] = self.session_runs.get(task_id, 0) + 1
        self._conversions_at_run[task_id] = conversions

    def finish_run(self, task_id, now, conversions):
        """Move the run last recorded for this task to now, without counting another."""
        self.history[task_id][-1] = now
        self._conversions_at_run[task_id] = conversions

    def record_result(self, task_id, failed, now):
        if failed:
            self.failures[task_id] = (self.failures.get(task_id, (0, 0))[0] + 1, now)
        else:
            self.failures.pop(task_id, None)

    def pass_started(self):
        self._no_gathers, self._gathered = not self._gathered, False

    def gather_started(self, conversions):
        self._no_gathers, self._gathered = False, True
        self._conversions_at_gather = conversions
