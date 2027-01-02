import pytest

from modules.misc import hdr_warning, messageBox


@pytest.fixture
def asked(monkeypatch, tmp_path):
    shown = []
    monkeypatch.setattr(hdr_warning.settingsManager, "getUserDataPath", lambda name: str(tmp_path / name))
    monkeypatch.setattr(hdr_warning.desktop_duplication, "hdr_is_on", lambda: True)
    monkeypatch.setattr(messageBox, "msgBoxYesNo", lambda title, text: shown.append(text) or False, raising=False)
    return shown


def test_warns_again_until_told_to_stop(asked, monkeypatch):
    hdr_warning.warn_if_hdr_is_on()
    hdr_warning.warn_if_hdr_is_on()
    assert len(asked) == 2
    monkeypatch.setattr(messageBox, "msgBoxYesNo", lambda title, text: asked.append(text) or True)
    hdr_warning.warn_if_hdr_is_on()
    hdr_warning.warn_if_hdr_is_on()
    assert len(asked) == 3


def test_says_nothing_with_hdr_off(asked, monkeypatch):
    monkeypatch.setattr(hdr_warning.desktop_duplication, "hdr_is_on", lambda: False)
    hdr_warning.warn_if_hdr_is_on()
    assert not asked


def test_a_failed_check_is_only_logged(asked, monkeypatch):
    def fail():
        raise OSError("no DXGI")

    monkeypatch.setattr(hdr_warning.desktop_duplication, "hdr_is_on", fail)
    hdr_warning.warn_if_hdr_is_on()
    assert not asked
