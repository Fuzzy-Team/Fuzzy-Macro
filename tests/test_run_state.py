import multiprocessing
import os


def _pause_then_die(run):
    assert run.value == 2
    run.value = 6
    os._exit(1)


def test_run_state_is_shared_and_survives_a_killed_process():
    """app.py's run state: no lock, so a killed macro process can't leave it stuck."""
    context = multiprocessing.get_context("spawn")
    run = context.Value("i", 2, lock=False)
    process = context.Process(target=_pause_then_die, args=(run,))
    process.start()
    process.join(20)
    assert process.exitcode == 1
    assert run.value == 6
    run.value = 0
    assert run.value == 0
