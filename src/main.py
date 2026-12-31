import os
import subprocess
import sys

# numpy's OpenBLAS starts a thread per core that busy-waits after loading, in every process. The macro
# does no large linear algebra, so one thread is enough. Set before anything imports numpy; spawned
# children inherit it, and a value the user has set wins.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from modules.misc import messageBox

# Windows scales coordinates on high DPI displays unless the process opts out. This file's top level
# also runs in every spawned child, and it must happen before pyautogui or mss read the screen size.
if sys.platform == "win32":
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(2)


def exitForMissingDependencies(message):
    windows = sys.platform == "win32"
    script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "install_dependencies.bat" if windows else "install_dependencies.command"))
    try:
        if os.path.exists(script):
            if windows:
                subprocess.Popen(["cmd", "/c", "install_dependencies.bat"], cwd=os.path.dirname(script))
            else:
                subprocess.Popen(["/bin/bash", script])
        else:
            messageBox.msgBox(title="Dependencies not installed", text=message)
    except Exception:
        pass
    sys.exit(0)


EXIT_MISSING_DEPENDENCIES = 78
BUNDLED_TOP_LEVEL_MODULES = frozenset({"gui", "modules", "paths"})


def is_bundled_module_name(module_name):
    """True for missing local app modules that pip/dependency repair cannot restore."""
    top = str(module_name or "").split(".", 1)[0]
    return top in BUNDLED_TOP_LEVEL_MODULES


# Child processes are started with "spawn", which re-runs this file's top level
# in every child (the multiprocessing Manager, the macro, and the Discord bot).
# Keep everything below the __main__ guard so those children only load what
# their own target needs.
if __name__ == "__main__":
    defer_install = os.environ.pop("FUZZY_DEFER_INSTALL", None) == "1"
    after_install = os.environ.pop("FUZZY_AFTER_INSTALL", None) == "1"

    def printStartupDetails():
        """For a failure before runApp prints them."""
        try:
            from modules.logging import terminal
            from modules.misc.settingsManager import getMacroVersion
            terminal.startup(getMacroVersion())
        except Exception:
            pass  # the part that is missing or damaged; the error itself is still printed

    try:
        # Check all startup imports before deleting backups, downloading models, or launching the app.
        import requests  # noqa: F401
        import recover
        root = recover.installation()
        installation_lock = recover.acquire(root)
        if not recover.begin_launch(root):
            messageBox.msgBox("Update restored", "The last update did not finish. Your previous version and profiles are back. Open Fuzzy again.")
            sys.exit(0)
        from modules.misc import testing_library
        try:
            testing_library.active()
        except Exception as error:
            if recover.state(root).get("pending"):
                recover.restore(root)
            else:
                recover.disable(root)
            messageBox.msgBox("Test could not load", str(error) + "\nThe selection was reset. Open Fuzzy again.")
            sys.exit(1)
        from modules.app import runApp, shutDown
        from modules.macro_loop import macro
        import gui  # noqa: F401
    except ModuleNotFoundError as exc:
        printStartupDetails()
        print(f"Missing dependency: {exc}", file=sys.stderr)
        if is_bundled_module_name(exc.name):
            messageBox.msgBox(
                title="Macro files missing",
                text=f"A bundled macro module ({exc.name}) could not be found. Please re-download or update Fuzzy Macro.",
            )
            sys.exit(1)
        if defer_install:
            sys.exit(EXIT_MISSING_DEPENDENCIES)
        if after_install:
            # pip skips a damaged package it still lists as installed, so installing again would loop.
            messageBox.msgBox(
                title="Dependencies still missing",
                text=f"{exc.name} still could not be loaded after installing dependencies. Delete the fuzzy-macro-env folder in your user folder, then run install_dependencies.bat again.",
            )
            sys.exit(1)
        exitForMissingDependencies("Dependencies are not installed. Refer to Discord for help.")
    except Exception:
        printStartupDetails()
        raise

    try:
        from modules.misc.update import delete_backup_if_pending
        delete_backup_if_pending()
    except Exception:
        pass

    # Download missing AI models without holding up the window. A feature that needs a model
    # still being downloaded waits for it (modelManager.ensure_missing_models).
    def downloadMissingModels():
        try:
            ensure_missing_supported_models()
        except Exception as exc:
            terminal.warn(f"Could not download missing models: {exc}", "models")

    import threading
    from modules.logging import terminal
    from modules.misc.modelManager import ensure_missing_supported_models
    threading.Thread(target=downloadMissingModels, name="model-download", daemon=True).start()

    try:
        runApp(macro)
    finally:
        shutDown()
        installation_lock.close()
    if gui.restartRequested:
        os.environ.pop("FUZZY_AUTOSTART", None)
        os.environ.pop("FUZZY_OPEN_LIBRARY", None)
        args = getattr(sys, "orig_argv", None)
        if args and "-c" in args:
            command = [sys.executable] + args[1:]
        elif os.environ.get("FUZZY_RUN_STATE_FILE"):
            # Python 3.7–3.9 don't expose orig_argv. Preserve the launcher's optional window and Remote.
            bootstrap = (
                "import importlib.util, os, runpy; "
                "window = os.environ.get('FUZZY_WINDOW_SCRIPT') or "
                "(os.path.join(os.environ['FUZZY_WINDOW_ROOT'], 'launch.py') if 'FUZZY_WINDOW_ROOT' in os.environ else None); "
                "window and runpy.run_path(window); "
                "importlib.util.find_spec('fuzzy_remote') and __import__('fuzzy_remote').attach(); "
                "runpy.run_path('main.py', run_name='__main__')"
            )
            command = [sys.executable, "-s", "-c", bootstrap]
        else:
            command = [sys.executable, "main.py"]
        if sys.platform == "win32":
            # Keep the PID the launcher waits for, without stacking one more parent per toggle.
            if os.environ.get("FUZZY_RESTART_CHILD"):
                sys.exit(79)
            os.environ["FUZZY_RESTART_CHILD"] = "1"
            while True:
                result = subprocess.call(command)
                if result != 79:
                    sys.exit(result)
        import signal
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, signal.SIG_DFL)
        os.execv(sys.executable, command)
