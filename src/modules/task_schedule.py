"""Run rules for the task queue: phases, groups, limits, time windows and failure backoff.

The profile setting task_schedule holds
    {"tasks": {task_id: {rule: value, "group": key, "phase": phase}},
     "groups": {key: {"label": str, "phase": phase, "defaults": {rule: value}}},
     "max_retries": int}
A rule left unset (or 0 / "" / False) on a task falls back to its group's default, and an
unset rule means no limit. Nothing here touches the game, so it can be checked with a fake clock.
"""

import time

PHASES = ("priority", "auto", "before_gather")

RULE_DEFAULTS = {
    "cooldown": 0,            # seconds after a run before the task can run again
    "immediate": 0,           # > 0 runs ahead of every phase, highest first, and is rechecked after each task
    "max_retries": 0,         # failed attempts before waiting a full cooldown; 0 uses the global value
    "failure_backoff": 0,     # seconds added per consecutive failure
    "window_start": "",       # HH:MM local time; start later than end spans midnight
    "window_end": "",
    "max_per_hour": 0,
    "max_per_session": 0,
    "collection_offset": 0,   # minutes added to a collectible's cooldown; negative runs early
    "require_converting": False,
    "min_bag_percent": 0,
}

# Quests, planters and the tasks checked after every task are placed by the macro itself.
FIXED_TASKS = ("planters", "stinger_hunt", "mondo_buff", "auto_field_boost")


def schedulable(task_id):
    return not task_id.startswith("quest_") and task_id not in FIXED_TASKS


def has_phase(task_id):
    """Gathers are the pollen trips the phases are arranged around, so they keep their place."""
    return schedulable(task_id) and not task_id.startswith(("gather_", "badge_"))


