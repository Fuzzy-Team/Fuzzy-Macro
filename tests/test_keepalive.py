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

    def run(*args, installer=INSTALLER, cwd=None):
        return subprocess.run(["/bin/bash", str(installer), *args], env=env, text=True, capture_output=True, cwd=cwd)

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
def test_installer_stops_when_the_agent_file_cannot_be_replaced(scratch):
    """A valid agent file that could not be written kept its old settings, yet the installer linted that old file,
    reloaded it and reported success."""
    assert scratch["run"]().returncode == 0
    calls = scratch["calls"].read_text()
    before = scratch["plist"].read_bytes()
    scratch["plist"].chmod(0o444)

    result = scratch["run"]()

    assert result.returncode != 0, result.stdout
    assert "Could not write" in result.stderr and str(scratch["plist"]) in result.stderr
    assert "starts when you log in" not in result.stdout
    # launchd keeps running the agent it already has: nothing is unloaded or loaded for a file that was not written.
    assert scratch["calls"].read_text() == calls
    assert scratch["plist"].read_bytes() == before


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
def test_install_with_a_folder_argument_starts_the_macro_from_that_folder(scratch, tmp_path):
    """Fuzzy Macro Launcher keeps each macro in its own folder, so the agent must point there, not at this script."""
    instance = tmp_path / "Launcher instances" / "My Macro"
    instance.mkdir(parents=True)
    shutil.copy(ROOT / "run_macro.command", instance / "run_macro.command")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(INSTALLER, scripts / INSTALLER.name)

    # As Finder passes a dropped folder, then as typed in a Terminal next to it.
    for given, cwd in ((f"{instance}/", None), ("My Macro", instance.parent)):
        assert scratch["run"](given, installer=scripts / INSTALLER.name, cwd=cwd).returncode == 0
        with open(scratch["plist"], "rb") as file:
            assert plistlib.load(file)["ProgramArguments"] == ["/bin/bash", str(instance / "run_macro.command")]
    assert subprocess.run(["plutil", "-lint", str(scratch["plist"])], capture_output=True).returncode == 0


