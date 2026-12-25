import json
import random
import types

import pytest

from modules.misc import settingsManager
from modules.misc.settings_defaults import DEFAULT_FIELDS
from modules.reports import pattern_trips

ENTRY = {"shape": "skillet", "size": "m", "width": 1, "mins": 10, "return": "walk",
         "pattern_candidates": ["e_lol"], "pattern_compare": "auto",
         "pattern_presets": {"e_lol": {"shape": "e_lol", "size": "s", "width": 3, "turn": "left", "mins": 2, "return": "reset"}}}
E_LOL = pattern_trips.with_pattern(ENTRY, "e_lol")


@pytest.fixture(autouse=True)
def tripsFile(tmp_path, monkeypatch):
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    return tmp_path / pattern_trips.FILENAME


def rng(share, pick=0):
    return types.SimpleNamespace(random=lambda: share, choice=lambda options: options[pick])


def test_off_by_default_and_added_to_old_profiles():
    assert all(field["pattern_compare"] == "off" and field["pattern_candidates"] == [] for field in DEFAULT_FIELDS.values())
    assert DEFAULT_FIELDS["rose"]["pattern_candidates"] is not DEFAULT_FIELDS["pepper"]["pattern_candidates"]
    old = {key: value for key, value in DEFAULT_FIELDS["rose"].items() if not key.startswith("pattern_c")}
    old["width"] = 7
    upgraded = settingsManager.normalizeFieldSettings("rose", old, DEFAULT_FIELDS)
    assert (upgraded["pattern_compare"], upgraded["pattern_candidates"], upgraded["width"]) == ("off", [], 7)


def test_switching_patterns_keeps_the_comparison():
    saved = settingsManager._applyFieldPatternPresets(ENTRY, {**ENTRY, "shape": "e_lol"})
    assert saved["shape"] == "e_lol" and saved["size"] == "s"
    assert saved["pattern_compare"] == "auto" and saved["pattern_candidates"] == ["e_lol"]
    assert all("pattern_compare" not in preset for preset in saved["pattern_presets"].values())


def test_another_pattern_keeps_the_gathers_own_limits():
    assert (E_LOL["shape"], E_LOL["size"], E_LOL["width"], E_LOL["turn"]) == ("e_lol", "s", 3, "left")
    assert (E_LOL["mins"], E_LOL["return"]) == (10, "walk")
    assert pattern_trips.with_pattern(ENTRY, "lines")["size"] == "m"


def test_results_use_the_middle_trip_and_rank_by_honey_per_minute():
    for honey in (100, 110, 5000):
        pattern_trips.record("pine_tree", ENTRY, honey, 60)
    pattern_trips.record("pine tree", E_LOL, 400, 120)
    pattern_trips.record("rose", E_LOL, 900, 60)
    rows = pattern_trips.results("pine tree")
    assert [(row["pattern"], row["honey_per_minute"], row["trips"]) for row in rows] == [("e_lol", 200, 1), ("skillet", 110, 3)]
    pattern_trips.clear("pine tree")
    assert pattern_trips.results("pine tree") == [] and len(pattern_trips.results("rose")) == 1


def test_every_pattern_gets_its_trials_then_the_best_is_used():
    tries, used = {}, []
    for _ in range(6):
        chosen = pattern_trips.choose("rose", ENTRY, tries, rng=rng(1))
        used.append(chosen["shape"])
        pattern_trips.record("rose", chosen, 300 if chosen["shape"] == "e_lol" else 100, 60)
    assert used == ["skillet", "e_lol"] * 3
    assert pattern_trips.choose("rose", ENTRY, tries, rng=rng(1))["shape"] == "e_lol"
    assert pattern_trips.choose("rose", ENTRY, tries, rng=rng(0))["shape"] == "skillet"


def test_a_pattern_whose_trips_never_count_is_passed_over():
    tries = {}
    for _ in range(30):
        chosen = pattern_trips.choose("rose", ENTRY, tries, rng=random.Random(1))
        if chosen["shape"] == "skillet":
            pattern_trips.record("rose", chosen, 100, 60)
    assert tries[("rose", ("e_lol", "s", "3"))] == pattern_trips.MAX_TRIES
    assert pattern_trips.choose("rose", ENTRY, tries, rng=rng(0))["shape"] == "skillet"


