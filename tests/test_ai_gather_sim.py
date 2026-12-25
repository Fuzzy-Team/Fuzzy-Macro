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


def _run_with_input_spies():
    calls = []

    class Spy(types.ModuleType):
        PAUSE = 0

        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return lambda *args, **kwargs: calls.append((self.__name__, name, args))

    # Stand in for real input libraries that something imported before the run.
    for name in ("pyautogui", "pydirectinput", "modules.controls.mouse"):
        sys.modules[name] = Spy(name)
    result = sim.simulate(0, seconds=30)
    return calls, result["distance_walked"]


def test_no_real_input_is_sent():
    with _new_process() as pool:
        calls, walked = pool.submit(_run_with_input_spies).result()
    assert walked > 0  # keys were pressed, on the pretend keyboard
    assert calls == []
