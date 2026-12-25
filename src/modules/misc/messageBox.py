import shutil
import subprocess
import sys
from modules.controls.sleep import pause_hang_watchdog

if sys.platform == "win32":
    import ctypes
    MB_OK, MB_OKCANCEL, MB_SETFOREGROUND, MB_TOPMOST = 0x0, 0x1, 0x10000, 0x40000
    IDOK, IDCANCEL = 1, 2

    def _windowsBox(title, text, style):
        pause_hang_watchdog()
        return ctypes.windll.user32.MessageBoxW(None, str(text), str(title), style | MB_SETFOREGROUND | MB_TOPMOST)

def _linuxBox(title, text, cancel):
    """Show a box with the desktop's own dialog program. True for OK, False for Cancel, None if none could be shown."""
    title, text = str(title), str(text)
    commands = {
        "zenity": ["--question" if cancel else "--info", "--no-markup", "--width=420", f"--title={title}", f"--text={text}"]
                  + (["--ok-label=OK", "--cancel-label=Cancel"] if cancel else []),
        "kdialog": ["--title", title, "--warningcontinuecancel" if cancel else "--msgbox", text],
        "xmessage": ["-center", "-title", title, "-buttons", "OK:0,Cancel:1" if cancel else "OK:0", text],
    }
    pause_hang_watchdog()
    for program, arguments in commands.items():
        path = shutil.which(program)
        if path is None:
            continue
        # Any other code means it could not be shown, so try the next program.
        code = subprocess.run([path, *arguments], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        if code in (0, 1):
            return code == 0
    print(f"{title}: {text}")
    return None

def _escapeAppleScript(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"')

def msgBox(title, text):
    if sys.platform == "win32":
        _windowsBox(title, text, MB_OK)
        return
    if sys.platform.startswith("linux"):
        _linuxBox(title, text, cancel=False)
        return
    # StandardAdditions can display the dialog from osascript without targeting
    # System Events, so it needs no Automation permission.
    script = f'''display dialog "{_escapeAppleScript(text)}" with title "{_escapeAppleScript(title)}" buttons {{"OK"}} default button "OK"'''
    pause_hang_watchdog()
    subprocess.run(["osascript", "-e", script])

def msgBoxOkCancel(title, text):
    #OK/Cancel box; returns True when OK is pressed, False on Cancel, or None if the dialog could not be shown
    if sys.platform == "win32":
        return {IDOK: True, IDCANCEL: False}.get(_windowsBox(title, text, MB_OKCANCEL))
    if sys.platform.startswith("linux"):
        return _linuxBox(title, text, cancel=True)
    
    #appleScript
    script = f'''
    try
        set response to display dialog "{_escapeAppleScript(text)}" with title "{_escapeAppleScript(title)}" buttons {{"Cancel", "OK"}} default button "OK" cancel button "Cancel"
        return button returned of response
    on error number -128
        return "Cancel"
    end try
    '''
    
    pause_hang_watchdog()
    try:
        result = subprocess.run(['osascript', '-e', script], 
                              capture_output=True, text=True, check=True)
        user_choice = result.stdout.strip()
        
        return user_choice == "OK"
        
    except (subprocess.CalledProcessError, OSError):
        return None
