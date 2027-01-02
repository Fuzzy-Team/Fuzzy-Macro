import ast
import json
import random
import shutil
import subprocess
import types
from pathlib import Path
from unittest import mock

import pytest

from modules.misc import settingsManager
from modules.misc.settings_defaults import PATTERN_SCRIPTS
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS
from modules.reports import pattern_trips

ENTRY = {"shape": "skillet", "size": "m", "width": 1, "mins": 10, "return": "walk",
         "pattern_presets": {"e_lol": {"shape": "e_lol", "size": "s", "width": 3, "turn": "left", "mins": 2, "return": "reset"}}}
OTHERS = ["e_lol"]
E_LOL = pattern_trips.with_pattern(ENTRY, "e_lol")


@pytest.fixture(autouse=True)
def tripsFile(tmp_path, monkeypatch):
    monkeypatch.setattr(settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    patterns = tmp_path / "patterns"
    patterns.mkdir()
    for name in ("skillet", "e_lol"):
        (patterns / f"{name}.py").write_text("pass")
    monkeypatch.setattr(settingsManager, "getPatternsDir", lambda: str(patterns))
    return tmp_path / pattern_trips.FILENAME


def rng(share, pick=0):
    return types.SimpleNamespace(random=lambda: share, choice=lambda options: options[pick])


def test_off_by_default():
    assert DEFAULT_GENERAL_SETTINGS["compare_patterns"] is False
    assert (DEFAULT_GENERAL_SETTINGS["compare_patterns_mode"], DEFAULT_GENERAL_SETTINGS["compare_patterns_candidates"]) == ("record", [])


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
        chosen = pattern_trips.choose("rose", ENTRY, OTHERS, tries, rng=rng(1))
        used.append(chosen["shape"])
        pattern_trips.record("rose", chosen, 300 if chosen["shape"] == "e_lol" else 100, 60)
    assert used == ["skillet", "e_lol"] * 3
    assert pattern_trips.choose("rose", ENTRY, OTHERS, tries, rng=rng(1))["shape"] == "e_lol"
    assert pattern_trips.choose("rose", ENTRY, OTHERS, tries, rng=rng(0))["shape"] == "skillet"


def test_a_pattern_whose_trips_never_count_is_passed_over():
    tries = {}
    for _ in range(30):
        chosen = pattern_trips.choose("rose", ENTRY, OTHERS, tries, rng=random.Random(1))
        if chosen["shape"] == "skillet":
            pattern_trips.record("rose", chosen, 100, 60)
    assert tries[("rose", ("e_lol", "s", "3"))] == pattern_trips.MAX_TRIES
    assert pattern_trips.choose("rose", ENTRY, OTHERS, tries, rng=rng(0))["shape"] == "skillet"


def test_nothing_ever_counts_uses_the_entrys_pattern():
    tries = {}
    for _ in range(20):
        chosen = pattern_trips.choose("rose", ENTRY, OTHERS, tries)
    assert chosen is ENTRY


def test_unsupported_and_missing_candidates():
    assert pattern_trips.choose("rose", ENTRY, OTHERS, {}, lambda pattern: pattern == "skillet") is ENTRY
    assert pattern_trips.choose("rose", {"shape": "skillet"}, [], {})["shape"] == "skillet"


def test_unconverted_and_deleted_patterns_do_not_get_trials():
    patterns = Path(settingsManager.getPatternsDir())
    (patterns / "unconverted.ahk").write_text("Send w")
    tries = {}
    assert pattern_trips.choose("rose", ENTRY, ["unconverted", "deleted"], tries) is ENTRY
    assert tries == {}


def test_a_pattern_that_runs_another_patterns_file_gets_trials(monkeypatch):
    monkeypatch.setitem(PATTERN_SCRIPTS, "renamed", "red_ai_gather")
    patterns = Path(settingsManager.getPatternsDir())
    for pattern, script in PATTERN_SCRIPTS.items():
        (patterns / f"{script}.py").write_text("pass")
        pattern_trips.record("rose", ENTRY, 100, 60)
        assert pattern_trips.choose("rose", ENTRY, [pattern], {})["shape"] == pattern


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

    def __init__(self, monkeypatch, bag=0, honey=(1000, 1600), pattern=None, converts=True, mode="record", landingFails=False, resets=None):
        pytest.importorskip("mss")
        pytest.importorskip("pyautogui")
        import modules.macro.gather as gather
        self.clock = 1000.0
        monkeypatch.setattr(gather, "time", types.SimpleNamespace(time=lambda: self.clock, sleep=lambda _s: None))
        monkeypatch.setattr(gather, "paused_seconds", lambda: self.paused)
        self.compare = lambda settings: gather.GatherMixin.gatherForComparison(self, "pine_tree", settings, {"compare_patterns_mode": mode, "compare_patterns_candidates": OTHERS})
        self.paused, self.location, self.lastConvertTime, self.patternTries = 0.0, "spawn", 0, {}
        self.setdat, self.logger = {}, types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
        self.getBackpack = lambda: bag
        reads = iter(honey)
        self.getAgreedHoney = lambda: next(reads)
        self.ran, self.pattern, self.converts, self.landingFails, self.resets = None, pattern, converts, landingFails, resets
        self.lastResetTime = 0

    def gather(self, field, settings):
        self.ran = settings
        self.clock += 30
        if self.landingFails:
            self.lastConvertTime = self.clock  # resets and converts, then goes back to the field
        self.clock += 130
        self.paused += 60
        self.finishedPattern, self.finishedAt = self.pattern or settings["shape"], self.clock
        if self.resets == "before converting":
            self.clock += 10
            self.lastResetTime = self.clock
        self.clock = self.finishedAt + 20
        if self.converts:
            self.lastConvertTime = self.clock
        if self.resets == "after converting":
            self.lastResetTime = self.clock + 1


def test_a_clean_trip_is_recorded_without_its_paused_time(monkeypatch):
    macro = Macro(monkeypatch)
    macro.compare(ENTRY)
    assert macro.ran["shape"] == "skillet"
    assert pattern_trips.results("pine tree")[0]["honey_per_minute"] == 300


def test_a_color_ai_outside_its_fields_is_recorded_as_mixed_ai(monkeypatch):
    macro = Macro(monkeypatch)
    macro.pattern = "fuzzy_ai_gather"
    macro.compare({**ENTRY, "shape": "red_ai_gather"})
    assert pattern_trips.results("pine tree")[0]["pattern"] == "fuzzy_ai_gather"


def test_a_save_failure_reaches_the_app_log(monkeypatch):
    macro = Macro(monkeypatch)
    messages = []
    macro.logger.webhook = lambda *args, **kwargs: messages.append(args)

    def refuse(*args):
        raise PermissionError("trip storage is read-only")

    monkeypatch.setattr(pattern_trips, "record", refuse)
    macro.compare(ENTRY)
    assert messages == [("Compare Patterns", "Could not save this trip: trip storage is read-only", "orange")]


def test_a_broken_custom_e_lol_does_not_complete_as_its_own_fallback(tmp_path):
    from modules.gather_session import GatherPatternRunner
    patterns = tmp_path / "settings" / "patterns"
    patterns.mkdir(parents=True)
    (patterns / "e_lol.py").write_text('raise RuntimeError("broken custom e_lol")')
    runner = GatherPatternRunner(tmp_path, "e_lol", lambda *args: pytest.fail("unexpected fallback"))
    with pytest.raises(RuntimeError, match="broken custom e_lol"):
        runner.run_cycle({})
    assert not runner._fallback_active


def test_results_read_errors_are_returned_to_the_page(monkeypatch):
    tree = ast.parse((Path(__file__).parents[1] / "src/gui.py").read_text())
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "getPatternResults")
    function.decorator_list = []

    def refuse(field):
        raise PermissionError("trip storage is unreadable")

    monkeypatch.setattr(pattern_trips, "results", refuse)
    env = {"pattern_trips": pattern_trips}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "gui", "exec"), env)
    with pytest.raises(PermissionError, match="trip storage is unreadable"):
        env["getPatternResults"]("rose")


