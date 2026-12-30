"""tools/ai_gather_sim.py. A run replaces modules for its whole process, so every run here is in a new one."""
import json
import multiprocessing
import subprocess
import sys
import types
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import ai_gather_sim as sim  # noqa: E402


def _new_process():
    return ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))


@pytest.fixture(scope="module")
def run():
    with _new_process() as pool:
        yield lambda **options: pool.submit(sim.simulate, **options).result()


def _token(name, x, y):
    return sim.Token(name, x, y, 0.0, 1000.0)


def test_same_seed_gives_the_same_result(run):
    options = {"seed": 3, "seconds": 60, "miss": 0.2, "noise": 5.0}
    first = run(**options)
    assert first["collected"] > 0
    assert run(**options) == first


def test_a_token_next_to_the_player_is_collected(run):
    result = run(seed=0, seconds=10, tokens=[_token("Haste", 2.0, 0.0)])
    assert result["tokens"]["Haste"] == {"collected": 1, "spawned": 1}


def test_a_preferred_token_is_chosen_over_a_nearer_ignored_one(run):
    result = run(seed=0, seconds=10, tokens=[_token("Honey Token", 2.0, 0.0), _token("Focus", -3.0, 0.0)])
    assert result["tokens"]["Focus"]["collected"] == 1
    assert result["tokens"]["Honey Token"]["collected"] == 0


def _hive_hub_variables():
    game = sim._load()
    owner = sim.Owner(None, {"sprinkler_type": "saturator", "use_sprinkler_model_for_drift_compensation": True})
    owner.gatherStartTiles = None
    values = game.gather.GatherMixin.aiGatherPatternVariables(
        owner, "hive_hub", game.defaults.DEFAULT_FIELDS["hive hub"]["pattern_presets"][sim.PATTERN])
    names = ("sprinkler_spots", "field_drift_compensation", "field_dimensions", "field_center")
    return {name: values[f"pattern_{name}"] for name in names}


def test_in_the_hive_hub_it_walks_around_until_it_sees_a_token(run):
    """The Hive Hub blocks sprinklers. Waiting for one there kept the player within a third of a tile of the start."""
    with _new_process() as pool:
        hub = pool.submit(_hive_hub_variables).result()
    result = run(seed=0, seconds=60, tokens=[], overrides=hub)
    assert 2 < result["max_sprinkler_distance"] < 6
    assert result["mean_sprinkler_distance"] < 2.5  # it keeps coming back through the middle
    assert result["distance_walked"] > 100
    result = run(seed=0, seconds=20, tokens=[sim.Token("Token Link", 4.0, 4.0, 5.0, 1000.0)], overrides=hub)
    assert result["collected"] == 1


def test_a_crippled_rule_set_scores_worse(run):
    default = run(seed=1, seconds=60)
    blind = run(seed=1, seconds=60, overrides={"confidence_threshold": 0.99})
    assert blind["score"] < default["score"] / 2


def test_json_output_is_only_json():
    command = [sys.executable, sim.__file__, "--json", "--seeds", "1", "--seconds", "5"]
    output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    assert json.loads(output)


def test_the_player_stays_in_the_field():
    world = sim.World(3.0, 2.0, [], movespeed=29)
    for key in ("d", "w"):
        world.press(key)
    world.advance(10.0)
    assert (world.x, world.y) == (3.0, 2.0)
    assert world.at_edge > 8


def test_nothing_counts_after_the_deadline(run):
    world = sim.World(20.0, 20.0, [_token("Haste", 10.0, 0.0)], movespeed=29)
    world.deadline = 1.0
    world.press("d")
    world.advance(2.0)
    world.release("d")
    assert world.x > 14 and world.collected == []  # it walked over the token at 1.3 s
    assert world.walked == pytest.approx(29 / 4)
    # The pattern is still walking to this token when the gather's time is up.
    assert run(seed=0, seconds=0.5, tokens=[_token("Haste", 5.0, 0.0)])["collected"] == 0
    assert run(seed=0, seconds=10, tokens=[_token("Haste", 5.0, 0.0)])["collected"] == 1


@pytest.mark.parametrize("arguments", [
    ["--miss", "2"], ["--miss", "nan"], ["--spawn-rate", "-3"], ["--spawn-rate", "inf"], ["--noise", "nan"],
    ["--seconds", "inf"], ["--movespeed", "nan"], ["--jobs", "0"], ["--mix", "Haste=-1"], ["--mix", "Haste=0"],
    ["--mix", "Haste=many"], ["--set", "capture_backend=mss"],
    ["--set", "confidence_threshold=1e999"], ["--set", "confidence_threshold=-Infinity"], ["--set", "confidence_threshold=nan"],
    ["--set", "confidence_threshold=[1, 1e999]"], ["--versus", "confidence_threshold=1" + "0" * 400]])
def test_bad_options_are_refused(arguments):
    command = [sys.executable, sim.__file__, "--json", "--seeds", "1", "--seconds", "1", *arguments]
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 2 and done.stdout == "" and "error:" in done.stderr


def _run_with_input_spies():
    calls = []

    class Spy(types.ModuleType):
        PAUSE = 0

        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return lambda *args, **kwargs: calls.append((self.__name__, name, args))

    # Stand in for the real modules when something imported them, and the macro's keyboard, before the run.
    sys.path.insert(0, str(sim.SRC))
    import modules.misc
    for name in ("pyautogui", "pydirectinput", "modules.controls.mouse", "modules.misc.appManager"):
        sys.modules[name] = Spy(name)
    modules.misc.appManager = sys.modules["modules.misc.appManager"]
    import modules.controls.keyboard  # noqa: F401
    calls.clear()  # importing the keyboard early may set up input; the run itself must not
    result = sim.simulate(0, seconds=30)
    return calls, result["distance_walked"]


def test_no_real_input_is_sent():
    with _new_process() as pool:
        calls, walked = pool.submit(_run_with_input_spies).result()
    assert walked > 0  # keys were pressed, on the pretend keyboard
    assert calls == []


def _screenshot_file():
    from modules.screen import screenshot  # as macro modules import it; the real one measures the screen as it loads
    return getattr(screenshot, "__file__", None)


def _imported_names():
    game = sim._load()
    stub = sys.modules["modules.misc.appManager"]
    return game.keyboard.useSessionEventTap is stub.useSessionEventTap if sys.platform != "win32" else True, \
        stub.robloxInFront(), len(stub.getWindowSize("Roblox")), _screenshot_file()


def test_the_stubs_have_the_window_and_screen_helpers_macro_modules_import():
    with _new_process() as pool:
        assert pool.submit(_imported_names).result() == (True, True, 4, None)
