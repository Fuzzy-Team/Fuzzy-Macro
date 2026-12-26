"""The Home tab's shared logs: full detail, and nothing private in it."""
import modules.logging.log as logModule
import modules.logging.session_log as sessionLog
import pytest


@pytest.fixture(autouse=True)
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(logModule, "getLogDir", lambda: str(tmp_path))
    sessionLog.clear()
    yield tmp_path
    sessionLog.clear()


def add(title="", desc="", color="98FB98", category="gathering"):
    sessionLog.add({"time": "12:00:00", "title": title, "desc": desc, "color": color, "at": 1700000000, "category": category})


def test_export_keeps_every_message_with_its_details():
    for i in range(150):  # the window keeps 100
        add(f"Gathering: Field {i}", "Limit: 10 mins<br>Second line")
    text = sessionLog.export()
    assert "Messages: 150" in text
    assert "[gathering] [light green] Gathering: Field 0\n    Limit: 10 mins\n    Second line" in text
    assert "Field 149" in text


def test_export_includes_recent_errors(logs):
    (logs / "errors.log").write_text("ValueError: broken", encoding="utf-8")
    assert "ValueError: broken" in sessionLog.export()


def test_clear_empties_the_export():
    add("Gathering: Rose")
    sessionLog.clear()
    assert "Rose" not in sessionLog.export()


@pytest.mark.parametrize("home, path", [
    ("/Users/someone", "/Users/someone/app/main.py"),
    (r"C:\Users\someone", r"C:\Users\someone\app\main.py"),
    (r"C:\Users\someone", r"C:\\Users\\someone\\app\\main.py"),
    (r"C:\Users\someone", "c:/users/someone/app/main.py"),
])
def test_export_hides_the_user_name(monkeypatch, home, path):
    monkeypatch.setattr(sessionLog.os.path, "expanduser", lambda _: home)
    text = sessionLog.redact(f'File "{path}"')
    assert "someone" not in text and "main.py" in text


def test_export_removes_private_links_and_tokens():
    token = "M" * 24 + ".abcdef." + "x" * 30
    add("Stream Started", f"https://secret.example/watch https://www.fuzzymacro.com/docs/setup {token}")
    text = sessionLog.export()
    assert "secret.example" not in text and token not in text
    assert "https://www.fuzzymacro.com/docs/setup" in text