@pytest.mark.parametrize("problem", [
    {"bag": 40}, {"bag": 5}, {"honey": (None, 1600)}, {"honey": (1000, None)}, {"honey": (1000, 0)}, {"honey": (1000, 900)}, {"pattern": "e_lol"}, {"converts": False},
    {"converts": False, "landingFails": True},
    {"resets": "before converting"}])  # the walk home missed the hive, so the pollen is gone
def test_other_trips_do_not_count(monkeypatch, problem):
    Macro(monkeypatch, **problem).compare(ENTRY)
    assert pattern_trips.results("pine tree") == []


def test_a_reset_is_timed(monkeypatch):
    pytest.importorskip("mss")
    pytest.importorskip("pyautogui")
    from modules.macro import hive
    clock = [100.0]

    class Respawned(Exception):
        pass

    def sleep(seconds):
        clock[0] += seconds
    monkeypatch.setattr(hive, "time", types.SimpleNamespace(time=lambda: clock[0], sleep=sleep))
    monkeypatch.setattr(hive, "locateImageOnScreen", lambda *args, **kwargs: None)
    monkeypatch.setattr(hive, "is_stopped", lambda: False)
    macro = mock.MagicMock(lastResetTime=0, robloxWindow=types.SimpleNamespace(
        mx=0, my=0, mw=1440, mh=900, multi=1, setRobloxWindowBounds=lambda: None))
    macro.spinToFaceHive.side_effect = Respawned
    with pytest.raises(Respawned):
        hive.HiveMixin.reset(macro)
    assert macro.lastResetTime == clock[0] > 100


