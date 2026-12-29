"""Mob loot is collected in the mob's own token order, or its drops and then Token Link."""

import threading
from types import SimpleNamespace

import pytest

from modules.macro import mobs
from modules.macro.game_data import MOB_LOOT_ALL_TOKENS, MOB_LOOT_TOKEN_PRIORITY
from modules.macro.mobs import MobMixin
from modules.misc import ai_gather_common as agc
from modules.misc.settings_defaults import DEFAULT_PROFILE_SETTINGS

REGULAR_MOBS = ("ladybug", "rhinobeetle", "scorpion", "mantis", "spider", "werewolf")


class Host(MobMixin):
    def __init__(self, **setdat):
        self.setdat = setdat
        self.fieldSettings = {}
        self.mobRunStatus = "looting"
        self.keyboard = SimpleNamespace(releaseMovement=lambda: None)
        self.seen = None

    def aiGatherPatternVariables(self, field, fieldSetting):
        self.seen = fieldSetting
        return {}


def pattern_setting(monkeypatch, tmp_path, mob, **setdat):
    """The field settings lootBySight hands Fuzzy AI Gather, with nothing run."""
    (tmp_path / "token_detection_standard.onnx").write_bytes(b"")
    monkeypatch.setattr(agc, "MODEL_DIR", tmp_path)
    runner = SimpleNamespace(warmup=lambda ns: None, finish=lambda ns: None, active_pattern="fallback")
    monkeypatch.setattr(mobs, "GatherPatternRunner", lambda *a, **k: runner)
    monkeypatch.setattr(mobs, "field_pattern_variables", lambda fieldSetting: {})
    monkeypatch.setattr(mobs, "patternEnvironment", SimpleNamespace(threading=threading))
    host = Host(**setdat)
    host._fuzzy_ai_gather_state = {}
    assert host.lootBySight("clover", mob) is False
    return host.seen


def test_defaults_are_each_mobs_drops_with_snowflakes_first_and_token_link_last():
    assert set(MOB_LOOT_TOKEN_PRIORITY) == set(REGULAR_MOBS)
    assert MOB_LOOT_TOKEN_PRIORITY["mantis"] == ["Snowflake", "Treat", "Pineapple", "Blueberry", "Honey Token", "Token Link"]
    assert MOB_LOOT_TOKEN_PRIORITY["ladybug"] == ["Gingerbread Bear", "Treat", "Strawberry", "Honey Token", "Token Link"]
    for order in MOB_LOOT_TOKEN_PRIORITY.values():
        assert order[-2:] == ["Honey Token", "Token Link"]


@pytest.mark.parametrize("mob", REGULAR_MOBS)
def test_empty_lists_mean_the_default_order(monkeypatch, tmp_path, mob):
    assert DEFAULT_PROFILE_SETTINGS[f"{mob}_loot_preferred_tokens"] == ""
    assert DEFAULT_PROFILE_SETTINGS[f"{mob}_loot_ignored_tokens"] == ""
    setting = pattern_setting(monkeypatch, tmp_path, mob, **DEFAULT_PROFILE_SETTINGS)
    default = MOB_LOOT_TOKEN_PRIORITY[mob]
    assert setting["fuzzy_ai_preferred_tokens"] == ",".join(default)
    ignored = set(setting["fuzzy_ai_ignored_tokens"].split(","))
    assert not ignored & set(default)
    assert ignored | set(default) >= set(MOB_LOOT_ALL_TOKENS)  # nothing else is walked to
    assert {"Haste", "Duped Treat", "Jelly Bean"} <= ignored


def test_a_saved_order_reaches_the_pattern_for_its_mob_only(monkeypatch, tmp_path):
    saved = {"spider_loot_preferred_tokens": "Haste,Snowflake", "spider_loot_ignored_tokens": "Treat"}
    setting = pattern_setting(monkeypatch, tmp_path, "spider", **saved)
    assert setting["fuzzy_ai_preferred_tokens"] == "Haste,Snowflake"
    assert setting["fuzzy_ai_ignored_tokens"] == MobMixin.LOOT_IGNORED_TOKENS + ",Treat"
    other = pattern_setting(monkeypatch, tmp_path, "mantis", **saved)
    assert other["fuzzy_ai_preferred_tokens"] == ",".join(MOB_LOOT_TOKEN_PRIORITY["mantis"])


