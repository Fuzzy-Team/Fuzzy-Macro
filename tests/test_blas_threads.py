"""OpenBLAS is limited to one thread before numpy can load."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
# Runs main.py and stops at numpy or at its first startup import, whichever comes first.
PROBE = """
import os, runpy, sys

class Stop:
    def find_spec(self, name, path=None, target=None):
        if name in ("numpy", "requests"):
            print(os.environ.get("OPENBLAS_NUM_THREADS"), flush=True)
            os._exit(0)

sys.meta_path.insert(0, Stop())
sys.path.insert(0, os.getcwd())
runpy.run_path("main.py", run_name="__main__")
sys.exit("main.py imported neither numpy nor requests")
"""


@pytest.mark.parametrize("user_value, expected", [(None, "1"), ("4", "4")])
def test_thread_limit_is_set_before_numpy_loads(user_value, expected):
    env = dict(os.environ)
    env.pop("OPENBLAS_NUM_THREADS", None)
    if user_value:
        env["OPENBLAS_NUM_THREADS"] = user_value
    probe = subprocess.run([sys.executable, "-c", PROBE], cwd=SRC, env=env, capture_output=True, text=True, timeout=60)
    assert probe.stdout.strip() == expected, probe.stderr
