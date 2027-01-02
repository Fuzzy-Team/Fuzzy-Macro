import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modules.misc import directml_setup as setup  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A launcher-made environment with only the CPU package. Records pip calls; none really run."""
    monkeypatch.setattr(setup.sys, "platform", "win32")
    monkeypatch.setattr(setup.sys, "version_info", (3, 12, 0))
    monkeypatch.setattr(setup.sys, "prefix", str(tmp_path))
    monkeypatch.setattr(setup.sysconfig, "get_platform", lambda: "win-amd64")
    monkeypatch.setattr(setup, "_env_path", lambda: str(tmp_path))
    monkeypatch.setattr(setup, "_installed", lambda package: package == setup.CPU)
    calls, fails = [], set()

    class Now:  # the background download, run straight away
        def __init__(self, target, args, daemon):
            self.start = lambda: target(*args)

    monkeypatch.setattr(setup.threading, "Thread", Now)

    def run(*args):
        calls.append(args)
        return not any(fail(args) for fail in fails)

    monkeypatch.setattr(setup, "_python", run)
    return tmp_path, calls, fails


def steps(calls):
    return ["check" if args[0] == "-c" else args[3] for args in calls]


def open_twice(calls):
    """The first open downloads, the second one switches."""
    setup.install()
    assert steps(calls) == ["download", "download"]
    calls.clear()
    setup.install()


def test_downloads_on_one_open_and_switches_on_the_next(env):
    path, calls, _ = env
    open_twice(calls)
    assert steps(calls) == ["uninstall", "install", "check"]
    assert setup.GPU in calls[1]
    assert not (path / "onnx-download").exists()
    assert not (path / "onnx-fetch").exists()
    assert not (path / "onnx-cpu-only.txt").exists()


def test_pip_ignores_the_users_settings(env):
    _, calls, _ = env
    open_twice(calls)
    assert all("--isolated" in args for args in calls if args[0] == "-m")


def test_failed_download_leaves_the_cpu_package_alone(env):
    path, calls, fails = env
    fails.add(lambda args: "download" in args)
    setup.install()
    assert steps(calls) == ["download"]
    assert not (path / "onnx-download").exists()
    assert not (path / "onnx-fetch" / "ready").exists()


def test_package_that_cannot_load_is_replaced_and_not_tried_again(env):
    path, calls, fails = env
    fails.add(lambda args: args[0] == "-c")
    open_twice(calls)
    assert steps(calls)[-2:] == ["uninstall", "install"]
    assert setup.CPU in calls[-1]
    assert (path / "onnx-cpu-only.txt").exists()
    calls.clear()
    setup.install()
    assert calls == []


def test_download_is_kept_when_no_package_could_be_installed(env):
    path, calls, fails = env
    fails.add(lambda args: "install" in args)
    open_twice(calls)
    assert (path / "onnx-download").exists()
    assert not (path / "onnx-cpu-only.txt").exists()


@pytest.mark.parametrize("error", [setup.subprocess.TimeoutExpired("pip", 600), OSError("gone")])
def test_a_step_that_times_out_counts_as_failed(monkeypatch, error):
    def run(*args, **kwargs):
        raise error

    monkeypatch.setattr(setup.subprocess, "run", run)
    assert setup._python("-V") is False


def test_environment_left_without_either_package_is_repaired(env, monkeypatch):
    path, calls, _ = env
    (path / "onnx-download").mkdir()
    monkeypatch.setattr(setup, "_installed", lambda package: False)
    setup.install()
    assert steps(calls) == ["install"]
    assert setup.CPU in calls[0]
    assert not (path / "onnx-download").exists()


@pytest.mark.parametrize("change", [
    lambda m, p: m.setattr(setup.sys, "platform", "darwin"),
    lambda m, p: m.setattr(setup.sys, "version_info", (3, 13, 0)),
    lambda m, p: m.setattr(setup, "_env_path", lambda: str(p / "other")),
    lambda m, p: m.setattr(setup, "_installed", lambda package: False),
    lambda m, p: (p / "onnx-download").mkdir(),
])
def test_leaves_other_setups_alone(env, monkeypatch, change):
    path, calls, _ = env
    change(monkeypatch, path)
    setup.install()
    assert calls == []


def test_working_directml_is_checked_once(env, monkeypatch):
    path, calls, _ = env
    monkeypatch.setattr(setup, "_installed", lambda package: package == setup.GPU)
    setup.install()
    setup.install()
    assert steps(calls) == ["check"]
    assert (path / "onnx-directml-ok.txt").exists()


def test_directml_that_cannot_load_is_swapped_for_the_cpu_package(env, monkeypatch):
    path, calls, fails = env
    monkeypatch.setattr(setup, "_installed", lambda package: package == setup.GPU)
    fails.add(lambda args: args[0] == "-c")
    setup.install()
    assert steps(calls) == ["check", "download", "uninstall", "install"]
    assert setup.CPU in calls[-1]
    assert (path / "onnx-cpu-only.txt").exists()
    assert not (path / "onnx-download").exists()
