"""Print the Python of a shared check environment, building it the first time.

Run it with the Python version you want to check, then use the path it prints:

    PY="$(python3.9 tests/check_env.py)"
    "$PY" check.py test --full

The environment is keyed on the Python install and the requirements files, so every checkout
with the same requirements shares one and a changed requirement gets a new one.
"""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import venv

TESTS = Path(__file__).resolve().parent
CACHE = Path.home() / ".cache" / "fuzzy-macro-checks"


def requirement_files():
    names = ["requirements-dev.txt"]
    if sys.platform == "darwin":
        names.append("requirements-macos.txt")
    return [TESTS / name for name in names]


def environment_path():
    key = hashlib.sha256()
    for part in (sys.version, platform.machine(), sys.base_prefix):
        key.update(part.encode() + b"\0")
    # Both files include requirements.txt.
    for file in [TESTS / "requirements.txt", *requirement_files()]:
        # Windows checkouts may use CRLF.
        key.update(file.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return CACHE / f"py{sys.version_info[0]}.{sys.version_info[1]}-{key.hexdigest()[:12]}"


def python_in(environment):
    if os.name == "nt":
        return environment / "Scripts" / "python.exe"
    return environment / "bin" / "python"


def lock(file):
    """Wait for the lock. The OS drops it if the process dies."""
    if os.name == "nt":
        import msvcrt
        while True:
            try:
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
                return
            except OSError:  # LK_LOCK gives up after ten seconds
                continue
    import fcntl
    fcntl.flock(file, fcntl.LOCK_EX)


def build(environment):
    python = str(python_in(environment))
    uv = shutil.which("uv")
    print(f"Building {environment}", file=sys.stderr)
    venv.create(environment, clear=True, with_pip=not uv, symlinks=os.name != "nt")
    if uv:
        install = [uv, "pip", "install", "--quiet", "--python", python]
    else:
        install = [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
        # The pip bundled with old Pythons picks pyobjc source releases that don't build.
        subprocess.run([*install, "--upgrade", "pip"], check=True, stdout=sys.stderr)
    for file in requirement_files():
        install += ["-r", str(file)]
    subprocess.run(install, check=True, stdout=sys.stderr)


def main():
    environment = environment_path()
    # Written last, so an interrupted build is never reused.
    ready = environment / "ready"
    if not ready.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with open(CACHE / f"{environment.name}.lock", "a+") as file:
            lock(file)
            if not ready.exists():
                try:
                    build(environment)
                except subprocess.CalledProcessError as error:
                    sys.exit(error.returncode)
                ready.touch()
    print(python_in(environment))


if __name__ == "__main__":
    main()
