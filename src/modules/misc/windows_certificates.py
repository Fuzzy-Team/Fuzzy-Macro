"""Makes requests trust the certificates Windows trusts.

Antivirus and company networks that check HTTPS traffic sign it with a certificate of their own, which they add to
Windows. Python's ssl module trusts it, but requests only reads certifi's list, so its downloads and Discord messages fail.
"""
import os
import sys
import tempfile

from modules.logging import terminal
from modules.misc.macro_profile import readFile, replaceFile


def trustWindowsCertificates():
    """Point requests at certifi's list plus the certificates Windows trusts for websites. Certificates are still
    checked, processes started later inherit the setting, and one the user has made wins."""
    # The macro's Python environment is in the user's folder.
    path = os.path.join(sys.prefix, "windows-certificates.pem")
    chosen = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE")
    if sys.platform != "win32" or (chosen and chosen != path):
        return
    try:
        import certifi
        import ssl

        with open(certifi.where(), "rb") as certificates:
            bundle = certificates.read()
        checker = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        # Windows lists them in a different order each time.
        for certificate, encoding, trust in sorted(ssl.enum_certificates("ROOT"), key=lambda found: found[0]):
            if encoding != "x509_asn" or not (trust is True or ssl.Purpose.SERVER_AUTH.oid in trust):
                continue
            try:
                checker.load_verify_locations(cadata=certificate)
            except ssl.SSLError:
                continue  # a damaged certificate would make the whole file unreadable
            bundle += b"\n" + ssl.DER_cert_to_PEM_cert(certificate).encode("ascii")

        # Another copy of the macro may be reading or writing the file, so only replace it when the certificates
        # changed, and only with a finished file.
        if not os.path.exists(path) or readFile(path) != bundle:
            handle, temporary = tempfile.mkstemp(prefix="windows-certificates-", suffix=".tmp", dir=sys.prefix)
            try:
                with os.fdopen(handle, "wb") as certificates:
                    certificates.write(bundle)
                replaceFile(temporary, path)
            finally:
                if os.path.exists(temporary):
                    os.remove(temporary)
        os.environ["REQUESTS_CA_BUNDLE"] = path
    except Exception as error:
        terminal.warn(f"Could not use the certificates Windows trusts, so downloads may fail: {error}")
