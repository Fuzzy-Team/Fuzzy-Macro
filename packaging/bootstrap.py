"""Starts Fuzzy Macro from the Mac or Windows app.

The macro's files live outside the app (ROOT below), so the in-app updater can replace them without
touching the app itself: changing the signed Mac app would make macOS ask for its permissions again,
and a new Windows app folder can replace the old one without losing anything. The app copies its
bundled files there on first launch, again when a newer app build is opened, and whenever the copy
is missing core files. Profiles, patterns and other user data are not part of the bundled files, so
a copy never overwrites them.
"""
import os
import runpy
import shutil
import subprocess
import sys
import traceback

RESOURCES = os.path.dirname(os.path.abspath(__file__))
BUNDLED = os.path.join(RESOURCES, "macro")
if sys.platform == "win32":
    # Logs and the window's browser data sit beside the macro, out of the updater's backups
    DATA = os.path.join(os.environ["LOCALAPPDATA"], "Fuzzy Macro")
    ROOT = os.path.join(DATA, "macro")
    LOGS = os.path.join(DATA, "Logs")
else:
    ROOT = os.path.expanduser("~/Library/Application Support/Fuzzy Macro")
    LOGS = os.path.expanduser("~/Library/Logs/Fuzzy Macro")
# Files the updater also requires before it treats a folder as an install.
REQUIRED = ("src/main.py", "src/modules/misc/update.py")
BUILD_STAMP = ".app_build"


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def log_to_file():
    """Opened from Finder or Explorer there is no terminal, so send this process's and its children's output to a log."""
    if sys.stdout is not None and sys.stdout.isatty():
        return
    os.makedirs(LOGS, exist_ok=True)
    log = os.path.join(LOGS, "app.log")
    if os.path.exists(log):
        os.replace(log, os.path.join(LOGS, "app.previous.log"))
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    os.close(fd)
    sys.stdout = open(1, "w", buffering=1, closefd=False)
    sys.stderr = open(2, "w", buffering=1, closefd=False)


def install_files():
    build = read(os.path.join(RESOURCES, "build.txt"))
    complete = all(os.path.isfile(os.path.join(ROOT, name)) for name in REQUIRED)
    if complete and read(os.path.join(ROOT, BUILD_STAMP)) == build:
        return
    if not os.path.isdir(ROOT):
        # Copy into a temporary folder first, so an interrupted first launch leaves no half install.
        partial = ROOT + ".partial"
        shutil.rmtree(partial, ignore_errors=True)
        shutil.copytree(BUNDLED, partial, symlinks=True)
        os.makedirs(os.path.dirname(ROOT), exist_ok=True)
        os.replace(partial, ROOT)
    else:
        print(f"Installing the app's bundled files into {ROOT}")
        shutil.copytree(BUNDLED, ROOT, symlinks=True, dirs_exist_ok=True)
    with open(os.path.join(ROOT, BUILD_STAMP), "w") as f:
        f.write(build)


def show_error(message):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "Fuzzy Macro", 0x10)  # MB_ICONERROR
    else:
        subprocess.run(["osascript", "-e", f'display alert "Fuzzy Macro" message "{message}" as critical'])


def main():
    log_to_file()
    install_files()
    os.environ["FUZZY_MACRO_APP"] = "1"
    os.environ["FUZZY_MACRO_WINDOW"] = os.path.join(RESOURCES, "window.py")
    if "SSL_CERT_FILE" not in os.environ:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    src = os.path.join(ROOT, "src")
    main_py = os.path.join(src, "main.py")
    os.chdir(src)
    sys.path[0] = src
    sys.argv = [main_py]
    runpy.run_path(main_py, run_name="__main__")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        show_error(f"Fuzzy Macro could not start. Details are in {os.path.join(LOGS, 'app.log')}")
        sys.exit(1)
