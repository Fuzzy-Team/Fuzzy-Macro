"""How the macro's window opens when no Chromium-based browser is installed."""
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("eel")

SRC = Path(__file__).resolve().parents[1] / "src"

OPEN_WITHOUT_CHROME = """
import socket
from urllib.parse import urlparse
import gui

def visit(url, new=0):
    address = urlparse(url)
    socket.create_connection((address.hostname, address.port), timeout=5).close()
    print("connected")

gui.appBrowser.find = lambda: None
gui.settingsManager.loadAllSettings = lambda: {}
gui.webbrowser.open = visit
gui.launch()
"""


def test_the_page_is_up_before_the_default_browser_opens_it():
    done = subprocess.run([sys.executable, "-c", OPEN_WITHOUT_CHROME], cwd=str(SRC), stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    assert done.returncode == 0 and "connected" in done.stdout, done.stdout
