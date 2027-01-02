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
    _, _, saved = runApp(tmp_path, "print('https://discord.com/api/webhooks/1/secret-token https://some-words.trycloudflare.com/report')")
    assert saved == "https://discord.com/api/webhooks/1/[hidden] https://[hidden].trycloudflare.com/report\n"


def test_an_export_has_everything_up_to_that_moment(tmp_path):
    runApp(tmp_path, """
for number in range(50):
    print("message", number)
    text = terminal_log.read()
    assert f"message {number}\\n" in text and terminal_log.MISSING not in text
open(os.path.join(sys.argv[1], "passed"), "w").close()
""")
    assert (tmp_path / "passed").exists()


def test_clearing_the_logs_also_clears_the_export(tmp_path):
    _, shown, saved = runApp(tmp_path, """
print("before")
assert terminal_log.clear()
print("after")
""")
    assert "before" in shown and saved == "after\n"


def test_an_export_says_when_the_log_stopped_being_saved(tmp_path):
    script = """
import os, subprocess, sys, time
from modules.logging import terminal, terminal_log
popen, helpers = subprocess.Popen, []
subprocess.Popen = lambda *args, **options: helpers.append(popen(*args, **options)) or helpers[0]
terminal_log.start(sys.argv[1])
subprocess.Popen = popen
terminal.info("first message")
assert terminal_log.MISSING not in terminal_log.read()
helpers[0].kill()
helpers[0].wait()
try:  # in a virtual environment on Windows that was only its launcher, and the helper itself ends a moment later
    for _ in range(1000):
        os.write(1, b"waiting\\n")
        time.sleep(0.01)
except OSError:
    pass
terminal.info("second message")
print("a library")  # raised an error, which would have stopped the task
subprocess.run([sys.executable, "-c", "print('another program')"], check=True)
with open(sys.argv[1] + "/export.txt", "w", encoding="utf-8") as f:
    f.write(terminal_log.read())
"""
    subprocess.run([sys.executable, "-c", script, str(tmp_path)], cwd=SRC, timeout=60, stdout=subprocess.DEVNULL)
    text = (tmp_path / "export.txt").read_text(encoding="utf-8")
    assert text.startswith(terminal_log.MISSING) and "first message" in text and "second message" not in text


def test_the_log_says_where_messages_are_missing(tmp_path, monkeypatch):
    path = tmp_path / "terminal.log"
    with open(path, "ab", buffering=0) as f:
        assert terminal_log._save(f, ["first"], False)

        class Full:
            fileno = f.fileno

            def write(self, data):
                if len(data) > 3:
                    return f.write(data[:3])
                raise OSError(28, "No space left on device")

        assert not terminal_log._save(Full(), ["second"], False)
        assert terminal_log._save(f, ["third"], True)
        monkeypatch.setattr(terminal_log, "MAX_BYTES", 10)
        assert not terminal_log._save(f, ["too much"], False)
    assert path.read_text().split() == f"first {terminal_log.MISSING} here. third".split()


def test_the_macro_and_bot_processes_are_in_the_log(tmp_path):
    """The app starts them with multiprocessing, which on Windows doesn't hand over output by itself."""
    child = ("import os; from modules.logging import terminal, terminal_log; terminal_log.join(); terminal.info('from the macro')\n"
             "print('a library'); os.write(2, b'a system component\\n')")
    _, shown, saved = runApp(tmp_path, f"""
import multiprocessing
process = multiprocessing.get_context("spawn").Process(target=exec, args=({child!r}, {{}}))
process.start()
process.join()
print("exit code", process.exitcode)
""")
    assert shown == saved
    assert all(part in saved for part in ("from the macro", "a library", "a system component", "exit code 0"))


def test_an_export_warning_does_not_cause_the_next_one(tmp_path, monkeypatch):
    path = tmp_path / "terminal.log"
    monkeypatch.setenv(terminal_log.PATH_VARIABLE, str(path))
    monkeypatch.setattr(terminal_log, "_settle", lambda message: True)
    path.write_text(f"first\n[12:00:00]       app log  Export - {terminal_log.MISSING}, because it could not be saved.\n")
    assert terminal_log.read().startswith("first")
    path.write_text(f"first\n\n{terminal_log.GAP}\nthird\n")
    assert terminal_log.read().startswith(terminal_log.MISSING)


def test_clearing_during_an_export_waits_for_it(tmp_path):
    runApp(tmp_path, """
import threading
exports = []
threads = [threading.Thread(target=lambda: exports.append(terminal_log.read())) for _ in range(5)]
threads += [threading.Thread(target=terminal_log.clear) for _ in range(5)]
for pair in zip(threads[:5], threads[5:]):
    for thread in pair: thread.start()
for thread in threads: thread.join()
assert len(exports) == 5 and not any(text.startswith(terminal_log.MISSING) for text in exports), exports
open(os.path.join(sys.argv[1], "passed"), "w").close()
""")
    assert (tmp_path / "passed").exists()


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
    while True:
        saved = next(tmp_path.glob("terminal-*.log")).read_text(encoding="utf-8")
        if "Ctrl+C" in saved or time.monotonic() >= deadline:
            break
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
    app_log.setQueue(messages)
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


def test_exported_logs_leave_out_the_user_name(tmp_path, monkeypatch):
    path = tmp_path / "terminal.log"
    path.write_text(f"Saved {os.path.join(os.path.expanduser('~'), 'file.txt')}", encoding="utf-8")
    monkeypatch.setenv(terminal_log.PATH_VARIABLE, str(path))
    monkeypatch.setattr(terminal_log, "SETTLE_SECONDS", 0)  # nothing is saving this one
    assert f"Saved ~{os.sep}file.txt" in terminal_log.read()


def test_a_long_log_keeps_its_start_and_end(tmp_path, monkeypatch):
    path = tmp_path / "terminal.log"
    path.write_text("".join(f"message {i} é\n" for i in range(5000)), encoding="utf-8")
    monkeypatch.setenv(terminal_log.PATH_VARIABLE, str(path))
    monkeypatch.setattr(terminal_log, "_settle", lambda message: True)
    lines = terminal_log.read(2000).splitlines()
    assert lines[0] == "message 0 é" and lines[-1] == "message 4999 é"
    assert terminal_log.SHORTENED in lines and len(lines) < 200
    assert all(line.startswith("message ") for line in lines if line and line != terminal_log.SHORTENED)
    assert len(terminal_log.read().splitlines()) == 5000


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