def test_a_reset_after_converting_does_not_matter(monkeypatch):
    """Whirligig returns reset once the pollen is honey."""
    Macro(monkeypatch, resets="after converting").compare(ENTRY)
    assert pattern_trips.results("pine tree")[0]["honey_per_minute"] == 300


def test_a_trip_that_starts_with_no_honey_counts(monkeypatch):
    Macro(monkeypatch, honey=(0, 600)).compare(ENTRY)
    assert pattern_trips.results("pine tree")[0]["honey_per_minute"] == 300


@pytest.mark.parametrize("reads, honey", [
    ([0, 0], 0), ([None, 0, 0], 0), ([0, None, 0, None], None), ([700, 700], 700), ([70, 700, 700], 700), ([1, 20, 300, 4000], None)])
def test_honey_of_zero_is_told_apart_from_an_unreadable_one(reads, honey):
    pytest.importorskip("mss")
    from modules.macro.reports import ReportMixin
    reads = iter(reads)
    assert ReportMixin.getAgreedHoney(types.SimpleNamespace(readHoney=lambda: next(reads))) == honey


@pytest.mark.parametrize("texts, honey", [(("Honey 0", ""), 0), (("", "Honey 0"), 0), (("", ""), None), (("", "1,200"), 1200)])
def test_a_displayed_zero_is_read(monkeypatch, texts, honey):
    pytest.importorskip("mss")
    from PIL import Image
    from modules.macro import reports
    monkeypatch.setattr(reports, "mssScreenshot", lambda *args: Image.new("RGB", (245, 36)))
    monkeypatch.setattr(reports.ocr, "ocrFunc", lambda image: [[((0, 0), (80, 0), (80, 20), (0, 20)), (texts[image.height > 36], 1)]])
    host = reports.ReportMixin()
    host.robloxWindow = types.SimpleNamespace(mx=0, my=0, mw=1920, yOffset=21)
    assert host.readHoney() == honey
    assert host.getHoney() == (honey or 0)


@pytest.mark.parametrize("ending, counted", [("limit", True), ("balloon", False), ("wreath", False)])
def test_only_a_gather_that_ran_to_its_own_limit_counts(monkeypatch, ending, counted):
    """Runs the real end of gather(): the check that ends it and what it hands to the comparison."""
    pytest.importorskip("mss")
    pytest.importorskip("pyautogui")
    import modules.macro.gather as gather
    from modules.macro.hive import HiveMixin
    tree = ast.parse(Path(gather.__file__).read_text(encoding="utf-8"))
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "gather")
    ifs = [node for node in ast.walk(function) if isinstance(node, ast.If)]
    checks = next(node for node in ifs if "isBalloonEveryDue" in ast.unparse(node.test))
    ended = next(node for node in ifs if ast.unparse(node.test) == "keepGathering")
    function.args = ast.parse("def f(self): pass").body[0].args
    function.body = [ast.parse(f"{name} = False").body[0] for name in ("endedForBalloon", "honeyWreathPending", "honeyWreathWaitLogged", "readyQuestMobs")]
    once = ast.parse("for _ in range(1): pass").body[0] #the checks leave gather's loop with break
    once.body = [checks]
    function.body += [ast.parse("keepGathering = True").body[0], once, ended]

    class Host(HiveMixin):
        died, finishedPattern = False, None
        setdat = {"convert_balloon": "every", "convert_balloon_every": 30}
        logger = types.SimpleNamespace(webhook=lambda *args, **kwargs: None)
        hasRespawned = staticmethod(lambda name, cooldown: ending == "balloon" and (name, cooldown) == ("convert_balloon", 1800))
        getBackpack = staticmethod(lambda: 100)

    env = {**vars(gather), "isSproutGather": False, "infiniteGather": False, "stopWhen": None, "isHiveHubField": False,
           "getGatherTime": lambda: 60 if ending == "balloon" else 601, "maxGatherTime": 600, "gatherTime": "", "returnType": "walk",
           "honeyWreathReturnEnabled": ending == "wreath", "fieldSetting": {"backpack": 95}, "isHoneyWreathReady": lambda: True, "isHoneyWreathBackpackReady": lambda bag: True,
           "isBagAtLimit": lambda: True,
           "stopGather": lambda: None, "patternRunner": types.SimpleNamespace(active_pattern="skillet")}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])), "gather", "exec"), env)
    host = Host.__new__(Host)
    env["gather"](host)
    assert host.finishedPattern == ("skillet" if counted else None)


