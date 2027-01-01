"""Exercise the Windows installer's Python probe without running the batch file."""
import hashlib
import importlib.util
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

INSTALLER = Path(__file__).resolve().parents[1] / "install_dependencies.bat"

# Simulate the interpreter build and host independently. Use CPython's real Windows
# sysconfig.get_platform() branch, but do not pretend to run Windows or CMD.
PROBE_ENV = """
import os, platform, struct, sys, sysconfig
from types import SimpleNamespace

probe, minor, build, host = sys.argv[1:]
sysconfig.os = SimpleNamespace(name='nt')
sys.platform = 'win32'
sys.version_info = (3, int(minor), 0, 'final', 0)
sys.version = f'3.{minor}.0 (tags/v3.{minor}.0) [MSC v.1938 {32 if build == "Intel" else 64} bit ({build})]'
platform.machine = lambda: host
os.environ['PROCESSOR_ARCHITECTURE'] = host
struct.calcsize = lambda fmt: 4 if build == 'Intel' else 8
exec(compile(probe, 'install_dependencies.bat:VERSION_CHECK', 'exec'))
"""


class WindowsInstallerProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = INSTALLER.read_bytes()
        print(f"{INSTALLER.name} sha256: {hashlib.sha256(source).hexdigest()}", flush=True)
        (probe,) = re.findall(rb'^set "VERSION_CHECK=(.*)"\r?$', source, re.MULTILINE)
        cls.probe = probe.decode("ascii")

    def check_probe(self, minor, build, host, expected):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", PROBE_ENV, self.probe, str(minor), build, host],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, expected, f"Python 3.{minor} {build} on {host}")

    def test_compatible_x64_versions(self):
        for minor in (9, 10, 11, 12):
            with self.subTest(minor=minor):
                self.check_probe(minor, "AMD64", "AMD64", 0)

    def test_emulated_x64_on_arm64_host(self):
        self.check_probe(12, "AMD64", "ARM64", 0)

    def test_native_arm64_on_arm64_host(self):
        self.check_probe(12, "ARM64", "ARM64", 1)

    def test_x86_on_x64_host(self):
        self.check_probe(12, "Intel", "AMD64", 1)

    def test_x64_versions_outside_range(self):
        for minor in (8, 13):
            with self.subTest(minor=minor):
                self.check_probe(minor, "AMD64", "AMD64", 1)


class WindowsPinnedDownloadTests(unittest.TestCase):
    def test_windows_installer_pins_and_hashes_third_party_downloads(self):
        source = INSTALLER.read_text(encoding="utf-8")
        self.assertNotIn("releases/latest", source)
        self.assertNotIn("latest/download", source)
        self.assertNotIn("aka.ms/vs/17/release/vc_redist.x64.exe", source)
        self.assertIn("https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe", source)
        self.assertIn(
            "https://download.visualstudio.microsoft.com/download/pr/ced55bd0-7b56-4221-832d-ba87f2f40e8c/"
            "CC0FF0EB1DC3F5188AE6300FAEF32BF5BEEBA4BDD6E8E445A9184072096B713B/VC_redist.x64.exe",
            source,
        )
        self.assertIn(
            "https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-windows-amd64.exe",
            source,
        )
        for digest in (
            "67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb",
            "cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b",
            "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264",
        ):
            self.assertIn(digest, source)
        # Get-FileHash lives in a script module that some PCs refuse to load.
        self.assertNotIn("Get-FileHash", source)
        self.assertEqual(source.count("[Security.Cryptography.SHA256]::Create()"), 2)
        self.assertIn("*version ' + $pinned + ' *", source)

    def test_a_blocked_streaming_tool_does_not_fail_the_installation(self):
        source = INSTALLER.read_text(encoding="utf-8")
        start = source.index("echo Checking the remote access tool")
        step = source[start:source.index("echo Installation complete.", start)]
        self.assertNotIn(":failed", step)
        # An altered download is still deleted.
        self.assertIn("if ($hash -ne $sha) { Remove-Item -Force $download;", step)
        # The last check is the one that prints the warning. A bare bracket in its text would end the block early.
        warning = re.search(r"^if errorlevel 1 \(\n((?:    echo .*\n)+)\)\n", step, re.MULTILINE)
        self.assertIsNotNone(warning)
        self.assertNotRegex(warning.group(1), r"(?<!\^)[()&|<>]")
        self.assertIn("cloudflared", warning.group(1))
        # The errorlevel of the failed step ends here.
        after = [line for line in step[warning.end():].splitlines() if line and not line.startswith("::")]
        self.assertEqual(after, ["call :clear_onnx_download"])
        cleanup = source[source.index("\n:clear_onnx_download\n"):]
        self.assertTrue(cleanup[:cleanup.index("\n\n")].endswith("\nexit /b 0"))

    def test_a_blocked_file_is_not_reported_only_as_a_wrong_one(self):
        source = INSTALLER.read_text(encoding="utf-8")
        for message in ("could not start, or is not Windows x64 Python", "The Python installer could not be read or",
                        "The Visual C++ installer could not be read or"):
            following = source[source.index(message):].splitlines()[1]
            self.assertIn("If your antivirus blocked it", following)
            self.assertNotRegex(following, r"[()&|<>]")  # these messages are inside a block
        verify = source[source.index("\n:verify_sha256\n"):source.index("\n:try_python\n")]
        self.assertIn("catch { Write-Host $_ }", verify)
        self.assertIn("Remove-Item -Force -LiteralPath $env:VERIFY_FILE", verify)


class WindowsBitmapMatcherTests(unittest.TestCase):
    def test_a_blocked_matcher_says_why_when_it_is_used(self):
        from modules import bitmap_matcher

        spec = importlib.util.spec_from_file_location("blocked_bitmap_matcher", bitmap_matcher.__file__)
        blocked = importlib.util.module_from_spec(spec)
        with patch.object(sys, "platform", "win32"), \
                patch("importlib.util.spec_from_file_location", side_effect=ImportError("Access is denied.")), \
                patch("pathlib.Path.exists", return_value=True):
            spec.loader.exec_module(blocked)
        with self.assertRaises(RuntimeError) as raised:
            blocked.find_bitmap_cython()
        self.assertIn("Access is denied.", str(raised.exception))
        self.assertIn("antivirus", str(raised.exception))

    def test_x64_python_on_an_arm_pc_loads_the_x64_matcher(self):
        from modules import bitmap_matcher

        minor = sys.version_info.minor
        with patch.object(sys, "platform", "win32"), patch.object(bitmap_matcher, "EXTENSION", ".pyd"), \
                patch("sysconfig.get_platform", return_value="win-amd64"), \
                patch("platform.machine", return_value="ARM64"):
            found = bitmap_matcher.find_compatible_so()
        self.assertEqual(found and found.name, f"bitmap_matcher_py3{minor}_x86_64.pyd")

if __name__ == "__main__":
    unittest.main()
