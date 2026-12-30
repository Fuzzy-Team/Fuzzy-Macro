"""Patterns saved as .ahk are converted when the app starts."""
import pytest

from modules import app


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_an_ahk_pattern_in_any_encoding_is_converted(tmp_path, monkeypatch, encoding):
    """A file that wasn't UTF-8 raised before the window opened, so the app could not start."""
    monkeypatch.setattr(app.messageBox, "msgBox", lambda **_kwargs: pytest.fail("conversion failed"))
    (tmp_path / "Mine.ahk").write_bytes("; caf\u00e9\r\nloop 2 {\r\nWalk(5)\r\n}".encode(encoding))
    app.convertAhkPatterns(str(tmp_path))
    code = (tmp_path / "mine.py").read_text(encoding="utf-8")
    assert "for i in range(1, 3):" in code
    compile(code, "mine.py", "exec")


def test_a_pattern_that_cannot_be_converted_is_reported_and_skipped(tmp_path, monkeypatch):
    messages = []
    monkeypatch.setattr(app.messageBox, "msgBox", lambda title, text: messages.append(text))
    (tmp_path / "bad.ahk").write_text("x := a ? 1")
    (tmp_path / "good.ahk").write_text("Walk(5)")
    app.convertAhkPatterns(str(tmp_path))
    assert not (tmp_path / "bad.py").exists() and (tmp_path / "good.py").exists()
    assert len(messages) == 1 and "bad.ahk" in messages[0]
