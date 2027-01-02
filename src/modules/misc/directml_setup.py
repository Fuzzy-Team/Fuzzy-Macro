"""Windows: swap a CPU-only onnxruntime for onnxruntime-directml, so the AI models can run on the graphics card.

The launcher's Python environment ships the CPU package, and it never runs install_dependencies.bat. This does the
same switch as that file. The packages are downloaded in the background first, so a slow or missing connection never
holds up the window, and swapped the next time the macro opens. The swap uses the installer's download folder, so
run_macro.bat finishes one that was cut off. A DirectML package that can't load on this PC is swapped for the CPU one,
as text reading needs onnxruntime. Call this before anything imports onnxruntime.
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

    "repair": a switch was cut off with neither package installed.
    "install": it has only the CPU package.
    "check": it has a DirectML package that hasn't been loaded here yet.
    """
    if sys.platform != "win32" or not (3, 9) <= sys.version_info[:2] <= (3, 12) or sysconfig.get_platform() != "win-amd64":
        return None
    # Never change a Python the user installed for other things
    if os.path.normcase(os.path.realpath(sys.prefix)) != os.path.normcase(os.path.realpath(_env_path())):
        return None
    cpu, gpu = _installed(CPU), _installed(GPU)
    if not cpu and not gpu and os.path.exists(_marker("onnx-download")):
        return "repair"
    if os.path.exists(_marker("onnx-cpu-only.txt")):
        return None
    if gpu:
        return None if os.path.exists(_marker("onnx-directml-ok.txt")) else "check"
    return "install" if cpu else None


def _python(*args):
    try:
        return subprocess.run([sys.executable] + list(args), stdin=subprocess.DEVNULL, timeout=600).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False  # a step that timed out counts as failed, so what was removed gets put back


def _pip(*args):
    # Isolated, so a PIP_TARGET or pip.ini of the user's can't send packages into another Python
    return _python("-m", "pip", "--isolated", *args, "--disable-pip-version-check", "--no-input")


def _download(folder, package):
    return _pip("download", "--only-binary=:all:", "--default-timeout=20", "--retries", "1",
                "-d", folder, "numpy<2", package)


def _write(name, text):
    with open(_marker(name), "w") as file:
        file.write(text + "\n")


def _fetch(staging):
    """Download both packages, so the CPU one can be put back. Runs in the background."""
    try:
        if _download(staging, CPU) and _download(staging, GPU):
            _write(os.path.join(staging, "ready"), "Both packages are here.")
            terminal.info("Downloaded DirectML. Restart the macro to run the AI models on your graphics card.", "ai")
        else:
            terminal.warn("Could not download the graphics card package. The AI models run on the CPU until the next try.", "ai")
    except Exception as exc:
        terminal.warn("Could not download DirectML: {}".format(exc), "ai")


def _to_cpu(folder):
    _pip("uninstall", "-y", GPU)
    return _pip("install", "--force-reinstall", "--no-deps", "--no-index", "--find-links", folder, CPU)


def _switch(folder):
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


def _repair(folder):
    return (_pip("install", "--no-index", "--find-links", folder, "numpy<2", CPU)
            or _pip("install", "--default-timeout=20", "--retries", "1", "numpy<2", CPU))


def _remove_directml(folder):
    _write("onnx-cpu-only.txt", GPU + " could not load on this PC.")
    terminal.warn("DirectML can't load on this PC. The AI models run on the CPU.", "ai")
    return _to_cpu(folder)


def _finish(step, folder):
    """Change the packages, keeping the download folder until one of them works: it makes run_macro.bat, or the next
    open, repair the environment."""
    done = False
    try:
        done = step(folder)
    finally:
        importlib.invalidate_caches()
        if done:
            shutil.rmtree(folder, ignore_errors=True)


def install():
    """Never raises: the macro must still open, on the CPU, when this can't finish."""
    try:
        step = needed()
        if not step:
            return
        folder = os.path.join(sys.prefix, "onnx-download")
        staging = os.path.join(sys.prefix, "onnx-fetch")
        if step == "repair":
            _finish(_repair, folder)
            return
        if step == "check" and _python("-c", GPU_CHECK):
            _write("onnx-directml-ok.txt", GPU + " loads on this PC.")
            return
        if os.path.exists(folder):
            return  # an installation is running, or run_macro.bat is about to finish one
        if step == "install":
            if os.path.exists(os.path.join(staging, "ready")):
                terminal.info("Installing DirectML so the AI models can run on your graphics card. This happens once.", "ai")
                os.rename(staging, folder)
                _finish(_switch, folder)
            else:
                os.makedirs(staging, exist_ok=True)
                threading.Thread(target=_fetch, args=(staging,), daemon=True).start()
        else:  # the DirectML package can't load, so text reading is broken until this is done
            os.makedirs(staging, exist_ok=True)
            if _download(staging, CPU):
                os.rename(staging, folder)
                _finish(_remove_directml, folder)
    except Exception as exc:
        terminal.warn("Could not install DirectML: {}".format(exc), "ai")
