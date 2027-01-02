"""Windows: swap a CPU-only onnxruntime for onnxruntime-directml, so the AI models can run on the graphics card.

The launcher's Python environment ships the CPU package, and it never runs install_dependencies.bat. This does the
same switch as that file, and uses the same download folder, so run_macro.bat finishes one that was cut off.
The other way round, a DirectML package that can't load on this PC is swapped for the CPU one, as text reading
needs onnxruntime. Call this before anything imports onnxruntime.
"""
import importlib
import os
import shutil
import subprocess
import sys
import sysconfig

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
    """"install" for the macro's own x64 environment with only the CPU package, "check" for one with a DirectML package
    that hasn't been loaded here yet, else None."""
    if sys.platform != "win32" or not (3, 9) <= sys.version_info[:2] <= (3, 12) or sysconfig.get_platform() != "win-amd64":
        return None
    # Never change a Python the user installed for other things
    if os.path.normcase(os.path.realpath(sys.prefix)) != os.path.normcase(os.path.realpath(_env_path())):
        return None
    if os.path.exists(_marker("onnx-cpu-only.txt")):
        return None
    if _installed(GPU):
        return None if os.path.exists(_marker("onnx-directml-ok.txt")) else "check"
    return "install" if _installed(CPU) else None


def _python(*args):
    return subprocess.run([sys.executable] + list(args), stdin=subprocess.DEVNULL, timeout=600).returncode == 0


def _pip(*args):
    return _python("-m", "pip", *args, "--disable-pip-version-check", "--no-input")


def _download(folder, package):
    return _pip("download", "--only-binary=:all:", "--default-timeout=20", "--retries", "1",
                "-d", folder, "numpy<2", package)


def _write(name, text):
    with open(_marker(name), "w") as file:
        file.write(text + "\n")


def _to_cpu(folder):
    _pip("uninstall", "-y", GPU)
    return _pip("install", "--force-reinstall", "--no-deps", "--no-index", "--find-links", folder, CPU)


def _remove_directml(folder):
    """False when neither package is left working."""
    if not _download(folder, CPU):
        return True  # still broken, and tried again next time
    _write("onnx-cpu-only.txt", GPU + " could not load on this PC.")
    terminal.warn("DirectML can't load on this PC. The AI models run on the CPU.", "ai")
    return _to_cpu(folder)


def _switch(folder):
    # Download both first: a failed download leaves the working package alone, and the CPU one can be put back.
    for package in (CPU, GPU):
        if not _download(folder, package):
            terminal.warn("Could not download the graphics card package. The AI models run on the CPU until the next try.", "ai")
            return True
    # The two packages share their files, so remove both before installing one.
    if (_pip("uninstall", "-y", CPU, GPU)
            and _pip("install", "--no-index", "--find-links", folder, "numpy<2", GPU)):
        if _python("-c", GPU_CHECK):
            terminal.info("Installed DirectML. The AI models run on the graphics card.", "ai")
            return True
        _write("onnx-cpu-only.txt", GPU + " could not load on this PC.")
    terminal.warn("Could not switch to the graphics card package. Putting the CPU package back.", "ai")
    return _to_cpu(folder)


def install():
    """Never raises: the macro must still open, on the CPU, when this can't finish."""
    try:
        step = needed()
        if step == "check" and _python("-c", GPU_CHECK):
            _write("onnx-directml-ok.txt", GPU + " loads on this PC.")
            return
        if not step:
            return
        folder = os.path.join(sys.prefix, "onnx-download")
        try:
            os.mkdir(folder)
        except FileExistsError:
            return  # an installation is running, or run_macro.bat is about to finish one
        if step == "install":
            terminal.info("Installing DirectML so the AI models can run on your graphics card. This happens once.", "ai")
        keep = False
        try:
            keep = not (_switch if step == "install" else _remove_directml)(folder)
        finally:
            importlib.invalidate_caches()
            # Left behind with no working package, the folder makes run_macro.bat repair it
            if not keep:
                shutil.rmtree(folder, ignore_errors=True)
    except Exception as exc:
        terminal.warn("Could not install DirectML: {}".format(exc), "ai")