def test_nothing_ever_counts_uses_the_entrys_pattern():
    tries = {}
    for _ in range(20):
        chosen = pattern_trips.choose("rose", ENTRY, tries)
    assert chosen is ENTRY


def test_unsupported_and_missing_candidates():
    assert pattern_trips.choose("rose", ENTRY, {}, lambda pattern: pattern == "skillet") is ENTRY
    assert pattern_trips.choose("rose", {"shape": "skillet"}, {})["shape"] == "skillet"


def test_damaged_file_starts_over_and_newer_file_is_kept(tripsFile):
    tripsFile.write_text("{")
    pattern_trips.record("rose", ENTRY, 100, 60)
    assert len(pattern_trips.results("rose")) == 1
    newer = json.dumps({"version": 99, "trips": []})
    tripsFile.write_text(newer)
    with pytest.raises(ValueError):
        pattern_trips.record("rose", ENTRY, 100, 60)
    assert tripsFile.read_text() == newer


def test_the_file_stays_small(tripsFile, monkeypatch):
    monkeypatch.setattr(pattern_trips, "MAX_TRIPS", 5)
    for honey in range(1, 9):
        pattern_trips.record("rose", ENTRY, honey, 60)
    assert [trip["honey"] for trip in json.loads(tripsFile.read_text())["trips"]] == [4, 5, 6, 7, 8]


class Macro:
    """The parts of the macro one gather needs."""

    def __init__(self, monkeypatch, bag=0, honey=(1000, 1600), pattern=None, converts=True):
        pytest.importorskip("mss")
        pytest.importorskip("pyautogui")
        import modules.macro.gather as gather
        self.clock = 1000.0
        monkeypatch.setattr(gather, "time", types.SimpleNamespace(time=lambda: self.clock, sleep=lambda _s: None))
        monkeypatch.setattr(gather, "paused_seconds", lambda: self.paused)
        self.compare = lambda settings: gather.GatherMixin.gatherForComparison(self, "pine_tree", settings)
        self.paused, self.location, self.lastConvertTime, self.patternTries = 0.0, "spawn", 0, {}
        self.setdat, self.logger = {}, types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
        self.getBackpack = lambda: bag
        reads = iter(honey)
        self.getSettledHoney = lambda agreedOnly=False: next(reads)
        self.ran, self.pattern, self.converts = None, pattern, converts

    def gather(self, field, settings):
        self.ran = settings
        self.clock += 180
        self.paused += 60
        self.finishedPattern = self.pattern or settings["shape"]
        if self.converts:
            self.lastConvertTime = self.clock


def test_a_clean_trip_is_recorded_without_its_paused_time(monkeypatch):
    macro = Macro(monkeypatch)
    macro.compare({**ENTRY, "pattern_compare": "record"})
    assert macro.ran["shape"] == "skillet" and macro.ran["pattern_compare"] == "off"
    assert pattern_trips.results("pine tree")[0]["honey_per_minute"] == 300


@pytest.mark.parametrize("problem", [
    {"bag": 40}, {"honey": (0, 1600)}, {"honey": (1000, 0)}, {"honey": (1000, 900)}, {"pattern": "e_lol"}, {"converts": False}])
def test_other_trips_do_not_count(monkeypatch, problem):
    Macro(monkeypatch, **problem).compare({**ENTRY, "pattern_compare": "record"})
    assert pattern_trips.results("pine tree") == []


def test_only_plain_gather_list_entries_are_compared(monkeypatch):
    pytest.importorskip("mss")
    pytest.importorskip("pyautogui")
    import modules.macro.gather as gather

    class NotCompared(Exception):
        pass

    def stop():
        raise NotCompared

    macro = types.SimpleNamespace(setdat={}, gatherForComparison=lambda field, settings: "compared",
                                  robloxWindow=types.SimpleNamespace(), closeQuestMenu=stop)
    run = lambda settings, *args: gather.GatherMixin.gather(macro, "rose", settings, *args)
    assert run(ENTRY) == "compared"
    for args in (({},), ({**ENTRY, "pattern_compare": "off"},), ({**ENTRY, "infinite_gather": True},), (ENTRY, {"quest": 1})):
        with pytest.raises(NotCompared):
            run(*args)
    macro.setdat["macro_mode"] = "alt"
    with pytest.raises(NotCompared):
        run(ENTRY)
