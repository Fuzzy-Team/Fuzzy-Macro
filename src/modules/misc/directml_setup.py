"""Windows: swap a CPU-only onnxruntime for onnxruntime-directml, so the AI models can run on the graphics card.

The launcher's Python environment ships the CPU package, and it never runs install_dependencies.bat. The packages are
downloaded in the background first, so a slow or missing connection never holds up the window, and swapped offline the
next time the macro opens. A swap that was cut off is undone from those downloads on the following open. A DirectML
package that can't load on this PC is swapped for the CPU one the same way, as text reading needs onnxruntime. The
installer's own download folder is never touched. Call this before anything imports onnxruntime.
"""
import importlib
import os
import shutil
import subprocess
import sys
import sysconfig
import threading

from modules.logging import terminal

CPU, GPU = "onnxruntime", "onnxruntime-directml"
# In a fresh Python, as a package that installs but can't load would otherwise stay broken
GPU_CHECK = ("import sys, onnxruntime as ort; "
             "sys.exit(0 if 'DmlExecutionProvider' in ort.get_available_providers() else 1)")


def _installed(package):
    from importlib import metadata  # Python 3.8+
    try:
        metadata.version(package)
    except metadata.PackageNotFoundError:
        return False
    return True


def _env_path():
    return os.path.join(os.path.expanduser("~"), "fuzzy-macro-env")


def _marker(name):
    return os.path.join(sys.prefix, name)


def needed():
    """The step this environment needs, else None. Only ever the macro's own x64 environment.

    "recover": a swap was cut off.
    "install": it has only the CPU package.
    "check": it has a DirectML package that hasn't been loaded here yet.
    """
    if sys.platform != "win32" or not (3, 9) <= sys.version_info[:2] <= (3, 12) or sysconfig.get_platform() != "win-amd64":
        return None
    # Never change a Python the user installed for other things
    if os.path.normcase(os.path.realpath(sys.prefix)) != os.path.normcase(os.path.realpath(_env_path())):
        return None
    if os.path.exists(os.path.join(_marker("onnx-fetch"), "switching")):
        return "recover"
    if os.path.exists(_marker("onnx-cpu-only.txt")):
        return None
    if _installed(GPU):
        return None if os.path.exists(_marker("onnx-directml-ok.txt")) else "check"
    return "install" if _installed(CPU) else None


def _python(*args):
    # Without the user's pip settings, as a PIP_TARGET or a pip.ini could send packages into another Python
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    try:
        return subprocess.run([sys.executable] + list(args), stdin=subprocess.DEVNULL, env=env, timeout=600).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False  # a step that timed out counts as failed, so what was removed gets put back


def _pip(*args):
    return _python("-m", "pip", "--isolated", *args, "--disable-pip-version-check", "--no-input")


def _write(name, text):
    with open(_marker(name), "w") as file:
        file.write(text + "\n")


def _fetch(folder, packages):
    """Download the packages a swap needs. Runs in the background."""
    try:
        for package in packages:
            if not _pip("download", "--only-binary=:all:", "--default-timeout=20", "--retries", "1",
                        "-d", folder, "numpy<2", package):
                terminal.warn("Could not download the AI package. It is tried again the next time the macro opens.", "ai")
                return
        _write(os.path.join(folder, "ready"), "The packages are here.")
        terminal.info("Downloaded the AI package. Restart the macro to finish installing it.", "ai")
    except Exception as exc:
        terminal.warn("Could not download the AI package: {}".format(exc), "ai")


def _to_cpu(folder):
    """False when it couldn't be put back."""
    _pip("uninstall", "-y", GPU)
    put = ("install", "--no-deps", "--no-index", "--find-links", folder, "numpy<2", CPU)
    # pip won't uninstall a package whose install was cut off, so the second try writes over it
    return _pip(*put, "--force-reinstall") or _pip(*put, "--ignore-installed")


def _to_gpu(folder):
    """False when neither package is left working."""
    # The two packages share their files, so remove both before installing one.
    if (_pip("uninstall", "-y", CPU, GPU)
            and _pip("install", "--no-index", "--find-links", folder, "numpy<2", GPU)):
        if _python("-c", GPU_CHECK):
            terminal.info("Installed DirectML. The AI models run on the graphics card.", "ai")
            return True
        _write("onnx-cpu-only.txt", GPU + " could not load on this PC.")
    terminal.warn("Could not switch to the graphics card package. Putting the CPU package back.", "ai")
    return _to_cpu(folder)


def _remove_directml(folder):
    if not _to_cpu(folder):
        return False
    _write("onnx-cpu-only.txt", GPU + " could not load on this PC.")
    terminal.warn("DirectML can't load on this PC. The AI models run on the CPU.", "ai")
    return True


def _swap(step, folder):
    """Change the packages from the download. The "switching" marker stays until one of them works."""
    _write(os.path.join(folder, "switching"), "A swap is under way.")
    done = False
    try:
        done = step(folder)
    finally:
        importlib.invalidate_caches()
        if done:
            # The markers go first: cut off here, neither may outlive the downloads it stands for
            for name in ("ready", "switching"):
                if os.path.exists(os.path.join(folder, name)):  # an earlier cut-off cleanup may have removed it
                    os.remove(os.path.join(folder, name))
            shutil.rmtree(folder, ignore_errors=True)


def _lock(file):
    """False when another copy of the macro holds it. Closing the file, or the process, releases it."""
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def install():
    """Never raises: the macro must still open, on the CPU, when this can't finish."""
    try:
        if not needed():
            return
        with open(_marker("onnx-swap.lock"), "a") as lock:
            # A second copy opening now would take this one's swap for one that was cut off
            if _lock(lock):
                _install()
    except Exception as exc:
        terminal.warn("Could not install DirectML: {}".format(exc), "ai")


def _install():
    step = needed()  # again, as another copy may have just finished
    # The installer's folder: an installation is running, or run_macro.bat is about to finish one
    if not step or os.path.exists(_marker("onnx-download")):
        return
    folder = _marker("onnx-fetch")
    if step == "recover":
        _swap(_to_cpu, folder)
        return
    if step == "check" and _python("-c", GPU_CHECK):
        _write("onnx-directml-ok.txt", GPU + " loads on this PC.")
        return
    if os.path.exists(os.path.join(folder, "ready")):
        if step == "install":
            terminal.info("Installing DirectML so the AI models can run on your graphics card. This happens once.", "ai")
        _swap(_to_gpu if step == "install" else _remove_directml, folder)
        return
    os.makedirs(folder, exist_ok=True)
    # The CPU package too, so there is always one to put back
    packages = (CPU, GPU) if step == "install" else (CPU,)
    threading.Thread(target=_fetch, args=(folder, packages), daemon=True).start()