def test_targets_and_mark_stations_stay_ignored():
    ignored = MobMixin.LOOT_IGNORED_TOKENS.split(",")
    assert "Unactivated Target" in ignored and "Honey Mark Station" in ignored
    assert not any(set(ignored) & set(order) for order in MOB_LOOT_TOKEN_PRIORITY.values())
    _, sent = Host(ladybug_loot_ignored_tokens="Treat").mobLootTokens("ladybug")
    assert set(ignored) <= set(sent.split(","))


def test_a_further_higher_token_beats_a_closer_lower_one_in_the_real_pattern(monkeypatch):
    from test_ai_gather_tracking import _load_fuzzy_pattern

    ns, _ = _load_fuzzy_pattern(monkeypatch)
    monkeypatch.setattr(agc, "relative_distance", lambda cx, cy, _h: (float(cx), float(cy)))
    monkeypatch.setattr(agc, "model_point_to_capture", lambda _rt, x, y: (x, y))
    ns["PREFERRED_TOKENS"] = agc.preferred_token_weights(",".join(MOB_LOOT_TOKEN_PRIORITY["mantis"]), {})
    ns["PREFERRED_TOKEN_RANKS"] = {name: rank for rank, name in enumerate(ns["PREFERRED_TOKENS"])}
    ns["width"], ns["FIELD_DRIFT_COMPENSATION"] = 5, False  # as lootBySight runs it
    ids = {name: number for number, name in ns["LABELS_TOKENS"].items()}
    runtime = {"current_x": 0.0, "current_y": 0.0, "movement_count": 0, "homography": None}

    def seen(name, x):
        return (x, 0.0, x, 0.0), ids[name], 0.9

    for near, far in (("Token Link", "Snowflake"), ("Token Link", "Treat"), ("Treat", "Snowflake")):
        assert ns["_find_best_token"](runtime, [seen(near, 0.5), seen(far, 3.0)])["name"] == far


@pytest.mark.parametrize("unchecked, walks", [(True, False), (False, True)])
def test_kill_mob_with_every_token_unchecked_skips_the_fixed_loot_walk(monkeypatch, tmp_path, unchecked, walks):
    (tmp_path / "token_detection_standard.onnx").write_bytes(b"")
    monkeypatch.setattr(agc, "MODEL_DIR", tmp_path)
    scans = []
    runner = SimpleNamespace(warmup=lambda ns: scans.append(1), finish=lambda ns: None, active_pattern="fallback")
    monkeypatch.setattr(mobs, "GatherPatternRunner", lambda *a, **k: runner)
    monkeypatch.setattr(mobs, "field_pattern_variables", lambda fieldSetting: {})
    monkeypatch.setattr(mobs, "patternEnvironment", SimpleNamespace(threading=threading))
    monkeypatch.setattr(mobs, "time", SimpleNamespace(time=lambda: 0.0, sleep=lambda seconds: None))
    monkeypatch.setattr(mobs, "is_stopped", lambda: False)
    monkeypatch.setattr(mobs.statistics, "record", lambda *a: None)
    host = Host(spider_loot_ignored_tokens="Treat,Token Link" if unchecked else "")
    host._fuzzy_ai_gather_state = {}
    walked, logged = [], []

    def walk(key, tiles):
        if any(message.startswith("Looting") for message in logged):  # not a dodge step of the fight
            walked.append(key)
            host.mobRunStatus = "done"

    def nothing(*a, **k):
        return None

    host.keyboard = SimpleNamespace(walk=walk, releaseMovement=nothing)
    host.logger = SimpleNamespace(webhook=lambda title, message, *a, **k: logged.append(message))
    host.hourlyReport = SimpleNamespace(addHourlyStat=nothing)
    for name in ("set_task_status", "clear_task_status", "waitForBees", "goToField", "setMobTimer", "runPath",
                 "mobRunLootingBackground"):
        setattr(host, name, nothing)
    host.travelToField = lambda *a: True
    host.checkPauseAndWait = lambda: False
    host.mobRunAttackingBackground = lambda mob: setattr(host, "mobRunStatus", "looting")

    host.killMob("spider", "spider")
    assert bool(walked) is walks
    assert bool(scans) is walks  # nothing to look for, so the model isn't started
    assert host.mobRunStatus == "done"