@bash_only
def test_install_refuses_a_folder_that_cannot_start_the_macro(scratch, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    a_file = tmp_path / "run_macro.command"
    a_file.write_text("")
    for given, complaint in ((empty, f"no run_macro.command in {empty}"), (a_file, "is not a folder"),
                             (tmp_path / "missing", "is not a folder")):
        result = scratch["run"](given)
        assert result.returncode != 0, result.stdout
        assert complaint in result.stderr, result.stderr
    assert not scratch["plist"].exists()
    assert not scratch["calls"].exists()


@bash_only
def test_uninstall_works_with_a_folder_argument_too(scratch, tmp_path):
    instance = tmp_path / "My Macro"
    instance.mkdir()
    shutil.copy(ROOT / "run_macro.command", instance / "run_macro.command")
    for given in (("--uninstall", instance), (instance, "--uninstall")):
        assert scratch["run"](instance).returncode == 0
        result = scratch["run"](*given)
        assert result.returncode == 0, result.stderr
        assert "Removed" in result.stdout and not scratch["plist"].exists()
    assert [line.split()[1] for line in scratch["calls"].read_text().splitlines()] == [
        "bootout", "bootstrap", "bootout", "bootout", "bootstrap", "bootout"]


@bash_only
def test_launcher_hands_launchd_the_app_exit_status(tmp_path):
    """launchd restarts the macro only after a non-zero exit, so the status must cross the whole run_macro.command
    unchanged: 0 for a close (Discord /close, SIGTERM) and 1 for a crash. A 78 asks the launcher to try its next
    Python, so that one must end as the launcher's own "no Python found" failure, never as a 78."""
    macro = tmp_path / "macro"
    (macro / "src").mkdir(parents=True)
    (macro / "src" / "main.py").write_text("")
    shutil.copy(ROOT / "run_macro.command", macro / "run_macro.command")
    home = tmp_path / "home"
    env = home / "fuzzy-macro-env"
    (env / "bin").mkdir(parents=True)
    (env / "pyvenv.cfg").write_text("home = /fake\n")
    (env / "bin" / "activate").write_text("# activate\n")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    calls = tmp_path / "calls.log"
    for name in ("python3.7", "python3.8"):
        (fake_bin / name).write_text(f'#!/bin/bash\necho "{name} $*" >> "{calls}"\nexit 1\n')
        (fake_bin / name).chmod(0o755)
    # The last version has the libraries only when FAKE_FALLBACK_EXIT is set, and then ends the way that value says.
    (fake_bin / "python3.9").write_text(
        f'#!/bin/bash\necho "python3.9 $*" >> "{calls}"\n'
        '[ "$1" = "-c" ] && [ -z "${FAKE_FALLBACK_EXIT:-}" ] && exit 1\n'
        '[ "$1" = "-c" ] && exit 0\n'
        'exit "${FAKE_FALLBACK_EXIT:-1}"\n')
    (fake_bin / "python3.9").chmod(0o755)
    python = env / "bin" / "python"
    python.write_text(f'#!/bin/bash\necho "python $*" >> "{calls}"\n[ "$1" = main.py ] || exit 0\nexit "${{FAKE_EXIT:-0}}"\n')
    python.chmod(0o755)
    # The launcher stops any running macro and closes the macro's browser window, so the process tools it asks must
    # describe this rehearsal only, never the user's own macro or browser.
    for name in ("pgrep", "lsof", "ps"):
        (fake_bin / name).write_text("#!/bin/bash\nexit 1\n")
        (fake_bin / name).chmod(0o755)

    def launch(app_exit, fallback_exit=None):
        # The launcher rebuilds the environment's path from $HOME, so the stand-in home is the one it must find.
        env_ = {"HOME": str(home), "FAKE_EXIT": str(app_exit),
                "PATH": os.pathsep.join([str(fake_bin), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])}
        if fallback_exit is not None:
            env_["FAKE_FALLBACK_EXIT"] = str(fallback_exit)
        return subprocess.run(["/bin/bash", str(macro / "run_macro.command")], cwd=tmp_path, stdin=subprocess.DEVNULL,
                              env=env_, text=True, capture_output=True)

    for app_exit in (0, 1):
        calls.write_text("")
        result = launch(app_exit)
        assert result.returncode == app_exit, result.stdout + result.stderr
        assert "activating virtual environment" in result.stdout
        assert [line.split()[0] for line in calls.read_text().splitlines()] == ["python", "python"]

    calls.write_text("")
    missing = launch(78)
    assert missing.returncode == 1, missing.stdout + missing.stderr
    assert "missing required dependencies" in missing.stderr
    assert "No Python with the macro's libraries was found." in missing.stderr
    assert [line.split()[0] for line in calls.read_text().splitlines()] == ["python", "python", "python3.7", "python3.8", "python3.9"]

    calls.write_text("")
    by_next = launch(78, fallback_exit=1)
    assert by_next.returncode == 1, by_next.stdout + by_next.stderr
    assert "No Python with the macro's libraries was found." not in by_next.stderr
    assert [line.split()[0] for line in calls.read_text().splitlines()] == [
        "python", "python", "python3.7", "python3.8", "python3.9", "python3.9"]


@bash_only
def test_installer_refuses_an_unknown_option(scratch):
    result = scratch["run"]("--remove")
    assert result.returncode != 0 and "--uninstall" in result.stderr
    two = scratch["run"](str(ROOT), str(ROOT))  # real folders, so the count is the only reason to refuse
    assert two.returncode != 0 and "(one folder)" in two.stderr, two.stdout + two.stderr
    assert not scratch["plist"].exists() and not scratch["calls"].exists()