def _number(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if number == number else default


def _normalize_rule(name, value):
    default = RULE_DEFAULTS[name]
    if isinstance(default, bool):
        return bool(value)
    if isinstance(default, str):
        return str(value or "").strip()
    number = _number(value)
    if name != "collection_offset":
        number = max(0.0, number)
    if name == "min_bag_percent":
        number = min(100.0, number)
    return number


def _schedule(settings):
    schedule = settings.get("task_schedule") if isinstance(settings, dict) else None
    return schedule if isinstance(schedule, dict) else {}


def _entry(table, key):
    value = table.get(key) if isinstance(table, dict) else None
    return value if isinstance(value, dict) else {}


def task_group(settings, task_id):
    schedule = _schedule(settings)
    key = _entry(schedule.get("tasks"), task_id).get("group") or ""
    return key if key and _entry(schedule.get("groups"), key) else ""


def task_rules(settings, task_id):
    """The task's rules with its group's defaults filled in."""
    schedule = _schedule(settings)
    own = _entry(schedule.get("tasks"), task_id)
    group = task_group(settings, task_id)
    defaults = _entry(_entry(schedule.get("groups"), group), "defaults") if group else {}
    rules = {}
    for name in RULE_DEFAULTS:
        value = _normalize_rule(name, own.get(name, RULE_DEFAULTS[name]))
        if not value and value is not True:
            value = _normalize_rule(name, defaults.get(name, RULE_DEFAULTS[name]))
        rules[name] = value
    if not schedulable(task_id):
        rules = {name: _normalize_rule(name, RULE_DEFAULTS[name]) for name in RULE_DEFAULTS}
    return rules


def task_phase(settings, task_id):
    if not has_phase(task_id):
        return "auto"
    schedule = _schedule(settings)
    group = task_group(settings, task_id)
    phase = _entry(schedule.get("groups"), group).get("phase") if group else _entry(schedule.get("tasks"), task_id).get("phase")
    return phase if phase in PHASES else "auto"


def global_max_retries(settings):
    return max(0, int(_number(_schedule(settings).get("max_retries"))))


def order_tasks(settings, order):
    """Immediate tasks first, then Priority, then the queue with Pre-Gather tasks moved in front of the first gather.

    Each part keeps the queue's own order, so a profile with no rules runs exactly as listed.
    """
    rules = {task: task_rules(settings, task) for task in order}
    immediate = sorted((task for task in order if rules[task]["immediate"] > 0),
                       key=lambda task: -rules[task]["immediate"])
    rest = [task for task in order if task not in immediate]
    phases = {task: task_phase(settings, task) for task in rest}
    out = immediate + [task for task in rest if phases[task] == "priority"]
    before_gather = [task for task in rest if phases[task] == "before_gather"]
    for task in rest:
        if phases[task] != "auto":
            continue
        if before_gather and task.startswith(("gather_", "badge_")):
            out += before_gather
            before_gather = []
        out.append(task)
    return out + before_gather


def parse_clock(text):
    """Minutes after midnight for an HH:MM string, or None if it isn't one."""
    try:
        hours, minutes = str(text).strip().split(":")
        hours, minutes = int(hours), int(minutes)
    except (TypeError, ValueError):
        return None
    if 0 <= hours <= 23 and 0 <= minutes <= 59:
        return hours * 60 + minutes
    return None


def in_window(start, end, minute_of_day):
    """An unset or unreadable edge leaves that side open. Start later than end spans midnight."""
    start, end = parse_clock(start), parse_clock(end)
    if start is None and end is None:
        return True
    if start is None:
        return minute_of_day <= end
    if end is None:
        return minute_of_day >= start
    if start <= end:
        return start <= minute_of_day <= end
    return minute_of_day >= start or minute_of_day <= end


class TaskScheduleState:
    """Run counts and failure backoff for one macro session.

    clock returns epoch seconds; local_minute returns minutes after local midnight.
    """

    def __init__(self, clock=time.time, local_minute=None):
        self.clock = clock
        self.local_minute = local_minute or (lambda: time.localtime(self.clock()).tm_hour * 60
                                             + time.localtime(self.clock()).tm_min)
        self.session_runs = {}
        self.recent_runs = {}
        self.failures = {}
        self.backoff_until = {}
        self.group_ran_this_cycle = set()

    def new_cycle(self):
        self.group_ran_this_cycle.clear()

    def blocked(self, settings, task_id, last_run=None, converted=True, backpack=None):
        """Why the task can't run now, or None. last_run and backpack are callables so the
        timing file and screen are only read when the rule that needs them is set."""
        rules = task_rules(settings, task_id)
        now = self.clock()
        if not in_window(rules["window_start"], rules["window_end"], self.local_minute()):
            return "outside its time window"
        if rules["max_per_session"] and self.session_runs.get(task_id, 0) >= rules["max_per_session"]:
            return "session limit reached"
        if rules["max_per_hour"] and sum(1 for at in self.recent_runs.get(task_id, []) if now - at < 3600) >= rules["max_per_hour"]:
            return "hourly limit reached"
        if now < self.backoff_until.get(task_id, 0):
            return "backing off after a failure"
        if rules["cooldown"] and last_run is not None and now - last_run() < rules["cooldown"]:
            return "on its extra cooldown"
        group = task_group(settings, task_id)
        if group and task_phase(settings, task_id) == "before_gather" and group in self.group_ran_this_cycle:
            return "another task in its group ran this cycle"
        if rules["require_converting"] and not converted:
            return "waiting for a convert"
        if rules["min_bag_percent"] and backpack is not None and backpack() < rules["min_bag_percent"]:
            return "backpack below its minimum"
        return None

    def record_run(self, settings, task_id):
        now = self.clock()
        self.session_runs[task_id] = self.session_runs.get(task_id, 0) + 1
        self.recent_runs[task_id] = [at for at in self.recent_runs.get(task_id, []) if now - at < 3600] + [now]
        group = task_group(settings, task_id)
        if group and task_phase(settings, task_id) == "before_gather":
            self.group_ran_this_cycle.add(group)

    def record_result(self, settings, task_id, succeeded):
        """Returns True when the task used up its retries and should wait for its next cooldown."""
        if succeeded:
            self.failures.pop(task_id, None)
            self.backoff_until.pop(task_id, None)
            return False
        rules = task_rules(settings, task_id)
        count = self.failures.get(task_id, 0) + 1
        limit = int(rules["max_retries"]) or global_max_retries(settings)
        if limit and count > limit:
            self.failures.pop(task_id, None)
            self.backoff_until.pop(task_id, None)
            return True
        self.failures[task_id] = count
        if rules["failure_backoff"]:
            self.backoff_until[task_id] = self.clock() + rules["failure_backoff"] * count
        return False
