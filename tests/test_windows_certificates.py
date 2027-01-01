"""requests must trust the certificates Windows trusts, and still check them."""
import os
import runpy
import ssl
import sys
from pathlib import Path
from unittest.mock import MagicMock

import certifi
import pytest
import requests

from modules.misc import messageBox, windows_certificates

CERTIFICATES = [
    ssl.PEM_cert_to_DER_cert(part[part.index("-----BEGIN"):] + "-----END CERTIFICATE-----\n")
    for part in Path(certifi.where()).read_text(encoding="utf-8").split("-----END CERTIFICATE-----")[:5]
]
SHIPPED, ADDED, WEBSITES_ONLY, EMAIL_ONLY, OTHER_FORMAT = CERTIFICATES


@pytest.fixture
def windows(tmp_path, monkeypatch):
    """A Windows PC whose user folder has a non-English name, and a certifi list of one certificate."""
    environment = tmp_path / "Zoë 日本" / "fuzzy-macro-env"
    environment.mkdir(parents=True)
    shipped = tmp_path / "cacert.pem"
    shipped.write_text(ssl.DER_cert_to_PEM_cert(SHIPPED))
    monkeypatch.setattr(certifi, "where", lambda: str(shipped))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "prefix", str(environment))
    monkeypatch.setattr(ssl, "enum_certificates", lambda store: [
        (b"\x30\x03bad", "x509_asn", True),
        (SHIPPED, "x509_asn", True),
        (ADDED, "x509_asn", True),
        (ADDED, "x509_asn", True),
        (WEBSITES_ONLY, "x509_asn", {ssl.Purpose.SERVER_AUTH.oid}),
        (EMAIL_ONLY, "x509_asn", {"1.3.6.1.5.5.7.3.4"}),
        (OTHER_FORMAT, "pkcs_7_asn", True),
    ] if store == "ROOT" else [], raising=False)
    for name in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        monkeypatch.setenv(name, "")  # so monkeypatch restores it
    return environment


def test_requests_trusts_the_website_certificates_windows_trusts(windows):
    windows_certificates.trustWindowsCertificates()
    # What every request uses, including the Discord webhook library's.
    verify = requests.Session().merge_environment_settings("https://discord.com", {}, None, None, None)["verify"]
    trusted = ssl.create_default_context(cafile=verify)
    assert set(trusted.get_ca_certs(binary_form=True)) == {SHIPPED, ADDED, WEBSITES_ONLY}
    assert trusted.verify_mode == ssl.CERT_REQUIRED and trusted.check_hostname


def test_a_later_start_only_replaces_the_file_when_the_certificates_changed(windows, monkeypatch):
    windows_certificates.trustWindowsCertificates()
    (made,) = windows.iterdir()
    replaced = []
    replace = windows_certificates.replaceFile
    monkeypatch.setattr(windows_certificates, "replaceFile", lambda *args: (replaced.append(args), replace(*args)))
    # Windows lists them in another order, and this start inherited the setting.
    found = ssl.enum_certificates("ROOT")
    monkeypatch.setattr(ssl, "enum_certificates", lambda store: found[::-1])
    windows_certificates.trustWindowsCertificates()
    assert not replaced and os.environ["REQUESTS_CA_BUNDLE"] == str(made)

    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "")
    monkeypatch.setattr(ssl, "enum_certificates", lambda store: [])
    windows_certificates.trustWindowsCertificates()
    assert len(replaced) == 1
    assert list(windows.iterdir()) == [made]  # nothing temporary is left
    made.unlink()
    windows_certificates.trustWindowsCertificates()
    assert made.read_text().count("BEGIN CERTIFICATE") == 1


@pytest.mark.parametrize("name", ["REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"])
def test_a_certificate_list_the_user_set_is_kept(windows, monkeypatch, name):
    monkeypatch.setenv(name, "mine.pem")
    before = dict(os.environ)
    windows_certificates.trustWindowsCertificates()
    assert dict(os.environ) == before and not list(windows.iterdir())


def test_other_systems_are_left_alone(windows, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    windows_certificates.trustWindowsCertificates()
    assert not os.environ["REQUESTS_CA_BUNDLE"] and not list(windows.iterdir())


def test_a_failure_is_reported_and_requests_keeps_its_own_list(windows, monkeypatch, capsys):
    def blocked(*args):
        raise PermissionError("Access is denied")

    monkeypatch.setattr(windows_certificates, "replaceFile", blocked)
    windows_certificates.trustWindowsCertificates()
    assert "Access is denied" in capsys.readouterr().out
    assert not os.environ["REQUESTS_CA_BUNDLE"] and not list(windows.iterdir())


def test_the_macro_sets_the_certificates_before_it_loads_requests(monkeypatch):
    import ctypes

    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", MagicMock(), raising=False)
    monkeypatch.setattr(messageBox, "msgBox", lambda title, text: calls.append("requests is missing"))
    monkeypatch.setattr(windows_certificates, "trustWindowsCertificates", lambda: calls.append("certificates"))
    monkeypatch.setitem(sys.modules, "requests", None)  # importing it raises ModuleNotFoundError
    monkeypatch.setenv("FUZZY_AFTER_INSTALL", "1")
    monkeypatch.delenv("FUZZY_DEFER_INSTALL", raising=False)
    with pytest.raises(SystemExit):
        runpy.run_path("main.py", run_name="__main__")
    assert calls == ["certificates", "requests is missing"]