def test_a_file_that_cannot_be_opened_is_not_replaced(tripsFile, monkeypatch):
    pattern_trips.record("rose", ENTRY, 100, 60)
    before = tripsFile.read_text()

    def refuse(path):
        raise PermissionError(path)

    monkeypatch.setattr(pattern_trips, "readFile", refuse)
    with pytest.raises(PermissionError):
        pattern_trips.record("rose", ENTRY, 200, 60)
    assert tripsFile.read_text() == before


def test_pick_the_best_uses_the_tools_patterns(monkeypatch):
    pattern_trips.record("pine tree", ENTRY, 100, 60)
    macro = Macro(monkeypatch, mode="auto")
    macro.compare(ENTRY)
    assert macro.ran["shape"] == "e_lol"


def test_the_tool_only_affects_gather_list_entries_and_can_be_switched_mid_run(monkeypatch):
    pytest.importorskip("mss")
    pytest.importorskip("pyautogui")
    import modules.macro.gather as gather

    class NotCompared(Exception):
        pass

    def stop():
        raise NotCompared

    compared = []
    tool = {"compare_patterns": True}
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: dict(tool))
    macro = types.SimpleNamespace(setdat={}, fieldSettings={"rose": {}}, gatherForComparison=lambda field, settings, tool: compared.append(field),
                                  robloxWindow=types.SimpleNamespace(), closeQuestMenu=stop)
    run = lambda settings, listed=True: gather.GatherMixin.gather(macro, "rose", settings, fromGatherList=listed)
    run(ENTRY)
    assert compared == ["rose"]
    for args in ((ENTRY, False), ({**ENTRY, "infinite_gather": True},),
                 ({**ENTRY, "plant_sprout": True},), ({**ENTRY, "return": "reset"},)):
        with pytest.raises(NotCompared):
            run(*args)
    tool["compare_patterns"] = False
    with pytest.raises(NotCompared):
        run(ENTRY)
    tool["compare_patterns"] = True
    run(ENTRY)
    assert compared == ["rose", "rose"]
    macro.fieldSettings["rose"] = {"plant_sprout": True}
    with pytest.raises(NotCompared):
        run(ENTRY)
    macro.fieldSettings["rose"] = {}
    macro.setdat["macro_mode"] = "alt"
    with pytest.raises(NotCompared):
        run(ENTRY)


# Loads each profile's settings with the page's real loadInputs, then reports whether Patterns to Try is shown.
PAGE = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const part = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const builder = require("fs").readFileSync(process.argv[1].replace("script.js", "ui-builder.js"), "utf8");
const group = { dataset: { when: '{"compare_patterns_mode":"auto"}' } };
const elements = {
  compare_patterns_mode: { tagName: "SELECT", value: "" },
  compare_patterns_candidates: { tagName: "SELECT", value: "" },
};
globalThis.document = { getElementById: (id) => elements[id] || null, querySelectorAll: (selector) => selector === ".sub-settings" ? [group] : [],
  addEventListener: () => {} };
for (const name of ["updateHiveSlotFields", "updateQuestCards", "updatePlanterPage", "updateBoostHotbarIcons", "syncMemoryMatchBoardRewardTiles", "showBeesmasStatus",
  "loadCustomColors"]) globalThis[name] = () => {};
eval(part("function getInputValueFromElement", "async function loadSettings")
  + part("function loadInputs", "// With Always Rejoin off")
  + builder.slice(builder.indexOf("function settingMatches"), builder.indexOf("//id: id of input element"))
  + `console.log(JSON.stringify(process.argv.slice(2).map((mode) => {
       loadInputs({ compare_patterns_mode: mode });
       return group.hidden;
     })));`);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_switching_profiles_shows_patterns_to_try_only_for_pick_the_best():
    script = Path(__file__).parents[1] / "src/webapp/scripts/script.js"
    run = subprocess.run(["node", "-e", PAGE, str(script), "record", "auto", "record"], capture_output=True, text=True, check=True)
    assert json.loads(run.stdout) == [True, False, True]


