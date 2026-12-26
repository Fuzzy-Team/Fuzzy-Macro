import os
import subprocess
import sys

import pytest

from modules.logging import app_log, terminal, terminal_log

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")


@pytest.fixture
def recording(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(terminal_log.PATH_VARIABLE, "")
    monkeypatch.setattr(terminal_log, "_file", None)
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    terminal_log.start(str(tmp_path))
    yield tmp_path
    os.close(terminal_log._file)


def test_the_log_has_what_the_terminal_shows(recording, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdout", terminal_log.Copied(sys.stdout))  # pytest replaces it after the fixtures ran
    terminal.info("Converting")
    try:
        os.stat("no-such-file")
    except OSError:
        terminal.exception("Could not read the quest")
    print("printed by", "a library")
    shown = capsys.readouterr().out
    assert "printed by a library" in shown and "FileNotFoundError" in shown
    assert terminal_log.read() == shown


def test_errors_from_libraries_are_recorded_without_colors_or_secrets(recording, monkeypatch):
    monkeypatch.setattr(sys, "stderr", terminal_log.Copied(sys.stderr))
    sys.stderr.write("\r10%\r100%\n\033[31mbad\033[0m https://discord.com/api/webhooks/1/secret-token\n")
    assert terminal_log.read() == "100%\nbad https://discord.com/api/webhooks/1/[hidden]\n"


def test_a_message_the_terminal_cannot_show_is_recorded_once(recording, monkeypatch):
    class Ascii:
        encoding = "ascii"

        def write(self, text):
            text.encode("ascii")

        def flush(self):
            pass

    monkeypatch.setattr(sys, "stdout", terminal_log.Copied(Ascii()))
    terminal.info("Поле")
    assert terminal_log.read().count("Поле") == 1 and terminal_log.read().count("\n") == 1


def test_everything_in_the_apps_log_is_in_the_terminal_once(recording):
    pytest.importorskip("mss")
    import queue
    import modules.logging.log as logModule
    messages = queue.Queue()
    logger = logModule.log(messages, False, None, False)
    logger.webhook("Gathering: Ended", "Time: 9m", "light green")
    logger.webhook("", "collect failed", "orange", appLog=("Skipping a task", "Collect did not work"))
    app_log.tell("Progress", "1.2B honey")
    while not messages.empty():
        terminal.appLog(messages.get())
    app_log.setQueue(None)
    text = terminal_log.read()
    for line in ("Gathering: Ended - Time: 9m", "collect failed", "app log  Skipping a task - Collect did not work", "app log  Progress - 1.2B honey"):
        assert text.count(line) == 1


def test_exported_logs_leave_out_the_user_name_and_stream_link(recording):
    terminal.info(f"Saved {os.path.join(os.path.expanduser('~'), 'file.txt')}, watch at https://some-words.trycloudflare.com")
    text = terminal_log.read()
    assert f"Saved ~{os.sep}file.txt" in text and "https://[hidden].trycloudflare.com" in text


def test_processes_share_the_log_without_losing_lines(recording):
    script = ("import sys; from modules.logging import terminal, terminal_log; terminal_log.join()\n"
              "for number in range(300): terminal.info(f'{sys.argv[1]}-{number}.')")
    children = [subprocess.Popen([sys.executable, "-c", script, str(child)], cwd=SRC, stdout=subprocess.DEVNULL) for child in range(3)]
    assert [child.wait() for child in children] == [0, 0, 0]
    assert sorted(line.split()[-1] for line in terminal_log.read().splitlines()) == sorted(
        f"{child}-{number}." for child in range(3) for number in range(300))


def test_only_the_newest_logs_are_kept(tmp_path, recording):
    for age in range(8):
        path = tmp_path / f"terminal-old{age}.log"
        path.write_text("")
        os.utime(path, (1000 - age, 1000 - age))
    (tmp_path / "errors.log").write_text("kept")
    terminal_log.start(str(tmp_path))
    left = {path.name for path in tmp_path.iterdir()}
    assert {"errors.log", "terminal-old0.log"} <= left and "terminal-old7.log" not in left
    assert len(left) <= terminal_log.KEEP + 1
