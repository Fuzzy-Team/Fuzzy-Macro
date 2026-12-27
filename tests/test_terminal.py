import io
import os
import re
import subprocess
import sys
import threading

import pytest

from modules.logging import terminal

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")


class Screen(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def screen(monkeypatch):
    if sys.platform == "win32":
        pytest.skip("this only stands in for a macOS terminal")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")

    def show():
        monkeypatch.setattr(sys, "stdout", Screen())
        return sys.stdout

    return show  # called inside the test, because pytest replaces sys.stdout after the fixtures ran


def test_a_normal_message_is_one_timestamped_line(capsys):
    terminal.info("Text reading: ONNX models")
    line = capsys.readouterr().out
    assert re.fullmatch(r"\[([01]\d|2[0-3]):[0-5]\d:[0-5]\d\]       app      Text reading: ONNX models\n", line)


def test_problems_say_how_bad_they_are_and_where_they_came_from(capsys):
    terminal.warn("Could not save", "models")
    terminal.error("Could not start")
    warning, error = capsys.readouterr().out.splitlines()
    assert warning[11:].startswith("WARN  models   Could not save (test_terminal.py:")
    assert error[11:].startswith("ERROR app      Could not start (test_terminal.py:")


def test_an_exception_names_the_failing_line_and_keeps_its_stack_together(capsys):
    try:
        os.stat("no-such-file")
    except OSError:
        terminal.exception("Could not read the quest")
    lines = capsys.readouterr().out.splitlines()
    assert "Could not read the quest: FileNotFoundError" in lines[0] and "(test_terminal.py:" in lines[0]
    assert lines[1] == "    Traceback (most recent call last):"
    assert all(line.startswith("    ") for line in lines[1:-1])
    assert lines[-1].startswith("FileNotFoundError")
    assert terminal.PROJECT_ROOT not in "\n".join(lines)


@pytest.mark.parametrize("title, desc, color, level", [
    ("Gathering: Pine Tree", "Limit: 10m", "light green", ""),
    ("", "Can't find hive, resetting", "orange", "WARN"),
    ("", "Player died", "red", "WARN"),
    ("Virtual Display Error", "no answer", "red", "ERROR"),
    ("", "Macro Crashed after 5m", "red", "ERROR"),
    ("", "Failed to land in field", "red", "ERROR"),
    ("", "Stream could not start", "red", "ERROR"),
    ("", "Couldn't find Plastic Planter in inventory, retrying", "red", "WARN"),
    # part of every run, although Discord shows them in red or orange
    ("Macro Stopped", "Fuzzy Macro", "red", ""),
    ("Gathering: interrupted", "Mondo Buff", "orange", ""),
    ("", "Resetting character, Attempt: 1", "orange", ""),
    ("", "Resetting character, Attempt: 2", "orange", "WARN"),
])
def test_discord_messages_only_stand_out_when_something_is_wrong(capsys, title, desc, color, level):
    terminal.activity(title, desc, color)
    line = capsys.readouterr().out
    assert line[11:16].strip() == level
    assert (f"{title} - {desc}" if title else desc) in line


def launcherErrorsOnly(text):
    """The launcher's "Errors only" filter: filteredLog in FMWindowController.m and FilteredLog in MainForm.cs."""
    kept, inTraceback = [], False
    for line in text.splitlines():
        if inTraceback:
            inTraceback = line.startswith((" ", "\t"))
        else:
            if not any(word in line.lower() for word in ("error", "exception", "traceback", "failed", "critical", "fatal")):
                continue
            inTraceback = "traceback" in line.lower()
        kept.append(line)
    return kept


def test_the_launchers_errors_only_view_shows_whole_errors_and_nothing_else(capsys):
    terminal.info("Converting")
    terminal.error("Could not start the stream")
    try:
        os.stat("no-such-file")
    except OSError:
        terminal.exception("Could not read the quest")
    terminal.info("Gathering again")
    kept = launcherErrorsOnly(capsys.readouterr().out)
    assert "Could not start the stream" in kept[0] and "Could not read the quest" in kept[1]
    assert kept[-1].startswith("FileNotFoundError")


def test_output_reaches_the_launchers_log_file_as_plain_text(tmp_path):
    """The launcher gives the macro a log file instead of a terminal, and on macOS no language settings."""
    path = tmp_path / "latest.log"
    env = {key: value for key, value in os.environ.items() if key not in ("LANG", "LC_ALL", "LC_CTYPE", "PYTHONIOENCODING")}
    env.update(PYTHONUNBUFFERED="1", FUZZY_RUN_STATE_FILE=str(tmp_path / "run_state"))
    script = ("from modules.logging import terminal; terminal.startup('1.5.0'); terminal.activity('Gathering', 'Поле', 'green')\n"
              "for done in range(5): terminal.progress(done, 4, f'{done}/4', step='Downloading')")
    with open(path, "ab") as log:
        subprocess.run([sys.executable, "-s", "-c", script], cwd=SRC, env=env, stdout=log, stderr=log, check=True)
    lines = path.read_bytes().decode("utf-8").splitlines()
    assert len(lines) == 3 and "\033" not in "".join(lines) and "\r" not in "".join(lines)
    assert lines[0].endswith("started by the launcher")


def test_a_message_with_several_lines_stays_aligned(capsys):
    terminal.activity("Macro Started", "Fuzzy Macro v1.5.0\nMode: Normal Mode", "purple")
    first, second = capsys.readouterr().out.splitlines()
    assert first.index("Macro Started") == second.index("Mode:")


def test_a_repeating_warning_is_counted_instead_of_printed_again(capsys, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(terminal.time, "monotonic", lambda: now[0])
    for _ in range(5):
        terminal.warn("No frame", key="frame")
    now[0] += terminal.REPEAT_SECONDS
    terminal.warn("No frame", key="frame")
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert "4 more like it" in lines[1]


def test_every_error_is_printed_but_the_same_stack_only_once(capsys):
    def fail():
        try:
            os.stat("no-such-folder")
        except OSError:
            terminal.exception("Could not read the badge")

    for _ in range(3):
        fail()
    out = capsys.readouterr().out
    assert out.count("Could not read the badge") == 3
    assert out.count("Traceback") == 1 and out.count("same details as above") == 2
    for _ in range(2):
        terminal.error("Backup failed")
    assert capsys.readouterr().out.count("Backup failed") == 2


def test_warnings_from_several_threads_are_counted_exactly(capsys, monkeypatch):
    now = [500.0]
    monkeypatch.setattr(terminal.time, "monotonic", lambda: now[0])
    switchEvery = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        threads = [threading.Thread(target=lambda: [terminal.warn("No frame", key="threads") for _ in range(500)])
                   for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
    finally:
        sys.setswitchinterval(switchEvery)
    now[0] += terminal.REPEAT_SECONDS
    terminal.warn("No frame", key="threads")
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2 and "3999 more like it" in lines[1]


@pytest.mark.parametrize("secret, text", [
    ("aBc-123_token", "https://discord.com/api/webhooks/123456/aBc-123_token"),
    ("aBc-123_token", "https://discord.com/api/v10/webhooks/123456/aBc-123_token"),
    ("Vid-eo_Key123", "Cloudflare URL: https://some-words.trycloudflare.com/?k=Vid-eo_Key123"),
    ("Vid-eo_Key123", "GET /video_feed?t=5&k=Vid-eo_Key123 HTTP/1.1"),
    ("9876543210", "https://www.roblox.com/games/1537690962?privateServerLinkCode=9876543210"),
    ("abcdef012345", "https://www.roblox.com/share?code=abcdef012345&type=Server"),
    ("abcdef012345", "roblox://navigation/share_links?code=abcdef012345&type=Server"),
    ("a" * 24, "token " + ".".join(("a" * 24, "b" * 6, "c" * 38))),
])
def test_secrets_are_hidden(capsys, secret, text):
    terminal.warn(text)
    try:
        raise ValueError(text)
    except ValueError:
        terminal.exception("Failed")
    out = capsys.readouterr().out
    assert "[hidden]" in out and secret not in out


def test_only_a_terminal_gets_color(screen, monkeypatch):
    stream = screen()
    terminal.warn("in color")
    assert "\033[" in stream.getvalue()
    monkeypatch.setenv("NO_COLOR", "1")
    stream = screen()
    terminal.warn("in plain text")
    assert "in plain text" in stream.getvalue() and "\033[" not in stream.getvalue()


def test_color_leaves_the_text_the_same(screen, monkeypatch):
    monkeypatch.setattr(terminal.time, "strftime", lambda _format: "12:00:00")

    def show():
        stream = screen()
        terminal.activity("Gathering: Ended", "Time: 9m", "light green")
        terminal.activity("Virtual Display Error", "no answer", "red")
        return stream.getvalue()

    texts = []
    for noColor in ("", "1"):
        monkeypatch.setenv("NO_COLOR", noColor)
        texts.append(show())
    colored, plain = texts
    assert colored != plain and re.sub(r"\033\[[\d;]*m", "", colored) == plain


@pytest.mark.parametrize("encoding", ["cp1252", "ascii"])
def test_text_the_console_cannot_show_is_escaped(monkeypatch, encoding):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding=encoding))
    terminal.info("Найдено 🐝 bees")
    assert b"\\U0001f41d bees" in raw.getvalue()


def test_a_missing_or_closed_terminal_does_not_raise(monkeypatch):
    closed = io.StringIO()
    closed.close()
    for stream in (None, closed):
        monkeypatch.setattr(sys, "stdout", stream)
        terminal.info("text")
        terminal.error("text")
        terminal.activity("title", None, "red")
        terminal.progress(1, 2, "text")
        terminal.endProgress()


def test_a_message_that_cannot_be_turned_into_text_does_not_raise():
    class Broken:
        def __str__(self):
            raise RuntimeError

    terminal.info(Broken())
    terminal.warn(Broken())
    terminal.activity(Broken(), "", "red")


def test_progress_redraws_one_line_and_a_message_gets_its_own(screen):
    stream = screen()
    terminal.progress(1, 4, "1/4 a.onnx", "models")
    terminal.progress(2, 4, "2/4 b.onnx", "models")
    terminal.info("Something else")
    out = stream.getvalue()
    assert out.count("\r") == 2 and out.count("\n") == 2
    assert out.splitlines()[-1].endswith("Something else")


def test_two_progress_bars_leave_each_other_alone(screen):
    stream = screen()
    terminal.progress(40, 100, "40% Downloading update", "updater", step="Downloading update")
    for done in (0, 0, 1):
        terminal.progress(done, 2, f"{done}/2 models", "models")
        terminal.progress(41 + done, 100, f"{41 + done}% Downloading update", "updater", step="Downloading update")
    terminal.endProgress("models")
    terminal.progress(50, 100, "50% Downloading update", "updater", step="Downloading update")
    last = stream.getvalue().splitlines(keepends=True)[-1]
    assert "50% Downloading update" in last and not last.endswith("\n")  # still on its own line
    terminal.endProgress("updater")
    lines = [line for line in stream.getvalue().split("\n") if line]
    assert [line for line in lines if "models" in line] == [line for line in lines if "/2 models" in line and "\r" not in line]
    assert sum("0/2 models" in line for line in lines) == sum("1/2 models" in line for line in lines) == 1


def test_the_detection_overlays_window_still_starts_on_its_own(tmp_path):
    """It is run as a file, so it can't import the macro's modules. Loading it must not open the window."""
    path = os.path.join(SRC, "modules", "screen", "overlay.py")
    script = "import runpy, sys; sys.path[:] = [p for p in sys.path if p]; runpy.run_path(sys.argv[1])"
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    subprocess.run([sys.executable, "-c", script, path], cwd=tmp_path, env=env, check=True, timeout=60)


def test_two_downloads_saved_to_a_file_keep_their_own_steps(capsys):
    for percent in range(35, 65):
        terminal.progress(percent, 100, f"{percent}% Downloading update", "updater", step="Downloading update")
        terminal.progress(percent // 50, 2, f"{percent // 50}/2 models", "models")
    terminal.endProgress("models")
    terminal.progress(65, 100, "65% Downloading update", "updater", step="Downloading update")
    terminal.endProgress("updater")
    assert len(capsys.readouterr().out.splitlines()) == 3


def test_progress_saved_to_a_file_is_one_line_per_step(capsys):
    for percent in range(35, 65):
        terminal.progress(percent, 100, f"{percent}% Downloading update", step="Downloading update")
    terminal.progress(84, 100, "84% Checking AI models", step="Checking AI models")
    terminal.endProgress()
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2 and "\r" not in "".join(lines)


def test_developer_details_are_off_unless_asked_for(capsys, monkeypatch):
    monkeypatch.delenv("FUZZY_DEBUG", raising=False)
    terminal.debug("Quest title at y 40")
    assert capsys.readouterr().out == ""
    monkeypatch.setenv("FUZZY_DEBUG", "1")
    terminal.debug("Quest title at y 40")
    assert "Quest title at y 40" in capsys.readouterr().out


def test_startup_reports_what_support_needs(capsys):
    terminal.startup("1.5.0")
    line = capsys.readouterr().out
    assert "Fuzzy Macro 1.5.0" in line and f"Python {sys.version.split()[0]}" in line


def test_a_failure_while_loading_shows_the_version_and_system():
    script = """
import runpy, sys
class Damaged:
    def find_spec(self, name, path=None, target=None):
        if name == "requests":
            raise ImportError("a damaged package")
sys.meta_path.insert(0, Damaged())
sys.path.insert(0, ".")
runpy.run_path("main.py", run_name="__main__")
"""
    result = subprocess.run([sys.executable, "-c", script], cwd=SRC, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    assert result.returncode == 1 and b"ImportError: a damaged package" in result.stderr
    assert b"Fuzzy Macro " in result.stdout and b" - Python " in result.stdout


@pytest.mark.parametrize("seconds, text", [(0.84, "0.8s"), (45, "45s"), (612, "10m 12s"), (7500, "2h 5m")])
def test_durations_are_short(seconds, text):
    assert terminal.duration(seconds) == text


def test_lines_from_several_processes_stay_whole(tmp_path):
    script = ("import sys; from modules.logging import terminal; terminal.setSource(sys.argv[1])\n"
              "for i in range(300): terminal.info('x' * 60)")
    path = tmp_path / "output.txt"
    with open(path, "ab") as output:
        workers = [subprocess.Popen([sys.executable, "-c", script, name], cwd=SRC, stdout=output)
                   for name in ("app", "macro", "discord")]
        assert [worker.wait(30) for worker in workers] == [0, 0, 0]
    lines = path.read_text().splitlines()
    assert len(lines) == 900
    assert all(line.endswith(" " + "x" * 60) and len(line) == terminal.MESSAGE_COLUMN + 60 for line in lines)


def test_the_updater_still_runs_inside_a_version_without_this_module(monkeypatch, capsys):
    import importlib.util
    path = os.path.join(SRC, "modules", "misc", "update.py")
    spec = importlib.util.spec_from_file_location("old_install_update", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.delattr(sys.modules["modules.logging"], "terminal")
    monkeypatch.setitem(sys.modules, "modules.logging.terminal", None)
    spec.loader.exec_module(module)
    module.terminal.warn("Backup failed", "updater")
    module._report_update_progress(None, 100, "Update complete")
    out = capsys.readouterr().out
    assert "[updater] Backup failed" in out and "Update complete" in out