RESULTS_PAGE = r"""
const fs = require("fs");
const assert = require("assert");
const root = process.argv[1];
const source = fs.readFileSync(root + "/scripts/tabs/tools.js", "utf8");
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.text = ""; }
  appendChild(child) { this.children.push(child); return child; }
  replaceChildren(...children) { this.children = children; this.text = ""; }
  set textContent(value) { this.text = String(value); this.children = []; }
  get textContent() { return this.text + this.children.map(child => child.textContent).join(""); }
  set innerHTML(value) { throw new Error("results must not be parsed as HTML"); }
  createTHead() { return this.appendChild(new Element("thead")); }
  createTBody() { return this.appendChild(new Element("tbody")); }
  insertRow() { return this.appendChild(new Element("tr")); }
  insertCell() { return this.appendChild(new Element("td")); }
}
const box = new Element("div");
globalThis.document = { getElementById: () => box, createElement: tag => new Element(tag) };
globalThis.getInputValue = () => "dandelion";
globalThis.loadAllSettings = async () => ({});
globalThis.setDropdownValue = () => {};
let choices;
globalThis.setDropdownData = (id, data) => { choices = data; };
globalThis.formatCompactHoney = value => String(value);
const malicious = '<img src=x onerror="globalThis.injected=true">';
const rows = [{pattern: "skillet", size: "m", width: 1, honey_per_minute: 300, minutes: malicious, trips: malicious}];
globalThis.eel = {
  getPatternResults: () => async () => rows,
  getPatterns: () => async () => [{value: "skillet", label: "Skillet", type: "py"},
    {value: "unconverted", label: "Unconverted", type: "ahk"}],
};
eval(source.slice(source.indexOf("let patternResultsKey"), source.indexOf("const FINDER_PAGE_SIZE")) + `
(async () => {
  await loadComparePatternChoices();
  assert.deepStrictEqual(choices.map(pattern => pattern.value), ["skillet"]);
  await refreshPatternResults();
  assert(box.textContent.includes(malicious));
  assert.strictEqual(box.children.length, 2);
  eel.getPatternResults = () => async () => { throw {errorText: "trip storage is unreadable"}; };
  await refreshPatternResults();
  assert.strictEqual(box.textContent, "Could not load the pattern results: trip storage is unreadable");
  eel.getPatternResults = () => async () => rows;
  await refreshPatternResults();
  assert.strictEqual(box.children.length, 2);
  console.log("ok");
})().catch(error => { console.error(error); process.exitCode = 1; });`);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_results_are_text_and_read_errors_recover_without_hiding_saved_rows():
    webapp = Path(__file__).parents[1] / "src/webapp"
    run = subprocess.run(["node", "-e", RESULTS_PAGE, str(webapp)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "ok"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_field_labels_save_plain_field_names():
    webapp = Path(__file__).parents[1] / "src/webapp"
    script = r"""
const fs = require("fs");
const assert = require("assert");
globalThis.navigator = { platform: "Mac" };
const builder = fs.readFileSync(process.argv[1] + "/scripts/ui-builder.js", "utf8");
const emojis = fs.readFileSync(process.argv[1] + "/scripts/emojis.js", "utf8");
eval(builder.slice(0, builder.indexOf("const saveGeneralTriggerFunction"))
  + builder.slice(builder.indexOf("function optionValueAndLabel"), builder.indexOf("//create option elements"))
  + emojis + `
    assert.deepStrictEqual(gatherFields.map(field => optionValueAndLabel(fieldLabel(field))[0]),
      gatherFields.map(field => field.replaceAll("_", " ")));
  `);
"""
    subprocess.run(["node", "-e", script, str(webapp)], capture_output=True, text=True, check=True)


@pytest.mark.parametrize("mode", ["normal", "field"])
def test_the_macro_loop_compares_gather_tab_fields(monkeypatch, tmp_path, mode):
    pytest.importorskip("mss")
    pytest.importorskip("pyautogui")
    from modules.macro.gather import GatherMixin
    from test_task_rules_loop import _run, _settings
    compared = []
    monkeypatch.setattr(settingsManager, "loadAllSettings", lambda: {"compare_patterns": True})
    _run(monkeypatch, tmp_path, _settings(["gather_rose"], macro_mode=mode), stubs={
        "gather": GatherMixin.gather,
        "gatherForComparison": lambda self, field, settings, tool: compared.append(field)})
    assert compared == ["rose"]
