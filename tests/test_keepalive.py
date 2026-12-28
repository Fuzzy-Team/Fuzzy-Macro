"""The macOS launch agent: the plist it installs, its removal, and that it never reaches the real launchd."""
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
INSTALLER = ROOT / "install_keepalive.command"
LABEL = "com.fuzzymacro.keepalive"
bash_only = pytest.mark.skipif(sys.platform != "darwin", reason="the installer is a macOS shell script")


def _between(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


@pytest.fixture
def scratch(tmp_path):
    """A stand-in launchd: every call is recorded, and the agent and log folders live under tmp_path."""
    home = tmp_path / "home"
    agents = tmp_path / "agents"
    fake_bin = tmp_path / "bin"
    for folder in (home, agents, fake_bin):
        folder.mkdir()
    calls = tmp_path / "calls.log"
    launchctl = fake_bin / "launchctl"
    launchctl.write_text(f'#!/bin/bash\necho "launchctl $*" >> "{calls}"\n')
    launchctl.chmod(0o755)
    env = {"HOME": str(home), "FUZZY_LAUNCHAGENTS_DIR": str(agents),
           "PATH": os.pathsep.join([str(fake_bin), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])}
    # A bare `launchctl` in the installer must also reach the stand-in, never the real one.
    assert shutil.which("launchctl", path=env["PATH"]) == str(launchctl)

    def run(*args, installer=INSTALLER):
        return subprocess.run(["/bin/bash", str(installer), *args], env=env, text=True, capture_output=True)

    return {"run": run, "agents": agents, "home": home, "calls": calls,
            "plist": agents / f"{LABEL}.plist", "log": home / "Library" / "Logs" / "FuzzyMacro" / "keepalive.log"}


@bash_only
def test_installer_parses():
    assert subprocess.run(["/bin/bash", "-n", str(INSTALLER)], capture_output=True).returncode == 0


@bash_only
def test_install_writes_an_agent_that_starts_at_login_and_restarts_only_a_crash(scratch):
    result = scratch["run"]()
    assert result.returncode == 0, result.stderr
    assert "starts when you log in" in result.stdout

    with open(scratch["plist"], "rb") as file:
        plist = plistlib.load(file)
    assert plist["Label"] == LABEL
    # The same script the user double-clicks, by absolute path, so launchd can find it from any folder.
    assert plist["ProgramArguments"] == ["/bin/bash", str(ROOT / "run_macro.command")]
    assert Path(plist["ProgramArguments"][1]).is_file()
    assert plist["RunAtLoad"] is True
    # SuccessfulExit false: a restart follows only a non-zero exit (a crash), never a normal quit.
    assert plist["KeepAlive"] == {"SuccessfulExit": False}
    assert plist["ThrottleInterval"] == 60
    # Both streams go to one file in the user's Library, where launchd never cleans up, never a temp folder.
    assert plist["StandardOutPath"] == plist["StandardErrorPath"]
    assert plist["StandardOutPath"] == os.path.join(str(scratch["home"]), "Library", "Logs", "FuzzyMacro", "keepalive.log")
    assert scratch["log"].parent.is_dir()

    calls = scratch["calls"].read_text().splitlines()
    uid = os.getuid()
    assert calls == [f"launchctl bootout gui/{uid}/{LABEL}", f"launchctl bootstrap gui/{uid} {scratch['plist']}"]
    assert subprocess.run(["plutil", "-lint", str(scratch["plist"])], capture_output=True).returncode == 0


@bash_only
def test_running_the_installer_twice_replaces_the_agent(scratch):
    assert scratch["run"]().returncode == 0
    first = scratch["plist"].read_bytes()
    assert scratch["run"]().returncode == 0
    assert scratch["plist"].read_bytes() == first
    assert [path.name for path in scratch["agents"].iterdir()] == [f"{LABEL}.plist"]
    # The second run unloads the first copy before loading again, which launchd requires.
    assert [line.split()[1] for line in scratch["calls"].read_text().splitlines()] == ["bootout", "bootstrap", "bootout", "bootstrap"]


@bash_only
def test_uninstall_removes_the_agent_and_stops_it(scratch):
    scratch["run"]()
    scratch["calls"].write_text("")
    result = scratch["run"]("--uninstall")
    assert result.returncode == 0, result.stderr
    assert "Removed" in result.stdout
    assert not scratch["plist"].exists()
    assert scratch["calls"].read_text().splitlines() == [f"launchctl bootout gui/{os.getuid()}/{LABEL}"]
    # The log is the user's record of what happened, so it stays.
    assert scratch["log"].parent.is_dir()

    again = scratch["run"]("--uninstall")
    assert again.returncode == 0 and "was not installed" in again.stdout


@bash_only
def test_installer_refuses_a_path_launchd_cannot_write(scratch, tmp_path):
    folder = tmp_path / "Fuzzy & Macro"
    folder.mkdir()
    shutil.copy(INSTALLER, folder / INSTALLER.name)
    shutil.copy(ROOT / "run_macro.command", folder / "run_macro.command")
    result = scratch["run"](installer=folder / INSTALLER.name)
    assert result.returncode != 0
    assert "&" in result.stderr and str(folder) in result.stderr
    assert not scratch["plist"].exists()
    assert not scratch["calls"].exists()


@bash_only
def test_launcher_hands_launchd_the_app_exit_status(tmp_path):
    """launchd restarts the macro only after a non-zero exit, so the status must cross run_macro.command unchanged:
    0 for a close (Discord /close, SIGTERM) and 1 for a crash."""
    env = tmp_path / "fuzzy-macro-env"
    python = env / "bin" / "python"
    python.parent.mkdir(parents=True)
    (env / "pyvenv.cfg").write_text("home = /fake\n")
    (env / "bin" / "activate").write_text("# activate\n")
    python.write_text('#!/bin/bash\n[ "$1" = main.py ] || exit 0\nexit "${FAKE_EXIT:-0}"\n')
    python.chmod(0o755)
    launcher = _between((ROOT / "run_macro.command").read_text(encoding="utf-8"), "run_with_venv() (", "\noffer_installer() {")
    for app_exit in (0, 1, 78):
        result = subprocess.run(["/bin/bash", "-c", launcher + '\nrun_with_venv; echo "rc=$?"'],
                                env={"VENV_PATH": str(env), "FAKE_EXIT": str(app_exit), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
                                text=True, capture_output=True)
        assert result.stdout.strip().endswith(f"rc={app_exit}"), result.stdout + result.stderr


@bash_only
def test_installer_refuses_an_unknown_option(scratch):
    result = scratch["run"]("--remove")
    assert result.returncode != 0 and "--uninstall" in result.stderr
    assert not scratch["plist"].exists() and not scratch["calls"].exists()
