import os
import subprocess
import sys
from modules.misc import messageBox

# Windows scales coordinates on high DPI displays unless the process opts out. This file's top level
# also runs in every spawned child, and it must happen before pyautogui or mss read the screen size.
if sys.platform == "win32":
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(2)


def exitForMissingDependencies(message):
    if os.environ.get("FUZZY_MACRO_APP"):
        # The app's libraries are fixed, so code that needs new ones needs a newer app.
        messageBox.msgBox(title="Update Fuzzy Macro", text="This version of the macro needs a newer Fuzzy Macro app. Download the latest app from the Fuzzy Macro releases page.")
        sys.exit(0)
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


# Child processes are started with "spawn", which re-runs this file's top level
# in every child (the multiprocessing Manager, the macro, and the Discord bot).
# Keep everything below the __main__ guard so those children only load what
# their own target needs.
if __name__ == "__main__":
    try:
        # only checks that dependencies are installed
        import requests
        from modules.misc.ColorProfile import DisplayColorProfile
    except ModuleNotFoundError:
        exitForMissingDependencies("Dependencies are not installed. Refer to Discord for help.")

    # delete backup from previous update if pending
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
            print(f"[models] Could not download missing models: {exc}")

    try:
        import threading
        from modules.misc.modelManager import ensure_missing_supported_models
        threading.Thread(target=downloadMissingModels, name="model-download", daemon=True).start()
    except Exception:
        pass

    from modules.app import runApp
    from modules.macro_loop import macro

    runApp(macro)
