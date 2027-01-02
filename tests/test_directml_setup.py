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

    def run(*args):
        calls.append(args)
        return not any(fail(args) for fail in fails)

    monkeypatch.setattr(setup, "_python", run)
    return tmp_path, calls, fails


def steps(calls):
    return ["check" if args[0] == "-c" else args[2] for args in calls]


def test_switches_to_directml_and_clears_the_download(env):
    path, calls, _ = env
    setup.install()
    assert steps(calls) == ["download", "download", "uninstall", "install", "check"]
    assert setup.GPU in calls[3]
    assert not (path / "onnx-download").exists()
    assert not (path / "onnx-cpu-only.txt").exists()


def test_failed_download_leaves_the_cpu_package_alone(env):
    path, calls, fails = env
    fails.add(lambda args: "download" in args)
    setup.install()
    assert steps(calls) == ["download"]
    assert not (path / "onnx-download").exists()


def test_package_that_cannot_load_is_replaced_and_not_tried_again(env):
    path, calls, fails = env
    fails.add(lambda args: args[0] == "-c")
    setup.install()
    assert steps(calls)[-2:] == ["uninstall", "install"]
    assert setup.CPU in calls[-1]
    assert (path / "onnx-cpu-only.txt").exists()
    calls.clear()
    setup.install()
    assert calls == []


def test_download_is_kept_when_no_package_could_be_installed(env):
    path, _, fails = env
    fails.add(lambda args: "install" in args)
    setup.install()
    assert (path / "onnx-download").exists()
    assert not (path / "onnx-cpu-only.txt").exists()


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
