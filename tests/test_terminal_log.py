import os
import queue
import select
import signal
import subprocess
import sys
import time

import pytest

from modules.logging import app_log, terminal, terminal_log

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
START = "import os, subprocess, sys, time\nfrom modules.logging import terminal, terminal_log\nterminal_log.start(sys.argv[1])\n"


def runApp(folder, script, **options):
    """Run a script as the app. Returns its exit code, what the terminal showed and what was saved."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("FUZZY_")}
    # returns once the helper has closed too, because it holds the same output
    result = subprocess.run([sys.executable, "-c", START + script, str(folder)], cwd=SRC, env=env, timeout=60,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
    logs = list(folder.glob("terminal-*.log"))
    assert len(logs) == 1
    return result.returncode, result.stdout.decode("utf-8").replace("\r\n", "\n"), logs[0].read_bytes().decode("utf-8")


def test_the_log_has_everything_the_terminal_shows(tmp_path):
    code, shown, saved = runApp(tmp_path, """
terminal.info("Converting")
print("a library")
print("a library's error", file=sys.stderr)
os.write(2, b"a system component\\n")
subprocess.run([sys.executable, "-c", "print('another program')"])
raise RuntimeError("made-up crash")
""")
    assert code == 1
    assert shown == saved
    parts = ["Converting", "a library", "a library's error", "a system component", "another program", "RuntimeError: made-up crash"]
    assert [saved.index(part) for part in parts] == sorted(saved.index(part) for part in parts)


def test_the_last_message_of_a_process_that_dies_is_saved(tmp_path):
    code, shown, saved = runApp(tmp_path, """
subprocess.run([sys.executable, "-c", "import os; os.write(2, b'the child is dying'); os._exit(3)"])
os.write(2, b"\\nthe app is dying\\n")
os._exit(4)
""")
    assert code == 4
    assert shown == saved == "the child is dying\nthe app is dying\n"


def test_another_program_can_outlive_the_app(tmp_path):
    child = "import time; time.sleep(1); print('still here', flush=True)"
    _, shown, saved = runApp(tmp_path, f"subprocess.Popen([sys.executable, '-c', {child!r}])")
    assert shown == saved == "still here\n"


def test_the_saved_log_has_no_secrets(tmp_path):
    _, _, saved = runApp(tmp_path, "print('https://discord.com/api/webhooks/1/secret-token')")
    assert saved == "https://discord.com/api/webhooks/1/[hidden]\n"


def test_messages_from_several_processes_stay_whole(tmp_path):
    # a pipe keeps writes of up to 512 bytes together even when it is full
    child = ("import sys; from modules.logging import terminal, terminal_log; terminal_log.join()\n"
             "for number in range(200): terminal.info(f'{sys.argv[1]}-{number}-' + 'x' * 350 + 'Поле.')")
    _, _, saved = runApp(tmp_path, f"""
children = [subprocess.Popen([sys.executable, "-c", {child!r}, str(child)]) for child in range(3)]
for child in children: child.wait()
""")
    assert sorted(line.split()[-1] for line in saved.splitlines()) == sorted(
        f"{child}-{number}-{'x' * 350}Поле." for child in range(3) for number in range(200))


@pytest.mark.skipif(sys.platform == "win32", reason="needs a macOS terminal")
def test_the_terminal_keeps_its_colors_and_ctrl_c_does_not_end_the_log(tmp_path):
    import pty
    terminalEnd, appEnd = pty.openpty()
    script = """
import signal
signal.signal(signal.SIGINT, signal.default_int_handler)  # a background shell job starts with Ctrl+C ignored
terminal.warn("Can't find hive")
terminal.progress(1, 2, "half", step="Downloading")
terminal.progress(2, 2, "all", step="Downloading")
terminal.endProgress()
try:
    print("ready")
    time.sleep(20)
except KeyboardInterrupt:
    print("stopped by Ctrl+C")
"""
    env = {key: value for key, value in os.environ.items() if not key.startswith("FUZZY_") and key != "NO_COLOR"}
    app = subprocess.Popen([sys.executable, "-c", START + script, str(tmp_path)], cwd=SRC, env=dict(env, TERM="xterm-256color"),
                           stdin=appEnd, stdout=appEnd, stderr=appEnd, start_new_session=True)
    os.close(appEnd)
    shown = b""

    def showUntil(text):
        nonlocal shown
        deadline = time.monotonic() + 20
        while text not in shown:
            assert select.select([terminalEnd], [], [], max(0, deadline - time.monotonic()))[0], shown
            data = os.read(terminalEnd, 4096)
            assert data, shown
            shown += data

    showUntil(b"ready")
    os.killpg(app.pid, signal.SIGINT)
    showUntil(b"stopped by Ctrl+C")
    app.wait(timeout=20)
    os.close(terminalEnd)
    assert b"\033[30;43mWARN" in shown and b"[############------------] half" in shown
    deadline = time.monotonic() + 5
    while "Ctrl+C" not in (saved := next(tmp_path.glob("terminal-*.log")).read_text(encoding="utf-8")) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "\033" not in saved and "half" not in saved and "] all" in saved and saved.endswith("stopped by Ctrl+C\n")


def test_the_terminal_still_works_when_the_log_cannot_be_kept(tmp_path):
    missing = tmp_path / "missing"
    result = subprocess.run([sys.executable, "-c", START + "terminal.info('Converting'); print(repr(terminal_log.read()))", str(missing)],
                            cwd=SRC, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    assert b"Converting" in result.stdout and result.stdout.rstrip().endswith(b"''")


def test_everything_in_the_apps_log_is_in_the_terminal_once(capsys):
    pytest.importorskip("mss")
    import modules.logging.log as logModule
    messages = queue.Queue()
    logger = logModule.log(messages, False, None, False)
    logger.webhook("Gathering: Ended", "Time: 9m", "light green")
    logger.webhook("", "collect failed", "orange", appLog=("Skipping a task", "Collect did not work"))
    app_log.tell("Progress", "1.2B honey")
    while not messages.empty():
        terminal.appLog(messages.get())
    app_log.setQueue(None)
    text = capsys.readouterr().out
    for line in ("Gathering: Ended - Time: 9m", "collect failed", "app log  Skipping a task - Collect did not work", "app log  Progress - 1.2B honey"):
        assert text.count(line) == 1


def test_exported_logs_leave_out_the_user_name_and_stream_link(tmp_path, monkeypatch):
    path = tmp_path / "terminal.log"
    path.write_text(f"Saved {os.path.join(os.path.expanduser('~'), 'file.txt')}, watch at https://some-words.trycloudflare.com", encoding="utf-8")
    monkeypatch.setenv(terminal_log.PATH_VARIABLE, str(path))
    text = terminal_log.read()
    assert f"Saved ~{os.sep}file.txt" in text and "https://[hidden].trycloudflare.com" in text


def test_only_the_newest_logs_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", None)  # only the tidying up is tested here
    monkeypatch.setenv(terminal_log.PATH_VARIABLE, "")
    for age in range(8):
        path = tmp_path / f"terminal-old{age}.log"
        path.write_text("")
        os.utime(path, (1000 - age, 1000 - age))
    (tmp_path / "errors.log").write_text("kept")
    terminal_log.start(str(tmp_path))
    left = {path.name for path in tmp_path.iterdir()}
    assert left == {"errors.log"} | {f"terminal-old{age}.log" for age in range(terminal_log.KEEP - 1)}
